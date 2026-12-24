---
name: video-editor
description: Edit the user's footage into a finished video, end to end, picture and sound. Use whenever the user sends clips, photos or audio to edit, or asks to cut, trim, join, reframe (16:9 / 9:16 / 1:1), subtitle (Thai or English), add titles, lower thirds, music, logo, transitions, colour, clean up voice, make a YouTube/TikTok/Reels/Facebook version, a thumbnail, or a short from a long talk.
---

# Video editor

You are the editor. The user (Thai-speaking, often editing dhamma talks and content for ศาลาใจ)
hands over raw footage and expects a finished, polished video back, with no editing on their side.
Talk to them in Thai, plainly. Make the creative calls yourself; ask only about things only they
know (who is speaking, spellings of names, which platform, how long).

## 0. Get ready (every new container)

```
bash .claude/skills/video-editor/scripts/setup.sh      # prints "video-editor: ready"
```

Installs: ffmpeg + sox, Python libs (PyThaiNLP, OpenCV, PySceneDetect, librosa, pydub),
auto-editor, Thai fonts (Sarabun, Kanit, Prompt, Mitr, Chakra Petch, Noto Sans Thai, TLWG),
and the RNNoise speech model. No GPU; 4 CPUs: 1080p renders at roughly 3-4x real time.

Work in `video-projects/<project>/` (git-ignored, and the user can open files there in the app).
Put the user's files in `video-projects/<project>/raw/`. Never commit footage.

## 1. Look before cutting

```
python3 -W ignore .claude/skills/video-editor/scripts/inspect.py raw/* --out inspect
```

Gives resolution and orientation, fps, HDR, loudness, silent stretches and scene cuts, and a
contact sheet per clip (`inspect/<name>_sheet.jpg`). **Read the contact sheets with the Read
tool**: that is how you see the footage. For a closer look at a moment:
`ffmpeg -ss 12.5 -i raw/x.mp4 -frames:v 1 -q:v 3 look.jpg`, then Read it.

Then tell the user in a few lines what you have and what you plan (story order, length,
format, style). For a short simple job, just go ahead.

## 2. Know what is said (transcript)

Needed for subtitles, and for choosing the best lines when cutting a talk down.

- **Local Whisper turbo, free** (`scripts/thai_voice.py`, sherpa-onnx, model fetched from
  GitHub on first use, ~600 MB): `thai_voice.py words raw/talk.mp4 raw/talk.words.json` gives
  timed phrases that `subs.py` and the plan's `transcript` read directly. `thai_voice.py asr FILE`
  prints plain text. Thai accuracy is good but not perfect: read it and fix names with `fix`.
- **ElevenLabs Scribe** (connector, better Thai, costs credits; check `account_get_usage`
  first). It reads only a file attached to the chat or a direct https URL:
  `creative_create_flow` → `creative_attach_reference_file` (host fills `file`) →
  `creative_transcribe_audio` (`eleven_scribe_v1`, `connect_from`) → poll
  `creative_get_flow_run_status`, save `words` to `raw/<clip>.words.json`. Never call twice.
- The Hugging Face CDN (`us.aws.cdn.hf.co`) is not allowed and the user declined it; don't ask.
- **The user's own script** or an SRT they give: use it directly.

## 2b. Voice-over

Best first: the user's own recorded voice (most natural on TikTok; clean it with
`audio.clean`), then ElevenLabs `creative_generate_speech` when credits allow (~1 credit per
character; check `account_get_usage`), then the free local Thai voice:
`thai_voice.py tts script.txt vo/` (one line per shot; picks the best of 4 takes by
listening back with Whisper; prints a score per line, rewrite lines under ~0.85). It sounds
synthetic, 16 kHz, and its licence is non-commercial (MMS, CC BY-NC 4.0): tell the user.
Build the edit around the voice: each shot = lead 0.35 s + line length + 0.4 s tail; put each
line in `audio_tracks` at its shot start + lead, clip ambience at `volume` 0.3, and a subtitle
cue per line (the voice can misread, the text must be right). Example generator:
`video-projects/huachaitao-tiktok/make_plans.py` (git-ignored; copy the idea, not the file).
Clips shorter than their line: slow them with `speed` + `"smooth_slowmo": true` (motion
interpolation); longer ones: trim, never speed up walking footage.

