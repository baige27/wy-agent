#!/usr/bin/env bash
# 无影子电脑 poller 安装脚本（Linux / Ubuntu，零依赖，不需要 curl）
# 用法:  bash install.sh <task_topic> <result_topic>
set -u
if [ "$#" -lt 2 ]; then
  echo "usage: bash install.sh <task_topic> <result_topic>"; exit 1
fi
TASK_TOPIC="$1"
RES_TOPIC="$2"
REPO="baige27/wy-agent"
WY="$HOME/.wy"
mkdir -p "$WY/work"

fetch() {  # fetch <repo path> <local path>
  python3 - "$1" "$2" <<'PY'
import base64, json, sys, time, urllib.request
src, dst = sys.argv[1], sys.argv[2]
url = "https://api.github.com/repos/baige27/wy-agent/contents/%s?ts=%d" % (src, time.time())
d = json.load(urllib.request.urlopen(url, timeout=30))
open(dst, "w").write(base64.b64decode(d["content"]).decode())
print("fetched %s -> %s" % (src, dst))
PY
}

echo "== env =="
python3 -V 2>&1 | head -1
echo "hermes: $(command -v hermes || echo none)"
echo "crontab: $(command -v crontab || echo none)"

echo "== fetch =="
fetch poller.py "$WY/poller.py" || { echo "fetch poller.py FAILED"; exit 1; }
fetch update.sh "$WY/update.sh" || echo "fetch update.sh skipped"

cat > "$WY/worker.sh" <<EOF
#!/usr/bin/env bash
export WY_TASK_TOPIC="$TASK_TOPIC"
export WY_RES_TOPIC="$RES_TOPIC"
exec python3 "$WY/poller.py"
EOF
chmod +x "$WY/worker.sh" "$WY/update.sh" 2>/dev/null

echo "== ntfy =="
WY_RES_TOPIC="$RES_TOPIC" python3 - <<'PY'
import os, urllib.request
t = os.environ["WY_RES_TOPIC"]
try:
    r = urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/" + t,
        data=b"install-probe"), timeout=10)
    print("ntfy publish=%d" % r.status)
except Exception as e:
    print("ntfy FAIL", repr(e)[:120])
PY

CRON_N=0
if command -v crontab >/dev/null 2>&1; then
  ( crontab -l 2>/dev/null | grep -v '\.wy/worker.sh' ; echo "@reboot $WY/worker.sh >> $WY/poller.log 2>&1" ) | crontab - && CRON_N=1
fi

command -v pkill >/dev/null 2>&1 && pkill -f 'wy/poller[.]py' 2>/dev/null
sleep 1
setsid nohup "$WY/worker.sh" >> "$WY/poller.log" 2>&1 < /dev/null &
sleep 3

echo "== installed =="
echo "poller pid: $(pgrep -af 'wy/poller[.]py' | head -2 | tr '\n' ' ')"
echo "cron: $CRON_N 条"
tail -3 "$WY/poller.log" 2>/dev/null
