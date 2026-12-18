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

> **更正（2026-12-19）**：S0-T02 起各任务记录里的「行覆盖率 100%」有误——当时调用标准库 `trace` 漏了标注
> 未执行行的 `--missing`，汇总脚本也没有统计这类行，未执行行不被计入，算出来恒为 100%。已按各任务原定的用例集
> 重算并逐条更正（S0-T01 的 100% 经复核无误）。测试通过与全量回归的结论不受影响；未执行行多为拆分前就
> 没有用例的错误分支，补齐见 S1-T16。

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
  行覆盖率（标准库 `trace`，仅跑本任务用例）：`backend/capabilities.py` **123/123 = 100%**（2026-12-19 复核无误）。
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
  行覆盖率（标准库 `trace`，仅跑本任务用例；2026-12-19 更正重算）：`scripts/verify_capability_matrix.py`
  **179/181 = 98.9%**（未执行：`--write` 写回 LF 换行文件的分支、入口行 `raise SystemExit(main())`；脚本已随 S1-T07 扩展）。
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
  行覆盖率（标准库 `trace`，仅跑本任务用例；2026-12-19 更正重算）：`scripts/verify_changelog.py` **101/102 = 99.0%**
  （未执行：入口行 `raise SystemExit(main())`；解析函数已随 S1-T04 扩展）。
  另对真实 CHANGELOG 的副本做变异检查：删「回滚」、删「平台」、「平台」写「无」三种改法，
  命令行均以非零码退出并点名条目。
- 问题与修复：
  1. 测试文件初稿误留一行无意义断言 → 提交前删除。
  2. 发现既有配置问题（非本任务引入）：`pyproject.toml` 的 ruff `ignore` 含已被移除的 `UP038`，
     每次运行 ruff 都输出一条告警，`SIM108` 重复列出 → 记入 S5-T01（ruff 改硬门禁）一并清理。

## S0-T04 发布页生成器（方案 §11.2）

- 变更：新增 `scripts/gen_release_notes.py`（固定五节发布页；默认打印，`--write` 写入 `release/RELEASE_NOTES.md`）
  与 `tests/test_gen_release_notes.py`；`scripts/verify_changelog.py` 增加结构化解析（`Entry` / `parse_entry` /
  `version_entries`，供生成器复用）；README 新增「已知边界」小节（注释标记之间为清单，发布页原样取用），
  发布清单第 5 步改为调用脚本。
- 用例（38 例：生成器 32 + 解析 6）：

| 组 | 用例 | 覆盖点 |
|---|---|---|
| 整页结构 | `test_page_has_five_sections_in_order` | 五节标题与顺序固定，标题行在前 |
| | `test_download_table_lists_artifacts_for_version` | 下载表列出本版本双端产物 |
| | `test_assets_of_other_versions_are_ignored` | 其他版本的产物不算数 |
| | `test_asset_templates_match_update_conventions` | 文件名与更新器（Python / Android 原生）及构建脚本一致 |
| 本版要点 | `test_highlights_are_truncated_to_three_with_hint` | 超过 3 条截断并提示条数 |
| | `test_highlight_uses_title_and_first_sentence` | 「标题：摘要」取自 CHANGELOG |
| | `test_no_truncation_hint_within_limit` | 不超过 3 条时无提示 |
| | `test_no_entries_gives_placeholder` | 无条目给占位说明 |
| | `test_entries_fall_back_to_archived_version_section` | 「未发布」已归档时读该版本段 |
| 兼容与迁移 | `test_compatibility_lists_four_elements_of_every_entry` | 每条的四要素全量列出（不受要点截断影响） |
| | `test_android_old_signature_hint_comes_from_signing_json` | 「旧签名须卸载」提示取自签名文件 |
| | `test_signing_without_previous_certificate_skips_uninstall_hint` | 无旧证书不写卸载提示；未知状态原样显示 |
| | `test_missing_signing_json_gives_placeholders` | 缺签名文件给占位说明 |
| | `test_unusable_signing_file_is_treated_as_missing` ×3 | 文件缺失 / 非法 JSON / 非对象 |
| 校验 | `test_checksums_match_file_contents` | SHA-256 等于文件内容的哈希 |
| | `test_certificate_fingerprint_comes_from_signing_json` | 证书指纹取自签名文件 |
| | `test_missing_artifacts_give_placeholder_instead_of_crash` | 无产物不崩溃：下载表标注、不出哈希表、给占位说明 |
| | `test_only_missing_artifacts_are_reported` | 只报告缺失的那一个 |
| 已知边界 | `test_known_limits_copied_verbatim_from_readme_block` | 原样取 README 标记块 |
| | `test_missing_known_limits_markers_give_placeholder` | 缺标记给占位说明 |
| | `test_known_limits_requires_both_markers` ×4 | 两个标记缺一即视为缺失 |
| 命令行与真实仓库 | `test_version_defaults_to_single_source` | 版本默认取 `backend/version.py` |
| | `test_main_prints_then_writes_the_same_page` | 打印与 `--write` 内容一致 |
| | `test_main_warns_on_stderr_when_artifacts_are_missing` | 缺产物时标准错误告警、页面给占位 |
| | `test_real_repo_files_generate_a_complete_page` | 真实 CHANGELOG / README / 签名文件可生成完整五节 |
| | `test_readme_release_checklist_calls_the_generator` / `test_readme_known_limits_block_is_a_bullet_list` | README 发布清单调用脚本；已知边界块是清单 |
| 解析（verify_changelog） | `test_parse_entry_*` ×4 | 标题 / 摘要 / 要素拆分；括注默认值；跨行与首句；无加粗标题 |
| | `test_version_section_matches_heading_exactly` / `test_version_entries_prefers_unreleased_then_archived` | 版本段精确匹配；先「未发布」后归档段 |

- 结果：ruff 全绿；全量回归 **1104 passed / 1 skipped**（118.80 s，上一任务 1066 + 38）。
  行覆盖率（标准库 `trace`，跑本任务两个用例文件；2026-12-19 更正重算）：`scripts/gen_release_notes.py`
  **148/149 = 99.3%**、`scripts/verify_changelog.py` **101/102 = 99.0%**（各只差入口行 `raise SystemExit(main())`）。
  对本机真实 `release/` 目录（留有 1.1.6 双端产物）生成：两个产物的 SHA-256 与 `sha256sum` 独立计算结果一致，
  证书指纹与 `mobile/release-signing.json` 一致。
- 问题与修复：
  1. **APK 文件名写错**：初版照方案 §11.2 模板写成 `Oh-EcoFin-Agent-<版本>.apk`（两个连字符），对真实
     `release/` 生成时 APK 被报「未找到」。仓库的实际约定是 `OhEcoFin-Agent-<版本>.apk`
     （`mobile/build_android.ps1`、Android 原生更新规则 `AppUpdateRules.APK_NAME`、README 下载链接三处一致），
     以仓库为准修正，并新增用例把生成器的文件名与更新器、构建脚本锁在一起。方案模板里的文件名与仓库不符，
     属文档笔误，未改方案文档。
  2. 校验节的表格与列表之间缺空行（部分 Markdown 渲染器会把列表并入表格）→ 补空行。
  3. `parse_entry` 对无加粗标题的条目，摘要残留行首「- 」→ 去掉。
  4. 测试初稿有几处写坏的断言（同一临时目录重复生成、无意义的条件表达式）→ 提交前重写整理。

## S0-T05 提交规范守护脚本（方案 §10.4）

- 变更：新增 `scripts/verify_commit_message.py`（校验 `type(scope): 摘要`、行为变化类提交的三段式正文与
  任务标注；可校验单份信息或提交历史；可直接作 commit-msg 钩子）与 `tests/test_verify_commit_message.py`；
  TASKS.md §1 补充使用说明与可选的钩子启用方式。
- 分支提交自检：`python scripts/verify_commit_message.py --range main..HEAD` 首次运行报 2 份不通过——
  `docs(optimization)`（任务清单提交）与 `ci(capabilities)`（S0-T02）的 scope 不在约定范围。两条都是本分支
  未推送的提交，改写提交信息后复检通过；改写用 cherry-pick 逐个重建，文件树与改写前完全一致
  （`git diff --stat` 为空），改写期间的备份 ref 在核对后删除。新旧对照：

  | 原提交 | 新提交 | 改动 |
  |---|---|---|
  | `46eeddb` `docs(optimization)` | `5a8ae2c` `docs(docs)` | 仅 scope |
  | `c44b188` S0-T01 | `9700a7f` | 哈希顺延，信息不变 |
  | `3931a9f` `ci(capabilities)` | `c39ee75` `ci(backend)` | 仅 scope |
  | `f5bd408` S0-T03 | `46b9d12` | 哈希顺延，信息不变 |
  | `5f7503d` S0-T04 | `ecf0ee4` | 哈希顺延，信息不变 |

