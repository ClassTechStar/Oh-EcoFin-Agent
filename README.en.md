# Oh EcoFin Agent — English Navigation (Six Sections)

> **Teaching demonstration only: all outputs are NOT investment advice, and no licensed investment-advisory service is provided.**
> **Live trading is OFF by default** (`execution.live_enabled=False`); the repository is for classroom teaching, never for real-money orders.
> Version baseline: **v1.1.6** (`backend/version.py::APP_VERSION` is the single version source). Round-2 optimization is developed on this baseline; installer links still point to the released v1.1.6 until a new Release is published.
> Three ends, one frontend: Windows desktop (`pywebview`), Android (`Capacitor + Chaquopy`, standalone APK), and browser.

Six-part navigation (matching the Chinese [README](README.md)):
[1 Quick Start](#1-quick-start) · [2 Workflow](#2-workflow) · [3 Configuration](#3-configuration) ·
[4 Data](#4-data) · [5 Red Lines](#5-red-lines) · [6 Troubleshooting](#6-troubleshooting)

## 1. Quick Start

| Platform | Entry | Notes |
|---|---|---|
| Windows 10/11 (x64) | Released `OhEcoFinAgent-Setup-1.1.6.exe` | Installs WebView2 runtime; configure API keys in Settings on first launch |
| Android 8.0+ | Released `OhEcoFin-Agent-1.1.6.apk` | Embedded Python backend starts on launch (first cold start ~10–40s); works without a PC |
| Browser / source | `python -m venv .venv`, `pip install -r requirements.txt`, `cd frontend && npm run build`, then start FastAPI | See [README](README.md) source run and [AGENTS](AGENTS.md) for isolated test gates |

Without API keys the app runs in `DEMO_MODE` using frozen cassettes and deterministic synthetic demo data. Demo data is explicitly labeled and never presented as real-time market data or a real backtest.

## 2. Workflow

`Configure keys → Prepare data (DEMO / CSV / catalog) → Research chat (ReAct + tools + debate) → Analysis modules → Report export → Trust audit`

- **Deterministic core**: LLM only decides which deterministic tool to call and explains results; business figures are computed by deterministic code with dataset `sha256`, `result_hash`, and `chart spec_hash`.
- **Report & audit**: HTML / Word / Excel / PPTX exports; G1–G5 evidence gates plus independent return-promise and compliance rating-term checks; unverified numbers block the report.
- **Second-round modules**: suitability & capacity guardrails, purged CV / DSR, optimizer family selection, evidence ledger & three retrieval modes, ACP traces, 158-style Alpha158 factors, IC decay & data health, qrun YAML workflow, 100-item de-identified sentiment benchmark, weekly demo card, three-tier data-source degradation, backtest four charts, and five-step advisor tutorial.

## 3. Configuration

Five provider presets are generated directly from `backend/engine/presets.py` (see the Cloud LLM Providers table in [README](README.md)); keys are stored encrypted (AES-256) or in Windows Credential Manager, never in `config_json`, logs, or exports. `OPENAI_BASE_URL` / provider presets can be switched in Settings; no key requirement for offline teaching scenarios (`classroom`, `offline`, `low_end`, `research`, `compliance`).

## 4. Data

- **Data foundation**: instrument catalog, immutable Parquet/JSON snapshots, DuckDB read-only SQL with SQL Guard, and document ingestion (PDF text layer first; optional OCR off by default).
- **Degradation chain**: online sources (AKShare / Eastmoney / Tonghuashun) → latest immutable snapshot → DEMO simulation; each tier exposes `available`, `hit`, `reason`, `as_of`, and `checked_at` in the Data view.
- **Honest boundary**: without real database/snapshot files, only DEMO can run; real backtests are never faked. Open-source base-model references in README are informational only and are **NOT integrated or benchmarked** here.

## 5. Red Lines

1. **Not licensed advice**: teaching demonstration only; no suitability conclusion for real funds.
2. **Suitability & capacity**: R1–R5 risk tiers, willingness vs. capacity guardrails, industry concentration, return-promise scanning, and `needs_human_review`.
3. **Evidence ledger**: G1–G5 gates; report extraction blocks accept only `confirmed` ledger items; every number traces to a dataset hash.
4. **Live trading dual-switch**: `execution.live_enabled=False` by default; cannot be bypassed by scenarios, hooks, or external MCP.
5. **MCP read-only**: exactly 10 built-in read-only tools, `OPEN_WORLD_TOOLS` empty, external MCP supervisor empty by default with untrusted descriptions.

## 6. Troubleshooting

- **Missing key**: check Settings → model bindings and the health checklist (`GET /api/health`, `scripts/health.py --hermetic --expect-red key.primary`); no-key mode still supports deterministic baselines and DEMO.
- **Port conflict / cold start**: desktop shell waits for local backend readiness and auto-refreshes; see [README](README.md) troubleshooting section for details.
- **Diagnostics / security**: export a redacted diagnostics package in Settings; report vulnerabilities privately per [SECURITY](SECURITY.md).
- **Developer gates**: see [AGENTS](AGENTS.md) for the command table, complexity ratchet, isolated pytest shards, and "must re-run after data change" matrix.
