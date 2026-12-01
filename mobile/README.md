# 移动壳（Capacitor → APK）

一份前端三端可达：移动 APK 复用 `frontend/` 构建产物做响应式适配。
工程已实体化（Capacitor 8.6.3 + Android 平台），本目录即完整可构建工程。

## 一键构建（本机已验证）

```bash
# 前置：Node 20+ / JDK 21（Gradle 8.14 运行时）/ Android SDK（platforms;android-36, build-tools）
# 1) 构建前端 + 同步 + 打包
bash mobile/build_apk.sh            # debug 包
bash mobile/build_apk.sh --release  # 签名 release 包
```

手动流程等价于：

```bash
cd frontend && npm ci && npm run build && cd ..
rm -rf mobile/www && cp -r frontend/dist mobile/www
cd mobile && npx cap sync android
cd android && JAVA_HOME=<jdk21> ./gradlew assembleRelease
```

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
| versionCode / versionName | 40100 / 4.1.0 |
| minSdk / targetSdk | 26（Android 8.0）/ 36 |
| 权限 | 仅 `INTERNET`（最小化） |
| 明文 HTTP | base-config 放行（现场任意局域网 IP 可连后端；生产形态请改白名单制） |
| 启动图标/启动屏 | 自定义"金"字形（mipmap 全密度 + 自适应图标 + 横竖屏启动屏） |

## 首屏配置后端地址（扫码配对）

桌面端「连接手机」按钮生成二维码：`http://<LAN-IP>:8765/?t=<token>`。
移动壳启动时若检测不到本地后端，弹出扫码页 → 把地址写入 localStorage 后加载。

## 降级预案（预先与助教对齐口径）

若打包受阻（SDK/签名环境问题），移动端演示退化为：
**手机浏览器扫码直连局域网地址**——演示形态不变（同一前端三端可达的移动形态）。
