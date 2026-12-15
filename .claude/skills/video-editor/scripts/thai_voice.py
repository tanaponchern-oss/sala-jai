#!/usr/bin/env python3
"""Free, offline Thai voice-over and speech recognition (sherpa-onnx; models from its GitHub releases).

  thai_voice.py tts SCRIPT.txt OUTDIR      one line of SCRIPT = one voice line -> OUTDIR/voNN.wav (48 kHz, polished)
  thai_voice.py asr FILE [FILE ...]        transcribe Thai speech (Whisper turbo), prints text
  thai_voice.py words FILE OUT.json        transcribe with word timings (for subtitles: subs.py reads it)

TTS: Meta MMS-TTS Thai (VITS, 16 kHz, licence CC BY-NC 4.0: non-commercial use). It is clear
enough but plainly synthetic, and it misreads some words. So each line is made in 4 takes
(whole line / phrase chunks, two speeds), every take is transcribed back with Whisper, and the
take closest to the script wins; the score is printed. Lines under ~0.85 deserve a rewrite
with simpler words or a respelling in RESPELL (spoken form only; on-screen text keeps the real spelling).
"""
import difflib, json, os, re, subprocess, sys

# this folder holds inspect.py, which would shadow the standard module numpy needs
sys.path = [p for p in sys.path if os.path.abspath(p or ".") != os.path.dirname(os.path.abspath(__file__))]

import numpy as np
import soundfile as sf

BASE = os.path.expanduser("~/.local/share/sherpa")
TTS_DIR = f"{BASE}/tts/vits-mms-tha"
ASR_DIR = f"{BASE}/asr/sherpa-onnx-whisper-turbo"
RESPELL = {"สงบ": "สะหงบ", "พระพิฆเนศ": "พระพิคะเนด", "โชคลาภ": "โชคลาบ", "รู้ไหม": "รู้มั้ย",
           "สักการะ": "สักกาละ", "บรรยากาศ": "บันยากาด", "ญาติ": "ยาด", "เกษตร": "กะเสด", "ภรรยา": "พันระยา"}
POLISH = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02,"
          "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,"
          "aresample=48000:resampler=soxr,highpass=f=80,equalizer=f=220:t=q:w=1:g=-2,"
          "equalizer=f=3200:t=q:w=1.2:g=3,deesser=i=0.2,"
          "acompressor=threshold=0.1:ratio=3:attack=5:release=120:makeup=1.5,"
          "loudnorm=I=-16:TP=-2:LRA=7,aresample=48000,pan=stereo|c0=c0|c1=c0")

def ensure_models():
    import sherpa_onnx  # noqa: F401  (pip install sherpa-onnx)
    for d, url in [(TTS_DIR, "tts-models/vits-mms-tha.tar.bz2"),
                   (ASR_DIR, "asr-models/sherpa-onnx-whisper-turbo.tar.bz2")]:
        if not os.path.exists(f"{d}/model.onnx") and not os.path.exists(f"{d}/turbo-tokens.txt"):
            os.makedirs(os.path.dirname(d), exist_ok=True)
            subprocess.run(f"curl -sfL https://github.com/k2-fsa/sherpa-onnx/releases/download/{url}"
                           f" | tar -xj -C {os.path.dirname(d)}", shell=True, check=True)

def recognizer():
    import sherpa_onnx
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=f"{ASR_DIR}/turbo-encoder.int8.onnx", decoder=f"{ASR_DIR}/turbo-decoder.int8.onnx",
        tokens=f"{ASR_DIR}/turbo-tokens.txt", language="th", task="transcribe", num_threads=4)

def hear(rec, audio, sr):
    s = rec.create_stream()
    s.set_option("max_tokens_per_second", "30")  # Thai needs many tokens per second
    s.accept_waveform(sr, audio)
    rec.decode_stream(s)
    return s.result.text

def load_mono(path, sr=16000):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)

def norm(t):
    """Compare text as spoken: Whisper writes numbers as digits, the script spells them out."""
    from pythainlp.util import num_to_thaiword
    t = re.sub(r"\d[\d,]*", lambda m: num_to_thaiword(int(m.group().replace(",", ""))), t)
    return re.sub(r"[\s\.,!?ๆ]", "", t)