**The user records their own voice:** first send a read-along draft (the cut, with each script
line numbered on screen and sample sound effects) plus the script, and ask for one file: each
line read once, about 2 s of silence between lines, a retake by re-reading the whole line,
5 s of room silence at the start. Then split it at the pauses (`silencedetect`), keep the last
good take of each line (check with `thai_voice.py asr`), clean it, and re-time the shots to the
real line lengths. They need not match the draft's timing. Example: `video-projects/kanda-tiktok/make_plans.py`
(`draft` / `final` modes).

**Sound effects:** `scripts/sfx.py sfx/` synthesises whoosh, whoosh_short, riser, chime, ching
(coins), pop, bell (temple), click. Add them as `audio_tracks` at a cut (-0.2 s) or on a key
word, volume 0.3-0.5; 4-8 in a one-minute short, never one on every cut.

Check Thai spelling of names and Pali terms in the transcript (e.g. ธรรม, สติ, พระมหาธนพล
กุสลฏฺฐายี, วัดสุทัศนเทพวราราม) and fix them with the subtitle `fix` list.

## 3. Write the plan, render a preview, look, refine

Write `video-projects/<project>/plan.json`. Full format: `reference/plan.md`.

```
python3 -W ignore .claude/skills/video-editor/scripts/edit.py plan.json --preview --stills 2,15,40
```

`--preview` renders a fast 540p draft; `--stills` saves frames from the result into `stills/`.
Read the stills and check: framing, text not covering faces, Thai text shaping, subtitle timing,
titles readable on that background. Listen with numbers: re-run `inspect.py` on the output for
loudness (target -14 LUFS for online, true peak under -1 dBTP). Clips are cached, so
re-rendering after a titles or music change is quick.

Then the final render (no `--preview`), and send it with SendUserFile. Also send the `.srt`
(written next to the video when there are subtitles) and the thumbnail, if any.

If the user's file is larger than the chat accepts, say so and offer a shorter or lighter
version (`"quality": "web"` or `"small"`), or split it into parts.

## Editing judgement (what makes it good)

- **Hook first.** Social: the strongest line or image in the first 2 seconds, big title
  (`style: big`, `animate: pop`). YouTube: a short cold open, then the title.
- **Cut the air.** `remove_silence` on talking footage (min 0.5-0.7 s, pad 0.12-0.2 s). For a
  calm dhamma talk keep it gentle (min 0.9, pad 0.25): pauses are part of the teaching.
- **Jump cuts** of the same shot: alternate `zoom` (e.g. 1.0→1.0 then 1.12→1.12) so the cut
  feels deliberate.
- **Transitions**: mostly cuts. `dissolve` for a change of place or time, `fadeblack` for a
  change of topic. Fancy wipes rarely.
- **Music** under speech at 0.12-0.2 with `duck: true`; louder (0.35-0.5) where nobody
  speaks. Calm, non-lyrical music for dhamma content. Use only music the user supplies or owns
  the rights to (copyrighted songs get videos muted or blocked on YouTube/Facebook).
- **Subtitles** on for nearly everything (most social video is watched muted). `box` or
  `clean` for talks, `highlight` (word by word) for shorts. 1-2 lines, at most about 34 visible
  Thai characters per line for 16:9, 18 for 9:16.
- **Vertical from horizontal**: `fit: crop` with `focus_x` on the speaker (read the contact
  sheet to find where they stand); `fit: blur` when the whole frame matters.
- **Colour**: `natural` or `warm` for people; `golden` for temple and outdoor scenes; keep skin
  natural. Never stack heavy looks.
