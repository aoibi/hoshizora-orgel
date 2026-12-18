#!/usr/bin/env bash
# 本番（1080×1920・24秒）を、6秒ずつ4区間に分けて描く。途中で止まっても、できた区間は残る。
#   ./final.sh seg 0     … 0 番目の区間（0〜6秒）を描く。1,2,3 も同じ。すでにあれば飛ばす。
#   ./final.sh join      … 4区間をつなぎ、音（out/loop.wav）を合わせて out/hoshizora_orgel_v2.mp4 にする。
#   ./final.sh all       … 全部を続けて行う（25分ほど）。
set -e
cd "$(dirname "$0")"
W=1080; H=1920; SS=4; FPS=30; CRF=20; SEG=6
seg() {
  f="out/seg_$1.mp4"
  if [ -s "$f" ]; then echo "skip $f"; return; fi
  python3 anim.py $W $H $SS $FPS "$f.part.mp4" $SEG $CRF $(( $1 * SEG ))
  mv "$f.part.mp4" "$f"; echo "made $f"
}
join() {
  : > out/seg_list.txt
  for i in 0 1 2 3; do echo "file 'seg_$i.mp4'" >> out/seg_list.txt; done
  ffmpeg -y -loglevel error -f concat -safe 0 -i out/seg_list.txt -i out/loop.wav -c:v copy -c:a aac -b:a 256k -shortest -movflags +faststart out/hoshizora_orgel_v2.mp4
  ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,r_frame_rate,duration,nb_frames -of csv=p=0 out/hoshizora_orgel_v2.mp4
  ls -la out/hoshizora_orgel_v2.mp4
}
case "$1" in
  seg) seg "$2" ;;
  join) join ;;
  all) for i in 0 1 2 3; do seg $i; done; join ;;
  *) echo "usage: ./final.sh seg N | join | all" ;;
esac
