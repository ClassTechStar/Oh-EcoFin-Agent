# 测试记录

> 按任务登记用例、结果、问题与修复，保证可追溯。门禁定义见 [`TASKS.md`](TASKS.md) §1。
> 命令口径（仓库根目录）：
> - `ruff check backend tests desktop scripts eval`
> - `.venv\Scripts\python.exe -m pytest --tb=short`
> - 前端：`npm run build`（首屏 JS + CSS gzip < 300 KB）

## 基线（开工前，2026-12-19，v1.1.6 `5062366`）

| 项 | 结果 |
|---|---|
| ruff | All checks passed! |
| pytest | 1013 passed, 1 skipped（115.44 s） |
| 覆盖率工具 | 仓库未安装 coverage / pytest-cov，无阈值；基准 = 全量通过 + 用例数只增不减 |
| 前端 linter | 未配置 ESLint / Prettier；现有检查 = `npm run build` + bundle 预算（CI） |

---

## 任务记录

## S0-T01 三端能力矩阵单一来源（方案 §9）

- 变更：新增 `backend/capabilities.py`（声明矩阵 + `resolve` 运行时解析 + `capability_payload`）、
  `GET /api/capabilities`、`tests/test_capabilities.py`；CHANGELOG「未发布」新增一条。
- 用例（16 例）：

| 组 | 用例 | 覆盖点 |
|---|---|---|
| 声明矩阵 | `test_matrix_matches_plan_table_cell_by_cell` | 18 个单元格逐格等于方案 §9 表 |
| | `test_matrix_has_six_capabilities_times_three_ends` | 6 能力 × 3 端，无缺端 |
| | `test_support_and_mode_labels` / `test_capability_cell_helpers` | 文案、形态、`available`、序列化 |
| | `test_unknown_end_rejected` | 非法的端 → ValueError |
| 运行时解析 | `test_resolve_matches_declaration_for_product_form_runtimes` | 产品形态下解析 = 声明 |
| | `test_source_run_desktop_honestly_downgrades_update_to_release_page` | 源码桌面端诚实降级 |
| | `test_packaged_but_install_unsupported_is_not_reported_as_one_click` | 打包但不可装 → 不谎报一键安装 |
| | `test_windows_credential_manager_requires_windows` | 非 Windows 桌面 → ✗ |
| | `test_mcp_stdio_only_on_desktop_end` | MCP 仅桌面端 |
| | `test_android_backend_cannot_serve_desktop_only_capabilities` | 安卓后端不供桌面专属能力 |
| | `test_android_update_requires_android_backend` | 安卓更新依赖安卓后端 |
| | `test_current_runtime_reflects_platform_env` | 环境变量 → 平台事实 |
| | `test_capability_payload_shape` | 响应体结构 |
| 接口契约 | `test_capabilities_endpoint` / `test_capabilities_endpoint_is_read_only` | 200、字段、只读（405） |

- 结果：ruff 全绿；`tests/test_capabilities.py` + `tests/test_api.py` 30 passed；
  全量回归 **1029 passed / 1 skipped**（110.39 s，基线 1013 + 16）。
  行覆盖率（标准库 `trace`，仅跑本任务用例）：`backend/capabilities.py` **123/123 = 100%**。
- 问题与修复：
  1. ruff `C420`（`{end: cell for end in ENDS}` 应为 `dict.fromkeys`）→ 改用 `dict.fromkeys(ENDS, cell)`。
