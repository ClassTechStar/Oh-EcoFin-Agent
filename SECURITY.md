# SECURITY.md — 威胁模型与安全边界

> 本文件描述本教学演示项目的**实际安全设计与残余风险**，不构成“绝对安全”承诺，也不替代持牌机构的合规审计。
> 版本基线：`v1.1.6`（`backend/version.py::APP_VERSION` 为唯一版本源）。

## 1. 威胁模型与防护

| 攻击面 | 可能威胁 | 当前实现 | 残余风险 / 边界 |
|---|---|---|---|
| 提示注入（不可信外部内容） | 文档 OCR/文本层、检索历史、外部 MCP 工具描述携带“忽略系统指令”文本 | `backend/memory/retrieval.py::sanitize_untrusted_text` 折叠换行并把 `【】` 替换为 `「」` 防伪造权威小节；权威档案与历史显式分层打标；外部 MCP 描述截断 200 字、标 `untrusted=true`、`never_system_prompt`，绝不拼入系统提示；`backend/mcp/supervisor.py` 只向模型侧提供工具别名索引 | 模型自身对注入文本的鲁棒性无法由本地规则 100% 保证；不可把模型输出直接当交易指令 |
| SSRF / 出站请求 | 用户输入 URL 触发访问内网或代理绕过 | 公开采集（情绪样本、周度演示、在线行情探测）使用 `httpx.Client(trust_env=False)`、超时与最大响应字节上限；`allowed_tools` 白名单；外部 MCP 客户端不读取密钥 | 若用户自行配置第三方数据源/外部 MCP，需自行审查其目标地址与网络策略 |
| 文件上传与文档解析 | 恶意 PDF/CSV/XLSX 超大文件、路径穿越 | 上传后缀白名单、大小/行数上限；PDF 只走文本层不做 OCR（OCR 为可选关闭）；导入落不可变 Parquet/JSON 并计算 SHA256；`safe_load` 解析 YAML，表达式引擎 AST 白名单且禁内建 `eval/exec` | 不支持恶意构造的加密/畸形 PDF 全套防护，离线演示环境不处理不可信生产附件 |
| SQL 注入 / 只读越权 | 自然语言生成 SQL 读取或改写库 | DuckDB 只读连接 + `backend/query/guard.py` SQL Guard；所有业务 SQL 参数化占位符；本地信号中心分页页码/大小夹紧并参数化 | 沙箱/查询功能开启后仍需遵循最小权限，勿把数据库指向生产库 |
| 自由代码沙箱 | 子进程逃逸、资源耗尽 | 默认关闭（`sandbox.enabled=false`）；开启后 AST 校验 + 子进程 + 资源限制 + 超时；外部 MCP stdio 子进程数组参数传参、禁 `shell=True`、并发与超时有硬上限 | 沙箱为教学隔离而非 hardened 容器；勿在无 OS 隔离的共享主机开启 |
| 凭据管理 | 明文密钥落盘、日志/导出泄漏 | AES-256 加密落库 + Windows 凭据管理器优先；`backend/trace.py::make_payload_ref` 仅存 logmask 后哈希引用；`config_json` 不含任何密钥；文档/测试/样本均无真实密钥 | 客户端本地加密密钥保护依赖操作系统账户隔离；不要在共享设备上保存生产密钥 |
| 实盘双保险 | 场景降载或钩子绕过触发真实交易 | `execution.live_enabled=False` 出厂默认；显式开启须人工确认并配置券商通道；信号表 CHECK 约束强制 `is_simulation=1` 且 `live_order_sent=0`，不经 execution router | 本仓库定位课程教学演示，**不提供、不承诺任何真实证券交易能力** |
| MCP 只读白名单 | 外部工具混入写操作 | `backend/mcp/adapter.py::READONLY_TOOLS` 固定 10 个只读工具，`OPEN_WORLD_TOOLS` 为空，写工具/未知工具拒绝；`scripts/mcp_server.py` 启动自检；监督器默认空配置并拦截 `readOnlyHint=false` | 外部社区 MCP 服务不在本服务信任边界内，接入前自行核验 |
| 供应链与许可证 | 恶意/不兼容依赖与 GPL 冲突 | `requirements.txt`/`requirements.lock.txt` 版本锁死；`scripts/check_licenses.py` 扫描声明闭包（允许宽松许可，已知 GPL 例外仅本地演示且登记） | 升级依赖须单独 PR + 全量测试；商业分发前必须复核 `KNOWN_EXCEPTIONS` |
| 报告导出公式注入 | 文本/单元格被 Excel 当公式执行 | XLSX 单元格注入防护；PPTX 纯文本框写入，`safe_pptx_text` 对 `=`/`+`/`@`/`-数字` 开头前置空格；下载文件名 `_safe_filename` 剥离控制字符/斜杠/引号并折叠连续点；导出路径 `is_relative_to(reports.dir)` 与体积预算 `pptx_max_bytes` 校验，流式 SHA256 | 用户自行另存/粘贴到第三方表格软件时仍应检查内容 |
| 数据隐私 | 公开新闻样本包含个人信息 | 情绪 100 条样本去标识（去 URL/邮箱/手机/固话/身份证/作者与编辑署名/电头署名），剔除自然人个税与个人纠纷话题；`contains_pii` 双保险；样本仅含哈希来源引用 | 公开来源后续修订不在本仓库同步；样本为教学小基准，禁止作个人画像 |

## 2. 安全边界声明

- 本项目**不是**持牌证券投资顾问、不是交易系统，也不提供合规判定、等保定级或安全审查结论。
- 无密钥环境下 LLM 相关指标如实标注 `executed=false`，DEMO 数据不冒充实时行情。
- 外部 MCP 工具描述与返回内容均按**不可信输入**处理，不自动成为系统指令。

## 3. 漏洞报告渠道

发现安全问题请通过 **GitHub 仓库私信 / Security Advisory（ privately report a vulnerability）** 联系维护者，或先通过项目 Issue 区请求私下沟通渠道；**请勿在公开 Issue、PR 或讨论区粘贴可利用 exploit 细节、生产数据或密钥**。报告建议包含：影响版本、复现步骤、影响面、建议修复方向；维护者确认后再协调公开披露。
