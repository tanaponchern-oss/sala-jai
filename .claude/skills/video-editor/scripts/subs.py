#!/usr/bin/env python3
"""Build styled ASS subtitles (Thai-aware) from a transcript.

usage: subs.py INPUT -o OUT.ass [--size 1920x1080] [--style clean|box|highlight|minimal]
               [--font NAME] [--max-chars N] [--lines 1|2] [--offset SEC]
               [--fix "wrong=right" ...] [--srt OUT.srt]

INPUT is one of:
  - an ElevenLabs speech-to-text JSON (has "words" with start/end; spacing items allowed)
  - a JSON list of {"text","start","end"} (word- or phrase-level)
  - an .srt file (long Thai lines are re-wrapped at word boundaries)

Thai has no spaces between words, so lines are broken with PyThaiNLP's tokenizer and
measured by visible width (vowel and tone marks above/below a letter take no width).
--offset shifts every cue, e.g. by minus the clip's in-point when the transcript
was made from the raw file but the clip was trimmed.
"""
import argparse, json, re, sys

THAI_MARKS = set(chr(c) for c in [0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)])

def vis_len(s):
    return sum(1 for ch in s if ch not in THAI_MARKS)

def is_thai(s):
    return any("฀" <= ch <= "๿" for ch in s)

def tokenize(text):
    """Split text into word tokens, keeping spaces as their own tokens."""
    if not is_thai(text):
        return re.findall(r"\S+|\s+", text)
    from pythainlp.tokenize import word_tokenize
    return word_tokenize(text, engine="newmm", keep_whitespace=True)

# ---------- ASS helpers ----------

def ass_color(hex_rgb, alpha=0):
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()

def ass_time(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def ass_escape(s):
    return s.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")

def style_line(name, font, size, primary, secondary, outline_col, back_col, bold, border_style,
               outline, shadow, align, margin_v, margin_lr=60):
    return (f"Style: {name},{font},{size},{primary},{secondary},{outline_col},{back_col},"
            f"{-1 if bold else 0},0,0,0,100,100,0,0,{border_style},{outline},{shadow},{align},"
            f"{margin_lr},{margin_lr},{margin_v},1")

SUB_STYLES = {
    # name: (font, size factor of height, primary, secondary, outline colour, back colour, bold, border style, outline, shadow)
    "clean":     ("Sarabun", 0.052, ass_color("FFFFFF"), ass_color("FFFFFF"), ass_color("000000"), ass_color("000000", 0x80), True, 1, 3.0, 1.0),
    "box":       ("Sarabun", 0.050, ass_color("FFFFFF"), ass_color("FFFFFF"), ass_color("000000", 0x60), ass_color("000000", 0x60), True, 3, 12, 0),
    "highlight": ("Kanit",   0.060, ass_color("FFD84D"), ass_color("FFFFFF"), ass_color("000000"), ass_color("000000", 0x70), True, 1, 4.0, 2.0),
    "minimal":   ("Sarabun", 0.046, ass_color("FFFFFF"), ass_color("FFFFFF"), ass_color("000000", 0x40), ass_color("000000", 0xA0), False, 1, 1.6, 1.2),
}

def ass_header(w, h, styles):
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        *styles, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""])

def sub_style(style, w, h, font=None, margin_v=None):
    f, k, pc, sc, oc, bc, bold, bs, ol, sh = SUB_STYLES[style]
    size = round(min(w, h) * k * (1.25 if h > w else 1.0)) if h > w else round(h * k)
    mv = margin_v if margin_v is not None else round(h * (0.22 if h > w else 0.07))
    return style_line("Sub", font or f, size, pc, sc, oc, bc, bold, bs, ol, sh, 2, mv)

# ---------- reading transcripts ----------

