"""The compiled inner loops: table lookup and a small circuit solver.

Think of it as a mini SPICE that reads transistor values from the lookup tables.
For each design it (1) finds the DC node voltages with Newton's method, (2) builds the
small-signal matrix Y = G + jwC, and (3) solves it over frequency for gain and noise.

Node numbering used everywhere:
    0 ground, 1 supply, 2 inp, 3 inn, 4 out, 5... internal nodes
In DC the output is held at a chosen voltage and V(inn) is unknown. That is what an ideal
feedback loop does, and V(inn)-V(inp) is then the systematic offset. In AC both
inputs are driven and V(out) is unknown. Both cases use the KCL rows of nodes 4, 5, ...
"""
import numpy as np
from numba import njit

from .characterize import QI

NQ = len(QI)
GMID, CGG, CJD0, LN_STH, LN_SFL = (QI[x] for x in ("gmid", "cgg", "cjd0", "ln_sth", "ln_sfl"))
# per-device operating point columns
OP = ["id", "gm", "gds", "gmb", "vgs", "vds", "vsb", "vdsat", "vth", "sth", "sfl",
      "cgg", "cgd", "cgs", "cdg", "cdd", "cds", "csg", "csd", "css", "cjd", "cjs"]
OPI = {q: i for i, q in enumerate(OP)}
NOP = len(OP)
KT4 = 4 * 1.380649e-23 * 300.15


@njit(cache=True, nogil=True, error_model="numpy")
def _cell(axis, x):
    n = axis.size
    i = np.searchsorted(axis, x, side="right") - 1
    i = 0 if i < 0 else (n - 2 if i > n - 2 else i)
    f = (x - axis[i]) / (axis[i + 1] - axis[i])
    return i, (0.0 if f < 0 else (1.0 if f > 1 else f))


@njit(cache=True, nogil=True, error_model="numpy")
def lookup(T, gvgs, gvds, gvsb, sid, vgs, vds, vsb, out, nq):
    """Interpolate the first nq columns at one bias point.

    Linear in VDS and VSB. In VGS, ln(ID) uses a cubic (Hermite) fit because its slope,
    gm/ID, is also in the table; the rest is linear.
    """
    h = gvgs[1] - gvgs[0]
    x = (vgs - gvgs[0]) / h
    k = int(x)
    k = 0 if x < 0 else (gvgs.size - 2 if k > gvgs.size - 2 else k)
    u = x - k
    u = max(-5.0, min(1.0, u))        # below the table, ln(ID) follows its last slope
    i, a = _cell(gvsb, vsb)
    j, b = _cell(gvds, vds)
    for q in range(nq):
        out[q] = 0.0
    for di in range(2):
        wa = a if di else 1.0 - a
        if wa == 0.0:
            continue
        for dj in range(2):
            w = wa * (b if dj else 1.0 - b)
            if w == 0.0:
                continue
            p, r = T[sid, i + di, j + dj, k], T[sid, i + di, j + dj, k + 1]
            if u < 0:
                out[0] += w * (p[0] + u * h * p[1])
            else:
                u2, u3 = u * u, u * u * u
                out[0] += w * ((2*u3 - 3*u2 + 1) * p[0] + (u3 - 2*u2 + u) * h * p[1]
                               + (3*u2 - 2*u3) * r[0] + (u3 - u2) * h * r[1])
            v = max(u, 0.0)
            for q in range(1, nq):
                out[q] += w * ((1 - v) * p[q] + v * r[q])


@njit(cache=True, nogil=True, error_model="numpy")
def vgs_for(T, gvgs, gvds, gvsb, sid, what, target, vds, vsb):
    """VGS that gives a target value of column `what` (gm/ID falls with VGS, the rest rise).

    Walks down from the highest VGS to the first crossing. For gm/ID this also avoids the
    leakage region left of the peak, where the same gm/ID appears a second time.
    """
    i, a = _cell(gvsb, vsb)
    j, b = _cell(gvds, vds)
    S = T[sid]
    w00, w01, w10, w11 = (1 - a) * (1 - b), (1 - a) * b, a * (1 - b), a * b
    last = np.nan
    for k in range(gvgs.size - 1, -1, -1):
        x = (w00 * S[i, j, k, what] + w01 * S[i, j + 1, k, what]
             + w10 * S[i + 1, j, k, what] + w11 * S[i + 1, j + 1, k, what])
        if k < gvgs.size - 1 and ((x >= target) if what == GMID else (x <= target)):
            f = (target - x) / (last - x)
            lo = gvgs[k] + max(0.0, min(1.0, f)) * (gvgs[k + 1] - gvgs[k])
            if what != 0:
                return lo
            # ln(ID) is interpolated with a cubic, so polish the answer with Newton steps
            tmp = np.empty(2)
            for _ in range(4):
                lookup(T, gvgs, gvds, gvsb, sid, lo, vds, vsb, tmp, 2)
                lo -= (tmp[0] - target) / max(tmp[1], 0.5)
            return lo
        last = x
    return np.nan


