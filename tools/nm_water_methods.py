"""nm_water_methods.py  v1.0.0  (2026-12-02)

Python twin of nm-water-methods.js for the build scripts of the New Mexico water data apps (github.com/SteelTapeJockey).
Every app that builds data in Python carries this file unchanged; tools/check_methods.py compares the copies, and
test/test_methods.py checks that this file and the JavaScript give the same numbers on test/vectors.json.
Why each rule is what it is: METHODS.md. Standard library only.
"""
from __future__ import annotations

import math
import re
from statistics import median as _median

VERSION = "1.0.0"

# ---- 1. Data source ------------------------------------------------------------------------------------------------
API_BASES = ["https://weaver-api.newmexicowaterdata.org", "https://die-pygeoapi-95715287188.us-central1.run.app"]


def api_get_json(path, timeout=120, tries=3):
    """GET `path` ('/collections/...') as JSON from the first API address that answers (retries each address)."""
    import json
    import time
    import urllib.request
    err = None
    for base in API_BASES:
        for a in range(tries):
            try:
                with urllib.request.urlopen(base + path, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except Exception as e:  # noqa: BLE001 - any failure moves on to the next try / address
                err = e
                time.sleep(1.5 * (a + 1))
    raise RuntimeError(f"no API address answered for {path}: {err}")


# ---- 2. Which readings count ---------------------------------------------------------------------------------------
DISTURBED_RE = re.compile(r"pump|affect|foreign|recent|obstruct|nearby|inject|flowing|dry|invalid|equip|cascad|other", re.I)
NOT_DISTURBED_RE = re.compile(r"not affected", re.I)


def is_disturbed(q):
    """True when any comma/semicolon-separated part of the qualifier says pumping or otherwise affected (not 'not affected')."""
    if q is None:
        return False
    return any(DISTURBED_RE.search(p) and not NOT_DISTURBED_RE.search(p) for p in re.split(r"[,;]", str(q)))


MAX_DTW_FT = 3000.0


def is_plausible_depth(v):
    """Depth to water (ft below land surface): kept up to 3,000 ft; negative (artesian) values are kept."""
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v) and v <= MAX_DTW_FT


