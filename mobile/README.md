# 移动壳（Capacitor + Chaquopy 内嵌 Python 后端 → APK）

一份前端三端可达：移动 APK 复用 `frontend/` 构建产物做响应式适配。
**v1.1.0 起 APK 完全独立运行**：内嵌 CPython 3.12（Chaquopy 17.2.0）+ FastAPI 后端，
启动即在本机 `127.0.0.1:8765` 提供服务，无需电脑端配对；配对保留为可选降级路径。
**v1.1.5 起支持应用内自更新**（GitHub Release 检查 → APK 下载校验 → 系统安装器），见下文「应用内自更新」。

## 一键构建（Windows 主路径，本机已验证）

```powershell
# 前置：Node 20+ / JDK 21（~/.jdks/jdk-21）/ Android SDK / .venv Python 3.12（Chaquopy buildPython）
#   FINAGENT_BUILD_PYTHON 可覆盖 buildPython 路径
powershell -File mobile\build_android.ps1 -Debug     # debug 包（免签名）
powershell -File mobile\build_android.ps1            # release 签名包（缺签名配置即失败，不回退 debug 签名）
# 产物：mobile/android/app/build/outputs/apk/{debug,release}/app-*.apk
#       release 另经 scripts/verify_apk.py 校验（签名指纹 / 版本号 / 权限 / 最低系统）后
#       复制为 release\OhEcoFin-Agent-<版本>.apk（不入库）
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
# 5) Gradle 打包（release 同时跑规则层单测 AppUpdateRulesTest 作为发版闸门）
cd mobile\android && JAVA_HOME=<jdk21> .\gradlew assembleRelease testReleaseUnitTest -PfinagentRequireReleaseSigning=true
# 6) 发版校验 + 复制到 release\
.venv\Scripts\python.exe scripts\verify_apk.py mobile\android\app\build\outputs\apk\release\app-release.apk
```

## 内嵌后端架构（v1.1.0）

| 组件 | 说明 |
|---|---|
| Chaquopy 17.2.0 | APK 内嵌 CPython 3.12（arm64-v8a / x86_64），pip 清单见 `app/build.gradle` |
| `backend/android_backend_entry.py` | Chaquopy 入口：读 `finagent.data` 系统属性 → 环境变量组 → uvicorn(127.0.0.1:8765)；数据目录显式重定向应用私有目录 |
| `MainActivity.java` | 异步线程启动后端（`get()` 取引用 + 工作线程 `call()`，主线程零阻塞）；失败不崩 App；注册 `AppUpdate` 插件 |
| `backend/android_compat.py` | pydantic v2→v1 纯 Python 兼容层（Android 无 pydantic-core/Rust 构建）：metaclass 拦截 `model_config`、v2 方法补丁、field_validator info 签名自适应 |
| `backend/android_duck.py` | DuckDB→SQLite 语义桥：quantile_cont/corr/median/strftime/date_trunc/TRY_CAST/GROUP BY 序号展开/超时中断 |
| `backend/backend_duck.py` | 门面：import 时按平台固化 duckdb（桌面）/ SQLite 桥（Android） |
| 依赖裁剪 | pydantic 1.10.19 / openai 1.35.10（无 jiter）/ httpx 0.27.2（<0.28 兼容 proxies）/ pandas 2.1.3 / pyyaml 6.0.3（Chaquopy prebuilt 仓库为准） |
| 功能裁剪 | 强制 DEMO 卡带、沙箱关闭、backtest/walk_forward/factor_analysis/portfolio_optimize/get_alpha_signals 下架、scipy 缺失时 ab_test 降级 |

冷启动：Python 解压 + pandas 导入约 10~40 秒（v1.1.5 模拟器实测约 4~6 秒就绪），前端 AppShell health 轮询
（10 次 × 5.5 秒）覆盖等待窗口，超时才弹「连接后端」配对对话框。

## 签名（v1.1.5 起更换密钥，务必备份）

> **v1.1.3 及更早版本使用的旧密钥库已遗失**（指纹 `e7c891fd…fd6b12`）。自 v1.1.5 起使用新密钥，
> 签名不一致意味着 **1.1.3 及更早版本无法覆盖升级，必须先卸载再安装**（系统报
> `INSTALL_FAILED_UPDATE_INCOMPATIBLE`）；卸载会清除应用私有数据（会话、数据集、报告）。

- 密钥库与口令放在**仓库外**的持久目录 `~/.oh-ecofin-signing/`（`oh-ecofin-release.keystore` +
  `signing.properties`，PKCS12，别名 `oh-ecofin`，RSA 2048，有效期 36500 天）——**请立即离线备份**；
- `app/build.gradle` 依次查找签名配置：环境变量 `FINAGENT_SIGNING_PROPERTIES` →
  `~/.oh-ecofin-signing/signing.properties` → 仓库内 `mobile/signing/signing.properties`（不入库）；
