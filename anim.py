#!/usr/bin/env python3
# anim.py — 1周ぶんのコマを描いて、ffmpeg に流し込み、MP4 にする。
#   例： python3 anim.py 540 960 3 30 out/preview.mp4        （幅 高さ 視線の本数 fps 出力）
#        python3 anim.py 1080 1920 4 30 out/final.mp4         （本番）
#   音つきにする： 先に python3 sound.py で out/loop.wav を作っておくと、自動で合わせる。
#
# 速くする工夫：コマは互いに独立なので、4つの作業係（プロセス）で同時に描く。
import multiprocessing as mp
import os, subprocess, sys, time

WORKERS, THREADS = 4, 4


def _init():
    os.environ['OMP_NUM_THREADS'] = str(THREADS)      # C の部品が使う CPU の数（作業係1つあたり）
    import scene
    scene.setup()


def _frame(a):
    i, fps, W, H, ss = a
    import scene
    # コマ i の時刻は i/fps。最後のコマの次が最初のコマにつながる（n コマでちょうど1周）。
    return scene.post(scene.render_hdr(i / fps, W, H, ss), i).tobytes()


def main():
    import scene
    W = int(sys.argv[1]) if len(sys.argv) > 1 else 540
    H = int(sys.argv[2]) if len(sys.argv) > 2 else 960
    ss = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    fps = int(sys.argv[4]) if len(sys.argv) > 4 else 30
    out = sys.argv[5] if len(sys.argv) > 5 else 'out/preview.mp4'
    secs = float(sys.argv[6]) if len(sys.argv) > 6 else scene.T      # 何秒ぶん描くか（省略で1周）
    crf = sys.argv[7] if len(sys.argv) > 7 else '18'                 # 画質（小さいほどきれいで重い）
    start = float(sys.argv[8]) if len(sys.argv) > 8 else 0.0         # 何秒目から描くか（区間に分けて描くとき）
    i0 = int(round(start * fps))
    n = int(round(secs * fps))
    tmp = out + '.video.mp4'
    ff = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                           '-r', str(fps), '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', crf,
                           '-preset', 'slow', '-movflags', '+faststart', tmp], stdin=subprocess.PIPE)
    t0 = time.time()
    with mp.Pool(WORKERS, initializer=_init) as pool:
        for i, img in enumerate(pool.imap(_frame, [(i0 + i, fps, W, H, ss) for i in range(n)], chunksize=1)):
            ff.stdin.write(img)
            if i % 60 == 0:
                print(f'{i}/{n}  {time.time() - t0:.0f}s', flush=True)
    ff.stdin.close(); ff.wait()
    wav = os.path.join(scene.HERE, 'out', 'loop.wav')
    if os.path.exists(wav) and abs(secs - scene.T) < 1e-6 and i0 == 0:
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', tmp, '-i', wav, '-c:v', 'copy', '-c:a', 'aac',
                        '-b:a', '256k', '-shortest', '-movflags', '+faststart', out], check=True)
        os.remove(tmp)
    else:
        os.replace(tmp, out)
    print('done', out, f'{time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
