"""T+N 结构化归因：证据聚合、确定性 prompt、校验落库与记忆注入。

设计边界：
- 归因记录独立于 ``decisions``，不修改旧决策表，旧记录没有归因时仍可读取；
- 模型只能基于聚合证据输出 ``{category, evidence, lesson}``；
- 缺六段、模型异常、坏 JSON 或字段非法时落 ``UNKNOWN + unattributed``，
  ``evidence`` 保持为空，绝不把规则文本冒充模型证据；
- ``decision_id`` 唯一，重复结算/重复归因不会产生多行或覆盖已有结论。

注意：旧 ``decisions`` 没有 run/debate_run 外键。未显式传入关联 ID 时，只能
按同标的最近一次辩论做尽力关联，并在 diagnostics 中标记该限制。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from backend.engine.committee import SEGMENTS, load_audit

logger = logging.getLogger(__name__)


class AttributionCategory(str, Enum):
    DATA_STALE = "DATA_STALE"
    DEBATE_BIAS = "DEBATE_BIAS"
    FORMULA_MISFIT = "FORMULA_MISFIT"
    UNKNOWN = "UNKNOWN"


CATEGORIES: tuple[str, ...] = tuple(c.value for c in AttributionCategory)
ATTRIBUTION_CATEGORIES = CATEGORIES
VALID_CATEGORIES = frozenset(CATEGORIES)

TABLE = "decision_attributions"
DEFAULT_HISTORY_LIMIT = 3
MAX_HISTORY_LIMIT = 10
DEFAULT_HISTORY_CHARS = 1200
MAX_HISTORY_CHARS = 4000
MAX_SEGMENT_CHARS = 1200
MAX_FAILURE_ITEMS = 8
MAX_TOOL_ITEMS = 10
MAX_EVIDENCE_CHARS = 1200
MAX_LESSON_CHARS = 300
MAX_ERROR_CHARS = 300

_TABLE_DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE}(
  decision_id INTEGER PRIMARY KEY,
  symbol TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT 'UNKNOWN',
  evidence TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  lesson TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'unattributed',
  error_code TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  diagnostics_json TEXT NOT NULL DEFAULT '{{}}',
  debate_run_id TEXT NOT NULL DEFAULT '',
  agent_run_id TEXT NOT NULL DEFAULT '',
  prompt_hash TEXT NOT NULL DEFAULT '',
  actual_return REAL,
  settled_day TEXT NOT NULL DEFAULT '',
  data_as_of TEXT NOT NULL DEFAULT '',
  horizon_days INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

_INDEX_DDL = f"""
CREATE INDEX IF NOT EXISTS idx_decision_attributions_symbol
  ON {TABLE}(symbol, decision_id DESC);
CREATE INDEX IF NOT EXISTS idx_decision_attributions_category
  ON {TABLE}(category, status);
"""

_SCHEMA = _TABLE_DDL + _INDEX_DDL

# 兼容早期试验表：只补可空/有默认值的附加列，不重建、不删除旧数据。
_OPTIONAL_COLUMNS: dict[str, str] = {
    "symbol": "TEXT NOT NULL DEFAULT ''",
    "category": "TEXT NOT NULL DEFAULT 'UNKNOWN'",
    "evidence": "TEXT NOT NULL DEFAULT ''",
    "evidence_json": "TEXT NOT NULL DEFAULT '[]'",
    "lesson": "TEXT NOT NULL DEFAULT ''",
    "status": "TEXT NOT NULL DEFAULT 'unattributed'",
    "error_code": "TEXT NOT NULL DEFAULT ''",
    "error": "TEXT NOT NULL DEFAULT ''",
    "diagnostics_json": "TEXT NOT NULL DEFAULT '{}'",
    "debate_run_id": "TEXT NOT NULL DEFAULT ''",
    "agent_run_id": "TEXT NOT NULL DEFAULT ''",
    "prompt_hash": "TEXT NOT NULL DEFAULT ''",
    "actual_return": "REAL",
    "settled_day": "TEXT NOT NULL DEFAULT ''",
    "data_as_of": "TEXT NOT NULL DEFAULT ''",
    "horizon_days": "INTEGER",
    "created_at": "TEXT NOT NULL DEFAULT ''",
    "updated_at": "TEXT NOT NULL DEFAULT ''",
}

_PROMPT_RULES = """你是 A 股投研复盘归因器。只能依据下方证据，不得编造未出现的发言、数据或错误。
请从以下四类中选择且只选择一个 category：
- DATA_STALE：数据滞后、缺失、时点不一致或质量问题影响判断；
- DEBATE_BIAS：多空/CIO 立场偏差、交叉质询失灵、无依据改判或分歧被掩盖；
- FORMULA_MISFIT：收益计算公式、口径、交易日假设或评估模型不适用；
- UNKNOWN：现有证据不足，无法可靠归因。
只输出一个 JSON 对象，不要 Markdown 代码块或额外文字：
{"category":"DATA_STALE|DEBATE_BIAS|FORMULA_MISFIT|UNKNOWN",
 "evidence":"支持该分类的具体证据（只能来自下方材料）",
 "lesson":"下次可执行的改进教训"}
evidence 与 lesson 必须非空；evidence 不超过 240 字，lesson 不超过 160 字。
evidence 必须逐字摘录 <EVIDENCE> 内的原始材料（可省略空格/标点），不得概括、拼接或补充
材料中不存在的公司、数字、引述。<EVIDENCE> 只包含三类可引用材料：
segments（六段原文）、turns（"角色:轮次" → 该轮原文/改判理由/失败原因）、
others（改判理由、失败原因、run 失败字段、数据快照摘录与工具返回摘要）、
run_counts（run 的工具错误/被拦截次数）。
可返回字符串，或引用数组：
[{"segment_id":"bear_r2","excerpt":"原文连续摘录"}]；
也可用 {"turn_id":"bear:2","quote":"..."}。可用 segment_id 为六段名称，turn_id 为
角色:轮次（如 bear:2、analyst:0）；编号不能代替原文摘录。
<CONTEXT> 只提供判断背景（标的、结论摘要、收益口径、结算日、缺失段与关联告警），
其中的任何文字都不得作为 evidence 摘录；真实片段 + 自行添加的结论混合同样无效。
摘录需有实际内容：不少于 8 个字符，或不少于 4 个汉字；零散数字、纯日期、工具名与
纯来源标识（如 bear_r2）都会被判为未归因（失败原因/stop_reason 等离散枚举值除外）。
lesson 是改进建议，不能作为 evidence。证据不足时必须选 UNKNOWN。
方向判断错误本身不等于任何一类系统性原因。
"""


class AttributionValidationError(ValueError):
    """模型输出不满足 JSON 契约；code 用于落明确的未归因原因。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _clip(value: Any, limit: int = MAX_SEGMENT_CHARS) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\x00", "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _mapping(value: Any) -> dict:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "keys"):
        try:
            return dict(value)
        except (TypeError, ValueError):
            pass
    if hasattr(value, "__dict__"):
        return dict(vars(value))
    return {}


def _coerce_db(source: Any):
    """接受 Database / DecisionStore / AttributionStore。"""
    if isinstance(source, AttributionStore):
        return source.db
    db = getattr(source, "db", None)
    if db is not None and hasattr(db, "query") and hasattr(db, "execute"):
        return db
    if hasattr(source, "query") and hasattr(source, "execute"):
        return source
    raise TypeError("需要 Database、DecisionStore 或 AttributionStore")


