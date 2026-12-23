"""R2-S7-T01 情绪小基准、去标识、词典基线、双规则复核与防伪造测试。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from backend.analysis.sentiment import (
    LABELS,
    LEXICON_VERSION,
    contains_pii,
    deidentify_text,
    dual_review_label,
    score_sentiment,
    score_sentiment_model,
)
from scripts.build_sentiment_sample import (
    FetchError,
    build_candidates,
    canonical_sha256,
    collect_from_public,
    fetch_news_json,
)
from scripts.run_sentiment_benchmark import compute_confusion, run_benchmark

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_PATH = ROOT / "eval" / "sentiment_samples.json"
META_PATH = ROOT / "eval" / "sentiment_samples.metadata.json"
RESULT_PATH = ROOT / "eval" / "results" / "sentiment_benchmark.json"


@pytest.fixture(scope="module")
def samples() -> list[dict]:
    return json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))


def test_samples_exactly_100_unique_clean_labels_and_no_pii_fields(samples):
    assert isinstance(samples, list) and len(samples) == 100
    ids = [s["id"] for s in samples]
    assert len(set(ids)) == 100
    forbidden_keys = {"url", "author", "email", "phone", "mobile", "media", "source_url", "media_name"}
    for s in samples:
        assert isinstance(s, dict)
        assert not (set(s.keys()) & forbidden_keys), f"样本含禁用字段: {set(s.keys()) & forbidden_keys}"
        assert isinstance(s["text"], str) and len(s["text"].strip()) >= 10
        assert s["label"] in LABELS
        assert contains_pii(s["text"]) is False
        assert "http://" not in s["text"].lower() and "https://" not in s["text"].lower()
        assert "www." not in s["text"].lower()
        assert "@" not in s["text"]
        assert s["review_status"]
    labels_present = {s["label"] for s in samples}
    assert labels_present == set(LABELS)


def test_metadata_sources_fetch_time_deid_rules_and_sha256_match(samples):
    meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    assert meta["count"] == 100 and set(meta["label_values"]) == set(LABELS)
    assert meta["public_sources"] and all(src.get("name") for src in meta["public_sources"])
    assert meta["fetched_at"] and "2026-" in meta["fetched_at"]
    assert len(meta["deidentification_rules"]) >= 5 and meta["deidentification_version"]
    assert meta["labeling_honesty_note"] == "deterministic_dual_rule_review_not_crowdsourced_human"
    assert meta["raw_candidates_fetched"] >= 1000  # 真实公开接口抓取批次规模
    assert meta["samples_canonical_sha256"] == canonical_sha256(samples)


def test_benchmark_result_marks_executed_vs_not_executed_and_deterministic(tmp_path):
    saved = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    lb, ms = saved["lexicon_baseline"], saved["model_scorer"]
    assert lb["executed"] is True and lb["execution_status_label"] == "已实现已执行"
    assert ms["executed"] is False and ms["execution_status_label"] == "已实现未执行"
    assert "API key" in ms["reason"]
    assert saved["summary_table"][0]["status_label"] == "已实现已执行"
    assert saved["summary_table"][1]["status_label"] == "已实现未执行"
    mat = lb["confusion_matrix_rows_are_gold"]
    assert len(mat) == 3 and all(len(r) == 3 for r in mat)
    assert sum(sum(r) for r in mat) == 100

    r1 = run_benchmark(SAMPLES_PATH, META_PATH)
    r2 = run_benchmark(SAMPLES_PATH, META_PATH)
    assert r1 == r2 == saved

    out_tmp = tmp_path / "bench.json"
    cmd = [sys.executable, "scripts/run_sentiment_benchmark.py", "--offline", "--out", str(out_tmp)]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert out_tmp.read_text(encoding="utf-8") == RESULT_PATH.read_text(encoding="utf-8")

    chk = subprocess.run(
        [sys.executable, "scripts/run_sentiment_benchmark.py", "--offline", "--check"],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert chk.returncode == 0


def test_confusion_matrix_hand_computed_case():
    m = compute_confusion(["positive", "negative", "neutral"], ["positive", "positive", "neutral"])
    assert m["confusion_matrix_rows_are_gold"] == [[1, 0, 0], [1, 0, 0], [0, 0, 1]]
    assert m["accuracy"] == pytest.approx(2 / 3, abs=1e-4)
    with pytest.raises(ValueError):
        compute_confusion(["bogus"], ["positive"])


def test_lexicon_negation_degree_adverbs_and_empty_text():
    base_neg = score_sentiment("公司业绩亏损，净利润下滑")
    negated = score_sentiment("公司业绩并未亏损，净利润没有下滑")
    assert negated["score"] > base_neg["score"]
    neg_hit = next(m for m in negated["matched"] if m["term"] == "亏损")
    assert neg_hit["negated"] is True and neg_hit["weight"] > 0

    strong = score_sentiment("净利润大幅增长")
    weak = score_sentiment("净利润小幅增长")
    assert strong["label"] == "positive" and weak["label"] == "positive"
    assert strong["score"] > weak["score"]
    assert next(m for m in strong["matched"] if m["term"] == "增长")["intensifier"] == "大幅"

    for empty in ("", "   ", "\n\t", None):
        r = score_sentiment(empty)
        assert r["label"] == "neutral" and r["score"] == 0.0 and r["matched"] == []
    assert score_sentiment("2026年12月23日例行会议通知")["label"] == "neutral"
    assert LEXICON_VERSION == "fin_lex_v1.0.0"


def test_dual_review_forces_disagreement_and_ambiguity_to_neutral():
    mixed = "公司营收大幅增长但净利润严重亏损"
    r = dual_review_label(mixed)
    assert r["label"] == "neutral" and "neutral" in r["review_status"]
    # 检查标注协议一致性：凡两个审阅器不一致，最终标签必为 neutral 且状态标记 forced_neutral
    import random
    phrases = ["涨停", "大跌", "增长", "亏损", "回购", "减持", "获批", "违约", "业绩", "公告"]
    rng = random.Random(42)
    for _ in range(200):
        s = "".join(rng.choice(phrases) for _ in range(rng.randint(2, 5)))
        d = dual_review_label(s)
        assert d["label"] in LABELS
        if d["reviewer_a"] != d["reviewer_b"]:
            assert d["label"] == "neutral" and "forced_neutral" in d["review_status"]


def test_model_scorer_defaults_to_executed_false():
    r = score_sentiment_model("公司业绩增长", gateway=None)
    assert r["executed"] is False and r["label"] is None and "API key" in r["reason"]


def test_deidentify_strips_contacts_byline_but_preserves_normal_words():
    raw = ("重大处罚答记者问：公司自由编辑产品手册。详情 https://example.com/a?id=1 "
           "联系 13812345678 或 021-87654321 邮箱 abc@example.com 作者：张三 责任编辑：李四 微信号：abc_12345")
    cleaned = deidentify_text(raw)
    assert contains_pii(cleaned) is False
    for leaked in ("example.com", "abc@", "13812345678", "87654321", "张三", "李四", "abc_12345", "微信号"):
        assert leaked not in cleaned
    # 非署名正文词语绝不能被贪婪署名正则误删
    assert "处罚" in cleaned and "自由编辑" in cleaned and "产品手册" in cleaned

    # 纯固定合成带敏感标识候选会被丢弃，普通句正常进入候选并产出合法标签
    rows = [
        {"code": "c1", "title": "公司净利润同比增长 20%", "summary": "详询 13812345678",
         "published_date": "2026-12-20", "public_url": "https://example.com/c1"},
        {"code": "c2", "title": "公司中标重大项目 5000 万元", "summary": "项目顺利推进",
         "published_date": "2026-12-20", "public_url": "https://example.com/c2"},
        {"code": "c3", "title": "税务部门发布个税申报提醒通知", "summary": "提醒 5 人办理手续",
         "published_date": "2026-12-20", "public_url": "https://example.com/c3"},
    ]
    cands, drops = build_candidates(rows)
    texts = [c["text"] for c in cands]
    # 手机号在 deidentify_text 阶段即被正则剥除（主防线），个税隐私话题被整体剔除（话题防线）
    assert drops["private_topic"] == 1 and contains_pii("详询 13812345678") is True
    assert all(not contains_pii(t) and "13812345678" not in t for t in texts)
    assert len(cands) == 2 and all("中标" in t or "净利润" in t for t in texts)


_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client_factory(handler):
    def _factory(*args, **kwargs):
        assert kwargs.get("trust_env") is False  # 验证业务代码确实显式传入 trust_env=False
        return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler),
                                  timeout=kwargs.get("timeout", 5.0))
    return _factory


def test_fetch_rejects_oversized_response_and_http_error(monkeypatch):
    def handler_oversize(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"x":"' + b"a" * 5000 + b'"}',
                              headers={"content-type": "application/json"})

    monkeypatch.setattr("scripts.build_sentiment_sample.httpx.Client",
                        _mock_client_factory(handler_oversize))
    with pytest.raises(FetchError, match="超出"):
        fetch_news_json("https://public.example.test/news", max_bytes=1024)

    def handler_403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, content=b"forbidden", headers={"content-type": "text/plain"})

    monkeypatch.setattr("scripts.build_sentiment_sample.httpx.Client",
                        _mock_client_factory(handler_403))
    with pytest.raises(FetchError, match="HTTP 403"):
        fetch_news_json("https://public.example.test/news")


def test_collect_failure_never_writes_fake_samples(monkeypatch, tmp_path):
    def _always_fail(url, *, timeout=10.0, max_bytes=1):
        raise FetchError("模拟断网 ConnectError")

    monkeypatch.setattr("scripts.build_sentiment_sample.fetch_news_json", _always_fail)
    with pytest.raises(FetchError, match="不足 100"):
        collect_from_public(timeout=1.0, max_bytes=2048)

    out_file = tmp_path / "should_not_exist.json"
    meta_file = tmp_path / "should_not_exist_meta.json"
    fail_file = tmp_path / "failure.json"
    rc = __import__("scripts.build_sentiment_sample", fromlist=["main"]).main_with_args(
        ["--out", str(out_file), "--metadata-out", str(meta_file),
         "--failure-report", str(fail_file), "--timeout", "1", "--max-bytes", "2048"])
    assert rc == 2
    assert not out_file.exists() and not meta_file.exists()
    report = json.loads(fail_file.read_text(encoding="utf-8"))
    assert report["ok"] is False and report["fetched"] is False and report["executed"] is False