@njit(cache=True, nogil=True, error_model="numpy")
def vgs_for_many(T, gvgs, gvds, gvsb, sid, what, target, vds, vsb):
    r = np.empty(sid.size)
    for i in range(sid.size):
        r[i] = vgs_for(T, gvgs, gvds, gvsb, sid[i], what, target[i], vds[i], vsb[i])
    return r


@njit(cache=True, nogil=True, error_model="numpy")
def lookup_many(T, gvgs, gvds, gvsb, sid, vgs, vds, vsb):
    r = np.empty((sid.size, NQ))
    for i in range(sid.size):
        lookup(T, gvgs, gvds, gvsb, sid[i], vgs[i], vds[i], vsb[i], r[i], NQ)
    return r


@njit(cache=True, nogil=True, error_model="numpy")
def solve(A, b, n):
    """Gaussian elimination with row swaps, in place. Returns False if singular."""
    for c in range(n):
        p, big = c, abs(A[c, c].real) + abs(A[c, c].imag)
        for r in range(c + 1, n):
            v = abs(A[r, c].real) + abs(A[r, c].imag)
            if v > big:
                p, big = r, v
        if big < 1e-30:
            return False
        if p != c:
            for k in range(n):
                A[c, k], A[p, k] = A[p, k], A[c, k]
            for k in range(b.shape[1]):
                b[c, k], b[p, k] = b[p, k], b[c, k]
        inv = 1.0 / A[c, c]
        A[c, c] = inv                      # keep 1/pivot for the back substitution
        for r in range(c + 1, n):
            f = A[r, c] * inv
            if f != 0:
                for k in range(c + 1, n):
                    A[r, k] -= f * A[c, k]
                for k in range(b.shape[1]):
                    b[r, k] -= f * b[c, k]
    for c in range(n - 1, -1, -1):
        for k in range(b.shape[1]):
            s = b[c, k]
            for j in range(c + 1, n):
                s -= A[c, j] * b[j, k]
            b[c, k] = s * A[c, c]
    return True


@njit(cache=True, nogil=True, error_model="numpy")
def newton(T, gvgs, gvds, gvsb, term, pol, sid, wid, idc, res, V):
    """Find the DC node voltages of one design. V holds the start point and the answer."""
    nn, nd = V.size, term.shape[0]
    n = nn - 4
    J, F, q = np.zeros((nn, nn)), np.zeros(nn), np.empty(NQ)
    A, b = np.empty((n, n)), np.empty((n, 1))
    for it in range(60):
        J[:] = 0.0
        F[:] = 0.0
        for k in range(nd):
            d, g, s, bk = term[k]
            p = pol[k]
            vgs, vds, vsb = p * (V[g] - V[s]), p * (V[d] - V[s]), p * (V[s] - V[bk])
            vd = max(vds, 0.01)
            lookup(T, gvgs, gvds, gvsb, sid[k], vgs, vd, vsb, q, 4)
            i = np.exp(q[0]) * wid[k]
            gm, gds = q[1] * i, np.exp(q[2]) * wid[k]
            gmb = q[3] * gm
            if vds < 0.01:                 # straight line through zero in deep triode
                f = vds / 0.01
                gds = i / 0.01
                i, gm, gmb = i * f, abs(gm * f), abs(gmb * f)
            F[d] += p * i
            F[s] -= p * i
            for node, sg in ((d, 1.0), (s, -1.0)):
                J[node, g] += sg * gm
                J[node, d] += sg * gds
                J[node, bk] += sg * gmb
                J[node, s] -= sg * (gm + gds + gmb)
        for k in range(res.shape[0]):
            a, c, gr = int(res[k, 0]), int(res[k, 1]), res[k, 2]
            F[a] += gr * (V[a] - V[c])
            F[c] += gr * (V[c] - V[a])
            J[a, a] += gr
            J[c, c] += gr
            J[a, c] -= gr
            J[c, a] -= gr
        for k in range(idc.shape[0]):      # current idc[2] flows from node a to node c
            F[int(idc[k, 0])] += idc[k, 2]
            F[int(idc[k, 1])] -= idc[k, 2]
        for r in range(n):
            b[r, 0] = -F[4 + r]
            for c in range(n):
                A[r, c] = J[4 + r, 3 if c == 0 else 4 + c]
        if not solve(A, b, n):
            return False
        big = 0.0
        for c in range(n):
            big = max(big, abs(b[c, 0]))
        if not np.isfinite(big):
            return False
        scale = min(1.0, 0.15 / big) if big > 0 else 1.0
        for c in range(n):
            V[3 if c == 0 else 4 + c] += scale * b[c, 0]
        if big < 1e-7:
            return True
    return False


