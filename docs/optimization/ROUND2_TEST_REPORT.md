# 第二轮深度优化全量测试报告（ROUND2_TEST_REPORT.md）

> 权威基线：`eb2ae77`；最终 HEAD：`08d88729d7848c40dafb9367662d16c89eea77f1`；生成时间 epoch：1798046007。
> 外部合并披露：`main=5620b03116c28d41f4de56253575eca389e7c8fc`（外部 PR #6/#7 阶段性合并），`main..HEAD` 增量 1 个提交；本轮 38 个原子任务对应 `eb2ae77..HEAD` 共 38 个合规提交（含本最终提交），无重复、无 push。

## 1. 全量测试结果（无抽样）

- 全量用例：**2006 条**（passed=2005，failed=0，skipped=1），通过率 99.9501%。
- 全量 JUnit XML：`docs/reports/round2-junit.xml`；逐用例 CSV：`docs/reports/round2-test-cases.csv`（2006 行，与 XML 一一对应）。
- backend 总覆盖率：**85.783639%**（S0 基线 83.123145%，棘轮只升不降）；首屏 gzip：**143632 B**（预算 307200 B）。

## 2. 模块门禁与覆盖率轨迹

| 模块测试记录 | 状态 | 用例数 | 失败 | 覆盖率 % | 首屏 gzip B |
|---|---|---|---|---|---|
| docs/reports/round2-s1-tests.json | passed | 1537 | 0 | 83.305439 | 116904 |
| docs/reports/round2-s2-tests.json | passed | 1585 | 0 | 83.511777 | 116904 |
| docs/reports/round2-s3-tests.json | passed | 1646 | 0 | 84.322552 | 123029 |
| docs/reports/round2-s4-tests.json | passed | 1738 | 0 | 84.633581 | 125645 |
| docs/reports/round2-s5-tests.json | passed | 1791 | 0 | 85.03937 | 126837 |
| docs/reports/round2-s6-tests.json | passed | 1863 | 0 | 85.444967 | 130620 |
| docs/reports/round2-s7-tests.json | passed | 1902 | 0 | 85.517501 | 134737 |
| docs/reports/round2-s8-tests.json | passed | 1951 | 0 | 85.783639 | 143632 |

## 3. 统一基准环境性能实测

- 环境：Windows-11-10.0.26300-SP0 / Python 3.12.10 / CPU 32 核；串行 warmup 2 轮后 15 轮。
- bench_core P95<2000ms 硬线：**True**；report_compose P95 **625.57 ms**（≤800ms 参考目标，基线 646.91 ms）。
- bench_startup 冷启动：**222.31 ms**（s2≤8s / s4≤30s 目标）；显式数值标准 9 项全通过：True。
- 五项核心 P95 与 main 基线对照：

| 指标 | 本轮 P95(ms) | main 基线 P95(ms) | 差值(ms) |
|---|---|---|---|
| catalog_search | 11.42 | 10.56 | 0.86 |
| dataset_profile | 40.44 | 45.1 | -4.66 |
| sql_query | 17.09 | 19.9 | -2.81 |
| analysis_group | 0.19 | 0.21 | -0.02 |
| report_compose | 625.57 | 742.15 | -116.58 |

## 4. 兼容性、构建打包与 SHA256

- 兼容性七项全通过：{'python_3_12_windows': True, 'static_gates': True, 'frontend_build': True, 'node_demo_smoke': True, 'uvicorn_smoke': True, 'git_archive': True, 'fresh_desktop_and_installer': True}；前端 gzip 143632 B；Node 演示后端与 FastAPI uvicorn 启动冒烟均通过且端口释放。
- 本轮新构建 PyInstaller `finagent.exe`：32730256 B，SHA256 `d674b1071a2c0d9d703cd23e7a170efd09c496a265f3c92955b56d877719cec0`。
- 本轮新构建 Inno Setup `OhEcoFinAgent-Setup-1.1.6.exe`：105440214 B，SHA256 `7c6b0734fa6655330b97acb998641ccf198f0f13e59e102670b47f6622862a27`（本轮新构建 = True）。
- git archive 源码包 SHA256：`724fe7a903b54df31f4700dd2c89c55cb0b13a3f0de420d2175c74cd6d5e61ff`；离线部署 bundle：`C:\Users\18948\WorkBuddy\2026-12-23-14-28-36\oh-ecofin-round2.bundle`（1235515 B，SHA256 `0b50cf53d1d65ea038213d555ec916f7051186cd2f65fff23f2cca78876c29c1`）。

## 5. 五场景、五红线与异常路径

- 全链路 e2e **11 条全过**；五场景：classroom, research, offline, low_end, compliance；五条红线：5 条全断言；异常/边界路径：7 条。
- 红线清单：G2_EVIDENCE 语义与 `value_num=None` 不变、实盘 `execution.live_enabled=False` 双保险、MCP 只读 10 工具与 `OPEN_WORLD_TOOLS` 空、DEMO 零密钥且真实回测不伪造、报告仅认 `confirmed` 抽取值且阻断报告禁止导出。

## 6. 未执行外部项与原因（诚实标注）

| 项目 | 状态 | 原因 |
|---|---|---|
| Docker 镜像构建 | 已实现未执行 | Docker 守护进程不可用（npipe:////./pipe/dockerDesktopLinuxEngine 无法连接） |
| Android Gradle debug APK 构建 | 已实现未执行 | What went wrong:
BUG! exception in phase 'semantic analysis' in source unit '_BuildScript_' Unsupported class file major version 69
> Unsupported class file major version 69

* Try:
> Run with --stacktrace option to get the stack trace.
> Run with --info or --debug option to get more log output.
> R |
| 真实 LLM 模型请求延迟与 token 成本基准 | 已实现未执行 | needs your API key；离线统一基准不含真实外部模型调用 |
| 外部参照库运行性能对比 | 已实现未执行 | 桌面研究已执行，未安装运行参照项目故无跨项目耗时数字 |

## 7. 交付物索引

- 变更说明：`docs/optimization/ROUND2_CHANGELOG.md`（覆盖 git diff 全部变更文件 100%）。
- 全用例结果：`docs/reports/round2-junit.xml` 与 `docs/reports/round2-test-cases.csv`。
- 模块记录与证据：`docs/reports/round2-s0..s14-tests.json`、`round2-e2e-results.json`、`round2-performance.json`、`round2-compat.json`、`round2-packaging.json`、`round2-s8-browser.json`、`eval/results/package/RESULTS.md`。
- 正式用户变更说明：`CHANGELOG.md`（未发布段每项四要素齐全）。
