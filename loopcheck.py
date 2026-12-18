#!/usr/bin/env python3
# loopcheck.py — つなぎ目の確認：時刻 0 の絵と、時刻 T（1周後）の絵が同じかを数字で比べる。
import numpy as np
import scene

scene.setup()
a = scene.render_hdr(0.0, 270, 480, 2)
b = scene.render_hdr(scene.T, 270, 480, 2)
c = scene.render_hdr(scene.T / 2, 270, 480, 2)
print('t=0 と t=T の差（最大）      :', float(np.abs(a - b).max()))
print('参考：t=0 と t=T/2 の差（最大）:', float(np.abs(a - c).max()))
print('絵の明るさの最大              :', float(a.max()))
