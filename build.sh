#!/usr/bin/env bash
# render.c を、Python から呼べる部品（librender.so）にする。render.c を直したら、これを実行する。
set -e
cd "$(dirname "$0")"
gcc -O3 -march=native -ffast-math -fopenmp -shared -fPIC -o librender.so render.c -lm
echo "built librender.so"
