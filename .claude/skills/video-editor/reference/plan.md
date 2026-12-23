# Edit plan format (`edit.py`)

Paths are relative to the plan file. Times are seconds (`12.5`) or `"mm:ss.s"` / `"h:mm:ss"`.

```json
{
  "output": "final.mp4",
  "format": "16:9",            // 16:9 | 9:16 | 1:1 | 4:5 | 4:3
  "resolution": 1080,          // short side in px (720, 1080, 1440, 2160)
  "fps": 30,
  "platform": "youtube",       // sets loudness: youtube/facebook/tiktok/instagram/line -14, podcast -16, broadcast -23
  "quality": "high",           // master (crf 14) | high (18) | web (21) | small (24)
  "fade_in": 0.5, "fade_out": 1.0,   // from/to black, picture and sound

  "clips": [ CLIP, ... ],      // in timeline order
  "titles": [ TITLE, ... ],    // timed on the final timeline (start/end or start/dur)
  "subtitles": SUBTITLES,
  "music": MUSIC or [MUSIC, ...],
  "audio_tracks": [ TRACK, ... ],   // voice-over, sound effects: mixed with the voice, music ducks under them
  "audio": {"clean": "light", "loudness": -14, "true_peak": -1.5, "voice_volume": 1.0, "duck_ratio": 8},
  "logo": {"src": "logo.png", "pos": "tr", "scale": 0.1, "opacity": 0.85, "margin": 0.04, "start": 0, "end": null},
  "thumbnail": {"at": 12.0, "text": "หัวข้อใหญ่", "sub": "บรรทัดรอง", "color": "FFE066",
                "font": "Kanit", "size": 0.13, "pos": "bottom", "out": "thumbnail.jpg", "image": null}
}
```

## CLIP

Video: `{"src": "raw/a.mp4", ...}`. Photo: `{"image": "raw/p.jpg", "dur": 4, ...}` (slow push-in by default).

| key | meaning |
|---|---|
| `in`, `out` | trim points in the source |
| `keep` | `[[s,e],[s,e],...]` source ranges to keep, in order (manual jump cuts); replaces in/out |
| `remove_silence` | `true` or `{"threshold": "-35dB", "min": 0.6, "pad": 0.15}`: drop pauses longer than `min` |
| `speed` | 0.25-4 (audio pitch kept). With `"smooth_slowmo": true`, slowed clips get motion-interpolated in-between frames (slow to render: ~1 min per 5 s) |
| `volume` | clip audio gain (1 = as is); `mute: true` to silence it |
| `fit` | `crop` (fill, crop edges), `blur` (fit inside, blurred copy behind), `pad` (black bars). Default: crop if the shape is close to the output's, else blur; crop when `focus_x`/`focus_y` is set |
| `focus_x`, `focus_y` | 0-1, where to keep when cropping (0 = left/top). Vertical from horizontal: put it on the speaker. `[from, to]` pans smoothly across the clip (e.g. `[0.08, 0.92]` sweeps a wide photo left to right); photos that move are rendered at 3x and scaled down, so motion is smooth |
| `zoom` | `true` (1.0→1.12) or `{"from": 1.0, "to": 1.15, "x": 0.5, "y": 0.4}`; from = to gives a static punch-in |
| `color` | preset: `natural bright warm golden cool cinematic soft vintage bw faded`, or a `.cube` LUT path, or `{"preset":"warm","brightness":0.02,"contrast":1.05,"saturation":1.1,"gamma":1.0,"warmth":0.3,"lut":"x.cube","vignette":true,"sharpen":true}` |
| `stabilize` | `true`: two-pass vid.stab (shaky handheld) |
| `denoise` | `true`: video noise reduction (dark/low-light footage) |
| `sharpen` | `true` |
| `transition` | into the NEXT clip: `"cut"` (default), or `{"type": "dissolve", "dur": 0.5}`. Types: `fade dissolve fadeblack fadewhite wipeleft wiperight wipeup wipedown slideleft slideright slideup slidedown circleopen circleclose radial smoothleft smoothright smoothup smoothdown zoomin pixelize hblur distance` (any ffmpeg xfade name) |
| `titles` | `[TITLE]` with `at` (seconds from this clip's start on the timeline) and `dur` |
| `transcript` | words JSON (ElevenLabs) or SRT for THIS source file; it is remapped through the trims, silence cuts and speed automatically |

HDR phone footage (HLG/PQ) is tone-mapped to SDR automatically. Rotation metadata is applied.

## TITLE

`{"text": "...", "sub": "second line", "style": "title", "start": 0, "end": 3}`
(in a clip: `"at"` and `"dur"` instead of start/end)

| style | look |
|---|---|
| `title` | centred, Prompt SemiBold, soft shadow; opening title |
| `big` | very large Kanit Bold with heavy outline; hooks for shorts |
| `quote` | centred Sarabun; teachings, quotes |
| `lower` | bottom-left boxed name tag; `sub` for role/temple |
| `caption` | top boxed note |
| `end` | closing card text |

Options: `pos` (`"top"|"center"|"bottom"` or `[x, y]` fractions), `font`, `size` (fraction of
short side, e.g. 0.08, or px), `color` (`"FFE066"`), `fade_in`/`fade_out` (s),
`animate` (`"rise"` or `"pop"`), `sub_size` (fraction of short side for the second line).
`fade_in: 0` on the first title so it shows on frame one (TikTok/Reels feed and cover). Use `\n` in text for a line break.

## SUBTITLES

```json
{"src": "raw/talk.words.json", "style": "box", "lines": 2, "max_chars": 34,
 "offset": 0, "font": "Sarabun", "margin_v": null, "fix": ["ทำมะ=ธรรม", "สะติ=สติ"]}
```

- Set `transcript` on clips (best: follows every cut), or `src` timed on the final timeline
  (e.g. a transcript of `.work/joined.mkv` made after `--only-join`), or an `.srt`.
- `style`: `clean` (white, outline), `box` (white on dark box), `highlight` (word-by-word
  yellow, for shorts), `minimal`.
- An `.srt` copy is written next to the output for uploading to YouTube/Facebook.

## MUSIC

`{"src": "music/calm.mp3", "volume": 0.18, "duck": true, "start": 0, "end": null, "offset": 0, "loop": true, "fade_in": 1.5, "fade_out": 3}`
`start`/`end` are on the timeline; `offset` is where to start inside the song. Several entries
can play different songs in different sections.

## TRACK (voice-over, sound effects)

`{"src": "vo/line1.mp3", "at": 12.0, "in": 0, "out": null, "volume": 1.0, "fade_in": 0, "fade_out": 0}`

## STICKERS (the narrator, cut-outs)

`"stickers": [{"src": "../_narrator/tell.png", "start": 0, "end": 6.2, "x": 0.1, "y": 0.80, "h": 0.135, "rise": true, "bob": 0.003}]`
`x` = centre, `y` = bottom edge, `h` = height, all as fractions of the frame; `rise` slides it up on entry,
`bob` is a slow float (fraction of the height, 0 = still). Drawn above the logo and under titles and subtitles.

## Outputs

- `output` (H.264 High, yuv420p, BT.709, AAC 256k, faststart), `.srt` next to it, thumbnail
- `.work/`: cached clips, `joined.mkv`, `timeline.json` (clip start times on the timeline),
  `overlay.ass`. Delete `.work` to force a full re-render.
