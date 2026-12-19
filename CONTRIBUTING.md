# 贡献与 CI 约定（深度优化 §10.3 / §15）

## 路径过滤与门禁

CI 先运行 `changes` 作业按路径分流：

| 改动路径 | 触发作业 |
|---|---|
| `backend/**`、`scripts/**`、`eval/**`、`tests/**` | 后端测试 + 全部门禁（ruff 硬门禁、能力矩阵、复杂度预算、许可证、未来函数、前视审计、消融校验、五场景、UI 铁律） |
| `frontend/**` | 前端构建 + 首屏 bundle < 300KB gzip 预算 |
| `mobile/**` | Android 构建（需 `run-ci` 标签） |
| `desktop/**`、`installer/**`、`release/**` | Windows 安装包构建（需 `run-ci` 标签） |
| 仅 `docs/**`、`*.md` | 只跑文档轻量 lint，不触发全量测试 |

`ruff` 是硬门禁（去掉 `--exit-zero`，范围为 `backend scripts eval tests desktop`），零告警零错误方可合并。

## `run-ci` 标签门控

PR 默认**不**触发 Android 构建、Windows 安装包构建与 `bench.yml`；由维护者确认后为 PR 打 `run-ci` 标签才批准。
**新提交需要重新确认/重打标签**（标签门控按当前 PR 标签评估，维护者应在每次新 push 后复核并重新打标签）。

## 提交规范

提交信息使用 `type(scope): 摘要`，行为变化正文写「背景 / 解决手段 / 收益」，并标注 `任务：<ID>（方案 §x）`；
`python scripts/verify_commit_message.py --range main..HEAD` 自检。PR 描述请附 `python scripts/code_metrics.py --compare main..HEAD` 摘要。

## 代码规范

- Python：`ruff check backend scripts eval tests desktop` 零告警；新增函数遵守复杂度 ≤20 / 嵌套 ≤4 / 跨度 ≤120，
  存量超预算函数登记在 `docs/optimization/complexity_baseline.json` 且只缩不涨（`python scripts/verify_complexity_budget.py`）。
- 前端：未引入 ESLint/Prettier（遵循方案不新增未要求依赖），以 `npm run build` + bundle 预算 + UI 铁律门禁为准。
- 安全：MCP 只读白名单、零密钥进程；实盘启用需设置页二次确认 + 配置文件签名；外部文本标 `untrusted_ingest`。
