"""Films the scripted tour (tests/e2e/g37_gui.py) for the website: one GIF per task, Rhino and QGIS side by side.

    python tools/record_demo.py OUTPUT_FOLDER

Needs ffmpeg on the path (or RQ_FFMPEG), the ZIP in dist/ (python tools/build_zip.py) and QGIS closed.
Only the two program windows are filmed, never the desktop, but leave the computer alone while it runs.
"""
import ctypes
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
user32 = ctypes.windll.user32


def windows():
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                text = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, text, length + 1)
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                found.append((hwnd, text.value, rect.right - rect.left, rect.bottom - rect.top))
        return True

    user32.EnumWindows(each, 0)
    return found


def find(word):
    options = [w for w in windows() if word in w[1] and w[2] > 400 and w[3] > 300]
    return max(options, key=lambda w: w[2] * w[3]) if options else None


def ffmpeg():
    return os.environ.get("RQ_FFMPEG") or "ffmpeg"


def main(target):
    os.makedirs(target, exist_ok=True)
    notes = tempfile.mkdtemp(prefix="rq-demo-")
    env = dict(os.environ, RQ_DEMO_DIR=notes)
    runner = subprocess.Popen([sys.executable, os.path.join(REPO, "spikes", "m1_run_cycles.py"), "1",
                               os.path.join(REPO, "spikes", "results", "demo-profile"), "g37"], env=env)
    try:
        for _ in range(600):
            if os.path.exists(os.path.join(notes, "ready")):
                break
            time.sleep(0.5)
        else:
            raise SystemExit("the tour never became ready")
        time.sleep(1)
        films = {}
        for word in ("QGIS", "Rhino"):
            window = find(word)
            if window is None:
                raise SystemExit(f"no {word} window found")
            name = os.path.join(notes, word.lower() + ".mkv")
            films[word] = (subprocess.Popen([ffmpeg(), "-y", "-f", "gdigrab", "-framerate", "12", "-i", f"hwnd={window[0]:#x}",
                                             "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", name],
                                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=open(name + '.log', 'w')), name)
        time.sleep(2)
        started = time.time()
        open(os.path.join(notes, "go"), "w").close()
        runner.wait(600)
        for process, _ in films.values():
            try:
                process.stdin.write(b"q")
                process.stdin.flush()
            except OSError:
                pass  # ffmpeg had already stopped: its log says why
            process.wait(60)
        with open(os.path.join(notes, "marks.json"), encoding="utf-8") as handle:
            marks = json.load(handle)
    finally:
        if runner.poll() is None:
            runner.wait(30)
    # a clip per task: the two windows side by side, 640 pixels high, 12 pictures a second
    clips = {"start-the-link": ("draw-start", "send-end"), "edit-in-qgis": ("edit-start", "edit-end"), "import-a-file": ("import-start", "import-end")}
    for clip, (begin, end) in clips.items():
        # the film started about two seconds before "go"
        offset = lambda label: marks[label] - started + 2.0  # noqa: E731
        start, length = max(offset(begin) - 0.5, 0), offset(end) - offset(begin) + 1.0
        output = os.path.join(target, clip + ".gif")
        sources = ["rhino", "qgis"] if clip != "import-a-file" else ["rhino"]
        command = [ffmpeg(), "-y"]
        for source in sources:
            command += ["-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", os.path.join(notes, source + ".mkv")]
        scale = [f"[{i}:v]scale=-2:520,fps=10[v{i}]" for i in range(len(sources))]
        stack = "".join(f"[v{i}]" for i in range(len(sources))) + (f"hstack=inputs={len(sources)}," if len(sources) > 1 else "") + "split[a][b];[a]palettegen[p];[b][p]paletteuse"
        command += ["-filter_complex", ";".join(scale + [stack]), output]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(clip, os.path.getsize(output) // 1024, "KB")


if __name__ == "__main__":
    main(sys.argv[1])
