#!/usr/bin/env bash
# 重启 poller（不重新下载代码时用）
set -u
WY="$HOME/.wy"
command -v pkill >/dev/null 2>&1 && pkill -f 'wy/poller[.]py' 2>/dev/null
sleep 1
setsid nohup "$WY/worker.sh" >> "$WY/poller.log" 2>&1 < /dev/null &
sleep 3
echo "pids: $(pgrep -af 'wy/poller[.]py' | tr '\n' ' ')"
tail -3 "$WY/poller.log" 2>/dev/null
