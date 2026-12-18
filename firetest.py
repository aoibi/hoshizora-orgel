#!/usr/bin/env python3
# firetest.py — 焚き火の絵だけを、時刻をずらして横に並べる（炎の形を直すときの確認用）
import sys, time
import numpy as np
import scene

times = [float(a) for a in sys.argv[1:]] or [0.0, 0.2, 6.0, 13.1]
tiles = []
t0 = time.time()
for t in times:
    f = scene.fire_frame(t)[:390][::-1]               # 地面から約 2.4m ぶんを取り、上下を返す（行0が地面）
    tiles.append(f[..., :3] + (1 - f[..., 3:4]) * np.array([0.004, 0.012, 0.04]))
print(f'fire_frame {(time.time() - t0) / len(times):.2f}s/枚')
img = np.concatenate(tiles, axis=1).astype(np.float32)
scene.setup()
scene.write_png('out/firetest.png', scene.post(img, 0))
print('out/firetest.png', img.shape)
