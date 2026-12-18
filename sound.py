#!/usr/bin/env python3
# sound.py — 音を計算で作る（録音や素材は使わない）。 out/loop.wav に T 秒ぶんを書き出す。
#
# 入っている音：
#   1) メロディ … 星が水面に当たる時刻に鳴る、澄んだ鐘のような音＋水滴の「ぽちゃ」
#   2) 焚き火   … 細かいぱちぱち／はぜる音（映像の火の粉と同じ時刻）／枯れ枝が折れる音／薪がくずれる低い音／炎のごうっという音
#   3) 水       … 島の岸によせる、やわらかい水音
#   4) 夜の空気 … 弱い風と、ごく小さい低い持続音
#   5) 流れ星   … 通る瞬間の、かすかなきらめき
#
# つなぎ目を消す工夫：
#   ・音の余韻が終わりからはみ出したら、はみ出した分を頭に足す（輪のようにつなぐ）。
#   ・風や火の「ざー」という音は、周波数ごとの成分から作る。こうすると長さ T でぴったり元に戻る。
import math, os, wave
import numpy as np
import scene

SR = 48000
N = int(round(scene.T * SR))
rs = np.random.RandomState(42)


def add_wrap(buf, start, sig, gain_l=1.0, gain_r=1.0):
    """sig を buf の start 番目から足す。終わりを越えた分は頭に回す。"""
    idx = (int(start) + np.arange(len(sig))) % N
    np.add.at(buf[0], idx, sig * gain_l)
    np.add.at(buf[1], idx, sig * gain_r)


def bell(midi, vel=1.0):
    """水琴窟ふうの音：やわらかく澄んだ響き＋水滴の音"""
    f = 440.0 * 2 ** ((midi - 69) / 12)
    t = np.arange(int(4.0 * SR)) / SR
    out = np.zeros_like(t)
    #        倍率    強さ   消えるまでの速さ[秒]
    parts = [(1.000, 1.00, 1.70), (1.003, 0.40, 1.50), (2.00, 0.20, 0.85), (3.00, 0.07, 0.50),
             (4.20, 0.035, 0.30), (0.50, 0.22, 1.30)]
    for mul, amp, dec in parts:
        out += amp * np.sin(2 * math.pi * f * mul * t + rs.rand() * 6.28) * np.exp(-t / dec)
    out *= 1 - np.exp(-t / 0.004)                                  # 立ち上がりを丸めて、やさしい音にする
    td = np.arange(int(0.10 * SR)) / SR                            # 水滴：短く、音程がすっと上がる
    out[:len(td)] += np.sin(2 * math.pi * (520 * td + 0.5 * 14000 * td * td)) * np.exp(-td / 0.020) * 0.22
    nc = int(0.0015 * SR)
    out[:nc] += rs.normal(size=nc) * np.linspace(1, 0, nc) * 0.05
    return out * vel * 0.20


def grain(dur, sharp=1):
    """ごく短い雑音のつぶ。sharp を上げると高い成分が強まり「ぱちっ」とする。"""
    n = max(8, int(dur * SR))
    g = rs.normal(size=n) * np.exp(-np.arange(n) / (n * 0.25))
    for _ in range(sharp):
        g = np.diff(g, prepend=0.0)
    return g / (np.abs(g).max() + 1e-9)


def pop(strength):
    """薪がはぜる音：短い雑音＋木が鳴るような響き"""
    n = int(0.06 * SR); t = np.arange(n) / SR
    out = np.zeros(n)
    for _ in range(3):
        out += np.sin(2 * math.pi * rs.uniform(700, 2600) * t + rs.rand() * 6.28) * np.exp(-t / rs.uniform(0.006, 0.018)) * rs.uniform(0.3, 0.7)
    g = grain(0.012, 1)
    out[:len(g)] += g * 0.9
    return out / (np.abs(out).max() + 1e-9) * 0.30 * strength


