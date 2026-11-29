# Protein Deals

Phone app showing protein powder / bars / RTD shakes / other at Coles, Woolies and Chemist Warehouse,
ranked by $ per 10g protein and kcal per 10g protein.

- `scraper/` pulls products from the 3 stores into `docs/deals.json`
- `docs/` is the phone app (plain HTML, hosted free on GitHub Pages)
- `.github/workflows/scrape.yml` re-runs the scraper every Wednesday morning

## 1. First run on your laptop

```
pip install -r requirements.txt
python scraper/scrape.py --debug
```

Run one store at a time if something breaks: `--stores woolworths`, `--stores coles`, `--stores chemist`.
Open the app locally: `cd docs && python -m http.server`, then go to http://localhost:8000.

What to expect (checked against the live sites, Nov 2026):
- **Woolies**: about a minute. Nutrition comes straight from the search results.
- **Coles**: a few minutes. One extra request per product for nutrition (cached after the first run).
- **Chemist Warehouse**: first run is slow (about 8-10 min). It checks roughly 450 product pages once to get their SKUs,
  then later runs only do about 25 quick price requests. CW has no nutrition data on its site (the panel is a photo),
  so CW items show $/10g where the protein is in the name or description, and you add kcal by hand in the app.

## 2. Put it on your phone (one-time)

`bash ~/Desktop/protein-deals/setup_mac.sh` moves the project to `~/protein-deals`, creates the
GitHub repo, turns on GitHub Pages (from `/docs`) and schedules `update.sh` with launchd.

`update.sh` runs every evening at 7:07pm:
- full update on Wednesdays, or whenever the last full update is 6+ days old (catches up after the Mac was off)
- otherwise a Coles-only top-up while Coles items are missing nutrition
- commits and pushes `docs/deals.json`, so the phone app updates on its own
Log: `~/protein-deals/update.log`. Run it by hand: `bash ~/protein-deals/update.sh --now`.
Stop it: `launchctl unload ~/Library/LaunchAgents/com.proteindeals.update.plist`.

The repo is public (free GitHub Pages needs that), so anyone with the link can see the page.

## Maths

Protein in pack: P = p100 x m / 100  (or protein per serve x serves)
$ per 10g protein = 10 x price / P
kcal per 10g protein = 10 x kcal100 / p100  (kJ / 4.184 = kcal)

## Tweaks

- `scraper/stores.py`: `SEARCH_TERMS`, `MAX_PAGES`, `CW_SPECIAL_MIN_OFF`
- `scraper/parse.py`: `PROTEIN_BRANDS`, `EXCLUDE_WORDS`, category rules
- Missing nutrition: tap "add it" on the card; saved on your phone only.
- Red "Check data" line on a card = the numbers fail a sanity check (e.g. less than ~40 kcal per 10g protein,
  which is physically impossible since protein itself is ~17 kJ/g). Tap "Fix nutrition values" to correct it.