- 用例（53 例）：

| 组 | 用例 | 覆盖点 |
|---|---|---|
| 合规信息 | `test_valid_behavior_commit_passes` | 三段 + 任务标注的 feat 提交通过 |
| | `test_every_behavior_type_needs_three_parts_and_task_line` ×4 | feat / fix / perf / refactor 缺正文与任务标注即失败 |
| | `test_every_agreed_scope_is_accepted` ×9 | 九个约定 scope 均可用 |
| | `test_breaking_change_marker_is_allowed` | `feat(scope)!:` 破坏性变更标记 |
| | `test_merge_and_revert_commits_are_not_checked` ×2 | Merge / Revert 不校验 |
| | `test_non_behavior_commit_may_omit_body_and_task_line` | 非行为变化类可不写正文 |
| | `test_crlf_message_is_tolerated` | CRLF 信息 |
| 标题 | `test_missing_or_unknown_scope_fails` ×4 | 缺 scope、未约定 scope、大小写不符、空 scope |
| | `test_scope_hint_lists_every_agreed_scope` | 报错信息列出全部可选 scope |
| | `test_malformed_header_fails` ×5 | 大写 type、未约定 type、缺冒号、摘要句号结尾、空摘要 |
| | `test_blank_line_is_required_between_header_and_body` | 标题与正文之间空一行 |
| 三段式正文 | `test_missing_body_part_fails` ×3 | 缺任一段 |
| | `test_empty_body_part_fails` ×3 | 段内容为空 |
| | `test_body_parts_in_wrong_order_fail` | 三段顺序 |
| 任务标注 | `test_behavior_commit_requires_task_line` | 行为变化类缺任务标注 |
| | `test_malformed_or_unregistered_task_line_fails` ×4 | 编号位数、缺方案节号、小写、未登记编号 |
| | `test_two_task_lines_fail` | 任务标注重复 |
| | `test_other_types_validate_task_line_when_present` | 非行为变化类写了也校验 |
| | `test_known_task_ids_reads_ledger_headings` / `test_real_ledger_is_used_by_default` | 从 TASKS.md 标题取编号；默认读真实清单 |
| 命令行与钩子 | `test_main_reads_a_message_file` / `test_main_reads_stdin` | 文件参数、标准输入 |
| | `test_last_and_range_are_exclusive` | `--last` 与 `--range` 互斥 |
| | `test_commit_messages_returns_newest_first` | 读取提交历史（临时仓库） |
| | `test_main_exit_code_reflects_the_checked_range` | 通过 / 不通过区间的退出码与输出 |
| | `test_hook_rejects_bad_commits_and_admits_good_ones` | 作为 commit-msg 钩子：拒绝不合规、放行合规 |
| | `test_task_commits_on_this_branch_pass_self_check` | 本分支带任务标注的提交全部合规（无本地 main 时跳过） |

- 结果：ruff 全绿；全量回归 **1157 passed / 1 skipped**（118.77 s，上一任务 1104 + 53）。
  行覆盖率（标准库 `trace`，仅跑本任务用例；2026-12-19 更正重算）：`scripts/verify_commit_message.py`
  **107/111 = 96.4%**（未执行：任务清单不可读时的兜底、摘要只含空白的分支、入口行）。
  钩子实测：在仓库外的临时仓库按 TASKS.md 的钩子内容安装，不合规提交被拒绝（`git commit` 退出码 1），
  合规的任务提交通过（退出码 0）。分支自检 `--range main..HEAD` 结论「通过」。
- 问题与修复：
  1. 测试初稿写成 `needle in check_message(...)`（对失败说明的列表做成员判断）→ 改为拼接后做子串判断。
  2. 改写提交时 `git cherry-pick -q` 不是合法参数（打印用法并以 129 退出，当时未改动任何提交）→
     去掉该参数重做；改写前先建临时备份 ref，确认文件树一致后删除。
  3. 钩子脚本初稿缺 shebang → 文档里的命令补上 `#!/bin/sh`，并增加临时仓库里的钩子实测用例。

## S1-T01 路由表基础设施 + 路由清单金样（方案 §10.1）

- 变更：新增 `backend/api/`（`routing.py`：`RouteTable` / `middleware` / `assemble` / `compose_lifespan` /
  `route_inventory` / `inventory_diff` / `sample_url` / `resolving_route` / `write_golden`）；
  对**拆分前**的应用生成金样 `tests/golden/routes.json`（65 条 API 路由）；新增 `tests/test_route_contract.py`。
  `create_app` 在本任务未改动。
- 事实核对（生成金样时实测）：应用共 65 条 API 路由；局域网模式、关闭演示、关闭沙箱、开启同花顺、
  Android 平台五种设置下路由清单完全相同；不存在被遮蔽的路由（每条路由对自身的样例 URL 都是应用里的
  第一个完整匹配）——所以拆分后按域分表挂载、域间顺序改变，也不会改变任何请求的处理方。
- 用例（25 例）：

| 组 | 用例 | 覆盖点 |
|---|---|---|
| 金样契约 | `test_route_inventory_matches_golden` | 应用路由清单与金样逐条相等 |
| | `test_contract_detects_an_added_route` / `test_contract_detects_a_removed_route` | 多一条或少一条路由都会被点名 |
| | `test_golden_count_equals_api_routes_in_app` | 金样条数 = `app.routes` 里的 API 路由数 |
| | `test_golden_is_sorted_and_has_no_duplicates` | 金样有序、无重复 |
| | `test_every_route_resolves_to_itself` | 每条路由的实际匹配方是自身（无遮蔽） |
| | `test_write_golden_reproduces_the_committed_file` | 重新生成的金样与入库文件逐字相同 |
| | `test_route_inventory_is_independent_of_settings` ×4 | 局域网 / 关闭演示 / 关闭沙箱 / 开启同花顺 |
| | `test_route_inventory_is_the_same_on_android` | Android 平台路由相同 |
| RouteTable / assemble | `test_assemble_mounts_routes_in_table_order` | 按表的顺序挂载 |
| | `test_assemble_preserves_methods_and_endpoint_names` | 方法、端点名、`url_path_for` 不变 |
| | `test_assembled_routes_are_served_and_tables_can_be_empty` | 能响应请求；空表可用 |
| | `test_route_table_routes_lists_only_api_routes` | `routes` 只列 API 路由 |
| | `test_route_table_accepts_known_stages` ×3 / `test_route_table_rejects_unknown_stage` | 启动阶段标注校验 |
| 中间件 | `test_middlewares_are_added_in_registration_order_and_outer_last` | 按登记顺序加入，后加的在栈的外层 |
| lifespan | `test_compose_lifespan_enters_in_order_and_exits_in_reverse` | 按表顺序进入、逆序退出，无 lifespan 的表跳过 |
| | `test_compose_lifespan_works_without_any_lifespan` | 全无 lifespan 时正常启动 |
| 匹配 | `test_sample_url_respects_path_converters` | 路径参数的样例值符合类型约束 |
| | `test_resolving_route_follows_first_full_match` | 按应用顺序取第一个完整匹配 |

- 结果：ruff 全绿；全量回归 **1182 passed / 1 skipped**（115.75 s，上一阶段 1157 + 25）。
  行覆盖率（标准库 `trace`，仅跑本任务用例；2026-12-19 更正重算）：`backend/api/routing.py` **92/96 = 95.8%**
  （未执行的 4 行是 S1-T07 新增的 `stage_reached` / `tables_up_to`，由 test_api_registry 覆盖）。
- 问题与修复：
  1. `Middleware` 是数据类，不能直接接收 `dispatch=` 之类的关键字参数 → 增加工厂函数
     `middleware(cls, *args, **kwargs)`，写法与 `app.add_middleware` 一致。
  2. 测试笔误：`TempPathFactory.mkdtemp` 应为 `mktemp`；FastAPI 的 `APIRouter.get` 不自动补 HEAD → 修正断言。
  3. 金样初版用 `indent=2` 展开，一条路由占 7 行，diff 不易读 → 改为一条路由一行。

