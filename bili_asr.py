#!/usr/bin/env python3
"""云端批量转写器 —— 给 B站视频下音频 + faster-whisper 转写，落 txt。

用法: python3 bili_asr.py <outdir> <bvid> [bvid ...]
进度会推到 $WY_RES_TOPIC（同一个 id，看板上是一张会自己更新的卡）。
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

YT = os.path.expanduser("~/.local/bin/yt-dlp")
COOKIES = os.path.expanduser("~/.wy/bili_cookies.txt")
RES_TOPIC = os.environ.get("WY_RES_TOPIC", "")
RID = os.environ.get("WY_PROGRESS_ID", "progress")


def publish(obj):
    if not RES_TOPIC:
        return
    try:
        req = urllib.request.Request("https://ntfy.sh/" + RES_TOPIC,
                                     data=json.dumps(obj, ensure_ascii=False).encode("utf-8"), method="POST")
        req.add_header("Title", "progress")
        urllib.request.urlopen(req, timeout=15).read()
    except Exception:
        pass


def main():
    out = sys.argv[1]
    bvs = sys.argv[2:]
    os.makedirs(out, exist_ok=True)
    audio_dir = os.path.join(out, "_audio")
    os.makedirs(audio_dir, exist_ok=True)

    from faster_whisper import WhisperModel
    model = WhisperModel("base", device="cpu", compute_type="int8")

    ok = skip = fail = 0
    for i, bv in enumerate(bvs, 1):
        dst = os.path.join(out, bv + ".txt")
        if os.path.exists(dst) and os.path.getsize(dst) > 200:
            skip += 1
            publish({"id": RID, "title": "%s 进度 %d/%d" % (os.path.basename(out), i, len(bvs)),
                     "seconds": None, "output": "已存在，跳过 %s｜ok=%d skip=%d fail=%d" % (bv, ok, skip, fail)})
            continue
        t0 = time.time()
        subprocess.run([YT, "--cookies", COOKIES, "-f", "bestaudio", "--no-playlist",
                        "-o", os.path.join(audio_dir, bv + ".%(ext)s"),
                        "https://www.bilibili.com/video/" + bv],
                       capture_output=True, text=True, timeout=900)
        got = [f for f in os.listdir(audio_dir) if f.startswith(bv + ".")]
        if not got:
            fail += 1
            publish({"id": RID, "title": "%s 进度 %d/%d" % (os.path.basename(out), i, len(bvs)),
                     "seconds": None, "output": "下载失败 %s｜ok=%d skip=%d fail=%d" % (bv, ok, skip, fail)})
            continue
        audio = os.path.join(audio_dir, got[0])
        text = ""
        try:
            segs, info = model.transcribe(audio, language="zh", vad_filter=True, beam_size=1)
            text = "".join(s.text for s in segs).strip()
            if len(text) < 30:
                segs, info = model.transcribe(audio, language="zh", vad_filter=False, beam_size=1)
                text = "".join(s.text for s in segs).strip()
        except Exception as e:
            text = ""
            publish({"id": RID, "title": "%s 进度 %d/%d" % (os.path.basename(out), i, len(bvs)),
                     "seconds": None, "output": "转写异常 %s: %r" % (bv, e)})
        open(dst, "w", encoding="utf-8").write(text)
        os.remove(audio)
        if len(text) >= 30:
            ok += 1
        else:
            fail += 1
        publish({"id": RID, "title": "%s 进度 %d/%d" % (os.path.basename(out), i, len(bvs)),
                 "seconds": int(time.time() - t0),
                 "output": "%s 完成 %d 字 %.0fs｜ok=%d skip=%d fail=%d" % (bv, len(text), time.time() - t0, ok, skip, fail)})
    print("ALL DONE ok=%d skip=%d fail=%d -> %s" % (ok, skip, fail, out))


if __name__ == "__main__":
    main()