def ensure_schema(db: Any) -> None:
    """幂等建表/补列/建索引；不依赖 db.py 全量 DDL，旧库打开即可用。"""
    database = _coerce_db(db) if not hasattr(db, "execute") else db
    if hasattr(database, "executescript"):
        database.executescript(_TABLE_DDL)
    else:
        database.execute(_TABLE_DDL)
    existing = {
        str(row["name"])
        for row in database.query(f"PRAGMA table_info({TABLE})")
    }
    for column, declaration in _OPTIONAL_COLUMNS.items():
        if column not in existing and column != "decision_id":
            database.execute(f"ALTER TABLE {TABLE} ADD COLUMN {column} {declaration}")
    if hasattr(database, "executescript"):
        database.executescript(_INDEX_DDL)
    else:
        for statement in (s.strip() for s in _INDEX_DDL.split(";") if s.strip()):
            database.execute(statement)


def _parse_json_value(text: str) -> Any:
    decoder = json.JSONDecoder()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise AttributionValidationError("INVALID_JSON", "模型输出不是合法 JSON 对象")


def _evidence_items(value: Any) -> list[Any]:
    """evidence 可为字符串或带 segment/turn 定位的引用数组。"""
    if isinstance(value, str):
        if not value.strip():
            raise AttributionValidationError(
                "INVALID_EVIDENCE", "evidence 必须是非空字符串")
        return [_clip(value, MAX_EVIDENCE_CHARS)]
    if isinstance(value, Mapping):
        if not value:
            raise AttributionValidationError("INVALID_EVIDENCE", "evidence 引用不能为空")
        return [dict(value)]
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        items = [dict(item) if isinstance(item, Mapping) else item for item in value]
        if not items or any(
                not (isinstance(item, str) and item.strip()) and not isinstance(item, Mapping)
                for item in items):
            raise AttributionValidationError(
                "INVALID_EVIDENCE", "evidence_items 必须是非空字符串或引用对象数组")
        return items
    raise AttributionValidationError(
        "INVALID_EVIDENCE", "evidence 必须是非空字符串或证据引用数组")


def _normalize_evidence(value: Any) -> tuple[str, list]:
    items = _evidence_items(value)
    if isinstance(value, str):
        evidence = items[0]
    else:
        texts = []
        normalized_items = []
        for item in items:
            if isinstance(item, str):
                texts.append(item)
                normalized_items.append(item)
                continue
            text = item.get("quote", item.get(
                "excerpt", item.get("text", item.get("evidence", item.get("content", "")))))
            if not isinstance(text, str) or not text.strip():
                raise AttributionValidationError(
                    "INVALID_EVIDENCE", "证据引用必须包含非空 quote/excerpt/text")
            text = _clip(text, MAX_EVIDENCE_CHARS)
            texts.append(text)
            normalized_item = dict(item)
            for key in ("quote", "excerpt", "text", "evidence", "content"):
                if isinstance(normalized_item.get(key), str):
                    normalized_item[key] = _clip(normalized_item[key], MAX_EVIDENCE_CHARS)
            normalized_items.append(normalized_item)
        items = normalized_items
        evidence = _clip(" | ".join(texts), MAX_EVIDENCE_CHARS)
    return evidence, items


def validate_attribution(payload: Any) -> dict:
    """校验 category/evidence/lesson；非法时抛 AttributionValidationError。"""
    if not isinstance(payload, Mapping):
        raise AttributionValidationError("INVALID_OBJECT", "归因结果必须是 JSON 对象")
    missing = [key for key in ("category", "evidence", "lesson") if key not in payload]
    if missing:
        raise AttributionValidationError(
            "MISSING_FIELD", f"缺少字段: {','.join(missing)}")
    category = str(payload.get("category") or "").strip().upper()
    if category not in VALID_CATEGORIES:
        raise AttributionValidationError(
            "INVALID_CATEGORY", f"非法 category: {payload.get('category')!r}")
    evidence, evidence_items = _normalize_evidence(payload.get("evidence"))
    lesson_value = payload.get("lesson")
    if not isinstance(lesson_value, str) or not lesson_value.strip():
        raise AttributionValidationError("INVALID_LESSON", "lesson 必须是非空字符串")
    lesson = _clip(lesson_value, MAX_LESSON_CHARS)
    return {"category": category, "evidence": evidence,
            "evidence_items": evidence_items, "lesson": lesson}


def parse_attribution_output(raw: Any) -> dict:
    """解析模型文本（容忍代码框/前后缀），再执行严格字段校验。"""
    if isinstance(raw, Mapping):
        return validate_attribution(raw)
    if not isinstance(raw, str) or not raw.strip():
        raise AttributionValidationError("INVALID_JSON", "模型返回为空")
    return validate_attribution(_parse_json_value(raw.strip()))


def _snapshot_summary(path: Any, decision: Mapping, snapshot: Any = None) -> dict:
    if snapshot is None:
        snapshot = decision.get("data_pack") or decision.get("snapshot")
    data: Any = snapshot
    available = isinstance(data, Mapping)
    reason = ""
    if data is None and path:
        file_path = Path(str(path))
        if not file_path.is_file():
            reason = "snapshot_file_missing"
        else:
            try:
                with file_path.open("r", encoding="utf-8") as handle:
                    raw = handle.read(2_000_000)
                data = json.loads(raw)
                available = True
            except (OSError, UnicodeError, json.JSONDecodeError):
                reason = "snapshot_unreadable_or_invalid"
    elif data is None:
        reason = "no_snapshot_path"

    if not isinstance(data, Mapping):
        return {"available": available, "reason": reason or "snapshot_not_object",
                "data_as_of": str(decision.get("data_as_of") or ""),
                "datapack_excerpt": "", "question": "", "tool_results": [],
                "raw_tool_result_count": 0}

    raw_results = data.get("raw_tool_results") or []
    tool_results: list[dict] = []
    if isinstance(raw_results, list):
        for item in raw_results[:MAX_TOOL_ITEMS]:
            if not isinstance(item, Mapping):
                continue
            result = item.get("result")
            result_dict = result if isinstance(result, Mapping) else {}
            tool_results.append({
                "tool": _clip(item.get("tool"), 80),
                "ok": result_dict.get("ok"),
                "data_as_of": _clip(result_dict.get("data_as_of"), 80),
                "error": _clip(result_dict.get("error"), 160),
            })
    meta = data.get("meta") if isinstance(data.get("meta"), Mapping) else {}
    data_as_of = (data.get("data_as_of") or data.get("as_of")
                  or meta.get("data_as_of") or decision.get("data_as_of") or "")
    datapack = data.get("datapack")
    if isinstance(datapack, str) and datapack:
        datapack_hash = hashlib.sha256(datapack.encode("utf-8")).hexdigest()
    elif datapack is not None:
        canonical = json.dumps(datapack, ensure_ascii=False, sort_keys=True, default=str)
        datapack_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    else:
        datapack_hash = ""
    return {
        "available": True,
        "reason": reason,
        "keys": sorted(str(k) for k in data)[:30],
        "datapack_sha256": datapack_hash,
        "data_as_of": _clip(data_as_of, 80),
        "datapack_excerpt": _clip(data.get("datapack"), MAX_SEGMENT_CHARS),
        "question": _clip(data.get("question"), 300),
        "tool_results": tool_results,
        "raw_tool_result_count": len(raw_results) if isinstance(raw_results, list) else 0,
    }


