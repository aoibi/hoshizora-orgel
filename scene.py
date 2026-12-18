#!/usr/bin/env python3
# scene.py — 「星空のオルゴール」の場面を作り、render.c に渡して1コマを描く。
#
# 仕組みの要点：
#   ・空は北極星を中心に回る円盤。T 秒で 360/SYM 度だけ回る。
#     星の並びを SYM 回対称にしてあるので、T 秒後の空は最初とまったく同じに見える（＝ループ）。
#   ・メロディの音ひとつにつき「音の星」がひとつある。その星が焚き火の真上（円のいちばん低い所）
#     を通る瞬間に、光のしずくが落ちる。落ちた所から波紋が広がる。
#   ・円盤の上での「角度」が時間、「北極星からの距離」が音の高さ。円盤オルゴールと同じ作り。
import ctypes, math, os, struct, zlib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------- 基本の数 ----------------
T = 24.0                      # ループの長さ（秒）
SYM = 8                       # 空の対称の回数（T 秒で 360/8 = 45 度回る）
SECTOR = 2 * math.pi / SYM
OMEGA = SECTOR / T            # 空の回る速さ（ラジアン/秒）
LAT = math.radians(34.7)      # 北極星の高さ＝その土地の緯度（北緯34.7度）
HC = 1.0                      # カメラの高さ（m）
FOVY = math.radians(74.0)     # 縦の画角
PITCH = math.radians(10.25)   # カメラの上向き角
G_FALL = 6.0                  # しずくの落ちる加速度（本物の 9.8 より少しゆっくり）
FIRE_Z = 7.5                  # 焚き火までの距離（m）
SAND = (6.55, 8.75, 2.9)      # 砂の小島の手前・奥・横幅の半分（m）

# ---------------- メロディ（ここを書き換えると曲が変わる） ----------------
# 音階（MIDI 番号）。低い音ほど手前に落ち、高い音ほど奥に落ちる。
SCALE = [62, 64, 66, 69, 71, 74, 76, 78, 81, 83]      # D4 E4 F#4 A4 B4 D5 E5 F#5 A5 B5
SLOT = 0.5                                             # 1マス = 0.5 秒（全部で 48 マス）
# (何マス目に鳴るか, SCALE の何番目の音か)
MELODY = [(0, 5), (3, 3), (6, 4), (9, 2), (12, 3), (14, 5), (18, 6), (21, 4),
          (24, 5), (27, 7), (30, 6), (33, 3), (36, 4), (38, 0), (42, 2), (45, 3)]


def smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def pitch_geo(p):
    """音の高さ p → 星が真上を通る高さ・落ちる場所までの距離・しずくが生まれる高さ・落ちる時間"""
    f = p / (len(SCALE) - 1)
    elev = math.radians(10.0 + 19.0 * f)
    alpha = math.radians(20.0 - 9.5 * f)           # 落ちる場所を見下ろす角度
    d = HC / math.tan(alpha)
    h0 = HC + d * math.tan(elev)
    return elev, d, h0, math.sqrt(2 * h0 / G_FALL)


NOTES = []                                         # 音ごとの情報
for slot, p in MELODY:
    elev, d, h0, tf = pitch_geo(p)
    tb = slot * SLOT                               # 水面に当たる時刻（＝音が鳴る時刻）
    NOTES.append(dict(tb=tb, p=p, elev=elev, d=d, h0=h0, tf=tf,
                      rho=LAT - elev,              # 北極星からの角度
                      phi=(-math.pi / 2 - OMEGA * (tb - tf)) % SECTOR))  # 円盤の上での角度


# ---------------- 流れ星（空の向きは 方位角・高さ[度] で書く） ----------------
METEORS = [dict(t0=7.6, dur=0.75, a=(-17, 44), b=(-5, 30), I=7.0),
           dict(t0=17.3, dur=0.65, a=(12, 42), b=(21, 29), I=5.5)]


def _azel(az, el):
    az, el = math.radians(az), math.radians(el)
    return (math.sin(az) * math.cos(el), math.sin(el), math.cos(az) * math.cos(el))


def meteors(t):
    out = []
    for m in METEORS:
        u = ((t - m['t0']) % T) / m['dur']
        if u < 1.0:
            tail = 0.5
            out.append((*_azel(*m['a']), *_azel(*m['b']), u * (1 + tail), tail,
                        m['I'] * math.sin(math.pi * u) ** 0.6, math.radians(0.045)))
    return np.array(out, np.float32).reshape(-1, 10)


# ---------------- 焚き火がはぜる時刻（音と火の粉で同じものを使う） ----------------
_rs_pop = np.random.RandomState(21)
POPS = sorted((float(a), float(b)) for a, b in zip(_rs_pop.uniform(0, T, 14), _rs_pop.uniform(0.5, 1.0, 14)))


