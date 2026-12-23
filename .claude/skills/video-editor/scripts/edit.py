#!/usr/bin/env python3
"""Render a finished video from a JSON edit plan. See ../reference/plan.md for the format.

usage: edit.py PLAN.json [--preview] [--work DIR] [--stills 3,10.5,...] [--only-join]

  --preview     fast 540p draft for checking the cut (different output name: *_preview.mp4)
  --stills      after rendering, save frames at these timeline seconds for visual checking
  --only-join   stop after assembling clips (to transcribe the joined audio before subtitles)

Stages: 1) each clip is trimmed, retimed, reframed, colour-graded into a uniform
intermediate (cached by its settings); 2) clips are joined with cuts or transitions;
3) audio is mixed (clean voice, extra tracks, music ducked under speech), loudness-normalised
in two passes, and the picture gets titles, subtitles, logo and fades, then the final encode.
"""
import argparse, hashlib, json, math, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import subs  # noqa: E402

FORMATS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5), "4:3": (4, 3)}

COLOR = {
    "none": "",
    "natural": "eq=contrast=1.04:saturation=1.08",
    "bright": "eq=brightness=0.03:contrast=1.03:saturation=1.08:gamma=1.06",
    "warm": "colorbalance=rs=0.04:gs=0.01:bs=-0.05:rm=0.03:bm=-0.03,eq=saturation=1.1:contrast=1.04",
    "golden": "colorbalance=rs=0.07:gs=0.03:bs=-0.08:rm=0.05:gm=0.02:bm=-0.05:rh=0.04:bh=-0.04,eq=saturation=1.12:contrast=1.06",
    "cool": "colorbalance=rs=-0.04:bs=0.05:rm=-0.02:bm=0.03,eq=saturation=1.02",
    "cinematic": "colorbalance=rs=-0.06:gs=-0.01:bs=0.07:rh=0.06:gh=0.01:bh=-0.06,eq=contrast=1.1:saturation=0.95,vignette=PI/5",
    "soft": "eq=contrast=0.94:saturation=0.9:brightness=0.02:gamma=1.04",
    "vintage": "curves=preset=vintage,eq=saturation=0.85",
    "bw": "hue=s=0,eq=contrast=1.12",
    "faded": "curves=all='0/0.06 0.5/0.52 1/0.94',eq=saturation=0.85",
}

VOICE_CLEAN = {
    "light": "highpass=f=70,afftdn=nr=10:nf=-42:tn=1,acompressor=threshold=0.125:ratio=3:attack=8:release=150:makeup=1.6",
    "medium": "highpass=f=80,lowpass=f=15000,afftdn=nr=16:nf=-38:tn=1,deesser=i=0.25,"
              "acompressor=threshold=0.1:ratio=3.5:attack=6:release=140:makeup=1.8",
    "strong": "highpass=f=90,lowpass=f=13500,{rnn}afftdn=nr=22:nf=-34:tn=1,deesser=i=0.35,"
              "acompressor=threshold=0.09:ratio=4:attack=5:release=120:makeup=2",
}
RNN_MODEL = os.path.expanduser("~/.local/share/arnndn/std.rnnn")

PLATFORM_LOUDNESS = {"youtube": -14, "facebook": -14, "tiktok": -14, "instagram": -14, "line": -14,
                     "broadcast": -23, "podcast": -16}

# ---------------------------------------------------------------- utilities

def log(*a):
    print(*a, file=sys.stderr, flush=True)

def run(cmd, quiet=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        log("FAILED:", " ".join(cmd)[:2000])
        log(r.stderr[-4000:])
        sys.exit(1)
    return r

def tsec(v, default=None):
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return float(v)
    parts = [float(p) for p in str(v).strip().split(":")]
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t

def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
                       capture_output=True, text=True)
    if r.returncode != 0:
        log(f"cannot read {path}"); sys.exit(1)
    return json.loads(r.stdout)

def media_info(path):
    j = probe(path)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    dur = float(j["format"].get("duration", 0) or 0)
    info = {"dur": dur, "has_audio": a is not None, "w": 0, "h": 0, "hdr": False}
    if v:
        w, h = v.get("width", 0), v.get("height", 0)
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(sd["rotation"])
        rot = rot or int((v.get("tags") or {}).get("rotate", 0) or 0)
        if abs(rot) in (90, 270):
            w, h = h, w
        info.update(w=w, h=h, hdr=v.get("color_transfer") in ("arib-std-b67", "smpte2084"))
    return info

def atempo_chain(speed):
    out, s = [], speed
    while s > 2.0:
        out.append("atempo=2.0"); s /= 2.0
    while s < 0.5:
        out.append("atempo=0.5"); s /= 0.5
    out.append(f"atempo={s:.6f}")
    return ",".join(out)

def even(x):
    return int(round(x / 2.0)) * 2

def ffpath(p):
    """Escape a path for use inside a filtergraph option."""
    return p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")