## S1-T02 `wire_core`：健康 / 中间件 / 应用内更新 / 密钥设置 / 模型绑定 / 会话基础面（方案 §10.1）

- 变更：新增 `backend/api/core.py`——`wire_core(ctx, settings, deps)` 返回核心域路由表（12 条路由、
  2 条中间件、lifespan）。`backend/app.py` 的 `create_app` 改为「建表 → `FastAPI(lifespan=compose_lifespan(tables))`
  → `assemble`」，其余域的路由暂留原处；两个请求模型随路由迁入。`create_app` 跨度 1196 → 957 行，
  `app.py` 1880 → 1619 行。
- 依赖注入的接缝：`load_key` / `missing_required_keys` / `LOOPBACK_CLIENTS` 的既有用例是通过替换
  `backend.app` 里的同名对象来隔离的（`test_updater` 甚至在应用建好之后才替换 `LOOPBACK_CLIENTS`），
  所以由 `create_app` 经 `CoreDeps` 注入，回环集合按请求时取值——既有用例一行未改即通过。
- 验证：路由金样 65 条逐条不变；`tests/test_updater.py`、`tests/test_api.py`、`tests/test_next_api.py`、
  `tests/test_secret_store.py`、`tests/test_capabilities.py` 未改动且全部通过；新增 `tests/test_api_core.py`（8 例）：

| 用例 | 覆盖点 |
|---|---|
| `test_wire_core_is_repeatable_and_holds_no_global_state` | 两次调用互不共享路由对象；表名、阶段、中间件、lifespan 齐备 |
| `test_wire_core_owns_exactly_the_core_routes_in_order` | 12 个端点及顺序，逐条等于金样 |
| `test_core_table_mounts_on_its_own` | 核心表可单独挂到新应用上启动并提供健康 / 能力接口；其他域路由不在表内 |
| `test_loopback_clients_is_read_at_request_time` | 应用建好后再改回环集合，路由按请求时的值判定 |
| `test_create_app_keeps_the_backend_app_seam_for_loopback_clients` | 替换 `backend.app.LOOPBACK_CLIENTS` 的既有接缝仍有效 |
| `test_health_reports_missing_keys_through_injected_dep` | 替换 `backend.app.missing_required_keys` 后健康接口如实报 degraded |
| `test_core_lifespan_starts_and_stops_the_snapshot` | lifespan 进入时启动快照、退出时停止 |
| `test_access_control_sits_outside_cors` | 中间件栈顺序：访问控制在 CORS 之外 |

- 结果：ruff 全绿；全量回归 **1190 passed / 1 skipped**（123.93 s，上一任务 1182 + 8）。
  行覆盖率（标准库 `trace`，跑核心域相关的 6 个用例文件；2026-12-19 更正重算）：`backend/api/core.py` **217/234 = 92.7%**。
- 问题与修复：
  1. 拼接 `app.py` 后留下 11 个不再使用的 import → 用 `ruff --fix --select F401` 清理，再补上
     `wire_core` / `CoreDeps` / `assemble` / `compose_lifespan` / `RouteTable` 的 import。
  2. 测试输出里偶发「Windows fatal exception: code 0x8001010d」（`ssl.create_default_context` 初始化证书
     上下文时由系统层抛出；进程未中断、退出码 0）。回查历史日志：S0-T01 / S0-T02 / S0-T05 的全量回归里
     各出现过一次，基线与 S1-T01 没有——与本次改动无关的环境噪声（COM 错误码
     `RPC_E_CANTCALLOUT_ININPUTSYNCCALL`），未处理，记录备查。

## S1-T03 `wire_data`：目录 / 数据集 / SQL / 沙箱 / 分析（方案 §10.1）

- 变更：新增 `backend/api/data.py`——`wire_data(ctx, settings)` 返回数据域路由表（19 条路由）；
  三个请求模型（`CatalogImportRequest` / `SqlQueryRequest` / `SandboxRunRequest`）随路由迁入；
  `create_app` 的路由表列表加入 `wire_data`。`create_app` 跨度 957 → 761 行，`app.py` 1619 → 1388 行。
- 新增 `tests/test_api_wiring.py`：各域路由表的通用装配校验（纯函数可重复、端点归属与顺序逐条等于金样、
  可独立挂载、`create_app` 按登记顺序挂载且总数不变），每抽出一个域登记一项；
  `tests/test_api_core.py` 里与之重复的 3 例并入该文件（核心域特定的接缝 / 生命周期 / 中间件顺序 5 例保留）。
- 验证：路由金样 65 条逐条不变；`tests/test_api_data.py`、`tests/test_api_analysis.py`、
  `tests/test_code_sandbox.py`、`tests/test_sql_guard.py`、`tests/test_sandbox.py`、`tests/test_catalog.py`、
  `tests/test_datasets.py` 未改动且全部通过。
- 用例（本任务新增 7 例，参数化覆盖 core 与 data 两域）：

| 用例 | 覆盖点 |
|---|---|
| `test_domain_table_is_repeatable_and_holds_no_global_state` ×2 | 两次装配互不共享路由对象 |
| `test_domain_owns_exactly_its_routes_in_order` ×2 | 端点名与顺序；逐条等于金样 |
| `test_domain_table_mounts_on_its_own` ×2 | 只挂一张表也能响应；其他域路由不在表内 |
| `test_create_app_mounts_domain_tables_in_order` | 各域按登记顺序排在前面，其余路由总数不变、无重名 |

- 结果：ruff 全绿；全量回归 **1194 passed / 1 skipped**（123.52 s；上一任务 1190 − 并入的 3 + 新增 7）。
  行覆盖率（标准库 `trace`，跑数据域相关的 6 个用例文件；2026-12-19 更正重算）：`backend/api/data.py` **184/202 = 91.1%**。
- 问题与修复：
  1. 拼接脚本的模型区行号差一行（锚点断言拦下，未写入文件）→ 按实际行号修正后重跑。
  2. 拼接后 16 个 import 不再使用 → `ruff --fix --select F401` 清理，补上 `wire_data` 的 import。

## S1-T04 `wire_agent`：反馈 / 成本 / 记忆归因 / 决策 / 聊天 / 辩论（方案 §10.1）

- 变更：新增 `backend/api/agent.py`——`wire_agent(ctx, settings)` 返回智能体域路由表（10 条路由，含
  `_run_debate` 等内部 helper 与 `_sse_headers` / `_persist_event`）；随路由迁入的还有 `ChatRequest` /
  `ResumeRequest` 模型、模式判定关键词 `DEBATE_KEYWORDS` / `ADVISOR_KEYWORDS`、`_load_debate_run` 与
  `_extract_symbol`。`create_app` 跨度 761 → 342 行，`app.py` 1388 → 921 行。
- 代码逐行搬移（脚本切片，仅把 `@app.` 换成 `@router.`），未重新录入。
- 兼容接缝：`eval/run_ablation.py` 与 `tests/test_api.py` 从 `backend.app` 导入 `_extract_symbol`——函数本体
  迁入 agent，`backend.app` 保留再导出，有用例锁定两者是同一个函数。
- 验证：路由金样 65 条逐条不变；`tests/test_api.py`、`tests/test_api_orchestration.py`、`tests/test_next_api.py`
  未改动且通过；`tests/test_api_wiring.py` 登记 agent 域并新增 2 例。
- 用例（本任务新增 5 例）：

| 用例 | 覆盖点 |
|---|---|
| `test_domain_table_is_repeatable_and_holds_no_global_state[agent]` | 两次装配互不共享路由对象 |
| `test_domain_owns_exactly_its_routes_in_order[agent]` | 10 个端点及顺序，逐条等于金样 |
| `test_domain_table_mounts_on_its_own[agent]` | 只挂智能体表也能响应；其他域的探针路径均为 404 |
| `test_extract_symbol_is_re_exported_from_backend_app` | `backend.app._extract_symbol` 与 agent 里的是同一个函数 |
| `test_chat_mode_keywords_unchanged_by_the_move` | 模式判定关键词搬移后不变 |

- 结果：ruff 全绿；全量回归 **1199 passed / 1 skipped**（123.39 s，上一任务 1194 + 5）。
  行覆盖率（标准库 `trace`，跑聊天 / 编排 / 新接口相关的 5 个用例文件；2026-12-19 更正重算）：`backend/api/agent.py` **304/402 = 75.6%**。
