// render.c — 1コマぶんの「光の計算」をする中心部分。scene.py から呼ぶ。
//
// 考え方：画面の1点ごとにカメラから「視線」を1本飛ばし、何に当たるかで色を決める。
//   上を向いた視線        → 空（星の軌跡・またたく星・流れ星）
//   下を向いた視線        → 砂の小島 か 水面
//   水面に当たった視線    → 波の傾きから「はね返る向き」を計算し、その向きにある
//                            空・焚き火・落ちてくる光のしずく を映す（＝反射）
// 1点につき ss×ss 本の視線を飛ばして平均する（線のギザギザを消すため）。
#include <math.h>
#include <stddef.h>
#include <omp.h>

typedef struct {
  int W, H, ss;                 // 画像の幅・高さ、1点あたりの視線の本数は ss*ss
  float tanV, tanH, pitch, hc;  // 画角（縦・横）、カメラの上向き角、カメラの高さ[m]
  float lat, skyrot, sector, rhomax; // 北極星の高さ、空の回転角、対称の1区画の角度、星の表の範囲
  int NR, NPHI;
  const float *star;            // 星の軌跡の表 [NR][NPHI][3]（北極星からの角度 × 回転方向の角度）
  const float *twk;             // またたく星の表 [NR][NPHI][4]（RGB と、星ごとの番号 0..1）
  float tphase, reflstar;       // t/T（0..1）、水に映る星の明るさの割合
  int nm;
  const float *met;             // 流れ星 nm個 × 10: 始点(3) 終点(3) 頭の位置 尾の長さ 明るさ 太さ
  int nw;
  const float *wav;             // さざ波 nw本 × 6: kx, kz, 傾きx, 傾きz, 位相, k
  int nd, tr;
  float dr;
  const float *drop;            // 波紋 nd個 × 3: 中心x, 中心z, 届いている半径
  const float *prof;            // 波紋の断面（半径ごとの傾き）[nd][tr]
  int FW, FH;
  float fx0, fx1, fy0, fy1, fz; // 焚き火の絵を立てる板の範囲と距離
  const float *fire;            // 焚き火の絵 [FH][FW][4]（行0が地面）
  float halo[3];                // 焚き火のまわりの空気の光（色）
  float halo_rx, halo_ry, halo_y;
  int nl;
  const float *lit;             // 光の粒 nl個 × 8: x,y,z, r,g,b, 大きさ[m], 予備
  float sand_z0, sand_z1, sand_hw; // 砂の小島の手前・奥・横幅の半分
  float firepos[3];
  float firelight[3];
  float zen[3], hor[3], deep[3]; // 空の上の色・地平線の色・水の中の色
} Scene;

static inline float clampf(float x, float a, float b) { return x < a ? a : (x > b ? b : x); }
static inline float sstep(float a, float b, float x) { float t = clampf((x - a) / (b - a), 0.f, 1.f); return t * t * (3.f - 2.f * t); }
static inline float hash2(int x, int y) {
  unsigned h = (unsigned)x * 374761393u + (unsigned)y * 668265263u;
  h = (h ^ (h >> 13)) * 1274126177u; h ^= h >> 16;
  return (h & 0xffffff) / 16777216.0f;
}

