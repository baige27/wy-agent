#!/usr/bin/env python3
"""无影子电脑 poller —— 零依赖，只吃标准库。

任务通道: ntfy 主题 WY_TASK_TOPIC（主脑 POST JSON）
结果通道: ntfy 主题 WY_RES_TOPIC
任务格式: {"id":"...","title":"...","prompt":"..."}
  prompt 以 "!" 开头 = 直接当 shell 命令跑
  否则              = 交给本机 hermes CLI 跑
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

TASK_TOPIC = os.environ.get("WY_TASK_TOPIC", "")
RES_TOPIC = os.environ.get("WY_RES_TOPIC", "")
BASE = "https://ntfy.sh"
STATE = os.path.expanduser("~/.wy/state.json")
LOG = os.path.expanduser("~/.wy/poller.log")
VERSION = "2"

if not TASK_TOPIC or not RES_TOPIC:
    print("ERROR: WY_TASK_TOPIC / WY_RES_TOPIC not set (see ~/.wy/worker.sh)")
    raise SystemExit(2)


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
    req = urllib.request.Request(BASE + "/" + RES_TOPIC,
                                 data=text.encode("utf-8"), method="POST")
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
    try:
        json.dump(s, open(STATE, "w"))
    except Exception:
        pass


def find_hermes():
    for c in (os.path.expanduser("~/.local/bin/hermes"), "/usr/local/bin/hermes",
              "/usr/bin/hermes"):
        if os.path.exists(c):
            return c
    return subprocess.run(["bash", "-lc", "command -v hermes"], capture_output=True,
                          text=True).stdout.strip()


def run_shell(cmd):
    p = subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=1800)
    out = (p.stdout or "") + ("\n[stderr]\n" + p.stderr if p.stderr else "")
    return out + "\n[rc=%d]" % p.returncode


def run_agent(prompt):
    hermes = find_hermes()
    if not hermes:
        return "NO_AGENT: 这台机器上没有 hermes 命令；用 ! 前缀可以直接跑 shell"
    base = [hermes, "chat", "-Q"]
    p = subprocess.run(base + ["-q", prompt], capture_output=True, text=True, timeout=1800)
    if p.returncode != 0 and "unrecognized arguments" in (p.stderr or ""):
        p = subprocess.run(base + ["--oneshot", "-q", prompt], capture_output=True,
                           text=True, timeout=1800)
    out = (p.stdout or "") + ("\n[stderr]\n" + p.stderr if p.stderr else "")
    return out + "\n[rc=%d]" % p.returncode


def main():
    st = load_state()
    log("poller v%s up | task=%s | res=%s" % (VERSION, TASK_TOPIC, RES_TOPIC))
    try:
        publish("poller v%s up on %s" % (VERSION, os.uname().nodename), "hb")
    except Exception as e:
        log("hb failed %r" % (e,))
    while True:
        try:
            url = BASE + "/" + TASK_TOPIC + "/json?poll=1"
            if st.get("since"):
                url += "&since=" + str(st["since"])
            for line in http(url).splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                st["since"] = msg.get("id", st.get("since"))
                if msg.get("event") != "message":
                    save_state(st)
                    continue
                try:
                    task = json.loads(msg.get("message", "{}"))
                except Exception:
                    save_state(st)
                    continue
                tid = task.get("id") or msg.get("id")
                log("START " + str(tid))
                t0 = time.time()
                prompt = task.get("prompt", "")
                try:
                    out = run_shell(prompt[1:]) if prompt.startswith("!") else run_agent(prompt)
                except Exception as e:
                    out = "EXCEPTION: %r" % (e,)
                body = json.dumps({"id": tid, "title": task.get("title", ""),
                                   "seconds": round(time.time() - t0), "output": out},
                                  ensure_ascii=False)
                for _ in range(3):
                    try:
                        publish(body, "done " + str(tid))
                        break
                    except Exception as e:
                        log("publish retry %r" % (e,))
                        time.sleep(3)
                log("DONE %s %.0fs" % (tid, time.time() - t0))
                save_state(st)
        except Exception as e:
            log("loop error %r" % (e,))
        save_state(st)
        time.sleep(15)


if __name__ == "__main__":
    main()
