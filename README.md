# NM Hydrograph Explorer

Composite groundwater-level hydrographs for New Mexico wells, from the NM Unified Water Data API.
This folder is complete: upload all of it and the site has everything it needs.

## What's here

| File | What it is |
|---|---|
| `index.html` | The whole app. Built from `source/`; don't edit it by hand. |
| `kriged/` | HUC-10 boundaries and the precomputed kriged basin averages (its own README explains the method). |
| `readings-snapshot.bin` | Every reading, packed, so the page loads fast. The page fetches anything newer from the API, so an old snapshot only slows the first visit. Rebuild it every few months with `npm run snapshot` (or let the weekly workflow do it, see below). |
| `nm-site-metadata.json` | Well details the API doesn't serve, including each well's vertical datum. |
| `literature-readings.csv` | Readings from NMBGMR open-file reports that the API doesn't have yet. |
| `nm-water-table.bin` | Regional water-table grid (NMBGMR 2026 Depth to Water Map v2). |
| `context-data.bin` | Context drawn under the composite and used in the area summary: U.S. Drought Monitor weekly area shares (state, counties, HUC-8s, HUC-10s), OSE metered pumping by well (cleaned totals: meter readings less those the harvester flags as bad for totals, the rule every NM water app shares; years implausible for the well itself, over 25,000 AF or far above its own usual year, are left out), and NMED public water systems. Rebuild with `tools/build-context-data.py`. |
| `source/nm-water-methods.js` | The rules shared by every NM water app (which readings count, water years, winters, trend test, matched wells, chemistry corrections, sign convention, API address). Same file in every app; don't edit it here. |
| `source/page.html`, `app.js`, `styles.css`, `data.js` | The app's source: layout and help, code, styling, built-in boundaries and the published numbers the area comparisons use (Myers 2022, Technical Report 34, Rinehart et al. 2016). |
| `build.mjs`, `package.json`, `package-lock.json` | `node build.mjs` rebuilds `index.html` from `source/`; `package.json` has shortcuts for the commands and lists Playwright, which `tools/build-snapshot.mjs` needs. `npm ci` installs it, then `npx playwright install chromium` fetches the browser. |
| `tools/` | `build-snapshot.mjs` (readings snapshot), `build-context-data.py` (drought, pumping and public water systems; reads the OSE meter harvest, the Drought vs Groundwater dashboard's Drought Monitor files and the small water systems tool's data) with `nm_water_methods.py` (the shared rules), `regress.py` + two `.json` files (regression test). |
| `.github/workflows/` | Optional, and kept out of the repository while Pages deploys from a branch. `pages.yml` publishes the site and rebuilds the snapshot every Sunday (it needs Pages set to GitHub Actions); `build-check.yml` checks `index.html` matches `source/`. |

## Water systems
The unconnected water-systems screen was removed on 2026-12-02: NM-Small-Water-Systems is the maintained tool for small community water systems, and the copy here had drifted from it (its own trend without a significance test).

## Shared methods
Which readings count (pumping or affected readings left out by default), water years, Nov–Feb winters, one value per well per year (the median of its monthly means), the trend test (Theil–Sen with a tie- and autocorrelation-corrected Mann–Kendall, p < 0.05), matched wells, the corrected chemistry the water-quality layers read (published by NM-Water-Chemistry-Explorer) and the sign of rates (+ = rising) are the same in every NM water app: `source/nm-water-methods.js`.

## Upload to GitHub
1. Delete the old files and folders in the repository.
2. Upload everything in this folder except `.github`, keeping the folders.
3. Settings → Pages → Source: **Deploy from a branch**, branch `main`, folder `/ (root)` (one time).

To have the snapshot rebuilt every Sunday instead, upload `.github/workflows/` as well and set Source to **GitHub Actions**. Use one or the other, not both.

## If you fork this
Two fallbacks point at the original site, `steeltapejockey.github.io/Hydrograph-Dashboard`: the kriged folder
(`KRIG_FALLBACK` in `source/app.js`) and `literature-readings.csv`. A fork keeps working because of them, but it
silently reads those two from the original site whenever its own copies are missing. Point them at your own site, or
make sure `kriged/` and `literature-readings.csv` are in your fork.

## Changing the app
Edit the files in `source/`, run `node build.mjs`, and upload `index.html` with the changed source file.
`node build.mjs --check` tells you whether `index.html` is up to date.

## Testing
```
python3 -m http.server 8765        # in this folder
python3 tools/regress.py            # in another terminal
```
