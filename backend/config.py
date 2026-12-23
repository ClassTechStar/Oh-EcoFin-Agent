"""统一配置：环境变量 > config.yaml > 代码默认值（pydantic-settings）。

关键项：模型名/tier 路由、快照间隔、限速、成本日上限、SSE 心跳、缓存 TTL、DEMO_MODE。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml
from pydantic import Field

from backend.engine.presets import OVERRIDE_TIERS, ProviderPreset, get_preset
from backend.platform import is_android

if is_android():
    # Android：pydantic v1 内置 BaseSettings（v2 pydantic-settings 无 Android 构建）
    from pydantic import BaseSettings as _BaseSettings  # type: ignore[attr-defined]

    class BaseSettings(_BaseSettings):
        """v1 BaseSettings + model_config dict 拦截（android_compat 统一转 Config）。"""

        def __init__(self, **kwargs):
            super().__init__(**kwargs)

    SettingsConfigDict = dict
else:
    from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = PROJECT_ROOT / "config.yaml"
#: 设置页保存的厂商/端点覆盖（方案 §7.1）：优先级高于 config.yaml，低于环境变量。
LLM_OVERRIDE_FILE = PROJECT_ROOT / "data" / "settings" / "llm.json"


def load_llm_overrides(path: Path | None = None) -> dict:
    """读取设置页保存的 tier 覆盖；文件缺失或损坏一律视为「无覆盖」。"""
    target = Path(path or LLM_OVERRIDE_FILE)
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save_llm_overrides(payload: dict, path: Path | None = None) -> dict:
    """落盘覆盖（调用方负责先做 normalize_overrides 校验）。"""
    target = Path(path or LLM_OVERRIDE_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return payload


def merge_llm_overrides(data: dict, overrides: dict) -> dict:
    """把覆盖并进待构造的 Settings 入参（只覆盖 preset/model/base_url，不动密钥名）。"""
    llm = data.setdefault("llm", {})
    for tier in OVERRIDE_TIERS:
        item = (overrides or {}).get(tier)
        if not isinstance(item, dict):
            continue
        for key in ("preset", "model", "base_url"):
            value = str(item.get(key) or "").strip()
            if value:
                llm[f"{tier}_{key}"] = value
    return data


#: 代码默认模型（用于判断「用户是否显式覆盖」之外的展示名回落）。
_DEFAULT_MODELS = {"primary": "glm-5.3-flash", "economy": "deepseek-flash"}


class LLMConfig(BaseSettings):
    #: tier → 厂商预设 id（方案 §7.1）：未显式覆盖 model/base_url 时由预设提供。
    primary_preset: str = "zhipu"
    economy_preset: str = "deepseek"
    primary_model: str = "glm-5.3-flash"
    economy_model: str = "deepseek-flash"
    primary_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    economy_base_url: str = "https://api.deepseek.com/v1"
    #: 模型展示名（仅用于说明与前端展示；API 请求使用上面的 model id）
    primary_display_name: str = "GLM-5.3-Flash"
    economy_display_name: str = "DeepSeek-V4.1-Flash"
    #: 密钥绑定：tier → 密钥名（对应 FINAGENT_* 环境变量 / keyring 字段 / 加密库字段）
    #: 换预设不改密钥名，旧库与旧环境变量继续可用。
    primary_key_name: str = "glm_key"
    economy_key_name: str = "deepseek_key"
    timeout_seconds: int = 60
    #: offline 场景显式禁 LLM：网关拒绝外部调用，交确定性规则基线（默认 False 不变）
    disabled: bool = False
    max_rounds: int = 12
    debate_rounds: int = 2
    #: 辩论质量分低于该值时只标记补轮/置信度下调，不自动追加模型调用。
    debate_score_threshold: float = 0.5
    daily_cost_cap_cny: float = 20.0

    def _explicit_fields(self) -> set[str]:
        """显式设置过的字段名（config.yaml / 环境变量 / 构造参数）。

        pydantic v2 用 ``model_fields_set``，Android 形态的 v1 兼容层只有 ``__fields_set__``。
        """
        fields = getattr(self, "model_fields_set", None)
        if fields is None:
            fields = getattr(self, "__fields_set__", ())
        return set(fields or ())

    def _tier_binding(self, tier: str) -> dict[str, str]:
        """tier → 绑定：显式配置优先，其次取预设，最后回落到代码默认值。"""
        explicit = self._explicit_fields()
        preset: ProviderPreset | None = get_preset(getattr(self, f"{tier}_preset"))
        model = getattr(self, f"{tier}_model")
        base_url = getattr(self, f"{tier}_base_url")
        display_name = getattr(self, f"{tier}_display_name")
        if preset is not None and not preset.custom:
            if f"{tier}_model" not in explicit and preset.models:
                model = preset.models[0]
            if f"{tier}_base_url" not in explicit and preset.base_url:
                base_url = preset.base_url
        # 换预设后未显式改展示名时，用模型 id 兜底，避免界面继续显示旧厂商名。
        if f"{tier}_display_name" not in explicit and model != _DEFAULT_MODELS[tier]:
            display_name = model
        return {
            "model": model,
            "display_name": display_name,
            "base_url": base_url,
            "key_name": getattr(self, f"{tier}_key_name"),
            "preset": preset.id if preset else "custom",
            "preset_label": preset.label if preset else "自定义（OpenAI 兼容）",
            "key_help_url": preset.key_help_url if preset else "",
        }

    def bindings(self) -> dict[str, dict[str, str]]:
        """tier → 模型绑定（model id / 展示名 / base_url / 密钥名 / 预设）。

        新增或调整模型关联只改这里（或在 config.yaml 覆盖对应字段），
        网关、密钥加载与 /api/llm/bindings 均从此派生。
        """
        return {tier: self._tier_binding(tier) for tier in ("primary", "economy")}



class DataConfig(BaseSettings):
    snapshot_interval_intraday: int = 60
    snapshot_interval_idle: int = 1800
    rate_limit_rps: float = 1.0
    rate_limit_burst: int = 3
    kline_cache_ttl: int = 3600
    news_cache_ttl: int = 1800
    notice_cache_ttl: int = 600
    #: 可选 Tushare token；优先 FINAGENT_DATA__TUSHARE_TOKEN，留空则沿用
    #: FINAGENT_TUSHARE_TOKEN / keyring tushare_token / .env / 加密密钥库。
    tushare_token: str = ""


class HithinkConfig(BaseSettings):
    """同花顺金融数据（Financial-API）接入配置。

    默认关闭；开启后注册 6 个只读分组工具。API Key 优先读配置项
    ``FINAGENT_HITHINK__API_KEY``，其次 ``HITHINK_FINANCE_API_KEY`` /
    keyring / 用户级凭据文件。
    """

    enabled: bool = False
    base_url: str = "https://fuyao.aicubes.cn"
    timeout_seconds: int = 30
    api_key: str = ""
    cache_dir: str = str(PROJECT_ROOT / "data" / "hithink")
    max_rows: int = 200


class SearchConfig(BaseSettings):
    enabled_sources: list[str] = Field(default_factory=lambda: ["bocha", "zhipu", "deepseek"])
    circuit_failure_threshold: int = 3
    circuit_cooldown_seconds: int = 300
    news_max_hours: int = 24
    fallback_hours: int = 72


class AdvisorConfig(BaseSettings):
    risk_levels: list[str] = Field(default_factory=lambda: ["R1", "R2", "R3", "R4", "R5"])
    equity_caps: dict[str, float] = Field(
        default_factory=lambda: {"R1": 0.0, "R2": 0.10, "R3": 0.35, "R4": 0.45, "R5": 0.50}
    )
    single_caps: dict[str, float] = Field(
        default_factory=lambda: {"R1": 0.0, "R2": 0.10, "R3": 0.20, "R4": 0.25, "R5": 0.30}
    )


class ServerConfig(BaseSettings):
    host: str = "127.0.0.1"
    port: int = 8765
    sse_heartbeat_seconds: int = 15
    replay_buffer_size: int = 500
    ask_user_timeout_seconds: int = 600


class MemoryConfig(BaseSettings):
    summarize_trigger_tokens: int = 20000
    summarize_trigger_rounds: int = 20
    keep_recent_rounds: int = 6
    #: 检索模式（第二轮 §9.2）：none | full_history | lexical_rag（默认 lexical_rag，兼容 lexical 别名）
    retrieval_mode: str = "lexical_rag"
    #: lexical_rag 默认 top-k（1–20，默认 4）
    retrieval_top_k: int = 4
    #: research 场景显式开启 Lessons 可见（默认 True 保持旧行为）
    lessons_visible: bool = True


class CatalogConfig(BaseSettings):
    """标的目录（M1）：版本化快照落盘 + 检索上限。"""

    dir: str = str(PROJECT_ROOT / "data" / "catalog")
    import_batch_size: int = 1000
    search_default_limit: int = 50
    search_max_limit: int = 200


class DatasetConfig(BaseSettings):
    """数据集导入与查询（M2/M3）：不可变 Parquet 快照 + DuckDB 只读查询。"""

    dir: str = str(PROJECT_ROOT / "data" / "datasets")
    workspace_dir: str = str(PROJECT_ROOT / "data" / "workspaces")
    max_file_mb: int = 200
    max_rows: int = 2_000_000
    max_columns: int = 512
    query_max_rows: int = 100_000
    query_timeout_seconds: int = 30
    profile_sample_rows: int = 5


class DocumentsConfig(BaseSettings):
    """文档入库（方案 §5/§11）：PDF/TXT/MD/HTML 不可变快照 + 按页定位。"""

    dir: str = str(PROJECT_ROOT / "data" / "documents")
    max_file_mb: int = 50
    max_pages: int = 2000
    max_chars: int = 2_000_000
    #: 非 PDF 文档按段落分页时每页的字符上限
    page_chars: int = 2000
    #: 可选 OCR 兜底（第二轮 §9.1）：默认关闭；仅使用外部注入 OCR 实现，不新增 OCR 依赖；
    #: low_end 场景与 Android 平台强制关闭。
    ocr_enabled: bool = False
    #: 低端设备模式标记（由 low_end 场景开启）：开启后 ocr_is_allowed 强制拒绝 OCR
    low_end: bool = False


class QuantConfig(BaseSettings):
    """量化研究场景开关与轻量预算（第二轮 §11 / §15 low_end 与 research 场景）。"""

    #: 回测/训练交叉验证最大折数：默认 4，low_end 场景设为 2（默认上限 4 降 2）
    max_folds: int = 4
    #: 图表动画开关（low_end 关闭）与图表点数预算（low_end 降采样到 ≤120 点）
    chart_animation: bool = True
    chart_max_points: int = 1200
    autoload: bool = True
    #: research 场景显式开启的研究元数据能力开关
    cpcv_enabled: bool = False
    dsr_metadata: bool = True
    ic_decay_enabled: bool = False
    turnover_metadata: bool = True


class AnalysisConfig(BaseSettings):
    """分析模块（M4）：超时与展示上限。"""

    timeout_seconds: int = 30
    max_describe_columns: int = 50
    max_correlation_columns: int = 12
    max_trend_points: int = 500
    max_groups: int = 10


class ReportsConfig(BaseSettings):
    """报告与导出（M5）：落盘目录、块数与表格展示上限。"""

    dir: str = str(PROJECT_ROOT / "data" / "reports")
    max_blocks: int = 30
    max_table_rows: int = 200
    chart_dpi: int = 150
    #: PPTX 单文件导出字节预算（超出即拒绝落盘并报 pptx_budget_exceeded，默认 5 MiB）
    pptx_max_bytes: int = 5242880
    #: 合规场景开启：报告禁止买入评级等荐股词汇（默认 False 不改常规报告行为）
    forbid_rating_terms: bool = False
    #: research 场景开启：报告不可变，禁止重跑覆盖（默认 False 保持既有重跑行为）
    immutable: bool = False


class ComplianceConfig(BaseSettings):
    """合规审查场景开关（默认关闭；由 scenarios.apply_profile('compliance') 显式启用）。"""

    mode: bool = False
    descriptive_only: bool = False


class AgentConfig(BaseSettings):
    """Agent 编排（M6）：上下文预算与工具结果预算（轮次沿用 llm.max_rounds）。"""

    #: research 场景显式开启证据预算守护
    evidence_budget: bool = False
    context_token_budget: int = 32000
    keep_recent_messages: int = 12
    tool_result_token_budget: int = 2000
    total_tool_token_budget: int = 12000
    #: plan 事件（planning 轮后输出 1-3 步计划，前端时间线展示）
    plan_enabled: bool = True
    #: self_critique（终局前 economy 自批评，落 agent_runs 并注入下次同类任务）
    self_critique_enabled: bool = True


class AuditConfig(BaseSettings):
    """可信审计（M7）：证据规模与数值匹配容差。"""

    max_evidence: int = 10000
    max_claims: int = 20000
    tolerance: float = 1e-6


class SandboxConfig(BaseSettings):
    """自由代码隔离 worker（P3）：默认关闭，显式开启才注册 API/工具。"""

    enabled: bool = False
    dir: str = str(PROJECT_ROOT / "data" / "sandbox")
    timeout_seconds: int = 10
    memory_mb: int = 1024
    max_output_mb: int = 10
    max_files: int = 20
    max_code_chars: int = 20000


class AppConfig(BaseSettings):
    demo_mode: bool = False
    lan_mode: bool = False


class ExecutionConfig(BaseSettings):
    """实盘券商通道配置（默认关闭；开启也必须显式注入适配器与账户）。"""

    live_enabled: bool = False
    live_confirm_phrase: str = ""     # S5-T08：设置页二次确认口令（ENABLE_LIVE_TRADING）
    live_signature: str = ""          # S5-T08：配置文件 HMAC 签名（缺任一条件保持关闭）
    broker_kind: str = "qmt"          # qmt | http
    account_id: str = ""
    qmt_path: str = ""                # miniQMT userdata_mini 路径
    qmt_session_id: int = 0
    http_base_url: str = ""           # 券商 OpenAPI 网关
    http_token: str = ""
    timeout_seconds: float = 10.0


class UpdateConfig(BaseSettings):
    """应用内更新（v1.1.5）：默认 GitHub Release 源，可切换到同构镜像。

    - repo：GitHub 仓库（owner/name）；api_base：GitHub 兼容 API 根地址；
    - manifest_url：非空时优先（自托管/镜像的 release JSON，与 GitHub 同构）；
    - allowed_hosts：额外放行的下载主机（镜像场景），GitHub 域已内置。
    """

    enabled: bool = True
    repo: str = "ClassTechStar/Oh-EcoFin-Agent"
    api_base: str = "https://api.github.com"
    manifest_url: str = ""
    timeout_seconds: float = 8.0
    check_interval_minutes: int = 60
    allowed_hosts: list[str] = Field(default_factory=list)


class UIConfig(BaseSettings):
    """界面场景开关（classroom/low_end 显式启用，默认保持原界面）。"""

    elder_mode: bool = False
    hide_cost: bool = False
    max_table_rows: int = 1000


class EvalConfig(BaseSettings):
    """评测随机种子场景开关（classroom 固定 42）。"""

    fixed_seed: int | None = None


class MCPConfig(BaseSettings):
    """MCP 场景开关（offline 仅本地只读）。"""

    local_only: bool = False


class DebateConfig(BaseSettings):
    """辩论场景开关（offline 降级单视角 + 风险清单）。"""

    single_view_with_risk_list: bool = False


class StartupConfig(BaseSettings):
    """启动策略开关（low_end 分阶段冷启动）。"""

    staged: bool = False


class Settings(BaseSettings):
    """根配置对象。优先级：config.yaml（显式实参）> 环境变量 > .env > 默认值。"""

    model_config = SettingsConfigDict(
        env_prefix="FINAGENT_",
        env_nested_delimiter="__",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm: LLMConfig = Field(default_factory=LLMConfig)
    data: DataConfig = Field(default_factory=DataConfig)
    hithink: HithinkConfig = Field(default_factory=HithinkConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    advisor: AdvisorConfig = Field(default_factory=AdvisorConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    quant: QuantConfig = Field(default_factory=QuantConfig)
    app: AppConfig = Field(default_factory=AppConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    catalog: CatalogConfig = Field(default_factory=CatalogConfig)
    datasets: DatasetConfig = Field(default_factory=DatasetConfig)
    documents: DocumentsConfig = Field(default_factory=DocumentsConfig)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    reports: ReportsConfig = Field(default_factory=ReportsConfig)
    compliance: ComplianceConfig = Field(default_factory=ComplianceConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    eval: EvalConfig = Field(default_factory=EvalConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    debate: DebateConfig = Field(default_factory=DebateConfig)
    startup: StartupConfig = Field(default_factory=StartupConfig)
    audit: AuditConfig = Field(default_factory=AuditConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    update: UpdateConfig = Field(default_factory=UpdateConfig)

    db_path: str = str(PROJECT_ROOT / "data" / "finagent.db")
    # 可选数据源密钥的 root 级快捷配置：对应 FINAGENT_TUSHARE_TOKEN；
    # data.tushare_token / FINAGENT_DATA__TUSHARE_TOKEN 优先。两者都不是必填项。
    tushare_token: str = ""
    # 冻结卡带目录与 tests/conftest.py / scripts/freeze_demo.py 同源（随仓库分发）
    cassette_dir: str = str(PROJECT_ROOT / "tests" / "cassettes_frozen")
    log_level: str = "INFO"

    def __init__(self, **data):
        super().__init__(**data)
        # 第二轮 §9.2：检索模式别名归一、非法模式或越界 top_k 在配置构造阶段即拒绝
        from backend.memory.retrieval import normalize_retrieval_mode, validate_retrieval_top_k

        raw_mem = data.get("memory") if isinstance(data.get("memory"), dict) else {}
        raw_top_k = raw_mem.get("retrieval_top_k", self.memory.retrieval_top_k)
        self.memory.retrieval_mode = normalize_retrieval_mode(self.memory.retrieval_mode)
        self.memory.retrieval_top_k = validate_retrieval_top_k(raw_top_k)


def _deep_update(base: dict, override: dict) -> dict:
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v
    return base


def load_settings() -> Settings:
    """按优先级合并：环境变量 > config.yaml > 默认值。"""
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
    # DEMO_MODE 环境变量快捷通道（答辩日 DEMO_MODE=1）
    if os.environ.get("DEMO_MODE", "").strip() in {"1", "true", "True"}:
        data.setdefault("app", {})["demo_mode"] = True
    # 设置页保存的厂商/端点覆盖（方案 §7.1）：换模型/自建网关不必再改代码或 config.yaml
    data = merge_llm_overrides(data, load_llm_overrides())
    merged = Settings(**data)
    # 环境变量优先：pydantic-settings 已处理 FINAGENT_ 前缀，
    # 这里仅覆盖根级标量（嵌套字段由 init_kwargs 传入时已具最高优先级）。
    return merged


def get_settings() -> Settings:
    """进程级单例入口（测试可自行构造 Settings 覆盖）。"""
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = load_settings()
    return _SETTINGS


_SETTINGS: Settings | None = None
