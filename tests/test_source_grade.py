"""T05 独立信源分级：域名规则、文本兜底与异常输入稳定性。"""

from __future__ import annotations

import json

import pytest

from backend.tools.source_grade import SourceGrade, classify_source

L1_URLS = [
    "https://www.sse.com.cn/disclosure/listedinfo/announcement/",
    "https://www.szse.cn/disclosure/listed/notice/index.html",
    "https://www.bse.cn/disclosure/announcement.html",
    "https://www.csrc.gov.cn/csrc/c100028/common_list.shtml",
    "https://www.cninfo.com.cn/new/disclosure/stock?stockCode=600519",
    "https://www1.hkexnews.hk/listedco/listconews/index_main.htm",
]

L2_URLS = [
    "https://www.cls.cn/detail/123456",
    "https://www.stcn.com/article/detail/123.html",
    "https://www.news.cn/fortune/20261204/example.html",
    "http://www.xinhuanet.com/finance/example.htm",
    "https://finance.people.com.cn/n1/2026/1204/c1004-123.html",
    "https://news.cctv.com/2026/12/04/example.shtml",
    "https://www.cs.com.cn/ssgs/202612/t20261204_123.html",
    "https://www.cnstock.com/commonDetail/123456",
    "http://www.zqrb.cn/finance/hongguanjingji/2026-12-04/A123.html",
]

L3_URLS = [
    "https://finance.eastmoney.com/a/20261204123.html",
    "https://finance.sina.com.cn/stock/2026-12-04/doc-example.shtml",
    "https://finance.qq.com/a/20261204A01234.html",
    "https://news.10jqka.com.cn/20261204/c123456.shtml",
    "https://www.yicai.com/news/102345678.html",
    "https://www.jiemian.com/article/12345678.html",
    "https://wallstreetcn.com/articles/1234567",
]

L4_URLS = [
    "https://baijiahao.baidu.com/s?id=123456",
    "https://www.zhihu.com/question/123456/answer/789",
    "https://xueqiu.com/1234567890/123456789",
    "https://guba.eastmoney.com/news,600519,123456789.html",
    "https://mp.weixin.qq.com/s?__biz=abc&mid=123",
    "https://mp.toutiao.com/profile_v4/graphic/articles",
    "https://www.toutiao.com/article/123456/",
    "https://blog.sina.com.cn/s/blog_123.html",
    "https://somebody.github.io/post/123/",
    "https://example.blogspot.com/2026/12/post.html",
]


def test_grade_constants_are_stable_strings():
    assert (SourceGrade.L1, SourceGrade.L2, SourceGrade.L3, SourceGrade.L4) == (
        "L1",
        "L2",
        "L3",
        "L4",
    )


@pytest.mark.parametrize("url", L1_URLS)
def test_l1_official_domains(url):
    result = classify_source(url)
    assert result["grade"] == SourceGrade.L1
    assert "官方" in result["reason"] or "交易所" in result["reason"]


@pytest.mark.parametrize("url", L2_URLS)
def test_l2_authoritative_media_domains(url):
    assert classify_source(url)["grade"] == SourceGrade.L2


@pytest.mark.parametrize("url", L3_URLS)
def test_l3_mainstream_finance_domains(url):
    assert classify_source(url)["grade"] == SourceGrade.L3


@pytest.mark.parametrize("url", L4_URLS)
def test_l4_self_media_domains(url):
    assert classify_source(url)["grade"] == SourceGrade.L4


@pytest.mark.parametrize(
    ("text", "grade"),
    [
        ("贵州茅台发布公司公告：2026 年度经营情况", SourceGrade.L1),
        ("上交所公告：关于某公司股票终止上市的决定", SourceGrade.L1),
        ("财联社讯：市场今日震荡上行", SourceGrade.L2),
        ("新华网：宏观经济数据发布", SourceGrade.L2),
        ("东方财富网财经新闻", SourceGrade.L3),
        ("这是来自雪球用户的个人观点", SourceGrade.L4),
        ("微信公众号：某财经自媒体", SourceGrade.L4),
    ],
)
def test_text_keywords_without_url(text, grade):
    assert classify_source(None, text)["grade"] == grade


def test_unknown_domain_defaults_l3():
    result = classify_source("https://news.example.org/article/1", "一篇普通报道")
    assert result["grade"] == SourceGrade.L3
    assert "未知域名" in result["reason"]


