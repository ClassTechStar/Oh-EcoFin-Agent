"""抽取块校验（深度优化方案 §4.2）：纯函数，不碰 IO、不调模型。

规则（任一失败 → 该点丢弃并计数；全部失败 → 不入库）：
- ``quote`` 必须在文档文本中逐字出现，且能定位到「页 + 字符区间」；
- ``value`` 必须出现在 ``quote`` 内（数值点才要求）；
- 同类 ``kind`` 去重；``points ≤ 20``；
- 抽取块不产生结论：命中禁语表（建议买入/卖出/目标价…）的点一律丢弃。
"""

from __future__ import annotations

import re

from backend.scenarios import FORBIDDEN_RATING_TERMS

#: 要点类型（方案 §4.2 schema）
KINDS: tuple[str, ...] = ("figure", "fact", "risk", "guidance")
MAX_POINTS = 20
MAX_TEXT_LEN = 500
MAX_QUOTE_LEN = 500
_ADVICE_RE = re.compile(r"(?:建议|推荐)\s*(?:买入|卖出|增持|减持)")


def forbidden_hits(text: str) -> list[str]:
    """复用禁语表：抽取块只引原文，不生成评级或建议。"""
    body = str(text or "")
    hits = [term for term in FORBIDDEN_RATING_TERMS if term in body]
    if _ADVICE_RE.search(body):
        hits.append("建议买入/卖出")
    return sorted(set(hits))


def locate(pages: list[str], quote: str) -> dict | None:
    """在页文本里找 quote 的首个出现位置，返回 {page, char_start, char_end}。"""
    needle = str(quote or "").strip()
    if not needle:
        return None
    for index, page in enumerate(pages or []):
        start = str(page).find(needle)
        if start >= 0:
            return {"page": index + 1, "char_start": start,
                    "char_end": start + len(needle)}
    return None


def _number_in_quote(value: object, quote: str) -> bool:
    """value 的可读形式必须出现在 quote 内（9.2 / 9 / 9.20 视为同一数值）。"""
    if value is None:
        return True
    candidates = {str(value).strip()}
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return str(value).strip() in quote
    candidates.add(f"{number:g}")
    if float(number).is_integer():
        candidates.add(str(int(number)))
    return any(candidate and candidate in quote for candidate in candidates)


def validate_point(point: dict, pages: list[str]) -> tuple[dict | None, str]:
    """校验并归一化单点；返回 (点, "") 或 (None, 丢弃原因)。"""
    raw = point if isinstance(point, dict) else {}
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in KINDS:
        return None, "kind 非法"
    text = str(raw.get("text") or "").strip()
    quote = str(raw.get("quote") or "").strip()
    if not text:
        return None, "text 为空"
    if not quote:
        return None, "缺少 quote"
    if len(text) > MAX_TEXT_LEN or len(quote) > MAX_QUOTE_LEN:
        return None, "text/quote 过长"
    locator = locate(pages, quote)
    if locator is None:
        return None, "quote 在原文中定位不到"
    value = raw.get("value")
    if kind == "figure" and value is None:
        return None, "figure 缺少数值"
    if not _number_in_quote(value, quote):
        return None, "value 未出现在 quote 内"
    hits = forbidden_hits(f"{text} {quote}")
    if hits:
        return None, f"命中禁语：{'、'.join(hits)}"
    return {
        "kind": kind, "text": text, "value": value,
        "unit": str(raw.get("unit") or ""), "quote": quote, **locator,
    }, ""


def validate_points(points: list[dict], pages: list[str],
                    max_points: int = MAX_POINTS) -> tuple[list[dict], list[dict]]:
    """整批校验：逐点校验 + 同类去重 + 数量上限；返回 (保留, 丢弃明细)。"""
    kept: list[dict] = []
    dropped: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for raw in list(points or [])[: max_points * 3]:
        normalized, reason = validate_point(raw, pages)
        if normalized is None:
            dropped.append({"point": raw, "reason": reason})
            continue
        key = (normalized["kind"], normalized["quote"])
        if key in seen:
            dropped.append({"point": raw, "reason": "同类 kind 重复"})
            continue
        seen.add(key)
        kept.append(normalized)
        if len(kept) >= max_points:
            break
    return kept, dropped