# ---------------- 星の表（1区画ぶん） ----------------
def make_stars(seed=3, n_trail=700, n_point=1900):
    NR, NPHI = 3100, 1536
    rhomax = math.radians(62.0)
    drho = rhomax / (NR - 1)
    star = np.zeros((NR, NPHI, 3), np.float32)     # 軌跡（またたかない）
    twk = np.zeros((NR, NPHI, 4), np.float32)      # 点の星（またたく）。4つ目は星ごとの番号
    best = np.zeros((NR, NPHI), np.float32)
    ph = np.arange(NPHI) / NPHI * SECTOR

    def stamp(dst, rho_s, phi_s, L, I, col, sig, bead=0.0, sid=None):
        wd = 5 * max(sig, bead)
        r0 = max(0, int((rho_s - wd) / drho)); r1 = min(NR - 1, int((rho_s + wd) / drho) + 1)
        rr = np.arange(r0, r1 + 1) * drho
        a = (phi_s - ph) % SECTOR                  # 星の頭から後ろへ測った角度
        b = SECTOR - a                             # 頭より前
        sr = max(math.sin(rho_s), 1e-3)
        tail = np.where(a <= L, np.exp(-0.5 * a / L) * (1 - smooth((a - 0.6 * L) / (0.4 * L))), 0.0)
        cap = np.exp(-(b * sr) ** 2 / (2 * sig * sig))
        blk = I * np.exp(-(rr - rho_s) ** 2 / (2 * sig * sig))[:, None] * np.maximum(tail, cap)[None, :]
        if bead > 0:                               # 音の星の頭につく光の玉
            dd = np.minimum(a, b) * sr
            blk = blk + I * 1.5 * np.exp(-(rr - rho_s) ** 2 / (2 * bead * bead))[:, None] * np.exp(-dd ** 2 / (2 * bead * bead))[None, :]
        dst[r0:r1 + 1, :, :3] += (blk[..., None] * col[None, None, :]).astype(np.float32)
        if sid is not None:
            m = blk > best[r0:r1 + 1]
            twk[r0:r1 + 1, :, 3][m] = sid
            best[r0:r1 + 1][m] = blk[m]

    rs = np.random.RandomState(seed)
    sig = math.radians(0.026)

    def sample(n):
        rho = np.arccos(1 - rs.rand(n) * (1 - math.cos(rhomax)))
        phi = rs.rand(n) * SECTOR
        mag = 6.3 + np.log10(np.maximum(rs.rand(n), 1e-6)) / 0.45      # 暗い星ほど多い
        w = rs.rand(n)
        col = np.stack([0.55 + 0.40 * w, 0.74 + 0.20 * w, np.ones(n)], axis=1)
        return rho, phi, mag, col

    # 1) 長い軌跡を引く星
    rho, phi, mag, col = sample(n_trail)
    inten = np.minimum(0.19 * 10 ** (-0.4 * (mag - 4.0)), 1.0)
    inten = np.where(rho < math.radians(9), np.minimum(inten, 0.18), inten)  # 北極星のそばは控えめに
    L = np.radians(rs.uniform(13, 34, n_trail))    # 軌跡の長さ（1区画 45 度に対して）
    for i in range(n_trail):
        if rho[i] > math.radians(0.6):
            stamp(star, rho[i], phi[i], L[i], inten[i], col[i], sig)
    # 2) 点に近い星（満天の星。短い尾だけ引いて、またたく）
    rho, phi, mag, col = sample(n_point)
    inten = np.clip(0.26 * 10 ** (-0.4 * (mag - 4.0)), 0.045, 2.2)
    L = np.radians(rs.uniform(0.8, 3.2, n_point))
    ids = rs.rand(n_point)
    for i in range(n_point):
        if rho[i] > math.radians(0.6):
            stamp(twk, rho[i], phi[i], L[i], inten[i], col[i], sig * 1.1, sid=ids[i])
    # 3) 音の星（明るく、頭に玉がつく）
    for nt in NOTES:
        stamp(star, nt['rho'], nt['phi'], math.radians(27), 1.15, np.array([0.70, 0.86, 1.0]), sig * 1.2, bead=math.radians(0.075))
    # 4) 北極星
    rr = np.arange(NR) * drho
    sp = math.radians(0.085)
    star += (5.0 * np.exp(-rr ** 2 / (2 * sp * sp)))[:, None, None].astype(np.float32) * np.array([0.80, 0.90, 1.0], np.float32)
    return star, twk, rhomax


# ---------------- さざ波（正弦波の足し算。どの波も T 秒でちょうど元に戻る） ----------------
WAVE_LONG = 0.0026        # ゆったりしたうねりの傾き（大きいほど映り込みがゆがむ）
WAVE_FINE = 0.0005        # 細かいさざ波の傾き