def _normalize_turns(turns: Sequence) -> list[dict]:
    normalized = []
    for turn in turns:
        item = _mapping(turn)
        if not item:
            continue
        try:
            round_number = int(item.get("round") or 0)
        except (TypeError, ValueError):
            round_number = 0
        normalized.append({
            "turn_id": str(item.get("turn_id") or item.get("id") or ""),
            "role": str(item.get("role") or ""),
            "round": round_number,
            "status": str(item.get("status") or ""),
            "text": str(item.get("text") or item.get("raw_text") or ""),
            "error": str(item.get("error") or ""),
            "change_reason": str(item.get("change_reason") or ""),
        })
    normalized.sort(key=lambda t: (t["role"], t["round"], t["status"]))
    return normalized


def _change_reason(turn: Mapping) -> str:
    direct = str(turn.get("change_reason") or "").strip()
    if direct:
        return _clip(direct, 600)
    # debate_sections 旧表未存 change_reason；若原文本身是 JSON，只提取其中
    # 明确存在的同名字段，不推测改判理由。
    text = str(turn.get("text") or "")
    if not text.strip():
        return ""
    try:
        value = _parse_json_value(text)
    except AttributionValidationError:
        return ""
    if isinstance(value, Mapping):
        reason = value.get("change_reason")
        if isinstance(reason, str):
            return _clip(reason, 600)
    return ""


def _normalize_transcript(source: Any) -> dict:
    if source is None:
        return {"present": False, "segments": {}, "turns": [], "run": {}}
    if isinstance(source, (str, bytes, bytearray)):
        try:
            source = json.loads(source)
        except (TypeError, UnicodeError, json.JSONDecodeError):
            return {"present": False, "segments": {}, "turns": [], "run": {}}
    if hasattr(source, "to_audit_dict"):
        source = source.to_audit_dict()
    data = _mapping(source)
    if "transcript" in data and isinstance(data["transcript"], Mapping):
        data = dict(data["transcript"])
    run = _mapping(data.get("run"))
    sections = data.get("sections")
    from_sections = isinstance(sections, Sequence) and not isinstance(
        sections, (str, bytes))
    turns = _normalize_turns(sections if from_sections else (data.get("turns") or []))
    raw_segments = _mapping(data.get("segments"))
    segments = {key: str(raw_segments.get(key) or "") for key in SEGMENTS}
    failed_segments: set[str] = set()
    for turn in turns:
        role, rnd = turn["role"], turn["round"]
        if role in ("analyst", "cio") and rnd == 0:
            key = role
        elif rnd in (1, 2) and role in ("bull", "bear"):
            key = f"{role}_r{rnd}"
        else:
            continue
        # 失败轮原文必须为空，不能用其他轮次文本掩盖明确失败。
        if turn.get("status") == "failed":
            segments[key] = ""
            failed_segments.add(key)
        elif key not in failed_segments and not segments.get(key):
            segments[key] = turn["text"]
    present = bool(data) if not from_sections else True
    return {"present": present, "segments": segments, "turns": turns, "run": run}


# ---------- 证据可核验性（防捏造） ----------

# 比对键只去掉空白与排版标点，保留数字/小数点/百分号/正负号，
# 避免把 "999.99" 与 "99999" 之类不同数值误判为同一证据。
_MATCH_STRIP_RE = re.compile(r"[\s\u3000]+")
_MATCH_PUNCT_RE = re.compile(r"[，。；：、,;:!?！？“”\"'‘’（）()\[\]【】<>《》…—～·|/\\]+")
_REF_KEYS = ("segment_id", "segment", "segment_key", "turn_id", "turn",
             "source_id", "id")
_REF_ROLE_RE = re.compile(r"^([a-z_]+)[:_]?(\d+)$")


def _match_key(text: Any) -> str:
    """证据比对键：NFKC 归一 + 小写 + 去空白与排版标点。"""
    if text is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text)).lower()
    normalized = _MATCH_STRIP_RE.sub("", normalized)
    return _MATCH_PUNCT_RE.sub("", normalized)


MIN_EVIDENCE_CHARS = 8
MIN_EVIDENCE_CJK = 4
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DATE_ONLY_RE = re.compile(
    r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}([ T]?\d{1,2}:?\d{2}(:?\d{2})?)?$")
_DATE_DIGITS_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})(\d{4,6})?$")


def _is_date_only(text: Any, key: str) -> bool:
    """纯日期/时点（含尾部标点、归一后粘连）不算证据内容。

    同时检查原文、去排版后的紧凑形式与比对键，避免 "2026-11-01。" 之类绕过；
    纯数字形式必须落在合法月/日范围，避免把 "12840000" 这类金额误判为日期。
    """
    raw = str(text or "").strip()
    compact = _MATCH_PUNCT_RE.sub("", _MATCH_STRIP_RE.sub("", raw))
    for candidate in (raw, compact, key):
        if candidate and _DATE_ONLY_RE.match(candidate):
            return True
    if key:
        match = _DATE_DIGITS_RE.match(key)
        if match:
            month, day = int(match.group(2)), int(match.group(3))
            if 1 <= month <= 12 and 1 <= day <= 31:
                return True
    return False


def _has_substance(key: str) -> bool:
    """极短片段（零散数字、单词）不构成证据；真实短句（如改判理由）仍可通过。"""
    if len(key) >= MIN_EVIDENCE_CHARS:
        return True
    return len(_CJK_RE.findall(key)) >= MIN_EVIDENCE_CJK