def thump():
    """薪がくずれる低い音"""
    n = int(0.35 * SR); t = np.arange(n) / SR
    out = np.sin(2 * math.pi * rs.uniform(70, 105) * t) * np.exp(-t / 0.085)
    nz = np.convolve(rs.normal(size=n), np.ones(60) / 60, mode='same') * np.exp(-t / 0.05) * 6
    return (out + nz) * 0.16


def noise_loop(shape_fn):
    """長さ N でぴったり一周する雑音。shape_fn(周波数) で音色を決める。"""
    freqs = np.fft.rfftfreq(N, 1 / SR)
    spec = (rs.normal(size=len(freqs)) + 1j * rs.normal(size=len(freqs))) * shape_fn(freqs)
    spec[0] = 0
    x = np.fft.irfft(spec, N)
    return x / (np.abs(x).max() + 1e-9)


def env_loop(cut_hz, lo=0.4, hi=1.6):
    """ゆっくりゆれる強弱（T 秒で一周）。cut_hz がゆれの速さ。"""
    x = noise_loop(lambda fr: 1 / (1 + (fr / cut_hz) ** 4))
    x = (x - x.mean()) / (x.std() + 1e-9)
    return np.clip(1.0 + 0.45 * x, lo, hi)


def band(lo, hi):
    return lambda fr: (fr / lo) / (1 + (fr / lo) ** 2) / (1 + (fr / hi) ** 2)


