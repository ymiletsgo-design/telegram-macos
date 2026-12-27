#!/usr/bin/env bash
set -euo pipefail
out="${1:?new empty fixture directory}"
mkdir -p "$out"
test -z "$(ls -A "$out")"
ffmpeg -nostdin -v error -f lavfi -i 'testsrc2=size=640x360:rate=30:duration=3' \
  -f lavfi -i 'sine=frequency=997:sample_rate=48000:duration=3' \
  -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac -b:a 96k -movflags +faststart -shortest "$out/video.mp4"
ffmpeg -nostdin -v error -f lavfi -i 'sine=frequency=641:sample_rate=48000:duration=3' \
  -c:a aac -b:a 96k "$out/audio.m4a"
for f in "$out"/*; do ffprobe -v error -show_streams -show_format -of json "$f" > "$f.probe.json"; done
sha256sum "$out/video.mp4" "$out/audio.m4a" > "$out/fixtures.sha256"
