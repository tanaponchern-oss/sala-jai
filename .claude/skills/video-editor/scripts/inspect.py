#!/usr/bin/env python3
"""Look at raw footage before editing.

usage: inspect.py CLIP [CLIP ...] [--out DIR] [--frames N]

For each clip, writes to DIR (default ./inspect):
  <name>_sheet.jpg   a contact sheet of N frames with timestamps, to view with the Read tool
and prints a report: duration, resolution, fps, rotation, codecs, loudness,
silent stretches and scene cuts. Images are accepted too.
"""
import argparse, json, os, re, subprocess, sys

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)

def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path])
    return json.loads(r.stdout or "{}")

def fps_of(s):
    try:
        n, d = s.get("avg_frame_rate", "0/1").split("/")
        return round(int(n) / int(d), 3) if int(d) else 0
    except Exception:
        return 0

def rotation(v):
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(sd["rotation"])
    return int((v.get("tags") or {}).get("rotate", 0) or 0)

def loudness(path):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af",
             "loudnorm=print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if not m:
        return None
    j = json.loads(m.group(0))
    return {"lufs": float(j["input_i"]), "true_peak": float(j["input_tp"]), "lra": float(j["input_lra"])}

def silences(path, noise="-35dB", dur=0.6):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af",
             f"silencedetect=noise={noise}:d={dur}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [(s, e) for s, e in zip(starts, ends + [None] * (len(starts) - len(ends)))]

def scenes(path, thresh=0.3):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-an", "-vf",
             f"scale=320:-2,select='gt(scene,{thresh})',showinfo", "-f", "null", "-"])
    return [round(float(x), 2) for x in re.findall(r"pts_time:([\d.]+)", r.stderr)]

def sheet(path, dur, out, n):
    cols = 4 if n > 6 else 3
    rows = -(-n // cols)
    step = max(dur / n, 0.04)
    font = "Sarabun" if run(["fc-list", "Sarabun"]).stdout else "Noto Sans Thai"
    # sample one frame every `step` seconds, stamp the time, tile them
    vf = (f"fps=1/{step:.4f},scale=480:-2,"
          f"drawtext=font='{font}':text='%{{pts\\:hms}}':x=8:y=8:fontsize=26:"
          f"fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=6,"
          f"tile={cols}x{rows}:padding=4:margin=4")
    r = run(["ffmpeg", "-hide_banner", "-y", "-v", "error", "-ss", f"{step/2:.3f}", "-i", path,
             "-vf", vf, "-frames:v", "1", "-q:v", "3", out])
    return r.returncode == 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--out", default="inspect")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--no-scenes", action="store_true", help="skip scene detection (faster on long clips)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for path in a.clips:
        info = probe(path)
        if not info:
            print(f"== {path}: cannot read"); continue
        streams = info.get("streams", [])
        v = next((s for s in streams if s["codec_type"] == "video"), None)
        au = next((s for s in streams if s["codec_type"] == "audio"), None)
        dur = float(info.get("format", {}).get("duration", 0) or 0)
        name = os.path.splitext(os.path.basename(path))[0]
        print(f"== {path}")
        is_image = v is not None and dur < 0.1 and au is None
        if v:
            rot = rotation(v)
            w, h = v["width"], v["height"]
            if abs(rot) in (90, 270):
                w, h = h, w
            shape = "vertical" if h > w else "horizontal" if w > h else "square"
            print(f"   video: {w}x{h} ({shape}) {fps_of(v)} fps {v['codec_name']}"
                  f" {v.get('pix_fmt','')} {v.get('color_transfer','') or ''} rotate={rot}")
        if is_image:
            print("   image"); continue
        print(f"   duration: {dur:.2f}s")
        if au:
            print(f"   audio: {au['codec_name']} {au.get('sample_rate')}Hz {au.get('channels')}ch")
            ln = loudness(path)
            if ln:
                print(f"   loudness: {ln['lufs']} LUFS, true peak {ln['true_peak']} dBTP, range {ln['lra']} LU")
            sil = silences(path)
            total = sum(((e if e is not None else dur) - s) for s, e in sil)
            print(f"   silence (<-35dB, >0.6s): {len(sil)} stretches, {total:.1f}s total")
            for s, e in sil[:15]:
                print(f"      {s:7.2f} - {e if e is not None else dur:7.2f}")
        else:
            print("   audio: none")
        if v and not a.no_scenes:
            sc = scenes(path)
            print(f"   scene cuts: {len(sc)} {sc[:20]}")
        if v:
            out = os.path.join(a.out, f"{name}_sheet.jpg")
            if sheet(path, dur, out, a.frames):
                print(f"   contact sheet: {out}")

if __name__ == "__main__":
    main()
