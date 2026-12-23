# API 清单（公开 API 钉子）

> 本文件由 `scripts/sync_api_docs.py` 从 `tests/golden/routes.json` 自动生成，请勿手工编辑。
> 与 `README.md` 摘要表逐格一致；新增/改名路由须先更新路由金样、`tests/test_api_wiring.py::DOMAINS` 再运行同步脚本。
> 所有接口仅用于课程教学演示；`/api/diagnostics`、`/api/settings/keys` 等本地配置/诊断接口受回环与访问控制保护，不对外网开放明文密钥。

<!-- public-api-summary:start -->
### 公开 API 摘要（由 `scripts/sync_api_docs.py` 从 `tests/golden/routes.json` 生成，共 106 条）

| 方法 | 路径 | Handler | 域 |
|---|---|---|---|
| POST | `/api/advisor/assess` | `advisor_assess` | advisor |
| POST | `/api/advisor/backtest-four-charts` | `advisor_backtest_four_charts` | advisor |
| POST | `/api/advisor/goal` | `advisor_goal` | advisor |
| POST | `/api/advisor/portfolio` | `advisor_portfolio` | advisor |
| POST | `/api/advisor/portfolio/report` | `advisor_portfolio_report` | advisor |
| GET | `/api/advisor/profile` | `advisor_saved_profile` | advisor |
| GET | `/api/advisor/signals` | `strategy_signal_history` | advisor |
| POST | `/api/advisor/signals/generate` | `signal_generate` | advisor |
| POST | `/api/advisor/signals/{signal_id}/read` | `strategy_signal_mark_read` | advisor |
| POST | `/api/advisor/statement` | `advisor_statement` | advisor |
| POST | `/api/advisor/strategy-backtest` | `strategy_backtest` | advisor |
| POST | `/api/advisor/strategy-recommend` | `strategy_recommend` | advisor |
| GET | `/api/analysis/modules` | `analysis_modules` | analysis |
| POST | `/api/analysis/run` | `analysis_run` | analysis |
| POST | `/api/analysis/weekly-demo` | `weekly_demo_card` | analysis |
| GET | `/api/audit/reports` | `audit_reports` | audit |
| GET | `/api/audit/reports/{report_id}` | `audit_report_detail` | audit |
| GET | `/api/capabilities` | `capabilities` | capabilities |
| POST | `/api/catalog/import` | `catalog_import` | catalog |
| GET | `/api/catalog/instruments/{instrument_id}` | `catalog_instrument` | catalog |
| GET | `/api/catalog/search` | `catalog_search` | catalog |
| GET | `/api/catalog/stats` | `catalog_stats` | catalog |
| POST | `/api/chat` | `chat` | chat |
| POST | `/api/chat/resume` | `resume` | chat |
| POST | `/api/chat/step` | `chat_step` | chat |
| GET | `/api/chat/stream` | `chat_stream` | chat |
| GET | `/api/cost/preview` | `cost_preview` | cost |
| GET | `/api/cost/summary` | `cost_summary` | cost |
| GET | `/api/data/source-degradation` | `data_source_degradation` | data |
| GET | `/api/datasets` | `dataset_list` | datasets |
| POST | `/api/datasets` | `dataset_upload` | datasets |
| GET | `/api/datasets/{dataset_id}` | `dataset_detail` | datasets |
| GET | `/api/datasets/{dataset_id}/profile` | `dataset_profile` | datasets |
| GET | `/api/datasets/{dataset_id}/versions` | `dataset_versions` | datasets |
| GET | `/api/debate/{run_id}` | `debate_detail` | debate |
| POST | `/api/debate/{run_id}/resume` | `debate_resume` | debate |
| GET | `/api/decisions/calendar` | `decisions_calendar` | decisions |
| GET | `/api/decisions/{symbol}` | `decision_history` | decisions |
| GET | `/api/diagnostics` | `diagnostics` | diagnostics |
| GET | `/api/documents` | `document_list` | documents |
| POST | `/api/documents` | `document_upload` | documents |
| POST | `/api/documents/text` | `document_paste` | documents |
| GET | `/api/documents/{doc_id}` | `document_detail` | documents |
| GET | `/api/documents/{doc_id}/pages` | `document_pages` | documents |
| DELETE | `/api/extraction/candidates/{point_id}` | `delete_candidate` | extraction |
| PATCH | `/api/extraction/candidates/{point_id}` | `edit_candidate` | extraction |
| POST | `/api/extraction/candidates/{point_id}/reextract` | `reextract_candidate` | extraction |
| GET | `/api/extraction/limits` | `extraction_limits` | extraction |
| POST | `/api/extraction/{doc_id}/approve` | `approve` | extraction |
| GET | `/api/extraction/{doc_id}/candidates` | `list_candidates` | extraction |
| POST | `/api/extraction/{doc_id}/extract` | `extract` | extraction |
| POST | `/api/feedback` | `submit_feedback` | feedback |
| GET | `/api/feedback/summary` | `feedback_summary` | feedback |
| GET | `/api/health` | `health` | health |
| GET | `/api/health/checks` | `health_checks` | health |
| POST | `/api/live/enable` | `live_enable` | live |
| POST | `/api/live/probe` | `live_probe` | live |
| GET | `/api/live/status` | `live_status` | live |
| GET | `/api/llm/bindings` | `llm_bindings` | llm |
| GET | `/api/llm/config` | `llm_config` | llm |
| PUT | `/api/llm/config` | `save_llm_config` | llm |
| GET | `/api/llm/presets` | `llm_presets` | llm |
| POST | `/api/llm/test` | `llm_test` | llm |
| GET | `/api/mcp/connection` | `mcp_connection` | mcp |
| GET | `/api/mcp/supervisor` | `mcp_supervisor_status` | mcp |
| GET | `/api/memory/attribution_stats` | `memory_attribution_stats` | memory |
| GET | `/api/paper/account` | `paper_account` | paper |
| GET | `/api/paper/orders` | `paper_orders` | paper |
| POST | `/api/paper/orders` | `paper_order` | paper |
| GET | `/api/paper/quote/{symbol}` | `paper_quote` | paper |
| GET | `/api/paper/risk-events` | `paper_risk_events` | paper |
| POST | `/api/paper/roll-day` | `paper_roll_day` | paper |
| POST | `/api/query` | `run_query` | query |
| POST | `/api/query/assist` | `query_assist` | query |
| GET | `/api/query/audit` | `query_audit` | query |
| GET | `/api/query/tables` | `query_tables` | query |
| GET | `/api/report-drafts/{draft_id}` | `get_report_draft` | report-drafts |
| PUT | `/api/report-drafts/{draft_id}` | `save_report_draft` | report-drafts |
| GET | `/api/reports` | `list_reports` | reports |
| POST | `/api/reports` | `compose_report` | reports |
| GET | `/api/reports/{report_id}` | `get_report` | reports |
| GET | `/api/reports/{report_id}/export/{fmt}` | `export_report` | reports |
| POST | `/api/reports/{report_id}/rerun` | `rerun_report` | reports |
| POST | `/api/researchjobs` | `create_research_job` | researchjobs |
| DELETE | `/api/researchjobs/{job_id}` | `cancel_research_job` | researchjobs |
| GET | `/api/researchjobs/{job_id}/events` | `research_job_events` | researchjobs |
| GET | `/api/risk-questions` | `risk_questions` | risk-questions |
| GET | `/api/runs` | `list_runs` | runs |
| GET | `/api/runs/{run_id}` | `get_run` | runs |
| POST | `/api/sandbox/run` | `sandbox_run` | sandbox |
| GET | `/api/sandbox/runs` | `sandbox_runs` | sandbox |
| GET | `/api/sandbox/runs/{run_id}` | `sandbox_run_detail` | sandbox |
| GET | `/api/sandbox/runs/{run_id}/files/{name}` | `sandbox_run_file` | sandbox |
| GET | `/api/sandbox/status` | `sandbox_status` | sandbox |
| GET | `/api/sessions` | `list_sessions` | sessions |
| POST | `/api/sessions` | `create_session` | sessions |
| GET | `/api/sessions/{sid}/messages` | `get_messages` | sessions |
| GET | `/api/settings/keys` | `secret_keys_status` | settings |
| POST | `/api/settings/keys` | `secret_keys_save` | settings |
| GET | `/api/signals/history` | `signal_history` | signals |
| GET | `/api/signals/{symbol}` | `signal_preview` | signals |
| GET | `/api/traces/{trace_id}` | `trace_export` | traces |
| POST | `/api/update/apply` | `update_apply` | update |
| GET | `/api/update/check` | `update_check` | update |
| POST | `/api/update/open` | `update_open` | update |
| GET | `/api/update/status` | `update_status` | update |
<!-- public-api-summary:end -->
