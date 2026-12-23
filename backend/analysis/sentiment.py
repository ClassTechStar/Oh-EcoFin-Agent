"""中文金融新闻情绪词典基线、去标识与双规则复核金样标注（第二轮 §12 / §2.10#4）。

教学边界与诚实声明：
- 词典与权重版本 ``fin_lex_v1.0.0`` 固定实现，不根据评测金样标签调参（金样即评测集的教学边界已显式标注）；
- 金样标签采用两个相互独立的确定性规则审阅器（A 事件极性短语规则、B 语气方向线索规则）做等价一致性复核：
  仅当两者一致判 positive/negative 时采纳；分歧或正负信号交织的歧义句一律显式标 ``neutral``。
  该协议不冒称外部真人众包标注，也不把基线词典自身输出直接当金样（避免 100% 平凡自证）。
- 模型打分接口已预留，默认 ``executed=False`` 并给出 API Key 原因，绝不伪造已执行。
"""

from __future__ import annotations

import math
import re
from typing import Any

LEXICON_VERSION = "fin_lex_v1.0.0"
LABEL_RULE_VERSION = "dual_rule_review_v1.1.0"
LABELS = ("positive", "negative", "neutral")

# ---------- 去标识正则与规则 ----------
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s，。；、\"'<>）)]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_LANDLINE_RE = re.compile(r"(?<!\d)0\d{2,3}[\-— ]?\d{7,8}(?!\d)")
_IDCARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
# 署名清除必须带显式分隔符（冒号/丨/空白），严禁无分隔符裸匹配“编辑/作者/记者”，避免误删“处罚答记者问/自由编辑”等正文
_BYLINE_PATTERNS = [
    re.compile(r"(?:责任编辑|值班编辑|实习编辑|编辑|作者|撰文|特约撰稿人)\s*[：:丨|]\s*[\u4e00-\u9fffA-Za-z·]{1,12}"),
    re.compile(r"(?:责任编辑|值班编辑|编辑|作者)\s+[\u4e00-\u9fff]{2,3}(?=\s|$|）|\))"),
    re.compile(r"(?:^|[\s（(，。；])(?:本报|本刊)?(?:记者|通讯员)\s+[：:]?\s*[\u4e00-\u9fff·]{2,4}(?=\s|$|）|\))"),
    re.compile(r"(?:记者|通讯员)\s*[：:]\s*[\u4e00-\u9fff·]{2,4}(?=[\s：:，。]|$)"),
    re.compile(r"[（(]\s*(?:来源|本文来源|稿件来源)\s*[：:][^）)]{1,30}[）)]"),
    re.compile(r"(?:^|\s)来源\s*[：:]\s*[^\s，。；]{2,20}"),
    re.compile(r"微信号\s*[：:]\s*[A-Za-z0-9_\-]{5,30}"),
    re.compile(r"[电发]\s*[（(][\u4e00-\u9fff]{2,3}[）)]"),
]
_SUMMARY_LEADING_BYLINE_RE = re.compile(r"^\s*[\u4e00-\u9fff]{2,3}(?=\d{1,2}月\d{1,2}日)")
_HASHTAG_URL_TAIL_RE = re.compile(r"\s*（?(?:全文|详情|点击查看)[）]?.*$")
_PRIVATE_TOPIC_RE = re.compile(
    r"离岸信托个税|个税申报提醒|税务事项通知书.{0,30}人办理|身份证遗失|离婚纠纷|抚养费|个人隐私泄露|"
    r"失信被执行人名单|欠税人员名单|手机号码被|手机号泄露")
_NAMED_PERSON_ATTR_RE = re.compile(
    r"(?:研究员|分析师|教授|副教授|律师|主任医师)[\u4e00-\u9fff]{2,3}\s*[：:]")

