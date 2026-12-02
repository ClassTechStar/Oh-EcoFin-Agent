# 移动壳（Capacitor + Chaquopy 内嵌 Python 后端 → APK）

一份前端三端可达：移动 APK 复用 `frontend/` 构建产物做响应式适配。
**v1.1.0 起 APK 完全独立运行**：内嵌 CPython 3.12（Chaquopy 17.2.0）+ FastAPI 后端，
启动即在本机 `127.0.0.1:8765` 提供服务，无需电脑端配对；配对保留为可选降级路径。

## 一键构建（Windows 主路径，本机已验证）

```powershell
# 前置：Node 20+ / JDK 21（~/.jdks/jdk-21）/ Android SDK / .venv Python 3.12（Chaquopy buildPython）
#   FINAGENT_BUILD_PYTHON 可覆盖 buildPython 路径
powershell -File mobile\build_android.ps1 -Debug     # debug 包（免签名）
powershell -File mobile\build_android.ps1            # release 签名包
# 产物：mobile/android/app/build/outputs/apk/{debug,release}/app-*.apk
```

脚本内部流程（等价手动步骤）：

```powershell
# 1) 前端构建
cd frontend && npm run build && cd ..
# 2) 前端产物同步到 Capacitor webDir
robocopy frontend\dist mobile\www /MIR
# 3) stage 后端/卡带/配置进 Chaquopy 源集（mobile/android/app/src/main/python/）
.venv\Scripts\python.exe mobile\stage_android.py
# 4) Capacitor 同步
cd mobile && npx cap sync android && cd ..
# 5) Gradle 打包
cd mobile\android && JAVA_HOME=<jdk21> .\gradlew assembleDebug / assembleRelease
```

## 内嵌后端架构（v1.1.0）

| 组件 | 说明 |
|---|---|
| Chaquopy 17.2.0 | APK 内嵌 CPython 3.12（arm64-v8a / x86_64），pip 清单见 `app/build.gradle` |
| `backend/android_backend_entry.py` | Chaquopy 入口：读 `finagent.data` 系统属性 → 环境变量组 → uvicorn(127.0.0.1:8765)；数据目录显式重定向应用私有目录 |
| `MainActivity.java` | 异步线程启动后端（`get()` 取引用 + 工作线程 `call()`，主线程零阻塞）；失败不崩 App |
| `backend/android_compat.py` | pydantic v2→v1 纯 Python 兼容层（Android 无 pydantic-core/Rust 构建）：metaclass 拦截 `model_config`、v2 方法补丁、field_validator info 签名自适应 |
| `backend/android_duck.py` | DuckDB→SQLite 语义桥：quantile_cont/corr/median/strftime/date_trunc/TRY_CAST/GROUP BY 序号展开/超时中断 |
| `backend/backend_duck.py` | 门面：import 时按平台固化 duckdb（桌面）/ SQLite 桥（Android） |
| 依赖裁剪 | pydantic 1.10.19 / openai 1.35.10（无 jiter）/ httpx 0.27.2（<0.28 兼容 proxies）/ pandas 2.1.3 / pyyaml 6.0.3（Chaquopy prebuilt 仓库为准） |
| 功能裁剪 | 强制 DEMO 卡带、沙箱关闭、backtest/walk_forward/factor_analysis/portfolio_optimize/get_alpha_signals 下架、scipy 缺失时 ab_test 降级 |

冷启动：Python 解压 + pandas 导入约 10~40 秒，前端 AppShell health 轮询（10 次 × 5.5 秒）
覆盖等待窗口，超时才弹「连接后端」配对对话框。

## 签名

- release 签名：`mobile/signing/oh-ecofin-release.keystore`（自签名 RSA 2048，有效期 10000 天）+
  `signing.properties`（凭据，**均不入库**）；
- `app/build.gradle` 检测到 `signing.properties` 时 release 自动签名，缺失时回退 debug 签名保证可构建；
- 产物：`android/app/build/outputs/apk/release/app-release.apk`（直接分发可安装）。

## 关键配置（已在工程内生效）

| 项 | 值 |
|---|---|
| applicationId | `club.oh.ecofin.agent` |
| 应用名 | 哦经金智能体 |
| versionCode / versionName | 10003 / 1.1.2 |
| minSdk / targetSdk | 26（Android 8.0）/ 36 |
| 权限 | 仅 `INTERNET`（最小化） |
| 明文 HTTP | base-config 放行（内嵌后端 localhost 与可选局域网配对均依赖；生产形态请改白名单制） |
| 启动图标/启动屏 | 自定义"金"字形（mipmap 全密度 + 自适应图标 + 横竖屏启动屏） |

## 可选：配对桌面端（降级路径）

后端线程启动失败（或用户清数据后）会走配对模式：

1. 桌面端以局域网模式启动：`FINAGENT_APP__LAN_MODE=true` 且监听 `0.0.0.0`；
2. APK「连接后端」对话框（或顶栏「未连接」徽章）填 `http://<LAN-IP>:8765`，写入 localStorage 后即连接桌面后端；
3. `frontend/index.html` 的内联脚本：Capacitor 原生环境且无 `backend_url` 时自动指向内嵌后端 `127.0.0.1:8765`，手动配对过的地址优先。

## 验证（E2E 冒烟口径）

```bash
adb install -r android/app/build/outputs/apk/release/app-release.apk
adb forward tcp:18765 tcp:8765
curl http://127.0.0.1:18765/api/health   # 断言 "platform":"android"
```

真机验证清单（v1.1.0 已全通过）：health `platform=android`、WebView 前端渲染、
设置页填 Key 加密落库（`encrypted_stored=true`）、上传数据集（SQLite 桥）、
group 聚合分析数值精确 + ECharts 图表。
