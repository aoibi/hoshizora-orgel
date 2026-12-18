#!/usr/bin/env bash
# 確認用：動画の中身（長さ・音の有無）と、指定した時刻のコマを横に並べた画像を作る。
#   例： ./chk.sh out/preview.mp4 out/strip.png 0.5 0.8 1.0 1.2
set -e
cd "$(dirname "$0")"
v=$1; o=$2; shift 2
ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,r_frame_rate,duration,nb_frames -of csv=p=0 "$v"
tmp=$(mktemp -d); i=0
for t in "$@"; do
  ffmpeg -loglevel error -y -ss "$t" -i "$v" -frames:v 1 "$tmp/$(printf %02d $i).png"; i=$((i+1))
done
ffmpeg -loglevel error -y -i "$tmp/%02d.png" -vf "tile=${i}x1" "$o"
rm -f "$tmp"/*.png; rmdir "$tmp"; echo "$o"    # 自分で作った一時ファイルだけを消す（フォルダごとの削除はしない）
