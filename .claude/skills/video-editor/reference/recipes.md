# ffmpeg recipes for jobs outside the plan

Always `-hide_banner -v error`. Re-encode H.264 with `-c:v libx264 -crf 18 -preset medium -pix_fmt yuv420p -c:a aac -b:a 256k -movflags +faststart`.

## Look and measure
- Frame at time: `ffmpeg -ss 75.2 -i in.mp4 -frames:v 1 -q:v 3 f.jpg`
- Frames every 2 s as a sheet: `ffmpeg -i in.mp4 -vf "fps=1/2,scale=480:-2,tile=5x4" -frames:v 1 sheet.jpg`
- Loudness: `ffmpeg -i in.mp4 -af ebur128=peak=true -f null - 2>&1 | grep -A12 Summary`
- Waveform picture: `ffmpeg -i in.mp4 -filter_complex "showwavespic=s=1600x300:split_channels=1" -frames:v 1 wave.png`
- Audio level over time: `ffmpeg -i in.mp4 -af "astats=metadata=1:reset=48000,ametadata=print:key=lavfi.astats.Overall.RMS_level" -f null - 2>&1 | grep RMS`
- Clap/sync point between two cameras: compare `showwavespic` images or cross-correlate with librosa.

## Picture
- Freeze frame 2 s at 10 s: `-vf "tpad=stop_mode=clone:stop_duration=2"` on a clip trimmed to end at 10 s, then join.
- Reverse (short clips): `-vf reverse -af areverse`
- Smooth slow motion from 30 fps: `-vf "minterpolate=fps=60:mi_mode=mci,setpts=2*PTS"`
- Picture-in-picture: `[0][1]overlay=W-w-40:H-h-40` after `[1]scale=iw/3:-1`
- Side by side: `[0][1]hstack` (same heights)
- Blur a face/plate region over 5-9 s: `[0]split[a][b];[b]crop=200:200:600:300,boxblur=20[bl];[a][bl]overlay=600:300:enable='between(t,5,9)'`
- Green screen: `[1]chromakey=0x00FF00:0.12:0.08[fg];[0][fg]overlay`
- Speed ramp: split into segments with different `setpts`, join.
- Text with drawtext (simple, no Thai shaping guarantees; prefer ASS via the plan's titles).
- Rotate a sideways clip: `-vf transpose=1` (clockwise) or `transpose=2`.
- Deinterlace old camcorder footage: `-vf bwdif`.
- Letterbox to cinematic 2.39: `-vf "crop=iw:iw/2.39"` then pad back to 16:9.

## Sound
- Extract audio for transcription: `ffmpeg -i in.mp4 -vn -ac 1 -ar 16000 -c:a pcm_s16le speech.wav`
- Remove hum (50 Hz mains in Thailand): `-af "bandreject=f=50:w=4,bandreject=f=100:w=4,bandreject=f=150:w=4"`
- Remove clicks: `-af adeclick`
- Voice EQ (warmth + presence): `-af "equalizer=f=150:t=q:w=1:g=2,equalizer=f=3500:t=q:w=1.2:g=3,equalizer=f=300:t=q:w=1.5:g=-2"`
- Room echo reduction is limited in ffmpeg; `afftdn` + gating (`agate=threshold=0.02`) helps a bit.
- Temple bell / ambience bed: a TRACK at low volume (0.1-0.2) with fades.
- Change pitch without speed: `-af rubberband=pitch=1.06`
- Swap or fix one-sided mic audio: `-af "pan=stereo|c0=c0|c1=c0"` (left to both).

## Delivery
- Compress for LINE / messaging (about 25 MB/min to ~8): `-crf 26 -preset slow -vf scale=-2:720 -b:a 128k`
- GIF preview: `ffmpeg -ss 5 -t 4 -i in.mp4 -vf "fps=12,scale=480:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" out.gif`
- Audio-only (podcast): `ffmpeg -i final.mp4 -vn -af loudnorm=I=-16:TP=-1.5 -c:a libmp3lame -b:a 160k talk.mp3`
- Burn existing SRT: `-vf "subtitles=subs.srt:force_style='FontName=Sarabun,FontSize=22,Outline=2'"`
- Soft subtitles in MP4: `-i subs.srt -c:s mov_text -metadata:s:s:0 language=tha`
- Chapters for YouTube: list `0:00 บทนำ` lines in the description (first at 0:00, each ≥ 10 s).
- Split into parts of 10 min: `-f segment -segment_time 600 -reset_timestamps 1 -c copy part%02d.mp4`