@pytest.mark.parametrize(
    "url",
    [
        "https://unknown-official.example.org",
        "http://www.local-government.example/notice/1",
    ],
)
def test_unknown_domain_official_keyword_can_promote_to_l1(url):
    result = classify_source(url, "官方公告：关于公开征求意见的通知")
    assert result["grade"] == SourceGrade.L1
    assert "官方公告" in result["reason"]


def test_l1_domain_wins_over_self_media_words():
    result = classify_source(
        "https://www.sse.com.cn/disclosure/announcement/",
        "该自媒体文章转述了公告，但本页面为交易所官方页面",
    )
    assert result["grade"] == SourceGrade.L1


def test_l1_domain_wins_over_other_domain_text():
    result = classify_source("https://www.cninfo.com.cn/finalpage/2026-12-04/1.PDF", "雪球")
    assert result["grade"] == SourceGrade.L1


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("HTTPS://WWW.SSE.COM.CN/disclosure", SourceGrade.L1),
        ("https://WWW.CLS.CN/detail/1", SourceGrade.L2),
        ("https://FINANCE.EASTMONEY.COM/a/1.html", SourceGrade.L3),
        ("https://XUEQIU.COM/123/456", SourceGrade.L4),
        ("//www.szse.cn/disclosure", SourceGrade.L1),
        ("www.cninfo.com.cn/new/disclosure", SourceGrade.L1),
        ("https://www.hkexnews.hk/listedco/listconews/main.htm", SourceGrade.L1),
        ("https://www.sse.com.cn./disclosure", SourceGrade.L1),
        ("https://guba.eastmoney.com/news,600519,1.html", SourceGrade.L4),
        ("https://blog.eastmoney.com/u/123", SourceGrade.L4),
    ],
)
def test_case_scheme_trailing_dot_and_specific_subdomains(url, expected):
    assert classify_source(url)["grade"] == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://sse.com.cn.evil.example/article",
        "https://evil-sse.com.cn/article",
        "https://sse.com.cn@evil.example/article",
        "https://news.example.org/https://www.sse.com.cn",
    ],
)
def test_lookalike_and_path_domain_cannot_claim_l1(url):
    assert classify_source(url)["grade"] != SourceGrade.L1


@pytest.mark.parametrize(
    "url",
    [None, "", "   ", "not a url", "https://[::1", "://bad", 123, object()],
)
def test_missing_or_malformed_url_is_stable(url):
    result = classify_source(url, None)
    assert set(result) == {"grade", "reason"}
    assert result["grade"] in {SourceGrade.L1, SourceGrade.L2, SourceGrade.L3, SourceGrade.L4}
    assert isinstance(result["reason"], str) and result["reason"]


@pytest.mark.parametrize("text", [None, "", "   ", 123, object()])
def test_empty_or_non_string_text_is_stable(text):
    result = classify_source("", text)
    assert result["grade"] == SourceGrade.L4


def test_no_url_and_no_keyword_defaults_l4():
    assert classify_source("", "")["grade"] == SourceGrade.L4
    assert classify_source(None, "普通正文，没有来源名称")["grade"] == SourceGrade.L4


def test_result_is_json_serializable_and_classification_is_deterministic():
    args = ("https://www.sse.com.cn/disclosure", "交易所公告")
    first = classify_source(*args)
    second = classify_source(*args)
    assert first == second
    assert json.loads(json.dumps(first, ensure_ascii=False)) == first
    assert set(first) == {"grade", "reason"}


# ---------- T06/T07 集成：搜索、指标与报告 ----------


def _search_service():
    from backend.config import Settings
    from backend.tools.search import SearchService

    return SearchService(Settings(), {})


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


def test_search_item_defaults_and_format_always_regrade():
    from dataclasses import fields

    from backend.tools.search import SearchItem

    item_fields = {field.name: field for field in fields(SearchItem)}
    assert item_fields["grade"].default == ""
    assert item_fields["grade_reason"].default == ""

    item = SearchItem(
        title="交易所公告", url="https://www.sse.com.cn/disclosure",
        published_at=_now_iso())
    assert item.grade == "L1" and item.grade_reason

    svc = _search_service()
    result = svc._format([item], cached=False, query="公告")
    news = result["news"][0]
    assert news["grade"] == "L1" and news["grade_reason"]

    # 不信任已有等级；即使外部对象被改写，格式化时仍按当前证据重算。
    item.title = "普通新闻标题"
    item.url = "https://xueqiu.com/123/456"
    item.grade = "L1"
    item.grade_reason = "stale"
    regenerated = svc._format([item], cached=True, query="公告")["news"][0]
    assert regenerated["grade"] == "L4"
    assert regenerated["grade_reason"] != "stale"