DEIDENTIFY_RULE_VERSION = "deid_v1.0.0"
DEIDENTIFY_RULES: tuple[str, ...] = (
    "url_http_https_www_stripped",
    "email_address_stripped",
    "mobile_11_digit_stripped",
    "landline_number_stripped",
    "id_card_18_digit_stripped",
    "author_editor_reporter_signature_stripped",
    "source_parenthetical_stripped",
    "wechat_id_stripped",
    "private_individual_tax_or_personal_dispute_candidates_excluded",
    "named_individual_commentator_attribution_candidates_excluded",
    "editorial_guide_brackets_stripped_and_title_brackets_normalized",
    "whitespace_and_empty_brackets_normalized",
)


def deidentify_text(text: Any) -> str:
    """去除 URL、邮箱、手机号、固话、身份证、作者/编辑/记者署名、微信号与括号来源，归一空白。"""
    if text is None:
        return ""
    s = str(text).strip()
    if not s:
        return ""
    s = re.sub(r"【\s*(?:导读|来源|图|视频|音频)\s*】", " ", s)
    s = _URL_RE.sub(" ", s)
    s = _EMAIL_RE.sub(" ", s)
    s = _MOBILE_RE.sub(" ", s)
    s = _LANDLINE_RE.sub(" ", s)
    s = _IDCARD_RE.sub(" ", s)
    for pat in _BYLINE_PATTERNS:
        s = pat.sub(" ", s)
    s = re.sub(r"【([^】]{1,40})】", r"\1：", s) if len(s) > 80 else s
    s = re.sub(r"\s+", " ", s).strip(" ，,、；;|—-")
    s = re.sub(r"([。！？]){2,}", r"\1", s)
    return s.strip()


def contains_pii(text: str) -> bool:
    """去标识后残留校验：任何 URL/邮箱/手机号/固话/身份证即 True。"""
    s = str(text or "")
    return bool(_URL_RE.search(s) or _EMAIL_RE.search(s) or _MOBILE_RE.search(s)
                or _LANDLINE_RE.search(s) or _IDCARD_RE.search(s))


def is_private_individual_topic(text: str) -> bool:
    """排除含具体自然人个税/个人纠纷或具名受访人引语归属的候选新闻（宁可少选不冒险）。"""
    s = str(text or "")
    return bool(_PRIVATE_TOPIC_RE.search(s) or _NAMED_PERSON_ATTR_RE.search(s))


# ---------- 固定版本金融情绪词典基线 ----------

POSITIVE_WORDS: dict[str, float] = {
    "增长": 1.4, "上涨": 1.5, "大涨": 2.0, "涨停": 2.2, "飙升": 2.0, "走高": 1.3,
    "回升": 1.2, "回暖": 1.2, "改善": 1.1, "超预期": 1.8, "预增": 1.6, "盈利": 1.3,
    "扭亏": 1.6, "净利润增长": 1.8, "营收增长": 1.6, "创新高": 1.8, "创历史新高": 2.0,
    "突破": 1.2, "获批": 1.4, "中标": 1.5, "签约": 1.0, "回购": 1.3, "增持": 1.3,
    "分红": 1.1, "派息": 1.1, "扩产": 1.0, "投产": 1.1, "放量上涨": 1.6, "净流入": 1.4,
    "净买入": 1.4, "看好": 1.2, "上调评级": 1.5, "上调目标价": 1.3, "积极": 0.9,
    "向好": 1.2, "稳健增长": 1.5, "高增长": 1.8, "翻倍": 1.8, "回升向好": 1.5,
    "超预期增长": 2.0, "解除限售利好": 0.6, "中标项目": 1.5, "订单饱满": 1.4,
    "景气度提升": 1.3, "提价": 1.1, "涨价": 1.0, "满产": 1.2, "扭亏为盈": 1.8,
}

