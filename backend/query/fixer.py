"""SQL 修正回路（深度优化方案 §1 #16 / §11）：规则先、AI 后、确认才执行。

三层边界：
1. 规则校验 ``rule_check``：只读单句（复用 guard）、表名必须在已登记白名单内、行数上限；
2. AI 修正 ``suggest_sql``：仅生成候选 SQL + 说明，不执行、不落库；最多修正一次；
3. 展示 diff（与上一次 SQL 的 unified diff）由用户确认；确认后走既有 ``POST /api/query``。
"""

from __future__ import annotations

import difflib
import json
import re

from backend.query.guard import SqlGuardError, validate_sql

_FROM_JOIN_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([`\"\[]?[A-Za-z_][A-Za-z0-9_]*[`\"\]]?)",
    re.IGNORECASE,
)
_CTE_RE = re.compile(r"(?:\bWITH\b|,)\s*([`\"\[]?[A-Za-z_][A-Za-z0-9_]*[`\"\]]?)\s+AS\s*\(",
                     re.IGNORECASE)
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\b", re.IGNORECASE)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*|```$", re.MULTILINE)

SQL_PROMPT = """你是 DuckDB 只读 SQL 生成器。只输出 JSON：{{"sql": "...", "explanation": "…"}}。

规则：
1. 只能写单条 SELECT / WITH 查询，禁止 DDL/DML/ATTACH/文件函数；
2. 表名只能取自下方可用表；
3. 用 LIMIT {max_rows} 控制返回行数；
4. 不要输出任何多余文字。

可用表（表名 → 列与行数）：
{tables}
{previous}"""


def referenced_tables(sql: str) -> list[str]:
    """抽取 FROM / JOIN 后引用的表名（去引号，保序去重）。"""
    names: list[str] = []
    for match in _FROM_JOIN_RE.finditer(str(sql or "")):
        name = match.group(1).strip("`\"[]")
        if name and name not in names:
            names.append(name)
    return names


def cte_names(sql: str) -> list[str]:
    """抽取 WITH 定义的 CTE 名（它们不是真实表，不应参与表白名单校验）。"""
    names: list[str] = []
    for match in _CTE_RE.finditer(str(sql or "")):
        name = match.group(1).strip("`\"[]")
        if name and name not in names:
            names.append(name)
    return names


def rule_check(sql: str, allowed_tables: list[str] | set[str],
               max_rows: int = 100_000) -> list[str]:
    """规则校验：返回问题列表（空 = 通过）。"""
    problems: list[str] = []
    try:
        guarded = validate_sql(sql)
    except SqlGuardError as e:
        return [f"{e.code}: {e}"]
    allowed = {name.lower() for name in allowed_tables or []}
    ctes = {name.lower() for name in cte_names(guarded)}
    for table in referenced_tables(guarded):
        if table.lower() in ctes:
            continue
        if table.lower() not in allowed:
            problems.append(f"表不在白名单内: {table}")
    for match in _LIMIT_RE.finditer(guarded):
        if int(match.group(1)) > int(max_rows):
            problems.append(f"LIMIT {match.group(1)} 超过行数上限 {max_rows}")
    return problems


def describe_tables(table_map: dict) -> str:
    """把 table_map（表名 → 版本信息）压成提示里的表清单。"""
    lines: list[str] = []
    for name, info in sorted((table_map or {}).items()):
        manifest = info.get("manifest") or {}
        schema = manifest.get("schema_json") or {}
        columns = ", ".join(f"{col}:{dtype}" for col, dtype in list(schema.items())[:40])
        lines.append(f"- {name}（{manifest.get('rows', 0)} 行）：{columns or '无列信息'}")
    return "\n".join(lines) or "（还没有数据集表）"


def build_fix_messages(question: str, table_map: dict, *, previous_sql: str = "",
                       error: str = "", max_rows: int = 100_000) -> list[dict]:
    """构造修正提示：把上一次 SQL 与报错一起给模型（只修正一次）。"""
    previous = ""
    if previous_sql or error:
        previous = f"\n上一次 SQL：{previous_sql or '（无）'}\n报错：{error or '规则校验未通过'}\n请修正。\n"
    return [{
        "role": "user",
        "content": SQL_PROMPT.format(
            max_rows=max_rows, tables=describe_tables(table_map), previous=previous)
        + f"\n用户问题：{question}",
    }]


def parse_sql_json(raw: str) -> dict:
    """解析模型返回的严格 JSON；失败抛 ValueError。"""
    text = _FENCE_RE.sub("", str(raw or "")).strip()
    payload = json.loads(text)
    if not isinstance(payload, dict) or not str(payload.get("sql") or "").strip():
        raise ValueError("模型返回缺少 sql 字段")
    return {"sql": str(payload["sql"]).strip(),
            "explanation": str(payload.get("explanation") or "").strip()}


def unified_diff(old_sql: str, new_sql: str) -> str:
    """展示给用户确认的 diff（旧 SQL → 新 SQL）。"""
    lines = list(difflib.unified_diff(
        str(old_sql or "").splitlines() or [],
        str(new_sql or "").splitlines() or [],
        fromfile="previous.sql", tofile="suggested.sql", lineterm=""))
    return "\n".join(lines)


async def suggest_sql(gateway, question: str, table_map: dict, *,
                      previous_sql: str = "", error: str = "", max_rows: int = 100_000,
                      session_id: str = "") -> dict:
    """生成候选 SQL（不执行）：返回 sql / explanation / valid / problems / diff。"""
    messages = build_fix_messages(question, table_map, previous_sql=previous_sql,
                                  error=error, max_rows=max_rows)
    raw = await gateway.simple(messages, "economy", session_id=session_id,
                               role="sql_fix", temperature=0.0, max_tokens=600)
    try:
        parsed = parse_sql_json(raw)
    except ValueError as e:
        return {"sql": "", "explanation": "", "valid": False,
                "problems": [f"模型返回不可解析: {e}"],
                "diff": "", "executed": False}
    problems = rule_check(parsed["sql"], list(table_map or {}), max_rows)
    return {
        **parsed,
        "valid": not problems,
        "problems": problems,
        "diff": unified_diff(previous_sql, parsed["sql"]) if previous_sql else "",
        "executed": False,
    }
