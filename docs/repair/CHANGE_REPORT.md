# 修补方案实施 · 变更说明

> 依据：`哦经金智能体修补方案.md`（P0-1 / P0-2 / P0-3 / P1-4 / P1-5 / P2-6 六项）
> 执行基线：`main` @ `5f173e3`（v1.1.1）→ 本次 6 个独立提交
> 执行原则：沿用现有技术栈与目录结构，不新增第三方依赖、不改目录约定；全部改动无数据迁移、无配置变更，回滚即 `git revert`。

## 一、任务清单

| 编号 | 任务 | 优先级 | 依赖 | 工作量 | 验收标准 | 状态 |
|---|---|---|---|---|---|---|
| T1 | CORS 预检不再被 LAN 令牌拦截 + 注释更正 + 组合路径测试 | P0 | — | S | LAN 模式下远端 OPTIONS 预检 200 且带 ACAO；无令牌 GET 403；`?t=` / `X-Access-Token` 均 200 | ✅ |
| T2 | LAN 令牌脱敏，完整令牌经 health.lan 本机可见 | P0 | — | S | 启动日志仅 4 位指纹；本机 health 含 token/connect_url；远端响应无 lan 字段 | ✅ |
| T3 | 上传错误 code/message/hint 三段式 | P1 | — | S | 413/400 响应体含三字段，hint 可直接执行（含 MAX_ROWS 指引） | ✅ |
| T4 | 三格式并行渲染（PNG 保持串行） | P1 | T1–T3（同属 app 层，无强依赖） | M | report_compose P95 < 800ms；串/并行产出逐字节等价（zip 容器按成员内容比对） | ✅ |
| T5 | 评估器 --mock 管线验证 + 产物 mode 标注 | P0 | — | M | 零密钥零联网跑完 5 组 × 20 任务；md/jsonl/meta.json 均带 mock 标注 | ✅ |
| T6 | README 对齐现实（eval/results、cost_report） | P2 | T5 | S | 两处措辞与仓库实际产物一致 | ✅ |
| T7 | 全链路联调（构建/打包/启动/性能/兼容性） | P0 | T1–T6 | M | 451 测试全绿；桌面打包启动健康；Android `BUILD SUCCESSFUL`；report_compose P95 < 800ms | ✅ |
| T8 | 交付物（变更说明 / 测试报告 / CHANGELOG） | P0 | T7 | S | 文档覆盖全部任务点、测试数据与兼容性结论，随仓库入库 | ✅ |

## 二、逐项变更

### T1（P0-1）CORS 预检 · 提交 `f8fb6df`

- **文件**：`backend/app.py`（`create_app` 中间件注册段）
  - 注释更正为 Starlette 真实语义：`add_middleware` 后注册者位于栈最外层，`@app.middleware` 同样后插 → `access_control` 实际在 `CORSMiddleware` 之外；
  - `access_control` 增加 `request.method != "OPTIONS"` 前置条件：预检不携带自定义头，显式跳过令牌校验，不再依赖前端把 `?t=` 拼进预检 URL。
- **文件**：`tests/test_secret_store.py`
  - 新增 `test_cors_preflight_with_lan_mode_needs_no_token`（方案指定用例）；
  - 新增 `test_lan_mode_preflight_bypasses_token_for_remote_client`：以非豁免地址 `192.168.1.50` 构造客户端，覆盖「预检 200 / 无令牌 403 / `?t=` 200 / `X-Access-Token` 200」四种组合。
- **目的**：消除隐性安全缺口与"靠前端习惯兜底"的脆弱假设。

### T2（P0-2）令牌脱敏 · 提交 `1663d30`

- **文件**：`backend/app.py`
  - lifespan：日志改为 `令牌指纹: %s…`（仅前 4 位）；
  - `/api/health` 增加 `request: Request` 入参，LAN 模式下仅当 `client ∈ {127.0.0.1, ::1, testclient}` 时返回 `lan.token` 与 `lan.connect_url`。
- **文件**：`frontend/src/views/SettingsView.vue`
  - 「服务健康」卡片在 `health.lan` 存在时展示手机连接地址并提供复制按钮（`navigator.clipboard`，失败回退提示）。
- **文件**：`tests/test_secret_store.py`
  - `test_cors_preflight_with_lan_mode_needs_no_token` 追加本机 `lan` 字段断言；
  - 新增 `test_health_lan_token_hidden_from_remote_client`：远端带令牌 200 且无 `lan` 字段；日志含"令牌指纹"且不含完整令牌。
- **目的**：令牌不再随日志外泄，同时保留本机可发现性（设置页可直接复制连接 URL）。
- **方案第五章第 3 条（行为变更提示）**：新增 `CHANGELOG.md`（提交 `ec28a4e`），在"升级提示"中说明令牌获取方式改为设置页或本机 `/api/health`，令牌本身不变、无需重新配对。

### T3（P1-5）上传错误三段式 · 提交 `e2a5c2c`

- **文件**：`backend/app.py`（`dataset_upload`）
  - 413/400 的 `detail` 由 `str(e)` 改为 `{code, message, hint}`，与 `/api/query` 结构一致；`hint` 不再丢弃。
- **文件**：`tests/test_api_data.py`
  - `test_upload_rejects_unsupported_type` 改断言三段式；
  - 新增 `test_upload_limit_error_returns_hint`：`max_rows=2` 触发 413，断言 `code=dataset_limit`、message 含"行数超过限额"、hint 含 `MAX_ROWS`。
- **目的**：前端可获得可执行的修正指引，错误信息全链路一致。