# ---- 3. Helpers ----------------------------------------------------------------------------------------------------
def median(a):
    s = [x for x in a if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return _median(s) if s else float("nan")


def norm_cdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def _sign(x):
    return (x > 0) - (x < 0)


# ---- 4. Years, winters, one value per well per year ----------------------------------------------------------------
def water_year(y, m):
    """October-September, named by the year it ends in."""
    return y + 1 if m >= 10 else y


def is_winter(m):
    """November-February."""
    return m >= 11 or m <= 2


def winter_year(y, m):
    return y + 1 if m >= 11 else y


def yearly_values(y, m, v, water_years=True):
    """Median of each year's monthly means. Returns [{'year','value','months','n'}] sorted by year."""
    mon = {}
    for yi, mi, vi in zip(y, m, v):
        if vi is None or not math.isfinite(vi):
            continue
        c = mon.setdefault((yi, mi), [0.0, 0])
        c[0] += vi
        c[1] += 1
    yr = {}
    for (yi, mi), (s, n) in mon.items():
        Y = water_year(yi, mi) if water_years else yi
        L = yr.setdefault(Y, [[], 0])
        L[0].append(s / n)
        L[1] += n
    return [{"year": Y, "value": median(L[0]), "months": len(L[0]), "n": L[1]} for Y, L in sorted(yr.items())]


# ---- 5. Flags on one well's readings -------------------------------------------------------------------------------
PUMPED_FT, PUMPED_SD = 25.0, 4.0


def pumped_flags(y, m, v, skip=None):
    """1 where a reading is > 25 ft and > 4 robust SD below the median of winter readings in winters y-2..y+2 (3+ readings).
    skip[i] true = already left out (disturbed): neither tested nor part of the winter level."""
    n = len(v)
    out = [0] * n
    if n < 4:
        return out
    win = {}
    for i, (yi, mi, vi) in enumerate(zip(y, m, v)):
        if is_winter(mi) and vi is not None and math.isfinite(vi) and not (skip and skip[i]):
            win.setdefault(winter_year(yi, mi), []).append(vi)
    if not win:
        return out
    st = {}
    for i in range(n):
        if (skip and skip[i]) or v[i] is None or not math.isfinite(v[i]):
            continue
        if y[i] not in st:
            pool = [x for k in range(y[i] - 2, y[i] + 3) for x in win.get(k, [])]
            if len(pool) >= 3:
                med = median(pool)
                st[y[i]] = (med, 1.4826 * median([abs(x - med) for x in pool]))
            else:
                st[y[i]] = None
        s = st[y[i]]
        if s and v[i] - s[0] > max(PUMPED_FT, PUMPED_SD * s[1]):
            out[i] = 1
    return out


JUMP_FT, JUMP_MAD = 15.0, 8.0


def jump_flags(t, v):
    """1 where |v - median of readings within 365 days either side| > max(15, 8 x 1.4826 x median residual); 8+ readings."""
    n = len(v)
    out = [0] * n
    if n < 8:
        return out
    idx = sorted((i for i in range(n) if v[i] is not None and math.isfinite(v[i]) and t[i] is not None and math.isfinite(t[i])),
                 key=lambda i: t[i])
    if len(idx) < 8:
        return out
    res = [float("nan")] * n
    lo = hi = 0
    for k, i in enumerate(idx):
        ti = t[i]
        while t[idx[lo]] < ti - 365:
            lo += 1
        while hi + 1 < len(idx) and t[idx[hi + 1]] <= ti + 365:
            hi += 1
        if hi - lo + 1 >= 4:
            res[i] = abs(v[i] - median([v[idx[j]] for j in range(lo, hi + 1)]))
    mad = median([r for r in res if not math.isnan(r)])
    thr = max(JUMP_FT, JUMP_MAD * 1.4826 * (mad if math.isfinite(mad) else 0.0))
    for i in range(n):
        if not math.isnan(res[i]) and res[i] > thr:
            out[i] = 1
    return out


# ---- 6. Trends -----------------------------------------------------------------------------------------------------
def theil_sen(x, y):
    s = [(y[j] - y[i]) / (x[j] - x[i]) for i in range(len(x)) for j in range(i + 1, len(x)) if x[j] != x[i]]
    if not s:
        return float("nan"), float("nan")
    b = median(s)
    return b, median([yv - b * xv for xv, yv in zip(x, y)])


def ar1_factor(x, y, slope, months=None):
    n = len(y)
    if n < 8 or not math.isfinite(slope):
        return 1.0
    res = [yv - slope * xv for xv, yv in zip(x, y)]
    if months is not None and n >= 36:
        by = {}
        for r, mo in zip(res, months):
            by.setdefault(mo, []).append(r)
        mm = {k: sum(v) / len(v) for k, v in by.items()}
        res = [r - mm[mo] for r, mo in zip(res, months)]
    mu = sum(res) / n
    den = sum((r - mu) ** 2 for r in res)
    num = sum((res[i] - mu) * (res[i + 1] - mu) for i in range(n - 1))
    if not den > 0:
        return 1.0
    r = min(0.97, max(0.0, num / den))
    return (1 + r) / (1 - r)


def mann_kendall(y, x=None, months=None):
    """Tie-corrected Mann-Kendall; AR(1) variance correction when x is given. Returns dict S, z, p, f, n."""
    n = len(y)
    S = sum(_sign(y[j] - y[i]) for i in range(n - 1) for j in range(i + 1, n))
    cnt = {}
    for v in y:
        cnt[v] = cnt.get(v, 0) + 1
    tie = sum(t * (t - 1) * (2 * t + 5) for t in cnt.values() if t > 1)
    f = ar1_factor(x, y, theil_sen(x, y)[0], months) if x is not None else 1.0
    var = (n * (n - 1) * (2 * n + 5) - tie) / 18 * f
    if var > 0:
        z = (S - 1) / math.sqrt(var) if S > 0 else (S + 1) / math.sqrt(var) if S < 0 else 0.0
        p = 2 * (1 - norm_cdf(abs(z)))
    else:
        z, p = 0.0, 1.0
    return {"S": S, "z": z, "p": p, "f": f, "n": n}


ALPHA, ALPHA_EARLY_WARNING = 0.05, 0.10


def trend(x, y, months=None):
    b, a = theil_sen(x, y)
    mk = mann_kendall(y, x, months)
    return {"slope": b, "intercept": a, "p": mk["p"], "z": mk["z"], "f": mk["f"], "n": len(y)}


RATE_UNIT = "ft/yr (+ = rising)"


def rising_rate(depth_slope):
    """Rates shown to people: positive = water level rising (depth slopes are negated)."""
    return 0.0 if depth_slope == 0 else -depth_slope


# ---- 6b. Drought vs water level: could the best match be chance? ----------------------------------------------------
DROUGHT_K_MAX, SHUFFLES, SHUFFLE_SEED, DROUGHT_ALPHA = 15, 300, 20261123, 0.05


def lcg(seed):
    s = [seed & 0xFFFFFFFF]

    def nxt():
        s[0] = (s[0] * 1664525 + 1013904223) & 0xFFFFFFFF
        return s[0] / 4294967296
    return nxt


def quantile_sorted(a, q):
    if not a:
        return float("nan")
    p = (len(a) - 1) * q
    i = int(math.floor(p))
    f = p - i
    return a[i] * (1 - f) + a[i + 1] * f if i + 1 < len(a) else a[i]


def shuffle_test(P, all_, corr_of):
    """P: {year: precipitation}; all_: [(k, r)] in the order tried; corr_of(k, Q) -> r or None.
    Returns p (best of the periods), p_one {k: p}, r95 (the JS NMW.shuffleTest)."""
    ys = sorted(P)
    vals = [P[y] for y in ys]
    rand = lcg(SHUFFLE_SEED)
    maxes, ge = [], {k: 0 for k, _ in all_}
    best = None
    for k, r in all_:
        if best is None or r > best[1]:
            best = (k, r)
    for _ in range(SHUFFLES):
        for i in range(len(vals) - 1, 0, -1):
            j = int(math.floor(rand() * (i + 1)))
            vals[i], vals[j] = vals[j], vals[i]
        Q = dict(zip(ys, vals))
        mx = -1.0
        for k, r0 in all_:
            r = corr_of(k, Q)
            if r is None:
                continue
            mx = max(mx, r)
            if r >= r0:
                ge[k] += 1
        maxes.append(mx)
    maxes.sort()
    return {"p": (sum(1 for m in maxes if m >= best[1]) + 1) / (SHUFFLES + 1) if best else 1.0,
            "p_one": {k: (c + 1) / (SHUFFLES + 1) for k, c in ge.items()}, "r95": quantile_sorted(maxes, 0.95)}


# ---- 7. Matched wells ----------------------------------------------------------------------------------------------
def matched_wells(series, wt=None):
    """series: list of {year: value}. Huber-weighted two-way fit value = a(well) + b(year) (see the JS for details).
    Returns dict years, b (None where no well), n, a, use."""
    years = sorted({y for m in series for y, v in m.items() if v is not None and math.isfinite(v)})
    L, W = len(years), len(series)
    yi = {y: i for i, y in enumerate(years)}
    ow, ot, ov = [], [], []
    for w, m in enumerate(series):
        for y, v in m.items():
            if v is not None and math.isfinite(v):
                ow.append(w); ot.append(yi[y]); ov.append(float(v))
    a_out = [float("nan")] * W
    b_out, n_out = [None] * L, [0] * L
    if not ov:
        return {"years": years, "b": b_out, "n": n_out, "a": a_out, "use": []}
    par = list(range(W + L))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    nT0 = [0] * L
    for i in range(len(ov)):
        nT0[ot[i]] += 1
        p, q = f(ow[i]), f(W + ot[i])
        if p != q:
            par[p] = q
    root = max(range(L), key=lambda t: (nT0[t], -t))
    rc = f(W + root)
    keep = [i for i in range(len(ov)) if f(ow[i]) == rc]
    byT = [[] for _ in range(L)]
    byW = {}
    for i in keep:
        byT[ot[i]].append(i)
        byW.setdefault(ow[i], []).append(i)

    def wv(i):
        return wt[ow[i]] if wt is not None and wt[ow[i]] is not None else 1.0

    def als(A, B, h, iters, tol):
        for _ in range(iters):
            ch = 0.0
            for t in range(L):
                I = byT[t]
                if not I:
                    continue
                s = q = 0.0
                for i in I:
                    w = wv(i) * (h[i] if h else 1.0)
                    s += w * (ov[i] - A[ow[i]]); q += w
                if q > 0:
                    nb = s / q
                    ch = max(ch, abs(nb - B[t])); B[t] = nb
            for w, I in byW.items():
                s = q = 0.0
                for i in I:
                    u = h[i] if h else 1.0
                    s += u * (ov[i] - B[ot[i]]); q += u
                if q > 0:
                    A[w] = s / q
            if ch < tol:
                break
    A = [float("nan")] * W
    B = [0.0] * L
    for w, I in byW.items():
        A[w] = sum(ov[i] for i in I) / len(I)
    als(A, B, None, 150, 0.001)
    h = [1.0] * len(ov)
    for _ in range(10):
        res = [abs(ov[i] - A[ow[i]] - B[ot[i]]) for i in keep]
        c = 1.345 * max(0.05, 1.4826 * median(res))
        for j, i in enumerate(keep):
            h[i] = 1.0 if res[j] <= c else c / res[j]
        b0 = B[:]
        als(A, B, h, 25, 0.001)
        if max(abs(B[t] - b0[t]) for t in range(L)) < 0.002:
            break
    first = -1
    for t in range(L):
        n_out[t] = len({ow[i] for i in byT[t]})
        if n_out[t] > 0:
            if first < 0:
                first = t
            b_out[t] = B[t]
    if first >= 0:
        b0 = B[first]
        b_out = [None if v is None else v - b0 for v in b_out]
        for w in byW:
            a_out[w] = A[w] + b0
    return {"years": years, "b": b_out, "n": n_out, "a": a_out, "use": sorted(byW)}


# ---- 8. Chemistry --------------------------------------------------------------------------------------------------
NO3_PER_N = 4.427


def no3_to_n(v):
    """Nitrate as NO3 to as N, kept to 6 significant digits (44.27 mg/L NO3 is 10.0 as N, not 10.000000000000002)."""
    return v if v is None else float(f"{float(v) / NO3_PER_N:.6g}")
STANDARDS = {
    "arsenic": {"v": 0.010, "type": "primary"}, "uranium": {"v": 0.030, "type": "primary"},
    "nitrate": {"v": 10.0, "type": "primary", "note": "as N"}, "fluoride": {"v": 4.0, "type": "primary"},
    "tds": {"v": 500.0, "type": "secondary"}, "sulfate": {"v": 250.0, "type": "secondary"}, "chloride": {"v": 250.0, "type": "secondary"},
}


def charge_balance_class(pct):
    if pct is None or not math.isfinite(pct):
        return "insufficient"
    return "balanced" if abs(pct) <= 5 else "acceptable" if abs(pct) <= 10 else "suspect"


WQ_CORRECTED_URL = "https://steeltapejockey.github.io/NM-Water-Chemistry-Explorer/data/wq-corrected.json"

# ---- 8b. Metered pumping (OSE Meter Harvester output) ----------------------------------------------------------------
# A year's cleaned total = the year's diversion-meter readings summed, less the readings the harvester flags as bad for totals.
# The year is kept (not dropped). The same rule as the POD Explorer's "excluding flagged" totals and Small Water Systems.
METER_BAD_FOR_TOTALS = ("NEG_CORRECTION", "NEG_OTHER", "ROLLOVER_SPIKE", "SPIKE", "IMPLAUSIBLE_RATE")


def meter_totals(harvest, pods=None):
    """{pod_file: {ose_year: [reported_af or None, cleaned_af or None]}} from a harvest folder (annual_diversion_by_pod.csv,
    and readings.csv + meters.csv + anomalies.csv for the cleaned totals; without them cleaned = reported).
    pods: a set of pod_file ids to keep, or None for all."""
    import csv
    import os
    csv.field_size_limit(10_000_000)

    def num(v):
        try:
            x = float(v)
            return x if math.isfinite(x) else None
        except (TypeError, ValueError):
            return None
    out = {}
    with open(os.path.join(harvest, "annual_diversion_by_pod.csv"), newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if (pods is None or r["pod_file"] in pods) and r["year"]:
                v = num(r["diversion_af"])
                if v is not None:
                    out.setdefault(r["pod_file"], {})[int(float(r["year"]))] = [v, None]
    files = [os.path.join(harvest, f) for f in ("readings.csv", "meters.csv", "anomalies.csv")]
    if not all(os.path.exists(f) for f in files):
        for d in out.values():
            for y in d:
                d[y][1] = d[y][0]
        return out
    div = set()
    with open(files[1], newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if (pods is None or r["pod_file"] in pods) and (r.get("meter_type") or "").strip().lower() == "diversion":
                div.add((r["pod_file"], r["meter_idx"]))
    cln = {}
    with open(files[0], newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if (r["pod_file"], r["meter_idx"]) in div and r["year"]:
                d = cln.setdefault(r["pod_file"], {})
                y = int(float(r["year"]))
                d[y] = d.get(y, 0.0) + (num(r["mtr_amount_af"]) or 0.0)
    with open(files[2], newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            p = r["pod_file"]
            if (pods is not None and p not in pods) or r["type"] not in METER_BAD_FOR_TOTALS:
                continue
            af = num(r["amount_af"])
            if r["ose_year"] and r["read_date"] and af is not None:
                d = cln.setdefault(p, {})
                y = int(float(r["ose_year"]))
                d[y] = d.get(y, 0.0) - af
    for p, d in cln.items():
        for y, v in d.items():
            out.setdefault(p, {}).setdefault(y, [None, None])[1] = v
    for d in out.values():          # a year with a reported total but no meter readings keeps the reported total
        for y, rc in d.items():
            if rc[1] is None:
                rc[1] = rc[0]
    return out


# ---- 9. Matching rules (documented, deliberately different; see METHODS.md) -----------------------------------------
MATCHING = {
    "sws": {"twinM": 10, "twinDepthFrac": 0.10, "oseM": 5, "oseOwnerM": 250, "oseDepthFt": 5, "oseDepthFrac": 0.05},
    "hd": {"twins": "nm_well_correlation clusters", "oseM": 40, "oseDepthFt": 25, "oseDepthFrac": 0.15, "oseSoleM": 15},
}