def read_words(path):
    """Return list of (text, start, end) items. Items may be words or phrases."""
    if path.lower().endswith(".srt"):
        return read_srt(path), True
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        # ElevenLabs STT; may be nested under "transcription"/"result"
        for key in ("words", "transcription", "result", "data"):
            if key in data:
                data = data[key] if key == "words" else data[key]
                if isinstance(data, dict) and "words" in data:
                    data = data["words"]
                break
    items = []
    for wd in data:
        t = wd.get("text", wd.get("word", ""))
        if wd.get("type") == "audio_event":
            continue
        if wd.get("type") == "spacing":
            if items:
                items[-1] = (items[-1][0] + t, items[-1][1], items[-1][2])
            continue
        s, e = wd.get("start"), wd.get("end")
        if s is None or e is None:
            continue
        items.append((t, float(s), float(e)))
    phrase_level = bool(items) and sum(vis_len(t) for t, _, _ in items) / len(items) > 12
    return items, phrase_level

def read_srt(path):
    txt = open(path, encoding="utf-8-sig").read()
    out = []
    for block in re.split(r"\n\s*\n", txt.strip()):
        lines = block.strip().splitlines()
        m = next((re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", l) for l in lines if "-->" in l), None)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        idx = [i for i, l in enumerate(lines) if "-->" in l][0]
        text = " ".join(l.strip() for l in lines[idx + 1:] if l.strip())
        out.append((text, s, e))
    return out

def explode_phrases(items, mark_ends=True):
    """Turn phrase-level cues into word tokens with interpolated times."""
    words = []
    for text, s, e in items:
        toks = [t for t in tokenize(text) if t]
        total = sum(max(vis_len(t), 1) for t in toks if t.strip()) or 1
        t0 = s
        for tok in toks:
            if not tok.strip():
                if words:
                    words[-1] = (words[-1][0] + tok, words[-1][1], words[-1][2])
                continue
            d = (e - s) * max(vis_len(tok), 1) / total
            words.append((tok, t0, t0 + d)); t0 += d
        if words and mark_ends:
            # mark the end of the original cue so cues are not merged across it
            words[-1] = (words[-1][0].rstrip() + "  ", words[-1][1], words[-1][2])
    return words

def split_long_words(items):
    """ASR sometimes returns a whole Thai clause as one 'word'; split it."""
    out = []
    for t, s, e in items:
        if is_thai(t) and vis_len(t) > 14:
            out.extend(explode_phrases([(t, s, e)], mark_ends=False))
        else:
            out.append((t, s, e))
    return out

# ---------- cue building ----------

def build_cues(words, max_chars, lines, max_dur=6.0, gap=0.6):
    """Group words into cues of up to `lines` lines of `max_chars` visible chars."""
    cues, cur = [], []
    def width(ws):
        return vis_len("".join(w[0] for w in ws).strip())
    def flush():
        if cur:
            cues.append(list(cur)); cur.clear()
    for w in words:
        if cur:
            pause = w[1] - cur[-1][2]
            too_long = width(cur + [w]) > max_chars * lines
            too_slow = w[2] - cur[0][1] > max_dur
            sentence_end = re.search(r"[.!?。…ฯ]\s*$|\s{2,}$", cur[-1][0]) is not None
            # in Thai a space marks the end of a phrase: a good place for a new cue
            phrase_end = is_thai(cur[-1][0]) and cur[-1][0].endswith(" ")
            cue_end = cur[-1][0].endswith("  ")
            if (pause > gap or too_long or too_slow or cue_end
                    or (sentence_end and width(cur) > max_chars * 0.5)
                    or (phrase_end and width(cur) >= max_chars * 0.6)):
                flush()
        cur.append(w)
    flush()
    return cues

def break_lines(ws, max_chars, lines):
    """Put a line break in the most balanced place at a word boundary."""
    text = "".join(w[0] for w in ws).strip()
    if lines == 1 or vis_len(text) <= max_chars:
        return [ws]
    best, best_score = None, 1e9
    for i in range(1, len(ws)):
        a = vis_len("".join(w[0] for w in ws[:i]).strip())
        b = vis_len("".join(w[0] for w in ws[i:]).strip())
        if a > max_chars or b > max_chars + 4:
            continue
        score = abs(a - b) - (3 if ws[i - 1][0].endswith(" ") else 0)
        if score < best_score:
            best, best_score = i, score
    if best is None:
        best = len(ws) // 2
    return [ws[:best], ws[best:]]

def fix_text(t, fixes):
    for wrong, right in fixes:
        t = t.replace(wrong, right)
    return t

def cue_events(cues, style, max_chars, lines, offset, fixes, min_dur=0.7):
    events, srt = [], []
    for i, ws in enumerate(cues):
        s = ws[0][1] + offset
        e = ws[-1][2] + offset
        nxt = cues[i + 1][0][1] + offset if i + 1 < len(cues) else None
        e = max(e, s + min_dur)
        if nxt is not None:
            e = min(e + 0.25, nxt - 0.02) if nxt - 0.02 > s else e
        if e <= 0:
            continue
        parts = break_lines(ws, max_chars, lines)
        if style == "highlight":
            segs = []
            for li, part in enumerate(parts):
                for w in part:
                    dur_cs = max(1, int(round((w[2] - w[1]) * 100)))
                    segs.append(f"{{\\k{dur_cs}}}" + ass_escape(fix_text(w[0], fixes)))
                if li < len(parts) - 1:
                    segs.append("\\N")
            lead = max(0, int(round((ws[0][1] + offset - max(s, 0)) * 100)))
            text = (f"{{\\k{lead}}}" if lead else "") + "".join(segs).strip()
        else:
            text = "\\N".join(ass_escape(fix_text("".join(w[0] for w in p).strip(), fixes)) for p in parts)
        events.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Sub,,0,0,0,,{text}")
        plain = "\n".join(fix_text("".join(w[0] for w in p).strip(), fixes) for p in parts)
        srt.append((max(s, 0), e, plain))
    return events, srt

def write_srt(path, cues):
    def ts(t):
        ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    with open(path, "w", encoding="utf-8") as f:
        for i, (s, e, t) in enumerate(cues, 1):
            f.write(f"{i}\n{ts(s)} --> {ts(e)}\n{t}\n\n")

def build(input_path, w, h, style="clean", font=None, max_chars=None, lines=2, offset=0.0,
          fixes=(), margin_v=None):
    """Return (header_style_line, events, srt_cues)."""
    items, phrase_level = read_words(input_path)
    words = explode_phrases(items) if phrase_level else split_long_words(items)
    if max_chars is None:
        max_chars = 18 if h > w else 34
        if style == "highlight":
            max_chars = 14 if h > w else 26
    cues = build_cues(words, max_chars, lines)
    events, srt = cue_events(cues, style, max_chars, lines, offset, fixes)
    return sub_style(style, w, h, font, margin_v), events, srt

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--style", default="clean", choices=list(SUB_STYLES))
    ap.add_argument("--font")
    ap.add_argument("--max-chars", type=int)
    ap.add_argument("--lines", type=int, default=2)
    ap.add_argument("--offset", type=float, default=0.0)
    ap.add_argument("--fix", action="append", default=[], help='"wrong=right" text correction')
    ap.add_argument("--srt", help="also write a plain .srt (for YouTube/Facebook upload)")
    a = ap.parse_args()
    w, h = (int(x) for x in a.size.lower().split("x"))
    fixes = [tuple(f.split("=", 1)) for f in a.fix]
    style, events, srt = build(a.input, w, h, a.style, a.font, a.max_chars, a.lines, a.offset, fixes)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(ass_header(w, h, [style]) + "\n".join(events) + "\n")
    if a.srt:
        write_srt(a.srt, srt)
    print(f"{len(events)} cues -> {a.out}")

if __name__ == "__main__":
    main()