# ---------------------------------------------------------------- stage 1: clips

def color_filter(c):
    if not c:
        return ""
    if isinstance(c, str):
        if c.endswith(".cube"):
            return f"lut3d=file='{ffpath(c)}'"
        if c not in COLOR:
            log(f"unknown colour preset {c}; options: {', '.join(COLOR)}"); sys.exit(1)
        return COLOR[c]
    parts = []
    if "preset" in c:
        parts.append(COLOR[c["preset"]])
    eq = {k: c[k] for k in ("brightness", "contrast", "saturation", "gamma") if k in c}
    if eq:
        parts.append("eq=" + ":".join(f"{k}={v}" for k, v in eq.items()))
    if c.get("warmth"):
        w = float(c["warmth"])  # -1 (cool) .. 1 (warm)
        parts.append(f"colorbalance=rs={0.08*w:.3f}:bs={-0.08*w:.3f}:rm={0.05*w:.3f}:bm={-0.05*w:.3f}")
    if c.get("lut"):
        parts.append(f"lut3d=file='{ffpath(c['lut'])}'")
    if c.get("vignette"):
        parts.append("vignette=PI/5")
    if c.get("sharpen"):
        parts.append("unsharp=5:5:0.6:5:5:0")
    return ",".join(p for p in parts if p)