def main():
    bells = np.zeros((2, N)); fire = np.zeros((2, N))
    # 1) メロディ：星が水面に当たる時刻に鳴らす
    for slot, p in scene.MELODY:
        f = p / (len(scene.SCALE) - 1)
        pan = 0.5 + rs.uniform(-0.12, 0.12)
        add_wrap(bells, slot * scene.SLOT * SR, bell(scene.SCALE[p], vel=(1.0 - 0.25 * f) * rs.uniform(0.9, 1.05)), 1 - pan + 0.5, pan + 0.5)
    # 2) 焚き火
    for _ in range(int(scene.T * 13)):                             # 細かいぱちぱち
        pan = rs.uniform(0.38, 0.62)
        add_wrap(fire, rs.randint(N), grain(rs.uniform(0.002, 0.008), 1) * min(rs.exponential(0.03) + 0.008, 0.12), 1 - pan + 0.5, pan + 0.5)
    for tp, s in scene.POPS:                                       # はぜる音（映像の火の粉と同じ時刻）
        pan = rs.uniform(0.44, 0.56)
        add_wrap(fire, tp * SR, pop(s), 1 - pan + 0.5, pan + 0.5)
    for _ in range(8):                                             # 枯れ枝が折れる音：鋭い一発＋こまかい余韻
        t0 = rs.randint(N); pan = rs.uniform(0.35, 0.65)
        add_wrap(fire, t0, grain(0.003, 2) * 0.22, 1 - pan + 0.5, pan + 0.5)
        for _ in range(rs.randint(3, 6)):
            add_wrap(fire, t0 + rs.uniform(0.008, 0.09) * SR, grain(0.002, 2) * rs.uniform(0.03, 0.09), 1 - pan + 0.5, pan + 0.5)
    for _ in range(2):                                             # 薪がくずれる低い音
        add_wrap(fire, rs.randint(N), thump())
    roar = noise_loop(lambda fr: 1 / (1 + (fr / 160.0) ** 2)) * env_loop(9.0) * env_loop(0.7)     # 炎のごうっという音
    hiss = noise_loop(band(500.0, 2500.0)) * env_loop(11.0)
    fire += roar[None, :] * 0.060 + hiss[None, :] * 0.012
    # 3) 水：岸によせる、やわらかい水音（左右で別々にゆらす）
    water = np.stack([noise_loop(band(350.0, 1600.0)) * np.clip(env_loop(0.45, 0.0, 2.2) - 0.55, 0, None),
                      noise_loop(band(350.0, 1600.0)) * np.clip(env_loop(0.45, 0.0, 2.2) - 0.55, 0, None)]) * 0.075
    # 4) 夜の空気：弱い風と、ごく小さい低い持続音（T 秒で整数回ゆれる高さに丸める）
    air = np.stack([noise_loop(band(300.0, 2200.0)) * env_loop(0.3), noise_loop(band(300.0, 2200.0)) * env_loop(0.3)]) * 0.016
    tt = np.arange(N) / SR
    drone = np.zeros(N)
    for hz, amp in ((146.83, 0.010), (220.0, 0.007), (293.66, 0.004)):
        hzq = round(hz * scene.T) / scene.T
        drone += amp * np.sin(2 * math.pi * hzq * tt + rs.rand() * 6.28) * (1 + 0.3 * np.sin(2 * math.pi * rs.randint(2, 6) * tt / scene.T + rs.rand() * 6.28))
    # 5) 流れ星：かすかなきらめき
    shim = np.zeros((2, N))
    for m in scene.METEORS:
        n = int(0.9 * SR); t = np.arange(n) / SR
        s = grain(0.9, 1) * 0 + np.diff(rs.normal(size=n), prepend=0.0) * np.sin(math.pi * t / 0.9) ** 2 * 0.012
        for _ in range(4):
            s += np.sin(2 * math.pi * rs.uniform(2500, 5200) * t + rs.rand() * 6.28) * np.exp(-t / 0.25) * 0.010 * np.sin(math.pi * np.clip(t / 0.03, 0, 0.5))
        pan = 0.35 if m['a'][0] < 0 else 0.65
        add_wrap(shim, m['t0'] * SR, s, 1 - pan + 0.5, pan + 0.5)
    # 響き：音が夜の水辺に広がる感じ（これも輪のようにつないで足す）
    send = bells + fire * 0.22 + shim
    t_ir = np.arange(int(3.0 * SR)) / SR
    wet = np.zeros((2, N))
    for ch in range(2):
        ir = rs.normal(size=len(t_ir)) * np.exp(-t_ir / 0.75) * (t_ir > 0.012) * np.clip((3.0 - t_ir) / 0.5, 0, 1)
        ir = np.convolve(ir, np.ones(24) / 24, mode='same')         # 響きは少しこもらせる
        ir_p = np.zeros(N); ir_p[:len(ir)] = ir / np.sqrt((ir ** 2).sum())
        wet[ch] = np.fft.irfft(np.fft.rfft(send[ch]) * np.fft.rfft(ir_p), N)
    FIRE_GAIN, WET_GAIN = 1.25, 0.12                              # 焚き火の大きさ・響きの量
    mix = bells + fire * FIRE_GAIN + shim + water + air + drone[None, :] + WET_GAIN * wet
    mix = np.tanh(mix / np.abs(mix).max()) / math.tanh(1.0) * 0.60   # 音割れしないよう、やわらかく上限を付ける
    pcm = (mix.T * 32767).astype('<i2')
    os.makedirs(os.path.join(scene.HERE, 'out'), exist_ok=True)
    path = os.path.join(scene.HERE, 'out', 'loop.wav')
    with wave.open(path, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    # 数字での確認：大きさと、つなぎ目で音が飛んでいないか
    d = np.abs(np.diff(mix[0]))
    print('wrote', path, f'{N / SR:.1f}s', 'peak', round(float(np.abs(mix).max()), 3), 'rms', round(float(np.sqrt((mix ** 2).mean())), 4))
    print('つなぎ目の段差', round(float(abs(mix[0, 0] - mix[0, -1])), 5), '（ふだんの段差の上位1%は', round(float(np.percentile(d, 99)), 5), '）')
    for name, x in (('メロディ', bells), ('焚き火', fire * FIRE_GAIN), ('水', water), ('空気', air), ('響き', WET_GAIN * wet)):
        print(f'  {name}: rms {np.sqrt((x ** 2).mean()):.4f}')


if __name__ == '__main__':
    main()
