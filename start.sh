#!/bin/sh
# 主服务崩溃自动重启：退出后等 3 秒重新拉起，防止后台崩溃退出
while true; do
  python3 -u app.py
  echo "[start.sh] app.py 退出 code=$?，3秒后重启"
  sleep 3
done