// 向き (dx,dy,dz) の空の明るさ。星は「北極星を中心に回る円盤」の表から読む。gain は星の明るさの倍率。
static void sky(const Scene *S, float sl, float cl, float dx, float dy, float dz, float gain, float *o) {
  float e = asinf(clampf(dy, -1.f, 1.f));
  float eh = e > 0.f ? e : 0.f;
  float w = expf(-eh / 0.15f);
  o[0] = S->zen[0] + (S->hor[0] - S->zen[0]) * w;
  o[1] = S->zen[1] + (S->hor[1] - S->zen[1]) * w;
  o[2] = S->zen[2] + (S->hor[2] - S->zen[2]) * w;
  if (e <= 0.f) return;
  float ext = sstep(0.f, 0.13f, e) * gain;      // 地平線の近くは空気で暗くなる
  float cp = dy * sl + dz * cl;                 // 北極星の向きとの内積
  float rho = acosf(clampf(cp, -1.f, 1.f));     // 北極星からの角度
  if (rho < S->rhomax) {
    float a = dx, b = dy * cl - dz * sl;
    float ph = (atan2f(b, a) - S->skyrot) / S->sector;
    ph -= floorf(ph);                           // 1区画ぶんをくり返し使う（対称）
    float u = ph * S->NPHI, v = rho / S->rhomax * (S->NR - 1);
    int u0 = (int)u; float fu = u - u0; if (u0 >= S->NPHI) u0 -= S->NPHI;
    int u1 = u0 + 1; if (u1 >= S->NPHI) u1 = 0;
    int v0 = (int)v; if (v0 > S->NR - 2) v0 = S->NR - 2; float fv = v - v0;
    size_t i00 = (size_t)v0 * S->NPHI + u0, i01 = (size_t)v0 * S->NPHI + u1;
    size_t i10 = i00 + S->NPHI, i11 = i01 + S->NPHI;
    float w00 = (1 - fu) * (1 - fv), w01 = fu * (1 - fv), w10 = (1 - fu) * fv, w11 = fu * fv;
    const float *t = S->star;
    for (int c = 0; c < 3; c++)
      o[c] += ext * (t[3 * i00 + c] * w00 + t[3 * i01 + c] * w01 + t[3 * i10 + c] * w10 + t[3 * i11 + c] * w11);
    // またたく星：星ごとの番号から、ゆれる速さとタイミングを決める（T 秒で整数回ゆれる）
    const float *k = S->twk;
    size_t in = (fv < 0.5f) ? (fu < 0.5f ? i00 : i01) : (fu < 0.5f ? i10 : i11);
    float id = k[4 * in + 3];
    float n = 10.f + floorf(id * 38.f);
    float tw = 1.f + 0.62f * sinf(6.2831853f * (n * S->tphase + id * 13.7f));
    for (int c = 0; c < 3; c++)
      o[c] += ext * tw * (k[4 * i00 + c] * w00 + k[4 * i01 + c] * w01 + k[4 * i10 + c] * w10 + k[4 * i11 + c] * w11);
  }
  const float *m = S->met;
  for (int i = 0; i < S->nm; i++, m += 10) {    // 流れ星：線分のうち、頭から尾までの部分だけ光る
    float abx = m[3] - m[0], aby = m[4] - m[1], abz = m[5] - m[2];
    float s = ((dx - m[0]) * abx + (dy - m[1]) * aby + (dz - m[2]) * abz) / (abx * abx + aby * aby + abz * abz);
    float s0 = m[6] - m[7]; if (s0 < 0.f) s0 = 0.f;
    float s1 = m[6] < 1.f ? m[6] : 1.f;
    if (s1 <= s0) continue;
    s = clampf(s, s0, s1);
    float px = m[0] + s * abx, py = m[1] + s * aby, pz = m[2] + s * abz;
    float il = 1.f / sqrtf(px * px + py * py + pz * pz);
    float ex = dx - px * il, ey = dy - py * il, ez = dz - pz * il;
    float d2 = (ex * ex + ey * ey + ez * ez) / (2.f * m[9] * m[9]);
    if (d2 < 12.f) {
      float tp = (s - (m[6] - m[7])) / m[7];
      float g = expf(-d2) * tp * sqrtf(tp) * m[8] * ext;
      o[0] += 0.70f * g; o[1] += 0.86f * g; o[2] += g;
    }
  }
}

