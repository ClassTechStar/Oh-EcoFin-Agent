#!/bin/sh
# Oh EcoFin Agent Node.js 演示版 — 远程构建脚本（POSIX sh，零 npm 依赖）
# 产物：dist/ 自包含运行时（server.js + lib + assets + web + run.sh）
set -eu

mkdir -p dist
cp server.js dist/server.js
cp package.json dist/package.json
cp -R lib dist/lib

if [ -d assets ]; then
  cp -R assets dist/assets
else
  mkdir -p dist/assets
fi

if [ -d web ]; then
  cp -R web dist/web
else
  mkdir -p dist/web
fi

cp run.sh dist/run.sh
chmod 755 dist/run.sh
echo "build ok: dist/ ready"