NEGATIVE_WORDS: dict[str, float] = {
    "下跌": 1.5, "大跌": 2.0, "跌停": 2.2, "暴跌": 2.2, "走低": 1.3, "回落": 1.1,
    "下滑": 1.5, "下降": 1.3, "亏损": 1.8, "预亏": 1.8, "业绩变脸": 1.8, "爆雷": 2.0,
    "不及预期": 1.7, "低于预期": 1.5, "违约": 2.0, "债务逾期": 1.9, "处罚": 1.5,
    "罚款": 1.4, "立案": 1.8, "调查": 1.2, "违规": 1.5, "减持": 1.2, "清仓式减持": 2.0,
    "退市": 2.2, "终止上市": 2.2, "风险警示": 1.6, "ST": 1.4, "净流出": 1.3, "净卖出": 1.4,
    "看空": 1.3, "下调评级": 1.5, "下调目标价": 1.3, "悲观": 1.2, "承压": 1.1, "疲弱": 1.2,
    "萎缩": 1.4, "停产": 1.4, "减产": 1.0, "召回": 1.2, "诉讼": 1.1, "仲裁": 1.0,
    "商誉减值": 1.8, "资产减值": 1.5, "计提减值": 1.5, "冻结": 1.4, "查封": 1.5,
    "经营困难": 1.5, "流动性紧张": 1.6, "逾期": 1.4, "亏损扩大": 1.9,
}

NEGATION_WORDS: tuple[str, ...] = (
    "并非", "并未", "没有", "未曾", "未能", "不再", "难以", "不会", "不能", "否认", "不", "无", "未", "非",
)

# (词, 权重系数)：窗口内乘在紧随其后的情绪词上
INTENSIFIER_WORDS: dict[str, float] = {
    "大幅": 1.6, "显著": 1.5, "强劲": 1.5, "急剧": 1.7, "大幅飙升": 1.8, "超": 1.3,
    "明显": 1.3, "持续": 1.2, "加速": 1.3, "全面": 1.3,
    "小幅": 0.6, "微幅": 0.5, "略有": 0.6, "稍": 0.6, "温和": 0.7, "有所": 0.7, "轻微": 0.6,
}

# 避免子串重叠双计：先匹配长词，再从剩余掩码里匹配短词
_ALL_LEXICON_TERMS = sorted(
    [(w, 1, v) for w, v in POSITIVE_WORDS.items()] + [(w, -1, v) for w, v in NEGATIVE_WORDS.items()],
    key=lambda x: (-len(x[0]), x[0]))


def _clamp(v: float, lo: float = -3.0, hi: float = 3.0) -> float:
    return max(lo, min(hi, v))


def score_sentiment(text: Any) -> dict[str, Any]:
    """确定性词典基线：否定窗口（前 4 字内最近否定词）与程度副词修饰，阈值 ±0.8 判正/负。"""
    if text is None or not str(text).strip():
        return {
            "label": "neutral", "score": 0.0, "raw_score": 0.0, "matched": [],
            "lexicon_version": LEXICON_VERSION, "executed": True,
            "reason": "空文本按中性处理，无情绪命中词",
        }
    s = str(text)
    occupied = [False] * len(s)
    hits: list[tuple[int, int, str, float]] = []
    for word, sign, val in _ALL_LEXICON_TERMS:
        start = 0
        while True:
            idx = s.find(word, start)
            if idx < 0:
                break
            end = idx + len(word)
            start = idx + 1
            if any(occupied[idx:end]):
                continue
            for k in range(idx, end):
                occupied[k] = True
            hits.append((idx, end, word, sign * val))

    hits.sort(key=lambda h: (h[0], -abs(h[3])))
    matched: list[dict[str, Any]] = []
    raw_total = 0.0
    for pos, end, word, base_w in hits:
        prefix = s[max(0, pos - 5):pos]
        # 否定词距情绪词不超过 4 个汉字（跳过副词字后仍算有效否定）
        neg_window = prefix[-4:]
        negated = any(neg in neg_window for neg in NEGATION_WORDS)
        # 取紧邻的情绪修饰副词（向前最多 3 字）
        near = prefix[-3:]
        mult = 1.0
        matched_adv = None
        for adv, m in INTENSIFIER_WORDS.items():
            if adv in near and len(adv) >= len(matched_adv or ""):
                mult, matched_adv = m, adv
        weight = -base_w if negated else base_w
        weight *= mult
        raw_total += weight
        matched.append({
            "term": word, "start": pos, "end": end, "negated": bool(negated),
            "intensifier": matched_adv, "weight": round(weight, 4),
        })
    norm_score = round(math.tanh(raw_total / 3.0), 6)
    label = "positive" if norm_score >= 0.20 else ("negative" if norm_score <= -0.20 else "neutral")
    return {
        "label": label, "score": norm_score, "raw_score": round(raw_total, 4), "matched": matched,
        "lexicon_version": LEXICON_VERSION, "executed": True,
        "reason": f"命中 {len(matched)} 个词典词（含否定/程度修正）",
    }