// 焚き火の絵（板）の (qx,qy) の色と不透明度
static inline void firesample(const Scene *S, float qx, float qy, float *o) {
  float u = (qx - S->fx0) / (S->fx1 - S->fx0) * S->FW - 0.5f;
  float v = (qy - S->fy0) / (S->fy1 - S->fy0) * S->FH - 0.5f;
  if (u < 0.f || v < 0.f || u >= S->FW - 1 || v >= S->FH - 1) return;
  int u0 = (int)u, v0 = (int)v; float fu = u - u0, fv = v - v0;
  const float *p = S->fire + 4 * ((size_t)v0 * S->FW + u0);
  const float *q = p + 4 * S->FW;
  for (int c = 0; c < 4; c++)
    o[c] = (p[c] * (1 - fu) + p[4 + c] * fu) * (1 - fv) + (q[c] * (1 - fu) + q[4 + c] * fu) * fv;
}

// 焚き火のまわりの空気が光って見える分（火から離れるほど弱い）
static inline float halo(const Scene *S, float qx, float qy) {
  float a = qx / S->halo_rx, b = (qy - S->halo_y) / S->halo_ry;
  float r2 = 1.f + a * a + b * b;
  return 1.f / (r2 * sqrtf(sqrtf(r2)) * sqrtf(sqrtf(sqrtf(r2))));   // 1/(1+r^2)^1.375
}

// 水面の点 (px,pz) の傾き（x方向・z方向）。foot はその点での1画素ぶんの幅[m]
static inline void slope_at(const Scene *S, float px, float pz, float foot, float *osx, float *osz) {
  float sx = 0.f, sz = 0.f;
  const float *w = S->wav;
  for (int i = 0; i < S->nw; i++, w += 6) {    // さざ波：たくさんの正弦波の足し算
    float q = 0.6f * w[5] * foot; q *= q; q *= q;   // 遠くて細かすぎる波は弱める
    float c = cosf(w[0] * px + w[1] * pz + w[4]) / (1.f + q);
    sx += c * w[2]; sz += c * w[3];
  }
  for (int j = 0; j < S->nd; j++) {            // 波紋：中心からの距離で断面の表を引く
    const float *d = S->drop + 3 * j;
    float ddx = px - d[0], ddz = pz - d[1];
    float r = sqrtf(ddx * ddx + ddz * ddz);
    if (r < d[2] && r > 1e-4f) {
      float f = r / S->dr; int i0 = (int)f;
      if (i0 < S->tr - 1) {
        const float *pr = S->prof + (size_t)j * S->tr + i0;
        float s = pr[0] + (pr[1] - pr[0]) * (f - i0);
        float q = 0.6f * 60.f * foot; q *= q; q *= q; s /= (1.f + q);
        sx += s * ddx / r; sz += s * ddz / r;
      }
    }
  }
  *osx = sx; *osz = sz;
}

// 水面の傾きの地図を作る（Blender に渡す用）。x0..x1 × z0..z1 を N×M に分け、out[M][N][4] に (sx, sz, 0, 1) を書く。
// ふちでは傾きを 0 に落とす（地図の外は平らな水面として扱うため）。
void slopemap(const Scene *S, float x0, float x1, float z0, float z1, int N, int M, float dth, float *out) {
  #pragma omp parallel for schedule(dynamic, 16)
  for (int j = 0; j < M; j++) {
    float v = (j + 0.5f) / M, pz = z0 + (z1 - z0) * v;
    float wv = sstep(0.f, 0.05f, v < 0.5f ? v : 1.f - v);
    for (int i = 0; i < N; i++) {
      float u = (i + 0.5f) / N, px = x0 + (x1 - x0) * u;
      float wu = sstep(0.f, 0.05f, u < 0.5f ? u : 1.f - u);
      float s2 = px * px + pz * pz + S->hc * S->hc;
      float sx, sz; slope_at(S, px, pz, s2 * dth / S->hc, &sx, &sz);
      float *o = out + 4 * ((size_t)j * N + i);
      o[0] = sx * wu * wv; o[1] = sz * wu * wv; o[2] = 0.f; o[3] = 1.f;
    }
  }
}