@njit(cache=True, nogil=True, error_model="numpy")
def small_signal(op, term, wid, res, cap, nn, G, C):
    """Stamp every device into G and C (full nodal matrices)."""
    G[:] = 0.0
    C[:] = 0.0
    cm = np.empty((4, 4))
    for k in range(term.shape[0]):
        d, g, s, b = term[k]
        o = op[k]
        gm, gds, gmb = o[1], o[2], o[3]
        for node, sg in ((d, 1.0), (s, -1.0)):
            G[node, g] += sg * gm
            G[node, d] += sg * gds
            G[node, b] += sg * gmb
            G[node, s] -= sg * (gm + gds + gmb)
        # 4x4 charge matrix in the order g, d, s, b; rows and columns sum to zero
        for r in range(3):
            t = 0.0
            for c in range(3):
                cm[r, c] = o[11 + 3 * r + c]
                t += cm[r, c]
            cm[r, 3] = -t
        for c in range(4):
            cm[3, c] = -(cm[0, c] + cm[1, c] + cm[2, c])
        nodes = (g, d, s, b)
        for r in range(4):
            for c in range(4):
                C[nodes[r], nodes[c]] += cm[r, c]
        for a, cj in ((d, o[20]), (s, o[21])):
            C[a, a] += cj
            C[b, b] += cj
            C[a, b] -= cj
            C[b, a] -= cj
    for M, L in ((G, res), (C, cap)):
        for k in range(L.shape[0]):
            a, c, v = int(L[k, 0]), int(L[k, 1]), L[k, 2]
            M[a, a] += v
            M[c, c] += v
            M[a, c] -= v
            M[c, a] -= v


@njit(cache=True, nogil=True, error_model="numpy")
def ac_point(G, C, n, w, A, b, drives=1):
    """Solve at one frequency for up to three drives, in order: differential, common mode, supply."""
    for r in range(n):
        for c in range(n):
            A[r, c] = G[4 + r, 4 + c] + 1j * w * C[4 + r, 4 + c]
        y2 = G[4 + r, 2] + 1j * w * C[4 + r, 2]
        y3 = G[4 + r, 3] + 1j * w * C[4 + r, 3]
        b[r, 0] = -0.5 * (y2 - y3)
        if drives > 1:
            b[r, 1] = -(y2 + y3)
            b[r, 2] = -(G[4 + r, 1] + 1j * w * C[4 + r, 1])
    solve(A, b[:, :drives], n)
    return b[0, 0]


@njit(cache=True, nogil=True, error_model="numpy")
def noise_point(G, C, n, w, A, y, op, term, ef, res):
    """Output noise PSD (V^2/Hz). One solve of the transposed matrix gives the transfer
    from a current at any node to the output, so all noise sources are handled at once."""
    for r in range(n):
        for c in range(n):
            A[c, r] = G[4 + r, 4 + c] + 1j * w * C[4 + r, 4 + c]
        y[r, 0] = 0.0
    y[0, 0] = 1.0
    solve(A, y, n)
    f = w / (2 * np.pi)
    white = flick = 0.0
    for k in range(term.shape[0]):
        d, s = term[k, 0], term[k, 2]
        z = (y[d - 4, 0] if d >= 4 else 0j) - (y[s - 4, 0] if s >= 4 else 0j)
        z2 = z.real ** 2 + z.imag ** 2
        white += op[k, 9] * z2
        flick += op[k, 10] * z2 * f ** (-ef[k])
    for k in range(res.shape[0]):
        a, c = int(res[k, 0]), int(res[k, 1])
        z = (y[a - 4, 0] if a >= 4 else 0j) - (y[c - 4, 0] if c >= 4 else 0j)
        white += KT4 * res[k, 2] * (z.real ** 2 + z.imag ** 2)
    return white, flick


@njit(cache=True, nogil=True, error_model="numpy")
def level_crossing(G, C, n, level, lo, hi, A, b):
    """Frequency between lo and hi where |gain| falls through `level`, and the gain there."""
    h = 0j
    for _ in range(18):
        mid = np.sqrt(lo * hi)
        h = ac_point(G, C, n, 2 * np.pi * mid, A, b)
        if abs(h) >= level:
            lo = mid
        else:
            hi = mid
    return np.sqrt(lo * hi), h


MET = ["gain", "ugf", "pm", "cmrr", "psrr", "vn1k", "vn100k", "vnwhite", "vnrms", "f3db"]
FGRID = 10.0 ** np.arange(0.0, 10.01, 0.25)