def test_cache_key_unchanged_and_cache_hit_upgrades_legacy_records():
    import hashlib
    import time

    svc = _search_service()
    key = svc._cache_key("  Q  ", "600519", 24)
    assert key == hashlib.sha256(b"q|600519|24").hexdigest()
    assert svc._cache_key("q", "600519", 24) == key

    old_record = {
        "title": "财联社报道", "url": "https://www.cls.cn/detail/1",
        "source": "bocha", "published_at": _now_iso(), "snippet": "",
        "sentiment": "neutral",
    }
    svc._cache[key] = (time.time(), [old_record])
    hits = svc._cache_get(key, 60)
    assert hits is not None and hits[0].grade == "L2"
    assert hits[0].grade_reason

    # 命中缓存后也重新分级，而不是只沿用首次写入的结果。
    hits[0].url = "https://guba.eastmoney.com/news,600519,1.html"
    regraded = svc._cache_get(key, 60)
    assert regraded[0].grade == "L4"

    formatted = svc._format([old_record], cached=True, query="q")
    assert formatted["news"][0]["grade"] == "L2"
    assert "grade_reason" in formatted["news"][0]


def test_high_grade_source_ratio_search_citations_and_empty_denominator():
    from eval.metrics import high_grade_source_ratio

    sources = [
        {"grade": "L1"}, {"grade": "L2"}, {"grade": "L3"}, {"grade": "L4"},
    ]
    assert high_grade_source_ratio(sources) == pytest.approx(0.5)
    assert high_grade_source_ratio({"news": sources}) == pytest.approx(0.5)
    assert high_grade_source_ratio({"citations": sources}) == pytest.approx(0.5)
    assert high_grade_source_ratio(
        {"result": {"news": sources}}) == pytest.approx(0.5)
    assert high_grade_source_ratio(
        [{"tool": "search_news", "result": {"news": sources}}]
    ) == pytest.approx(0.5)
    assert high_grade_source_ratio(citations=sources) == pytest.approx(0.5)

    from backend.reports.models import Citation as ReportCitation

    citation_objects = [ReportCitation(n=1, grade="L1"), ReportCitation(n=2, grade="L3")]
    assert high_grade_source_ratio(citation_objects) == pytest.approx(0.5)

    # 无 grade 的旧 citations 尝试依据 URL 补分级；空分母返回 None。
    legacy = [
        {"url": "https://www.cninfo.com.cn/finalpage/1.PDF", "excerpt": "公告"},
        {"url": "", "excerpt": "无来源线索"},
    ]
    assert high_grade_source_ratio(legacy) == pytest.approx(0.5)
    assert high_grade_source_ratio([]) is None
    assert high_grade_source_ratio({"news": []}) is None
    assert high_grade_source_ratio(None) is None


def _report_spec() -> dict:
    return {
        "report_id": "rpt_grade_test", "title": "信源等级测试",
        "subtitle": "", "created_at": "2026-12-04 12:00:00",
        "spec_hash": "hash", "max_table_rows": 200,
        "blocks": [], "sources": [], "datasets": [], "disclaimer": "测试声明",
    }


def _citations() -> list[dict]:
    return [
        {"n": 1, "tool": "search_news", "title": "上交所公告",
         "url": "https://www.sse.com.cn/disclosure", "grade": "L1",
         "grade_reason": "官方/交易所域名: sse.com.cn"},
        {"n": 2, "tool": "search_news", "title": "雪球个人观点",
         "url": "https://xueqiu.com/123/456", "grade": "L4",
         "grade_reason": "自媒体/博客域名: xueqiu.com"},
    ]


def test_report_citation_schema_is_backward_compatible():
    from backend.reports.models import Citation

    old = Citation.model_validate({
        "n": 1, "tool": "search_news", "ts": "12:00:00", "excerpt": "旧引用",
    })
    assert old.grade == "" and old.grade_reason == ""
    assert old.url == "" and old.title == ""


