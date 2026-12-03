// Native version of the hot loop of the game's reverb (mstream_dsp_reverb.pic, EBOOT 0xbce880, loaded at LS 0x2f080),
// LS 0x3099c-0x30da0: one block of samples through 4 cascaded stages. Each stage reads 4 taps (one per lane) from its
// delay buffer, filters them (3-tap FIR across time: x*c67 + prev*c66 + {prev1,prev2,prev3,x0}*c68), runs a lattice
// all-pass step with gain r59 (write = in + g*f back into the taps, pass = f - g*in) and advances its 4 indices by 4
// with wrap-around. Output: pass of the last stage * r89 + a second input, stored over the input.
// Same float operations as the recompiled SPU code (spu_mul zero rule, separate multiply and add), so the result is
// identical: REVCHECK=1 runs both and compares the local store and the registers used afterwards.
#include "recomp/spu_ops.h"
#include <cstring>

namespace gti::recomp {
using spurt::Q;

namespace {
inline uint32_t lsword(const uint8_t* ls, uint32_t a) {   // lqx + rotqby: the 4 bytes at a, wrapping inside its quadword
    if (!(a & 3)) { uint32_t w; std::memcpy(&w, ls + (a & 0x3fffc), 4); return __builtin_bswap32(w); }
    const uint32_t q = a & 0x3fff0, o = a & 15;
    uint32_t v = 0;
    for (int k = 0; k < 4; ++k) v = v << 8 | ls[q + ((o + k) & 15)];
    return v;
}
inline void lsput(uint8_t* ls, uint32_t a, uint32_t v) {   // cwd + shufb + stqx: the word slot of a
    const uint32_t w = __builtin_bswap32(v);
    std::memcpy(ls + (a & 0x3fffc), &w, 4);
}
inline __m128i vq(const Q& q) { return _mm_loadu_si128(reinterpret_cast<const __m128i*>(q.w)); }
inline Q qv(__m128i v) { Q q; _mm_storeu_si128(reinterpret_cast<__m128i*>(q.w), v); return q; }
inline __m128 fmadd(__m128 a, __m128 b, __m128 c) { return _mm_add_ps(spurt::vmul_spu(a, b), c); }   // fma
inline __m128 fnmsub(__m128 a, __m128 b, __m128 c) { return _mm_sub_ps(c, spurt::vmul_spu(a, b)); }  // fnms

struct Stage {
    uint32_t base;          // delay buffer (taps at base + 4 * index + 12)
    __m128i idx;            // 4 indices
    __m128i lim, sub;       // index > lim -> index - sub
    __m128 prev;            // last taps read
    uint32_t a[4];
    __m128 read(const uint8_t* ls) {
        uint32_t t[4];
        alignas(16) uint32_t ix[4]; _mm_store_si128(reinterpret_cast<__m128i*>(ix), idx);
        for (int i = 0; i < 4; ++i) { a[i] = (ix[i] << 2) + base + 12; t[i] = lsword(ls, a[i]); }
        return _mm_castsi128_ps(_mm_loadu_si128(reinterpret_cast<const __m128i*>(t)));
    }
    __m128 filter(__m128 x, __m128 c66, __m128 c67, __m128 c68) {
        const __m128 m = spurt::vmul_spu(x, c67);
        const __m128 t = fmadd(prev, c66, m);
        const __m128 sh = _mm_castsi128_ps(_mm_alignr_epi8(_mm_castps_si128(x), _mm_castps_si128(prev), 4));   // {p1,p2,p3,x0}
        prev = x;
        return fmadd(sh, c68, t);
    }
    void write(uint8_t* ls, __m128 w) {
        alignas(16) uint32_t v[4]; _mm_store_si128(reinterpret_cast<__m128i*>(v), _mm_castps_si128(w));
        for (int i = 0; i < 4; ++i) lsput(ls, a[i], v[i]);
    }
    void advance() {
        const __m128i n = _mm_add_epi32(idx, _mm_set1_epi32(4));
        idx = _mm_blendv_epi8(n, _mm_sub_epi32(n, sub), _mm_cmpgt_epi32(n, lim));
    }
};
} // namespace

// r: the SPU registers at LS 0x3099c (the outer loop head); returns the pc to continue at (0x30da0)
uint32_t reverb_native(Q* __restrict r, uint8_t* ls) {
    const __m128i r12 = vq(r[12]);
    const __m128i r91 = _mm_add_epi32(r12, vq(r[102]));
    r[91] = qv(r91);
    const int32_t from = int32_t(r[12].w[0]), to = int32_t(r[91].w[0]);
    if (!(to > from)) return 0x30da0;
    Stage st[4];
    // (base, indices, limit, subtrahend, previous taps): A r82 r23 r90 r84 r69, B r64 r24 r86 r81 r77,
    // C r63 r60 r87 r83 r75, D r62 r25 r80 r88 r76
    static const int regs[4][5] = {{82, 23, 90, 84, 69}, {64, 24, 86, 81, 77}, {63, 60, 87, 83, 75}, {62, 25, 80, 88, 76}};
    for (int k = 0; k < 4; ++k) {
        st[k].base = r[regs[k][0]].w[0];
        st[k].idx = vq(r[regs[k][1]]);
        st[k].lim = vq(r[regs[k][2]]); st[k].sub = vq(r[regs[k][3]]);
        st[k].prev = _mm_castsi128_ps(vq(r[regs[k][4]]));
    }
    const __m128 c66 = _mm_castsi128_ps(vq(r[66])), c67 = _mm_castsi128_ps(vq(r[67])), c68 = _mm_castsi128_ps(vq(r[68]));
    const __m128 g = _mm_castsi128_ps(vq(r[59])), outGain = _mm_castsi128_ps(vq(r[89]));
    const uint32_t off = uint32_t(from) << 4;
    uint32_t io = r[99].w[0] + off, in2 = r[101].w[0] + off;
    const uint32_t n = uint32_t(to - from);
    for (uint32_t it = 0; it < n; ++it) {
        const __m128 x = _mm_castsi128_ps(spurt::V(spurt::ldq(ls, io)));
        __m128 tA = st[0].read(ls);
        const __m128 fA = st[0].filter(tA, c66, c67, c68);
        st[0].write(ls, fmadd(g, fA, x));
        __m128 p = fnmsub(g, x, fA);
        st[0].advance();
        for (int k = 1; k < 4; ++k) {
            const __m128 t = st[k].read(ls);
            const __m128 f = st[k].filter(t, c66, c67, c68);
            st[k].write(ls, fmadd(g, f, p));
            p = fnmsub(g, p, f);
            st[k].advance();
        }
        const __m128 y = fmadd(p, outGain, _mm_castsi128_ps(spurt::V(spurt::ldq(ls, in2))));
        spurt::stq(ls, io, spurt::mk(_mm_castps_si128(y)));
        io += 16; in2 += 16;
    }
    for (int k = 0; k < 4; ++k) {
        r[regs[k][1]] = qv(st[k].idx);
        r[regs[k][4]] = qv(_mm_castps_si128(st[k].prev));
    }
    return 0x30da0;
}

// LS 0x2fc64-0x2fe48 (in the routine at 0x2fba0): one block of mono samples, in place at r59 + 4 * r16. Per sample:
// 4 taps (indices r18, buffers at r29 + 0xc0 + 0x2000 * lane) and 2 taps (indices r35 lanes 0-1, buffers at
// r29 + 0x80c0 / 0xa0c0); two damped feedback states r25 (x r50, + taps4 x r48) and r26 (x r49, + taps2 x r47);
// written back: x + r25 x r52 into the 4 taps, x + r26 x r51 into the 2; output = the sum of the 6 taps.
uint32_t reverb_native2(Q* __restrict r, uint8_t* ls) {
    const __m128i r16 = vq(r[16]);
    const __m128i r42 = _mm_add_epi32(r16, vq(r[58]));
    r[42] = qv(r42);
    const int32_t from = int32_t(r[16].w[0]), to = int32_t(r[42].w[0]);
    if (!(to > from)) return 0x2fe48;
    const uint32_t base = r[29].w[0];
    uint32_t io = r[59].w[0] + (uint32_t(from) << 2);
    __m128i i4 = vq(r[18]), i2 = vq(r[35]);
    const __m128i lim4 = vq(r[45]), lim2 = vq(r[46]), one = _mm_set1_epi32(1);
    __m128 s25 = _mm_castsi128_ps(vq(r[25])), s26 = _mm_castsi128_ps(vq(r[26]));
    const __m128 c47 = _mm_castsi128_ps(vq(r[47])), c48 = _mm_castsi128_ps(vq(r[48])), c49 = _mm_castsi128_ps(vq(r[49]));
    const __m128 c50 = _mm_castsi128_ps(vq(r[50])), c51 = _mm_castsi128_ps(vq(r[51])), c52 = _mm_castsi128_ps(vq(r[52]));
    static const uint32_t off4[4] = {0xc0, 0x20c0, 0x40c0, 0x60c0}, off2[2] = {0x80c0, 0xa0c0};
    const uint32_t n = uint32_t(to - from);
    for (uint32_t it = 0; it < n; ++it) {
        alignas(16) uint32_t ix4[4], ix2[4], t4[4], t2[4] = {0, 0, 0, 0}, a4[4], a2[2];
        _mm_store_si128(reinterpret_cast<__m128i*>(ix4), i4);
        _mm_store_si128(reinterpret_cast<__m128i*>(ix2), i2);
        const uint32_t xv = lsword(ls, io);
        for (int k = 0; k < 4; ++k) { a4[k] = (ix4[k] << 2) + base + off4[k]; t4[k] = lsword(ls, a4[k]); }
        for (int k = 0; k < 2; ++k) { a2[k] = (ix2[k] << 2) + base + off2[k]; t2[k] = lsword(ls, a2[k]); }
        const __m128 x = _mm_castsi128_ps(_mm_set1_epi32(int(xv)));
        const __m128 v4 = _mm_castsi128_ps(_mm_load_si128(reinterpret_cast<const __m128i*>(t4)));
        const __m128 v2 = _mm_castsi128_ps(_mm_load_si128(reinterpret_cast<const __m128i*>(t2)));
        s25 = spurt::vmul_spu(s25, c50);
        s26 = spurt::vmul_spu(s26, c49);
        s25 = fmadd(v4, c48, s25);
        const __m128 w4 = fmadd(s25, c52, x);
        s26 = fmadd(v2, c47, s26);
        const __m128 sum = _mm_add_ps(v4, v2);
        const __m128 w2 = fmadd(s26, c51, x);
        alignas(16) uint32_t o4[4], o2[4];
        _mm_store_si128(reinterpret_cast<__m128i*>(o4), _mm_castps_si128(w4));
        _mm_store_si128(reinterpret_cast<__m128i*>(o2), _mm_castps_si128(w2));
        for (int k = 0; k < 4; ++k) lsput(ls, a4[k], o4[k]);
        for (int k = 0; k < 2; ++k) lsput(ls, a2[k], o2[k]);
        const __m128 h = _mm_add_ps(sum, _mm_castsi128_ps(_mm_srli_si128(_mm_castps_si128(sum), 8)));   // lanes {0+2, 1+3}
        const __m128 tot = _mm_add_ps(h, _mm_castsi128_ps(_mm_srli_si128(_mm_castps_si128(h), 4)));
        lsput(ls, io, uint32_t(_mm_cvtsi128_si32(_mm_castps_si128(tot))));
        io += 4;
        const __m128i n4 = _mm_add_epi32(i4, one), n2 = _mm_add_epi32(i2, one);
        i4 = _mm_andnot_si128(_mm_cmpgt_epi32(n4, lim4), n4);
        i2 = _mm_andnot_si128(_mm_cmpgt_epi32(n2, lim2), n2);
    }
    r[18] = qv(i4); r[35] = qv(i2);
    r[25] = qv(_mm_castps_si128(s25)); r[26] = qv(_mm_castps_si128(s26));
    return 0x2fe48;
}

// LS 0x2f7f8-0x2fa90 (in the routine at 0x2f3d8): a block of quadwords (r19: input, scaled copy written back;
// r20: output accumulated). Per quadword: the input goes into a 3000-entry quadword delay line (r18, write index
// r28), 8 taps are read (indices r33 and r32, 4 lanes each, advancing with wrap at 2999), each aligned against the
// tap read the step before with a shuffle pattern from the local store, then an 8-coefficient sum (r59 r58 r57 r56 r55
// r54 r53 r51), x3, into the output (+ old output x r63, gain r62) and x0.005 over the input. The SPU code computes
// the two write counters modulo 3000 with a bit-by-bit division; only their first word is used.
uint32_t reverb_native3(Q* __restrict r, uint8_t* ls) {
    using spurt::ldq; using spurt::stq; using spurt::shufb; using spurt::V; using spurt::mk;
    const __m128i r48 = _mm_add_epi32(vq(r[6]), vq(r[70]));
    r[48] = qv(r48);
    const int32_t from = int32_t(r[6].w[0]), to = int32_t(r[48].w[0]);
    if (!(to > from)) return 0x2fa90;
    const uint32_t buf = r[18].w[0];
    uint32_t in = r[74].w[0] + (uint32_t(from) << 4), out = r[73].w[0] + (uint32_t(from) << 4);
    // shuffle pattern of each tap: pointers prepared before the loop (0x2f78c-0x2f7d4)
    const uint32_t maskAt[8] = {r[61].w[0], r[49].w[0], r[47].w[0], r[52].w[0], r[60].w[0], r[46].w[0], r[45].w[0], r[50].w[0]};
    int tapIdx[8];
    static const int prevReg[8] = {31, 27, 26, 25, 29, 24, 23, 22};
    Q prev[8];
    for (int k = 0; k < 8; ++k) prev[k] = r[prevReg[k]];
    static const int coefReg[8] = {59, 58, 57, 56, 55, 54, 53, 51};
    __m128 coef[8];
    for (int k = 0; k < 8; ++k) coef[k] = _mm_castsi128_ps(vq(r[coefReg[k]]));
    const __m128 three = _mm_castsi128_ps(_mm_set1_epi32(0x40400000)), small = _mm_castsi128_ps(vq(r[65]));
    const __m128 c63 = _mm_castsi128_ps(vq(r[63])), c62 = _mm_castsi128_ps(vq(r[62]));
    __m128i i33 = vq(r[33]), i32 = vq(r[32]);
    const __m128i lim = vq(r[64]), one = _mm_set1_epi32(1);
    int32_t w28 = int32_t(r[28].w[0]), w42 = int32_t(r[42].w[0]);
    const uint32_t n = uint32_t(to - from);
    for (uint32_t it = 0; it < n; ++it) {
        __m128i nx = _mm_add_epi32(i33, one); i33 = _mm_andnot_si128(_mm_cmpgt_epi32(nx, lim), nx);
        nx = _mm_add_epi32(i32, one); i32 = _mm_andnot_si128(_mm_cmpgt_epi32(nx, lim), nx);
        const Q x = ldq(ls, in);
        stq(ls, (uint32_t(w28) << 4) + buf, x);
        alignas(16) uint32_t a[4], b[4];
        _mm_store_si128(reinterpret_cast<__m128i*>(a), i33); _mm_store_si128(reinterpret_cast<__m128i*>(b), i32);
        for (int k = 0; k < 4; ++k) { tapIdx[k] = int(a[k]); tapIdx[4 + k] = int(b[k]); }
        __m128 acc = _mm_setzero_ps();
        for (int k = 0; k < 8; ++k) {
            const Q m = ldq(ls, maskAt[k]);
            const Q t = ldq(ls, (uint32_t(tapIdx[k]) << 4) + buf);
            const __m128 al = _mm_castsi128_ps(V(shufb(prev[k], t, m)));
            prev[k] = t;
            acc = k == 0 ? spurt::vmul_spu(al, coef[0]) : fmadd(al, coef[k], acc);
        }
        const __m128 s3 = spurt::vmul_spu(acc, three);
        const __m128 old = spurt::vmul_spu(_mm_castsi128_ps(V(ldq(ls, out))), c63);
        stq(ls, out, mk(_mm_castps_si128(fmadd(s3, c62, old))));
        stq(ls, in, mk(_mm_castps_si128(spurt::vmul_spu(s3, small))));
        in += 16; out += 16;
        w28 = (w28 + 1) % 3000;
        w42 = (w42 + 1) % 3000;
    }
    for (int k = 0; k < 8; ++k) r[prevReg[k]] = prev[k];
    r[33] = qv(i33); r[32] = qv(i32);
    r[28].w[0] = uint32_t(w28); r[42].w[0] = uint32_t(w42);
    return 0x2fa90;
}

} // namespace gti::recomp
