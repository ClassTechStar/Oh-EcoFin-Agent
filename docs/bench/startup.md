# 冷启动与内存实测（S4-T09 / S4-T15）

> 指标目标（方案 §5.3 / §7）：中端 Android S2 ≤ 8 s、S4 ≤ 30 s；Chaquopy 进程峰值 RSS < 300 MB；
> 进程被杀后重启 ≤ 10 s 回到上次会话（检查点）。

## 本机实测（Windows 开发机）

由 `python scripts/bench_startup.py --rounds 1 --out docs/bench/startup_local.json` 产出，原始数字见
`docs/bench/startup_local.json`（每次重跑覆盖）。本机后端 `create_app`（含目录种子 / DB / 路由装配）
冷启动在百毫秒量级；`/api/health` 返回 `stage`（S2/S3/S4）与 `ready.{demo,analysis,agent}`，
进程 RSS（psapi WorkingSet）由 `memory.rss_mb` 采样。

## Android 模拟器指标（S4-T09）

**未实测**：本开发环境无可用 Android 模拟器/构建链，不能编造数字。安卓壳按阶段上报进度与
`/api/health` 的 `stage/ready` 字段已就位；待在有模拟器的机器上执行：
- 记录 S2（DEMO 可进入）与 S4（智能投研就绪）耗时写入本文件；
- 记录 Chaquopy 进程峰值 RSS（目标 < 300 MB）；
- 记录进程被杀后重启通过 `ResearchSessionStore` 恢复上次会话的耗时（目标 ≤ 10 s）。

在补测前，安卓端指标一律标注「未采集」，不得以桌面数字替代。

## 重启恢复（检查点）

`ResearchSessionStore`（SQLite `research_sessions`）在每轮结束写入 checkpoint（防抖 400ms，
`flush()` 强制落盘）；进程中断后下次启动按 `session_id` / 问题哈希 `load_last_session` 读回检查点
从下一轮续跑，无法续跑时状态标为 `interrupted`。单测见 `tests/test_s4_backend.py`。
