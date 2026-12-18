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

## S0-T02 能力矩阵门禁脚本（方案 §9）

- 变更：新增 `scripts/verify_capability_matrix.py`（三项对拍 + `--write` 生成 README 能力表）与
  `tests/test_verify_capability_matrix.py`；README 新增「三端能力矩阵」小节（表格夹在注释标记之间，由脚本生成）；
  `.github/workflows/ci.yml` 后端作业新增门禁步骤；`TASKS.md` 的 S5-T01 补充「ruff 由仅提示改为硬门禁」
  （现状为 `--exit-zero` 且范围不含 `tests` / `desktop`）。
- 用例（16 例）：

| 组 | 用例 | 覆盖点 |
|---|---|---|
| README 表渲染 | `test_render_table_matches_declared_matrix` | 表头、分隔行、行数 = 声明矩阵；文案抽样 |
| ① 矩阵 vs 解析 | `test_compare_resolution_passes_for_product_form_runtimes` | 产品形态三端逐格一致 |
| | `test_compare_resolution_detects_drift_in_every_end` | 解析漂移 → 三端各报一条失败 |
| ② README 能力表 | `test_compare_readme_passes_on_real_readme` | 真实 README 通过 |
| | `test_compare_readme_detects_tampered_cell` | 篡改任一格 → 报出该行 |
| | `test_compare_readme_requires_markers` | 缺标记 → 提示先执行 `--write` |
| | `test_compare_readme_detects_missing_row` | 缺行 → 行数不一致 |
| | `test_write_readme_block_replaces_in_place_and_is_idempotent` | 原位替换、保留前后文、幂等 |
| | `test_write_readme_block_appends_when_markers_missing` | 无标记时追加到末尾 |
| ③ 实现与装配 | `test_compare_assembly_passes_with_real_routes` | 真实应用路由通过 |
| | `test_hermetic_settings_keep_data_out_of_repo` | 临时 DB 与数据目录都落在临时目录、demo 模式 |
| | `test_compare_assembly_reports_missing_routes` | 缺路由 → 列出缺失的 (method, path) |
| | `test_compare_assembly_reports_missing_implementation` | 探针抛 ImportError → 报出 |
| 集成 | `test_run_passes_on_current_tree` | 三项 PASS、顺序固定 |
| | `test_run_reports_unreadable_readme_as_failure` | README 不可读 → 判失败而非抛异常 |
| | `test_main_write_generates_table_then_passes` | `--write` 生成后自检通过、退出码 0 |

- 结果：ruff 全绿；门禁 CLI 在当前代码输出三项 `[PASS]`；
  全量回归 **1045 passed / 1 skipped**（109.14 s，基线 1013 + S0-T01 16 + 本任务 16）。
  行覆盖率（标准库 `trace`，仅跑本任务用例）：`scripts/verify_capability_matrix.py` **156/156 = 100%**
  （`__main__` 入口行不在 `trace` 的统计内，其调用的 `main()` 已由用例覆盖）。
- 问题与修复：
  1. Windows 下临时目录删不掉：`TemporaryDirectory.__exit__` 抛 `PermissionError [WinError 32]`
     （应用对象仍持有 SQLite 连接）→ 改用 `tempfile.mkdtemp` + `gc.collect()` + `shutil.rmtree(ignore_errors=True)`。
  2. README 不可读时 `run()` 直接抛 `FileNotFoundError` → 改为把「README 无法读取」报成失败行，
     由 `main()` 以非零码退出。
  3. `--write` 写回 README 会把换行风格改写 → 按原始字节判断是否为 CRLF 并保持。
  4. ruff：`compare_assembly` 存在未使用的循环变量 → 改为遍历 `IMPLEMENTATION_EVIDENCE.values()`；
     测试文件去掉参数化后残留的 `import pytest`（F401）→ 删除。
  5. 统计覆盖率时 `python -m trace -m pytest` 被当成「标注缺失行」选项（短选项 `-m` ≠ `--module`）
     → 改用长选项 `--module pytest`。

## S0-T03 CHANGELOG 条目四要素规范与守护（方案 §11.1）

- 变更：CHANGELOG 头部写入「未发布」条目四要素规范（默认 / 迁移 / 回滚 / 平台，附两种写法的示例）；
  新增 `scripts/verify_changelog.py`（解析「未发布」段与条目、校验四要素、命令行入口；解析函数供发布页
  生成器复用）与 `tests/test_changelog_format.py`；README 发布清单第 2 步与仓库结构表同步说明。
- 用例（21 例）：

| 组 | 用例 | 覆盖点 |
|---|---|---|
| 真实文件 | `test_real_unreleased_entries_carry_four_elements` | 仓库 CHANGELOG「未发布」条目四要素齐全 |
| | `test_changelog_header_states_the_rule` | 头部写明规范、四个字段与守护测试名 |
| | `test_readme_release_checklist_points_to_the_rule` | README 发布清单指向该规则 |
| 单个条目 | `test_complete_entry_passes` ×2 | 方案示例（默认值在标题括注）与四字段都写在正文两种写法 |
| | `test_missing_field_fails` ×4 | 任一要素缺失 → 恰好一条失败并点名该要素 |
| | `test_empty_field_value_fails` | 字段写了但内容为空 → 失败 |
| | `test_platform_must_name_an_end` | 「平台：无」→ 提示可写的端 |
| | `test_platform_values_in_use_are_accepted` | 实际会用的平台写法均通过 |
| | `test_half_width_colon_and_parentheses_accepted` | 半角冒号 / 括号兼容 |
| 分段与切分 | `test_archived_versions_are_not_checked` | 已归档版本不受影响 |
| | `test_failure_names_the_entry_title` | 失败说明带条目标题、不串条 |
| | `test_subsections_inside_unreleased_are_still_checked` | 「未发布」内的三级标题不漏检 |
| | `test_empty_or_missing_unreleased_section_passes` | 空段 / 无该段（发版日）通过 |
| | `test_split_entries_keeps_continuation_lines_and_skips_headings` | 缩进续行归入条目，标题与段落不计入 |
| | `test_crlf_is_tolerated` | CRLF 文件 |
| 命令行 | `test_main_passes_on_real_changelog` | 真实文件退出码 0 |
| | `test_main_reports_failures_with_nonzero_exit` | 逐条 `[FAIL]` 输出、退出码 1 |

- 结果：ruff 全绿；全量回归 **1066 passed / 1 skipped**（115.71 s，基线 1013 + S0-T01 16 + S0-T02 16 + 本任务 21）。
  行覆盖率（标准库 `trace`，仅跑本任务用例）：`scripts/verify_changelog.py` **65/65 = 100%**。
  另对真实 CHANGELOG 的副本做变异检查：删「回滚」、删「平台」、「平台」写「无」三种改法，
  命令行均以非零码退出并点名条目。
- 问题与修复：
  1. 测试文件初稿误留一行无意义断言 → 提交前删除。
  2. 发现既有配置问题（非本任务引入）：`pyproject.toml` 的 ruff `ignore` 含已被移除的 `UP038`，
     每次运行 ruff 都输出一条告警，`SIM108` 重复列出 → 记入 S5-T01（ruff 改硬门禁）一并清理。
