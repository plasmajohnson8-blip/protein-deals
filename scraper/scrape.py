"""Pull protein products from Coles, Woolies and Chemist Warehouse into docs/deals.json.

    python scraper/scrape.py                      # all stores
    python scraper/scrape.py --stores coles       # just one
    python scraper/scrape.py --debug              # full tracebacks
"""
import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from parse import (best_size, categorise, check, enough_protein, is_protein_product,  # noqa: E402
                   pack_count, parse_size, protein_from_name)
from stores import STORES, Blocked  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "deals.json"
CACHE = ROOT / "scraper" / "nutrition_cache.json"


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return default


RECHECK_EMPTY_DAYS = 30  # products the store has no nutrition for get re-checked monthly


def cached_nutrition(cache, ck):
    """Returns cached nutrition, {} if recently confirmed to have none, or None if we should look it up."""
    nut = cache.get(ck)
    if nut is None:
        return None
    if "_none_since" in nut:
        since = datetime.fromisoformat(nut["_none_since"])
        return {} if (datetime.now(timezone.utc) - since).days < RECHECK_EMPTY_DAYS else None
    return nut


def protein_per_unit_ok(category, amount, unit):
    """'45g of protein' claims describe ONE bar/bottle. Only trust them for single-serve sized packs,
    otherwise a '22g protein per serve' claim on a 900g tub gets treated as the whole tub."""
    if category == "powder" or not amount:
        return False
    return (unit == "g" and amount <= 150) or (unit == "mL" and amount <= 600)


def run_store(key, cache, debug):
    store = STORES[key](cache)
    raw = [p for p in store.list_products() if is_protein_product(p["name"], p.get("brand", ""))]
    print(f"  {len(raw)} protein products found")
    raw.sort(key=lambda p: not p.get("on_special"))  # look up nutrition for specials first
    items, dropped = [], 0
    for i, p in enumerate(raw, 1):
        ck = f"{key}:{p['id']}"
        nut = cached_nutrition(cache, ck)
        if nut is None:
            try:
                nut = store.nutrition(p)
            except Exception as e:  # one bad product shouldn't kill the run
                if debug and not isinstance(e, Blocked):
                    traceback.print_exc()
                print(f"  ! nutrition failed for {p['name']}: {e}")
                nut = None
            if nut:
                cache[ck] = nut
            elif nut == {} and key != "chemist":  # store genuinely has none: don't re-ask every run
                cache[ck] = {"_none_since": datetime.now(timezone.utc).isoformat(timespec="minutes")}
            nut = nut or {}
        per_unit_first = key == "chemist"  # CW: "500ml 4 Pack" = 4 x 500ml
        amount, unit = best_size(parse_size(p.get("size_text"), per_unit_first) if p.get("size_text") else (None, None),
                                 p.get("_unit_size") or (None, None))
        if amount is None:
            amount, unit = parse_size(p["name"], per_unit_first)
        units = pack_count(p.get("size_text") or p["name"])
        if not enough_protein(nut, unit):
            dropped += 1
            continue
        category = categorise(p["name"], unit, amount, nut.get("protein_100"))
        # protein_pack = protein claimed per unit x number of units, used only when there's no label
        protein_pack, protein_source = None, None
        if protein_per_unit_ok(category, amount / units if amount else None, unit):
            from_name = protein_from_name(p["name"])
            per_unit = from_name or p.get("_protein_unit")
            if per_unit:
                protein_pack = per_unit * units
                protein_source = "name" if from_name else "description"
        items.append({
            **{k: v for k, v in p.items() if not k.startswith("_")},
            "pack_amount": amount, "pack_unit": unit,
            "category": category,
            "nutrition": nut,
            "protein_pack": protein_pack, "protein_source": protein_source,
            "flags": check(nut, amount),
        })
        if i % 20 == 0:
            print(f"  ...{i}/{len(raw)}")
    if dropped:
        print(f"  dropped {dropped} items with too little protein to count (e.g. protein lattes)")
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stores", default=",".join(STORES))
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    cache = load_json(CACHE, {})
    previous = load_json(OUT, {"items": [], "stores": {}})
    if previous.get("sample"):  # never carry the made-up preview data into real results
        previous = {"items": [], "stores": {}}
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="minutes"), "stores": {}, "items": []}

    for key in args.stores.split(","):
        print(f"[{key}]")
        try:
            items = run_store(key, cache, args.debug)
            out["items"] += items
            out["stores"][key] = {"ok": True, "count": len(items), "updated": out["updated"]}
        except Exception as e:
            if args.debug:
                traceback.print_exc()
            print(f"  FAILED: {e}")
            # keep last week's data for this store rather than showing nothing
            old = [x for x in previous["items"] if x["store"] == key]
            out["items"] += old
            prev = previous["stores"].get(key, {})
            out["stores"][key] = {"ok": False, "error": str(e)[:200], "count": len(old), "updated": prev.get("updated")}
        CACHE.write_text(json.dumps(cache, indent=1))

    # stores not run this time keep their old data
    for key, meta in previous["stores"].items():
        if key not in out["stores"]:
            out["stores"][key] = meta
            out["items"] += [x for x in previous["items"] if x["store"] == key]

    OUT.write_text(json.dumps(out, indent=1))
    print(f"wrote {len(out['items'])} items to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