- 问题与修复：
  1. 第一版拼接脚本把装饰器连同缩进一起替换（`@router.` 落在第 1 列，20 处语法错误）→ 从 git 恢复
     `app.py` 后改为保留缩进重做。
  2. 通用用例「其他域路由不在表内」原用 `GET /api/chat` 判 404，对智能体表会得到 405（该路径只有 POST）
     → 改为逐个检查其他域的探针路径。
  3. 拼接后 17 个 import 不再使用 → `ruff --fix` 清理，补上 `wire_agent` 与 `_extract_symbol` 的 import 并整理顺序。

## S1-T05 `wire_trading` + `wire_advisor`：信号 / 模拟盘 / 实盘状态 / 投顾合规（方案 §10.1 归域）

- 变更：新增 `backend/api/trading.py`——`wire_trading(ctx, settings)`（10 条路由；随路由迁入
  `PaperOrderRequest` 模型、`_norm_symbol`、看板辅助 `_paper_account` / `_risk_level`）与
  `backend/api/advisor.py`——`wire_advisor(ctx, settings)`（5 条路由；随路由迁入四个请求模型，
  含 `extra="forbid"` 的 `GoalPlanRequest`）。代码逐行搬移（脚本切片，仅把 `@app.` 换成 `@router.`）。
  `create_app` 跨度 342 → 115 行，`app.py` 921 → 626 行。
- 验证：路由金样 65 条逐条不变；`tests/test_api_trading.py`、`tests/test_api_advisor.py`、
  `tests/test_brokers.py` 未改动且全部通过；`tests/test_api_wiring.py` 登记两个域。
- 用例（本任务新增 6 例，参数化覆盖 trading 与 advisor）：

| 用例 | 覆盖点 |
|---|---|
| `test_domain_table_is_repeatable_and_holds_no_global_state` ×2 | 两次装配互不共享路由对象 |
| `test_domain_owns_exactly_its_routes_in_order` ×2 | 端点名与顺序（10 + 5），逐条等于金样 |
| `test_domain_table_mounts_on_its_own` ×2 | 只挂一张表也能响应；其他域的探针路径均为 404 |

- 结果：ruff 全绿；全量回归 **1205 passed / 1 skipped**（127.27 s，上一任务 1199 + 6）。
  行覆盖率（标准库 `trace`，跑交易 / 投顾 / 券商 / 装配 4 个用例文件；2026-12-19 更正重算）：
  `backend/api/trading.py` **121/141 = 85.8%**、`backend/api/advisor.py` **89/123 = 72.4%**。
- 问题与修复：
  1. 拼接脚本生成的 `trading.py` 有三处空行不规整（类定义前少一行、两处多一行）且缺 `import re`
     → 逐处修正后 lint 全绿。
  2. 拼接后 24 个 import 不再使用 → `ruff --fix` 清理，补上两个 `wire_*` 的 import 并整理顺序。

## S1-T06 `wire_reports` + `wire_audit`：报告 / 审计 / 运行记录（方案 §10.1）

- 变更：新增 `backend/api/reports.py`——`wire_reports(ctx)`（5 条路由：列表 / 组合 / 读取 / 导出 / 重跑）与
  `backend/api/audit.py`——`wire_audit(ctx)`（4 条路由：审计列表 / 审计详情 / 运行记录列表 / 详情）。
  代码逐行搬移（脚本切片，仅把 `@app.` 换成 `@router.`）。至此 65 条路由全部来自各域路由表，
  `create_app` 只剩「建上下文 → 建表 → 挂载 → 静态托管」，跨度 115 → 31 行，`app.py` 626 → 536 行。
- 验证：路由金样 65 条逐条不变；`tests/test_api_reports.py`、`tests/test_api_audit.py`、
  `tests/test_agent_tools.py` 未改动且全部通过；`tests/test_api_wiring.py` 登记两个域，
  「挂载顺序」用例此时覆盖全部 65 条路由。
- 用例（本任务新增 6 例，参数化覆盖 reports 与 audit）：

| 用例 | 覆盖点 |
|---|---|
| `test_domain_table_is_repeatable_and_holds_no_global_state` ×2 | 两次装配互不共享路由对象 |
| `test_domain_owns_exactly_its_routes_in_order` ×2 | 端点名与顺序（5 + 4），逐条等于金样 |
| `test_domain_table_mounts_on_its_own` ×2 | 只挂一张表也能响应；其他域的探针路径均为 404 |

- 结果：ruff 全绿；全量回归 **1211 passed / 1 skipped**（125.49 s，上一任务 1205 + 6）。
  行覆盖率（标准库 `trace`，跑报告 / 审计 / 工具 / 装配 4 个用例文件；2026-12-19 更正重算）：
  `backend/api/reports.py` **55/59 = 93.2%**、`backend/api/audit.py` **32/40 = 80.0%**。
- 问题与修复：
  1. 拼接脚本生成的两个模块各有多余空行（函数定义前多一行、`router = APIRouter()` 后多一行）
     → 逐处修正。
  2. 拼接后 9 个 import 不再使用 → `ruff --fix` 清理，补上两个 `wire_*` 的 import 并整理顺序。

## S1-T07 `assemble` 收口 + `AppContext` 装配拆分 + 阶段挂载钩子（方案 §10.1，§5.3 前置）

- 变更：
  - 新增 `backend/api/registry.py`：`build_tables(ctx, settings, deps)` 按固定顺序建出 7 张域路由表
    （core → data → agent → trading → advisor → reports → audit）；`mounted_domains(tables)` 给出
    「域名 → 启动阶段」，域名重复即报错。`create_app` 只剩「建上下文 → 建表 → 建应用 → `assemble` →
    静态托管」，跨度 31 → 26 行（基线 1196 行，方案验收 ≤ 80 行）。
  - `backend/api/routing.py`：启动阶段常量 `DEMO / ANALYSIS / AGENT`、`stage_reached`（未知阶段报错）、
    `tables_up_to`（方案 §5.3 分段挂载的钩子：取启动阶段不晚于目标阶段的表，保持顺序）；七张表全部标注阶段
    （core = demo；data / trading / advisor / reports / audit = analysis；agent = agent）。
  - `backend/app.py`：`AppContext.__init__`（122 行）与 `wire`（232 行）拆成 13 个按域的构建 / 注册函数
    （`_build_core` / `_build_data` / `_build_hithink` / `_build_catalog` / `_build_execution` /
    `_build_engines` 与各 `_register_*_tools`），单个最长 46 行；逐段搬移、不改行为。密钥读取、缺失密钥
    检查、回环客户端集合收进 `CoreDeps` 经参数注入——测试替换 `backend.app.load_key` /
    `missing_required_keys` / `LOOPBACK_CLIENTS` 的做法与拆分前一致。
  - `scripts/verify_capability_matrix.py` 第三项检查接入装配注册表：域名唯一、core 在最前、
    65 条应用路由逐条等于注册表展开、能力所需路由已挂载；摘要输出
    「装配注册表 7 个域（demo 1 / analysis 5 / agent 1），65 条应用路由全部来自注册表」。
  - 新增工具注册金样 `tests/golden/tools.json`（default / sandbox / hithink / full / android 五个设置变体），
    作为 `AppContext.wire` 拆分的安全网；README 目录结构补 `api/` 一行。
- 验证：路由金样 65 条逐条不变；工具金样 5 个变体逐条不变（集合、顺序与属性）；「挂载顺序」用例此时覆盖
  全部 65 条路由；能力矩阵门禁 3 项 PASS；既有用例（`test_api.py` / `test_next_api.py` /
  `test_hithink_app_wiring.py` 等）未改动且全部通过。
- 用例（本任务新增 25 例）：