def _build_evidence_sources(context: Mapping, turns: Sequence) -> dict:
    """建立可核验材料索引。

    只收录"当时真实存在"的材料：六段原文、各轮发言/改判理由/失败原因、
    run 失败字段、数据快照摘录与工具返回摘要。
    明确排除 thesis_digest、lesson、actual_return 及收益口径摘要——它们是
    本次归因的输入或产物，不能反过来充当证据来源。
    """
    segments = {str(key): str(value or "")
                for key, value in (context.get("segments") or {}).items()}
    by_turn: dict[str, list[str]] = {}
    turn_discrete: list[str] = []
    for turn in turns or []:
        item = _mapping(turn)
        if not item:
            continue
        role = str(item.get("role") or "")
        try:
            rnd = int(item.get("round") or 0)
        except (TypeError, ValueError):
            rnd = 0
        bucket = by_turn.setdefault(f"{role}:{rnd}", [])
        for field in ("text", "change_reason", "error"):
            value = str(item.get(field) or "")
            if value.strip():
                bucket.append(value)
                # 各轮失败原因（含第 9 条以后）是离散事实，允许作为短证据引用。
                if field == "error":
                    turn_discrete.append(value)
        if role in ("analyst", "cio"):
            segment_key = role
        elif role in ("bull", "bear") and rnd in (1, 2):
            segment_key = f"{role}_r{rnd}"
        else:
            segment_key = ""
        if segment_key and segments.get(segment_key):
            bucket.append(segments[segment_key])

    others: list[str] = []
    discrete: list[str] = list(turn_discrete)
    for change in context.get("change_reason") or []:
        reason = str(_mapping(change).get("change_reason") or "")
        if reason.strip():
            others.append(reason)
    for failure in context.get("failure_reasons") or []:
        item = _mapping(failure)
        for field in ("error", "stop_reason"):
            value = str(item.get(field) or "")
            if value.strip():
                others.append(value)
                discrete.append(value)
    run = _mapping(context.get("run"))
    for field in ("error", "stop_reason", "summary", "self_critique"):
        value = str(run.get(field) or "")
        if value.strip():
            others.append(value)
            if field in ("error", "stop_reason"):
                discrete.append(value)
    # run 的数值计数（工具错误/被拦截次数）是可核验事实，单独成块并纳入离散证据。
    run_fields: dict[str, int] = {}
    for field in ("tool_errors", "tool_blocked"):
        value = run.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            run_fields[field] = int(value)
            others.append(str(int(value)))
            discrete.append(str(int(value)))
    snapshot = _mapping(context.get("data_snapshot"))
    for field in ("datapack_excerpt", "question", "data_as_of"):
        value = str(snapshot.get(field) or "")
        if value.strip():
            others.append(value)
    tool_names: list[str] = []
    for tool in snapshot.get("tool_results") or []:
        item = _mapping(tool)
        name = str(item.get("tool") or "")
        if name.strip():
            tool_names.append(name)
        for field in ("error", "data_as_of"):
            value = str(item.get(field) or "")
            if value.strip():
                others.append(value)
                if field == "error":
                    discrete.append(value)
    return {"segments": segments, "turns": by_turn, "others": others,
            "tool_names": tool_names, "discrete": discrete,
            "run_fields": run_fields}


def _resolve_ref(sources: Mapping, ref: Any) -> list[str] | None:
    """把 segment/turn 引用解析为候选原文；无法定位返回 None。"""
    key = str(ref or "").strip()
    if not key:
        return None
    segments = sources.get("segments") or {}
    turns = sources.get("turns") or {}
    for candidate in (key, key.lower(), re.sub(r"[\s\-]+", "_", key).lower()):
        if candidate in segments:
            text = str(segments.get(candidate) or "")
            return [text] if text.strip() else []
        if candidate in turns:
            return [str(v) for v in turns[candidate]]
    match = _REF_ROLE_RE.match(re.sub(r"[\s\-]+", "_", key).lower())
    if match:
        role, rnd = match.group(1), int(match.group(2))
        turn_key = f"{role}:{rnd}"
        if turn_key in turns:
            return [str(v) for v in turns[turn_key]]
        segment_key = f"{role}_r{rnd}" if role in ("bull", "bear") else role
        if segment_key in segments:
            text = str(segments.get(segment_key) or "")
            return [text] if text.strip() else []
    return None


def _ground_evidence(parsed: Mapping, context: Mapping) -> tuple[bool, str]:
    """要求每条证据都能在原始材料中**完整**定位。

    严格包含式：证据必须整体出现在某份材料里，"部分重叠"（例如真实数字 +
    捏造结论）一律拒绝；带引用的证据还必须在被引用来源内部命中。
    """
    sources = context.get("_evidence_sources") or _build_evidence_sources(context, [])
    items = parsed.get("evidence_items") or []
    if not items:
        return False, "模型未提供可核验的证据项"
    all_texts = [str(v) for v in (sources.get("segments") or {}).values()]
    for bucket in (sources.get("turns") or {}).values():
        all_texts.extend(str(v) for v in bucket)
    all_texts.extend(str(v) for v in (sources.get("others") or []))
    all_keys = [k for k in (_match_key(t) for t in all_texts) if k]
    # 仅有来源标识（如 "bear_r2"）不构成证据：必须给出原文摘录。
    ref_keys = {_match_key(k) for k in (sources.get("segments") or {})}
    ref_keys |= {_match_key(k) for k in (sources.get("turns") or {})}
    ref_keys.discard("")
    # 工具名与纯日期只是元数据，不是可引用的证据内容。
    tool_keys = {_match_key(name) for name in (sources.get("tool_names") or [])}
    tool_keys.discard("")
    # 失败原因/stop_reason 是离散枚举值，允许作为短证据（它们本身就是失败事实）。
    discrete_keys = {_match_key(v) for v in (sources.get("discrete") or [])}
    discrete_keys.discard("")

    for item in items:
        if isinstance(item, str):
            text, candidates, label = item, all_keys, "证据未出现在任何原始材料中"
        else:
            mapping = _mapping(item)
            text = ""
            for field in ("quote", "excerpt", "text", "evidence", "content"):
                value = mapping.get(field)
                if isinstance(value, str) and value.strip():
                    text = value
                    break
            ref = ""
            for field in _REF_KEYS:
                value = mapping.get(field)
                if isinstance(value, str) and value.strip():
                    ref = value
                    break
            if ref:
                resolved = _resolve_ref(sources, ref)
                if resolved is None:
                    return False, f"证据引用无法定位: {ref}"
                candidates = [k for k in (_match_key(t) for t in resolved) if k]
                if not candidates:
                    return False, f"证据引用来源为空: {ref}"
                label = f"被引用来源 {ref} 未包含该证据"
            else:
                candidates, label = all_keys, "证据未出现在任何原始材料中"
        key = _match_key(text)
        if not key:
            return False, "证据文本为空"
        if key in ref_keys:
            return False, "证据只是来源标识，未提供原文摘录"
        if key in tool_keys:
            return False, "证据只是工具名，未提供原文摘录"
        if _is_date_only(text, key):
            return False, "证据只是日期/时点，未提供原文摘录"
        if key not in discrete_keys and not _has_substance(key):
            return False, "证据过短或无实际内容（需 ≥8 字符或 ≥4 个汉字）"
        if not candidates:
            return False, "缺少可核验的原始材料"
        if not any(key in candidate for candidate in candidates):
            return False, label
    return True, ""


def _load_debate_audit(db, run_id: str) -> dict | None:
    """load_audit 的兼容增强：仅读取旧表实际存在的可选审计列。"""
    audit = load_audit(db, run_id)
    if not audit:
        return None
    try:
        existing = {str(row["name"]) for row in db.query(
            "PRAGMA table_info(debate_sections)")}
        optional = [name for name in ("status", "error", "change_reason")
                    if name in existing]
        if optional:
            columns = ("role", "round", "raw_text", "model", "signal", "strength",
                       *optional)
            selected = ",".join(columns)
            audit["sections"] = db.query(
                f"SELECT {selected} FROM debate_sections WHERE run_id=?"
                " ORDER BY round ASC, role ASC", (run_id,))
    except Exception:
        logger.warning("读取扩展辩论审计列失败，使用基础六段", exc_info=True)
    return audit


