#!/usr/bin/env python3
"""采集公开中文财经新闻并构建 100 条去标识情绪小基准（第二轮 §12 / R2-S7-T01）。

安全与诚实约束：
- httpx ``trust_env=False``（禁代理环境污染），超时限制在 [1, 30] 秒，响应字节硬上限；
- 网络失败或合格样本不足 100 条时如实报错并非零退出，绝不伪造公开样本冒充已抓取；
- 样本对象只含清洗后文本与哈希来源引用，不含 URL、作者、媒体账号、邮箱或电话字段。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.analysis.sentiment import (  # noqa: E402
    _SUMMARY_LEADING_BYLINE_RE,
    DEIDENTIFY_RULE_VERSION,
    DEIDENTIFY_RULES,
    LABEL_RULE_VERSION,
    LABELS,
    contains_pii,
    deidentify_text,
    dual_review_label,
    is_private_individual_topic,
)

PUBLIC_SOURCES = [
    {
        "name": "东方财富网公开财经要闻 JSON 接口",
        "kind": "eastmoney",
        "url": ("https://np-listapi.eastmoney.com/comm/web/getNewsByColumns?client=web"
                "&biz=web_news_col&column=350&order=1&needInteractData=0"
                "&page_index={page}&page_size=100&req_trace=1766480000000"),
        "pages": [1, 2, 3, 4, 5, 6],
    },
    {
        "name": "新浪财经公开滚动新闻 JSON 接口（财经频道 lid=2516）",
        "kind": "sina",
        "url": "https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&num=100&page={page}",
        "pages": [1, 2, 3],
    },
    {
        "name": "东方财富网公开 7x24 财经快讯 JSON 接口（fastColumn=102）",
        "kind": "eastmoney_724",
        "url": ("https://np-weblist.eastmoney.com/comm/web/getFastNewsList?client=web"
                "&biz=web_724&fastColumn=102&sortEnd={sort_end}&pageSize=100&req_trace=1766480000001"),
        "pages": [1, 2, 3, 4, 5],
    },
]

TARGET_QUOTAS = {"positive": 34, "negative": 33, "neutral": 33}
SELECTION_SEED = "oh-ecofin-sentiment-s7-t01-v1"
USER_AGENT = "Mozilla/5.0 (compatible; Oh-EcoFin-Edu-Benchmark/1.0; research teaching sample builder)"
_CODE_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]+")


class FetchError(RuntimeError):
    """公开数据采集失败或合格去标识样本不足。"""


def _read_capped_body(resp: httpx.Response, cap: int) -> tuple[bytes, int]:
    """在响应上下文内校验状态码/类型/长度并限字节流式读取，返回 (body, http_status)。"""
    status = int(resp.status_code)
    if status != 200:
        raise FetchError(f"HTTP {status} from public endpoint")
    ctype = str(resp.headers.get("content-type", "")).lower()
    if "html" in ctype and "json" not in ctype:
        raise FetchError(f"unexpected content-type {ctype!r}（疑似反爬 HTML 页，不当作新闻数据）")
    clen = resp.headers.get("content-length")
    if clen and clen.isdigit() and int(clen) > cap:
        raise FetchError(f"Content-Length {clen} 超出上限 {cap} 字节")
    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_bytes():
        total += len(chunk)
        if total > cap:
            raise FetchError(f"流式读取超出 {cap} 字节硬上限，已中止")
        chunks.append(chunk)
    return b"".join(chunks), status


def fetch_news_json(url: str, *, timeout: float = 10.0, max_bytes: int = 5 * 1024 * 1024
                    ) -> tuple[dict[str, Any], dict[str, Any]]:
    """httpx trust_env=False + 超时 + 字节硬上限抓取公开 JSON；失败抛 FetchError（绝不伪造）。"""
    t_sec = min(max(float(timeout), 1.0), 30.0)
    cap = max(1024, int(max_bytes))
    trace: dict[str, Any] = {
        "url": url, "timeout_seconds": t_sec, "max_bytes": cap,
        "http_status": None, "bytes_read": 0, "ok": False,
    }
    try:
        with httpx.Client(trust_env=False, timeout=t_sec,
                          headers={"User-Agent": USER_AGENT}) as client:
            with client.stream("GET", url) as resp:
                body, status = _read_capped_body(resp, cap)
                trace["http_status"] = status
        trace["bytes_read"] = len(body)
        trace["body_sha256"] = hashlib.sha256(body).hexdigest()
        data = json.loads(body.decode("utf-8", errors="strict"))
        if not isinstance(data, dict):
            raise FetchError("公开接口返回非 JSON 对象")
        trace["ok"] = True
        return data, trace
    except FetchError as exc:
        trace["error"] = str(exc)[:240]
        raise
    except Exception as exc:
        trace["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        raise FetchError(trace["error"]) from exc


def _map_eastmoney_row(r: dict) -> dict[str, str]:
    return {
        "code": _CODE_SAFE_RE.sub("", str(r.get("code") or ""))[:32],
        "title": str(r.get("title") or ""),
        "summary": str(r.get("summary") or ""),
        "published_date": str(r.get("showTime") or "")[:10],
        "public_url": str(r.get("url") or r.get("uniqueUrl") or ""),
    }


def _map_sina_row(r: dict) -> dict[str, str]:
    try:
        pdate = datetime.fromtimestamp(int(r.get("ctime")), tz=UTC).strftime("%Y-%m-%d")
    except Exception:
        pdate = ""
    return {
        "code": _CODE_SAFE_RE.sub("", str(r.get("docid") or r.get("oid") or ""))[:32],
        "title": str(r.get("title") or ""),
        "summary": str(r.get("summary") or r.get("wapsummary") or ""),
        "published_date": pdate,
        "public_url": str(r.get("url") or ""),
    }


def _map_724_row(r: dict) -> dict[str, str]:
    code = _CODE_SAFE_RE.sub("", str(r.get("code") or ""))[:32]
    return {
        "code": code,
        "title": str(r.get("title") or ""),
        "summary": str(r.get("summary") or ""),
        "published_date": str(r.get("showTime") or "")[:10],
        "public_url": f"eastmoney-724-item://{code}",
    }


def extract_raw_candidates(kind: str, data: dict[str, Any]) -> list[dict[str, str]]:
    """从公开接口 JSON 提取 (code, title, summary, published_date, public_url)，不含作者字段。"""
    table = {
        "eastmoney": ((data.get("data") or {}).get("list") or [], _map_eastmoney_row),
        "sina": ((data.get("result") or {}).get("data") or [], _map_sina_row),
        "eastmoney_724": ((data.get("data") or {}).get("fastNewsList") or [], _map_724_row),
    }
    if kind not in table:
        raise ValueError(f"未知公开新闻源类型: {kind!r}")
    rows, mapper = table[kind]
    out = []
    for r in rows:
        if isinstance(r, dict):
            out.append(mapper(r))
    return out


def clean_candidate_text(title: str, summary: str) -> str:
    """去标识并合并标题与摘要为 ≤180 字干净短文本。"""
    t_clean = deidentify_text(title)
    s_clean = _SUMMARY_LEADING_BYLINE_RE.sub("", deidentify_text(summary)).lstrip(" ，,：:")
    if s_clean and t_clean and t_clean[:12] in s_clean:
        text = s_clean
    elif s_clean and t_clean:
        text = f"{t_clean}。{s_clean}"
    else:
        text = t_clean or s_clean
    text = re.sub(r"\s+", " ", text).strip(" 。")
    if len(text) > 180:
        cut = max(text.rfind("。", 0, 180), text.rfind("；", 0, 180), text.rfind("，", 0, 180))
        text = text[:cut if cut >= 40 else 180].strip(" ，；")
    return text


def build_candidates(raw_rows: list[dict[str, str]]) -> tuple[list[dict], dict[str, int]]:
    """去标识、隐私话题过滤、去重并执行双规则复核标注。返回 (candidates, drop_counts)。"""
    drops = {"empty_or_short": 0, "pii_residual": 0, "private_topic": 0, "duplicate": 0}
    candidates: list[dict] = []
    seen: set[str] = set()
    for row in raw_rows:
        text = clean_candidate_text(row.get("title", ""), row.get("summary", ""))
        if len(text) < 10:
            drops["empty_or_short"] += 1
            continue
        if contains_pii(text):
            drops["pii_residual"] += 1
            continue
        if is_private_individual_topic(text):
            drops["private_topic"] += 1
            continue
        dedup_key = hashlib.sha256(re.sub(r"\W", "", text).encode("utf-8")).hexdigest()
        if dedup_key in seen:
            drops["duplicate"] += 1
            continue
        seen.add(dedup_key)
        label_info = dual_review_label(text)
        code = _CODE_SAFE_RE.sub("", str(row.get("code") or ""))[:32] or dedup_key[:16]
        candidates.append({
            "text": text,
            "label": label_info["label"],
            "published_date": str(row.get("published_date") or "")[:10],
            "source_item_code": code,
            "source_ref_sha256": hashlib.sha256(
                str(row.get("public_url") or code).encode("utf-8")).hexdigest(),
            "review_status": label_info["review_status"],
        })
    return candidates, drops


def select_balanced(candidates: list[dict], count: int = 100) -> list[dict]:
    """按目标配额确定性分层抽样（候选内固定哈希排序，缺额按全局哈希序补齐，绝不重复）。"""
    buckets: dict[str, list[dict]] = {k: [] for k in LABELS}
    for c in candidates:
        if c["label"] in buckets:
            buckets[c["label"]].append(c)
    for label in LABELS:
        buckets[label].sort(
            key=lambda c: hashlib.sha256(f"{SELECTION_SEED}:{c['text']}".encode()).hexdigest())
    chosen: list[dict] = []
    chosen_keys: set[str] = set()
    for label in LABELS:
        for item in buckets[label][:max(0, TARGET_QUOTAS[label])]:
            chosen.append(item)
            chosen_keys.add(item["text"])
    rest = sorted(
        (c for c in candidates if c["text"] not in chosen_keys),
        key=lambda c: hashlib.sha256(f"{SELECTION_SEED}:rest:{c['text']}".encode()).hexdigest())
    for item in rest:
        if len(chosen) >= count:
            break
        chosen.append(item)
    chosen.sort(key=lambda c: hashlib.sha256(f"{SELECTION_SEED}:final:{c['text']}".encode()).hexdigest())
    out: list[dict] = []
    for i, c in enumerate(chosen[:count], start=1):
        out.append({"id": f"SENT-{i:03d}", **c})
    return out


def canonical_sha256(items: list[dict]) -> str:
    blob = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _fetch_source_pages(src: dict, timeout: float, max_bytes: int
                        ) -> tuple[list[dict], list[dict], list[dict]]:
    """抓取单个公开源全部分页，返回 (raw_rows, http_traces, errors)，单页失败不影响其他分页。"""
    sort_end = ""
    rows_out: list[dict] = []
    traces: list[dict] = []
    errors: list[dict] = []
    for page in src["pages"]:
        url = src["url"].format(page=page, sort_end=sort_end)
        try:
            data, trace = fetch_news_json(url, timeout=timeout, max_bytes=max_bytes)
            rows = extract_raw_candidates(src["kind"], data)
            trace["source_name"] = src["name"]
            trace["items_in_page"] = len(rows)
            traces.append(trace)
            rows_out.extend(rows)
            if src["kind"] == "eastmoney_724":
                sort_end = str((data.get("data") or {}).get("sortEnd") or "")
                if not sort_end:
                    break
        except FetchError as exc:
            errors.append({"source": src["name"], "url": url, "error": str(exc)[:240]})
    return rows_out, traces, errors


def collect_from_public(timeout: float = 10.0, max_bytes: int = 5 * 1024 * 1024) -> tuple[list[dict], dict]:
    """真实联网抓取公开源 → 去标识 → 双规则复核 → 选满 100 条；失败抛 FetchError 且不写样本。"""
    fetched_at = datetime.now(UTC).isoformat()
    http_trace: list[dict] = []
    all_raw: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for src in PUBLIC_SOURCES:
        rows, traces, errs = _fetch_source_pages(src, timeout, max_bytes)
        all_raw.extend(rows)
        http_trace.extend(traces)
        errors.extend(errs)

    candidates, drops = build_candidates(all_raw)
    if len(candidates) < 100:
        raise FetchError(
            f"公开源去标识后合格候选仅 {len(candidates)} 条（原始 {len(all_raw)} 条），不足 100；"
            f"请求错误 {len(errors)} 个；按红线拒绝伪造或降级生成假样本。")
    items = select_balanced(candidates, 100)
    if len(items) != 100 or {it["label"] for it in items} != set(LABELS):
        raise FetchError("抽样后未满足 100 条或三分类标签缺失，拒绝落盘")

    dist = {k: sum(1 for it in items if it["label"] == k) for k in LABELS}
    agree_n = sum(1 for it in items if it["review_status"].startswith("dual_agree"))
    metadata = {
        "schema_version": "1.0",
        "count": len(items),
        "label_values": list(LABELS),
        "label_rule_version": LABEL_RULE_VERSION,
        "labeling_protocol": (
            "双独立规则审阅器等价复核：Reviewer A（事件极性短语规则）与 Reviewer B（语气线索与转折感知规则）"
            "独立判定；仅两者一致给 positive/negative，分歧或正负信号交织歧义句一律显式标 neutral。"
            "如实说明：本标注为确定性双规则复核协议生成，不冒称外部真人众包标注，也不使用被评测词典基线自身打金样。"),
        "labeling_honesty_note": "deterministic_dual_rule_review_not_crowdsourced_human",
        "deidentification_version": DEIDENTIFY_RULE_VERSION,
        "deidentification_rules": list(DEIDENTIFY_RULES),
        "public_sources": [
            {"name": s["name"], "endpoint_template": s["url"]} for s in PUBLIC_SOURCES
        ],
        "fetched_at": fetched_at,
        "http_trace": http_trace,
        "failed_requests": errors,
        "raw_candidates_fetched": len(all_raw),
        "clean_unique_candidates": len(candidates),
        "dropped_counts": drops,
        "class_distribution": dist,
        "dual_agree_count_in_samples": agree_n,
        "dual_agree_ratio_in_samples": round(agree_n / len(items), 4),
        "samples_canonical_sha256": canonical_sha256(items),
        "selection_seed": SELECTION_SEED,
        "boundary_note": (
            "金样仅用于教学小基准评估，词典与规则固定版本、不根据本 100 条标签调参；"
            "金样即评测集的教学边界已声明，不可外推为线上模型 SOTA 指标。"),
    }
    return items, metadata


def main_with_args(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(ROOT / "eval" / "sentiment_samples.json"))
    ap.add_argument("--metadata-out", default=str(ROOT / "eval" / "sentiment_samples.metadata.json"))
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--max-bytes", type=int, default=5 * 1024 * 1024)
    ap.add_argument("--failure-report", default="", help="可选：抓取失败时把失败原因 JSON 写到该路径")
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    try:
        items, metadata = collect_from_public(timeout=args.timeout, max_bytes=args.max_bytes)
    except FetchError as exc:
        report = {"ok": False, "fetched": False, "executed": False, "error": str(exc),
                  "note": "公开样本采集失败已如实报告，未生成任何伪造样本"}
        if args.failure_report:
            Path(args.failure_report).write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), file=sys.stderr)
        return 2

    metadata["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 3)
    out_path, meta_path = Path(args.out), Path(args.metadata_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    payload_bytes = (json.dumps(items, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    out_path.write_bytes(payload_bytes)
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True, "count": len(items), "class_distribution": metadata["class_distribution"],
        "samples_canonical_sha256": metadata["samples_canonical_sha256"],
        "raw_candidates": metadata["raw_candidates_fetched"], "elapsed_ms": metadata["elapsed_ms"],
    }, ensure_ascii=False))
    return 0


def main() -> int:
    return main_with_args()


if __name__ == "__main__":
    raise SystemExit(main_with_args())
