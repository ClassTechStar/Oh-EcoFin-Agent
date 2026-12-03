"""独立信源权威度分级：纯规则、无网络访问。

分级约定：
- L1：监管机构、交易所、法定披露平台及强公告关键词；
- L2：权威媒体；
- L3：主流财经媒体，以及无法识别的域名（保守默认）；
- L4：自媒体、股吧、个人博客等；无 URL 且无有效来源线索时也归为 L4。

域名只按“等于或为其子域”匹配，避免把 ``sse.com.cn.evil.com`` 或 URL
路径中的官方域名误认为官方来源。已知域名不会被正文中的“自媒体”等词
降级；L1 域名始终优先。
"""

from __future__ import annotations

from urllib.parse import urlsplit

__all__ = ["SourceGrade", "classify_source"]


class SourceGrade:
    """信源等级常量。"""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"


_L1_DOMAINS = (
    "sse.com.cn",
    "szse.cn",
    "bse.cn",
    "csrc.gov.cn",
    "pbc.gov.cn",
    "cninfo.com.cn",
    "hkexnews.hk",
    "hkex.com.hk",
    "neeq.com.cn",
)

_L2_DOMAINS = (
    "cls.cn",
    "stcn.com",
    "news.cn",
    "xinhuanet.com",
    "people.com.cn",
    "people.cn",
    "cctv.com",
    "cctv.cn",
    "cntv.cn",
    "cs.com.cn",
    "cnstock.com",
    "zqrb.cn",
    "chinanews.com.cn",
    "chinanews.com",
    "cnr.cn",
)

_L3_DOMAINS = (
    "eastmoney.com",
    "sina.com.cn",
    "finance.qq.com",
    "10jqka.com.cn",
    "yicai.com",
    "jiemian.com",
    "wallstreetcn.com",
)

# 这些域名可能同时命中 L3 的父域名（例如 guba.eastmoney.com），因此
# 在 L2/L3 之前检查；通用 blog./guba. 主机名还会额外识别。
_L4_DOMAINS = (
    "baijiahao.baidu.com",
    "zhihu.com",
    "xueqiu.com",
    "guba.eastmoney.com",
    "caifuhao.eastmoney.com",
    "mp.weixin.qq.com",
    "mp.toutiao.com",
    "toutiao.com",
    "om.qq.com",
    "blog.csdn.net",
    "blog.sina.com.cn",
    "guba.sina.com.cn",
    "github.io",
    "blogspot.com",
    "wordpress.com",
    "medium.com",
)

_L1_TEXT_KEYWORDS = (
    "上市公司公告",
    "公司公告",
    "交易所公告",
    "证券交易所公告",
    "上交所公告",
    "深交所公告",
    "北交所公告",
    "港交所公告",
    "证监会公告",
    "监管公告",
    "官方公告",
    "公告全文",
    "公告原文",
    "发布公告",
    "巨潮资讯",
    "company announcement",
    "exchange announcement",
    "official announcement",
)

_L2_TEXT_KEYWORDS = (
    "财联社",
    "证券时报",
    "新华网",
    "新华社",
    "人民网",
    "央视新闻",
    "中央电视台",
    "中国证券报",
    "上海证券报",
    "证券日报",
)

_L3_TEXT_KEYWORDS = (
    "东方财富",
    "新浪财经",
    "腾讯财经",
    "同花顺",
    "第一财经",
    "界面新闻",
    "华尔街见闻",
)

_L4_TEXT_KEYWORDS = (
    "百家号",
    "知乎",
    "雪球",
    "股吧",
    "微信公众号",
    "公众号",
    "头条号",
    "个人博客",
    "自媒体",
)


def _normalise_text(value: object) -> str:
    """把任意输入安全转为可匹配文本；非字符串视为空。"""
    return value.casefold() if isinstance(value, str) else ""


def _extract_host(url: object) -> str:
    """提取小写主机名；畸形、缺失或非字符串 URL 返回空字符串。"""
    if not isinstance(url, str):
        return ""
    candidate = url.strip()
    if not candidate:
        return ""

    # 支持省略协议的域名，但不把 "not-a-url" 这类无点字符串当作域名。
    if "://" not in candidate and not candidate.startswith("//"):
        authority = candidate.split("/", 1)[0]
        if "." not in authority:
            return ""
        candidate = "//" + candidate

    try:
        host = urlsplit(candidate).hostname
    except ValueError:
        return ""

    if not host or any(ch.isspace() for ch in host):
        return ""
    return host.rstrip(".").casefold()


def _match_domain(host: str, domains: tuple[str, ...]) -> str:
    """返回最长的后缀匹配域名，避免父域名覆盖更具体的子域规则。"""
    return max(
        (domain for domain in domains if host == domain or host.endswith(f".{domain}")),
        key=len,
        default="",
    )


def _first_keyword(text: str, keywords: tuple[str, ...]) -> str:
    return next((keyword for keyword in keywords if keyword in text), "")


def _result(grade: str, reason: str) -> dict[str, str]:
    """返回普通字典，可直接 json.dumps 或写入搜索结果。"""
    return {"grade": grade, "reason": reason}


def classify_source(url: object, text: object = "") -> dict[str, str]:
    """根据 URL 主机名和正文关键词评估信源权威度。

    Args:
        url: 文章 URL，也允许 None、空串或畸形值。
        text: 标题、摘要或正文；None 与非字符串按空文本处理。

    Returns:
        ``{"grade": "L1" | "L2" | "L3" | "L4", "reason": str}``。
        函数无副作用、无网络请求，相同输入始终得到相同结果。
    """
    host = _extract_host(url)

    # L1 域名拥有最高优先级，正文里的“自媒体”等词不能将其降级。
    if host:
        matched = _match_domain(host, _L1_DOMAINS)
        if matched:
            return _result(SourceGrade.L1, f"官方/交易所域名: {matched}")

    normalized_text = _normalise_text(text)
    official_keyword = _first_keyword(normalized_text, _L1_TEXT_KEYWORDS)
    if official_keyword:
        return _result(SourceGrade.L1, f"正文命中官方公告关键词: {official_keyword}")

    if host:
        matched = _match_domain(host, _L4_DOMAINS)
        if not matched and (
            host.startswith("blog.") or host.startswith("guba.") or ".blog." in host
        ):
            matched = host.split(".", 1)[0]
        if matched:
            return _result(SourceGrade.L4, f"自媒体/博客域名: {matched}")

        matched = _match_domain(host, _L2_DOMAINS)
        if matched:
            return _result(SourceGrade.L2, f"权威媒体域名: {matched}")

        matched = _match_domain(host, _L3_DOMAINS)
        if matched:
            return _result(SourceGrade.L3, f"主流财经域名: {matched}")

        return _result(SourceGrade.L3, "未知域名，按保守规则默认 L3")

    # 没有可用域名时，来源名称/正文关键词可提供额外线索。
    l2_keyword = _first_keyword(normalized_text, _L2_TEXT_KEYWORDS)
    if l2_keyword:
        return _result(SourceGrade.L2, f"文本命中权威媒体名称: {l2_keyword}")

    l4_keyword = _first_keyword(normalized_text, _L4_TEXT_KEYWORDS)
    if l4_keyword:
        return _result(SourceGrade.L4, f"文本命中自媒体关键词: {l4_keyword}")

    l3_keyword = _first_keyword(normalized_text, _L3_TEXT_KEYWORDS)
    if l3_keyword:
        return _result(SourceGrade.L3, f"文本命中主流财经名称: {l3_keyword}")

    return _result(SourceGrade.L4, "无有效 URL 且未识别到权威来源关键词，默认 L4")
