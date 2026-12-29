#!/usr/bin/env bash
# Renders the film to out/: ./render.sh wide (1920x1080) or ./render.sh phone (1080x1350). Takes about 25 minutes.
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  wide) film=Launch ;;
  phone) film=Phone ;;
  *) echo "usage: ./render.sh wide|phone" >&2; exit 2 ;;
esac
node prepare.mjs
node score.mjs
mkdir -p out
# The wall shows pictures of the boards, which are taken first.
tile() { npx remotion render src/index.ts Tile "public/tiles/$1" --props="{\"i\":$1}" --sequence --scale=0.6 --image-format=jpeg --jpeg-quality=95 --image-sequence-pattern="[frame].[ext]" --concurrency=1 --log=error; }
export -f tile
rm -rf public/tiles
seq 0 14 | xargs -P 4 -I{} bash -euo pipefail -c 'tile {}'
npx remotion render src/index.ts "$film" "out/$1-silent.mp4" --muted --codec=h264 --crf=10 --image-format=jpeg --jpeg-quality=97 --concurrency=5 --log=error
ffmpeg -v error -y -i "out/$1-silent.mp4" -i public/score.wav -map 0:v -map 1:a -vf format=yuv420p \
  -c:v libx264 -preset medium -crf 17 -profile:v high -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 256k -movflags +faststart "out/crew-launch-$1.mp4"