### T4（P1-4）三格式并行渲染 · 提交 `724c9b5`

- **文件**：`backend/reports/service.py`
  - 图表 PNG 仍串行（matplotlib 官方非线程安全，注释写明前提）；
  - `render_html / render_docx / render_xlsx` 放入 `ThreadPoolExecutor(max_workers=3)` 并行，统一 `result()` 收口；异常仍清理目录并抛 `ReportError`。
- **文件**：`tests/test_reports.py`
  - 新增 `test_parallel_render_matches_serial`：同一 spec 串行 vs 并行，html 逐字节一致；docx/xlsx 解包后成员名与内容哈希一致（zip 条目 mtime 属容器元数据）；随后追加修正（`4c659eb`）——排除 `docProps/core.xml`：openpyxl 保存时写入秒级 `dcterms:created/modified`，跨秒比较会误报，属容器元数据而非渲染内容。
- **目的**：按方案落地并行化；实测数据与结论见《测试报告》"性能"节（本机串行基线已低于 800ms 目标，并行化未造成劣化、产出等价）。

### T5（P0-3）评估器 --mock · 提交 `2123f03`

- **文件**：`eval/run_ablation.py`
  - 新增 `MockGateway`（确定性规则）：提交报告 / 提交风控 / 测评提问（仅显式"测评"请求，避免挂起）/ 首轮取数 / 终局文本；`simple(role=judge)` 固定 `0.5`；
  - `main()` 新增 `--mock`：`demo_mode=True` + 冻结卡带，网关同时注入 `ctx.gateway / ctx.react.gw / ctx.debate.gw`；
  - 产物防混淆：md 头部 mock 警示、`meta.json` 写 `mode`、jsonl 每行附 `mode`。
- **文件**：`eval/results/`（新增入库）
  - `ablation_20261203_011116.md`、`ablation_results.jsonl`、`meta.json`（5 组 × 20 任务 × 1 重复，mode=mock）。
- **文件**：`tests/test_eval_mock.py`（新增）
  - 报告模板通过 `ResearchReport` Schema 与 `[n]` 交叉校验；gateway 工具调用/判分/终局文本形状。
- **目的**：评估器可在零密钥环境自证管线连通，杜绝"答辩前首次运行即崩"。

### T6（P2-6）README 对齐 · 提交 `d75cdee`

- **文件**：`README.md`（仓库结构段）
  - `eval/`：`run_ablation.py(A–E 消融, --mock 无密钥管线验证) + results/(--mock 验证表随仓库；真实结果须真实密钥运行后生成)`；
  - `docs/`：`bench/(性能基准留档)；cost_report/ 由 export_cost.py 运行后生成（当前未入库）`。

## 三、提交记录

| 提交 | 内容 | 文件 |
|---|---|---|
| `f8fb6df` | P0-1 预检 + 注释 + 组合测试 | backend/app.py, tests/test_secret_store.py |
| `1663d30` | P0-2 令牌脱敏 + health.lan + 设置页展示 | backend/app.py, tests/test_secret_store.py, frontend/src/views/SettingsView.vue |
| `e2a5c2c` | P1-5 上传错误三段式 | backend/app.py, tests/test_api_data.py |
| `724c9b5` | P1-4 三格式并行渲染 | backend/reports/service.py, tests/test_reports.py |
| `2123f03` | P0-3 评估器 --mock + 产物标注 | eval/run_ablation.py, eval/results/*, tests/test_eval_mock.py |
| `d75cdee` | P2-6 README 对齐 | README.md |
| `4c659eb` | 测试稳定性修正（zip 保存时间戳） | tests/test_reports.py |
| `ec28a4e` | CHANGELOG（P0-2 行为变更提示） | CHANGELOG.md |
| `d13d94e` | 版本号升至 1.1.2（含安装器与 Android versionCode 10003） | backend/app.py, installer/windows/oh-ecofin-agent.iss, mobile/android/app/build.gradle, backend-node/*, README.md, mobile/README.md, CHANGELOG.md |
| 本文件提交 | 交付文档：变更说明 + 测试报告 | docs/repair/*.md |

## 三之二、1.1.2 发布记录

- **产物**：`release/OhEcoFinAgent-Setup-1.1.2.exe`（103,096,833 字节，ISCC 编译 43.0s）、`release/OhEcoFin-Agent-1.1.2.apk`（116,018,465 字节，versionCode 10003，V2 签名 `CN=Oh EcoFin Agent`）。
- **构建验证**：桌面打包版启动后 `/api/health` 返回 `version 1.1.2 / platform desktop`；Android `BUILD SUCCESSFUL in 16s`，内嵌 `backend/app.pyc` 版本串为 `1.1.2`。
- **发布**：`release/RELEASE_NOTES.md` 已更新为 1.1.2 说明（含"令牌不再写日志"的升级提示）；tag `1.1.2` 与 GitHub Release 由发布步骤创建，产物随 Release 分发。

## 四、未改动项（方案"免修清单"复核）

令牌常量时间比较、52 条路由 `asyncio.to_thread`、上传五重校验、AES-256-GCM 密钥存储、懒加载冷启动、卡带路径统一、桌面/移动分发工程——本次均未触碰（与方案结论一致）。

## 五、回滚

六次修补提交相互独立、无状态迁移：`git revert <commit>` 即可单点回滚；并行渲染若需回退，仅 `git revert 724c9b5`，不涉及数据/配置。`4c659eb`（测试口径）与 `ec28a4e`（CHANGELOG）为附加项，可独立回滚，不影响功能。