def make_waves(seed=5, n_long=26, n_fine=14):
    rs = np.random.RandomState(seed)
    lam = np.concatenate([np.exp(rs.uniform(math.log(0.35), math.log(2.6), n_long)),
                          np.exp(rs.uniform(math.log(0.07), math.log(0.22), n_fine))])
    n = n_long + n_fine
    k = 2 * math.pi / lam
    om = np.sqrt(9.81 * k + 7.3e-5 * k ** 3)       # 水の波の速さの式（分散関係）
    om = 2 * math.pi * np.round(om * T / (2 * math.pi)) / T   # T 秒で整数回ゆれるように丸める
    th = math.radians(-20) + rs.normal(0, math.radians(40), n)
    kx, kz = k * np.cos(th), k * np.sin(th)
    s = np.concatenate([np.full(n_long, WAVE_LONG * math.sqrt(2.0 / n_long)),
                        np.full(n_fine, WAVE_FINE * math.sqrt(2.0 / n_fine))])   # 各波の傾きの大きさ
    return dict(kx=kx, kz=kz, k=k, s=s, om=om, ph0=rs.rand(n) * 2 * math.pi)


# ---------------- 波紋の表（1滴が作る輪。半径 × 経過時間） ----------------
def bessj1(x):
    ax = np.abs(x); y = x * x
    small = x * (72362614232.0 + y * (-7895059235.0 + y * (242396853.1 + y * (-2972611.439 + y * (15704.48260 + y * (-30.16036606)))))) \
        / (144725228442.0 + y * (2300535178.0 + y * (18583304.74 + y * (99447.43394 + y * (376.9991397 + y)))))
    z = 8.0 / np.maximum(ax, 1e-9); yy = z * z; xx = ax - 2.356194491
    a1 = 1.0 + yy * (0.183105e-2 + yy * (-0.3516396496e-4 + yy * (0.2457520174e-5 + yy * (-0.240337019e-6))))
    a2 = 0.04687499995 + yy * (-0.2002690873e-3 + yy * (0.8449199096e-5 + yy * (-0.88228987e-6 + yy * 0.105787412e-6)))
    large = np.sqrt(0.636619772 / np.maximum(ax, 1e-9)) * (np.cos(xx) * a1 - z * np.sin(xx) * a2) * np.sign(x)
    return np.where(ax < 8.0, small, large)


RING_DR, RING_DT, RING_TMAX, RING_NR = 0.005, 1 / 60.0, 10.0, 1800


def make_ring_table():
    path = os.path.join(HERE, 'out', 'ring_table_v2.npy')
    if os.path.exists(path):
        return np.load(path)
    k = np.linspace(0.3, 140.0, 2200); dk = k[1] - k[0]
    om = np.sqrt(9.81 * k + 7.3e-5 * k ** 3)
    a = 0.035                                      # しずくが作るくぼみの大きさ（m）
    G = (k * a) ** 2 * np.exp(-(k * a) ** 2 / 2)
    r = np.arange(RING_NR) * RING_DR
    tau = np.arange(int(RING_TMAX / RING_DT) + 1) * RING_DT
    M1 = bessj1(np.outer(r, k)) * (G * k * k * dk)
    M2 = np.cos(np.outer(om, tau))
    tab = -(M1 @ M2)                               # 傾き = 波の高さを半径で微分したもの
    env = np.exp(-tau / 3.6) * (1 - smooth((tau - 7.0) / 3.0))   # 輪は 10 秒で消える
    tab *= env[None, :]
    i2 = int(2.0 / RING_DT)
    tab /= np.abs(tab[:, i2]).max()                # 2 秒後の最大の傾きを 1 にそろえる
    tab = tab.astype(np.float32)
    np.save(path, tab)
    return tab


# ---------------- くり返しのある乱れ（焚き火の形に使う） ----------------
class PNoise:
    """格子の乱数をなめらかにつないだもの。x,y,z のどの向きにも per で元に戻る。"""

    def __init__(self, per, seed):
        self.per = per
        self.g = np.random.RandomState(seed).rand(per[2], per[1], per[0]).astype(np.float32)

    def __call__(self, x, y, z):
        px, py, pz = self.per
        x, y, z = np.broadcast_arrays(np.asarray(x, np.float32), np.asarray(y, np.float32), np.asarray(z, np.float32))
        xi, yi, zi = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32), np.floor(z).astype(np.int32)
        fx, fy, fz = x - xi, y - yi, z - zi
        ux, uy, uz = (f * f * f * (f * (f * 6 - 15) + 10) for f in (fx, fy, fz))
        x0, x1, y0, y1, z0, z1 = xi % px, (xi + 1) % px, yi % py, (yi + 1) % py, zi % pz, (zi + 1) % pz
        g = self.g
        c00 = g[z0, y0, x0] * (1 - ux) + g[z0, y0, x1] * ux
        c01 = g[z0, y1, x0] * (1 - ux) + g[z0, y1, x1] * ux
        c10 = g[z1, y0, x0] * (1 - ux) + g[z1, y0, x1] * ux
        c11 = g[z1, y1, x0] * (1 - ux) + g[z1, y1, x1] * ux
        return (c00 * (1 - uy) + c01 * uy) * (1 - uz) + (c10 * (1 - uy) + c11 * uy) * uz