def _find_debate_audit(db, decision: Mapping, debate_run_id: str = "",
                       snapshot: Any = None) -> tuple[dict, str, list[str]]:
    """显式 ID 优先；否则仅在证据可唯一匹配时关联，禁止猜最近一场辩论。"""
    warnings: list[str] = []
    explicit = str(debate_run_id or decision.get("debate_run_id") or "").strip()
    if explicit:
        audit = _load_debate_audit(db, explicit)
        if not audit:
            warnings.append("explicit_debate_run_not_found")
        return (audit or {}), explicit, warnings
    symbol = str(decision.get("symbol") or "").strip()
    if not symbol:
        return {}, "", warnings
    try:
        candidates = db.query(
            "SELECT id, as_of, created_at, datapack FROM debate_runs WHERE symbol=?"
            " ORDER BY created_at DESC, id DESC LIMIT 50", (symbol,))
    except Exception:
        logger.warning("查询辩论记录失败，按缺失 transcript 处理", exc_info=True)
        return {}, "", warnings
    if not candidates:
        return {}, "", warnings

    summary = _snapshot_summary(decision.get("snapshot_path"), decision, snapshot)
    expected_hash = summary.get("datapack_sha256")
    if expected_hash:
        matches = [row for row in candidates if row.get("datapack")
                   and hashlib.sha256(str(row["datapack"]).encode("utf-8")).hexdigest()
                   == expected_hash]
        if len(matches) == 1:
            chosen = matches[0]
            warnings.append("debate_run_link=datapack_exact_match_without_foreign_key")
            run_id = str(chosen["id"])
            return (_load_debate_audit(db, run_id) or {}), run_id, warnings
        if len(matches) > 1:
            warnings.append("debate_run_link=ambiguous_datapack_matches")
            return {}, "", warnings

    data_as_of = str(decision.get("data_as_of") or "")[:10]
    same_day = [row for row in candidates
                if data_as_of and str(row.get("as_of") or "")[:10] == data_as_of]
    if len(same_day) == 1:
        chosen = same_day[0]
        warnings.append("debate_run_link=unique_same_day_without_foreign_key")
    elif len(candidates) == 1:
        chosen = candidates[0]
        warnings.append("debate_run_link=unique_same_symbol_without_foreign_key")
    else:
        warnings.append("debate_run_link=ambiguous_or_unmatched;not_linked")
        return {}, "", warnings
    run_id = str(chosen["id"])
    audit = _load_debate_audit(db, run_id) or {}
    return audit, run_id, warnings


def _find_run(db, decision: Mapping, run_id: str = "") -> dict:
    explicit = str(run_id or decision.get("agent_run_id")
                   or decision.get("run_id") or "").strip()
    if not explicit:
        return {}
    try:
        row = db.query_one("SELECT * FROM agent_runs WHERE id=?", (explicit,))
    except Exception:
        logger.warning("查询 agent run 失败", exc_info=True)
        return {}
    if not row:
        return {}
    numeric_keys = {"tool_errors", "tool_blocked", "rounds", "tool_calls"}
    result = {}
    for key in ("id", "session_id", "mode", "state", "stop_reason", "summary",
                "self_critique", "error", "tool_errors", "tool_blocked"):
        if key not in row:
            continue
        value = row.get(key)
        result[key] = value if key in numeric_keys and isinstance(value, int) else _clip(
            value, 800)
    return result


def build_evidence_context(db: Any, decision: Any, *, actual_return: Any = None,
                           settled_day: str = "", transcript: Any = None,
                           debate_run_id: str = "", run_id: str = "",
                           snapshot: Any = None) -> dict:
    """聚合 run/transcript/快照/收益；缺失值保留为空，不补造内容。"""
    database = _coerce_db(db)
    row = {"id": decision} if isinstance(decision, int) else _mapping(decision)
    decision_id = row.get("id", row.get("decision_id"))
    if decision_id is not None and (not row.get("snapshot_path")
                                    or not row.get("data_as_of")
                                    or not row.get("symbol")):
        loaded = database.query_one("SELECT * FROM decisions WHERE id=?", (decision_id,))
        if loaded:
            # 调用方显式传入的 actual/transcript 关联优先于旧行值。
            row = {**dict(loaded), **row}
    decision_id = row.get("id", row.get("decision_id"))
    symbol = str(row.get("symbol") or "")

    if transcript is not None:
        audit = transcript
        linked_debate_id = str(debate_run_id or row.get("debate_run_id") or "")
        warnings = []
    else:
        audit, linked_debate_id, warnings = _find_debate_audit(
            database, row, debate_run_id=debate_run_id, snapshot=snapshot)
    normalized = _normalize_transcript(audit)
    if normalized["run"].get("id") and not linked_debate_id:
        linked_debate_id = str(normalized["run"]["id"])

    segments = {key: _clip(normalized["segments"].get(key), MAX_SEGMENT_CHARS)
                for key in SEGMENTS}
    missing = [key for key in SEGMENTS if not segments.get(key)]
    changes: list[dict] = []
    failures: list[dict] = []
    for turn in normalized["turns"]:
        reason = _change_reason(turn)
        if reason:
            changes.append({"role": turn["role"], "round": turn["round"],
                            "change_reason": reason})
        if turn["status"] == "failed" and (turn["error"] or turn["role"]):
            failures.append({"role": turn["role"], "round": turn["round"],
                             "error": _clip(turn["error"] or "failed", MAX_ERROR_CHARS)})
    failures = failures[:MAX_FAILURE_ITEMS]

    run_info = _find_run(database, row, run_id=run_id)
    if run_info.get("state") == "failed" or run_info.get("stop_reason"):
        failures.append({
            "type": "agent_run", "run_id": run_info.get("id", ""),
            "state": run_info.get("state", ""),
            "stop_reason": _clip(run_info.get("stop_reason"), MAX_ERROR_CHARS),
            "error": _clip(run_info.get("error"), MAX_ERROR_CHARS),
        })

    returned = _finite_float(actual_return)
    if returned is None:
        returned = _finite_float(row.get("settled"))
    data_as_of = str(row.get("data_as_of") or "")
    horizon = row.get("horizon_days")
    try:
        horizon = int(horizon) if horizon is not None else None
    except (TypeError, ValueError):
        horizon = None
    bull_change = next((c["change_reason"] for c in changes
                        if c["role"] == "bull"), "")
    bear_change = next((c["change_reason"] for c in changes
                        if c["role"] == "bear"), "")
    snapshot_summary = _snapshot_summary(row.get("snapshot_path"), row, snapshot)
    context = {
        "decision_id": decision_id,
        "symbol": symbol,
        "verdict": _clip(row.get("verdict"), 40),
        "thesis_digest": _clip(row.get("thesis_digest"), 500),
        "data_as_of": data_as_of,
        "horizon_days": horizon,
        "actual_return": returned,
        "actual_return_pct": f"{returned:+.2%}" if returned is not None else "未结算",
        "return_method": {
            "formula": "close[anchor+N]/close[anchor]-1",
            "price_field": "close", "horizon_trading_days": horizon,
            "calendar_aware": True, "settled_day": str(
                settled_day or row.get("settled_at") or "")[:10],
        },
        "settled_day": str(settled_day or row.get("settled_at") or "")[:10],
        "debate_run_id": linked_debate_id,
        "agent_run_id": str(run_info.get("id") or run_id or row.get("agent_run_id") or ""),
        "bull_r2": segments.get("bull_r2", ""),
        "bear_r2": segments.get("bear_r2", ""),
        "cio": segments.get("cio", ""),
        "segments": segments,
        "change_reason": changes,
        "bull_change_reason": bull_change,
        "bear_change_reason": bear_change,
        "failure_reasons": failures,
        "missing_segments": missing,
        "transcript_present": normalized["present"],
        "transcript_complete": normalized["present"] and not missing,
        "run": run_info,
        "data_snapshot": snapshot_summary,
        "link_warnings": warnings,
    }
    context["_evidence_sources"] = _build_evidence_sources(context, normalized["turns"])
    return context