def fit_filter(fit, W, H, fx=0.5, fy=0.5):
    if fit == "pad":
        return (f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")
    if fit == "blur":
        return (f"split=2[fg][bg];[bg]scale={W//4}:{H//4}:force_original_aspect_ratio=increase,"
                f"crop={W//4}:{H//4},boxblur=12:2,eq=brightness=-0.08:saturation=0.9,scale={W}:{H}[bgb];"
                f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2")
    return (f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={W}:{H}:'(iw-{W})*{fx}':'(ih-{H})*{fy}'")

def move_expr(v, dur, default=0.5):
    """A number, or [from, to] that moves smoothly (ease in/out) over the clip."""
    if v is None:
        return default
    if isinstance(v, (list, tuple)):
        a, b = float(v[0]), float(v[1])
        e = f"min(t/{max(dur, 0.1):.3f},1)"
        return f"({a}+({b}-{a})*{e}*{e}*(3-2*{e}))"
    return float(v)

def zoom_filter(z, W, H, dur):
    if not z:
        return ""
    if z is True:
        z = {"from": 1.0, "to": 1.12}
    a, b = float(z.get("from", 1.0)), float(z.get("to", 1.12))
    fx, fy = move_expr(z.get("x"), dur), move_expr(z.get("y"), dur)
    d = max(dur, 0.1)
    # scale each frame a little more, then crop back to the frame around the focus point
    expr = f"({a}+({b}-{a})*min(t/{d:.3f},1))"
    return (f"scale=w='2*trunc({W}*{expr}/2)':h='2*trunc({H}*{expr}/2)':eval=frame:flags=bicubic,"
            f"crop={W}:{H}:'(iw-{W})*{fx}':'(ih-{H})*{fy}'")

def clip_segments(c, info):
    """Source-time segments kept from this clip."""
    if c.get("image"):
        return [(0.0, tsec(c.get("dur"), 4.0))]
    a = tsec(c.get("in"), 0.0)
    b = tsec(c.get("out"), info["dur"])
    b = min(b, info["dur"]) if info["dur"] else b
    if c.get("keep"):
        segs = [(tsec(s), tsec(e)) for s, e in c["keep"]]
    else:
        segs = [(a, b)]
    rs = c.get("remove_silence")
    if rs and info["has_audio"]:
        rs = rs if isinstance(rs, dict) else {}
        segs = cut_silence(c["src"], segs, rs.get("threshold", "-35dB"), float(rs.get("min", 0.6)),
                           float(rs.get("pad", 0.15)))
    return [(s, e) for s, e in segs if e - s > 0.05]

def cut_silence(src, segs, thr, mind, pad):
    lo, hi = min(s for s, _ in segs), max(e for _, e in segs)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{lo}", "-t", f"{hi-lo}", "-i", src,
                        "-vn", "-af", f"silencedetect=noise={thr}:d={mind}", "-f", "null", "-"],
                       capture_output=True, text=True)
    st = [float(x) + lo for x in re.findall(r"silence_start: ([\-\d.]+)", r.stderr)]
    en = [float(x) + lo for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    silences = [(s + pad, (en[i] if i < len(en) else hi) - pad) for i, s in enumerate(st)]
    silences = [(s, e) for s, e in silences if e - s > 0.1]
    out = []
    for a, b in segs:
        cur = a
        for s, e in silences:
            if e <= cur or s >= b:
                continue
            if s > cur:
                out.append((cur, s))
            cur = max(cur, e)
        if b > cur:
            out.append((cur, b))
    return out

def render_clip(i, c, W, H, fps, work, preview):
    info = media_info(c.get("image") or c["src"])
    segs = clip_segments(c, info)
    if not segs:
        log(f"clip {i}: nothing left after trimming"); sys.exit(1)
    speed = float(c.get("speed", 1.0))
    src_len = sum(e - s for s, e in segs)
    dur = src_len / speed
    c["_segs"], c["_speed"], c["_dur"] = segs, speed, dur

    key = json.dumps({k: v for k, v in c.items() if not k.startswith("_") and k not in ("transition", "titles", "transcript")},
                     sort_keys=True) + f"{W}x{H}@{fps}{preview}{segs}"
    try:
        key += str(os.path.getmtime(c.get("image") or c["src"]))
    except OSError:
        pass
    out = os.path.join(work, f"clip{i:03d}_{hashlib.sha1(key.encode()).hexdigest()[:10]}.mkv")
    if os.path.exists(out):
        log(f"clip {i}: cached"); return out

    fit = c.get("fit")
    if fit is None and ("focus_x" in c or "focus_y" in c):
        fit = "crop"
    if fit is None:
        sa = info["w"] / info["h"] if info["h"] else W / H
        fit = "crop" if abs(sa - W / H) / (W / H) < 0.12 else "blur"
    fx, fy = move_expr(c.get("focus_x"), dur), move_expr(c.get("focus_y"), dur)
    zoom = c.get("zoom", True if c.get("image") else None)
    # photos that move are worked on at 3x size, then scaled down: smooth sub-pixel motion
    ss = 3 if c.get("image") and (zoom or isinstance(c.get("focus_x"), list)
                                  or isinstance(c.get("focus_y"), list)) else 1

    args = ["ffmpeg", "-hide_banner", "-y", "-v", "error"]
    if c.get("image"):
        args += ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", c["image"]]
        base = 0.0
    else:
        base = max(0.0, segs[0][0] - 1.0)
        args += ["-ss", f"{base:.3f}", "-t", f"{segs[-1][1] - base + 0.2:.3f}", "-i", c["src"]]
    need_null = c.get("image") or not info["has_audio"] or c.get("mute")
    if need_null:
        args += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]

    vf, af = [], []
    v_in = "[0:v]"
    pre = []
    if info["hdr"]:
        pre.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
                   "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    if c.get("image"):
        vf.append(f"{v_in}{','.join(pre + ['setpts=PTS-STARTPTS']) }[vcat]")
    else:
        n = len(segs)
        for k, (s, e) in enumerate(segs):
            chain = pre + [f"trim=start={s-base:.4f}:end={e-base:.4f}", "setpts=PTS-STARTPTS"]
            vf.append(f"{v_in if n == 1 else f'[vs{k}]'}{','.join(chain)}[vt{k}]")
        if n > 1:
            vf.insert(0, f"{v_in}split={n}" + "".join(f"[vs{k}]" for k in range(n)))
            vf.append("".join(f"[vt{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0[vcat]")
        else:
            vf[-1] = vf[-1].replace("[vt0]", "[vcat]")

    chain = []
    if speed != 1.0:
        chain.append(f"setpts=PTS/{speed}")
        if c.get("smooth_slowmo") and speed < 1.0:
            # motion-interpolated in-between frames instead of repeated ones
            chain.append(f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
    if c.get("stabilize") and not c.get("image"):
        trf = out + ".trf"
        detect = vf + [f"[vcat]{'setpts=PTS/'+str(speed)+',' if speed != 1.0 else ''}"
                       f"vidstabdetect=shakiness=6:accuracy=12:result='{ffpath(trf)}'[vd]"]
        run(args[:args.index("-i", args.index("-ss")) + 2] + ["-filter_complex", ";".join(detect),
                                                               "-map", "[vd]", "-f", "null", "-"])
        chain.append(f"vidstabtransform=input='{ffpath(trf)}':smoothing=20:zoom=0:optzoom=1,unsharp=5:5:0.5:3:3:0")
    if c.get("denoise"):
        chain.append("hqdn3d=3:3:6:6")
    chain_s = ",".join(chain)
    vf.append(f"[vcat]{chain_s + ',' if chain_s else ''}{fit_filter(fit, W*ss, H*ss, fx, fy)}[vfit]")
    tail = [x for x in [zoom_filter(zoom, W*ss, H*ss, dur),
                        f"scale={W}:{H}:flags=lanczos" if ss > 1 else "",
                        color_filter(c.get("color")),
                        "unsharp=5:5:0.4:5:5:0" if c.get("sharpen") else "",
                        f"fps={fps}", "setsar=1", "format=yuv420p"] if x]
    vf.append(f"[vfit]{','.join(tail)}[vout]")

    if need_null:
        af.append(f"[1:a]anull[aout]")
    else:
        n = len(segs)
        for k, (s, e) in enumerate(segs):
            fo = max(0.0, (e - s) - 0.012)
            chain = [f"atrim=start={s-base:.4f}:end={e-base:.4f}", "asetpts=PTS-STARTPTS",
                     "afade=t=in:d=0.012", f"afade=t=out:st={fo:.4f}:d=0.012"]
            af.append(f"{'[0:a]' if n == 1 else f'[as{k}]'}{','.join(chain)}[at{k}]")
        if n > 1:
            af.insert(0, f"[0:a]asplit={n}" + "".join(f"[as{k}]" for k in range(n)))
            af.append("".join(f"[at{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[acat]")
        else:
            af[-1] = af[-1].replace("[at0]", "[acat]")
        achain = []
        if speed != 1.0:
            achain.append(atempo_chain(speed))
        vol = float(c.get("volume", 1.0))
        if vol != 1.0:
            achain.append(f"volume={vol}")
        achain += ["aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
        af.append(f"[acat]{','.join(achain)}[aout]")

    crf, preset = ("26", "ultrafast") if preview else ("14", "veryfast")
    log(f"clip {i}: {len(segs)} segment(s), {dur:.2f}s, fit={fit}")
    run(args + ["-filter_complex", ";".join(vf + af), "-map", "[vout]", "-map", "[aout]",
                "-t", f"{dur:.3f}", "-c:v", "libx264", "-crf", crf, "-preset", preset, "-g", str(fps),
                "-c:a", "pcm_s16le", "-ar", "48000", out[:-4] + ".part.mkv"])
    os.replace(out[:-4] + ".part.mkv", out)      # a stopped render never leaves a broken cached clip
    return out

# ---------------------------------------------------------------- stage 2: join

def join(clips, files, fps, work, preview):
    durs = [media_info(f)["dur"] for f in files]
    starts, af = [0.0], []
    # one timebase and frame rate for every input: concat outputs AVTB, and xfade refuses mixed timebases
    vf = [f"[{i}:v]fps={fps},settb=AVTB[n{i}]" for i in range(len(files))]
    cur_v, cur_a, length = "[n0]", "[0:a]", durs[0]
    for i in range(1, len(files)):
        t = clips[i - 1].get("transition", "cut")
        if isinstance(t, str):
            t = {"type": t}
        typ = t.get("type", "cut")
        d = float(t.get("dur", 0.5))
        d = min(d, durs[i - 1] * 0.45, durs[i] * 0.45)
        nv, na = f"[v{i}]", f"[a{i}]"
        if typ in ("cut", "none") or d < 0.04:
            vf.append(f"{cur_v}[n{i}]concat=n=2:v=1:a=0{nv}")
            af.append(f"{cur_a}[{i}:a]concat=n=2:v=0:a=1{na}")
            starts.append(length); length += durs[i]
        else:
            xt = {"dissolve": "dissolve", "crossfade": "fade", "fade": "fade"}.get(typ, typ)
            if typ in ("fadeblack", "dip"):
                xt = "fadeblack"
            if typ == "fadewhite":
                xt = "fadewhite"
            off = length - d
            vf.append(f"{cur_v}[n{i}]xfade=transition={xt}:duration={d:.3f}:offset={off:.3f}{nv}")
            af.append(f"{cur_a}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{na}")
            starts.append(off); length += durs[i] - d
        cur_v, cur_a = nv, na
    out = os.path.join(work, "joined.mkv")
    args = ["ffmpeg", "-hide_banner", "-y", "-v", "error"]
    for f in files:
        args += ["-i", f]
    if len(files) == 1:
        args += ["-map", "0:v", "-map", "0:a", "-c", "copy", out]
    else:
        crf, preset = ("26", "ultrafast") if preview else ("14", "veryfast")
        args += ["-filter_complex", ";".join(vf + af), "-map", cur_v, "-map", cur_a,
                 "-c:v", "libx264", "-crf", crf, "-preset", preset, "-c:a", "pcm_s16le", out]
    log(f"joining {len(files)} clip(s): {length:.2f}s")
    run(args)
    return out, starts, length

# ---------------------------------------------------------------- titles

def title_styles(W, H):
    S = min(W, H)
    vert = H > W
    k = 1.15 if vert else 1.0
    L = subs.style_line
    c = subs.ass_color
    return {
        "title":   L("title", "Prompt SemiBold", round(S*0.085*k), c("FFFFFF"), c("FFFFFF"), c("000000", 0x30), c("000000", 0x80), False, 1, 2, 3, 5, 0, round(W*0.08)),
        "big":     L("big", "Kanit", round(S*0.105*k), c("FFFFFF"), c("FFFFFF"), c("000000"), c("000000", 0x60), True, 1, 6, 3, 5, 0, round(W*0.06)),
        "quote":   L("quote", "Sarabun SemiBold", round(S*0.075*k), c("FFFFFF"), c("FFFFFF"), c("000000", 0x50), c("000000", 0x70), False, 1, 1.5, 3, 5, 0, round(W*0.1)),
        "lower":   L("lower", "Sarabun SemiBold", round(S*0.048*k), c("FFFFFF"), c("FFFFFF"), c("1A1A1A", 0x40), c("1A1A1A", 0x40), False, 3, 14, 0, 1, round(H*(0.2 if vert else 0.1)), round(W*0.05)),
        "caption": L("caption", "Sarabun SemiBold", round(S*0.045*k), c("FFFFFF"), c("FFFFFF"), c("000000", 0x60), c("000000", 0x60), False, 3, 12, 0, 8, round(H*(0.1 if vert else 0.06)), round(W*0.06)),
        "end":     L("end", "Prompt SemiBold", round(S*0.07*k), c("FFFFFF"), c("FFFFFF"), c("000000", 0x40), c("000000", 0x80), False, 1, 1.5, 2, 5, 0, round(W*0.08)),
    }

def title_event(t, start, end, W, H):
    style = t.get("style", "title")
    text = subs.ass_escape(t["text"])
    S = min(W, H)
    if t.get("sub"):
        sub_size = {"lower": 0.034, "title": 0.045, "end": 0.04}.get(style, 0.042) * S * (1.15 if H > W else 1)
        if t.get("sub_size"):
            sub_size = float(t["sub_size"]) * S
        thin = "\\bord3\\shad2" if style == "big" else ""
        text += (f"\\N{{\\fnSarabun SemiBold\\b0\\fs{round(sub_size)}{thin}\\alpha&H00&}}"
                 + subs.ass_escape(t["sub"]))
    fi, fo = int(t.get("fade_in", 0.4) * 1000), int(t.get("fade_out", 0.4) * 1000)
    tags = f"\\fad({fi},{fo})"
    if t.get("font"):
        tags += f"\\fn{t['font']}"
    if t.get("size"):
        sz = float(t["size"])
        tags += f"\\fs{round(sz * S) if sz < 1 else round(sz)}"
    if t.get("color"):
        tags += f"\\1c&H{subs.ass_color(t['color'])[4:]}&"
    pos = t.get("pos")
    if isinstance(pos, (list, tuple)):
        tags += f"\\an5\\pos({round(pos[0]*W)},{round(pos[1]*H)})"
    elif pos in ("top", "center", "bottom"):
        an = {"top": 8, "center": 5, "bottom": 2}[pos]
        tags += f"\\an{an}"
    if t.get("animate") == "rise":
        y = H * (0.5 if style in ("title", "big", "quote", "end") else 0.85)
        tags += f"\\an5\\move({W//2},{round(y+S*0.03)},{W//2},{round(y)},0,{min(fi+200, 900)})"
    elif t.get("animate") == "pop":
        tags += "\\fscx80\\fscy80\\t(0,220,\\fscx104\\fscy104)\\t(220,320,\\fscx100\\fscy100)"
    return f"Dialogue: 1,{subs.ass_time(start)},{subs.ass_time(end)},{style},,0,0,0,,{{{tags}}}{text}"

# ---------------------------------------------------------------- stage 3: audio + finish

def loudnorm_two_pass(src, dst, target, tp):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", src, "-af",
                        f"loudnorm=I={target}:TP={tp}:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    j = json.loads(m.group(0))
    if float(j["input_i"]) < -70:  # silent
        run(["ffmpeg", "-hide_banner", "-y", "-v", "error", "-i", src, "-c", "copy", dst]); return
    run(["ffmpeg", "-hide_banner", "-y", "-v", "error", "-i", src, "-af",
         f"loudnorm=I={target}:TP={tp}:LRA=11:measured_I={j['input_i']}:measured_TP={j['input_tp']}:"
         f"measured_LRA={j['input_lra']}:measured_thresh={j['input_thresh']}:offset={j['target_offset']}:linear=true,"
         f"aresample=48000", "-c:a", "pcm_s16le", dst])

def mix_audio(plan, joined, length, work, base_dir):
    audio = plan.get("audio", {})
    clean = audio.get("clean", "light")
    args = ["ffmpeg", "-hide_banner", "-y", "-v", "error", "-i", joined]
    fl = []
    vchain = []
    if clean:
        c = VOICE_CLEAN.get(clean, VOICE_CLEAN["light"])
        rnn = f"arnndn=m='{ffpath(RNN_MODEL)}':mix=0.8," if os.path.exists(RNN_MODEL) else ""
        vchain.append(c.replace("{rnn}", rnn))
    if audio.get("voice_volume"):
        vchain.append(f"volume={audio['voice_volume']}")
    vchain.append("aformat=sample_fmts=fltp:channel_layouts=stereo")
    fl.append(f"[0:a]{','.join(vchain)}[voice]")
    n_in = 1
    bus = ["[voice]"]
    for k, tr in enumerate(plan.get("audio_tracks", [])):
        args += ["-i", rel(tr["src"], base_dir)]
        a, b = tsec(tr.get("in"), 0.0), tsec(tr.get("out"))
        chain = [f"atrim=start={a}" + (f":end={b}" if b else ""), "asetpts=PTS-STARTPTS"]
        if tr.get("fade_in"):
            chain.append(f"afade=t=in:d={tr['fade_in']}")
        if tr.get("fade_out") and b:
            chain.append(f"afade=t=out:st={b-a-tr['fade_out']:.3f}:d={tr['fade_out']}")
        chain += [f"volume={tr.get('volume', 1.0)}", "aformat=sample_fmts=fltp:channel_layouts=stereo,aresample=48000"]
        ms = int(tsec(tr.get("at"), 0.0) * 1000)
        chain.append(f"adelay={ms}|{ms}")
        fl.append(f"[{n_in}:a]{','.join(chain)}[tr{k}]")
        bus.append(f"[tr{k}]"); n_in += 1
    if len(bus) > 1:
        fl.append("".join(bus) + f"amix=inputs={len(bus)}:duration=first:normalize=0[vbus]")
    else:
        fl.append("[voice]anull[vbus]")

    music = plan.get("music") or []
    if isinstance(music, dict):
        music = [music]
    if music:
        mlabels = []
        duck = any(m.get("duck", True) for m in music)
        for k, m in enumerate(music):
            if m.get("loop", True):
                args += ["-stream_loop", "-1"]
            args += ["-i", rel(m["src"], base_dir)]
            st = tsec(m.get("start"), 0.0)
            en = tsec(m.get("end"), length)
            span = max(0.1, en - st)
            fin, fout = float(m.get("fade_in", 1.5)), float(m.get("fade_out", 3.0))
            chain = [f"atrim=start={tsec(m.get('offset'), 0.0)}:duration={span:.3f}", "asetpts=PTS-STARTPTS",
                     "aformat=sample_fmts=fltp:channel_layouts=stereo,aresample=48000",
                     f"volume={m.get('volume', 0.18)}"]
            if fin:
                chain.append(f"afade=t=in:d={fin}")
            if fout:
                chain.append(f"afade=t=out:st={max(0, span-fout):.3f}:d={fout}")
            ms = int(st * 1000)
            chain.append(f"adelay={ms}|{ms}")
            fl.append(f"[{n_in}:a]{','.join(chain)}[m{k}]")
            mlabels.append(f"[m{k}]"); n_in += 1
        if len(mlabels) > 1:
            fl.append("".join(mlabels) + f"amix=inputs={len(mlabels)}:duration=longest:normalize=0[mbus]")
        else:
            fl.append(f"{mlabels[0]}anull[mbus]")
        if duck:
            depth = plan.get("audio", {}).get("duck_ratio", 8)
            fl.append("[vbus]asplit=2[vmain][vsc]")
            fl.append(f"[mbus][vsc]sidechaincompress=threshold=0.025:ratio={depth}:attack=20:release=450:makeup=1[mduck]")
            fl.append("[vmain][mduck]amix=inputs=2:duration=first:normalize=0[mix]")
        else:
            fl.append("[vbus][mbus]amix=inputs=2:duration=first:normalize=0[mix]")
    else:
        fl.append("[vbus]anull[mix]")
    fi, fo = float(plan.get("fade_in", 0) or 0), float(plan.get("fade_out", 0) or 0)
    tail = [f"apad,atrim=0:{length:.3f}"]
    if fi:
        tail.append(f"afade=t=in:d={fi}")
    if fo:
        tail.append(f"afade=t=out:st={length-fo:.3f}:d={fo}")
    fl.append(f"[mix]{','.join(tail)}[aout]")
    raw = os.path.join(work, "mix_raw.wav")
    run(args + ["-filter_complex", ";".join(fl), "-map", "[aout]", "-c:a", "pcm_s24le", "-ar", "48000", raw])
    target = audio.get("loudness", PLATFORM_LOUDNESS.get(plan.get("platform", "youtube"), -14))
    norm = os.path.join(work, "mix.wav")
    loudnorm_two_pass(raw, norm, target, audio.get("true_peak", -1.5))
    return norm

def rel(p, base):
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

def map_time_fn(clip, start):
    segs, speed = clip["_segs"], clip["_speed"]
    def f(t):
        acc = 0.0
        for a, b in segs:
            if a <= t <= b:
                return start + (acc + t - a) / speed
            acc += b - a
        return None
    return f

def build_ass(plan, clips, starts, length, W, H, work, base_dir):
    styles, events = list(title_styles(W, H).values()), []
    srt = []
    sp = plan.get("subtitles")
    if sp:
        if isinstance(sp, str):
            sp = {"src": sp}
        words = []
        # per-clip transcripts (in source time) are remapped onto the timeline
        for clip, st in zip(clips, starts):
            if clip.get("transcript"):
                items, phrase = subs.read_words(rel(clip["transcript"], base_dir))
                items = subs.explode_phrases(items) if phrase else subs.split_long_words(items)
                f = map_time_fn(clip, st)
                for txt, a, b in items:
                    ma, mb = f(a), f(b)
                    if ma is not None and mb is not None:
                        words.append({"text": txt, "start": ma, "end": mb})
        tmp = os.path.join(work, "timeline_words.json")
        if words:
            json.dump(words, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
            src = tmp
        elif sp.get("src"):
            src = rel(sp["src"], base_dir)
        else:
            src = None
        if src:
            fixes = [tuple(x.split("=", 1)) for x in sp.get("fix", [])]
            st_line, ev, srt = subs.build(src, W, H, sp.get("style", "clean"), sp.get("font"),
                                          sp.get("max_chars"), sp.get("lines", 2),
                                          float(sp.get("offset", 0.0)), fixes, sp.get("margin_v"))
            styles.insert(0, st_line)
            events += [e for e in ev]
    for t in plan.get("titles", []):
        s = tsec(t.get("start"), 0.0)
        e = tsec(t.get("end"), s + tsec(t.get("dur"), 3.0))
        events.append(title_event(t, s, min(e, length), W, H))
    for clip, st in zip(clips, starts):
        for t in clip.get("titles", []):
            s = st + tsec(t.get("at"), 0.0)
            events.append(title_event(t, s, min(s + tsec(t.get("dur"), 3.0), length), W, H))
    if not events:
        return None, srt
    path = os.path.join(work, "overlay.ass")
    with open(path, "w", encoding="utf-8") as f:
        f.write(subs.ass_header(W, H, styles) + "\n".join(events) + "\n")
    return path, srt

def finish(plan, joined, mix, ass, length, W, H, fps, out, base_dir, preview):
    args = ["ffmpeg", "-hide_banner", "-y", "-v", "error", "-i", joined, "-i", mix]
    fl, cur = [], "[0:v]"
    logo = plan.get("logo")
    if logo:
        args += ["-i", rel(logo["src"], base_dir)]
        sc = float(logo.get("scale", 0.12))
        op = float(logo.get("opacity", 0.85))
        m = round(min(W, H) * float(logo.get("margin", 0.04)))
        pos = {"tl": (f"{m}", f"{m}"), "tr": (f"W-w-{m}", f"{m}"), "bl": (f"{m}", f"H-h-{m}"),
               "br": (f"W-w-{m}", f"H-h-{m}")}[logo.get("pos", "tr")]
        fl.append(f"[2:v]scale={even(W*sc)}:-1,format=rgba,colorchannelmixer=aa={op}[lg]")
        when = ""
        if logo.get("start") is not None or logo.get("end") is not None:
            when = f":enable='between(t,{tsec(logo.get('start'),0)},{tsec(logo.get('end'),length)})'"
        fl.append(f"{cur}[lg]overlay={pos[0]}:{pos[1]}{when}[vl]"); cur = "[vl]"
    for k, st in enumerate(plan.get("stickers", [])):      # narrator cut-outs etc.
        n = args.count("-i")
        args += ["-i", rel(st["src"], base_dir)]
        a, b = tsec(st.get("start"), 0.0), tsec(st.get("end"), length)
        h = even(H * float(st.get("h", 0.15)))
        rise = f"{H*0.03:.1f}*max(0,1-(t-{a:.3f})/0.25)" if st.get("rise") else "0"
        y = f"H*{float(st.get('y', 0.705))}-h+{rise}+{H*float(st.get('bob', 0.003)):.2f}*sin(2*PI*t/2.4)"
        fl.append(f"[{n}:v]scale=-1:{h}:flags=lanczos,format=rgba[sk{k}]")
        fl.append(f"{cur}[sk{k}]overlay=x='W*{float(st.get('x', 0.16))}-w/2':y='{y}':enable='gte(t,{a:.3f})*lt(t,{b:.3f})'[vs{k}]")
        cur = f"[vs{k}]"
    post = []
    if ass:
        fontsdir = os.path.expanduser("~/.local/share/fonts")
        post.append(f"ass='{ffpath(ass)}':fontsdir='{ffpath(fontsdir)}'")
    fi, fo = float(plan.get("fade_in", 0) or 0), float(plan.get("fade_out", 0) or 0)
    if fi:
        post.append(f"fade=t=in:d={fi}")
    if fo:
        post.append(f"fade=t=out:st={length-fo:.3f}:d={fo}")
    post.append("format=yuv420p")
    fl.append(f"{cur}{','.join(post)}[vout]")
    if preview:
        venc = ["-c:v", "libx264", "-crf", "28", "-preset", "ultrafast"]
    else:
        q = plan.get("quality", "high")
        crf = {"master": "14", "high": "18", "web": "21", "small": "24"}.get(q, "18")
        venc = ["-c:v", "libx264", "-crf", crf, "-preset", plan.get("preset", "medium"),
                "-profile:v", "high", "-level", "4.2" if fps <= 30 else "5.1",
                "-bf", "2", "-g", str(fps * 2), "-color_primaries", "bt709", "-color_trc", "bt709",
                "-colorspace", "bt709"]
    args += ["-filter_complex", ";".join(fl), "-map", "[vout]", "-map", "1:a", *venc,
             "-r", str(fps), "-c:a", "aac", "-b:a", "128k" if preview else "256k", "-ar", "48000",
             "-t", f"{length:.3f}", "-movflags", "+faststart", out]
    log("final encode…")
    run(args)

# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--work")
    ap.add_argument("--stills", help="comma-separated timeline seconds to grab frames at")
    ap.add_argument("--only-join", action="store_true")
    a = ap.parse_args()

    plan = json.load(open(a.plan, encoding="utf-8"))
    base_dir = os.path.dirname(os.path.abspath(a.plan))
    fmt = plan.get("format", "16:9")
    rw, rh = FORMATS[fmt] if fmt in FORMATS else (int(x) for x in fmt.split(":"))
    short = int(plan.get("resolution", 1080))
    if a.preview:
        short = 540
    if rw >= rh:
        H = even(short); W = even(short * rw / rh)
    else:
        W = even(short); H = even(short * rh / rw)
    fps = int(plan.get("fps", 30))
    work = a.work or os.path.join(base_dir, ".work")
    os.makedirs(work, exist_ok=True)

    clips = plan["clips"]
    for c in clips:
        if c.get("src"):
            c["src"] = rel(c["src"], base_dir)
        if c.get("image"):
            c["image"] = rel(c["image"], base_dir)
    with ThreadPoolExecutor(max(1, min(3, (os.cpu_count() or 2) - 1))) as pool:   # clips are independent
        files = list(pool.map(lambda ic: render_clip(ic[0], ic[1], W, H, fps, work, a.preview), enumerate(clips)))
    joined, starts, length = join(clips, files, fps, work, a.preview)
    json.dump({"length": length, "clip_starts": starts, "size": [W, H], "fps": fps},
              open(os.path.join(work, "timeline.json"), "w"), indent=1)
    if a.only_join:
        print(joined); return

    mix = mix_audio(plan, joined, length, work, base_dir)
    ass, srt = build_ass(plan, clips, starts, length, W, H, work, base_dir)
    out = rel(plan.get("output", "output.mp4"), base_dir)
    if a.preview:
        out = re.sub(r"(\.\w+)$", r"_preview\1", out)
    finish(plan, joined, mix, ass, length, W, H, fps, out, base_dir, a.preview)
    if srt and plan.get("subtitles", {}) and not a.preview:
        subs.write_srt(re.sub(r"\.\w+$", ".srt", out), srt)
    if plan.get("thumbnail") and not a.preview:
        make_thumbnail(plan["thumbnail"], out, W, H, work, base_dir)
    if a.stills:
        d = os.path.join(base_dir, "stills"); os.makedirs(d, exist_ok=True)
        for t in a.stills.split(","):
            run(["ffmpeg", "-hide_banner", "-y", "-v", "error", "-ss", t, "-i", out, "-frames:v", "1",
                 "-q:v", "3", os.path.join(d, f"still_{float(t):07.2f}.jpg")])
        log(f"stills in {d}")
    print(out)
    print(f"length {length:.2f}s, {W}x{H} @ {fps}fps", file=sys.stderr)

def make_thumbnail(t, video, W, H, work, base_dir):
    S = min(W, H)
    L, c = subs.style_line, subs.ass_color
    st = [L("thumb", t.get("font", "Kanit"), round(S * t.get("size", 0.13)), c(t.get("color", "FFFFFF")),
            c("FFFFFF"), c(t.get("outline", "000000")), c("000000", 0x40), True, 1, round(S*0.012), round(S*0.008),
            {"top": 8, "center": 5, "bottom": 2}.get(t.get("pos", "bottom"), 2), round(H * 0.08), round(W * 0.06))]
    text = subs.ass_escape(t.get("text", ""))
    if t.get("sub"):
        text += f"\\N{{\\fs{round(S*t.get('size',0.13)*0.5)}\\fnSarabun}}" + subs.ass_escape(t["sub"])
    ass = os.path.join(work, "thumb.ass")
    open(ass, "w", encoding="utf-8").write(subs.ass_header(W, H, st) +
                                           f"Dialogue: 0,0:00:00.00,0:00:10.00,thumb,,0,0,0,,{text}\n")
    out = rel(t.get("out", "thumbnail.jpg"), base_dir)
    vf = [f"eq=contrast=1.08:saturation=1.15", f"ass='{ffpath(ass)}':fontsdir='{ffpath(os.path.expanduser('~/.local/share/fonts'))}'"]
    if t.get("image"):
        src = ["-i", rel(t["image"], base_dir)]
        vf.insert(0, f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}")
    else:
        src = ["-ss", str(tsec(t.get("at"), 1.0)), "-i", video]
    run(["ffmpeg", "-hide_banner", "-y", "-v", "error", *src, "-frames:v", "1", "-vf", ",".join(vf), "-q:v", "2", out])
    log(f"thumbnail: {out}")

if __name__ == "__main__":
    main()
