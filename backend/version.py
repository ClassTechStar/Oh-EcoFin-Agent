"""应用版本号（Python 侧唯一来源）。

发版时与下列触点保持一致（tests/test_release_version.py 守护）：
- installer/windows/oh-ecofin-agent.iss 的 MyAppVersion
- mobile/android/app/build.gradle 的 versionName（versionCode 每版 +1）
- backend-node/package.json 与 lib/util.js 的 VERSION
"""

from __future__ import annotations

APP_VERSION = "1.1.6"