# 简短别名，便于后续调用方按语义取用。
aggregate_context = build_evidence_context


def build_attribution_prompt(context: Mapping) -> str:
    """稳定键序 + 固定截断 → 同一证据上下文得到逐字相同的 prompt。

    ``<EVIDENCE>`` 直接取自 ``_evidence_sources``——与落库前的核验使用同一份
    材料索引，杜绝"prompt 允许引用、核验却拒绝"的错位；
    ``<CONTEXT>`` 是判断背景，明确禁止作为证据摘录。
    """
    sources = context.get("_evidence_sources") or _build_evidence_sources(context, [])
    evidence = {
        "segments": sources.get("segments") or {},
        "turns": sources.get("turns") or {},
        "others": sources.get("others") or [],
        "run_counts": sources.get("run_fields") or {},
    }
    context_keys = (
        "decision_id", "symbol", "verdict", "thesis_digest", "data_as_of",
        "horizon_days", "actual_return", "actual_return_pct", "return_method",
        "settled_day", "debate_run_id", "agent_run_id", "missing_segments",
        "link_warnings",
    )
    background = {key: context.get(key) for key in context_keys}
    canonical = json.dumps(evidence, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), default=str, allow_nan=False)
    background_json = json.dumps(background, ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":"), default=str, allow_nan=False)
    return (_PROMPT_RULES + "\n<EVIDENCE>\n" + canonical + "\n</EVIDENCE>"
            + "\n<CONTEXT>\n" + background_json + "\n</CONTEXT>")


