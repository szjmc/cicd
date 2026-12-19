#!/usr/bin/env bash
set -Eeuo pipefail
# 演示项目的基础检查。替换成真实项目的单元测试，例如 npm ci && npm test。
test -s demo/index.html
test -s demo/default.conf
echo '演示项目基础检查通过；接入业务项目时必须替换此测试。'