- release 构建带 `-PfinagentRequireReleaseSigning=true`（`build_android.ps1` 默认）时，找不到签名配置**直接失败**，
  不再静默回退 debug 签名；
- 证书指纹固化在 `mobile/release-signing.json`（SHA-256 `0e2cde58…8b76f`，自 1.1.5 起），
  `scripts/verify_apk.py` 在每次发版构建后比对，不一致即判定「禁止分发」。

## 应用内自更新（v1.1.5）

- **更新源**：默认 GitHub Release（`api.github.com/repos/ClassTechStar/Oh-EcoFin-Agent/releases/latest`）；
  设置页「版本与更新」可填 GitHub API 同构镜像地址（须 https；仅本机/模拟器回环地址允许 http，用于联调）；
- **流程**：启动后静默检查 → 有新版本时顶栏下方横幅 + 设置页「立即更新」→ 原生插件下载 APK 到缓存目录
  → 校验 SHA-256（更新源提供 digest 时强制）与大小、核对包名 → 首次会跳转系统设置授予
  「安装未知应用」（Android 8+ 硬性要求，返回后自动续装）→ 系统安装器请求确认（同签名才允许覆盖安装）；
- **代码**：`AppUpdateRules.java`（纯规则层：版本比较 / 主机白名单 / 命名约定，与桌面端
  `backend/ops/updater.py` 同口径，JUnit 用例 `AppUpdateRulesTest`）+ `AppUpdatePlugin.java`
  （网络、文件、系统交互）+ 前端 `frontend/src/update.ts` / `components/UpdatePanel.vue`；
- **安全边界**：下载地址与每一跳重定向都必须落在 GitHub 主机（或自定义镜像主机）且为 https；
  包名不一致的安装包直接放弃；系统强制同签名覆盖安装。安装确认与「安装未知应用」授权是系统要求，无法绕过。

## 关键配置（已在工程内生效）

| 项 | 值 |
|---|---|
| applicationId | `club.oh.ecofin.agent` |
| 应用名 | 哦经金智能体（桌面图标 / 最近任务 / 系统设置一致；`activity` 标签同取 `@string/app_name`） |
| versionCode / versionName | 10006 / 1.1.5 |
| minSdk / targetSdk | 26（Android 8.0）/ 36 |
| 权限 | `INTERNET`（内嵌后端与联网）+ `REQUEST_INSTALL_PACKAGES`（应用内自更新；安装仍需用户在系统设置授权） |
| 明文 HTTP | base-config 放行（内嵌后端 localhost 与可选局域网配对均依赖；生产形态请改白名单制） |
| 启动图标/启动屏 | 自定义"金"字形（mipmap 全密度 + 自适应图标 + 横竖屏启动屏） |
| 系统栏安全区 | targetSdk 36 在 Android 15+ 被强制 edge-to-edge：Capacitor 8 注入 `--safe-area-inset-*`，`AppShell.vue` 的顶栏/底栏据此留白；状态栏图标颜色随应用主题（`theme.ts` → SystemBars.setStyle） |

## 可选：配对桌面端（降级路径）

后端线程启动失败（或用户清数据后）会走配对模式：

1. 桌面端以局域网模式启动：`FINAGENT_APP__LAN_MODE=true` 且监听 `0.0.0.0`；
2. APK「连接后端」对话框（或顶栏「未连接」徽章）填 `http://<LAN-IP>:8765`，写入 localStorage 后即连接桌面后端；
3. `frontend/index.html` 的内联脚本：Capacitor 原生环境且无 `backend_url` 时自动指向内嵌后端 `127.0.0.1:8765`，手动配对过的地址优先。

## 验证（E2E 冒烟口径）

```bash
.venv\Scripts\python.exe scripts\verify_apk.py release\OhEcoFin-Agent-<版本>.apk   # 签名/版本/权限/最低系统
adb install -r release\OhEcoFin-Agent-<版本>.apk
adb forward tcp:18765 tcp:8765
curl http://127.0.0.1:18765/api/health   # 断言 "platform":"android"、"version":"<版本>"
```

应用内更新联调：本机起一个 GitHub 同构的测试更新源（`releases/latest` 返回更高版本、资产指向用同一密钥
签名的测试 APK），模拟器内经 `http://10.0.2.2:<端口>` 访问，在设置页填入该地址后「检查更新」→「立即更新」。

真机验证清单（v1.1.0 已全通过）：health `platform=android`、WebView 前端渲染、
设置页填 Key 加密落库（`encrypted_stored=true`）、上传数据集（SQLite 桥）、
group 聚合分析数值精确 + ECharts 图表。v1.1.5 新增项见 `release/RELEASE_NOTES.md` 的验证记录。
