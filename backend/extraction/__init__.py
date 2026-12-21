"""文本抽取块（深度优化方案 §4）：研报/公告/新闻 → 带定位证据的要点块。

三件套：
- ``extract.py``  LLM 调用 + 严格 JSON 协议（不直接入库）
- ``validate.py`` 纯函数校验（quote 可定位、value 在 quote 内、去重、上限、禁语）
- ``store.py``    候选表 ``candidate_points``（pending → approved）
"""

from backend.extraction.extract import (
    ExtractionError,
    build_messages,
    extract_points,
    parse_extraction,
)
from backend.extraction.store import (
    APPROVED,
    PENDING,
    CandidateStore,
    block_points,
    point_id,
    points_digest,
)
from backend.extraction.validate import (
    KINDS,
    MAX_POINTS,
    forbidden_hits,
    locate,
    validate_point,
    validate_points,
)

__all__ = [
    "APPROVED", "PENDING", "KINDS", "MAX_POINTS", "CandidateStore",
    "ExtractionError", "block_points", "build_messages", "extract_points",
    "forbidden_hits", "locate", "parse_extraction", "point_id",
    "points_digest", "validate_point", "validate_points",
]
