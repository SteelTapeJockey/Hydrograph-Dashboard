# One regression run for the whole tool.  python3 tools/regress.py [URL]   (needs the site served, e.g. python3 -m http.server 8765 in the site folder;
# set HTTPS_PROXY if the browser needs a proxy to reach the API; CHROME_PATH for a non-default Chrome)
import os, sys, json, time
from playwright.sync_api import sync_playwright
URL = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8765/index.html').split('#')[0]
fails, ok, errors = [], [], []
def check(name, cond, detail=''):
    (ok if cond else fails).append(name); print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(detail)), flush=True)
BOOT = "() => getComputedStyle(document.getElementById('boot')).display === 'none'"
CHART = "() => __hx.chart && __hx.wv.rows.length"
with sync_playwright() as p:
    proxy = {'server': os.environ['HTTPS_PROXY'], 'bypass': '127.0.0.1,localhost'} if os.environ.get('HTTPS_PROXY') else None
    b = p.chromium.launch(executable_path=os.environ.get('CHROME_PATH', '/usr/bin/google-chrome'), headless=True, proxy=proxy, args=['--no-sandbox'])
    ctx = b.new_context(viewport={'width': 1500, 'height': 950}, accept_downloads=True)
    def open_(hash_=''):
        pg = ctx.new_page(); pg.on('pageerror', lambda e: errors.append(str(e))); pg.goto(URL + hash_); pg.wait_for_function(BOOT, timeout=900000); return pg
    # 1. first visit (snapshot if present) and revisit
    t0 = time.time(); pg = open_(); first_s = time.time() - t0
    info = pg.evaluate("() => ({mode: __hx.boot.mode, n: __hx.rawN, max: __hx.boot.maxDate})")
    check('first visit loads all readings', info['n'] > 850000, info)
    check('first visit mode is snapshot+delta or full', info['mode'] in ('snapshot+delta', 'full'), info); print('  first visit', round(first_s, 1), 's', info)
    pg.wait_for_timeout(3000); pg.close(); pg = open_('#hydrographs?a=county%7CBernalillo')
    check('revisit uses the saved copy', pg.evaluate("() => __hx.boot.mode") == 'cache+delta')
    # 2. link restore selects the area
    pg.wait_for_function(CHART, timeout=180000); pg.wait_for_timeout(1500)
    s = pg.evaluate("() => ({area: __hx.state.areaSelection && __hx.state.areaSelection.label, screen: __hx.screen, n: __hx.wv.rows.length, all: __hx.wv.all.length})")
    check('link restores county + screen', s['area'] == 'County: Bernalillo' and s['screen'] == 'charts' and s['n'] > 0, s)
    # 3. Show control
    pg.click('#sa-values [data-v=first]'); pg.wait_for_timeout(1200)
    check('change since first: every line starts at 0', pg.evaluate("() => __hx.wv.rows.every(w => w.pts[0].y === 0 || w.pts.find(p => !p.flag).y === 0)"))
    pg.click('#sa-values [data-v=as]'); pg.click('#wv-step [data-step=year]'); pg.wait_for_timeout(1200)
    check('annual step draws', pg.evaluate("() => __hx.wv.stepUsed") == 'year')
    pg.click('#wv-step [data-step=raw]'); pg.wait_for_timeout(1200)
    # 4. period, link out, link back
    pg.evaluate("() => { const w = document.getElementById('yw-min'); w.value = 2000; w.dispatchEvent(new Event('input')); w.dispatchEvent(new Event('change')); }"); pg.wait_for_timeout(1500)
    h = pg.evaluate("() => (document.getElementById('btn-copylink').click(), 0) || location.hash"); pg.wait_for_timeout(600); h = pg.evaluate("() => location.hash")
    check('address carries the period', 'y0=2000' in h, h)
    pg2 = open_(h); pg2.wait_for_function(CHART, timeout=180000); pg2.wait_for_timeout(1500)
    check('link restores the period', pg2.evaluate("() => __hx.state.yearWindow.min") == 2000)
    pg2.close()
    # 5. trend table
    pg.evaluate("() => { const w = document.getElementById('yw-min'); w.value = ''; w.dispatchEvent(new Event('input')); w.dispatchEvent(new Event('change')); }"); pg.wait_for_timeout(1500)
    pg.click('#btn-trends'); pg.wait_for_timeout(600)
    check('trend table lists wells', pg.evaluate("() => document.querySelectorAll('#trend-body tr[data-s]').length") > 100)
    with pg.expect_download() as d: pg.click('#trend-csv')
    check('trend csv downloads', len(open(d.value.path()).read().splitlines()) > 100)
    pg.click('#trend-close')
    # 6. composite unchanged
    pg.click('#view-seg button[data-view=composite]'); pg.wait_for_timeout(9000)
    st = pg.evaluate("() => ['stat-nqual', 'stat-npoints', 'stat-meanchg', 'stat-medchg'].map(id => document.getElementById(id).textContent)")
    # with every reading: 725 wells of 2,270 and 73 years (wells within 10 m that are the same well are folded together); the shared
    # rule (disturbed readings left out, nm-water-methods.js) leaves the numbers checked here
    check('composite for Bernalillo still builds (about 680 wells of 2,157, 72 years with disturbed readings left out; water year 2027 is not finished at the 2026-10-21 newest reading, and wells within 10 m that are the same well are folded together)', 655 <= int(st[0].split(' of ')[0].replace(',', '')) <= 705 and st[1].replace(',', '') == '72', st)
    r5 = pg.evaluate("() => { __hx.otp.bin = 5; const r = __hx.computeComposite(); __hx.otp.bin = 1; return r && r.xvals ? {n: r.xvals.length, ok: r.xvals.every(x => (x - 1982) % 5 === 0)} : null; }")
    check('5-year time step puts the composite on 1980-84 ... bin middles', bool(r5) and r5['ok'] and r5['n'] > 5, r5)
    pg.click('#view-seg button[data-view=wells]'); pg.wait_for_timeout(1500)
    # 7. user readings
    open('/tmp/regress_user.csv', 'w').write('source,id,date,depth_to_water\nUSGS-NWIS,USGS-350256106390801,1930-03-01,10.5\n')
    pg.set_input_files('#import-file', '/tmp/regress_user.csv'); pg.wait_for_timeout(3000)
    check('user readings are added', '1 reading' in pg.inner_text('#import-status') or '1 reading(s) added' in pg.inner_text('#import-status'), pg.inner_text('#import-status'))
    # 8. record-reach filter drops wells but keeps their readings
    pg.evaluate("() => { __hx.state.filters.yearMin = null; }")
    n0 = pg.evaluate("() => __hx.wv.all.length")
    pg.evaluate("() => { const e = document.getElementById('year-min'); e.value = '2020'; e.dispatchEvent(new Event('input', {bubbles: true})); }"); pg.wait_for_timeout(2500)
    n1 = pg.evaluate("() => __hx.wv.all.length")
    check('last reading in or after 2020 drops wells', 0 < n1 < n0, (n0, n1))
    early = pg.evaluate("() => __hx.wv.rows.some(w => w.pts.some(p => p.year < 2020))")
    check('kept wells keep readings from before 2020', early)
    pg.evaluate("() => { const e = document.getElementById('year-min'); e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); }"); pg.wait_for_timeout(2000)
    # 9. compare periods
    pg.click('#btn-compare'); pg.wait_for_function("() => document.getElementById('cmp-body').children.length > 0", timeout=120000)
    check('compare periods fills the table', pg.evaluate("() => document.getElementById('cmp-body').children.length") > 0)
    check('compare summary and chart present', pg.evaluate("() => !!document.querySelector('#cmp-summary tr.cmp-key') && !!document.getElementById('cmp-hist')"))
    a = pg.evaluate("() => __hx.state && 1")
    with pg.expect_download() as dl: pg.click('#cmp-csv')
    check('compare CSV downloads', dl.value.suggested_filename.endswith('.csv'), dl.value.suggested_filename)
    pg.evaluate("() => document.getElementById('btn-copylink').click()"); pg.wait_for_timeout(600); hc = pg.evaluate("() => location.hash")
    pg.click('#cmp-close')
    pg3 = open_(hc); pg3.wait_for_function("() => !document.getElementById('cmp-modal').classList.contains('hidden') && document.getElementById('cmp-body').children.length > 0", timeout=240000)
    check('link reopens Compare periods with the same periods', 'ca=' in hc and pg3.evaluate("() => document.getElementById('cmp-a0').value") == hc.split('ca=')[1].split('-')[0], hc)
    pg3.close()
    # 10. Myers (2022) replication: the published well lists through the tool's readings (tools/myers-2022-groups.json)
    G = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'myers-2022-groups.json')))
    res = pg.evaluate("(G) => G.map(g => __hx.myersGroup(g.usgs_site_numbers, g.start_bin, g.end_bin))", G['groups'])
    drift, near = [], 0
    for g, r in zip(G['groups'], res):
        bl = g['tool_baseline']
        if r['qualifying'] != bl['qualifying'] or abs(r['meanChange'] - bl['mean_depth_change_ft']) > 0.3 or abs(r['medianChange'] - bl['median_depth_change_ft']) > 0.3:
            drift.append((g['name'][:30], r['qualifying'], r['meanChange'], r['medianChange'], bl))
        if abs(r['meanChange'] + g['published_wl_change_ft']['mean']) <= 1.5: near += 1
    check('Myers 2022 replication unchanged (12 groups: qualifying wells, mean and median change within 0.3 ft)', not drift, drift)
    check('Myers 2022: at least 9 of 12 group means within 1.5 ft of the published change', near >= 9, near)
    # 11. new tools: spread band, well influence, small multiples, period-trend colours, data issues, project file, report
    pg2 = open_('#hydrographs?a=county%7CSierra&v=c'); pg2.wait_for_function("() => __hx.chart && document.getElementById('stat-nqual').textContent !== '–'", timeout=240000); pg2.wait_for_timeout(2500)
    pg2.click('#toggle-iqr', force=True) if pg2.is_visible('#toggle-iqr') else pg2.evaluate("() => { const e = document.getElementById('toggle-iqr'); e.checked = true; e.dispatchEvent(new Event('change')); }")
    pg2.wait_for_timeout(2500)
    check('spread band (IQR) draws around the median', pg2.evaluate("() => !!(window._lastIqr && window._lastIqr.lo.some(v => v != null) && __hx.chart.data.datasets.some(d => d._iqr))"))
    pg2.click('#btn-influence'); pg2.wait_for_function("() => document.getElementById('inf-body').children.length > 0 && !/Working/.test(document.getElementById('inf-sum').textContent)", timeout=300000)
    nr = pg2.evaluate("() => document.querySelectorAll('#inf-body tr[data-s]').length"); nq = pg2.evaluate("() => parseInt(document.getElementById('stat-nqual').textContent.replace(/,/g, ''))")
    check('well influence ranks every well in the composite', nr == nq, (nr, nq))
    with pg2.expect_download() as dl: pg2.click('#inf-csv')
    check('well influence CSV downloads', len(open(dl.value.path()).read().splitlines()) == nq + 1)
    pg2.click('#inf-modal .hx-close')
    pg2.click('#btn-smallmult-c'); pg2.wait_for_timeout(2500)
    check('small multiples draws one tile per well', pg2.evaluate("() => document.querySelectorAll('#sm-grid .sm-tile canvas').length") >= min(24, nq))
    pg2.click('#sm-modal .hx-close')
    pg2.evaluate("() => { const e = document.getElementById('colorby-select'); e.value = 'ptrend'; e.dispatchEvent(new Event('change')); }"); pg2.wait_for_timeout(1500)
    check('map colours by the trend over the period', pg2.evaluate("() => document.getElementById('legend-body').textContent.includes('Theil') && /\\d/.test(document.getElementById('legend-body').textContent)"))
    # untick one source so the project carries a list filter that the area restore would otherwise re-tick
    pg2.evaluate("() => { const cb = [...document.querySelectorAll('#source-list input[data-src]:checked')].find(c => c.closest('label').textContent.includes('NMBGMR')); cb.checked = false; cb.dispatchEvent(new Event('change')); }")
    pg2.wait_for_timeout(3000); nq = pg2.evaluate("() => parseInt(document.getElementById('stat-nqual').textContent.replace(/,/g, ''))")
    proj = pg2.evaluate("async () => { const p = await __hx.projBuild(); return p; }")
    check('project file holds area, settings and filters', proj['kind'] == 'hydrograph-project' and proj['link'].get('a', '').startswith('county|') and len(proj['filters']['sources']) >= 1 and proj['otp']['method'] == 'fe', proj.get('link'))
    rep = pg2.evaluate("async () => await __hx.reportBuild()")
    check('area report builds (map, chart, statistics)', rep['wells'] == nq and pg2.evaluate("() => document.querySelectorAll('#hx-report img').length") == 2, rep)
    pg2.close()
    # 12. pumping flags, OSE production wells, vertical datum, data-issues report (Sierra County)
    pg4 = open_('#hydrographs?a=county%7CSierra'); pg4.wait_for_function(CHART, timeout=240000); pg4.wait_for_timeout(1500)
    pg4.evaluate("() => { const e = document.getElementById('rq-pump'); e.checked = true; e.dispatchEvent(new Event('change')); }"); pg4.wait_for_timeout(4000)
    pm = pg4.evaluate("() => ({n: __hx.pump.n, wells: __hx.pump.wells, on: __hx.state.readQ.pumpHeur})")
    check('likely pumped readings are found and left out', pm['on'] and pm['n'] > 100 and pm['wells'] > 10, pm)
    pg4.evaluate("() => { const e = document.getElementById('prod-filter'); e.value = 'noProd'; e.dispatchEvent(new Event('change')); }")
    pg4.wait_for_function("() => __hx.prod.checked.size > 0 && !__hx.prod.busy", timeout=300000); pg4.wait_for_timeout(2500)
    pr = pg4.evaluate("() => { const P = __hx.prod, m = [...P.by.values()]; return {checked: P.checked.size, matched: m.length, prod: m.filter(x => x.prod).length, failed: P.failed, active: __hx.state.activeSet.size}; }")
    check('OSE well records are matched and production wells left out', pr['checked'] > 100 and pr['matched'] > 0 and pr['failed'] == 0, pr)
    pg4.evaluate("() => document.getElementById('btn-mode-elevation').click()"); pg4.wait_for_function("() => __hx.datum.loaded", timeout=120000); pg4.wait_for_timeout(2000)
    dm = pg4.evaluate("() => ({ngvd: __hx.datum.ngvd, shifted: __hx.datum.shifted})")
    check('NGVD 29 site elevations are converted to NAVD 88', dm['ngvd'] > 10000 and dm['shifted'] == dm['ngvd'], dm)
    iss = pg4.evaluate("async () => { const r = await __hx.issuesBuild(null); const by = {}; r.rows.forEach(x => by[x[0]] = (by[x[0]] || 0) + 1); return by; }")
    check('data-issues report finds the known kinds of problems', all(iss.get(k, 0) > 0 for k in ['link_wells_too_far_apart', 'linked_wells_different_depths', 'reading_dated_in_future', 'likely_data_entry_error', 'likely_pumped_reading_not_qualified']), iss)
    pg4.close()
    pg3 = open_('#hydrographs')
    pg3.evaluate("(p) => __hx.projOpen(p)", proj); pg3.wait_for_function("() => __hx.state.areaSelection && document.getElementById('stat-nqual').textContent !== '–'", timeout=240000); pg3.wait_for_timeout(2000)
    n3 = pg3.evaluate("() => parseInt(document.getElementById('stat-nqual').textContent.replace(/,/g, ''))")
    check('project file reopens the same composite (area, unticked source, spread band)', n3 == nq and pg3.evaluate("() => __hx.state.showIqr") and pg3.evaluate("(n) => __hx.state.filters.sources.size", None) == len(proj['filters']['sources']), (n3, nq))
    pg3.close()
    # 13. regional water table, screened intervals, aquifer-outline area units, NMBGMR preset, decade step (Chaves County)
    sel = "([i, v]) => { const e = document.querySelector(i); e.value = v; e.dispatchEvent(new Event('change')); }"
    pg5 = open_('#hydrographs?a=county%7CChaves'); pg5.wait_for_function(CHART, timeout=240000); pg5.wait_for_function("() => __hx.wt.grid", timeout=120000); pg5.wait_for_timeout(2000)
    wt = pg5.evaluate("() => { const R = __hx.wt.res, a = []; for(let s = 0; s < R.length; s++) if(isFinite(R[s])) a.push(R[s]); a.sort((x, y) => x - y); return {n: a.length, med: a[a.length >> 1]}; }")
    check('regional water table: residual for 35,000+ wells, median within ±15 ft', wt['n'] > 35000 and abs(wt['med']) < 15, wt)
    n0 = pg5.evaluate("() => __hx.state.activeSet.size")
    pg5.evaluate(sel, ['#wt-filter', 'near']); pg5.wait_for_timeout(2500); n1 = pg5.evaluate("() => __hx.state.activeSet.size")
    pg5.evaluate(sel, ['#wt-filter', 'above']); pg5.wait_for_timeout(2500); n2 = pg5.evaluate("() => __hx.state.activeSet.size")
    pg5.evaluate(sel, ['#wt-filter', 'below']); pg5.wait_for_timeout(2500); n3b = pg5.evaluate("() => __hx.state.activeSet.size")
    pg5.evaluate(sel, ['#wt-filter', 'all']); pg5.wait_for_timeout(2500)
    check('water-table filter splits the selection (near + above + below <= all)', 0 < n1 < n0 and n2 > 0 and n3b > 0 and n1 + n2 + n3b <= n0, [n0, n1, n2, n3b])
    pg5.evaluate(sel, ['#colorby-select', 'wtres']); pg5.wait_for_timeout(1200)
    check('water-table map colour has a legend', 'mapped water table' in pg5.inner_text('#legend-body').lower())
    pg5.evaluate(sel, ['#colorby-select', 'source'])
    pg5.click('#view-seg button[data-view=composite]'); pg5.wait_for_timeout(8000)
    pg5.evaluate(sel, ['#group-mode', 'wtres']); pg5.wait_for_timeout(6000)
    gi = pg5.inner_text('#group-info'); pg5.evaluate(sel, ['#group-mode', 'off']); pg5.wait_for_timeout(1500)
    check('group by head against the regional water table draws groups', ' ft' in gi and '(' in gi, gi[:200])
    pg5.evaluate(sel, ['#ot-unitkind', 'huc10']); pg5.evaluate(sel, ['#ot-method', 'units']); pg5.wait_for_timeout(15000)
    hu = pg5.evaluate("() => { const r = __hx.computeComposite(); return r && r.unitsInfo ? r.unitsInfo : null; }")
    check('HUC-10 area units load their boundaries from kriged/ (not pending)', bool(hu) and not hu.get('pending') and hu.get('units', 0) >= 2, hu)
    pg5.evaluate(sel, ['#ot-method', 'fe']); pg5.wait_for_timeout(2000)
    pg5.evaluate(sel, ['#ot-unitkind', 'aquifer']); pg5.evaluate(sel, ['#ot-method', 'units']); pg5.wait_for_timeout(9000)
    au = pg5.evaluate("() => { const r = __hx.computeComposite(); return r && r.unitsInfo ? Object.assign({n: r.xvals.length}, r.unitsInfo) : null; }")
    check('area units by aquifer outline build (overlaps as own units)', bool(au) and au.get('kind') == 'aquifer' and au['units'] >= 2 and au['n'] > 20, au)
    ar = pg5.evaluate("() => { const m = __hx.aqUnitAreas(__hx.computeComposite().perWell.map(pw => { const x = new Map(); x._s = pw.site; return x; })); let t = 0; m.forEach(v => t += v); return t; }")
    check('aquifer unit areas add up to about the county (Chaves 15,700 km2)', 13000 < ar < 18500, ar)
    pg5.evaluate(sel, ['#ot-method', 'fe']); pg5.wait_for_timeout(3000)
    pg5.evaluate("() => document.getElementById('btn-nmbgmr-preset').click()"); pg5.wait_for_timeout(9000)
    pr5 = pg5.evaluate("() => { const r = __hx.computeComposite(); return {bin: __hx.state.otp.bin, ms: __hx.state.season.monthStart, me: __hx.state.season.monthEnd, nod: __hx.state.readQ.noDisturbed, x: r ? r.xvals : []}; }")
    check('NMBGMR preset: Nov-Feb, no pumping readings, decades plotted at 1955, 1965 ...', pr5['bin'] == 10 and pr5['ms'] == 11 and pr5['me'] == 2 and pr5['nod'] and len(pr5['x']) >= 4 and all(x % 10 == 5 for x in pr5['x']), pr5)
    iss5 = pg5.evaluate("async () => { const r = await __hx.issuesBuild(null); return r.rows.filter(x => x[0] === 'far_from_regional_water_table').length; }")
    check('data issues include wells far off the regional water table and their neighbours (500-2,000 statewide)', 500 < iss5 < 2000, iss5)
    pg5.evaluate("() => { const b = document.getElementById('btn-prod-check'); b.click(); }"); pg5.wait_for_function("() => __hx.prod.checked.size > 100 && !__hx.prod.busy", timeout=300000)
    sc = pg5.evaluate("() => { let m = 0, p = 0; __hx.prod.by.forEach(v => { m++; if(v.ptop > 0) p++; }); return {m, p}; }")
    check('OSE well records carry screened intervals', sc['m'] > 0 and sc['p'] > 0, sc)
    # 15. well detail drawer and card: construction from OSE and NMBGMR, schematic, every field (EB-011, Santa Fe County)
    s11 = pg5.evaluate("() => __hx.siteOf('NMBGMR~EB-011')")
    c11 = pg5.evaluate("(s) => __hx.wdConstruction(s)", s11)
    check('well detail: EB-011 gets its OSE screen (200-260 ft) and NMBGMR casing (5.04 in to 260 ft)', bool(c11.get('screens')) and c11['screens']['v'] == [{'top': 200, 'bot': 260}] and c11.get('casingDiam', {}).get('v') == 5.04 and c11.get('casingDepth', {}).get('v') == 260, c11)
    pg5.evaluate("(s) => __hx.wdOpen(s)", s11); pg5.wait_for_function("() => !document.querySelector('#wd-main .wd-loading')", timeout=120000)
    wd = pg5.evaluate("() => [document.body.classList.contains('wd-open'), document.querySelectorAll('#wd-main svg.wd-schem rect.wd-screen').length, document.querySelectorAll('#wd-main details.wd-all').length, /Owners|own_lname|addr1/.test(document.getElementById('wd-main').innerHTML)]")
    check('well detail drawer: schematic with the screen, every-field tables, no owner names or addresses', wd[0] and wd[1] == 1 and wd[2] >= 3 and not wd[3], wd)
    pg5.evaluate("() => __hx.wdClose()")
    pg5.evaluate("(s) => __hx.openCard(s)", s11); pg5.wait_for_function("() => document.getElementById('sw-detail') && !document.querySelector('#sw-detail .wd-loading')", timeout=120000)
    check('single-well card shows the same schematic', pg5.evaluate("() => document.querySelectorAll('#sw-detail svg.wd-schem').length") == 1)
    pg5.evaluate("() => document.getElementById('sw-close').click()")
    # 16. Weaver API address, and the newer Ocotillo collections (monitoring plans, water column, chemistry, isotopes, layers)
    check('readings come from the Weaver API address', 'weaver-api.newmexicowaterdata.org' in pg5.evaluate("() => performance.getEntriesByType('resource').map(e => e.name).filter(u => u.includes('/collections/nm_')).join(' ')"))
    s01 = pg5.evaluate("() => __hx.siteOf('NMBGMR~EB-001')")
    pg5.evaluate("(s) => __hx.wdOpen(s)", s01); pg5.wait_for_function("() => !document.querySelector('#wd-main .wd-loading')", timeout=120000)
    t01 = pg5.evaluate("() => document.getElementById('wd-main').innerText")
    check('well detail (EB-001): NMBGMR monitoring plan, water column, elevation method and major chemistry', all(k in t01 for k in ['La Cienega', 'Water column (NMBGMR)', 'Elevation method', 'Major ions']), t01[:300])
    s08 = pg5.evaluate("() => __hx.siteOf('NMBGMR~AR-0008')")
    pg5.evaluate("(s) => __hx.wdOpen(s)", s08); pg5.wait_for_function("() => !document.querySelector('#wd-main .wd-loading')", timeout=120000)
    t08 = pg5.evaluate("() => document.getElementById('wd-main').innerText")
    check('well detail (AR-0008): isotopes with a 14C apparent age', 'δ¹⁸O' in t08 and 'apparent age' in t08)
    n08 = pg5.evaluate("() => { const e = document.querySelector('#wd-main .wd-notes'); return e ? e.innerText : ''; }")
    check('well detail (AR-0008): "Reading this" notes with sources (short record, water column, deuterium excess, uncorrected 14C)', all(k in n08 for k in ['Taylor & Alley 2001', 'Jasechko & Perrone 2021', 'Deuterium excess', 'Plummer & Glynn 2013']) and 'mapped water table' not in n08, n08[:400])
    pg5.evaluate("() => __hx.wdClose()")
    pg5.evaluate("() => __hx.actLoad()"); pg5.wait_for_timeout(1500)
    act = pg5.evaluate("() => ({n: __hx.act.by ? __hx.act.by.size : 0, plans: __hx.act.groups.length})")
    check('NMBGMR actively monitored wells and their plans load (300+ wells, 10+ plans)', act['n'] > 300 and act['plans'] >= 10, act)
    lay = pg5.evaluate("async () => { const o = {}; for(const k of ['springs', 'amp', 'aem']) o[k] = (await __hx.ocoLayer(k)).getLayers().length; return o; }")
    check('NMBGMR map layers load (springs, project areas, AEM areas)', lay['springs'] > 500 and lay['amp'] > 20 and lay['aem'] >= 1, lay)
    # 14. State Engineer Technical Report 34: published 1965-66 changes of the observation wells, area by area (tools/tr34-1966-wells.json)
    H = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tr34-1966-wells.json')))
    hr = pg5.evaluate("(G) => G.map(g => __hx.histGroup(g.keys, 1965, 1966, g.published_dates_1966))", H['groups'])
    worst_mean = max(abs(-r['meanChange'] - g['published_mean_change_1965_1966_ft']) for r, g in zip(hr, H['groups']) if r['meanChange'] is not None)
    worst_fit = max(abs(-r['fitChange'] - g['published_mean_change_1965_1966_ft']) for r, g in zip(hr, H['groups']) if r['fitChange'] is not None)
    found = sum(r['found'] for r in hr); want = sum(g['n'] for g in H['groups'])
    check('TR 34 wells are all in the API', found == want, [found, want])
    check('TR 34: API readings on the published dates reproduce the published 1965-66 area means (within 0.1 ft)', worst_mean <= 0.1, [(g['area'], g['published_mean_change_1965_1966_ft'], r['meanChange'] and round(-r['meanChange'], 2)) for r, g in zip(hr, H['groups'])])
    print('  info: matched-wells fit 1960-71, change 1965-66 vs published mean:', [(g['area'], g['published_mean_change_1965_1966_ft'], r['fitChange'] and round(-r['fitChange'], 2)) for r, g in zip(hr, H['groups'])])
    # 17. published numbers for the area and the area summary (Chaves County: Myers table 14, TR 34 Roswell areas, Rinehart & Mamer 2017)
    pg5.wait_for_timeout(3000)
    pub = pg5.evaluate("""() => __hx.pubRender().map(r => ({src: r.src, title: r.title, pub: r.pub, tool: r.tool}))""")
    srcs = [r['src'] for r in pub]
    check('published numbers for Chaves County: Myers 2022 Roswell Basin, TR 34 Roswell areas, Rinehart & Mamer 2017 Roswell', any('table 14' in r['title'] for r in pub) and sum(1 for r in pub if r['src'] == 'tr34' and 'Roswell' in r['title']) == 2 and 'r17' in srcs, [r['title'] for r in pub])
    num = lambda t: float(t.replace('\u2212', '-').split(': ')[-1].split(' ')[0]) if t else None
    tr = [(r['title'], float(r['pub'].split(' ')[0]), num(r['tool'])) for r in pub if r['src'] == 'tr34']
    check('published numbers: TR 34 areas recomputed within 0.1 ft of the published means', tr and all(abs(a - b) <= 0.1 for _, a, b in tr), tr)
    pc = pg5.evaluate("() => { const d = document.getElementById('pub-strip'); return {open: d.open, cards: d.querySelectorAll('.pub-row').length, det: d.querySelectorAll('.pub-row .pub-det li').length, spark: d.querySelectorAll('.pub-spark svg').length, links: d.querySelectorAll('.pub-row a[href]').length}; }")
    check('published-number cards are open by default, with details, a chart for Myers and report links', pc['open'] and pc['cards'] == len(pub) and pc['det'] >= 3 * pc['cards'] and pc['spark'] >= 1 and pc['links'] >= 2, pc)
    summ = pg5.evaluate("async () => { const r = await __hx.areaSummary(); return r ? {text: r.text, refs: r.refs, change: r.numbers.change, pub: r.numbers.published.length} : null; }")
    check('area summary: composite change, sources, published numbers, no use of the mapped water table', bool(summ) and summ['change'] and 'Taylor & Alley 2001' in summ['refs'] and summ['pub'] >= 3 and summ['text'].count('mapped water table') == 1 and summ['text'].endswith('The mapped water table is not used in this summary.'), summ and summ['text'][:300])
    # 18. context under the composite: drought, metered pumping, public water systems (context-data.bin)
    pg5.evaluate("() => document.querySelector('#view-seg [data-view=composite]').click()"); pg5.wait_for_timeout(5000)
    cx = pg5.evaluate("""async () => { await __hx.ctxRender(); const c = __hx.ctx; return {last: c.data && c.data.usdm.last, drought: c.drought && c.drought.label, dv: c.drought ? c.drought.vals.filter(v => v).length : 0,
      pump: c.pump && c.pump.n, pumpYears: c.pump && c.pump.years ? c.pump.years.length : 0, pws: c.pws && c.pws.systems.length, pop: c.pws && c.pws.pop,
      vis: [...document.querySelectorAll('#ctx-strips .ctx-row')].map(e => getComputedStyle(e).display)}; }""")
    check('context (10-year steps here, so 3 decades since 2000): Drought Monitor for Chaves County, metered pumping and public water systems in the county', cx['last'] and cx['last'] >= '2026-01-01' and cx['drought'] == 'Chaves County' and cx['dv'] >= 3 and cx['pump'] and cx['pump'] > 50 and cx['pumpYears'] >= 20 and cx['pws'] and cx['pws'] >= 5 and cx['vis'] == ['block', 'block'], cx)
    cs = pg5.evaluate("async () => { const r = await __hx.areaSummary(); return r ? r.sentences.join(' ') : ''; }")
    check('area summary includes drought, metered pumping, public water systems and NMED static levels', all(k in cs for k in ['U.S. Drought Monitor', 'OSE meter readings', 'public water system', 'NMED recorded a one-time static water level']), cs[-700:])
    sw = pg5.evaluate("async () => { const l = __hx.swlList(); const g = await __hx.swlLayer(); return {n: l.length, flagged: l.filter(x => x.flags.length).length, markers: g.getLayers().length, box: !!document.getElementById('layer-nmed-swl')}; }")
    check('NMED static water levels: 1,500+ supply wells, map layer and checkbox, a few flagged', sw['n'] >= 1500 and sw['markers'] == sw['n'] and sw['box'] and 0 < sw['flagged'] < 50, sw)
    gw = pg5.evaluate("""() => { const G = __hx.gwfs, ri = G.regions.findIndex(r => r.name === 'Middle Rio Grande'); __hx.gwfsSelectRegion(ri);
      const a = {label: __hx.state.areaSelection.label, n: __hx.state.activeSet.size, subs: [...document.querySelectorAll('#gwfssub-select option')].length - 1};
      __hx.gwfsSelectSub(G.subs.findIndex(x => x.name === 'Albuquerque')); const b = {label: __hx.state.areaSelection.label, n: __hx.state.activeSet.size, region: document.getElementById('gwfs-select').selectedOptions[0].textContent};
      return {regions: G.regions.length, subsAll: G.subs.length, a, b}; }""")
    check('GWFS regions (10) and sub-regions (20): Middle Rio Grande lists its 4 sub-regions; Albuquerque is a smaller selection inside it', gw['regions'] == 10 and gw['subsAll'] == 20 and gw['a']['label'] == 'GWFS region: Middle Rio Grande' and gw['a']['subs'] == 4 and gw['b']['label'] == 'GWFS sub-region: Albuquerque' and 0 < gw['b']['n'] < gw['a']['n'] and gw['b']['region'] == 'Middle Rio Grande', gw)
    pg5.evaluate("() => { const e = document.getElementById('county-select'); const o = [...e.options].find(x => x.textContent.trim() === 'Chaves'); e.value = o.value; e.dispatchEvent(new Event('change')); }"); pg5.wait_for_timeout(3000)
    rep = pg5.evaluate("async () => { const r = await __hx.reportBuild(); return {pub: r.published, summ: !!r.summary, h: [...document.querySelectorAll('#hx-report h2')].map(e => e.textContent)}; }")
    check('area report has the area summary and the published-numbers table', rep['summ'] and rep['pub'] >= 3 and 'Area summary' in rep['h'] and 'Published numbers for this area' in rep['h'], rep)
    pg5.close()
    # 19. compare periods on the Composite view: every row from the same wells; "Chart only these wells" builds the composite from them
    pg6 = open_('#hydrographs?a=county%7CLea&v=c'); pg6.wait_for_function("() => __hx.chart && document.getElementById('stat-nqual').textContent !== '\u2013'", timeout=240000); pg6.wait_for_timeout(2500)
    # Since hx45 an open comparison is recomputed whenever the readings change, so let the background Ocotillo merge
    # land first; otherwise a recompute can start between a wait below and the read that follows it.
    try: pg6.wait_for_function("() => /months added/.test((document.getElementById('oco-status')||{}).textContent || '')", timeout=240000); pg6.wait_for_timeout(3000)
    except Exception: pass
    pg6.click('#btn-compare-c'); pg6.wait_for_function("() => !document.getElementById('cmp-modal').classList.contains('hidden')", timeout=60000)
    # type the periods right after opening, and watch the summary from that instant: before hx45 the computation started
    # on opening (preset years) could finish inside the 400 ms debounce and show its figure under the typed years (Lea: 31, true 22)
    seen6 = pg6.evaluate("() => new Promise(done => { for (const [id, v] of [['cmp-a0', 1980], ['cmp-a1', 1989], ['cmp-b0', 2015], ['cmp-b1', 2024]]) { const e = document.getElementById(id); e.value = String(v); e.dispatchEvent(new Event('input', {bubbles: true})); } const out = [], t = setInterval(() => { const s = document.getElementById('cmp-summary').textContent, m = s.match(/([\\d,]+) measured in both \\(/); if(m && /A: 1980\\u20131989/.test(s) && /B: 2015\\u20132024/.test(s)) out.push(+m[1].replace(/,/g, '')); }, 100); setTimeout(() => { clearInterval(t); done(out); }, 6000); })")
    pg6.wait_for_function("() => /measured in both \\(/.test(document.getElementById('cmp-summary').textContent)", timeout=120000)
    cs6 = pg6.inner_text('#cmp-summary'); import re as _re; m6 = _re.search(r'([\d,]+) measured in both \(', cs6); np6 = int(m6.group(1).replace(',', '')) if m6 else 0
    check('compare periods: every figure shown under the typed periods, from the moment they are typed, is the settled one (no result from the preset years)', bool(seen6) and all(x == np6 for x in seen6), (sorted(set(seen6)), np6))
    check('compare periods (Composite view, Lea 1980-89 vs 2015-24): paired wells counted, the ones left out are named, no row uses different wells', np6 >= 10 and 'Left out:' in cs6 and 'different wells' not in cs6.lower(), cs6[:400])
    n6 = pg6.evaluate("() => document.getElementById('cmp-body').children.length")
    check('compare periods: the per-well table lists only the paired wells', n6 == np6, (n6, np6))
    # compare periods, same months in both periods (2026-12 review, finding 5): on by default, counted, can be switched off; the trend rule scales with the period
    check('compare periods: same months in both periods is on by default and the summary says so; the rising/falling rule is stated per period', pg6.evaluate("() => document.getElementById('cmp-same').checked") and 'calendar months it was read in both' in cs6 and 'ft/yr in A' in cs6, cs6[:500])
    check('compare periods: the p-value is captioned as indicative (wells treated as independent)', 'treated as independent' in cs6)
    with pg6.expect_download() as dl6: pg6.click('#cmp-csv')
    check('compare CSV has the months_matched column', 'months_matched' in open(dl6.value.path()).readline(), dl6.value.suggested_filename)
    pg6.evaluate("() => { const e = document.getElementById('cmp-same'); e.checked = false; e.dispatchEvent(new Event('change', {bubbles: true})); }")
    pg6.wait_for_function("() => document.getElementById('cmp-summary').textContent.includes('All readings count')", timeout=120000)
    cs6c = pg6.inner_text('#cmp-summary'); m6c = _re.search(r'([\d,]+) measured in both \(', cs6c)
    check('compare periods: with same months off, the same wells are paired and the summary says all readings count', bool(m6c) and int(m6c.group(1).replace(',', '')) == np6, (m6c and m6c.group(1), np6))
    pg6.evaluate("() => { const e = document.getElementById('cmp-same'); e.checked = true; e.dispatchEvent(new Event('change', {bubbles: true})); }")
    pg6.wait_for_function("() => document.getElementById('cmp-summary').textContent.includes('calendar months it was read in both')", timeout=120000)
    pg6.click('#cmp-pairs'); pg6.wait_for_timeout(4000)
    pq = pg6.evaluate("() => ({act: [...__hx.state.activeSet].filter(s => !__hx.state.excludedSites.has(s)).length, q: window._lastComposite ? window._lastComposite.qualifying.length : -1})")
    cs6b = pg6.inner_text('#cmp-summary')
    check('Chart only these wells: the chart keeps only the paired wells, the composite is built from them and its change is shown', pq['act'] == np6 and 0 < pq['q'] <= np6 and 'Composite line of these' in cs6b, (pq, np6))
    pg6.click('#cmp-pairs'); pg6.wait_for_timeout(3000)
    act2 = pg6.evaluate("() => [...__hx.state.activeSet].filter(s => !__hx.state.excludedSites.has(s)).length")
    check('Show all selected wells again restores the set-aside wells', act2 > np6, (act2, np6))
    # the readings change with the comparison open (measurement type: logger readings only, then all again): it must be
    # recomputed both times; before hx45 it kept the figures from the old readings until a period or setting was edited
    fig6 = "() => { const s = document.getElementById('cmp-summary').textContent, m = s.match(/([\\d,]+) measured in both \\(/); return m ? +m[1].replace(/,/g, '') : null; }"
    pg6.evaluate("() => { const e = document.getElementById('rq-method'); e.value = 'logger'; e.dispatchEvent(new Event('change', {bubbles: true})); }")
    try: pg6.wait_for_function(f"() => {{ const n = ({fig6})(); return n != null && n < {np6}; }}", timeout=120000)
    except Exception: pass
    nl6 = pg6.evaluate(fig6)
    pg6.evaluate("() => { const e = document.getElementById('rq-method'); e.value = 'all'; e.dispatchEvent(new Event('change', {bubbles: true})); }")
    try: pg6.wait_for_function(f"() => ({fig6})() === {np6}", timeout=180000)
    except Exception: pass
    nb6 = pg6.evaluate(fig6)
    check('compare periods: an open comparison is recomputed when the readings change, and again when they change back', nl6 is not None and nl6 < np6 and nb6 == np6, (nl6, nb6, np6))
    pg6.close()
    # 20. 2026-12 review fixes: year labels, unfinished year, headline change from well-covered years, season halves, trend estimator
    pg7 = open_('#hydrographs?a=county%7CBernalillo&v=c'); pg7.wait_for_function("() => __hx.chart && document.getElementById('stat-nqual').textContent !== '\\u2013'", timeout=240000); pg7.wait_for_timeout(2500)
    sy = pg7.evaluate("""() => { const f = __hx.seasonYear, st = __hx.state, keep = st.waterYear; const o = {}; st.waterYear = true;
      o.irrOct = f(2019, 10, 4, 10); o.irrSep = f(2019, 9, 4, 10); o.fullOct = f(2019, 10, 1, 12); o.winterNov = f(2019, 11, 11, 2); o.winterJan = f(2020, 1, 11, 2); o.octDecOct = f(2019, 10, 10, 12); o.sepNovOct = f(2019, 10, 9, 11);
      st.waterYear = false; o.calOct = f(2019, 10, 1, 12); o.calWinterNov = f(2019, 11, 11, 2); st.waterYear = keep; return o; }""")
    check('water years: an October reading stays with its Apr-Oct irrigation season and Sep-Nov, but moves to the next water year in the full year and Oct-Dec; Nov-Feb winter is labelled by the year it ends in',
          sy == {'irrOct': 2019, 'irrSep': 2019, 'fullOct': 2020, 'winterNov': 2020, 'winterJan': 2020, 'octDecOct': 2020, 'sepNovOct': 2019, 'calOct': 2019, 'calWinterNov': 2020}, sy)
    lc = pg7.evaluate("""() => { const st = __hx.state, b = __hx.boot, keepMd = b.maxDate, keepW = st.waterYear, keepS = [st.season.monthStart, st.season.monthEnd]; const o = {};
      b.maxDate = '2026-10-21'; st.waterYear = true; st.season.monthStart = 1; st.season.monthEnd = 12; o.wy = __hx.lastCompleteYear(); st.waterYear = false; o.cal = __hx.lastCompleteYear(); st.waterYear = true;
      st.season.monthStart = 11; st.season.monthEnd = 2; o.winter = __hx.lastCompleteYear(); st.season.monthStart = 4; st.season.monthEnd = 10; o.irr = __hx.lastCompleteYear(); st.season.monthStart = 1; st.season.monthEnd = 12;
      b.maxDate = '2026-09-30'; o.sep30 = __hx.lastCompleteYear(); b.maxDate = '2026-09-29'; o.sep29 = __hx.lastCompleteYear();
      b.maxDate = keepMd; st.waterYear = keepW; st.season.monthStart = keepS[0]; st.season.monthEnd = keepS[1]; return o; }""")
    check('unfinished years: with the newest reading on 2026-10-21, water year 2026 is complete and 2027 is not; calendar 2026 is not; winter 2026 (Nov-Feb) is; Apr-Oct 2026 is not; 30 Sep counts as the end of the water year',
          lc == {'wy': 2026, 'cal': 2025, 'winter': 2026, 'irr': 2025, 'sep30': 2026, 'sep29': 2025}, lc)
    ub = pg7.evaluate("""() => { const r = __hx.computeComposite(), c = window._lastComposite, lo = __hx.lastCompleteYear(); const n = r.nSeries, m = r.medianSeries, fl = __hx.firstLast(m, n), fl0 = __hx.firstLast(m);
      return {last: r.xvals[r.xvals.length - 1], lo, unf: r.unfinished && r.unfinished.years, nF: n[fl[0]], nL: n[fl[1]], f: fl[0], f0: fl0[0], title: document.getElementById('stat-medchg').title, h: r.seasonCheck && r.seasonCheck.warn, sc: !!r.seasonCheck, expl: document.getElementById('explain-text').textContent}; }""")
    check('unfinished years: the Bernalillo composite stops at the last complete water year', ub['last'] <= ub['lo'] and (ub['unf'] is None or all(y > ub['lo'] for y in ub['unf'])), ub)
    check('headline change: measured from the first and last plotted years with at least 10 wells (Bernalillo\'s first year has about 7), and the tile says so', ub['nF'] >= 10 and ub['nL'] >= 10 and ub['f'] > ub['f0'] and 'at least 10 wells' in ub['title'], ub)
    check('season check: Bernalillo wells read in winter only change about as much as the all-year line (same wells, same years), so no caution', ub['sc'] and ub['h'] is False, ub)
    th = pg7.evaluate("""() => { const rows = Array.from(__hx.state.qualifyingSites).slice(0, 400).map(k => __hx.trendCheck(k)).filter(Boolean); const d = rows.map(r => Math.abs(r.site - r.theilSen)), o = rows.map(r => Math.abs(r.ols - r.theilSen));
      return {n: rows.length, maxTs: Math.max(...d), anyOlsDiff: o.some(v => v > 0.01)}; }""")
    check('trend estimator: the per-well trend behind the map colours, popups and drawer is the Theil-Sen slope (and differs from least squares for some wells)', th['n'] > 100 and th['maxTs'] < 1e-4 and th['anyOlsDiff'], th)
    pg7.close()
    pg8 = open_('#hydrographs?a=county%7CCurry&v=c'); pg8.wait_for_function("() => __hx.chart && document.getElementById('stat-nqual').textContent !== '\\u2013'", timeout=240000); pg8.wait_for_timeout(3500)
    hv = pg8.evaluate("""() => { const r = __hx.computeComposite(), h = r.seasonCheck, x = h && h.show; return {warn: h && h.warn, wells: h && h.wells, gap: x ? Math.abs(x.winter - x.all) : null, banner: document.getElementById('comp-banner').style.display, text: document.getElementById('comp-banner').textContent, expl: document.getElementById('explain-text').textContent.includes('so the season matters here')}; }""")
    check('season check: Curry County wells read in winter only change by 5 ft or more differently from the all-year line over the same years, so a caution shows with the winter option, and the explanation says so', bool(hv['warn']) and hv['gap'] >= 5 and hv['banner'] == 'block' and 'in winter only' in hv['text'] and 'Use winter readings only' in hv['text'] and hv['expl'], hv)
    pg8.evaluate("() => document.getElementById('cb-winter').click()"); pg8.wait_for_timeout(5000)
    wn = pg8.evaluate("() => ({ms: __hx.state.season.monthStart, me: __hx.state.season.monthEnd})")
    check('season check: the winter link sets the season to Nov-Feb', wn == {'ms': 11, 'me': 2}, wn)
    pg8.close()
    # 21. duplicate wells by position (2026-12): within 10 m, same depth and/or readings within 0.5 ft
    pg9 = open_('#hydrographs?a=county%7CBernalillo&v=c'); pg9.wait_for_function("() => __hx.dup && __hx.dup.stats", timeout=300000); pg9.wait_for_timeout(2000)
    ds = pg9.evaluate("() => ({s: __hx.dup.stats, split: __hx.dupSplit(), differ: __hx.dup.pairs.filter(p => p.dup && p.depthsDiffer).length, note: document.getElementById('dup-note').textContent, csv: document.getElementById('dup-csv').style.display})")
    check('duplicates by position: about 570 pairs of wells within 10 m are the same well, in about 550 groups, and 180 or more wells are folded in beyond the API links', 450 <= ds['s']['dupPairs'] <= 750 and 400 <= ds['s']['groups'] <= 750 and ds['s']['newWells'] >= 180, ds['s'])
    check('duplicates by position: every pair found resolves to one well, no merged pair has two known depths that differ, and the note and CSV link are shown', ds['split'] == 0 and ds['differ'] == 0 and 'within 10 m' in ds['note'] and ds['csv'] != 'none', ds)
    kp = pg9.evaluate("""() => { const k = __hx.dupKeep, same = (a, b) => { const x = k(a), y = k(b); return !!x && !!y && x.keep === y.keep; };
      return {oneDepthMissingReadingsAgree: same('9927', 'BC-0310') && k('9927').dropped !== k('BC-0310').dropped, nestedDifferentDepthsSameHeads: !same('SO-0158', 'SO-0159') && !same('USGS-350144106401101', 'USGS-350144106401103'), differentDepthsDifferentHeads: !same('USGS-350530106445204', 'USGS-350530106445202'), sameDepthReadingsDisagree: !same('USGS-330657107171701', 'USGS-330657107171702')}; }""")
    check('duplicates by position: wells with different depths are never merged (even with matching water levels), the same depth with readings that disagree stays separate, and a pair with one depth missing and agreeing readings is merged', all(kp.values()), kp)
    dr = pg9.evaluate("() => { const r = __hx.dupRows(); return {n: r.length, head: r[0].join(','), first: r[1] && r[1].length}; }")
    check('duplicates by position: the CSV lists the merged pairs with the reason', dr['n'] > 450 and 'why_the_same_well' in dr['head'] and 'merged_into_well_id' in dr['head'], dr)
    # 22. rules shared with the other NM water apps (nm-water-methods.js), 2026-12-02 review of the cross-app methods check
    sm = pg9.evaluate("""() => { const q = ['Site was being pumped', 'Site had been pumped recently', 'Water was cascading', 'Water level not affected by status', 'Static', 'Other', null].map(x => NMW.isDisturbed(x));
      const x = Array.from({length: 20}, (_, i) => 2000 + i), curved = x.map((_, i) => 30 + 0.05 * i * i), a = NMW.mannKendall(curved), b = NMW.mannKendall(curved, x), few = [1, 2, 3, 4, 5, 6, 7].map(v => v + 0.1 * (v % 2));
      return {version: NMW.version, q, readQ: __hx.state.readQ, box: document.getElementById('rq-nodist').checked, pA: a.p, pB: b.p, fB: b.f, fFew: NMW.mannKendall(few, few.map((_, i) => i)).f, rising: NMW.risingRate(2.5), wy: NMW.waterYear(2019, 10), winter: [10, 11, 2, 3].map(NMW.isWinter), no3: NMW.no3ToN(44.27)}; }""")
    check('shared rules: disturbed readings are left out by default (box ticked), the qualifier rule exempts "not affected", the trend test corrects for neighbouring years being alike (not with fewer than 8 years), rates are + = rising, winter is Nov-Feb',
          sm['version'] == '1.0.0' and sm['q'] == [True, True, True, False, False, True, False] and sm['readQ']['noDisturbed'] is True and sm['box'] is True and sm['pB'] > sm['pA'] and sm['fB'] > 1 and sm['fFew'] == 1 and sm['rising'] == -2.5 and sm['wy'] == 2020 and sm['winter'] == [False, True, True, False] and sm['no3'] == 10, sm)
    doc = {'version': 1, 'methods': '1.0.0', 'collections': {
        'nm_nitrate_summary': {'fields': ['source', 'id', 'latest_value'], 'rows': [['NMBGMR', 'TEST-1', 4.11]]},
        'nm_water_type': {'fields': ['source', 'id', 'water_type', 'charge_balance_pct'], 'rows': [['NMBGMR', 'TEST-1', 'Ca-HCO3', 2.5]]}}}
    WQ = '**/NM-Water-Chemistry-Explorer/data/wq-corrected.json'
    pg9.route(WQ, lambda r: r.fulfill(status=404, body='not found'))
    w1 = pg9.evaluate("""async () => { const r = await __hx.wqRowFor('nm_water_type', 'NMBGMR', 'TEST-1'); return {r, ok: __hx.wqOk()}; }""")
    pg9.unroute(WQ); pg9.evaluate("() => __hx.wqReset()")
    pg9.route(WQ, lambda r: r.fulfill(status=200, content_type='application/json', headers={'access-control-allow-origin': '*'}, body=json.dumps(doc)))
    w2 = pg9.evaluate("""async () => { const hit = await __hx.wqRowFor('nm_water_type', 'NMBGMR', 'TEST-1'), miss = await __hx.wqRowFor('nm_water_type', 'NMBGMR', 'NOPE'), other = await __hx.wqRowFor('nm_hardness', 'NMBGMR', 'TEST-1'),
      f = await __hx.wqFeatures('nm_nitrate_summary', 'source,id,latest_value'); return {hit, miss: miss === undefined, other, n: f.length, v: f[0] && f[0].properties.latest_value, ok: __hx.wqOk()}; }""")
    check('shared rules, chemistry: when the Chemistry Explorer file can be read the layers, filters and popups use its rows (a well without a row shows none; collections it does not cover stay with the API); when it cannot, the API rows are used',
          w1['r'] is None and w1['ok'] is False and w2['hit'] and w2['hit']['water_type'] == 'Ca-HCO3' and w2['miss'] and w2['other'] is None and w2['n'] == 1 and w2['v'] == 4.11 and w2['ok'] is True, [w1, w2])
    pg9.unroute(WQ)
    pm = pg9.evaluate("async () => { await __hx.ctxLoad(); const p = __hx.ctx.data.pump, tot = {}; p.pods.forEach(r => r[5].forEach((v, i) => { if(v != null) tot[r[4] + i] = (tot[r[4] + i] || 0) + v; })); const big = p.pods.reduce((m, r) => r[5].reduce((a, v) => v != null && v > a ? v : a, m), 0); return {method: p.method, lo: p.left_out, pods: p.pods.length, big, t2019: Math.round(tot[2019] || 0)}; }")
    check('pumping context: metered totals are the cleaned totals (flagged readings subtracted, the year kept) with implausible years for the well itself left out; no year over 25,000 AF; 2019 totals roughly 480,000 to 500,000 AF', 'cleaned totals' in pm['method'] and pm['lo'].get('over 10x its median', 0) > 100 and pm['lo'].get('over 3x its median and 2,000 AF', 0) > 20 and pm['big'] <= 25000 and 470000 <= pm['t2019'] <= 510000 and pm['pods'] > 16000, pm)
    pg9.close()
    # 23. several areas at once (2026-12-04): each pick is added, the wells are those in any area, chips remove one, the link and the project carry them
    pm1 = open_('#map'); pm1.wait_for_function("() => document.getElementById('county-select').options.length > 10", timeout=120000); pm1.wait_for_timeout(2000)
    PICK = "(v) => { const e = document.getElementById('county-select'); const o = [...e.options].find(o => o.textContent.trim() === v); e.value = o.value; e.dispatchEvent(new Event('change')); }"
    CNT = "() => parseInt(document.getElementById('sel-count').textContent.replace(/,/g, ''))"
    pm1.evaluate(PICK, 'Bernalillo'); pm1.wait_for_timeout(2500); cb = pm1.evaluate(CNT)
    pm1.evaluate(PICK, 'Sandoval'); pm1.wait_for_timeout(2500); cs = pm1.evaluate(CNT)
    one = pm1.evaluate("() => __hx.state.areaSelection.type")
    pm1.check('#area-multi'); pm1.evaluate(PICK, 'Bernalillo'); pm1.wait_for_timeout(3000)
    mu = pm1.evaluate("() => ({n: parseInt(document.getElementById('sel-count').textContent.replace(/,/g, '')), type: __hx.state.areaSelection.type, parts: __hx.state.areaSelection.parts.length, chips: document.querySelectorAll('#area-chips .chip').length, hash: location.hash})")
    check('several areas: picking a second county with "Select several areas" on gives the wells of both (the counties do not overlap, so the counts add), two chips, and both in the link', one == 'county' and mu['type'] == 'multi' and mu['parts'] == 2 and mu['chips'] == 2 and mu['n'] == cb + cs and 'Bernalillo' in mu['hash'] and 'Sandoval' in mu['hash'], [cb, cs, one, mu])
    pm1.click('#area-chips .chip:first-child button'); pm1.wait_for_timeout(2500)
    back = pm1.evaluate("() => ({n: parseInt(document.getElementById('sel-count').textContent.replace(/,/g, '')), type: __hx.state.areaSelection.type})")
    check('several areas: removing a chip goes back to one ordinary area with its own count', back['type'] == 'county' and back['n'] in (cb, cs), [back, cb, cs])
    pm1.evaluate(PICK, 'Sandoval' if back['n'] == cb else 'Bernalillo'); pm1.wait_for_timeout(2500)
    lk = pm1.evaluate("() => location.hash"); pm1.close()
    pm2 = open_(lk); pm2.reload(); pm2.wait_for_function(BOOT, timeout=900000); pm2.wait_for_function("() => __hx.state.areaSelection && __hx.state.areaSelection.type === 'multi'", timeout=240000); pm2.wait_for_timeout(3000)
    rl = pm2.evaluate("() => ({n: parseInt(document.getElementById('sel-count').textContent.replace(/,/g, '')), parts: __hx.state.areaSelection.parts.length, tick: document.getElementById('area-multi').checked})")
    check('several areas: the link reopens both areas with the box ticked', rl['n'] == cb + cs and rl['parts'] == 2 and rl['tick'], [rl, cb, cs])
    pm2.close()
    # 24. find a well by any name or ID (2026-12-04), now inside Location filters
    pf = open_('#map'); pf.wait_for_function("() => document.getElementById('county-select').options.length > 10", timeout=120000)
    lay = pf.evaluate("""() => ({h: document.querySelector('#tab-select .panel-h').textContent.trim(), groups: [...document.querySelectorAll('#tab-select > details.loc-group > summary')].map(x => x.textContent.trim()),
      countyInArea: !!document.querySelector('#grp-area #county-select') && !!document.querySelector('#grp-area #btn-draw') && !!document.querySelector('#grp-area #gwfs-select'), findInLoc: !!document.querySelector('#grp-loc #loc-find') && !!document.querySelector('#grp-loc #loc-radius'),
      findNotInArea: !document.querySelector('#grp-area #loc-find'), order: document.getElementById('grp-area').compareDocumentPosition(document.getElementById('grp-loc')) & Node.DOCUMENT_POSITION_FOLLOWING ? 'area first' : 'loc first'})""")
    check('choose location: the Map tab heading is "Choose location" with two sections, Area filters (draw, upload, county, basin, HUC, aquifer, study area, GWFS) and Location filters (the search box and radius)',
          lay['h'] == 'Choose location' and lay['groups'] == ['Area filters', 'Location filters'] and lay['countyInArea'] and lay['findInLoc'] and lay['findNotInArea'] and lay['order'] == 'area first', lay)
    pf.click('#loc-find'); pf.fill('#loc-find', '10S.03W.20.312A'); pf.wait_for_function("() => __hx.wfMeta() === 'ready'", timeout=120000); pf.wait_for_selector('#loc-results .loc-r', timeout=30000); pf.wait_for_timeout(500)
    fr = pf.evaluate("""() => { const f = q => __hx.wfSearch(q); return {name: f('10S.03W.20.312A')[0], loose: f('10s 03w 20 312a')[0], usgs: f('332533107102702').map(h => h.id), alt: f('17.35.24.322')[0], idLoose: f('qy0532')[0], plain: f('bartlett level').map(h => h.id), one: f('x').length, none: f('zzzzqq9').length}; }""")
    check('find a well: the API site name (any case, with or without dots and spaces), the USGS number, an alternate ID, the well ID without its dash and a plain name each find the right well; one character or a nonsense string finds nothing',
          fr['name'] and fr['name']['id'] == 'USGS-332533107102702' and fr['name']['score'] == 0 and fr['loose'] and fr['loose']['id'] == 'USGS-332533107102702' and fr['usgs'] == ['USGS-332533107102702'] and fr['alt'] and fr['alt']['id'] == 'QY-0532' and fr['alt']['field'] == 'Alternate ID' and fr['idLoose'] and fr['idLoose']['id'] == 'QY-0532' and fr['plain'][:1] == ['9642'] and fr['one'] == 0 and fr['none'] == 0, fr)
    rw = pf.evaluate("() => ({n: document.querySelectorAll('#loc-results .loc-r').length, txt: document.querySelector('#loc-results .loc-r').textContent, noAddr: !/Addresses and places/.test(document.getElementById('loc-results').textContent)})")
    pf.locator('#loc-results .loc-act').first.click(); pf.wait_for_timeout(500)
    pk = pf.evaluate("() => ({n: __hx.state.clickSelectedSites.size, btn: document.querySelector('#loc-results .loc-act').textContent.trim()})")
    pf.locator('#loc-results .loc-t').first.click(); pf.wait_for_timeout(2500)
    dw = pf.evaluate("() => ({open: document.body.classList.contains('wd-open'), title: document.getElementById('wd-title').textContent})")
    check('find a well: the result names the field that matched, a township-range site name is not sent to the address finder, Select adds the well to the picked wells, and clicking the result opens its details', rw['n'] == 1 and 'Site name: 10S.03W.20.312A' in rw['txt'] and rw['noAddr'] and pk['n'] == 1 and pk['btn'].startswith('Selected') and dw['open'] and dw['title'] == 'USGS-332533107102702', [rw, pk, dw])
    pf.close()
    pl = open_('#hydrographs?a=county%7CBernalillo'); pl.wait_for_function("() => document.getElementById('stat-nqual') && document.getElementById('stat-nqual').textContent.trim() !== '\u2013'", timeout=300000); pl.wait_for_selector('#wv-rows .wv-r', timeout=120000)
    pl.evaluate("() => __hx.wfLoadMeta()"); pl.wait_for_function("() => __hx.wfMeta() === 'ready'", timeout=120000)
    wi = pl.evaluate("""() => { for(const r of document.querySelectorAll('#wv-rows .wv-r')){ const s = +r.dataset.s, nm = __hx.wfNameOf(s); if(nm && nm !== String(__hx.siteId(s))) return {s, nm, id: String(__hx.siteId(s))}; } return null; }""")
    pl.fill('#wv-search', wi['nm'].lower().replace('.', ' ')); pl.wait_for_timeout(700)
    wl = pl.evaluate("() => [...document.querySelectorAll('#wv-rows .wv-r')].map(r => +r.dataset.s)")
    pl.fill('#wv-search', ''); pl.wait_for_timeout(700); wall = pl.evaluate("() => document.querySelectorAll('#wv-rows .wv-r').length")
    check('wells list: the search box above the list also finds a well by its site name (not only by its ID), and clearing it brings the whole list back', wi and wi['s'] in wl and 1 <= len(wl) <= 20 and wall > 100, [wi, wl[:5], wall])
    pl.close()
    # 25. location filters (2026-12-04): water systems, coordinates, OSE PODs, city limits, addresses; wells within a radius and inside a city; links
    pq = open_('#map'); pq.wait_for_function("() => document.getElementById('county-select').options.length > 10", timeout=120000)
    pq.click('#loc-find'); pq.evaluate("() => __hx.ctxLoad()"); pq.wait_for_function("() => __hx.ctx && __hx.ctx.data", timeout=120000)
    CN = "() => parseInt(document.getElementById('sel-count').textContent.replace(/,/g, ''))"
    r1 = pq.evaluate("() => __hx.locSearch('ABIQUIU MDWCA')"); r2 = pq.evaluate("() => __hx.locSearch('NM3500221')"); r3 = pq.evaluate("() => __hx.locSearch('32.5123, -107.1')"); r4 = pq.evaluate("() => __hx.locSearch('-107.1 32.5123')")
    pc = pq.evaluate("() => [__hx.locParseCoord('32.5, -107.1'), __hx.locParseCoord('40.1, -107.1'), __hx.locParseCoord('hello'), __hx.locParseCoord('1100 2')]")
    check('location filters: a water system is found by name or by its NM number, and a latitude and longitude (either order, minus sign optional) is recognised and nothing outside New Mexico is', 'ABIQUIU MDWCA' in r1['pws'] and r2['pws'][:1] == ['ABIQUIU MDWCA'] and r3['coord'] == '32.51230, -107.10000' and r4['coord'] == '32.51230, -107.10000' and pc[0] and pc[0]['lat'] == 32.5 and pc[0]['lon'] == -107.1 and pc[1] is None and pc[2] is None and pc[3] is None, [r1, r2, r3, r4, pc])
    pq.evaluate("() => { document.getElementById('loc-radius').value = '5'; document.getElementById('loc-unit').value = 'mi'; return __hx.locSearch('NM3500221'); }")
    key = pq.evaluate("() => __hx.locItems().find(k => k.startsWith('pws:'))"); btn = pq.evaluate("() => document.querySelector('#loc-results .loc-act').textContent.trim()")
    pq.evaluate("k => __hx.locAct(k)", key); pq.wait_for_timeout(3000)
    nr = pq.evaluate("() => ({t: __hx.state.areaSelection.type, l: __hx.state.areaSelection.label, n: __hx.state.areaSelection.polygons.length, near: __hx.state.areaSelection.near && __hx.state.areaSelection.near.km})")
    cw = pq.evaluate(CN)
    check('location filters: "Wells within 5 mi" of a water system makes a circle around each of its wells (5 mi = 8.05 km) and picks the wells inside them', btn == 'Wells within 5 mi' and nr['t'] == 'near' and 'ABIQUIU MDWCA' in nr['l'] and nr['n'] >= 1 and abs(nr['near'] - 8.04672) < 0.001 and 0 < cw < 5000, [btn, nr, cw])
    pq.check('#area-multi'); pq.evaluate("() => { document.getElementById('loc-radius').value = '1'; return __hx.locSearch('Socorro'); }")
    ci = pq.evaluate("() => ({keys: __hx.locItems(), st: document.getElementById('loc-results').textContent})")
    pkey = next((k for k in ci['keys'] if k.startswith('place:')), None)
    check('location filters: a city or town is found with its Census limits ("Wells inside"), and an address finder result for a place the Census already lists is not repeated', pkey == 'place:3573540' and 'Wells inside' in ci['st'], ci)
    pq.evaluate("k => __hx.locAct(k)", pkey); pq.wait_for_timeout(3000)
    mu = pq.evaluate("() => ({t: __hx.state.areaSelection.type, parts: (__hx.state.areaSelection.parts || []).map(p => p.label), chips: [...document.querySelectorAll('#area-chips .chip span')].map(x => x.textContent)})")
    nmulti = pq.evaluate(CN); lk = pq.evaluate("() => (document.getElementById('btn-copylink').click(), 0) || location.hash"); pq.wait_for_timeout(300); lk = pq.evaluate("() => location.hash")
    check('location filters: with "Select several areas" the circle and the city limits join into two areas with two chips, and the link carries both (near|… and place|…)', mu['t'] == 'multi' and len(mu['parts']) == 2 and len(mu['chips']) == 2 and 'near%7C5mi%7C' in lk and 'place%7C3573540%7CSocorro' in lk and nmulti > cw, [mu, nmulti, cw, lk[:200]])
    pq.close()
    pr = open_(lk); pr.wait_for_function("() => __hx.state.areaSelection && __hx.state.areaSelection.type === 'multi'", timeout=240000); pr.wait_for_timeout(3000)
    rs = pr.evaluate("() => ({parts: __hx.state.areaSelection.parts.map(p => p.type), box: document.getElementById('area-multi').checked, n: parseInt(document.getElementById('sel-count').textContent.replace(/,/g, ''))})")
    check('location filters: the link reopens the circles and the city limits with the same wells', sorted(rs['parts']) == ['near', 'place'] and rs['box'] and rs['n'] == nmulti, [rs, nmulti])
    pr.evaluate("() => { document.getElementById('loc-radius').value = '2'; return 0; }")
    po = pr.evaluate("() => __hx.locSearch('RG 12342')"); pa = pr.evaluate("() => __hx.locSearch('1100 Second St NW Albuquerque')")
    check('location filters: an OSE POD number (spaces or dash) finds the POD, and a street address finds one match in Albuquerque', 'RG-12342' in po['pod'] and po['podSt'] == 'done' and pa['addrSt'] == 'done' and len(pa['addr']) >= 1 and 'Albuquerque' in pa['addr'][0], [po, pa])
    pr.close()
    b.close()
check('no page errors', not errors, errors)
print(f'\n{len(ok)} passed, {len(fails)} failed'); sys.exit(1 if fails else 0)