| 文件 | 用例 | 覆盖点 |
|---|---|---|
| `tests/test_tool_registry_contract.py`（9） | `test_tool_registry_matches_golden` ×5 | 五个设置变体下注册的工具集合与顺序等于金样 |
| | `test_golden_covers_every_variant_and_default_starts_with_market_tools` | 金样含全部变体；默认变体首尾工具 |
| | `test_inventory_diff_points_out_added_and_removed_tools` | 清单对比能指出多出 / 缺失的工具 |
| | `test_variants_differ_only_in_the_optional_tools` | 沙箱 / 同花顺 / Android 的裁剪互不串扰 |
| | `test_write_golden_reproduces_the_committed_file` | 重新生成的金样与已提交文件逐字节一致 |
| `tests/test_api_registry.py`（13） | `test_registry_order_and_stages` | 7 张表的顺序与阶段标注 |
| | `test_registry_builds_the_same_tables_create_app_mounts` | 注册表重建出的表 = 应用实际挂载的路由 |
| | `test_mounted_domains_rejects_duplicate_names` | 域名重复报错 |
| | `test_tables_up_to_filters_by_stage_and_keeps_order` ×3 | 按阶段取表、保持顺序 |
| | `test_stage_reached_validates_stage_names` | 阶段先后；未知阶段报错 |
| | `test_assembling_up_to_a_stage_mounts_exactly_its_tables` ×3 | 只挂到某一阶段时，路由正好是这些表的展开 |
| | `test_context_builds_every_domain_and_leaves_agent_slots_for_wire` | 分步构建后各域槽位齐全；智能体域在 `wire()` 前为空 |
| | `test_android_build_forces_the_sandbox_off` | Android 构建强制关闭沙箱 |
| | `test_tushare_token_resolution_order` | Tushare token 取值优先级（配置 > 密钥库 > 环境变量） |
| `tests/test_verify_capability_matrix.py`（+3，16 → 19） | `test_compare_assembly_reports_routes_mounted_outside_the_registry` | 路由不是来自注册表时的失败说明 |
| | `test_compare_assembly_reports_capability_routes_missing_from_the_app` | 能力所需路由缺失时的失败说明 |
| | `test_compare_assembly_rejects_a_broken_registry`、`test_run_reports_broken_registry` | 域名重复 → 门禁失败 |

- 结果：ruff 全绿；全量回归 **1236 passed / 1 skipped**（122.57 s，上一任务 1211 + 25；为含更新接口
  用例修复 `2e1443a` 后的复跑，日志里不再出现「Windows fatal exception」）。
  行覆盖率（更正后的口径，见文首更正说明；全量 = 全部 1236 例，分母与标准库 `trace` 相同）：

| 模块 | 仅跑本任务用例（6 个文件） | 全量 | 未执行行 |
|---|---|---|---|
| `backend/api/registry.py` | 29/31 = 93.5% | 29/31 = 93.5% | `TYPE_CHECKING` 下 2 行只供类型检查的 import |
| `backend/api/routing.py` | 68/96 = 70.8% | **96/96 = 100%** | — |
| `backend/app.py` | 388/420 = 92.4% | 388/420 = 92.4% | 沙箱工具、迷你目录 / 实盘通道装配失败降级、`search_news` 与 `ask_risk_question` 包装、`main()` 入口 |

  全量口径下拆分出的其余模块：`core` 92.7%、`data` 91.1%、`agent` 75.6%、`trading` 85.8%、
  `advisor` 90.2%、`reports` 93.2%、`audit` 90.0%、`capabilities` 100%。未执行行均为拆分前就没有用例的
  分支，补齐记入 S1-T16。
- 问题与修复：
  1. **覆盖率误报**：复核时发现此前各任务记录的「行覆盖率 100%」是统计口径错误（`trace` 漏了 `--missing`，
     未执行行没有被标出，也没有被计入）。已按各任务原定用例集逐条重算并更正（见文首更正说明）；
     全量口径另用标准库 `sys.settrace` 采集器复核，与 `trace` 在两边都量到的文件上数字一致。
  2. **带跟踪器跑全量以 access violation 崩掉**：崩溃栈落在 `backend/ops/updater.py` 的 `launch_installer`。
     根因是 `tests/test_updater.py::test_update_apply_requires_guard_header`——它经 `/api/update/apply`
     触发 apply 后，后台线程会真的调用 `ShellExecuteExW("runas")` 启动下载到临时目录的假安装包（用例只拦截了
     退出钩子）；该线程卡在 shell32 里直到进程结束，这也是以往日志里「Windows fatal exception」噪音的来源。
     已在该用例的 `api` fixture 里把启动器换成空操作并等后台线程结束（独立提交
     `test(backend): 更新接口用例不再真的提权启动安装器`，57 例单独通过且不再出现该噪音）。
  3. 标准库 `trace` 用 `--ignore-dir` 忽略 `.venv` 会让同名的业务模块（core / data / reports / routing）的
     cover 文件消失 → 全量口径改用仓库外的 `covline.py` / `covchunks.py`（`sys.settrace` 只记目标文件的行，
     8 路并行取并集，约 1 分钟），不新增仓库依赖。
  4. 测试在 `create_app` 之后才替换 `LOOPBACK_CLIENTS` → 该依赖改为传入取值函数（调用时取值），
     而不是建应用时固化成集合。

## S1-T14 代码结构度量脚本与两提交对比（方案 §10.2，§1-P8）

- 变更：新增 `scripts/code_metrics.py`（纯 `ast`：复杂度 = 1 + 决策数；嵌套深度；跨度；
  工作区与任意 git 引用的度量；`--compare` 对比新增/删除/恶化/改善）与 `tests/test_code_metrics.py`。
- 真实度量（默认范围 `backend desktop eval scripts`，与方案附录 B 同量级）：
  `wire_agent` 复杂度 44 / 跨度 425；`build_signal_strategy` 37 / 214；`wire_core` 33 / 260；
  `deduplicate_factors` 31 / 嵌套 4 / 186；`DailyReviewService.run` 26 / 181；
  `ReportService.compose` 23 / 217；`audit_report` 24 / 嵌套 6 / 139。
- 用例（9 例）：复杂度/嵌套/跨度计数、类方法与嵌套函数计量、`async for` 与 `match`、
  语法错误、路径遍历与排序、`diff_metrics` 五类变化、`resolve_range`、CLI JSON 输出、
  对历史提交的 `--compare`、真实热点与方案同量级。
- 结果：ruff 全绿；`tests/test_code_metrics.py` 9 passed。
- 问题与修复：
  1. 复杂度口径最初把列表推导的 `if` 算作决策节点 → 统一按 `ast.If` 等语句/表达式节点统计，
     推导式内 `if` 不额外计数；断言与注释同步修正。
  2. 初版测试残留未用 `Path`、脚本残留未用 `sys` → ruff 清理。

## S1-T08 热点：compose → 块渲染 / 引用收集 / 导出三组函数（方案 §10.1，§2.2-G2）

- 变更：`backend/reports/service.py` 的 `ReportService.compose`（217 行 / 23 复杂度）拆为
  `_render_block`（含 text / analysis / sql 三个块渲染函数，统一收集引用）、`_build_spec`、`_audit_spec`、
  `_render_formats`、`_export_spec`；`compose` 只保留块数校验与编排。行为逐字段保持：
  `spec_hash` 计算字段顺序、`citations` 仅在非空时加入哈希、blocked 时先落 spec 再抛 `ReportAuditError`、
  渲染失败回滚目录、三格式并行渲染与图表串行前提均原样保留。
- 度量（`scripts/code_metrics.py`）：`compose` 23/217 → **4/21**；新函数最大 `_render_sql_block` 5/1/35、
  `_render_analysis_block` 4/1/43、`_export_spec` 4/1/37，均在预算内。
- 用例：既有报告 / 审计 / 编排 / 装配 / 可信审计 / 信源分级用例未改动全部通过（125 passed）；
  ruff 全绿。
- 问题与修复：无行为差异；初次批量运行误把不存在的测试文件名传给 pytest，改为实际存在的 7 个文件。

## S1-T09 热点：`quant/strategies.py build_signal_strategy` → 规则表驱动（方案 §10.1，§2.2-G2）

- 变更：`backend/quant/strategies.py` 的原 214 行 `build_signal_strategy`（按 `kind` 写 if/elif 分支）
  改为 `SignalRule` 规则表驱动：模块级 `SIGNAL_RULES`（`macd` / `rsi` / `bollinger` / `boll` / `grid`）
  登记 setup / entry / exit，`SIZING_RULES`（`all_in` / `grid`）与 `RISK_RULES`（`daily_limit`）
  为仓位与风控注册表；执行账本逻辑抽为 `_init_strategy` / `_next` / `_next_directional` / `_next_grid` /
  `_queue_grid_levels` / `_submit` / `_notify_order` / `_record_execution` / `_remove_lot` / `_record_equity`，
  返回的 `_NextStrategy` 只做委托。Backtrader 仍延迟导入。未登记的 `kind` 明确抛 `ValueError`。
