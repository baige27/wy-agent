#!/usr/bin/env bash
# 无影子电脑 poller 安装脚本（Linux / Ubuntu）
# 用法: bash install.sh [task_topic] [result_topic]
set -u
TASK_TOPIC="${1:-wyq-q7f2m9x1}"
RES_TOPIC="${2:-wyq-r3kd8m2z}"
WY="$HOME/.wy"
mkdir -p "$WY/work"

echo "== env =="
python3 -V 2>&1 | head -1
echo "hermes: $(command -v hermes || echo none)"
echo "crontab: $(command -v crontab || echo none)"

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

cat > "$WY/poller.py" <<'PYEOF'
#!/usr/bin/env python3
# 无影子电脑 poller —— 零依赖，只吃标准库
import json, os, subprocess, sys, time, urllib.request

TASK_TOPIC = os.environ.get("WY_TASK_TOPIC", "wyq-q7f2m9x1")
RES_TOPIC = os.environ.get("WY_RES_TOPIC", "wyq-r3kd8m2z")
BASE = "https://ntfy.sh"
STATE = os.path.expanduser("~/.wy/state.json")
LOG = os.path.expanduser("~/.wy/poller.log")

def log(m):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), m)
    print(line, flush=True)
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass

def http(url, data=None, timeout=30):
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def publish(text, title=""):
    req = urllib.request.Request(BASE + "/" + RES_TOPIC, data=text.encode("utf-8"), method="POST")
    if title:
        req.add_header("Title", title)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status

def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {"since": None}

def save_state(s):
    json.dump(s, open(STATE, "w"))

def run_task(prompt):
    hermes = subprocess.run(["bash", "-lc", "command -v hermes"], capture_output=True, text=True).stdout.strip()
    if prompt.startswith("!"):
        cmd = prompt[1:]
        p = subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=1800)
        return "$ " + cmd + "\n\n" + (p.stdout or "") + ("\n[stderr]\n" + p.stderr if p.stderr else "") + "\n[rc=%d]" % p.returncode
    if hermes:
        p = subprocess.run([hermes, "chat", "-Q", "--oneshot", "--max-turns", "40", "-q", prompt],
                           capture_output=True, text=True, timeout=1800)
        return (p.stdout or "") + ("\n[stderr]\n" + p.stderr if p.stderr else "") + "\n[rc=%d]" % p.returncode
    return "NO_AGENT: 这台机器上没有 hermes 命令，也没有用 ! 前缀指定 shell 命令"

def main():
    st = load_state()
    log("poller up | task=%s | res=%s" % (TASK_TOPIC, RES_TOPIC))
    publish("poller up on " + os.uname().nodename, "hb")
    while True:
        try:
            url = BASE + "/" + TASK_TOPIC + "/json?poll=1"
            if st.get("since"):
                url += "&since=" + str(st["since"])
            raw = http(url)
            for line in raw.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                if msg.get("event") != "message":
                    st["since"] = msg.get("id", st.get("since"))
                    continue
                st["since"] = msg.get("id", st.get("since"))
                try:
                    task = json.loads(msg.get("message", "{}"))
                except Exception:
                    save_state(st); continue
                tid = task.get("id") or msg.get("id")
                log("START " + str(tid))
                t0 = time.time()
                try:
                    out = run_task(task.get("prompt", ""))
                except Exception as e:
                    out = "EXCEPTION: %r" % (e,)
                body = json.dumps({"id": tid, "title": task.get("title", ""),
                                   "seconds": round(time.time() - t0), "output": out}, ensure_ascii=False)
                try:
                    publish(body, "done " + str(tid))
                except Exception as e:
                    log("publish failed %r" % (e,))
                log("DONE %s %.0fs" % (tid, time.time() - t0))
                save_state(st)
        except Exception as e:
            log("loop error %r" % (e,))
        save_state(st)
        time.sleep(15)

if __name__ == "__main__":
    main()
PYEOF

cat > "$WY/worker.sh" <<EOF
#!/usr/bin/env bash
export WY_TASK_TOPIC="$TASK_TOPIC"
export WY_RES_TOPIC="$RES_TOPIC"
exec python3 "$WY/poller.py"
EOF
chmod +x "$WY/worker.sh"

# 开机自启（crontab @reboot），先删旧的同名行再加
CRON_N=0
if command -v crontab >/dev/null 2>&1; then
  ( crontab -l 2>/dev/null | grep -v '\.wy/worker.sh' ; echo "@reboot $WY/worker.sh >> $WY/poller.log 2>&1" ) | crontab - && CRON_N=1
fi

command -v pkill >/dev/null 2>&1 && pkill -f "$WY/poller.py" 2>/dev/null
nohup "$WY/worker.sh" >> "$WY/poller.log" 2>&1 &
sleep 2

echo "== installed =="
PID=$(pgrep -f "$WY/poller.py" 2>/dev/null | head -1 || true)
echo "poller pid: ${PID:-none}"
echo "cron: $CRON_N 条"
tail -3 "$WY/poller.log" 2>/dev/null
echo "TOPICS task=$TASK_TOPIC res=$RES_TOPIC"