def test_html_docx_xlsx_preserve_and_style_grades(tmp_path):
    import openpyxl
    from docx import Document

    from backend.reports.docx_report import render_docx
    from backend.reports.html_report import render_html
    from backend.reports.xlsx_report import render_xlsx

    spec = {**_report_spec(), "citations": _citations()}
    html_path = render_html(spec, tmp_path)
    html = html_path.read_text(encoding="utf-8")
    assert "外部引用与信源等级" in html
    assert "L1" in html and "L4" in html
    assert "官方/交易所域名" in html and "自媒体/博客域名" in html
    assert "citation-l1" in html and "citation-l4" in html

    docx_path = render_docx(spec, tmp_path)
    doc = Document(docx_path)
    paragraphs = doc.paragraphs
    text = "\n".join(p.text for p in paragraphs)
    assert "信源等级：L1" in text and "信源等级：L4" in text
    assert "官方/交易所域名" in text and "自媒体/博客域名" in text
    l1_paragraph = next(p for p in paragraphs if "上交所公告" in p.text)
    l4_paragraph = next(p for p in paragraphs if "雪球个人观点" in p.text)
    assert any(run.bold for run in l1_paragraph.runs)
    assert any(str(run.font.color.rgb) == "8A939C" for run in l4_paragraph.runs
               if "雪球个人观点" in run.text)

    xlsx_path = render_xlsx(spec, tmp_path)
    workbook = openpyxl.load_workbook(xlsx_path)
    overview = workbook["报告概览"]
    values = [cell.value for row in overview.iter_rows() for cell in row]
    assert "L1" in values and "L4" in values
    assert any("官方/交易所域名" in str(value) for value in values if value)
    grade_cells = {cell.value: cell for row in overview.iter_rows() for cell in row
                   if cell.value in {"L1", "L4"}}
    assert grade_cells["L1"].font.bold is True
    assert grade_cells["L4"].font.color.rgb.endswith("8A939C")


def test_report_service_persists_and_renders_request_citations(tmp_path):
    from docx import Document

    from backend.analysis.service import AnalysisService
    from backend.config import Settings
    from backend.datasets.service import DatasetService
    from backend.query.engine import QueryAuditStore, QueryEngine
    from backend.reports.models import ReportComposeRequest
    from backend.reports.service import ReportService

    settings = Settings(db_path=str(tmp_path / "e2e.db"))
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    from backend.db import Database

    db = Database(tmp_path / "e2e.db")
    datasets = DatasetService(db, settings)
    query = QueryEngine(datasets, QueryAuditStore(db), settings.datasets.workspace_dir)
    service = ReportService(db, settings, AnalysisService(datasets, settings), query)
    request = ReportComposeRequest.model_validate({
        "title": "带引用报告",
        "blocks": [{"type": "text", "title": "摘要", "text": "没有数字的叙述。"}],
        "citations": _citations(),
    })
    spec = service.compose(request)
    assert spec["citations"][0]["grade"] == "L1"
    assert service.get(spec["report_id"])["citations"][1]["grade"] == "L4"
    report_dir = tmp_path / "reports" / spec["report_id"]
    assert "信源等级：L1" in "\n".join(
        p.text for p in Document(report_dir / "report.docx").paragraphs)
    assert "L4" in (report_dir / "report.html").read_text(encoding="utf-8")


def test_legacy_report_and_grade_less_citation_render_normally(tmp_path):
    from docx import Document

    from backend.reports.docx_report import render_docx
    from backend.reports.html_report import render_html
    from backend.reports.xlsx_report import render_xlsx

    legacy_spec = {
        **_report_spec(),
        "request": {"title": "旧报告", "blocks": []},
        "citations": [{"n": 1, "tool": "search_news", "ts": "", "excerpt": "旧引用"}],
    }
    html = render_html(legacy_spec, tmp_path).read_text(encoding="utf-8")
    assert "旧引用" in html and "无分级信息" not in html
    assert "—" in html
    docx_text = "\n".join(p.text for p in Document(render_docx(legacy_spec, tmp_path)).paragraphs)
    assert "旧引用" in docx_text and "信源等级：—" in docx_text
    assert render_xlsx(legacy_spec, tmp_path).is_file()

    no_citation_spec = _report_spec()
    clean_html = render_html(no_citation_spec, tmp_path).read_text(encoding="utf-8")
    assert "外部引用与信源等级" not in clean_html
    assert render_docx(no_citation_spec, tmp_path).is_file()
    assert render_xlsx(no_citation_spec, tmp_path).is_file()


