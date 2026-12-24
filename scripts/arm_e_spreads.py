"""Arm E on invented careers: how far a percentile moves by chance, at the group's size and at the donors' number.

It makes invented populations again from their seeds and prints true values and spreads. It works out no failure rate.

usage: arm_e_spreads.py spreads LAW KIND FIRST LAST     KIND is first, second or new
       arm_e_spreads.py first OUT RIGHT STRAW LAW      the first program's errors, saved to OUT
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arm_e_careers import *

COL = [0, 1, 2, 3, 4, 5, 6, 7, 12, 8, 11]
K0, NP = 1700, 90000
SIZES = [300, 500, 700, 1000, 1100, 1440, 1450, 1500, 2000, 2500]


def summ20(E, b):
    s = summ(E, b)
    s["q9"] = np.minimum(4, np.floor(E[:, T - 10 : T - 1] / QR[None, T - 10 : T - 1] + 1e-4)).sum(1).astype(np.float32)
    return s


def st(s, e06, R_):
    x = stat12(s, e06, R_)
    q = ((s["q9"] + np.minimum(4, np.floor(e06 / QR[-1] + 1e-4))) >= 20).reshape(R_, -1).mean(1)
    return np.c_[x, q][:, COL]


def log_pia(s, e06):
    return np.sort(np.log(np.maximum(pia(T35(s, e06) * A06 / 12), 1.0)))


def spread(L, n, B, rng):
    """The standard deviation of five percentiles over B resamples of n people from the sorted L.

    A percentile needs two neighbours in the resample's order. Their places
    among the n uniforms follow Beta laws, so nothing has to be sorted.
    """
    out = np.empty(5)
    for k, q in enumerate(PQ):
        h = q * (n - 1)
        i = int(h)
        u = rng.beta(i + 1, n - i, B)
        v = 1 - (1 - u) * rng.beta(n - i - 1, 1, B)
        a, b = (L[np.minimum((w * len(L)).astype(int), len(L) - 1)] for w in (u, v))
        out[k] = (a * (1 - (h - i)) + b * (h - i)).std()
    return out


def seed(kind, law, g, c):
    j, k = LAWS.index(law), GROUPS.index(g)
    return {"first": [20261222, j, k], "second": [20261222, 152, j, k, c], "new": [20261222, 167, j, k, c]}[kind]


def population(kind, law, g, c):
    rng = np.random.default_rng(seed(kind, law, g, c))
    P = pop(law, g, NP, rng)
    E, b = P["E"], P["b"]
    I = balance(b, E[:, -1] > 0, K0, rng)
    s = summ20(E[I], b[I])
    e6 = E[I][:, -1]
    th = st(s, e6, 1)[0]
    i = rng.integers(0, len(e6), 500 * 2000)
    c2 = st(take(s, i), e6[i], 500).std(0, ddof=1) * np.sqrt(2000)
    return th, c2, log_pia(s, e6)


def spreads(law, kind, first, last):
    for c in range(first, last):
        for g in GROUPS:
            th, c2, L = population(kind, law, g, c)
            rng = np.random.default_rng([20261224, 35, *seed(kind, law, g, c)])
            row = {n: spread(L, n, 2000, rng) for n in [NG, *SIZES]}
            name = f"{kind} {law} {g} {c}"
            show = lambda x: " ".join(float(v).hex() for v in x)
            print("TH", name, show(th))
            print("C2", name, show(c2))
            for n, v in row.items():
                print("S", name, n, show(v), flush=True)
            if kind == "first":
                for n in [NG, *range(300, 4001, 20)]:
                    print("G", name, n, show(spread(L, n, 20000, rng)), flush=True)


def first(out, R, RS, law):
    """The first program's errors, line by line as it drew them."""
    W = {}
    for g in GROUPS:
        rng = np.random.default_rng([20261222, LAWS.index(law), GROUPS.index(g)]); k = 1700; P = pop(law, g, 90000, rng); E = P["E"]; b = P["b"]; b0 = b.min(); I = balance(b, E[:, -1] > 0, k, rng); Ep = E[I]; bp = b[I]; s = summ20(Ep, bp); e6 = Ep[:, -1]; th = st(s, e6, 1)[0]
        i = rng.integers(0, len(e6), 500 * 2000); cv = np.cov(st(take(s, i), e6[i], 500).T) * 2000; c = np.sqrt(np.diag(cv))
        sh = lambda v: np.minimum(v, 1 - v); ev = np.array([1] * 5 + [(s["out"] > 0).mean(), ((s["nmax"] + (e6 >= CAP[-1] * 0.99999)) > 0).mean(), sh(th[7]), sh(th[8]), 1, (s["e96"] > 0).mean()])
        lim = np.array([0.10] * 5 + [1, min(0.05, th[6] / 2), min(0.05, (1 - th[7]) / 2), min(0.05, (1 - th[8]) / 2), 0.10, 0.10])
        base = np.lexsort((e6 + rng.random(len(e6)) * 1e-6, bp)).reshape(20, k); d_ = dict(c=c, ev=ev, lim=lim, th=th)
        v, w = np.linalg.eigh(cv); noise = lambda n: (rng.standard_normal((n, 11)) @ (w * np.sqrt(np.maximum(v, 0))).T) * np.sqrt(1.05 / NG)
        nq = 2000 // 20; si = base[:, (((np.arange(nq) + 0.5) / nq) * k).astype(int)].ravel(); sb = bp[si]; sc = (sb - b0) // 5; se0 = e6[si]; band = (b - b0) // 5
        for m in MS:
            d = m // 20; q = d * int(np.ceil(125 / d)); uu = (np.arange(q) + 0.5) / q; se = e6[base[:, (uu * k).astype(int)].ravel()]; X = {"age": [], "band": [], "straw": []}
            order = np.argsort((np.arange(q)[None] + (np.array([2, 0, 4, 1, 3])[:, None] + 0.5) / 5).ravel(), kind="stable"); slot = np.empty(5 * q, int); slot[order] = np.arange(5 * q) * 5 * d // (5 * q)
            for ch in range(0, R, 20):
                r = min(20, R - ch); pick = np.sort(rng.integers(0, k, (r, 20, d)), 2); ids = base[np.arange(20)[None, :, None], pick]; S6 = np.tile(se, r)
                X["age"].append(st(take(s, ids[:, :, (uu * d).astype(int)].reshape(-1)), S6, r) - th)
                pk = pick.reshape(r, 4, 5 * d); idb = np.take_along_axis(ids.reshape(r, 4, 5 * d), np.argsort(pk + rng.random(pk.shape) * 0.5, 2), 2); X["band"].append(st(take(s, idb[:, :, slot].reshape(-1)), S6, r) - th)
            for ch in range(0, RS, 10):
                r = min(10, RS - ch); Dn = rng.integers(0, len(b), (r, m)); Dc = (np.arange(r)[:, None] * 4 + band[Dn]).ravel()
                H = straw(E, Dc, Dn.ravel(), None, np.tile(se0, r), (np.arange(r)[:, None] * 4 + sc[None]).ravel(), np.tile(sb, r), rng); X["straw"].append(st(summ20(H, np.tile(sb, r)), np.tile(se0, r), r) - th)
            for nm in X:
                x = np.concatenate(X[nm]); d_[f"{nm}_{m}"] = x + noise(len(x))
        W.update({f"{g}|{key}": value for key, value in d_.items()}); print("made", law, g, flush=True)
    np.savez_compressed(out, **W)


if __name__ == "__main__":
    if sys.argv[1] == "spreads":
        spreads(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
    else:
        Path(sys.argv[2]).parent.mkdir(exist_ok=True)
        first(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5])
