#!/bin/bash
# Runs every evening at 7pm (scheduled by setup_mac.sh). Most evenings it does nothing.
#  - Full update on Wednesdays (when Coles/Woolies change specials), or if the last one was 6+ days ago
#    (so a week your Mac was off just gets caught up next time it's on).
#  - Other evenings: a short Coles-only run while Coles items are still missing nutrition,
#    because Coles only lets a few dozen nutrition lookups through per run.
# Output goes to update.log. Run by hand with:  bash ~/protein-deals/update.sh --now

cd "$HOME/protein-deals" || exit 1
PY=.venv/bin/python
STAMP=.last_full_update
now=$(date +%s)
last=$(cat "$STAMP" 2>/dev/null || echo 0)
age_days=$(( (now - last) / 86400 ))

full=no
if [ "$1" = "--now" ] || [ "$age_days" -ge 6 ] || { [ "$(date +%u)" = "3" ] && [ "$age_days" -ge 1 ]; }; then
  full=yes
fi

missing_coles=$($PY - <<'EOF'
import json
try:
    items = json.load(open("docs/deals.json"))["items"]
    print(sum(1 for i in items if i["store"] == "coles" and not i.get("nutrition")))
except Exception:
    print(0)
EOF
)

if [ "$full" = yes ]; then
  echo "=== $(date) full update ==="
  $PY scraper/scrape.py || { echo "scrape failed"; exit 1; }
elif [ "$missing_coles" -gt 20 ]; then
  echo "=== $(date) Coles nutrition top-up ($missing_coles missing) ==="
  $PY scraper/scrape.py --stores coles || { echo "scrape failed"; exit 1; }
else
  exit 0
fi

git add docs/deals.json scraper/nutrition_cache.json
if git diff --cached --quiet; then
  echo "no changes"
else
  git commit -qm "Update deals $(date +%F)" && git push -q && echo "pushed to GitHub"
fi
[ "$full" = yes ] && echo "$now" > "$STAMP"
exit 0
