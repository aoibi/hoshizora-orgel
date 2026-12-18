#!/usr/bin/env python3
# still.py — 1枚だけ描いて PNG にする。 例： python3 still.py 5.3 540 960 3 out/still.png
import sys, time
import scene

t = float(sys.argv[1]) if len(sys.argv) > 1 else 5.3
W = int(sys.argv[2]) if len(sys.argv) > 2 else 540
H = int(sys.argv[3]) if len(sys.argv) > 3 else 960
ss = int(sys.argv[4]) if len(sys.argv) > 4 else 3
out = sys.argv[5] if len(sys.argv) > 5 else 'out/still.png'
t0 = time.time(); scene.setup(); t1 = time.time()
hdr = scene.render_hdr(t, W, H, ss); t2 = time.time()
scene.write_png(out, scene.post(hdr, 0)); t3 = time.time()
print(f'setup {t1 - t0:.1f}s  render {t2 - t1:.2f}s  post {t3 - t2:.2f}s  -> {out}')