class FBM:
    """細かさの違う PNoise を重ねたもの"""

    def __init__(self, per, seed, octs=3):
        self.layers = [PNoise((per[0] * 2 ** o, per[1] * 2 ** o, per[2] * 2 ** o), seed + 17 * o) for o in range(octs)]

    def __call__(self, x, y, z):
        tot, amp, s = 0.0, 0.0, 1.0
        for o, n in enumerate(self.layers):
            tot = tot + s * n(x * 2 ** o, y * 2 ** o, z * 2 ** o); amp += s; s *= 0.5
        return tot / amp


# ---------------- 焚き火の絵 ----------------
FW, FH = 420, 540                                 # 1マス 約 0.62cm
FX0, FX1, FY0, FY1 = -1.3, 1.3, 0.0, 3.35
_fx = ((np.arange(FW) + 0.5) / FW * (FX1 - FX0) + FX0).astype(np.float32)
_fy = ((np.arange(FH) + 0.5) / FH * (FY1 - FY0) + FY0).astype(np.float32)
FXg, FYg = np.meshgrid(_fx, _fy)
# 乱れは、縦に 24 マスで元に戻る。1周で 48・72・96 マス流すので、T 秒後にぴったり同じ形になる。
_n_warp = FBM((8, 24, 8), 11, 2)
_n_tong = FBM((8, 24, 8), 23, 3)
_n_fil = FBM((32, 24, 8), 37, 2)
_n_flick = PNoise((72, 1, 1), 5)
# 炎の根もと：(横の位置, 高さ, 根もとの幅, 乱れをずらす量)。大小4本の炎を重ねる
_ROOTS = [(0.02, 1.90, 0.50, 0.0), (-0.36, 1.10, 0.30, 5.3), (0.33, 1.28, 0.32, 9.1), (-0.10, 1.50, 0.34, 13.7)]