# ---------- I-3：submit_research_report 保留 url/title/grade ----------


def _research_payload(citations: list[dict]) -> dict:
    return {
        "meta": {"symbol": "600519", "name": "贵州茅台",
                 "data_as_of": "2026-12-04 10:00",
                 "generated_at": "2026-12-04 10:05"},
        "sections": [{"type": "text", "text": "a [1]"},
                     {"type": "text", "text": "b [2] [3]"},
                     {"type": "text", "text": "c [4]"}],
        "citations": citations,
        "verdict": "neutral",
        "thesis_digest": "中性",
        "risk_disclosure": "本报告由教学演示智能体生成，仅供课程学习使用，"
                           "不构成任何投资建议；数据可能存在延迟或误差，"
                           "请以交易所官方信息为准。",
    }


async def _submit(citations: list[dict]) -> dict:
    from backend.tools.research import ResearchTools

    return await ResearchTools(None, None, None).submit_research_report(
        **_research_payload(citations))


async def test_submit_research_report_keeps_source_fields_and_backfills_grade():
    from backend.reports.models import report_citations

    result = await _submit([
        {"n": 1, "tool": "search_news", "ts": "2026-12-04", "excerpt": "公告",
         "title": "上交所公告", "url": "https://www.sse.com.cn/disclosure",
         "grade": "L1", "grade_reason": "官方/交易所域名: sse.com.cn"},
        {"n": 2, "tool": "search_news", "ts": "2026-12-04", "excerpt": "观点",
         "title": "雪球个人观点", "url": "https://xueqiu.com/123/456",
         "grade": "L4", "grade_reason": "自媒体/博客域名: xueqiu.com"},
        {"n": 3, "tool": "search_news", "ts": "2026-12-04", "excerpt": "披露",
         "title": "巨潮公告", "url": "https://www.cninfo.com.cn/finalpage/1.PDF"},
        {"n": 4, "tool": "get_financial", "ts": "2026-12-04", "excerpt": "营收"},
    ])
    assert result["ok"] is True
    rows = {c["n"]: c for c in result["report"]["citations"]}
    assert rows[1]["url"] == "https://www.sse.com.cn/disclosure"
    assert rows[1]["title"] == "上交所公告"
    assert rows[1]["grade"] == SourceGrade.L1 and rows[1]["grade_reason"]
    assert rows[2]["grade"] == SourceGrade.L4 and rows[2]["grade_reason"]
    # 缺 grade 但有 url → 按规则补分级（含 reason）
    assert rows[3]["grade"] == SourceGrade.L1 and rows[3]["grade_reason"]
    # 既无 url 也无 grade → 留空
    assert (rows[4]["url"], rows[4]["title"]) == ("", "")
    assert (rows[4]["grade"], rows[4]["grade_reason"]) == ("", "")

    spec_rows = {c["n"]: c for c in report_citations({"final_report": result["report"]})}
    assert spec_rows[1]["url"] == "https://www.sse.com.cn/disclosure"
    assert spec_rows[1]["title"] == "上交所公告"
    assert spec_rows[1]["grade"] == SourceGrade.L1
    assert spec_rows[2]["grade"] == SourceGrade.L4
    assert spec_rows[3]["grade"] == SourceGrade.L1
    assert spec_rows[4]["grade"] == ""


async def test_submit_research_report_legacy_citations_still_pass():
    from backend.reports.models import report_citations
    from backend.tools.research import Citation

    result = await _submit([
        {"n": n, "tool": "get_quote", "ts": "2026-12-04", "excerpt": f"e{n}"}
        for n in (1, 2, 3, 4)
    ])
    assert result["ok"] is True
    for row in result["report"]["citations"]:
        assert (row["title"], row["url"]) == ("", "")
        assert (row["grade"], row["grade_reason"]) == ("", "")
    assert all(c["grade"] == "" for c in
               report_citations({"final_report": result["report"]}))

    old = Citation.model_validate({
        "n": 1, "tool": "get_quote", "ts": "12:00:00", "excerpt": "旧引用",
    })
    assert (old.title, old.url, old.grade, old.grade_reason) == ("", "", "", "")
