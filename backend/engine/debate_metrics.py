"""委员会辩论的可解释分歧指标（T10）。

本模块只读取 transcript / 审计字典 / 六段原文，不修改任何对象，也不参与
``context_id`` 或协议校验。所有哈希均来自 ``hashlib.blake2b``，不使用受
``PYTHONHASHSEED`` 影响的 Python 内置 ``hash``，因此同一文本在不同进程中
会得到相同的 256 维向量。

公开入口
--------
- :func:`compute_debate_metrics`：推荐入口，返回完整指标字典；
- :func:`calculate_debate_metrics` / :func:`evaluate_debate`：同义入口；
- :func:`debate_score`：只返回 ``debate_score`` 浮点值；
- :func:`embed_text` / :func:`cosine_distance`：确定性 embedding 与距离。

输入形态
--------
``transcript`` 可以是：

1. :class:`~backend.engine.committee.CommitteeTranscript`（读取 ``segments()``
   与 ``turns``）；
2. ``transcript.to_audit_dict()`` 风格的字典（含 ``segments`` / ``turns``）；
3. 六段字典：``analyst``、``bull_r1``、``bear_r1``、``bull_r2``、
   ``bear_r2``、``cio``，值可以是原文、RoleTurn 或 turn 字典；
4. 按上述顺序排列的六段 list/tuple，或 RoleTurn/turn 字典列表；
5. 直接以 ``bull_r1=...`` 等关键字传入。

指标定义
--------
记 r1 多空余弦距离为 ``D1``，r2（或之后最近一轮完整多空对）距离为 ``D2``；
只有双方都有有效原文时才形成可观测距离，否则该轮不可用。

- ``initial_divergence = D1``；首轮不完整时为 0，并用
  ``first_round_coverage`` / ``initial_pair_available`` 显式标记，避免把
  缺失文本伪装成“意见一致”。
- ``final_divergence = D2``；没有可观测的后续轮次时沿用 ``D1``，但
  ``final_pair_observed=False``，表示没有发生收敛的证据。
- ``convergence_speed = clamp((D1 - D2) / D1, 0, 1)``，仅在 ``D1 > 0`` 且
  后续轮次可观测时计算。距离扩大或没有首轮分歧时为 0。它只占质量分的
  一小部分，不把“最终一致”当成辩论成功的必要条件。
- ``change_reason_ratio``：需要解释的 r2 改判中，带非空
  ``change_reason`` 的比例。优先比较 r1/r2 的 ``signal``；缺少 signal 时，
  仅按“改判/修正/转向”等显式措辞识别，避免把正常补充论据误判为改判；
  调用方显式传入 ``revision_threshold`` 时可额外启用文本距离兜底。没有 r2，
  或缺少可比较的 r1→r2 前轮时为 0；存在可比轮次但未检测到改判时为 1
  （不存在未解释改判）。
- ``cio_completeness``：非空自由文本 CIO 按“该段存在”记 1；可解析的结构化
  CIO 报告按 verdict(0.20)、thesis_digest(0.20)、至少 3 个 sections(0.30)、
  至少 4 条 citations(0.20)、risk_disclosure(0.10) 计算完整度。

``debate_score``（0~1）的公式为::

    engagement = first_round_coverage * (0.5 + 0.5 * initial_divergence)
    debate_score = clamp(
        0.25 * engagement
        + 0.20 * r2_participation
        + 0.20 * change_reason_ratio
        + 0.25 * cio_completeness
        + 0.10 * convergence_speed
    )

其中 ``first_round_coverage`` 和 ``r2_participation`` 分别是多空双方有效
原文的覆盖比例。首轮完全一致时 engagement 仍有 0.5 的参与基础分，但不会
获得“交锋”奖励；持续存在的高质量分歧不会因为 ``1 - final_divergence`` 而
被惩罚，只有实际收敛才能拿到额外的 0.10。

``confidence_penalty``（0~1）用于下游置信度折扣::

    penalty = clamp(
        0.25 * (1 - first_round_coverage)
        + 0.20 * (1 - r2_participation)
        + 0.20 * unexplained_revision_ratio
        + 0.15 * (1 - cio_completeness)
        + 0.10 * (1 - analyst_available)
        + 0.10 * final_divergence
    )

``adjusted_debate_score = debate_score * (1 - confidence_penalty)`` 是可选
的保守评分。``needs_extra_round`` 在首轮多空齐备且满足任一条件时为真：
r2 不完整、存在未解释改判、或后续轮次仍高分歧且几乎未收敛。缺失整场辩论
不会触发额外轮（没有可评估的首轮），而是通过高 penalty 暴露证据不足。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import numpy as np

from backend.engine.committee import SEGMENTS

EMBEDDING_DIM = 256
_EXTRA_ROUND_DIVERGENCE = 0.45
_EXTRA_ROUND_MIN_SPEED = 0.20
_SIGNAL_EPS = 1e-9
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]", re.IGNORECASE)
_REVISION_RE = re.compile(r"改判|修正(?:观点|判断|评级)?|调整(?:观点|判断|评级)|转向|撤回|上调|下调")
_REPORT_KEYS = frozenset({
    "verdict", "thesis_digest", "sections", "citations", "risk_disclosure",
})


# ---------- 确定性文本向量与距离 ----------


def _tokenize(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    return _TOKEN_RE.findall(normalized)


def _text_features(text: str) -> list[str]:
    """字符 1/2-gram + 词 1/2-gram；特征名带前缀，避免不同粒度撞车。"""
    tokens = _tokenize(text)
    if not tokens:
        return []
    compact = "".join(tokens)
    features: list[str] = []
    for n in (1, 2):
        features.extend(f"c{n}:{compact[i:i + n]}"
                        for i in range(max(0, len(compact) - n + 1)))
    for n in (1, 2):
        features.extend(f"w{n}:{' '.join(tokens[i:i + n])}"
                        for i in range(max(0, len(tokens) - n + 1)))
    return features


def _stable_hash(feature: str) -> int:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=False)


def embed_text(text: Any, dimension: int = EMBEDDING_DIM) -> np.ndarray:
    """返回 L2 归一化的确定性 signed hashing 向量（默认 256 维）。

    空文本返回全零向量；同一文本永远得到逐元素相同的结果。这里使用稳定的
    加密摘要而不是 ``hash()``，也不依赖任何随机数生成器。
    """
    dim = int(dimension)
    if dim <= 0:
        raise ValueError("dimension 必须为正整数")
    if text is None:
        return np.zeros(dim, dtype=np.float64)
    if not isinstance(text, str):
        text = str(text)
    vec = np.zeros(dim, dtype=np.float64)
    for feature in _text_features(text):
        value = _stable_hash(feature)
        index = value % dim
        sign = 1.0 if value & (1 << 63) else -1.0
        vec[index] += sign
    norm = float(np.linalg.norm(vec))
    if norm > 0.0 and math.isfinite(norm):
        vec /= norm
    return vec


# 语义化别名，方便调用方按 hashing n-gram 名称使用。
hash_embedding = embed_text
ngram_embedding = embed_text


def _as_vector(value: Any, dimension: int = EMBEDDING_DIM) -> np.ndarray:
    if isinstance(value, str) or value is None:
        return embed_text(value, dimension)
    vec = np.asarray(value, dtype=np.float64).reshape(-1)
    if vec.size != int(dimension):
        raise ValueError(f"向量维度必须为 {dimension}，实际为 {vec.size}")
    return vec


def cosine_similarity(a: Any, b: Any, dimension: int = EMBEDDING_DIM) -> float:
    """余弦相似度；两个零向量视为完全相同（1），仅一个零向量为 0。"""
    va = _as_vector(a, dimension)
    vb = _as_vector(b, dimension)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 and nb == 0.0:
        return 1.0
    if na == 0.0 or nb == 0.0:
        return 0.0
    sim = float(np.dot(va, vb) / (na * nb))
    if not math.isfinite(sim):
        return 0.0
    return min(1.0, max(-1.0, sim))


def cosine_distance(a: Any, b: Any, dimension: int = EMBEDDING_DIM) -> float:
    """余弦距离，输出裁剪到 ``[0, 1]``（hash 向量可能有轻微负相似度）。"""
    return _unit(1.0 - cosine_similarity(a, b, dimension))


def text_distance(a: Any, b: Any) -> float:
    """两个文本的默认 256 维余弦距离。"""
    return cosine_distance(a, b)


# ---------- 输入归一化（只读） ----------


@dataclass(frozen=True)
class _TurnView:
    role: str
    round: int
    text: str
    status: str
    signal: float | None
    change_reason: str
    payload: Any

    @property
    def available(self) -> bool:
        return self.status != "failed" and bool(self.text.strip())


def _read(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_signal(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _extract_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    text = _read(value, "text", None)
    if text is None:
        text = _read(value, "raw_text", None)
    if text is not None:
        return "" if text is None else str(text)
    if isinstance(value, (dict, list, tuple)):
        try:
            return json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def _normalise_role(value: Any) -> str:
    role = str(value or "").strip().lower()
    if role in ("bull_r1", "bull_r2"):
        return "bull"
    if role in ("bear_r1", "bear_r2"):
        return "bear"
    return role


def _turn_from(value: Any, inferred_role: str, inferred_round: int) -> _TurnView:
    role = _normalise_role(_read(value, "role", inferred_role) or inferred_role)
    round_value = _read(value, "round", None)
    if round_value is None:
        round_value = _read(value, "rnd", inferred_round)
    round_number = _safe_int(round_value, inferred_round)
    if role in ("analyst", "cio"):
        round_number = 0
    status = str(_read(value, "status", "") or "").strip().lower()
    if not status and _read(value, "ok", None) is False:
        status = "failed"
    if not status:
        status = "ok"
    reason = _read(value, "change_reason", "")
    return _TurnView(
        role=role,
        round=round_number,
        text=_extract_text(value),
        status=status,
        signal=_safe_signal(_read(value, "signal", None)),
        change_reason=str(reason or "").strip(),
        payload=value,
    )


def _key_role_round(key: Any) -> tuple[str, int] | None:
    name = str(key or "").strip().lower()
    if name in SEGMENTS:
        if name in ("analyst", "cio"):
            return name, 0
        role, _, round_text = name.rpartition("_r")
        return role, _safe_int(round_text, 1)
    match = re.fullmatch(r"(bull|bear|analyst|cio)(?:_?r?(\d+))?", name)
    if not match:
        return None
    role = match.group(1)
    if role in ("analyst", "cio"):
        return role, 0
    return role, _safe_int(match.group(2), 1)


def _store_turn(store: dict[tuple[str, int], _TurnView], turn: _TurnView) -> None:
    if turn.role not in ("bull", "bear", "analyst", "cio"):
        return
    if turn.role in ("bull", "bear") and turn.round < 1:
        turn = _TurnView(
            role=turn.role, round=1, text=turn.text, status=turn.status,
            signal=turn.signal, change_reason=turn.change_reason, payload=turn.payload,
        )
    store[(turn.role, turn.round)] = turn


def _ingest_mapping(mapping: dict, store: dict[tuple[str, int], _TurnView]) -> None:
    nested_segments = mapping.get("segments")
    if isinstance(nested_segments, dict):
        _ingest_mapping(nested_segments, store)
    turns = mapping.get("turns")
    if isinstance(turns, (list, tuple)):
        for item in turns:
            _store_turn(store, _turn_from(item, "", 0))
    # 兼容 {"transcript": {...}} 包装，但不递归任意未知键。
    nested_transcript = mapping.get("transcript")
    if isinstance(nested_transcript, dict) and nested_transcript is not mapping:
        _ingest_source(nested_transcript, store)

    if any(key in mapping for key in ("role", "round", "text", "raw_text")):
        _store_turn(store, _turn_from(mapping, "", 0))

    for key, value in mapping.items():
        if key in {"segments", "turns", "transcript", "context", "context_id",
                   "verification_required", "verification_notes", "created_at",
                   "issues", "risk_review"}:
            continue
        role_round = _key_role_round(key)
        if role_round is None:
            # 兼容 {"r1": {"bull": ..., "bear": ...}}。
            round_match = re.fullmatch(r"r(?:ound)?(\d+)", str(key).lower())
            if round_match and isinstance(value, dict):
                round_number = _safe_int(round_match.group(1), 1)
                for sub_role, sub_value in value.items():
                    role = _normalise_role(sub_role)
                    if role in ("bull", "bear"):
                        _store_turn(store, _turn_from(sub_value, role, round_number))
            continue
        role, round_number = role_round
        _store_turn(store, _turn_from(value, role, round_number))


def _looks_like_turn(item: Any) -> bool:
    if isinstance(item, dict):
        return any(key in item for key in ("role", "round", "change_reason", "status"))
    return any(hasattr(item, key) for key in ("role", "round", "change_reason", "status"))


def _ingest_sequence(items: list | tuple,
                     store: dict[tuple[str, int], _TurnView]) -> None:
    if not items:
        return
    if all(_looks_like_turn(item) for item in items):
        for item in items:
            _store_turn(store, _turn_from(item, "", 0))
        return

    positional: tuple[str, ...]
    if len(items) == 6:
        positional = SEGMENTS
    elif len(items) == 5:
        positional = ("bull_r1", "bear_r1", "bull_r2", "bear_r2", "cio")
    elif len(items) == 4:
        positional = ("bull_r1", "bear_r1", "bull_r2", "bear_r2")
    elif len(items) == 2:
        positional = ("bull_r1", "bear_r1")
    else:
        # 未知长度但元素像 turn 时仍尽量读取；否则忽略，避免猜测语义。
        if any(_looks_like_turn(item) for item in items):
            for item in items:
                if _looks_like_turn(item):
                    _store_turn(store, _turn_from(item, "", 0))
        return
    for key, value in zip(positional, items, strict=True):
        role, round_number = _key_role_round(key) or ("", 0)
        _store_turn(store, _turn_from(value, role, round_number))


def _ingest_source(source: Any, store: dict[tuple[str, int], _TurnView]) -> None:
    if source is None:
        return
    # CommitteeTranscript：先取六段，再用 turns 补 signal/change_reason 元数据。
    segments_method = getattr(source, "segments", None)
    if callable(segments_method):
        try:
            segments = segments_method()
        except Exception:
            segments = None
        if isinstance(segments, dict):
            _ingest_mapping(segments, store)
    turns = getattr(source, "turns", None)
    if isinstance(turns, (list, tuple)):
        for item in turns:
            _store_turn(store, _turn_from(item, "", 0))
        return
    if hasattr(source, "to_audit_dict") and callable(source.to_audit_dict):
        try:
            audit = source.to_audit_dict()
        except Exception:
            audit = None
        if isinstance(audit, dict):
            _ingest_mapping(audit, store)
        return
    if isinstance(source, dict):
        _ingest_mapping(source, store)
    elif isinstance(source, (list, tuple)):
        _ingest_sequence(source, store)


def _collect_turns(transcript: Any, segments: Any, turns: Any,
                   extra_segments: dict) -> dict[tuple[str, int], _TurnView]:
    store: dict[tuple[str, int], _TurnView] = {}
    _ingest_source(transcript, store)
    if segments is not None:
        if isinstance(segments, dict):
            _ingest_mapping(segments, store)
        elif isinstance(segments, (list, tuple)):
            _ingest_sequence(segments, store)
    if isinstance(turns, (list, tuple)):
        for item in turns:
            _store_turn(store, _turn_from(item, "", 0))
    elif turns is not None:
        _ingest_source(turns, store)
    if extra_segments:
        _ingest_mapping(extra_segments, store)
    return store


# ---------- 指标计算 ----------


def _unit(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return min(1.0, max(0.0, number))


def _rounded(value: Any) -> float:
    number = round(_unit(value), 6)
    return 0.0 if number == 0.0 else number


def _get(store: dict[tuple[str, int], _TurnView], role: str,
         round_number: int) -> _TurnView | None:
    turn = store.get((role, round_number))
    return turn if turn is not None and turn.available else None


def _pair(store: dict[tuple[str, int], _TurnView],
          round_number: int) -> tuple[_TurnView, _TurnView] | None:
    bull = _get(store, "bull", round_number)
    bear = _get(store, "bear", round_number)
    return (bull, bear) if bull is not None and bear is not None else None


def _latest_pair_round(store: dict[tuple[str, int], _TurnView]) -> int | None:
    rounds = {r for role, r in store if role in ("bull", "bear") and r >= 2}
    for round_number in sorted(rounds, reverse=True):
        if _pair(store, round_number) is not None:
            return round_number
    return None


def _cio_completeness(turn: _TurnView | None) -> float:
    if turn is None:
        return 0.0
    data: Any = None
    try:
        candidate = json.loads(turn.text)
    except (json.JSONDecodeError, TypeError, ValueError):
        candidate = None
    if isinstance(candidate, dict):
        data = candidate
    elif isinstance(turn.payload, dict) and any(
            key in turn.payload for key in _REPORT_KEYS):
        data = turn.payload
    if not isinstance(data, dict) or not any(key in data for key in _REPORT_KEYS):
        # 六段协议只要求 CIO 原文存在；自由文本无法可靠判断结构化字段缺项。
        return 1.0

    def nonempty(key: str) -> bool:
        value = data.get(key)
        if isinstance(value, (list, tuple, dict)):
            return len(value) > 0
        return bool(str(value or "").strip())

    sections = data.get("sections")
    citations = data.get("citations")
    section_ratio = min(len(sections) / 3.0, 1.0) if isinstance(sections, list) else 0.0
    citation_ratio = min(len(citations) / 4.0, 1.0) if isinstance(citations, list) else 0.0
    score = (
        0.20 * float(nonempty("verdict"))
        + 0.20 * float(nonempty("thesis_digest"))
        + 0.30 * section_ratio
        + 0.20 * citation_ratio
        + 0.10 * float(nonempty("risk_disclosure"))
    )
    return _unit(score)


def compute_debate_metrics(
    transcript: Any = None,
    segments: Any = None,
    turns: Any = None,
    *,
    extra_round_threshold: float = _EXTRA_ROUND_DIVERGENCE,
    revision_threshold: float | None = None,
    **segment_values: Any,
) -> dict[str, Any]:
    """计算分歧度、改判解释、CIO 完整性与辩论质量（不修改输入）。

    参数通常只需传 ``transcript``；也可传六段 ``segments`` 字典/list 或
    ``turns`` 列表。``extra_round_threshold`` 是高未收敛分歧阈值；
    ``revision_threshold`` 默认为 None，即只按 signal/显式改判措辞识别改判，
    传入 0~1 的距离阈值可额外启用文本距离兜底。
    """
    store = _collect_turns(transcript, segments, turns, segment_values)

    r1 = _pair(store, 1)
    initial_available = r1 is not None
    initial = cosine_distance(r1[0].text, r1[1].text) if r1 else 0.0
    r1_count = int(_get(store, "bull", 1) is not None) + int(
        _get(store, "bear", 1) is not None)
    first_coverage = r1_count / 2.0

    final_round = _latest_pair_round(store)
    final_pair = _pair(store, final_round) if final_round is not None else None
    final_observed = final_pair is not None
    final = (cosine_distance(final_pair[0].text, final_pair[1].text)
             if final_pair else initial)

    if initial_available and final_observed and initial > _SIGNAL_EPS:
        convergence = _unit((initial - final) / initial)
        reduction = _unit(initial - final)
    else:
        convergence = 0.0
        reduction = 0.0

    r2_count = int(_get(store, "bull", 2) is not None) + int(
        _get(store, "bear", 2) is not None)
    r2_participation = r2_count / 2.0

    # 文本改判阈值可按次覆盖；signal 改判不受影响。
    required_revision = 0
    explained_revision = 0
    evaluable_r2 = 0
    for role in ("bull", "bear"):
        current = _get(store, role, 2)
        if current is None:
            continue
        previous = _get(store, role, 1)
        if previous is None:
            continue
        evaluable_r2 += 1
        if previous.signal is not None and current.signal is not None:
            changed = abs(current.signal - previous.signal) > _SIGNAL_EPS
        elif previous.text and current.text:
            changed = previous.text.strip() != current.text.strip() and (
                bool(_REVISION_RE.search(current.text))
                or (revision_threshold is not None
                    and cosine_distance(previous.text, current.text)
                    >= _unit(revision_threshold))
            )
        else:
            changed = False
        if changed:
            required_revision += 1
            if current.change_reason:
                explained_revision += 1
    has_revisions = required_revision > 0
    if evaluable_r2 == 0:
        reason_ratio = 0.0
    elif required_revision == 0:
        reason_ratio = 1.0
    else:
        reason_ratio = explained_revision / required_revision
    unexplained_ratio = (1.0 - reason_ratio) if has_revisions else 0.0

    analyst_available = _get(store, "analyst", 0) is not None
    cio_turn = _get(store, "cio", 0)
    cio_quality = _cio_completeness(cio_turn)

    segment_coverage = (
        float(analyst_available)
        + first_coverage * 2.0
        + r2_participation * 2.0
        + float(cio_turn is not None)
    ) / 6.0

    engagement = first_coverage * (0.5 + 0.5 * initial)
    score = _unit(
        0.25 * engagement
        + 0.20 * r2_participation
        + 0.20 * reason_ratio
        + 0.25 * cio_quality
        + 0.10 * convergence
    )
    penalty = _unit(
        0.25 * (1.0 - first_coverage)
        + 0.20 * (1.0 - r2_participation)
        + 0.20 * unexplained_ratio
        + 0.15 * (1.0 - cio_quality)
        + 0.10 * (0.0 if analyst_available else 1.0)
        + 0.10 * final
    )

    threshold = _unit(extra_round_threshold)
    reasons: list[str] = []
    if initial_available:
        if r2_participation < 1.0:
            reasons.append("missing_r2")
        if has_revisions and explained_revision < required_revision:
            reasons.append("missing_change_reason")
        if (final_observed and final >= threshold
                and convergence < _EXTRA_ROUND_MIN_SPEED):
            reasons.append("unresolved_divergence")

    return {
        "initial_divergence": _rounded(initial),
        "final_divergence": _rounded(final),
        "convergence_speed": _rounded(convergence),
        "divergence_reduction": _rounded(reduction),
        "change_reason_ratio": _rounded(reason_ratio),
        "first_round_coverage": _rounded(first_coverage),
        "first_round_engagement": _rounded(engagement),
        "r2_participation": _rounded(r2_participation),
        "cio_completeness": _rounded(cio_quality),
        "segment_coverage": _rounded(segment_coverage),
        "debate_score": _rounded(score),
        "confidence_penalty": _rounded(penalty),
        "adjusted_debate_score": _rounded(score * (1.0 - penalty)),
        "needs_extra_round": bool(reasons),
        "extra_round_reasons": reasons,
        "initial_pair_available": bool(initial_available),
        "final_pair_observed": bool(final_observed),
        "revision_required": bool(has_revisions),
        "cio_complete": bool(cio_quality >= 1.0 - 1e-9),
        "analyst_available": bool(analyst_available),
    }


# 常用同义入口。
calculate_debate_metrics = compute_debate_metrics
evaluate_debate = compute_debate_metrics
assess_debate = compute_debate_metrics
analyze_debate = compute_debate_metrics
debate_metrics = compute_debate_metrics


def debate_score(transcript: Any = None, segments: Any = None,
                 turns: Any = None, **kwargs: Any) -> float:
    """只返回 ``debate_score``；完整指标请用 :func:`compute_debate_metrics`。"""
    return float(compute_debate_metrics(transcript, segments, turns, **kwargs)
                 ["debate_score"])


def confidence_penalty(transcript: Any = None, segments: Any = None,
                       turns: Any = None, **kwargs: Any) -> float:
    """只返回 ``confidence_penalty`` 的便捷函数。"""
    return float(compute_debate_metrics(transcript, segments, turns, **kwargs)
                 ["confidence_penalty"])


__all__ = [
    "EMBEDDING_DIM",
    "assess_debate",
    "analyze_debate",
    "calculate_debate_metrics",
    "compute_debate_metrics",
    "confidence_penalty",
    "cosine_distance",
    "cosine_similarity",
    "debate_metrics",
    "debate_score",
    "embed_text",
    "evaluate_debate",
    "hash_embedding",
    "ngram_embedding",
    "text_distance",
]