def _seg_dist(ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    t = np.clip(((FXg - ax) * vx + (FYg - ay) * vy) / (vx * vx + vy * vy), 0, 1)
    return np.hypot(FXg - (ax + t * vx), FYg - (ay + t * vy)), t


_LOGS = [(-0.66, 0.03, 0.10, 0.52), (-0.44, 0.02, 0.16, 0.58), (-0.16, 0.02, 0.05, 0.63), (0.20, 0.02, -0.08, 0.60),
         (0.46, 0.02, -0.14, 0.56), (0.68, 0.03, -0.06, 0.50), (-0.78, 0.045, 0.30, 0.07), (0.82, 0.04, -0.25, 0.08)]
_log_mask = np.zeros((FH, FW), np.float32); _log_rim = np.zeros((FH, FW), np.float32)
for ax_, ay_, bx_, by_ in _LOGS:
    d_, t_ = _seg_dist(ax_, ay_, bx_, by_)
    m_ = smooth((0.050 - d_) / 0.010)
    _log_mask = np.maximum(_log_mask, m_)
    _log_rim = np.maximum(_log_rim, m_ * smooth((d_ - 0.020) / 0.026) * (0.35 + 0.65 * t_))
_rs_tw = np.random.RandomState(4)                 # 島に生えた枯れ草・小枝（影として見える）
_twig = np.zeros((FH, FW), np.float32)
for _ in range(22):
    x0_ = (1 if _rs_tw.rand() < 0.5 else -1) * _rs_tw.uniform(0.70, 1.24)
    d_, t_ = _seg_dist(x0_, 0.0, x0_ + _rs_tw.uniform(-0.14, 0.14), _rs_tw.uniform(0.08, 0.40))
    _twig = np.maximum(_twig, smooth((0.0075 - d_) / 0.005) * (1 - 0.5 * t_))

_rs_sp = np.random.RandomState(8)
_NB = 120                                         # ふだんの火の粉
_sp = dict(b=_rs_sp.rand(_NB) * T, life=_rs_sp.uniform(1.3, 3.2, _NB), x0=_rs_sp.normal(0, 0.18, _NB),
           v=_rs_sp.uniform(0.8, 1.7, _NB), A=_rs_sp.uniform(0.05, 0.22, _NB), f=_rs_sp.uniform(0.4, 1.1, _NB),
           p=_rs_sp.rand(_NB) * 6.28, drift=_rs_sp.normal(0.03, 0.05, _NB), br=_rs_sp.uniform(0.4, 1.0, _NB))
for pt_, ps_ in POPS:                             # はぜた瞬間に、速い火の粉がまとめて飛ぶ
    n_ = 6
    add = dict(b=np.full(n_, pt_), life=_rs_sp.uniform(0.7, 1.7, n_), x0=_rs_sp.normal(0, 0.10, n_),
               v=_rs_sp.uniform(1.6, 3.0, n_) * ps_, A=_rs_sp.uniform(0.02, 0.10, n_), f=_rs_sp.uniform(0.4, 1.1, n_),
               p=_rs_sp.rand(n_) * 6.28, drift=_rs_sp.normal(0.0, 0.25, n_), br=_rs_sp.uniform(0.9, 1.5, n_))
    for k_ in _sp:
        _sp[k_] = np.concatenate([_sp[k_], add[k_]])


def fire_flicker(t):
    return 0.8 + 0.4 * float(_n_flick(t / T * 72, 0.0, 0.0))


def fire_frame(t):
    """時刻 t の焚き火の絵（明るさ RGB と、薪の不透明度 A）"""
    ph = t / T
    vmax = np.zeros((FH, FW), np.float32); vsum = np.zeros((FH, FW), np.float32)
    for x0, hgt, w0, off in _ROOTS:
        hf = hgt * (0.86 + 0.28 * float(_n_flick(ph * 72 + off * 3.1, 0.0, 0.0)))   # 炎の高さもゆれる
        ix0 = max(0, int((x0 - 0.95 - FX0) / (FX1 - FX0) * FW)); ix1 = min(FW, int((x0 + 0.95 - FX0) / (FX1 - FX0) * FW))
        iy1 = min(FH, int(hf * 1.12 / FY1 * FH))
        X, Y = FXg[:iy1, ix0:ix1], FYg[:iy1, ix0:ix1]
        yy = Y / hf
        warp = (_n_warp(X * 1.3 + off, Y * 0.9 - ph * 48, ph * 24 + off) - 0.5) * 0.9 * (0.08 + yy)
        xw = X - x0 + warp
        width = w0 * np.clip(1 - yy, 0, 1) ** 0.8 + 1e-4                    # 根もとは広く、上ほど細い
        body = np.exp(-1.4 * (xw / width) ** 2) * np.clip(1 - yy * yy, 0, 1)
        tong = _n_tong(xw * 3.0 + off, Y * 1.15 - ph * 72, ph * 32 + off)   # 炎の舌を分ける乱れ
        fl = smooth((body * (0.50 + 1.25 * tong) - 0.30) / 0.22)
        fil = 1 - np.abs(2 * _n_fil(xw * 9.0 + off, Y * 1.25 - ph * 96, ph * 24) - 1)   # 縦に流れる細いすじ
        v = fl * (0.34 + 1.0 * fil ** 2.6) * (1 + 0.55 * np.exp(-(xw / 0.26) ** 2) * np.clip(1 - 1.3 * yy, 0, 1))
        v = (v * smooth(Y / 0.10)).astype(np.float32)                       # 地面のきわは消す
        vsum[:iy1, ix0:ix1] += v
        vmax[:iy1, ix0:ix1] = np.maximum(vmax[:iy1, ix0:ix1], v)
    v = vmax + 0.18 * (vsum - vmax)
    # 明るさ v → 色：弱い所は濃い青、強い所は水色、いちばん強い所だけ白
    rgb = (np.array([0.010, 0.060, 1.0], np.float32)[None, None, :] * (v * 1.15)[..., None]
           + np.array([0.20, 0.52, 1.0], np.float32)[None, None, :] * (np.clip(v - 0.80, 0, None) ** 1.5 * 1.5)[..., None]
           + np.array([1.0, 1.0, 1.0], np.float32)[None, None, :] * (np.clip(v - 1.45, 0, None) ** 2 * 2.5)[..., None])
    # 薪（暗い影。ふちだけ火に照らされる）と、根もとの熾き火
    fl = fire_flicker(t)
    rgb = rgb * (1 - 0.6 * _log_mask[..., None]) + (_log_rim * 0.5 * fl)[..., None] * np.array([0.03, 0.16, 0.9], np.float32)[None, None, :]
    ember = np.exp(-((FXg / 0.36) ** 2 + ((FYg - 0.07) / 0.06) ** 2)) * (0.6 + 0.8 * _n_fil(FXg * 14, FYg * 14, ph * 24))
    rgb += ember[..., None] * np.array([0.25, 0.6, 1.0], np.float32)[None, None, :] * 1.6 * (1 - 0.7 * _log_mask[..., None])
    # 火の粉
    age = (t - _sp['b']) % T
    for i in np.nonzero(age < _sp['life'])[0]:
        a = age[i]; u = a / _sp['life'][i]
        sy = 0.55 + _sp['v'][i] * a * (1 - 0.18 * u)
        sx = _sp['x0'][i] * (1 - 0.5 * u) + _sp['A'][i] * math.sin(6.28 * _sp['f'][i] * a + _sp['p'][i]) * min(a, 1.0) + _sp['drift'][i] * a
        if not (FX0 + 0.05 < sx < FX1 - 0.05 and sy < FY1 - 0.05):
            continue
        br = _sp['br'][i] * (1 - u) ** 1.4 * (0.7 + 0.3 * math.sin(40 * a + i)) * 5.0
        ix, iy = int((sx - FX0) / (FX1 - FX0) * FW), int(sy / FY1 * FH)
        x0, x1, y0, y1 = max(ix - 6, 0), min(ix + 7, FW), max(iy - 6, 0), min(iy + 7, FH)
        g = np.exp(-((FXg[y0:y1, x0:x1] - sx) ** 2 + (FYg[y0:y1, x0:x1] - sy) ** 2) / (2 * 0.011 ** 2))
        rgb[y0:y1, x0:x1] += g[..., None] * br * np.array([0.55, 0.8, 1.0], np.float32)[None, None, :]
    out = np.zeros((FH, FW, 4), np.float32)
    out[..., :3] = rgb * (1 - 0.9 * _twig[..., None])
    out[..., 3] = np.maximum(_log_mask * 0.95, _twig * 0.9)
    return out


# ---------------- C の部品を読み込む ----------------
class CScene(ctypes.Structure):
    _fields_ = [('W', ctypes.c_int), ('H', ctypes.c_int), ('ss', ctypes.c_int),
                ('tanV', ctypes.c_float), ('tanH', ctypes.c_float), ('pitch', ctypes.c_float), ('hc', ctypes.c_float),
                ('lat', ctypes.c_float), ('skyrot', ctypes.c_float), ('sector', ctypes.c_float), ('rhomax', ctypes.c_float),
                ('NR', ctypes.c_int), ('NPHI', ctypes.c_int), ('star', ctypes.c_void_p), ('twk', ctypes.c_void_p),
                ('tphase', ctypes.c_float), ('reflstar', ctypes.c_float),
                ('nm', ctypes.c_int), ('met', ctypes.c_void_p),
                ('nw', ctypes.c_int), ('wav', ctypes.c_void_p),
                ('nd', ctypes.c_int), ('tr', ctypes.c_int), ('dr', ctypes.c_float),
                ('drop', ctypes.c_void_p), ('prof', ctypes.c_void_p),
                ('FW', ctypes.c_int), ('FH', ctypes.c_int),
                ('fx0', ctypes.c_float), ('fx1', ctypes.c_float), ('fy0', ctypes.c_float), ('fy1', ctypes.c_float), ('fz', ctypes.c_float),
                ('fire', ctypes.c_void_p),
                ('halo', ctypes.c_float * 3), ('halo_rx', ctypes.c_float), ('halo_ry', ctypes.c_float), ('halo_y', ctypes.c_float),
                ('nl', ctypes.c_int), ('lit', ctypes.c_void_p),
                ('sand_z0', ctypes.c_float), ('sand_z1', ctypes.c_float), ('sand_hw', ctypes.c_float),
                ('firepos', ctypes.c_float * 3), ('firelight', ctypes.c_float * 3),
                ('zen', ctypes.c_float * 3), ('hor', ctypes.c_float * 3), ('deep', ctypes.c_float * 3)]


_lib = None
_static = {}


def setup():
    global _lib
    if _lib is None:
        _lib = ctypes.CDLL(os.path.join(HERE, 'librender.so'))
        _lib.render.argtypes = [ctypes.POINTER(CScene), ctypes.c_void_p]
        _lib.render.restype = None
        _lib.slopemap.argtypes = [ctypes.POINTER(CScene)] + [ctypes.c_float] * 4 + [ctypes.c_int] * 2 + [ctypes.c_float, ctypes.c_void_p]
        _lib.slopemap.restype = None
        os.makedirs(os.path.join(HERE, 'out'), exist_ok=True)
        _static['star'], _static['twk'], _static['rhomax'] = make_stars()
        _static['wav'] = make_waves()
        _static['ring'] = make_ring_table()
    return _static


RING_AMP = 0.032         # 波紋の強さ（2 秒後の傾き）
DROP_COL = np.array([0.55, 0.80, 1.0])
REFL_STAR = 0.62         # 水に映る星の明るさ（1 で空と同じ）


def events(t):
    """時刻 t に、広がっている波紋と、落ちている最中のしずく・はねた水の粒を並べる"""
    ring = setup()['ring']
    drops, profs, lights = [], [], []
    for i, nt in enumerate(NOTES):
        tau = (t - nt['tb']) % T                   # 当たってからの時間（ループをまたいで数える）
        if tau < RING_TMAX - RING_DT:
            f = tau / RING_DT; i0 = int(f); w = f - i0
            prof = (ring[:, i0] * (1 - w) + ring[:, i0 + 1] * w) * RING_AMP * (0.8 + 0.5 * (1 - nt['p'] / 9.0))
            prof = prof / (1 + np.abs(prof) / 0.9)   # 当たった直後の極端な傾きをおさえる
            drops.append((0.0, nt['d'], min(RING_NR * RING_DR - 0.01, 0.9 * tau + 0.6)))
            profs.append(prof.astype(np.float32))
            if tau < 0.14:                         # 当たった瞬間の小さなきらめき
                k = (1 - tau / 0.14) ** 2
                lights.append((0.0, 0.015, nt['d'], *(DROP_COL * 7 * k), 0.018 + 0.06 * tau, 0))
            if tau < 0.5:                          # はね上がる小さな水の粒（放物線を描いて落ちる）
                rs = np.random.RandomState(100 + i)
                for _ in range(7):
                    vx, vz, vy = rs.uniform(-0.45, 0.45), rs.uniform(-0.45, 0.45), rs.uniform(1.1, 2.3)
                    tmax = 2 * vy / 9.8
                    if tau < tmax:
                        lights.append((vx * tau, vy * tau - 4.9 * tau * tau, nt['d'] + vz * tau,
                                       *(DROP_COL * 3.5 * (1 - tau / tmax) ** 0.7), 0.006, 0))
        u = (nt['tb'] - t) % T                     # 当たるまでの残り時間
        if u < nt['tf']:
            for j in range(34):                    # しずく本体と、その後ろに残る光の尾（細かく並べて1本の線に見せる）
                e = nt['tf'] - u - j * 0.005
                if e < 0:
                    break
                y = nt['h0'] - 0.5 * G_FALL * e * e
                lights.append((0.0, y, nt['d'], *(DROP_COL * (14 if j == 0 else 2.6 * 0.90 ** j)), 0.013 if j == 0 else 0.006, 0))
                if j == 0:                         # しずくのまわりのやわらかい光
                    lights.append((0.0, y, nt['d'], *(DROP_COL * 1.3), 0.05, 0))
    return drops, profs, lights


SKY_ZEN = (0.0024, 0.0052, 0.0185)
SKY_HOR = (0.0060, 0.0170, 0.0520)
DEEP = (0.0005, 0.0014, 0.0045)
FIRE_LIGHT = np.array([0.05, 0.22, 1.0]) * 7.0
HALO = np.array([0.010, 0.050, 0.23])            # 焚き火のまわりの空気の光


def render_hdr(t, W=1080, H=1920, ss=4):
    """時刻 t の1コマ（光の強さのままの絵）"""
    st = setup()
    wv = st['wav']
    wav = np.stack([wv['kx'], wv['kz'], wv['s'] * wv['kx'] / wv['k'], wv['s'] * wv['kz'] / wv['k'],
                    wv['ph0'] - wv['om'] * t, wv['k']], axis=1).astype(np.float32).copy()
    drops, profs, lights = events(t)
    drop = np.array(drops, np.float32).reshape(-1, 3).copy()
    prof = (np.stack(profs) if profs else np.zeros((0, RING_NR), np.float32)).astype(np.float32).copy()
    lit = np.array(lights, np.float32).reshape(-1, 8).copy()
    met = meteors(t)
    fire = fire_frame(t)
    fl = fire_flicker(t)
    S = CScene()
    S.W, S.H, S.ss = W, H, ss
    S.tanV = math.tan(FOVY / 2); S.tanH = S.tanV * W / H; S.pitch = PITCH; S.hc = HC
    S.lat = LAT; S.skyrot = OMEGA * t; S.sector = SECTOR; S.rhomax = st['rhomax']
    S.NR, S.NPHI = st['star'].shape[:2]; S.star = st['star'].ctypes.data; S.twk = st['twk'].ctypes.data
    S.tphase = (t / T) % 1.0; S.reflstar = REFL_STAR
    S.nm = len(met); S.met = met.ctypes.data
    S.nw = len(wav); S.wav = wav.ctypes.data
    S.nd = len(drop); S.tr = RING_NR; S.dr = RING_DR; S.drop = drop.ctypes.data; S.prof = prof.ctypes.data
    S.FW, S.FH = FW, FH; S.fx0, S.fx1, S.fy0, S.fy1, S.fz = FX0, FX1, FY0, FY1, FIRE_Z
    S.fire = fire.ctypes.data
    S.halo = (ctypes.c_float * 3)(*(HALO * fl)); S.halo_rx, S.halo_ry, S.halo_y = 1.1, 1.3, 0.75
    S.nl = len(lit); S.lit = lit.ctypes.data
    S.sand_z0, S.sand_z1, S.sand_hw = SAND
    S.firepos = (ctypes.c_float * 3)(0.0, 0.55, FIRE_Z)
    S.firelight = (ctypes.c_float * 3)(*(FIRE_LIGHT * fl))
    S.zen = (ctypes.c_float * 3)(*SKY_ZEN); S.hor = (ctypes.c_float * 3)(*SKY_HOR); S.deep = (ctypes.c_float * 3)(*DEEP)
    out = np.zeros((H, W, 3), np.float32)
    _lib.render(ctypes.byref(S), out.ctypes.data)
    return out


def slope_image(t, x0, x1, z0, z1, N, M, dth):
    """時刻 t の水面の傾きの地図（Blender に渡す用）。[M][N][4] に (x方向の傾き, 奥行き方向の傾き, 0, 1)"""
    st = setup()
    wv = st['wav']
    wav = np.stack([wv['kx'], wv['kz'], wv['s'] * wv['kx'] / wv['k'], wv['s'] * wv['kz'] / wv['k'],
                    wv['ph0'] - wv['om'] * t, wv['k']], axis=1).astype(np.float32).copy()
    drops, profs, _ = events(t)
    drop = np.array(drops, np.float32).reshape(-1, 3).copy()
    prof = (np.stack(profs) if profs else np.zeros((0, RING_NR), np.float32)).astype(np.float32).copy()
    S = CScene()
    S.hc = HC; S.nw = len(wav); S.wav = wav.ctypes.data
    S.nd = len(drop); S.tr = RING_NR; S.dr = RING_DR; S.drop = drop.ctypes.data; S.prof = prof.ctypes.data
    out = np.zeros((M, N, 4), np.float32)
    _lib.slopemap(ctypes.byref(S), x0, x1, z0, z1, N, M, dth, out.ctypes.data)
    return out


def sparks(t):
    """時刻 t に飛んでいる火の粉の一覧：(横の位置, 高さ, 明るさ, 番号)。焚き火の絵と Blender の両方で使う。"""
    out = []
    age = (t - _sp['b']) % T
    for i in np.nonzero(age < _sp['life'])[0]:
        a = age[i]; u = a / _sp['life'][i]
        sy = 0.55 + _sp['v'][i] * a * (1 - 0.18 * u)
        sx = _sp['x0'][i] * (1 - 0.5 * u) + _sp['A'][i] * math.sin(6.28 * _sp['f'][i] * a + _sp['p'][i]) * min(a, 1.0) + _sp['drift'][i] * a
        br = _sp['br'][i] * (1 - u) ** 1.4 * (0.7 + 0.3 * math.sin(40 * a + i))
        out.append((sx, sy, br, int(i)))
    return out


# ---------------- 仕上げ（にじみ・明るさの圧縮・粒子） ----------------
_bloomK = {}


def post(hdr, frame=0, exposure=1.0):
    hdr = np.nan_to_num(hdr, nan=0.0, posinf=0.0, neginf=0.0)
    H, W, _ = hdr.shape
    sc = H / 1920.0
    pad = int(96 * sc) // 2 * 2
    h2, w2 = (H + 2 * pad) // 2, (W + 2 * pad) // 2
    if (h2, w2) not in _bloomK:                    # にじみ：大きさの違うぼかしを重ねる（半分の大きさで計算して速くする）
        fy = np.fft.fftfreq(h2)[:, None]; fx = np.fft.rfftfreq(w2)[None, :]
        f2 = fx * fx + fy * fy
        K = np.zeros_like(f2)
        for sg, w in ((1.6, 0.16), (4.5, 0.14), (12, 0.14), (32, 0.14), (85, 0.12)):
            K += w * np.exp(-2 * math.pi ** 2 * (sg * sc / 2) ** 2 * f2)
        _bloomK[(h2, w2)] = K.astype(np.float32)
    K = _bloomK[(h2, w2)]
    img = np.empty_like(hdr)
    for c in range(3):
        p = np.pad(hdr[..., c], pad).reshape(h2, 2, w2, 2).mean(axis=(1, 3))
        b = np.fft.irfft2(np.fft.rfft2(p) * K, s=(h2, w2)).astype(np.float32)
        up = np.repeat(np.repeat(b, 2, axis=0), 2, axis=1)
        up = 0.25 * (up + np.roll(up, 1, 0) + np.roll(up, 1, 1) + np.roll(np.roll(up, 1, 0), 1, 1))
        img[..., c] = hdr[..., c] + 0.85 * up[pad:pad + H, pad:pad + W]
    yy, xx = np.mgrid[0:H, 0:W]
    r2 = ((xx - W / 2) / (W / 2)) ** 2 * 0.6 + ((yy - H * 0.55) / (H / 2)) ** 2
    img *= (1 - 0.40 * np.clip(r2, 0, 1.3))[..., None].astype(np.float32)   # 四すみを暗く（まわりの暗さ）
    x = np.maximum(img * exposure, 0)
    x = (x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14)   # 強い光をなめらかに圧縮
    x = np.clip(x, 0, 1) ** (1 / 2.2)
    g = np.random.RandomState(1000 + frame).normal(0, 0.006, (H, W, 1))  # フィルムの粒
    return (np.clip(x + g, 0, 1) * 255 + 0.5).astype(np.uint8)


def write_png(path, img8):
    H, W, _ = img8.shape
    raw = b''.join(b'\x00' + img8[y].tobytes() for y in range(H))

    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))
