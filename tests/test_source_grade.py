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
