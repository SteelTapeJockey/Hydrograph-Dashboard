/* nm-water-methods.js  v1.0.0  (2026-12-02)
 * Shared methods for the New Mexico water data apps (github.com/SteelTapeJockey).
 * Every app carries this file unchanged; tools/check_methods.py in the nm-water-methods folder compares the copies.
 * nm_water_methods.py is its Python twin for the build scripts; the two give the same numbers on test/vectors.json.
 * Why each rule is what it is: METHODS.md (decisions agreed 2026-12-01, "Cross-app methods check").
 * Exposes one global, NMW.
 */
(function(root){
  'use strict';
  const NMW = {version: '1.0.0'};

  /* ---- 1. Data source -------------------------------------------------------------------------------------------- */
  // NM Unified Water Data API: the Weaver address first, the old Cloud Run address as a fallback (same data, checked 2026-11-14)
  NMW.API_BASES = ['https://weaver-api.newmexicowaterdata.org', 'https://die-pygeoapi-95715287188.us-central1.run.app'];
  // fetch `path` (e.g. '/collections/nm_waterlevels_summary/items?f=json') from the first address that answers
  NMW.apiFetch = async function(path, init){
    let err = null;
    for(const base of NMW.API_BASES){
      try{ const r = await fetch(base + path, init); if(r.ok) return r; err = new Error('HTTP ' + r.status + ' from ' + base); }
      catch(e){ err = e; }
    }
    throw err || new Error('no API address answered');
  };

  /* ---- 2. Which readings count ------------------------------------------------------------------------------------ */
  // A reading is "disturbed" (pumping or otherwise affected) when any comma- or semicolon-separated part of its qualifier
  // matches DISTURBED_RE and does not say "not affected". Disturbed readings are left out by default in every app.
  NMW.DISTURBED_RE = /pump|affect|foreign|recent|obstruct|nearby|inject|flowing|dry|invalid|equip|cascad|other/i;
  NMW.NOT_DISTURBED_RE = /not affected/i;
  NMW.isDisturbed = function(q){
    if(q == null) return false;
    return String(q).split(/[,;]/).some(part => NMW.DISTURBED_RE.test(part) && !NMW.NOT_DISTURBED_RE.test(part));
  };
  // Depth to water in ft below land surface. Deeper than 3,000 ft is dropped. Negative values (water above land surface:
  // flowing and artesian wells) are kept; a wrong one is caught by jumpFlags, which compares a reading with the well's own record.
  NMW.MAX_DTW_FT = 3000;
  NMW.isPlausibleDepth = v => typeof v === 'number' && isFinite(v) && v <= NMW.MAX_DTW_FT;

  /* ---- 3. Small helpers ------------------------------------------------------------------------------------------- */
  NMW.median = function(a){
    const s = Float64Array.from(a).filter(x => !isNaN(x)).sort(); const n = s.length; if(!n) return NaN;
    const h = n >> 1; return n % 2 ? s[h] : (s[h - 1] + s[h]) / 2;
  };
  function erfc(x){ const z = Math.abs(x), t = 1 / (1 + 0.5 * z);
    const r = t * Math.exp(-z * z - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 + t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))));
    return x >= 0 ? r : 2 - r; }
  NMW.normCdf = x => 0.5 * erfc(-x / Math.SQRT2);

  /* ---- 4. Years, winters, one value per well per year --------------------------------------------------------- */
  // Water year: October-September, named by the year it ends in (Oct-Dec 2019 belong to water year 2020). Default everywhere.
  NMW.waterYear = (y, m) => m >= 10 ? y + 1 : y;
  // Winter: November-February, named by the year it ends in (winter 2020 = Nov-Dec 2019 + Jan-Feb 2020), as in OFR-616.
  NMW.isWinter = m => m >= 11 || m <= 2;
  NMW.winterYear = (y, m) => m >= 11 ? y + 1 : y;
  // One value per well per year: the median of the year's monthly means, so a month with 30 readings counts once, like a
  // month with one. y, m, v: parallel arrays (calendar year, month 1-12, value). Returns [{year, value, months, n}] by year.
  NMW.yearlyValues = function(y, m, v, opts){
    const wy = !(opts && opts.waterYear === false), mon = new Map();
    for(let i = 0; i < v.length; i++){
      if(!isFinite(v[i])) continue;
      const k = y[i] * 12 + (m[i] - 1); let c = mon.get(k); if(!c){ c = {y: y[i], m: m[i], s: 0, n: 0}; mon.set(k, c); }
      c.s += v[i]; c.n++;
    }
    const yr = new Map();
    mon.forEach(c => { const Y = wy ? NMW.waterYear(c.y, c.m) : c.y; let L = yr.get(Y); if(!L){ L = {vals: [], n: 0}; yr.set(Y, L); } L.vals.push(c.s / c.n); L.n += c.n; });
    return [...yr.entries()].sort((a, b) => a[0] - b[0]).map(([Y, L]) => ({year: Y, value: NMW.median(L.vals), months: L.vals.length, n: L.n}));
  };

  /* ---- 5. Flags on one well's readings ---------------------------------------------------------------------------- */
  // Likely pumped (unqualified) readings: more than 25 ft AND more than 4 robust standard deviations (1.4826 x MAD) below the
  // median of the well's winter readings in the five winters around the reading's year (y-2 .. y+2), when there are 3 or more.
  // Arrays y, m, v (depth, ft) for one well; skip[i] true = already left out (disturbed): neither tested nor part of the winter level.
  // Returns Uint8Array (1 = pumped).
  NMW.PUMPED_FT = 25; NMW.PUMPED_SD = 4;
  NMW.pumpedFlags = function(y, m, v, skip){
    const n = v.length, out = new Uint8Array(n); if(n < 4) return out;
    const win = new Map();
    for(let i = 0; i < n; i++) if(NMW.isWinter(m[i]) && isFinite(v[i]) && !(skip && skip[i])){ const Y = NMW.winterYear(y[i], m[i]); let L = win.get(Y); if(!L){ L = []; win.set(Y, L); } L.push(v[i]); }
    if(!win.size) return out;
    const st = new Map();
    for(let i = 0; i < n; i++){
      if((skip && skip[i]) || !isFinite(v[i])) continue;
      let s = st.get(y[i]);
      if(s === undefined){
        const pool = []; for(let k = y[i] - 2; k <= y[i] + 2; k++){ const L = win.get(k); if(L) pool.push(...L); }
        if(pool.length >= 3){ const med = NMW.median(pool); s = {med, sd: 1.4826 * NMW.median(pool.map(x => Math.abs(x - med)))}; } else s = null;
        st.set(y[i], s);
      }
      if(s && v[i] - s.med > Math.max(NMW.PUMPED_FT, NMW.PUMPED_SD * s.sd)) out[i] = 1;
    }
    return out;
  };
  // Readings far from the well's own neighbours (the File Checker rule): |v - median of readings within 365 days either side|
  // > max(15 ft, 8 x 1.4826 x the well's median residual). Only wells with 8+ readings; a window needs 4+ readings.
  // t: times in days (any origin), v: values; one well. Returns Uint8Array (1 = jump).
  NMW.JUMP_FT = 15; NMW.JUMP_MAD = 8;
  NMW.jumpFlags = function(t, v){
    const n = v.length, out = new Uint8Array(n); if(n < 8) return out;
    const idx = [...Array(n).keys()].filter(i => isFinite(v[i]) && isFinite(t[i])).sort((a, b) => t[a] - t[b]);
    if(idx.length < 8) return out;
    const res = new Float64Array(n).fill(NaN);
    let lo = 0, hi = 0;
    for(let k = 0; k < idx.length; k++){
      const ti = t[idx[k]];
      while(t[idx[lo]] < ti - 365) lo++;
      while(hi + 1 < idx.length && t[idx[hi + 1]] <= ti + 365) hi++;
      if(hi - lo + 1 >= 4){ const w = []; for(let j = lo; j <= hi; j++) w.push(v[idx[j]]); res[idx[k]] = Math.abs(v[idx[k]] - NMW.median(w)); }
    }
    const mad = NMW.median(Array.from(res).filter(x => !isNaN(x))), thr = Math.max(NMW.JUMP_FT, NMW.JUMP_MAD * 1.4826 * (isFinite(mad) ? mad : 0));
    for(let i = 0; i < n; i++) if(res[i] > thr) out[i] = 1;
    return out;
  };

  /* ---- 6. Trends --------------------------------------------------------------------------------------------------- */
  // Theil-Sen: median of pairwise slopes; intercept = median(y - slope x)
  NMW.theilSen = function(x, y){
    const s = []; for(let i = 0; i < x.length; i++) for(let j = i + 1; j < x.length; j++) if(x[j] !== x[i]) s.push((y[j] - y[i]) / (x[j] - x[i]));
    if(!s.length) return {slope: NaN, intercept: NaN};
    const b = NMW.median(s); return {slope: b, intercept: NMW.median(y.map((v, k) => v - b * x[k]))};
  };
  // How much the Mann-Kendall variance must grow because neighbouring values are alike: residuals from the Theil-Sen line (less
  // each calendar month's mean when months are given and there are 36+ values), lag-1 autocorrelation r held to [0, 0.97],
  // factor (1 + r) / (1 - r). Fewer than 8 values: 1 (too few to estimate r).
  NMW.ar1Factor = function(x, y, slope, months){
    const n = y.length; if(n < 8 || !isFinite(slope)) return 1;
    let res = y.map((v, k) => v - slope * x[k]);
    if(months && n >= 36){ const by = {}; res.forEach((v, k) => { (by[months[k]] = by[months[k]] || []).push(v); });
      const mm = {}; for(const k in by) mm[k] = by[k].reduce((a, b) => a + b, 0) / by[k].length; res = res.map((v, k) => v - mm[months[k]]); }
    const mu = res.reduce((a, b) => a + b, 0) / n; let num = 0, den = 0;
    for(let i = 0; i < n; i++){ den += (res[i] - mu) * (res[i] - mu); if(i + 1 < n) num += (res[i] - mu) * (res[i + 1] - mu); }
    if(!(den > 0)) return 1;
    const r = Math.min(0.97, Math.max(0, num / den)); return (1 + r) / (1 - r);
  };
  // Mann-Kendall test on y (time order), tie-corrected, with the AR(1) correction when x is given. Two-sided p.
  NMW.mannKendall = function(y, x, months){
    const n = y.length; let S = 0;
    for(let i = 0; i < n - 1; i++) for(let j = i + 1; j < n; j++) S += Math.sign(y[j] - y[i]);
    const cnt = new Map(); y.forEach(v => cnt.set(v, (cnt.get(v) || 0) + 1)); let tie = 0; cnt.forEach(t => { if(t > 1) tie += t * (t - 1) * (2 * t + 5); });
    const f = x ? NMW.ar1Factor(x, y, NMW.theilSen(x, y).slope, months) : 1;
    const v = (n * (n - 1) * (2 * n + 5) - tie) / 18 * f;
    const z = v > 0 ? (S > 0 ? (S - 1) / Math.sqrt(v) : S < 0 ? (S + 1) / Math.sqrt(v) : 0) : 0;
    return {S, z, p: v > 0 ? 2 * (1 - NMW.normCdf(Math.abs(z))) : 1, f, n};
  };
  // Significance: 0.05 on maps, tables and summaries; 0.10 only for the Small Water Systems early-warning triggers.
  NMW.ALPHA = 0.05; NMW.ALPHA_EARLY_WARNING = 0.10;
  // Trend of a series (x = decimal years, y = values): Theil-Sen slope in y-units per year, intercept, Mann-Kendall p.
  NMW.trend = function(x, y, months){
    const ts = NMW.theilSen(x, y), mk = NMW.mannKendall(y, x, months);
    return {slope: ts.slope, intercept: ts.intercept, p: mk.p, z: mk.z, f: mk.f, n: y.length};
  };
  // Sign convention for rates shown to people: ft/yr, positive = water level rising. Depth slopes (+ = deeper) are negated.
  NMW.RATE_UNIT = 'ft/yr (+ = rising)';
  NMW.risingRate = depthSlope => (depthSlope === 0 ? 0 : -depthSlope);

  /* ---- 6b. Drought vs water level: could the best match be chance? ------------------------------------------------ */
  // Water level (standardized, trend removed by default) is correlated with normal scores of the mean precipitation over the
  // previous k years, k = 1..15, and the best k is kept. Picking the best of 15 with slow-changing water levels gives high r by
  // chance, so the same search is repeated with the years of precipitation shuffled 300 times (fixed seed: the same answer
  // every time); a link is reported only when p <= 0.05.
  NMW.DROUGHT_K_MAX = 15; NMW.SHUFFLES = 300; NMW.SHUFFLE_SEED = 20261123; NMW.DROUGHT_ALPHA = 0.05;
  NMW.lcg = seed => { let s = seed >>> 0; return () => (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296; };
  NMW.quantileSorted = (a, q) => { if(!a.length) return NaN; const p = (a.length - 1) * q, i = Math.floor(p), f = p - i; return i + 1 < a.length ? a[i] * (1 - f) + a[i + 1] * f : a[i]; };
  // P: Map(year -> precipitation); all: [{k, r}] for each period tried, in the order tried; corrOf(k, Q): r for period k with
  // precipitation Q (a Map), or null. Returns {p: for the best of the periods, pOne: Map(k -> p for that period alone), r95}.
  NMW.shuffleTest = function(P, all, corrOf){
    const ys = [...P.keys()].sort((a, b) => a - b), vals = ys.map(y => P.get(y)), rand = NMW.lcg(NMW.SHUFFLE_SEED), maxes = [], ge = new Map(all.map(e => [e.k, 0]));
    let best = null; for(const e of all) if(!best || e.r > best.r) best = e;
    for(let n = 0; n < NMW.SHUFFLES; n++){
      for(let i = vals.length - 1; i > 0; i--){ const j = Math.floor(rand() * (i + 1)), t = vals[i]; vals[i] = vals[j]; vals[j] = t; }
      const Q = new Map(ys.map((y, i) => [y, vals[i]])); let mx = -1;
      for(const e of all){ const r = corrOf(e.k, Q); if(r == null) continue; if(r > mx) mx = r; if(r >= e.r) ge.set(e.k, ge.get(e.k) + 1); }
      maxes.push(mx);
    }
    maxes.sort((a, b) => a - b);
    return {p: best ? (maxes.filter(m => m >= best.r).length + 1) / (NMW.SHUFFLES + 1) : 1,
      pOne: new Map([...ge].map(([k, c]) => [k, (c + 1) / (NMW.SHUFFLES + 1)])), r95: NMW.quantileSorted(maxes, 0.95)};
  };

  /* ---- 7. Matched wells: value(well, year) = a(well) + b(year) ----------------------------------------------------- */
  // series: array of Map(year -> value), one per well; wt: optional array of well weights.
  // Least squares by alternating means as a start, then iteratively reweighted least squares with Huber weights
  // (c = 1.345 x 1.4826 x median |residual|, at least 0.05), so outlying values count less. Median polish is not used:
  // it is biased on unbalanced networks. Only wells and years connected to the best-measured year are used.
  // Returns {years, b (null where no well), n, a (per well, NaN if unused), use (indices)}; b is relative to the first year with data.
  NMW.matchedWells = function(series, wt){
    const yrs = new Set(); series.forEach(m => m.forEach((v, y) => { if(isFinite(v)) yrs.add(y); }));
    const years = [...yrs].sort((a, b) => a - b), L = years.length, W = series.length, yi = new Map(years.map((y, i) => [y, i]));
    const ow = [], ot = [], ov = [];
    series.forEach((m, w) => m.forEach((v, y) => { if(isFinite(v)){ ow.push(w); ot.push(yi.get(y)); ov.push(v); } }));
    const a = new Float64Array(W).fill(NaN), b = new Array(L).fill(null), n = new Array(L).fill(0);
    if(!ov.length) return {years, b, n, a, use: []};
    const par = new Int32Array(W + L).map((_, i) => i), f = i => { while(par[i] !== i){ par[i] = par[par[i]]; i = par[i]; } return i; };
    const nT0 = new Int32Array(L); for(let i = 0; i < ov.length; i++){ nT0[ot[i]]++; const p = f(ow[i]), q = f(W + ot[i]); if(p !== q) par[p] = q; }
    let root = 0; for(let t = 1; t < L; t++) if(nT0[t] > nT0[root]) root = t;
    const rc = f(W + root), keep = []; for(let i = 0; i < ov.length; i++) if(f(ow[i]) === rc) keep.push(i);
    const byT = Array.from({length: L}, () => []), byW = new Map();
    for(const i of keep){ byT[ot[i]].push(i); let q = byW.get(ow[i]); if(!q){ q = []; byW.set(ow[i], q); } q.push(i); }
    const wv = i => (wt && wt[ow[i]] != null ? wt[ow[i]] : 1);
    const als = (A, B, h, iters, tol) => {
      for(let it = 0; it < iters; it++){
        let ch = 0;
        for(let t = 0; t < L; t++){ const I = byT[t]; if(!I.length) continue; let s = 0, q = 0;
          for(const i of I){ const w = wv(i) * (h ? h[i] : 1); s += w * (ov[i] - A[ow[i]]); q += w; }
          if(q > 0){ const nb = s / q; ch = Math.max(ch, Math.abs(nb - B[t])); B[t] = nb; } }
        byW.forEach((I, w) => { let s = 0, q = 0; for(const i of I){ const u = h ? h[i] : 1; s += u * (ov[i] - B[ot[i]]); q += u; } if(q > 0) A[w] = s / q; });
        if(ch < tol) break;
      }
    };
    const A = new Float64Array(W).fill(NaN), B = new Float64Array(L).fill(0);
    byW.forEach((I, w) => { A[w] = I.reduce((x, i) => x + ov[i], 0) / I.length; });
    als(A, B, null, 150, 0.001);
    const h = new Float64Array(ov.length).fill(1);
    for(let k = 0; k < 10; k++){
      const res = keep.map(i => Math.abs(ov[i] - A[ow[i]] - B[ot[i]]));
      const c = 1.345 * Math.max(0.05, 1.4826 * NMW.median(res));
      keep.forEach((i, j) => { h[i] = res[j] <= c ? 1 : c / res[j]; });
      const b0 = Float64Array.from(B); als(A, B, h, 25, 0.001);
      let ch = 0; for(let t = 0; t < L; t++) ch = Math.max(ch, Math.abs(B[t] - b0[t])); if(ch < 0.002) break;
    }
    let first = -1;
    for(let t = 0; t < L; t++){ n[t] = new Set(byT[t].map(i => ow[i])).size; if(n[t] > 0){ if(first < 0) first = t; b[t] = B[t]; } }
    if(first >= 0){ const b0 = B[first]; for(let t = 0; t < L; t++) if(b[t] != null) b[t] -= b0; byW.forEach((I, w) => { a[w] = A[w] + b0; }); }
    return {years, b, n, a, use: [...byW.keys()].sort((p, q) => p - q)};
  };

  /* ---- 8. Chemistry ---------------------------------------------------------------------------------------------- */
  // Nitrate is reported as N. The API serves NMBGMR nitrate as NO3 (x 4.427) labelled mg/L; divide it back.
  NMW.NO3_PER_N = 4.427;
  // NO3 to as N, kept to 6 significant digits so a value reported as 44.27 mg/L NO3 is 10 (not 10.000000000000002) as N
  NMW.no3ToN = v => (v == null || v === '' || !isFinite(+v)) ? v : +(+v / NMW.NO3_PER_N).toPrecision(6);
  // Non-detects count as 0 for every source (the API counts NMBGMR non-detects at their reporting limit).
  // Drinking-water standards (mg/L). "MCL" only for primary standards; TDS, sulfate and chloride are secondary standards.
  NMW.STANDARDS = {
    arsenic: {v: 0.010, type: 'primary'}, uranium: {v: 0.030, type: 'primary'}, nitrate: {v: 10, type: 'primary', note: 'as N'},
    fluoride: {v: 4, type: 'primary'}, tds: {v: 500, type: 'secondary'}, sulfate: {v: 250, type: 'secondary'}, chloride: {v: 250, type: 'secondary'}
  };
  // Charge balance (cations - anions) / (cations + anions) x 100: balanced <= 5%, acceptable <= 10%, suspect above (left out of
  // water-type and Piper summaries). Major ions are used together only when Ca, Mg, Na, HCO3, Cl and SO4 share a sample date.
  NMW.chargeBalanceClass = pct => (pct == null || !isFinite(pct)) ? 'insufficient' : Math.abs(pct) <= 5 ? 'balanced' : Math.abs(pct) <= 10 ? 'acceptable' : 'suspect';
  // The corrected well chemistry, built by the Chemistry Explorer (tools/build_corrected_wq.py) and published with it.
  // Its rows mirror the API collections they replace (nm_mcl_exceedance, nm_<analyte>_summary, nm_water_type, nm_ion_balance).
  NMW.WQ_CORRECTED_URL = 'https://steeltapejockey.github.io/NM-Water-Chemistry-Explorer/data/wq-corrected.json';
  NMW.WQ_CORRECTED_COLLECTIONS = ['nm_mcl_exceedance', 'nm_arsenic_summary', 'nm_nitrate_summary', 'nm_fluoride_summary', 'nm_uranium_summary',
    'nm_sulfate_summary', 'nm_chloride_summary', 'nm_tds_summary', 'nm_water_type', 'nm_ion_balance'];
  let wqPromise = null;
  NMW.loadCorrectedWQ = function(url){
    if(!wqPromise) wqPromise = fetch(url || NMW.WQ_CORRECTED_URL).then(r => { if(!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .catch(e => { wqPromise = null; throw e; });
    return wqPromise;
  };
  // features of one collection from the corrected file, shaped like the API's ({properties: {source, id, ...}}), or null
  NMW.correctedFeatures = function(data, coll){
    const c = data && data.collections && data.collections[coll]; if(!c) return null;
    return c.rows.map(r => { const p = {}; c.fields.forEach((k, i) => { p[k] = r[i]; }); return {properties: p}; });
  };
  // when the corrected file can't be loaded: fix what can be fixed on the API's own rows (NMBGMR nitrate back to as N)
  NMW.fixApiProperties = function(coll, p){
    if(p && p.source === 'NMBGMR'){
      if(coll === 'nm_nitrate_summary') ['min', 'max', 'mean', 'latest_value', 'earliest_value'].forEach(k => { if(p[k] != null) p[k] = NMW.no3ToN(p[k]); });
      if(coll === 'nm_mcl_exceedance' && p.nitrate != null){ p.nitrate = NMW.no3ToN(p.nitrate); const was = !!p.nitrate_exceeds; p.nitrate_exceeds = p.nitrate > 10;
        if(was && !p.nitrate_exceeds){ p.exceedance_count = Math.max(0, (p.exceedance_count || 1) - 1); p.any_exceedance = p.exceedance_count > 0; } }
    }
    return p;
  };

  /* ---- 8b. Metered pumping ---------------------------------------------------------------------------------------- */
  // A year's cleaned total = its diversion-meter readings summed, less the readings the OSE Meter Harvester flags as bad for
  // totals; the year is kept. (nm_water_methods.py meter_totals builds these from a harvest folder.)
  NMW.METER_BAD_FOR_TOTALS = ['NEG_CORRECTION', 'NEG_OTHER', 'ROLLOVER_SPIKE', 'SPIKE', 'IMPLAUSIBLE_RATE'];

  /* ---- 9. Matching rules (documented, deliberately different) ------------------------------------------------------ */
  // Small Water Systems (public supply wells): twins merged within 10 m when depths agree within 10%; OSE record within 5 m, or
  // 250 m when owner and depth (5 ft or 5%) agree. Hydrograph (monitoring wells): the API's well-correlation clusters; OSE record
  // within 40 m with depth within 25 ft or 15%, or the only precisely located POD within 15 m. See METHODS.md.
  NMW.MATCHING = {
    sws: {twinM: 10, twinDepthFrac: 0.10, oseM: 5, oseOwnerM: 250, oseDepthFt: 5, oseDepthFrac: 0.05},
    hd: {twins: 'nm_well_correlation clusters', oseM: 40, oseDepthFt: 25, oseDepthFrac: 0.15, oseSoleM: 15}
  };

  root.NMW = NMW;
  if(typeof module !== 'undefined' && module.exports) module.exports = NMW;
})(typeof window !== 'undefined' ? window : globalThis);