// 水面の点 (px,pz) を、向き d で見たときの色
static void water(const Scene *S, float sl, float cl, float px, float pz,
                  float dx, float dy, float dz, float foot, float *o) {
  float sx, sz; slope_at(S, px, pz, foot, &sx, &sz);
  // 面の向き（法線）と、はね返る向き R
  float il = 1.f / sqrtf(sx * sx + 1.f + sz * sz);
  float nx = -sx * il, ny = il, nz = -sz * il;
  float dn = dx * nx + dy * ny + dz * nz;
  float rx = dx - 2.f * dn * nx, ry = dy - 2.f * dn * ny, rz = dz - 2.f * dn * nz;
  if (ry < 0.015f) { ry = 0.015f; float l = 1.f / sqrtf(rx * rx + ry * ry + rz * rz); rx *= l; ry *= l; rz *= l; }
  float c = -dn; if (c < 0.f) c = 0.f;
  float m = 1.f - c, m2 = m * m;
  float F = 0.02f + 0.98f * m2 * m2 * m;        // 浅い角度ほどよく映る（フレネルの式）
  float fr[4] = {0.f, 0.f, 0.f, 0.f};
  float hl = 0.f;
  if (pz < S->fz && rz > 1e-4f) {              // はね返った先に焚き火があるか
    float s = (S->fz - pz) / rz;
    float qx = px + s * rx, qy = s * ry;
    firesample(S, qx, qy, fr);
    hl = halo(S, qx, qy);
  }
  float sk[3]; sky(S, sl, cl, rx, ry, rz, S->reflstar, sk);
  float acc[3] = {0.f, 0.f, 0.f};
  const float *L = S->lit;
  for (int l = 0; l < S->nl; l++, L += 8) {    // 落ちてくる光のしずくの映り込み
    float lx = L[0] - px, ly = L[1], lz = L[2] - pz;
    float dist = sqrtf(lx * lx + ly * ly + lz * lz);
    float cg = (rx * lx + ry * ly + rz * lz) / dist;
    float sg = L[6] / dist + 0.0030f;
    float e = (1.f - cg) / (sg * sg);
    if (e < 12.f) { float g = expf(-e); acc[0] += L[3] * g; acc[1] += L[4] * g; acc[2] += L[5] * g; }
  }
  for (int k = 0; k < 3; k++)
    o[k] = F * (fr[k] + (1.f - fr[3]) * (sk[k] + S->halo[k] * hl) + acc[k]) + (1.f - F) * S->deep[k];
}

// 砂の小島：焚き火の光が届くぶんだけ青く光る。edge は島のふちからの近さ（0=ふち）
static void sand(const Scene *S, float px, float pz, float edge, float *o) {
  float ddx = px - S->firepos[0], ddz = pz - S->firepos[2], hy = S->firepos[1];
  float d2 = ddx * ddx + ddz * ddz + hy * hy;
  float E = hy / (d2 * sqrtf(d2));
  float g = 0.62f + 0.76f * hash2((int)floorf(px * 140.f), (int)floorf(pz * 140.f));
  float g2 = 0.70f + 0.60f * hash2((int)floorf(px * 17.f) + 99, (int)floorf(pz * 17.f));
  float g3 = 0.80f + 0.40f * hash2((int)floorf(px * 4.f) + 7, (int)floorf(pz * 4.f) + 3);
  float wet = 0.30f + 0.70f * sstep(0.f, 0.30f, edge);    // ふちはぬれて暗い
  for (int k = 0; k < 3; k++) o[k] = (S->firelight[k] * E * 0.30f * g * g2 * g3 + S->hor[k] * 0.06f) * wet;
}