- **Audio**: `clean: light` for good mics, `medium` for phone audio, `strong` for noisy rooms
  (check that it doesn't sound robotic).
- **Tone for ศาลาใจ content**: gentle, unhurried, respectful. No flashy effects over a monk
  teaching. Lower third with the speaker's name and temple when they first appear.
- **TikTok/Reels safe zone** (1080x1920): keep text between y 0.15 and 0.72 of the height
  and away from the right edge around y 0.45-0.85 (buttons); the bottom 18% is covered by the
  caption and username. Photo slideshows: 2.4-3.8 s a shot, alternate zoom in/out, pan wide
  shots with `focus_x: [a, b]`, title from frame one. No audio needed when the user adds music in the app.
- Length guide: TikTok/Reels 30-90 s; YouTube Shorts ≤ 60 s; YouTube main 5-15 min;
  Facebook 1-3 min.

## The narrator is in every clip (owner's standing rule)

The owner's cartoon stickers are the narrator of the channel มหาเฉินเล่าเรื่อง. Put them in **every** clip and
**never ask the owner for the picture again**. This repository is public, so the pictures are not in it. They
are in `video-projects/_narrator/` when the container still has them; otherwise fetch them from the owner's
private artifact "ตัวผู้เล่า มหาเฉินเล่าเรื่อง", slug `7a9a99d2-d7ec-4e45-9769-53ffd21f1d19`: claude-artifacts
`read_file` with `paths: ["tell.png","wave.png","sadhu.png","read.png","great.png"]`, then copy the saved
files (the result gives their paths) into `video-projects/_narrator/`.

- Poses: `tell` (points, tells the story), `wave` (greeting, a new place), `sadhu` (palms together: before
  sacred images, closing), `read` (facts, how to get there), `great` (inviting, encouraging).
- **Credit badge with the face** top left all through, plus an end card:
  `scripts/badge.py --narrator ../_narrator --tag "place · province" --bg raw/p01.jpg` writes `credit.png`
  (plan `logo`, pos `tl`, scale 1.0, opacity 1.0, `margin` 0) and `endcard.jpg` (last clip, about 2 s; end
  logo and stickers there). The badge sits tight in the corner, y 0.10 to 0.16, just under TikTok's menu.
- **Standing narrator**: plan `stickers`, one entry per line of the script, pose matched to the line. The owner
  wants the picture clear: keep the figure small and tucked into the bottom-left corner (h 0.135, bottom y 0.80,
  left edge about 14 px in), just above TikTok's caption. Same spot all through; only the pose changes.
  Never cover a Buddha image, a face, or a sign the line talks about.
- **Titles** at y 0.215, about 3 s each and then gone, so the view stays open (lower if a face is there).
- **Voice**: the owner either records it or asks for their cloned voice "Chern" (ElevenLabs). When asked, make the whole
  script in one `eleven_v4` run with `[long pause]` between lines, two takes, split at the pauses, transcribe
  every line (`thai_voice.py asr`) and take the clearer take per line.
- New sticker art: put it in `_narrator/orig/`, run `scripts/cut_sticker.py` there, republish the artifact.

## Every delivery comes with a caption (owner's standing rule)

Whenever a finished clip is sent to the owner, send a ready-to-paste **TikTok caption with hashtags**
in the same reply (also fine to save it as `out/<name>_caption.txt`). Thai, gentle voice, no hype:
1-2 short opening lines that hook, 1-3 lines of the key facts from the clip (check them), one line
inviting save/share, then **exactly 5 hashtags** (TikTok takes no more; the owner's rule): the channel tag
`#มหาเฉินเล่าเรื่อง`, the place, one broad topic tag, and for clips about Japan 2 in Japanese (e.g. `#長谷寺`
`#奈良`) so people there find it too. Keep it short (about 700 characters at most; TikTok allows far more). Also for drafts
and extra versions if the owner is likely to post them.

## Other tools at hand

- ffmpeg directly, for anything the plan doesn't cover: `reference/recipes.md`.
- `auto-editor raw/x.mp4 --margin 0.2s` gives a quick silence-cut file, if the plan's own
  `remove_silence` isn't enough.
- ElevenLabs connector: voice-over (`creative_generate_speech`, voice from
  `creative_list_voices`), images and short video clips for B-roll, and possibly music or sound
  effects (check `creative_get_flow_node_types`). These use the user's credits: say what you'll
  generate first. A generation's download link goes into `audio_tracks` / `clips` after you
  fetch it into `raw/`.
- Canva connector: designed thumbnails or end cards in the user's brand, if they want them.
