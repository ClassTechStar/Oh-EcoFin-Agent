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

（按任务追加：用例清单 / 执行结果 / 问题与修复。）