- 度量（`scripts/code_metrics.py`）：`build_signal_strategy` 37/214 → **1/26**；新函数最大 `_next_grid` 8/2/46，
  其余均 ≤ 4/25，全部在预算内。
- 用例：新增 `tests/test_signal_rules.py` 5 例（规则表覆盖全部策略、未知 kind 报错、返回 bt.Strategy 子类、
  monkeypatch 登记新规则一行生效、仓位/风控注册表可插拔）；既有策略/回测/量化/信号/因子用例
  129 例通过；`tests/test_code_metrics.py` 热点断言改为检查拆分后函数在预算内；ruff 全绿。
- 问题与修复：
  1. T08/T09 拆分后 `test_code_metrics.py` 的热点规模断言（要求 repo 存在 ≥20 复杂度函数）失效 →
     改为断言已拆分函数均落在复杂度 ≤20、跨度 ≤120 预算内。
  2. 规则函数需要访问配置与指标，统一以 `strategy._config` / `strategy` 实例属性传递，不引入额外依赖。

## S1-T16 拆分后各模块错误分支用例补齐（方案 §10.1；§1「覆盖率口径」的落实）

- 补齐用例（在既有修改基础上新增）：
  - `tests/test_api_advisor.py` / `test_api_audit.py` / `test_api_core.py` / `test_api_data.py` /
    `test_api_reports.py` / `test_api_trading.py` / `test_updater.py`：投顾缺题与未装配、审计与报告 404、
    `/api/llm/bindings`、密钥保存失败 400、启动行情刷新超时与结算循环异常降级、数据集/沙箱/局域网导入错误、
    交易行情缺失与非法风控等级、更新冲突等分支。
  - 新增 `tests/test_api_agent_errors.py`（12 例）：`_load_debate_run` 缺失与损坏 JSON、决策历史空结果、
    auto 模式投顾/闲聊分流与 self_critique 失败降级、事件落库失败容错、引擎 done 后异常、SSE 心跳、
    坏 Last-Event-ID、chat_stream 尾部 21 次心跳后主动断开与客户端断开、生成器取消时取消引擎任务、
    分层摘要成功/短历史/失败降级、辩论异常终态、辩论审计与决策落库失败容错、辩论详情损坏指标、
    checkpoint 续跑缺失 409 与成功续跑。
  - 新增 `tests/test_app_fallbacks.py`（5 例）：迷你目录导入失败、实盘通道装配失败、搜索工具委托、
    ask_risk 桩拦截、沙箱工具成功/失败映射。
  - 删除 `backend/api/agent.py` 中 while 循环外恒不可达的「NO_TERMINAL」死分支（8 行）。
- 覆盖率（全量 pytest + coverage，`--include="backend/api/*,backend/app.py"`）：
  - 补齐前：agent.py 72%（缺 73 行）、app.py 94%（缺 16 行）、其余 backend/api 模块 100%、合计 93%。
  - 补齐后：**agent.py 98%**（仅缺 232-233 真实事件 yield 行、446 `pass` 分支、488 防御性 502）、
    **app.py 98%**（仅缺 585-589/594 的 `main()` 入口，按验收口径排除）、其余模块 100%，合计 99%。
- 结果：全量 pytest 通过（测试通过率 100%）；ruff 全绿。
- 问题与修复：
  1. 智能体域首次写成在 TestClient 上下文外读取 `ctx.react`/`ctx.debate` → 引擎在 lifespan 启动时才装配，
     全部改为进入 `with TestClient(app)` 后再打桩。
  2. 摘要降级断言原按 4 条历史计数，实际上一轮对话已落库为 6 条 → 改为断言不含 system 摘要块且长度为 6。

## S1-T10 热点：`quant/factor_layers.py deduplicate_factors` → 分步流水（方案 §10.1，§2.2-G2）

- 变更：`deduplicate_factors`（186 行 / 31 复杂度）拆为 `_validate_dedupe_args`、`_matrix_names`、
  `_empty_dedupe_result`、`_fill_ic_stats_from_series`、`_rank_factors`、`_build_correlation`、
  `_strongest_correlation`、`_decision_payload`、`_greedy_dedupe`；主函数只做输入规范化与结果组装，
  校验顺序、IC 序列补充、排序键、原因文案、矩阵舍入与查询样本口径逐字段保持。
- 度量：`deduplicate_factors` 31/4/186 → 2/0/37；新函数最大 `_greedy_dedupe` 5/4/36，全部在预算内。
- 用例：既有 `tests/test_factor_layers.py` 34 例（含 16 例去重用例）不改动全部通过；
  新增 `tests/test_factor_dedupe_golden.py` 1 例锁定固定夹具的 kept/removed、原因文案、
  决策顺序、相关矩阵与优先级金样；ruff 全绿。
- 问题与修复：金样中决策顺序按 |IC 均值| 应为 momentum(0.07) 在 quality(0.06) 之前，
  修正期望顺序后通过；实现无行为变化。

## S1-T11 热点：`engine/debate.py run` → 状态机拆 handler（方案 §10.1，§2.2-G2）

- 变更：新增 `DebateState` 数据类承载 session/symbols/datapack/transcript/bull/bear/risk/report
  等阶段状态；`run` 拆为 `_stage_evidence`（checkpoint 跳过取数 + 工具事件 + 上下文快照）、
  `_stage_debate`（`_stage_merged_round` + `_parse_merged`，多空逐轮 lambda 捕获默认参数）、
  `_stage_risk`、`_stage_synthesis`、`_apply_verification_flags`、`_quality_payload`、
  `_build_result`、`_publish_result`。Prompt 拼接、失败留痕、复核标记、quality 字段、
  SSE 事件（debate_metrics/chart）与返回结构逐字段保持。
- 度量：`run` 193 行 → **2 / 0 / 30**；新函数最大 `_stage_debate` 6/2/23，均在预算内。
- 用例：新增 `tests/test_debate_stages.py` 6 例（合并输出解析与降级切分、checkpoint 跳过分析师与
  工具事件发布、风控失败抬升复核、综合失败兜底报告、单轮复苏全流程、两轮辩论反驳者注入与
  unsupported 抬升）；既有 `test_committee.py`、`test_engine.py`、`test_next_api.py` 共 41 例通过；
  ruff 全绿。
- 问题与修复：
  1. 单测里 `CommitteeTranscript(context={...})` 需 `CommitteeContext` 对象（带 `context_id`）→
     改用 `build_context(...)` 构造。
  2. 合并输出降级切分断言长度写错（`text[600:1200]` 对 1100 字符夹具为 500 个 b）→ 修正期望。

## S1-T12 热点：`engine/react.py run` → 状态机拆 handler（方案 §10.1，§2.2-G2）

- 变更：新增 `_TurnState` 承载 task/stream/run/messages/usage/tool_stats/charts 与
  `text_answer/last_text/last_context_tokens`；`run` 拆为 `_planning_step`（状态迁移 +
  `fit_context` 压缩/超预算终态）、`_call_model`（`RecoverableLLMError` → llm_unavailable、
  其他异常 → llm_error）、`_record_usage`、`_handle_ask`（挂起/超时/点选回填）、
  `_act_and_observe`（ACTING→工具派发→OBSERVING）、`_answer`（SYNTHESIZING→唯一 done）；
  `self._last_report` 移入 `__init__` 初始化（每次 run 仍重置）。所有事件、状态迁移、
  done payload 与 finally 中的 self_critique 落库逻辑保持原样。
- 度量：`run` 168 行 → **14 / 4 / 75**（进入 ≤20/≤4/≤120 预算）；`_dispatch_tools` 15/1/99、
  嵌套 `run_one` 12/2/74 均在预算内。
- 用例：新增 `tests/test_react_handlers.py` 7 例（规划迁移与消息替换、超预算终态、
  模型两类异常与正常返回、usage 累计、ask 挂起超时/点选/非挂起、工具派发与观察回填、
  answer 唯一 done 去重）；既有 `test_engine.py`、`test_api_orchestration.py`、
  `test_api_agent_errors.py` 共 36 例通过；ruff 全绿。
- 问题与修复：
  1. 单测直接调 handler 时 `_finish` 访问未初始化的 `_last_report` → 在 `__init__` 初始化。
  2. 工具观察消息经 `compact_result` 压缩后不含 symbol 字段 → 断言改为检查压缩后的 price
     与 tool_call_id。

