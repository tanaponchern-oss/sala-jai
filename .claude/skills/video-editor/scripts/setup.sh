#!/usr/bin/env bash
# Installs everything the video-editor skill needs. Safe to run again.
set -u
need_apt=0
fc-list :lang=th family | grep -q "Noto Sans Thai" || need_apt=1
command -v sox >/dev/null || need_apt=1
command -v ffmpeg >/dev/null || need_apt=1
if [ "$need_apt" = 1 ]; then
  apt-get update -q >/dev/null 2>&1
  apt-get install -y -q ffmpeg sox fonts-thai-tlwg fonts-noto-core >/dev/null 2>&1
fi

python3 -W ignore -c "import pydub, cv2, pythainlp, scenedetect, librosa" 2>/dev/null || \
  pip3 install -q pydub audioop-lts opencv-python-headless pythainlp scenedetect librosa numpy pillow 2>&1 | grep -v -E "WARNING|dependency" || true
python3 -c "import sherpa_onnx, soundfile" 2>/dev/null || pip3 install -q sherpa-onnx soundfile 2>&1 | grep -v -E "WARNING|dependency" || true
command -v auto-editor >/dev/null || pip3 install -q auto-editor 2>&1 | grep -v WARNING || true

# Thai display fonts (SIL Open Font License) from Google Fonts' GitHub repo.
dir="$HOME/.local/share/fonts/thai"
mkdir -p "$dir"
for f in sarabun/Sarabun-Regular sarabun/Sarabun-SemiBold sarabun/Sarabun-Bold \
         kanit/Kanit-Regular kanit/Kanit-Medium kanit/Kanit-Bold \
         prompt/Prompt-Regular prompt/Prompt-SemiBold prompt/Prompt-Bold \
         mitr/Mitr-Regular mitr/Mitr-Medium chakrapetch/ChakraPetch-Bold; do
  [ -s "$dir/$(basename "$f").ttf" ] || curl -sfL -o "$dir/$(basename "$f").ttf" \
    "https://raw.githubusercontent.com/google/fonts/main/ofl/$f.ttf" || echo "font download failed: $f"
done
fc-cache -f >/dev/null 2>&1

# RNNoise speech-denoise model for ffmpeg's arnndn filter (used by audio clean "strong")
rnn="$HOME/.local/share/arnndn/std.rnnn"
mkdir -p "$(dirname "$rnn")"
[ -s "$rnn" ] || curl -sfL -o "$rnn" \
  "https://raw.githubusercontent.com/richardpl/arnndn-models/master/std.rnnn" || echo "rnnoise model download failed"

ok=1
for c in ffmpeg ffprobe auto-editor; do command -v "$c" >/dev/null || { echo "missing: $c"; ok=0; }; done
python3 -W ignore -c "import pydub, cv2, pythainlp" 2>/dev/null || { echo "missing: python libs"; ok=0; }
fc-list | grep -q Sarabun || { echo "missing: Thai fonts"; ok=0; }
[ "$ok" = 1 ] && echo "video-editor: ready"