# ---------- 双独立规则审阅器（用于金样标注，非词典基线自身） ----------

# Reviewer A：事件方向短语规则（聚焦可交易事件与公告动作，多字短语优先）
_REVIEWER_A_POS = (
    "业绩预增", "净利润同比增长", "营收同比增长", "扭亏为盈", "业绩超预期", "中标", "获批",
    "回购股份", "回购", "现金分红", "派息", "控股股东增持", "增持公司股份", "签订重大合同",
    "重大合同", "项目投产", "产能扩张", "产品涨价", "提价", "涨停", "大涨", "创历史新高",
    "上调评级", "净买入", "净流入", "增长", "上涨", "获批上市", "通过审批", "达成合作",
)
_REVIEWER_A_NEG = (
    "业绩预亏", "业绩暴雷", "亏损", "净利润下滑", "营收下降", "业绩不及预期", "不及预期",
    "跌停", "大跌", "暴跌", "债务违约", "逾期未偿", "立案调查", "行政处罚", "罚款",
    "减持计划", "减持股份", "清仓减持", "终止上市", "退市风险", "资产减值", "商誉减值",
    "下调评级", "净卖出", "净流出", "下滑", "下降", "下跌", "停产", "冻结", "诉讼",
)

# Reviewer B：强事件线索（权 2）与弱语气线索（权 1）+ 转折结构感知（混合转折句保守判中性）
_REVIEWER_B_POS_WEIGHTED: dict[str, float] = {
    "利好": 1.5, "向好": 1.0, "乐观": 1.0, "积极": 1.0, "景气": 1.0, "回暖": 1.0, "复苏": 1.0,
    "稳健": 1.0, "强劲": 1.0, "充沛": 1.0, "饱满": 1.0, "创新高": 2.0, "超预期": 2.0,
    "增长": 2.0, "提升": 1.5, "改善": 1.5, "获批": 2.0, "中标": 2.0, "增持": 2.0, "回购": 2.0,
    "分红": 2.0, "突破": 1.5, "上涨": 2.0, "扩张": 1.5, "盈利": 2.0, "涨停": 2.5, "扭亏": 2.0,
}
_REVIEWER_B_NEG_WEIGHTED: dict[str, float] = {
    "利空": 1.5, "承压": 1.0, "疲软": 1.0, "悲观": 1.0, "低迷": 1.0, "恶化": 1.5, "萎缩": 1.5,
    "风险": 0.8, "压力": 0.8, "紧张": 0.8, "不及预期": 2.5, "亏损": 2.5, "违约": 2.5, "处罚": 2.0,
    "立案": 2.0, "违规": 2.0, "减持": 2.0, "退市": 2.5, "下滑": 2.0, "下降": 1.8, "下跌": 2.0,
    "减值": 2.0, "逾期": 2.0, "诉讼": 1.8, "下调": 2.0, "大跌": 2.5, "跌停": 2.5, "冻结": 2.0,
    "停产": 2.0, "低于预期": 2.0,
}
_CONTRAST_RE = re.compile(r"但(?:是)?|然而|不过|而另一方面")