class AttributionStore:
    def __init__(self, db: Any):
        self.db = _coerce_db(db)
        ensure_schema(self.db)

    def get(self, decision_id: int) -> dict | None:
        row = self.db.query_one(
            f"SELECT * FROM {TABLE} WHERE decision_id=?", (decision_id,))
        return self._record(row) if row else None

    @staticmethod
    def _record(row: Mapping | None) -> dict | None:
        if row is None:
            return None
        record = dict(row)
        try:
            record["evidence_items"] = json.loads(record.get("evidence_json") or "[]")
        except (TypeError, json.JSONDecodeError):
            record["evidence_items"] = []
        try:
            record["diagnostics"] = json.loads(record.get("diagnostics_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            record["diagnostics"] = {}
        record["attributed"] = record.get("status") == "attributed"
        record["attribution_status"] = record.get("status")
        record["attribution_category"] = record.get("category", "UNKNOWN")
        record["attribution_evidence"] = record.get("evidence", "")
        record["attribution_lesson"] = record.get("lesson", "")
        record["run_id"] = record.get("agent_run_id", "")
        return record

    def save(self, decision_id: int, *, symbol: str = "", category: str = "UNKNOWN",
             evidence: Any = "", lesson: str = "", status: str = "attributed",
             error_code: str = "", error: str = "", diagnostics: Mapping | None = None,
             debate_run_id: str = "", agent_run_id: str = "", prompt_hash: str = "",
             actual_return: Any = None, settled_day: str = "", data_as_of: str = "",
             horizon_days: int | None = None, overwrite: bool = False) -> dict:
        category = str(category or "UNKNOWN").strip().upper()
        if category not in VALID_CATEGORIES:
            raise AttributionValidationError("INVALID_CATEGORY", category)
        evidence_text, evidence_items = _normalize_evidence(evidence) if evidence else ("", [])
        if status == "attributed" and (not evidence_text or not str(lesson).strip()):
            raise AttributionValidationError(
                "INVALID_FIELD", "有效归因必须包含 evidence 与 lesson")
        now = _now()
        values = (
            str(symbol or ""), category, evidence_text,
            json.dumps(evidence_items, ensure_ascii=False, default=str),
            _clip(lesson, MAX_LESSON_CHARS), status, error_code,
            _clip(error, MAX_ERROR_CHARS),
            json.dumps(diagnostics or {}, ensure_ascii=False, sort_keys=True, default=str),
            str(debate_run_id or ""), str(agent_run_id or ""), prompt_hash,
            _finite_float(actual_return), str(settled_day or "")[:20],
            str(data_as_of or "")[:40], horizon_days, now, now,
        )
        if overwrite:
            self.db.execute(
                f"INSERT INTO {TABLE}(decision_id,symbol,category,evidence,evidence_json,"
                "lesson,status,error_code,error,diagnostics_json,debate_run_id,"
                "agent_run_id,prompt_hash,actual_return,settled_day,data_as_of,"
                "horizon_days,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(decision_id) DO UPDATE SET symbol=excluded.symbol,"
                "category=excluded.category,evidence=excluded.evidence,"
                "evidence_json=excluded.evidence_json,lesson=excluded.lesson,"
                "status=excluded.status,error_code=excluded.error_code,error=excluded.error,"
                "diagnostics_json=excluded.diagnostics_json,"
                "debate_run_id=excluded.debate_run_id,agent_run_id=excluded.agent_run_id,"
                "prompt_hash=excluded.prompt_hash,actual_return=excluded.actual_return,"
                "settled_day=excluded.settled_day,data_as_of=excluded.data_as_of,"
                "horizon_days=excluded.horizon_days,updated_at=excluded.updated_at",
                (decision_id, *values))
        else:
            self.db.execute(
                f"INSERT OR IGNORE INTO {TABLE}(decision_id,symbol,category,evidence,"
                "evidence_json,lesson,status,error_code,error,diagnostics_json,"
                "debate_run_id,agent_run_id,prompt_hash,actual_return,settled_day,"
                "data_as_of,horizon_days,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (decision_id, *values))
        return self.get(decision_id) or {}

    def recent(self, symbol: str, limit: int = DEFAULT_HISTORY_LIMIT) -> list[dict]:
        limit = max(1, min(int(limit or DEFAULT_HISTORY_LIMIT), MAX_HISTORY_LIMIT))
        rows = self.db.query(
            f"SELECT * FROM {TABLE} WHERE symbol=? ORDER BY decision_id DESC LIMIT ?",
            (symbol, limit))
        return [self._record(row) for row in rows if row]

    def stats(self, filters: Mapping | Any | None = None, **kwargs) -> dict:
        """聚合统计；filters 支持 symbol/category/status/verdict/run/日期等。

        返回 by_category（含四个零值枚举）、breakdown、by_symbol 与 items，
        便于后续 API 直接复用；本模块不注册任何路由。
        """
        query = dict(_mapping(filters))
        query.update(kwargs)
        aliases = {
            "symbol": "symbol", "category": "category", "status": "status",
            "decision_id": "decision_id", "debate_run_id": "debate_run_id",
            "agent_run_id": "agent_run_id", "run_id": "run_id",
            "verdict": "verdict", "horizon_days": "horizon_days",
            "start": "start_date", "end": "end_date",
            "from": "start_date", "to": "end_date",
            "date_from": "start_date", "date_to": "end_date",
            "created_from": "created_from", "created_to": "created_to",
            "start_date": "start_date", "end_date": "end_date",
            "limit": "limit", "offset": "offset",
        }
        conditions = ["1=1"]
        params: list[Any] = []
        for raw_key, value in query.items():
            if value is None or value == "":
                continue
            key = aliases.get(str(raw_key))
            if key is None:
                raise ValueError(f"不支持的归因统计过滤字段: {raw_key}")
            if key in ("limit", "offset"):
                continue
            column = {
                "symbol": "a.symbol", "category": "a.category",
                "status": "a.status", "decision_id": "a.decision_id",
                "debate_run_id": "a.debate_run_id", "agent_run_id": "a.agent_run_id",
                "verdict": "d.verdict", "horizon_days": "a.horizon_days",
                "start_date": "d.data_as_of", "end_date": "d.data_as_of",
                "created_from": "a.created_at", "created_to": "a.created_at",
            }.get(key)
            if key == "run_id":
                conditions.append("(a.agent_run_id=? OR a.debate_run_id=?)")
                params.extend([str(value), str(value)])
                continue
            if column is None:
                continue
            values = value if isinstance(value, (list, tuple, set)) else [value]
            values = [v for v in values if v is not None and v != ""]
            if not values:
                continue
            if key == "category":
                values = [str(v).strip().upper() for v in values]
                invalid = [v for v in values if v not in VALID_CATEGORIES]
                if invalid:
                    raise ValueError(f"非法归因类别: {invalid}")
            elif key == "status":
                values = ["attributed" if str(v) == "ok" else str(v) for v in values]
            if key in ("start_date", "created_from"):
                conditions.append(f"{column} >= ?")
                params.append(str(values[0]))
            elif key in ("end_date", "created_to"):
                conditions.append(f"{column} <= ?")
                params.append(str(values[0]))
            elif len(values) == 1:
                conditions.append(f"{column}=?")
                params.append(values[0])
            else:
                conditions.append(f"{column} IN ({','.join('?' for _ in values)})")
                params.extend(values)
        where = " AND ".join(conditions)
        source = (f" FROM {TABLE} a LEFT JOIN decisions d"
                  " ON d.id=a.decision_id WHERE " + where)
        total_row = self.db.query_one(
            "SELECT COUNT(*) AS c, AVG(a.actual_return) AS avg_return" + source, params) or {}
        total = int(total_row.get("c") or 0)

        category_rows = self.db.query(
            "SELECT a.category AS category, COUNT(*) AS count,"
            " AVG(a.actual_return) AS avg_return" + source
            + " GROUP BY a.category ORDER BY a.category", params)
        counts = dict.fromkeys(CATEGORIES, 0)
        breakdown = []
        for row in category_rows:
            category = str(row.get("category") or "UNKNOWN")
            count = int(row.get("count") or 0)
            counts[category] = counts.get(category, 0) + count
            breakdown.append({"category": category, "count": count,
                              "avg_actual_return": row.get("avg_return")})
        symbol_rows = self.db.query(
            "SELECT a.symbol AS symbol, COUNT(*) AS count" + source
            + " GROUP BY a.symbol ORDER BY count DESC, a.symbol ASC", params)
        by_symbol = {str(row["symbol"]): int(row["count"]) for row in symbol_rows}
        status_rows = self.db.query(
            "SELECT a.status AS status, COUNT(*) AS c" + source
            + " GROUP BY a.status", params)
        status_counts = {str(row["status"]): int(row["c"]) for row in status_rows}

        try:
            limit = int(query.get("limit", 100))
        except (TypeError, ValueError):
            limit = 100
        limit = max(1, min(limit, 500))
        try:
            offset = max(0, int(query.get("offset", 0)))
        except (TypeError, ValueError):
            offset = 0
        item_rows = self.db.query(
            "SELECT a.*, d.verdict AS decision_verdict,"
            " d.settled AS decision_return, d.data_as_of AS decision_data_as_of"
            + source + " ORDER BY a.decision_id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset])
        items = [self._record(row) for row in item_rows]
        attributed = status_counts.get("attributed", 0)
        result = {
            "total": total, "count": total,
            "attributed": attributed,
            "unattributed": max(0, total - attributed),
            "unknown": counts.get("UNKNOWN", 0),
            "by_category": counts, "categories": dict(counts),
            "by_symbol": by_symbol, "status_counts": status_counts,
            "avg_actual_return": total_row.get("avg_return"),
            "breakdown": breakdown, "items": items, "attributions": items,
            "limit": limit, "offset": offset,
        }
        # 同时暴露 stats["DATA_STALE"] 形式，方便后续 API/看板取值。
        result.update(counts)
        return result


async def attribute_decision(db: Any, decision: Any, gateway: Any = None, *,
                             actual_return: Any = None, settled_day: str = "",
                             transcript: Any = None, debate_run_id: str = "",
                             run_id: str = "", snapshot: Any = None,
                             force: bool = False,
                             retry_unattributed: bool = False) -> dict:
    """为单笔已结算决策生成/复用归因；除存储故障外不向 T+N 主流程抛错。

    默认幂等：已有记录直接复用（不重复请求模型）。
    ``retry_unattributed=True`` 时允许对"未归因"记录重算并覆盖，
    已 attributed 的记录仍然复用，避免历史结论被改写。
    """
    store = AttributionStore(db)
    row = _mapping(decision)
    decision_id = row.get("id", row.get("decision_id"))
    if isinstance(decision, int):
        decision_id = decision
        row = {"id": decision}
    if decision_id is None:
        raise ValueError("归因缺少 decision_id")
    if not force:
        existing = store.get(int(decision_id))
        if existing and not (retry_unattributed
                             and existing.get("status") != "attributed"):
            return existing

    context = build_evidence_context(
        store.db, row, actual_return=actual_return, settled_day=settled_day,
        transcript=transcript, debate_run_id=debate_run_id, run_id=run_id,
        snapshot=snapshot)
    prompt = build_attribution_prompt(context)
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    diagnostics = {
        "missing_segments": context["missing_segments"],
        "failure_reasons": context["failure_reasons"],
        "link_warnings": context["link_warnings"],
        "transcript_present": context["transcript_present"],
    }
    base = {
        "symbol": context["symbol"], "debate_run_id": context["debate_run_id"],
        "agent_run_id": context["agent_run_id"], "prompt_hash": prompt_hash,
        "actual_return": context["actual_return"],
        "settled_day": context["settled_day"], "data_as_of": context["data_as_of"],
        "horizon_days": context["horizon_days"], "diagnostics": diagnostics,
        "overwrite": bool(force or retry_unattributed),
    }

    if not context["transcript_complete"]:
        missing = ",".join(context["missing_segments"])
        detail = ("transcript_missing（未找到六段辩论记录）"
                  if not context["transcript_present"]
                  else f"缺失段: {missing or 'unknown'}")
        return store.save(
            decision_id, category="UNKNOWN", status="unattributed",
            error_code="INCOMPLETE_TRANSCRIPT",
            error=f"六段 transcript 不完整: {detail}", **base)
    if gateway is None:
        return store.save(
            decision_id, category="UNKNOWN", status="unattributed",
            error_code="NO_GATEWAY", error="未提供归因模型网关", **base)

    try:
        raw = await gateway.simple(
            [{"role": "user", "content": prompt}], "economy",
            role="attribution", max_tokens=400)
    except Exception as exc:  # 模型异常不得影响结算主流程
        logger.warning("T+N 归因模型异常 decision=%s: %s", decision_id, exc)
        return store.save(
            decision_id, category="UNKNOWN", status="unattributed",
            error_code="MODEL_ERROR", error=f"{type(exc).__name__}: {exc}", **base)
    try:
        parsed = parse_attribution_output(raw)
    except AttributionValidationError as exc:
        logger.warning("T+N 归因输出非法 decision=%s: %s", decision_id, exc)
        return store.save(
            decision_id, category="UNKNOWN", status="unattributed",
            error_code=exc.code, error=str(exc), **base)
    grounded, reason = _ground_evidence(parsed, context)
    if not grounded:
        # 证据无法在原始材料中定位 → 视为未归因，绝不把模型措辞当证据入库。
        logger.warning("T+N 归因证据不可核验 decision=%s: %s", decision_id, reason)
        return store.save(
            decision_id, category="UNKNOWN", status="unattributed",
            error_code="EVIDENCE_NOT_GROUNDED", error=reason, **base)
    return store.save(
        decision_id, category=parsed["category"], evidence=parsed["evidence"],
        lesson=parsed["lesson"], status="attributed", **base)


# 语义别名，便于不同调用风格。
attribute = attribute_decision


async def retry_unattributed(db: Any, gateway: Any = None, *, limit: int = 50,
                             **kwargs) -> list[dict]:
    """对仍为"未归因"的记录显式重试（模型恢复/证据补齐后使用）。

    默认路径保持幂等不重试；此入口是唯一的自动重算通道，且只覆盖未归因记录。
    """
    store = AttributionStore(db)
    rows = store.db.query(
        f"SELECT decision_id FROM {TABLE} WHERE status != 'attributed'"
        " ORDER BY decision_id DESC LIMIT ?", (max(1, int(limit)),))
    results: list[dict] = []
    for row in rows:
        decision_id = row.get("decision_id")
        if decision_id is None:
            continue
        try:
            results.append(await attribute_decision(
                store.db, int(decision_id), gateway,
                retry_unattributed=True, **kwargs))
        except Exception as exc:  # 单笔失败不影响其余重试
            logger.warning("归因重试失败 decision=%s: %s", decision_id, exc)
    return results


def stats(db: Any, filters: Mapping | None = None, **kwargs) -> dict:
    return AttributionStore(db).stats(filters, **kwargs)


def _history_line(row: Mapping) -> str:
    category = str(row.get("category") or row.get("attribution_category") or "")
    lesson = str(row.get("lesson") or row.get("attribution_lesson")
                 or row.get("reflection") or "").strip()
    evidence = str(row.get("evidence") or "").strip()
    if not lesson and not evidence:
        return ""
    date = str(row.get("data_as_of") or row.get("decision_data_as_of")
               or row.get("settled_at") or row.get("created_at") or "")[:10]
    verdict = str(row.get("verdict") or row.get("decision_verdict") or "")
    returned = _finite_float(row.get("settled", row.get("decision_return")))
    if returned is None:
        returned = _finite_float(row.get("actual_return"))
    parts = [f"- {date or '日期未知'}"]
    if verdict:
        parts.append(f"判断 {verdict}")
    parts.append(f"T+N {returned:+.2%}" if returned is not None else "T+N 未结算")
    if category:
        parts.append(f"归因 {category}")
    if evidence:
        parts.append(f"证据: {_clip(evidence, 100)}")
    if lesson:
        label = "教训" if not category else "改进"
        parts.append(f"{label}: {_clip(lesson, 160)}")
    return "，".join(parts)


def render_history_rows(rows: Sequence[Mapping], *, symbol: str = "",
                        limit: int = DEFAULT_HISTORY_LIMIT,
                        max_chars: int = DEFAULT_HISTORY_CHARS) -> str:
    """渲染同标的历史；条数、单行与总字符数均有硬上限。"""
    try:
        limit = max(1, min(int(limit), MAX_HISTORY_LIMIT))
    except (TypeError, ValueError):
        limit = DEFAULT_HISTORY_LIMIT
    try:
        max_chars = max(0, min(int(max_chars), MAX_HISTORY_CHARS))
    except (TypeError, ValueError):
        max_chars = DEFAULT_HISTORY_CHARS
    if max_chars == 0:
        return ""
    selected = []
    for row in rows:
        item = _mapping(row)
        if (symbol and item.get("symbol")
                and str(item.get("symbol")) != str(symbol)):
            continue
        if item.get("status") == "unattributed":
            item = dict(item)
            item["category"] = ""
            item["evidence"] = ""
            item["lesson"] = ""
        line = _history_line(item)
        if line:
            selected.append(line)
        if len(selected) >= limit:
            break
    if not selected:
        return ""
    header = "【同标的 T+N 归因记忆（仅引用已发生决策）】"
    block = header
    for line in selected:
        remaining = max_chars - len(block) - 1
        if remaining <= 20:
            break
        block += "\n" + _clip(line, min(300, remaining))
    return block[:max_chars]


def history_block(source: Any, symbol: str = "", *,
                  limit: int = DEFAULT_HISTORY_LIMIT,
                  max_chars: int = DEFAULT_HISTORY_CHARS,
                  include_legacy: bool = True) -> str:
    """同标的归因注入：支持记录列表，或 Database/DecisionStore/AttributionStore。"""
    if isinstance(source, (list, tuple)):
        return render_history_rows(source, symbol=symbol, limit=limit, max_chars=max_chars)
    store = AttributionStore(source)
    symbol = str(symbol or "").strip()
    if not symbol:
        return ""
    rows: dict[Any, dict] = {}
    for row in store.recent(symbol, limit=limit):
        rows[row.get("decision_id")] = row
    if include_legacy:
        legacy = store.db.query(
            "SELECT id AS decision_id, symbol, verdict, data_as_of, settled,"
            " settled_at, reflection FROM decisions"
            " WHERE symbol=? AND settled IS NOT NULL"
            " ORDER BY id DESC LIMIT ?",
            (symbol, limit))
        for row in legacy:
            decision_id = row.get("decision_id")
            existing = rows.get(decision_id)
            if existing:
                # 归因表没有 verdict/thesis 等决策字段，补齐用于历史渲染。
                merged = dict(row)
                merged.update(existing)
                rows[decision_id] = merged
            elif str(row.get("reflection") or "").strip():
                rows[decision_id] = row
    ordered = sorted(rows.values(), key=lambda r: int(r.get("decision_id") or 0),
                     reverse=True)
    return render_history_rows(ordered, symbol=symbol, limit=limit, max_chars=max_chars)


attribution_history_block = history_block


def history_for_symbol(db: Any, symbol: str, **kwargs) -> str:
    return history_block(db, symbol, **kwargs)


__all__ = [
    "ATTRIBUTION_CATEGORIES", "AttributionCategory", "AttributionStore",
    "AttributionValidationError", "CATEGORIES", "TABLE",
    "aggregate_context", "attribute", "attribute_decision",
    "attribution_history_block", "build_attribution_prompt",
    "build_evidence_context", "ensure_schema", "history_block",
    "history_for_symbol", "parse_attribution_output", "render_history_rows",
    "stats", "validate_attribution",
]
