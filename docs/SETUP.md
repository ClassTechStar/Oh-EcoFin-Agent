# SETUP.md — 安装、运行与门禁（第二轮 §14）

> 详细命令表与「改数据必跑」矩阵见 [AGENTS](../AGENTS.md)；使用场景见 [USE_CASES](USE_CASES.md)。

## 1. 三端安装

| 端 | 方式 | 说明 |
|---|---|---|
| Windows 安装包 | 下载已发布 `OhEcoFinAgent-Setup-1.1.6.exe` | 自动装 WebView2；密钥在设置页填写 |
| Android APK | 下载已发布 `OhEcoFin-Agent-1.1.6.apk` | 内嵌 Python 后端，独立运行无需电脑；`low_end` 场景降载 |
| 源码 / 浏览器 | 见下方 §2 | 适合开发与答辩现场 |

## 2. 源码五分钟复现

```bash
python -m venv .venv
.venv\Scripts\activate                 # Windows
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
.venv\Scripts\python.exe -m uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8765
```

打开 `http://127.0.0.1:8765/`。无密钥自动进入 DEMO 模式。

## 3. 配置密钥与预设

1. 设置页选择云厂商预设（`backend/engine/presets.py` 中共 5 家：智谱/DeepSeek/Qwen/Moonshot/自定义）。
2. 密钥取自环境变量 `FINAGENT_GLM_KEY` 等 → Windows 凭据管理器 → `.env`（复制 `.env.example`）→ 设置页 AES-256-GCM 加密库。
3. 自检：`python scripts/health.py --hermetic --expect-red key.primary`；无密钥故 `key.primary` 预期红。

## 4. 常用开发命令（均零密钥零成本）

```bash
.venv\Scripts\python.exe -m ruff check backend scripts eval tests desktop
.venv\Scripts\python.exe scripts/verify_complexity_budget.py
.venv\Scripts\python.exe scripts/check_licenses.py
.venv\Scripts\python.exe scripts/verify_scenarios.py
.venv\Scripts\python.exe scripts/verify_ui_iron_law.py
.venv\Scripts\python.exe scripts/sync_llms_docs.py --check
.venv\Scripts\python.exe scripts/sync_api_docs.py --check
.venv\Scripts\python.exe scripts/verify_docs_links.py
.venv\Scripts\python.exe tools/prose_gate.py
.venv\Scripts\python.exe scripts/verify_doc_examples.py
```

全量 pytest 请使用 [AGENTS](../AGENTS.md) 中的 12 分片隔离门禁（单进程全量会触发宿主批量删除守卫）。

## 5. 离线基准与演示脚本

| 命令 | 产出 |
|---|---|
| `python scripts/run_sentiment_benchmark.py --offline` | `eval/results/sentiment_benchmark.json`（词典 `executed=true`、模型 `executed=false`） |
| `python scripts/retrieval_eval.py --check` | 20 题 × 3 模式检索评测复核 |
| `python scripts/eval_skills.py --check` | 30 条技能金样 v1/v2 对照复核 |
| `python scripts/qrun.py --config workflow.yaml --out <临时目录>` | train/trade/test 三目录与 `qrun_result.json` |
| `python scripts/check_data_health.py --synthetic-clean` | 干净数据绿灯演示（坏数据 `--synthetic-bad` 红灯且退出码 2） |
| `python scripts/update_market_snapshot.py --daily-status --json` | 本地不可变快照每日时效字段 |

## 6. 已知边界

- 真实 LLM 评测、真实消融 A–E 组与 Tushare/同花顺真实联网在无 Key 环境**未执行**，结果均如实标 `executed=false`。
- Android 真机、Windows 10 实机与 Docker/Gradle 构建受环境限制，以 `docs/reports/round2-performance.json` 与 `docs/reports/round2-compat.json` 实测为准（S15 生成）。
