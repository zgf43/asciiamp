"""Stands in for yt-dlp in the tests: same output, no internet.

What it does depends on the search text or link: "none", "offline", "slow",
"playlist", "live", "broken" (fails while downloading), anything else works.
"""

import json
import subprocess
import sys
import time
import wave
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
args = sys.argv[1:]
what = args[-1]
assert args[-2] == "--" and "--ignore-config" in args


def entry(video_id, title, **more):
    url = f"https://example.com/{video_id}"
    base = {"_type": "url", "id": video_id, "url": url, "title": title}
    return {**base, "channel": "Some Channel", "duration": 125.0, **more}


def fail(text):
    print(f"ERROR: [youtube] aaaaaaaaaaa: {text}", file=sys.stderr)
    raise SystemExit(1)


if "slow" in what:
    # A helper of its own, like ffmpeg: it has to disappear as well.
    marker = Path(args[args.index("--paths") + 1]) if "--paths" in args else None
    code = "import time; time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", code])
    if marker:
        (marker / "helper.pid").write_text(str(child.pid))
    time.sleep(60)

if "-J" in args:
    if "offline" in what:
        fail("Unable to download: [Errno 11001] getaddrinfo failed")
    if "playlist" in what:
        print(json.dumps({"_type": "playlist", "entries": []}))
    elif what.startswith("http"):
        live = "is_live" if "live" in what else "not_live"
        print(json.dumps(entry("linklinklin", "Linked", _type="video", live_status=live)))
    elif "none" in what:
        print(json.dumps({"_type": "playlist", "entries": []}))
    else:
        songs = [
            entry("aaaaaaaaaaa", "Artíst - Söng \u97f3\x1b[31m"),
            entry("broken00000", "Broken Song"),
            entry("livelivelive", "Radio", live_status="is_live", duration=None),
            entry("channel", "A Channel", duration=None),
            entry("bbbbbbbbbbb", "Second Song"),
        ]
        print(json.dumps({"_type": "playlist", "entries": songs}))
    raise SystemExit

if "broken" in what:
    fail("Video unavailable. Use --something to fix it")
folder = Path(args[args.index("--paths") + 1])
for done in (0, 50, 100):
    print(f"GOT {done} NA 100.5", flush=True)
    time.sleep(0.05)
print("CONVERT", flush=True)
video_id = what.rsplit("/", 1)[1]
path = folder / f"Artíst - Söng \u97f3 [{video_id}].wav"
with wave.open(str(path), "wb") as sound:
    sound.setparams((1, 2, 8000, 0, "NONE", ""))
    sound.writeframes(bytes(2 * 8000 * 3))
print(f"FILE {path}")