void render(const Scene *S, float *out) {
  const int W = S->W, H = S->H, ss = S->ss;
  const float inv = 1.f / (ss * ss);
  const float sp = sinf(S->pitch), cp = cosf(S->pitch);
  const float sl = sinf(S->lat), cl = cosf(S->lat);
  const float dth = 2.f * S->tanV / H;          // 1点ぶんの角度
  #pragma omp parallel for schedule(dynamic, 8)
  for (int y = 0; y < H; y++) {
    for (int x = 0; x < W; x++) {
      float acc[3] = {0.f, 0.f, 0.f};
      float jx = hash2(x, y), jy = hash2(x + 7919, y + 104729);
      for (int sy = 0; sy < ss; sy++) for (int sx = 0; sx < ss; sx++) {
        float u = x + (sx + jx) / ss, v = y + (sy + jy) / ss;
        float ax = (2.f * u / W - 1.f) * S->tanH, ay = (1.f - 2.f * v / H) * S->tanV;
        float dx = ax, dy = sp + ay * cp, dz = cp - ay * sp;
        float l = 1.f / sqrtf(dx * dx + dy * dy + dz * dz); dx *= l; dy *= l; dz *= l;
        float col[3];
        float fr[4] = {0.f, 0.f, 0.f, 0.f};
        float hl = 0.f;
        if (dz > 1e-5f) {                       // 焚き火の板に当たるか
          float s = S->fz / dz; float qy = S->hc + s * dy;
          if (qy >= 0.f) { firesample(S, s * dx, qy, fr); hl = halo(S, s * dx, qy); }
        }
        if (dy > -2e-4f) sky(S, sl, cl, dx, dy, dz, 1.f, col);   // 地平線ぴったりは空として扱う
        else {
          float s = S->hc / (-dy); float px = s * dx, pz = s * dz;
          // 砂の小島：だ円の形を、少しでこぼこさせる
          float zc = 0.5f * (S->sand_z0 + S->sand_z1) + 0.10f * sinf(1.1f * px + 0.4f);
          float hz = 0.5f * (S->sand_z1 - S->sand_z0);
          float ex = px / (S->sand_hw + 0.20f * sinf(2.3f * pz));
          float w2 = 1.f - ex * ex;
          float half = w2 > 0.f ? hz * sqrtf(w2) * (1.f + 0.16f * sinf(3.1f * px + 1.f) + 0.09f * sinf(7.3f * px + 0.6f) + 0.05f * sinf(17.f * px + 2.f) + 0.03f * sinf(41.f * px)) : -1.f;
          float in = half - fabsf(pz - zc);
          if (in > 0.f) sand(S, px, pz, in, col);
          else water(S, sl, cl, px, pz, dx, dy, dz, s * s * dth / (S->hc * ss), col);
        }
        for (int k = 0; k < 3; k++) acc[k] += fr[k] + (1.f - fr[3]) * (col[k] + S->halo[k] * hl);
      }
      float *o = out + 3 * ((size_t)y * W + x);
      o[0] = acc[0] * inv; o[1] = acc[1] * inv; o[2] = acc[2] * inv;
    }
  }
  // 光の粒そのもの（直接見える分）を、にじんだ点として足す
  const float *L = S->lit;
  for (int l = 0; l < S->nl; l++, L += 8) {
    float vx = L[0], vy = L[1] - S->hc, vz = L[2];
    float zc = vy * sp + vz * cp; if (zc <= 0.05f) continue;
    float xs = vx / (zc * S->tanH), ys = (vy * cp - vz * sp) / (zc * S->tanV);
    float pxl = (xs + 1.f) * 0.5f * W, pyl = (1.f - ys) * 0.5f * H;
    float dist = sqrtf(vx * vx + vy * vy + vz * vz);
    float sg = L[6] / dist / dth; if (sg < 0.7f) sg = 0.7f;
    int rad = (int)(sg * 4.f) + 1;
    for (int yy = (int)pyl - rad; yy <= (int)pyl + rad; yy++) {
      if (yy < 0 || yy >= H) continue;
      for (int xx = (int)pxl - rad; xx <= (int)pxl + rad; xx++) {
        if (xx < 0 || xx >= W) continue;
        float ddx = xx + 0.5f - pxl, ddy = yy + 0.5f - pyl;
        float g = expf(-(ddx * ddx + ddy * ddy) / (2.f * sg * sg));
        float *o = out + 3 * ((size_t)yy * W + xx);
        o[0] += L[3] * g; o[1] += L[4] * g; o[2] += L[5] * g;
      }
    }
  }
}