## S1-T13 热点：`memory/daily_review.py run` → 同手法拆分（方案 §2.2-G2，§10.1）

- 变更：新增 `_ReviewRunState`（day/current/now_text/owner/rerun/scheduled/requested +
  跳过集合/首次尝试计数/持久化错误）；`DailyReviewService.run` 拆为 `_skipped_report`、
  `_resolve_analyzer`、`_analyze_symbol`（心跳 task 创建/取消与异常归一）、
  `_persist_symbol_result`（续期/落库/释放认领）、`_process_symbol`、`_collect_results`、
  `_report_status`、`_build_report`、`_finalize_report`（投递/状态回写/本地输出）。
  同文件超预算的 `ResearchDailyAnalyzer.__call__`（22/4/91）拆为 `_market_dimension`、
  `_fundamental_dimension`、`_news_dimension`、`_summary_parts`。
- 度量：`DailyReviewService.run` 26/3/181 → **6/1/36**；分析器 `__call__` 22/4/91 拆解后
  文件内最大函数 `_deliver` 16/2/102，全部进入预算。
- 用例：既有 `tests/test_daily_review.py` 22 例未改动全部通过；新增
  `tests/test_daily_review_split.py` 3 例（报告状态边界、跳过报告结构、摘要拼接含降级维度）；
  ruff 全绿。
- 问题与修复：替换主流程时新增的 `_ReviewRunState` 首次漏写 `@dataclass` 装饰器导致 ruff
  F401 → 补上装饰器。

## S1-T15 复杂度预算棘轮（方案 §10.2）

- 变更：新增 `scripts/verify_complexity_budget.py`（预算 复杂度 ≤20 / 嵌套 ≤4 / 跨度 ≤120；
  `build_baseline` / `check_metrics` / `update_baseline` / `main`），首次以 `--init` 生成
  `docs/optimization/complexity_baseline.json`，登记当前 29 个存量超预算函数（wire_agent、
  wire_core、wire_data、validate_code、audit_report、build_evidence 等）且只允许缩小；
  `--update` 仅在检查通过后把回到预算内的函数移除或写入更小值，存在新增/上升时拒绝。
  CI 后端作业新增「复杂度预算棘轮」步骤；README 补充两提交对比与 PR 描述写法。
- 用例：新增 `tests/test_verify_complexity_budget.py` 9 例（预算常量、预算内通过、
  三维度超预算均需基线、基线上升/跨度上升失败、缩小通过、update 仅收缩并拒绝违规、
  CLI init/check/update 往返、仓库当前度量满足已提交基线）。
- 结果：`python scripts/verify_complexity_budget.py` 通过（29 个存量函数，只缩不涨）；
  ruff 全绿。
- 问题与修复：
  1. 直接 `python scripts/verify_complexity_budget.py` 运行时 `scripts` 包不可导入 →
     脚本启动时把仓库根目录加入 `sys.path`。
  2. ruff B007 循环变量未使用 → 改为遍历基线 key 并用字典索引取值。

## S2-T01～S2-T05 MCP 可信数据面（方案 §4.2，§4.3）

- 变更：`backend/mcp/adapter.py`
  - S2-T01：9 个工具 `annotations: {readOnlyHint: true, openWorldHint: false}`（预留 `OPEN_WORLD_TOOLS`
    触网集合）；描述逐字附协议文本 `PROTOCOL_TEXT`；返回体统一附 `not_investment_advice: true`、
    `as_of`；反射测试锁定 `READONLY_TOOLS` 之外不可调用。
  - S2-T02：返回体统一 `provenance: {provider, dataset_sha, snapshot_id, as_of, grade, cached, status}`；
    缺数据填 `not_available`，超时 `status=timeout`，清单类工具显式标 `not_available` 不编造快照号。
  - S2-T03：新增只读 `report_get` / `report_verify` / `decisions_get`（含参数模型、报告免责声明
    `DISCLAIMER` 与 README 同源、结算决策脱敏只读）。
  - S2-T04：`asyncio.Semaphore(2)` 触网闸门，等待超时直接返回 `timeout` 且不重试（`_call_gated`）。
  - S2-T05：`backend/db.py` 新增 `mcp_calls` 表；每次 `call` 记录工具/耗时/是否触网/成功与状态；
    `scripts/backup.py` 的 counts 与 DB 快照包含 `mcp_calls`；`scripts/mcp_server.py` 启动
    `assert_no_llm_or_secrets()` 断言未加载 LLM/搜索/密钥模块（前后各一次）。
- 用例：新增 `tests/test_mcp_adapter.py` 8 例（注解/协议/九工具、反射拒绝写与交易、六工具合规字段与
  provenance、timeout 语义、报告读写与决策、并发第 3 个超时且不重试、审计行与备份导出、零密钥启动断言）。
- 结果：8 例通过；既有能力矩阵/路由/备份相关用例通过；ruff 全绿。
- 问题与修复：
  1. `catalog_search` 等工具返回体本身无 `ok` 字段，审计判定改用 `ok` 默认 True + provenance.status；
  2. e2e 初版断言 catalog_search 含 `ok` 失败 → 改为校验 items/total 与 provenance.status。

## S2-T06 「连接 AI 客户端」连接页（方案 §4.2，§13）

- 变更：新增 `backend/mcp/connection.py`（`stdio_client_config` / `connection_payload`，路径指向
  `scripts/mcp_server.py`，`env` 为空、明确 `contains_secrets: false`，含桌面版下载链接）；
  `backend/api/core.py` 新增 `GET /api/mcp/connection`（路由金样 65→66 条，有意新增）；
  `frontend/src/views/SettingsView.vue` 新增「连接 AI 客户端」卡片：桌面壳（`window.pywebview` 或
  `?desktop=1`）展示并复制 stdio 配置，Web/安卓显示「本端无 MCP」+ 下载桌面版；`sse.ts` 增
  `api.mcpConnection()`；`desktop/main.py` 以 `?desktop=1` 标记桌面壳。
- 用例：新增 `tests/test_mcp_connection.py` 2 例（配置路径与入口契约且无密钥、接口与前端三分支静态断言）；
  `npm run build` 通过。
- 问题与修复：无。

## S2-T07 MCP stdio 外部客户端端到端走查（方案 §15-S2）

- 变更：新增 `tests/test_mcp_stdio_e2e.py`，以子进程拉起 `scripts/mcp_server.py --db <tmp>`，
  一次性发送 initialize / initialized / tools/list / catalog_search / report_get / report_verify /
  shutdown，断言握手、9 工具注解与协议文本、查数据来源字段、读报告免责声明与引用、哈希校验命中、
  `mcp_calls` 审计三行落库，全程零密钥。
- 结果：e2e 通过；S2 全部任务完成。

## S3-T01～T05 Lessons 生命周期与策略不可变版本（方案 §12，§6）

- 变更：
  - S3-T01/T02：新增 `backend/memory/lessons.py`（`LessonsStore`）：`record` 要求证据非空且
    整数证据必须是已结算 decision（空/未结算/空字符串均拒绝），录入即 `pending`；
    `read(symbol, scenario)` 仅返回 `validated`；`validate` 需 ≥3 独立样本、≥2 标的、≥2 月份且
    方向一致率 ≥0.6（阈值可传参/eval 标定），不足保持 pending，达标 validated，否则 rejected；
    `retire` 置 `retired` 且不可复活；`stats` 给出命中率供诚实指标同看；`db.py` 同步建表。
  - S3-T03：`DecisionStore.mark_settled` 与 `settle_pending` 把反思登记为 pending lesson；
    `attribution.history_block` 只注入 `LessonsStore.read` 的 validated 条目（默认不注 legacy/单样本），
    `reflections.history_block` 列表渲染不再带单样本 reflection；更新两处既有用例为 validated 教训契约。
  - S3-T04：新增 `backend/quant/policy.py`（`strategy_policies` 表、`publish_policy` 不可变、
    `PolicyImmutableError`、`policy_version_for`）；回测结果附 `policy_version`；委托 `OrderRequest`
    与 orders 表持久化 `policy_version`，`submit_paper_order` 结果回传版本号。
  - S3-T05：`/api/memory/attribution_stats` 增加 `null_count`、`null_rate`、`null_rate_curve`、
    `lessons` 命中率与 `thresholds` 标定入口。
- 用例：新增 `tests/test_lessons.py` 5 例、`tests/test_policy_version.py` 3 例；既有归因/记忆/API/策略/
  委托用例回归通过；ruff 全绿。