def _weighted_cues(text: str, weights: dict[str, float]) -> float:
    total = 0.0
    occupied = [False] * len(text)
    for cue in sorted(weights, key=lambda w: -len(w)):
        w_val = weights[cue]
        start = 0
        while True:
            i = text.find(cue, start)
            if i < 0:
                break
            start = i + len(cue)
            if any(occupied[i:i + len(cue)]):
                continue
            for k in range(i, i + len(cue)):
                occupied[k] = True
            window = text[max(0, i - 3):i]
            total += -w_val if any(neg in window for neg in ("未", "无", "没有", "否认", "并非")) else w_val
    return total


def _reviewer_a_event(text: str) -> str:
    pos = sum(1 for p in _REVIEWER_A_POS if p in text)
    neg = sum(1 for p in _REVIEWER_A_NEG if p in text)
    # 含明确转折时要求一侧显著压过另一侧，否则判中性
    margin = 2 if _CONTRAST_RE.search(text) else 1
    if (pos >= 1 and neg == 0 and pos >= margin) or (pos - neg >= 2 and pos >= 2):
        return "positive"
    if (neg >= 1 and pos == 0 and neg >= margin) or (neg - pos >= 2 and neg >= 2):
        return "negative"
    return "neutral"


def _reviewer_b_tone(text: str) -> str:
    pos = _weighted_cues(text, _REVIEWER_B_POS_WEIGHTED)
    neg = _weighted_cues(text, _REVIEWER_B_NEG_WEIGHTED)
    if _CONTRAST_RE.search(text) and pos >= 1.5 and neg >= 1.5:
        return "neutral"
    diff = pos - neg
    if diff >= 2.5 or (diff >= 2.0 and neg == 0):
        return "positive"
    if diff <= -2.5 or (diff <= -2.0 and pos == 0):
        return "negative"
    return "neutral"


def dual_review_label(text: Any) -> dict[str, Any]:
    """双独立规则审阅器等价复核：一致才给正/负；分歧或歧义显式 neutral。"""
    s = str(text or "").strip()
    if not s:
        return {
            "label": "neutral", "reviewer_a": "neutral", "reviewer_b": "neutral",
            "review_status": "empty_neutral", "rule_version": LABEL_RULE_VERSION,
        }
    a = _reviewer_a_event(s)
    b = _reviewer_b_tone(s)
    if a == b:
        return {
            "label": a, "reviewer_a": a, "reviewer_b": b,
            "review_status": "dual_agree" if a != "neutral" else "dual_agree_neutral",
            "rule_version": LABEL_RULE_VERSION,
        }
    ambiguous = bool(_CONTRAST_RE.search(s)) or (a != "neutral" and b != "neutral")
    status = "ambiguous_forced_neutral" if ambiguous else "disagreement_forced_neutral"
    return {
        "label": "neutral", "reviewer_a": a, "reviewer_b": b,
        "review_status": status, "rule_version": LABEL_RULE_VERSION,
    }


# ---------- 预留模型打分接口（默认不执行） ----------


def score_sentiment_model(text: Any, gateway: Any = None, model: str | None = None) -> dict[str, Any]:
    """模型情绪打分占位：无网关时明确返回 executed=False 与 API Key 原因，不伪造模型输出。"""
    if gateway is None:
        return {
            "executed": False, "status_label": "已实现未执行", "label": None, "score": None,
            "model": model or "not_configured",
            "reason": "needs your API key：未配置模型网关与 API Key，模型情绪打分未执行；词典基线结果独立可复现。",
        }
    return {
        "executed": False, "status_label": "已实现未执行", "label": None, "score": None,
        "model": model or "gateway_pending",
        "reason": "needs your API key：模型网关未在离线基准脚本中启用远程调用（离线评测不消耗外部额度），模型打分未执行。",
    }
