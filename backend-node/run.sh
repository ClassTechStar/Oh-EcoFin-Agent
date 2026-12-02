#!/bin/sh
# 生产启动脚本（前台运行，消费 PORT 环境变量，默认 8000，绑定 0.0.0.0）
exec node server.js
