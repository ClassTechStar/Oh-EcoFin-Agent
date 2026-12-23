# PROJECTS.md — 研究与投顾子项目映射（第二轮 §14）

> 借鉴 ms-agent `projects/` 独立子项目组织思路；本项目不新增独立顶层子项目目录，而是在现有模块内以清晰职责边界映射，避免目录结构随意扩张。

| 逻辑子项目 | 对应代码位置 | 产出 / 入口 | 当前状态 |
|---|---|---|---|
| 投研对话与多空辩论 | `backend/engine/react.py`、`backend/engine/debate.py`、`backend/engine/rule_baseline.py`、`backend/trace.py` | `/api/chat`、`/api/chat/stream`、`GET /api/traces/{trace_id}` | 已实现已执行（Mock LLM 回归 + 无密钥规则基线） |
| 投顾适配与优化器族 | `backend/quant/capacity.py`、`backend/quant/optimizer_modes.py`、`backend/quant/optimizer_selection.py`、`backend/quant/strategy_recommend.py`、`backend/quant/compliance.py` | `/api/advisor/strategy-recommend`、`/api/advisor/signals`、`/api/advisor/portfolio` | 已实现已执行（R1–R5 两策略、8 种 mode、本地模拟信号） |
| 量化研究工作流 | `backend/quant/alpha158.py`、`backend/quant/research_metrics.py`、`backend/quant/data_health.py`、`backend/quant/workflow.py`、`backend/quant/backtest_charts.py` | `scripts/qrun.py`、`scripts/check_data_health.py`、`POST /api/advisor/backtest-four-charts` | 已实现已执行（5 万行 CSV 实测约 509.85 ms） |
| 证据账本与可信审计 | `backend/extraction/items.py`、`backend/reports/`、`backend/audit/`、`backend/memory/retrieval.py` | `POST /api/reports`、`GET /api/reports/{id}/export/{fmt}`、G1–G5 | 已实现已执行（HTML/DOCX/XLSX/PPTX 四格式） |
| 金融 NLP 与数据面 | `backend/analysis/sentiment.py`、`backend/analysis/weekly_demo.py`、`backend/data/degradation.py`、`backend/mcp/supervisor.py` | `eval/sentiment_samples.json`、`POST /api/analysis/weekly-demo`、`GET /api/data/source-degradation` | 词典基线已执行；模型打分 `executed=false`（needs your API key） |
| 技能演化与协作治理 | `skills/ohecofin/`、`scripts/eval_skills.py`、`scripts/manage_skill.py`、`AGENTS.md`、`llms.txt` | 30 金样对照、diff 审阅与回滚、双工作流 CI | 已实现已执行（v1 未自动合并候选） |
| 只读研究产物 | `paper/`（manifest.json 固定 SHA256） | `paper/ROUND2_CALIBRATION.md`、`paper/ROUND2_ABLATION.md` | 只读，不随库改动编辑 |

## 边界

- FinRL 的 DRL 训练、FinGPT 的 LoRA 微调、Riskfolio 的整数约束族、quantlab 的 RD-Agent 自动研发均**不纳入课堂主线**（方案 §3 不学清单）。
- 社区 MCP 工具清单见 README；外部服务非内置能力，接入需自行核验只读属性、密钥与许可。