def expand_repeat(text):
    """The model has no ๆ: say the word before it twice (เล็กๆ -> เล็กเล็ก)."""
    if "ๆ" not in text:
        return text
    from pythainlp.tokenize import word_tokenize
    out = []
    for w in word_tokenize(text, keep_whitespace=True):
        if w.strip() == "ๆ":
            prev = next((x for x in reversed(out) if x.strip()), "")
            out.append(prev)
        else:
            out.append(w)
    return "".join(out)

def tts(script, outdir):
    import sherpa_onnx
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
        vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=f"{TTS_DIR}/model.onnx", tokens=f"{TTS_DIR}/tokens.txt"),
        num_threads=4)))
    rec = recognizer()
    os.makedirs(outdir, exist_ok=True)
    gap = np.zeros(int(16000 * 0.18), dtype=np.float32)

    def say(text, speed):
        text = expand_repeat(text)
        for k, v in RESPELL.items():
            text = text.replace(k, v)
        text = text.replace("ำ", "ํา")  # the model has no ำ: write it as ํ + า
        return np.array(tts.generate(text, sid=0, speed=speed).samples, dtype=np.float32)

    lines = [l.strip() for l in open(script, encoding="utf-8") if l.strip()]
    report = {}
    for i, line in enumerate(lines, 1):
        takes = []
        for speed in (1.0, 0.9):
            takes.append(say(line.replace(" ", ""), speed))  # the model ignores spaces
            chunks, cur = [], ""
            for ph in line.split():
                cur += ph
                if len(cur) >= 10:
                    chunks.append(cur); cur = ""
            if cur:
                if chunks and len(cur) < 6:
                    chunks[-1] += cur
                else:
                    chunks.append(cur)
            parts = []
            for c in chunks:
                parts += [say(c, speed), gap]
            takes.append(np.concatenate(parts[:-1]))
        scored = []
        for y in takes:
            h = hear(rec, y, 16000)
            scored.append((difflib.SequenceMatcher(None, norm(line), norm(h)).ratio(), h, y))
        sc, h, y = max(scored, key=lambda x: x[0])
        raw = f"{outdir}/vo{i:02d}_raw.wav"
        sf.write(raw, y, 16000)
        out = f"{outdir}/vo{i:02d}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", POLISH, "-c:a", "pcm_s16le", out], check=True)
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
                                 capture_output=True, text=True).stdout)
        report[i] = {"file": out, "dur": round(d, 2), "score": round(sc, 3), "heard": h, "text": line}
        print(f"{i:2d} score {sc:.2f} {d:5.2f}s | {h}")
    json.dump(report, open(f"{outdir}/voice.json", "w"), ensure_ascii=False, indent=1)

def words(path, out):
    """Phrase-level transcript with times: Whisper per ~20 s window, split at pauses."""
    rec = recognizer()
    a = load_mono(path)
    sr = 16000
    # cut at quiet points so each piece is short and gets its own timing
    frame = int(0.03 * sr)
    energy = np.array([np.sqrt(np.mean(a[i:i + frame] ** 2) + 1e-12) for i in range(0, len(a), frame)])
    quiet = energy < max(np.percentile(energy, 20) * 2, 1e-3)
    pieces, start, last_cut = [], 0, 0
    for k, q in enumerate(quiet):
        t = k * frame
        if q and (t - start) > 2.5 * sr:
            pieces.append((start, t)); start = t
        elif (t - start) > 20 * sr:
            pieces.append((start, t)); start = t
    pieces.append((start, len(a)))
    items = []
    for s, e in pieces:
        if e - s < 0.3 * sr:
            continue
        text = hear(rec, a[s:e], sr).strip()
        if text:
            items.append({"text": text + " ", "start": round(s / sr, 2), "end": round(e / sr, 2)})
    json.dump(items, open(out, "w"), ensure_ascii=False, indent=1)
    print(f"{len(items)} phrases -> {out}")

if __name__ == "__main__":
    ensure_models()
    cmd = sys.argv[1]
    if cmd == "tts":
        tts(sys.argv[2], sys.argv[3])
    elif cmd == "asr":
        rec = recognizer()
        for p in sys.argv[2:]:
            print(os.path.basename(p), "|", hear(rec, load_mono(p), 16000))
    elif cmd == "words":
        words(sys.argv[2], sys.argv[3])