- 问题与修复：历史用例断言单样本归因/反思直注 prompt 与新契约冲突 → 改为构造 validated lesson 后断言；
  `orders` 旧库补列迁移加入 `_COLUMN_MIGRATIONS`。

## S3-T06 诊断包导出 + Issue 模板（方案 §12.3）

- 变更：新增 `backend/ops/diagnostics.py`（仅版本、平台元数据、能力矩阵、最近失败作业元数据
  （不含 summary/error 正文）、LLM 成本统计、MCP 调用计数；明确红acted 说明）；
  `backend/api/core.py` 新增 `GET /api/diagnostics`（路由金样 66→67）；SettingsView 增加
  「导出脱敏诊断包」按钮（Blob 下载），`sse.ts` 增 `api.diagnostics()`；新增
  `.github/ISSUE_TEMPLATE/bug_report.yml` 引导附诊断包并确认脱敏。
- 用例：新增 `tests/test_diagnostics.py`：断言版本/能力/失败作业/成本字段齐全，对话正文与
  `sk-` 密钥样式文本不出现，前端入口与 Issue 模板静态断言；ruff 全绿。
- 问题与修复：`agent_runs` 表无 `error` 列，初版查询报错 → 仅取元数据列并避免 summary 泄漏。

## S4-T01～T15 SessionStore + 作业模型 + 冷启动/性能（方案 §5，§6，§7）

- 变更：
  - S4-T01/T02：新增 `backend/memory/research_sessions.py`（`research_sessions` 表；`append`/`save_checkpoint`
    400ms 防抖、`flush()` 同步落盘、`load_last_session` 按 session_id/问题哈希读回步骤与检查点）；
    `ReActEngine` 接入可选 `research_store`：每轮结束存检查点，重启后从 `next_round` 续跑，
    非自然结束标 `interrupted`，并在 `finally` 落状态。
  - S4-T03/T04：新增 `backend/reports/drafts.py`（`report_drafts` 表 + revision 递增 + `expected_revision`
    冲突抛 409 且不覆盖），reports 路由新增 `GET/PUT /api/report-drafts/{id}`（路由金样有意增加）；
    `DataView.vue` 草稿读写改走后端 API（400ms 防抖、版本冲突 toast 并刷新）。
  - S4-T05/T06：新增 `backend/engine/research_jobs.py`（`ResearchJobManager`、事件序列
    round/thought/tool/budget/done、thought 统一 `mask_text` 脱敏、`Ledger` 记录开始/结束成本并
    `verify()` 通过）；agent 路由新增 `POST /api/researchjobs`、`GET /api/researchjobs/{id}/events`、
    `DELETE /api/researchjobs/{id}`；`RunBudget.cancel()` 取消令牌在下一轮规划生效；
    SettingsView 新增「研究作业」面板（`ResearchJobPanel.vue`）实时进度与取消。
  - S4-T07/T08/T09：`backend/ops/startup.py` 定义 §5.3 五阶段文案与 `compute_ready`；`/api/health` 增加
    `stage`、`ready.{demo,analysis,agent}`、`startup_stages`；AppShell 冷启动覆盖层显示阶段进度并 1s 轮询；
    `docs/bench/startup.md` 记录本机实测口径与 Android 未实测诚实差距。
  - S4-T10/T13/T14/T11/T12/T15：`/api/health` 增加 RSS（psapi/getrusage，采集失败 `not_available`）
    与 `llm_pool`；`LLMGateway` 连接池并发上限 2（`pool_stats()`）；ReAct 证据预算（连续 2 轮无新增
    证据提前终止 stop_reason=no_new_evidence，输出 rounds/empty_rate）、`on_round` 回调；
    `DatasetService.profile` / `AnalysisService.run` 按 `(snapshot_sha, params)` 缓存（命中计数、版本变化失效）；
    `scripts/bench_startup.py` 与 `bench.yml` 增加冷启动/内存基准并可产出 JSON。
- 用例：`tests/test_s4_backend.py` 10 例 + `tests/test_s4_ui_bench.py` 2 例；全量回归通过；ruff 全绿。
- 问题与修复：
  1. `RunBudget` 为 frozen 数据类，取消令牌改经 `object.__setattr__` 置位；否则 `cancel()` 抛
     `FrozenInstanceError` 被回调吞掉，取消不生效。
  2. 证据预算初版只认 `evidence_id/result_hash`，压缩器会丢弃这些字段导致正常多轮工具被误判空转 →
     增加「工具参数 + 压缩观察内容」摘要作为证据指纹，重复同参调用才算空转。
  3. 复杂度棘轮暴露新增函数超预算：抽出 `_restore_research_session`/`_after_tool_round`/
     `_augment_attribution_result`/`_match_report_*`/`_attach_health_runtime`/`register_*_routes` 等，
     并裁剪 `wire_*` 行数回到基线内。
  4. 路由新增导致 `tests/test_api_wiring.py` 端点清单、`tests/test_backup.py` counts 需同步更新（有意变更）。

## S5-T01～T12 CI 路径/标签 + 评测协议 + 五场景 + 注入防线 + 实盘双保险 + UI/体积/北极星（方案 §6，§8，§9，§10.3，§13–§15）

- 变更：
  - S5-T01/T02：`ci.yml` 增 `changes` 路径过滤（backend/frontend/mobile/desktop/docs_only），
    ruff 去 `--exit-zero` 且范围补 `tests desktop`，`pyproject.toml` 移除失效 `UP038` 并去重 `SIM108`；
    新增 `android-build`/`windows-installer` 作业由 PR `run-ci` 标签门控，`bench.yml` 同样标签门控；
    新增 `CONTRIBUTING.md` 与 README 写明新提交需重打标签。
  - S5-T03/T04：`eval/metrics.py` 增 `PROTOCOL_VERSION`、`deterministic_metrics`、`citation_coverage`、
    `null_rate`、`source_weight_sensitivity`；`eval/results/meta.json` 带 `protocol_version`，
    `validate_eval_results.py` 缺版本号即失败；新增宿主脚本 `scripts/host_llm_rubric.py`（`--dry-run`，不进 CI）。
  - S5-T05/T06：新增 `backend/scenarios.py` 五种 `ScenarioProfile` 与合规模板词汇门禁；
    `scripts/verify_scenarios.py` 五场景金样全部通过。
  - S5-T07：新增 `backend/security/untrusted.py`（untrusted_ingest 标记/分隔符/引用不等于指令）；
    prompts（SYSTEM/分析师/多空/风控/综合）加入安全纪律；MCP `_compliant` 返回体统一带
    `untrusted_ingest`；红队用例验证注入文本不产生被要求结论。
  - S5-T08：新增 `backend/security/live_guard.py`（二次确认口令 + HMAC 配置签名）；AppContext 启动时
    实盘缺任一条件保持关闭并记录原因；新增 `POST /api/live/enable` 双保险校验；前端设置页实盘卡片与
    二次确认；MCP 只读反射仍不含实盘工具。
  - S5-T09/T10：ChatView 回答元信息补「本轮/工具/花费/引用」；AuditView 增加 G1–G5 失败常驻
    `blocked-banner`（已阻断 + 失败项）；theme/AppShell 增「高对比（WCAG AA）+ 简化导航」；
    新增 `scripts/verify_ui_iron_law.py`（图标操作必须名称/用途 + 对比度校验）。
  - S5-T11/T12：`verify_apk.py` 增 `mobile/apk-size-budget.json` 体积预算检查（超预算禁止分发）；
    新增 `scripts/north_star_report.py` 汇总七项北极星指标（无法采集显式「未采集」不填 0）。
- 用例：新增 `tests/test_s5_backend.py` 8 例；全量 pytest 通过；ruff 全绿；前端 `npm run build` 通过。
- 问题与修复：
  1. `wire_trading` 缺少 `Body` 导入导致 `NameError` → 补 `from fastapi import Body`。
  2. `eval.metrics.null_rate` 初版把无 `value` 键的非 UNKNOWN 归因误算 null → 明确仅在标记 null/UNKNOWN/
     unattributed 时计数。
  3. UI 铁律门禁初版把 `{{ label }}` 插值按钮误判为无文本 → 保留插值并识别 `<slot>`；既有两个
     组件通过，门禁零违规。
  4. CI 新增路由/端点清单与基线变化导致既有 wiring/backup 用例失败 → 按有意变更更新断言。
