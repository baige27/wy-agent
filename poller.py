#!/usr/bin/env python3
"""无影子电脑 poller v3 —— 零依赖。

任务通道: ntfy 主题 WY_TASK_TOPIC（主脑 POST JSON）
结果通道: ntfy 主题 WY_RES_TOPIC
任务格式: {"id":"...","title":"...","prompt":"..."}
  prompt 以 "!" 开头 = 直接当 shell 命令跑
  否则              = 交给本机 hermes CLI 跑

v3 变更（针对实际踩到的坑）:
  * state 记住 topic：换频道时自动丢弃旧的 since（v2 就卡在这，老 id 在新频道里查不到 → 永远空）
  * 按任务 id 去重（不再只靠 ntfy 消息 id）
  * 子进程 start_new_session + 超时 killpg：apt 那种孙进程占管道也不会再卡死 poller
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

TASK_TOPIC = os.environ.get("WY_TASK_TOPIC", "")
RES_TOPIC = os.environ.get("WY_RES_TOPIC", "")
BASE = "https://ntfy.sh"
STATE = os.path.expanduser("~/.wy/state.json")
LOG = os.path.expanduser("~/.wy/poller.log")
VERSION = "3"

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
        s = json.load(open(STATE))
    except Exception:
        s = {}
    if s.get("topic") != TASK_TOPIC:      # 换了频道 → 旧 since 作废
        s = {}
    s.setdefault("topic", TASK_TOPIC)
    s.setdefault("since", None)
    s.setdefault("done", [])
    return s


def save_state(s):
    s["done"] = s.get("done", [])[-200:]
    try:
        json.dump(s, open(STATE, "w"))
    except Exception:
        pass


def run_cmd(args, timeout=1800):
    """跑子进程：独立会话 + 超时 killpg（连孙进程一起杀）。"""
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except Exception:
            pass
        out, err = p.communicate()
        err = (err or "") + "\n[TIMEOUT %ds → killpg]" % timeout
    out = out or ""
    err = err or ""
    return out + ("\n[stderr]\n" + err if err.strip() else ""), p.returncode


def find_hermes():
    for c in (os.path.expanduser("~/.local/bin/hermes"), "/usr/local/bin/hermes",
              "/usr/bin/hermes"):
        if os.path.exists(c):
            return c
    try:
        return subprocess.run(["bash", "-lc", "command -v hermes"], capture_output=True,
                              text=True).stdout.strip()
    except Exception:
        return ""


def run_task(prompt):
    if prompt.startswith("!"):
        out, rc = run_cmd(["bash", "-lc", prompt[1:]])
        return out + "\n[rc=%s]" % rc
    hermes = find_hermes()
    if not hermes:
        return "NO_AGENT: 这台机器没有 hermes 命令；用 ! 前缀可以直接跑 shell"
    out, rc = run_cmd([hermes, "chat", "-Q", "-q", prompt])
    if rc != 0 and "unrecognized arguments" in out:
        out, rc = run_cmd([hermes, "chat", "-Q", "--oneshot", "-q", prompt])
    return out + "\n[rc=%s]" % rc


def main():
    st = load_state()
    log("poller v%s up | task=%s | since=%s" % (VERSION, TASK_TOPIC[:6] + "…", st.get("since")))
    try:
        publish("poller v%s up on %s | done=%d" % (VERSION, os.uname().nodename, len(st["done"])), "hb")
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
                tid = str(task.get("id") or msg.get("id"))
                if tid in st["done"]:
                    save_state(st)
                    continue
                log("START " + tid)
                t0 = time.time()
                try:
                    out = run_task(task.get("prompt", ""))
                except Exception as e:
                    out = "EXCEPTION: %r" % (e,)
                body = json.dumps({"id": tid, "title": task.get("title", ""),
                                   "seconds": round(time.time() - t0), "output": out},
                                  ensure_ascii=False)
                for _ in range(3):
                    try:
                        publish(body, "done " + tid)
                        break
                    except Exception as e:
                        log("publish retry %r" % (e,))
                        time.sleep(3)
                st["done"].append(tid)
                log("DONE %s %.0fs" % (tid, time.time() - t0))
                save_state(st)
        except Exception as e:
            log("loop error %r" % (e,))
        save_state(st)
        time.sleep(15)


if __name__ == "__main__":
    main()
