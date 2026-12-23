"""Turn a recorded voice message (aac, m4a, ogg, opus, mp3, wav...) into text.

Everything runs on this computer: ffmpeg decodes the file, the same local
Parakeet model as the dictation app recognises it, and the Hugging Face hub
is switched to offline mode, so nothing is sent anywhere.

Usage:
    ./transcribe.sh FILE [FILE ...]          # text in the terminal and a window
    ./transcribe.sh --no-window FILE ...     # terminal only

No text replacements from replacements.txt are applied: a received message
may be in any language, and those rules assume the owner's Ukrainian.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
SAMPLE_RATE = 16000
# A pause longer than this between speech segments starts a new paragraph.
PARAGRAPH_GAP = 2.0

os.environ.setdefault("HF_HOME", str(MODELS_DIR))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np  # noqa: E402


def read_settings():
    out = {}
    path = BASE_DIR / "settings.txt"
    if path.exists():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                out[key.strip()] = val.strip()
    return out


def decode(path):
    """Any audio file -> 16 kHz mono float32, via ffmpeg into a pipe."""
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path),
           "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.decode("utf-8", "replace").strip()
                           or "ffmpeg failed")
    return np.frombuffer(res.stdout, dtype=np.float32)


def load_model(settings):
    import onnxruntime as ort
    import onnx_asr
    so = ort.SessionOptions()
    so.intra_op_num_threads = int(settings.get("LOCAL_THREADS") or 2)
    so.inter_op_num_threads = 1
    model = onnx_asr.load_model(
        settings.get("LOCAL_MODEL") or "nemo-parakeet-tdt-0.6b-v3",
        quantization=settings.get("LOCAL_QUANT") or "int8",
        sess_options=so)
    vad = onnx_asr.load_vad("silero")
    return model.with_vad(vad)


def transcribe(model, audio):
    paragraphs, current, last_end = [], [], None
    for seg in model.recognize(audio, sample_rate=SAMPLE_RATE):
        text = seg.text.strip()
        if not text:
            continue
        if last_end is not None and seg.start - last_end > PARAGRAPH_GAP:
            paragraphs.append(" ".join(current))
            current = []
        current.append(text)
        last_end = seg.end
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def show_window(title, text):
    if not shutil.which("zenity"):
        return
    subprocess.run(["zenity", "--text-info", "--title", title,
                    "--width", "700", "--height", "500"],
                   input=text.encode("utf-8"), stderr=subprocess.DEVNULL)


def busy_window():
    if not shutil.which("zenity"):
        return None
    return subprocess.Popen(
        ["zenity", "--progress", "--pulsate", "--no-cancel",
         "--title", "Розпізнавання", "--text", "Розпізнаю голосове повідомлення..."],
        stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)


def main(argv):
    window = "--no-window" not in argv
    files = [a for a in argv if a != "--no-window"]
    if not files:
        print(__doc__)
        return 2
    busy = busy_window() if window else None
    results = []
    try:
        t0 = time.time()
        model = load_model(read_settings())
        load_s = time.time() - t0
        for name in files:
            t1 = time.time()
            try:
                audio = decode(name)
                text = transcribe(model, audio) or "(мови не знайдено)"
                info = "%.0f с запису, розпізнано за %.0f с" % (
                    len(audio) / SAMPLE_RATE, time.time() - t1)
            except Exception as exc:
                text, info = "ПОМИЛКА: %s" % exc, "не розпізнано"
            results.append((name, text, info))
    finally:
        if busy is not None:
            busy.kill()
    for name, text, info in results:
        print("=== %s (%s)" % (name, info))
        print(text)
        print()
    print("(модель завантажено за %.0f с)" % load_s, file=sys.stderr)
    if window:
        for name, text, info in results:
            show_window("%s - %s" % (Path(name).name, info), text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