@njit(cache=True, nogil=True, error_model="numpy")
def evaluate(T, gvgs, gvds, gvsb, efs, term, pol, sid, nf, wf, idc, res, cap, V, full,
             ok, op, met):
    """Solve N designs.

    sid, nf, wf: [N, ndev]. idc, res, cap: [N, count, 3] as (node, node, value).
    V: [N, nodes], start voltages in and solved voltages out. full=False stops after DC.
    """
    N, nd = sid.shape
    nn = V.shape[1]
    n = nn - 4
    q = np.empty(NQ)
    G, C = np.empty((nn, nn)), np.empty((nn, nn))
    A, b = np.empty((n, n), np.complex128), np.empty((n, 3), np.complex128)
    y = np.empty((n, 1), np.complex128)
    wid = np.empty(nd)
    ng = FGRID.size
    for i in range(N):
        met[i] = np.nan
        for k in range(nd):
            wid[k] = nf[i, k] * wf[i, k]
        ok[i] = newton(T, gvgs, gvds, gvsb, term, pol, sid[i], wid, idc[i], res[i], V[i])
        if not ok[i]:
            op[i] = np.nan
            continue
        for k in range(nd):
            d, g, s, bk = term[k]
            p = pol[k]
            vgs, vds = p * (V[i, g] - V[i, s]), p * (V[i, d] - V[i, s])
            vsb = p * (V[i, s] - V[i, bk])
            lookup(T, gvgs, gvds, gvsb, sid[i, k], vgs, vds, vsb, q, NQ)
            o, W = op[i, k], wid[k]
            o[0] = np.exp(q[0]) * W
            o[1] = q[1] * o[0]
            o[2] = np.exp(q[2]) * W
            o[3] = q[3] * o[1]
            o[4], o[5], o[6], o[7], o[8] = vgs, vds, vsb, q[4], q[5]
            o[9], o[10] = np.exp(q[LN_STH]) * W, np.exp(q[LN_SFL]) * W
            for c in range(9):
                o[11 + c] = q[CGG + c] * W
            m = nf[i, k]
            o[20] = (q[CJD0] + q[CJD0 + 1] * (int(m + 1) // 2) / m) * W
            o[21] = (q[CJD0 + 2] + q[CJD0 + 3] * (int(m + 2) // 2) / m) * W
            if vds < 0.01:
                ok[i] = False
        if not full or not ok[i]:
            continue
        small_signal(op[i], term, wid, res[i], cap[i], nn, G, C)
        # DC-like point: gain, common-mode gain, supply gain
        a0 = abs(ac_point(G, C, n, 2 * np.pi * 1e-3, A, b, 3))
        met[i, 0] = a0
        met[i, 3] = a0 / max(abs(b[0, 1]), 1e-30)
        met[i, 4] = a0 / max(abs(b[0, 2]), 1e-30)
        # frequency scan: unity gain, phase margin, -3 dB point, closed-loop noise
        phase, last, mlast = 0.0, 0.0, a0
        ugf = f3 = pm = np.nan
        total = 0.0
        nlast = 0.0
        for k in range(ng):
            f = FGRID[k]
            h = ac_point(G, C, n, 2 * np.pi * f, A, b)
            ph = np.angle(h)
            if k == 0:
                phase = ph
            else:
                step = ph - last
                step -= 2 * np.pi * np.round(step / (2 * np.pi))
                prev = phase
                phase += step
                m = abs(h)
                if np.isnan(f3) and m < a0 / np.sqrt(2):
                    f3 = level_crossing(G, C, n, a0 / np.sqrt(2), FGRID[k - 1], f, A, b)[0]
                if np.isnan(ugf) and mlast >= 1.0 and m < 1.0:
                    ugf, hm = level_crossing(G, C, n, 1.0, FGRID[k - 1], f, A, b)
                    st = np.angle(hm) - last
                    st -= 2 * np.pi * np.round(st / (2 * np.pi))
                    pm = 180.0 + np.degrees(prev + st)
            last, mlast = ph, abs(h)
            # unity-gain buffer: output noise is the open-loop noise divided by |1 + A|^2
            wh, fl = noise_point(G, C, n, 2 * np.pi * f, A, y, op[i], term, efs, res[i])
            psd = (wh + fl) / abs(1 + h) ** 2
            if k > 0:
                total += 0.5 * (psd * f + nlast) * np.log(f / FGRID[k - 1])
            nlast = psd * f
        met[i, 8] = np.sqrt(total)
        met[i, 1], met[i, 2], met[i, 9] = ugf, pm, f3
        for f, c in ((1e3, 5), (1e5, 6)):
            h = abs(ac_point(G, C, n, 2 * np.pi * f, A, b))
            wh, fl = noise_point(G, C, n, 2 * np.pi * f, A, y, op[i], term, efs, res[i])
            met[i, c] = np.sqrt(wh + fl) / h
            if c == 5:
                met[i, 7] = np.sqrt(wh) / h
