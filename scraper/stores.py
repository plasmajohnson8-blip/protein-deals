"""One adapter per store. Each has .list_products() and .nutrition(item).

These hit the stores' own website endpoints (not public APIs), so they WILL break
when a store changes its site. When one breaks, run with --debug and paste the error.
"""
import json
import random
import re
import time
from urllib.parse import quote

from curl_cffi import requests

from parse import (EXCLUDE_WORDS, PROTEIN_BRANDS, PROTEIN_WORDS, nutrition_from_pairs, size_from_unit_price,
                   slugify, to_float)

SEARCH_TERMS = ["protein", "whey", "musashi"]
MAX_PAGES = 4          # per search term, normal (non-special) results
SPECIAL_PAGES = 15     # per search term, specials-only results (stops early when they run out)
DELAY = 0.8            # seconds between requests, be polite
# Coles' bot protection (Imperva) starts refusing after a few hundred quick product lookups,
# so nutrition lookups are slow and capped per run. They're cached, so each run fills in more.
COLES_DETAIL_DELAY = 3.0
COLES_MAX_LOOKUPS = 120
BLOCK_MARKERS = ("request unsuccessful", "incapsula incident", "pardon our interruption")


class Blocked(Exception):
    pass


def session():
    s = requests.Session(impersonate="chrome")
    s.headers.update({"Accept-Language": "en-AU,en;q=0.9"})
    return s


def is_blocked(r):
    body = r.text[:5000].lower()
    return r.status_code in (403, 429) or any(m in body for m in BLOCK_MARKERS)


def _check(r, store):
    if is_blocked(r):
        raise Blocked(f"{store}: the store's bot protection is refusing requests right now (rate limited). "
                      "Wait 30-60 minutes and run again.")
    r.raise_for_status()
    return r


def coles_slugs(brand, name, size, pid):
    """Coles product URLs are lowercase with spaces turned into hyphens, but they KEEP some
    punctuation (verified: "bodie'z-protein-water-...", "ultra-high-protein-(31g)-tub-...").
    Exact rules for + % & are unknown, so return a few candidates, most likely first."""
    text = " ".join(filter(None, [brand, name, size])).lower()
    cands = ["-".join(text.split()),
             re.sub(r"[^a-z0-9'()]+", "-", text).strip("-"),
             slugify(text)]
    out = []
    for c in cands:
        c = f"{c}-{pid}"
        if c not in out:
            out.append(c)
    return out


# ---------------------------------------------------------------- Woolworths
def woolies_unit_size(p):
    """CupPrice 1.49 + CupMeasure '100G' at Price 5.50 -> 369g."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)", str(p.get("CupMeasure") or ""))
    if not m:
        return None, None
    return size_from_unit_price(p.get("Price"), p.get("CupPrice"), m.group(1), m.group(2))


class Woolworths:
    name = "woolworths"
    base = "https://www.woolworths.com.au"

    def __init__(self, cache=None):
        self.s = session()
        _check(self.s.get(self.base + "/"), self.name)  # sets the cookies the API wants

    def list_products(self):
        seen = {}
        # Pass 1: specials only, all pages (~340 "protein" specials, checked Nov 2026).
        # Pass 2: normal relevance search, first few pages, for non-special items.
        passes = [(term, True, SPECIAL_PAGES) for term in SEARCH_TERMS] + [(t, False, MAX_PAGES) for t in SEARCH_TERMS]
        for term, specials, max_pages in passes:
            for page in range(1, max_pages + 1):
                body = {
                    "Filters": [], "IsSpecial": specials, "PageNumber": page, "PageSize": 36,
                    "SearchTerm": term, "SortType": "TraderRelevance",
                    "Location": f"/shop/search/products?searchTerm={term}",
                }
                r = _check(self.s.post(self.base + "/apis/ui/Search/products", json=body,
                                       headers={"Origin": self.base, "Referer": self.base + body["Location"]}), self.name)
                groups = r.json().get("Products") or []
                if not groups:
                    break
                for g in groups:
                    for p in g.get("Products") or []:
                        code = str(p.get("Stockcode"))
                        if code in seen or p.get("Price") is None:
                            continue
                        seen[code] = {
                            "store": self.name, "id": code,
                            "name": p.get("DisplayName") or p.get("Name") or "",
                            "brand": p.get("Brand") or "",
                            "url": f"{self.base}/shop/productdetails/{code}/{p.get('UrlFriendlyName', '')}",
                            "image": p.get("MediumImageFile") or p.get("SmallImageFile"),
                            "price": p.get("Price"), "was": p.get("WasPrice"),
                            "on_special": bool(p.get("IsOnSpecial")),
                            "promo": "Half price" if p.get("IsHalfPrice") else "",
                            "size_text": p.get("PackageSize") or "",
                            "market": bool(p.get("IsMarketProduct")),  # third-party online seller
                            "_unit_size": woolies_unit_size(p),
                            "_attrs": p.get("AdditionalAttributes") or {},
                        }
                time.sleep(DELAY)
        return list(seen.values())

    @staticmethod
    def _pairs_from_attrs(attrs):
        pairs = []
        raw = attrs.get("nutritionalinformation")
        if raw:
            try:
                info = json.loads(raw) if isinstance(raw, str) else raw
                for a in info.get("Attributes", []):
                    pairs.append((a.get("Name", ""), a.get("Value")))
            except (ValueError, AttributeError):
                pass
        for k, v in attrs.items():
            kl = k.lower()
            if "servingsize" in kl:
                pairs.append(("Serving Size", v))
            elif "servingsperpack" in kl:
                pairs.append(("Servings Per Pack", v))
        return pairs

    def nutrition(self, item):
        found = nutrition_from_pairs(self._pairs_from_attrs(item.get("_attrs", {})))
        if "protein_100" in found or "protein_serve" in found:
            return found
        r = _check(self.s.get(f"{self.base}/apis/ui/product/detail/{item['id']}"), self.name)
        j = r.json()
        pairs = self._pairs_from_attrs(j.get("AdditionalAttributes") or {})
        for n in j.get("NutritionalInformation") or []:
            for basis, val in (n.get("Values") or {}).items():
                pairs.append((f"{n.get('Name', '')} {basis}", val))
        time.sleep(DELAY)
        return nutrition_from_pairs(pairs)


# ---------------------------------------------------------------- Coles
SLUG_SAFE = "'()-"


def coles_unit_size(pricing):
    """pricing.unit {price: 8.25, ofMeasureQuantity: 1, ofMeasureUnits: 'l'} at now 3.30 -> 400mL."""
    u = pricing.get("unit") or {}
    return size_from_unit_price(pricing.get("now"), u.get("price"), u.get("ofMeasureQuantity"), u.get("ofMeasureUnits"))


class Coles:
    name = "coles"
    base = "https://www.coles.com.au"
    img = "https://productimages.coles.com.au/productimages"

    def __init__(self, cache=None):
        self.s = session()
        self.lookups = 0
        self.paused = False
        html = _check(self.s.get(self.base + "/"), self.name).text
        m = re.search(r'"buildId"\s*:\s*"([^"]+)"', html)
        if not m:
            raise Blocked("coles: couldn't find the Next.js buildId on the homepage (site changed or blocked).")
        self.build = m.group(1)

    def _data(self, path, **params):
        r = self.s.get(f"{self.base}/_next/data/{self.build}/en/{path}.json", params=params)
        return _check(r, self.name).json()

    def list_products(self):
        seen = {}
        passes = [(t, True, SPECIAL_PAGES) for t in SEARCH_TERMS] + [(t, False, MAX_PAGES) for t in SEARCH_TERMS]
        for term, specials, max_pages in passes:
            for page in range(1, max_pages + 1):
                params = {"q": term, "page": page}
                if specials:
                    params["filter_Special"] = "all"  # verified: returns only specials
                res = self._data("search/products", **params)["pageProps"]["searchResults"]
                results = [x for x in res.get("results", []) if x.get("_type") == "PRODUCT"]
                if not results:
                    break
                for p in results:
                    pid = str(p.get("id"))
                    pr = p.get("pricing") or {}
                    if pid in seen or pr.get("now") is None:
                        continue
                    was = pr.get("was") or None
                    slugs = coles_slugs(p.get("brand"), p.get("name"), p.get("size"), pid)
                    uris = p.get("imageUris") or []
                    seen[pid] = {
                        "store": self.name, "id": pid,
                        "name": " ".join(filter(None, [p.get("brand"), p.get("name")])),
                        "brand": p.get("brand") or "",
                        "url": f"{self.base}/product/{quote(slugs[0], safe=SLUG_SAFE)}", "_slugs": slugs,
                        "image": (self.img + uris[0]["uri"]) if uris else None,
                        "price": pr.get("now"), "was": was,
                        "on_special": bool(was and was > pr["now"]) or pr.get("promotionType") == "SPECIAL",
                        "promo": pr.get("offerDescription") or "",
                        "size_text": p.get("size") or "",
                        "_unit_size": coles_unit_size(pr),
                    }
                if page * 48 >= (res.get("noOfResults") or 0):
                    break
                time.sleep(DELAY)
        return list(seen.values())

    @staticmethod
    def _pairs(nut):
        serves = nut.get("servingsPerPackage") or nut.get("servingsPerPack")  # live key is servingsPerPackage
        pairs = [("Serving Size", nut.get("servingSize")), ("Servings Per Pack", serves)]
        for block in nut.get("breakdown") or []:
            for n in block.get("nutrients") or []:
                pairs.append((f"{n.get('nutrient', '')} {block.get('title', '')}", n.get("value")))
        return pairs

    def _pause(self, why):
        if not self.paused:
            print(f"  Coles: {why}. Skipping the rest of the nutrition lookups this run.")
            print("  (Prices are still fine. Missing nutrition gets filled in on later runs.)")
        self.paused = True

    def nutrition(self, item):
        """Returns nutrition dict, {} if Coles has none, or None if we couldn't ask (retry next run)."""
        if self.paused:
            return None
        for slug in item["_slugs"]:
            if self.lookups >= COLES_MAX_LOOKUPS:
                self._pause(f"hit the {COLES_MAX_LOOKUPS}-lookups-per-run limit")
                return None
            self.lookups += 1
            time.sleep(COLES_DETAIL_DELAY + random.random() * 1.5)
            r = self.s.get(f"{self.base}/_next/data/{self.build}/en/product/{quote(slug, safe=SLUG_SAFE)}.json")
            if is_blocked(r):
                self._pause("bot protection started refusing requests")
                return None
            try:
                prod = (r.json().get("pageProps") or {}).get("product")
            except ValueError:
                prod = None  # wrong URL guess: Coles sends an HTML page instead of data
            if prod:
                return nutrition_from_pairs(self._pairs(prod.get("nutrition") or {}))
        return {}


# ---------------------------------------------------------------- Chemist Warehouse
class ChemistWarehouse:
    """CW's own search needs an API key, so instead (all verified Nov 2026):
    1. their public sitemap lists every product page -> keep the protein-looking ones
    2. each product page's __NEXT_DATA__ gives the SKU (only fetched once, then cached)
    3. the product endpoint the site itself calls returns live prices for 20 SKUs at a time
    CW has no structured nutrition panel (it's an image), so kcal has to be entered by hand in the app.
    """
    name = "chemist"
    base = "https://www.chemistwarehouse.com.au"
    sitemap = "https://static.chemistwarehouse.com.au/AMS/sitemap/cwh/products.xml"
    api = "https://api.chemistwarehouse.com.au/web/v1/products/cwr-cw-au/en/search"
    batch = 20  # the endpoint returns at most 20 products per call
    special_flags = {"in_catalogue"}  # catalogue items = CW's actual weekly specials

    def __init__(self, cache):
        self.s = session()
        self.cache = cache  # shared with scrape.py; stores epid -> sku
        _check(self.s.get(self.base + "/"), self.name)

    def _protein_urls(self):
        xml = _check(self.s.get(self.sitemap), self.name).text
        words = [w.replace(" ", "-").replace("'", "") for w in PROTEIN_WORDS + PROTEIN_BRANDS]
        out = {}
        for epid, slug in re.findall(r"/buy/(\d+)/([a-z0-9\-]+)", xml):
            tokens = set(slug.split("-"))
            if any(w in slug for w in words) and not tokens & {x.strip() for x in EXCLUDE_WORDS}:
                out[epid] = slug
        return out

    def _sku_for(self, epid, slug):
        key = f"cwsku:{epid}"
        if key in self.cache:
            return self.cache[key]
        r = self.s.get(f"{self.base}/buy/{epid}/{slug}")
        time.sleep(DELAY)
        if r.status_code == 404:
            self.cache[key] = None  # product gone, don't keep retrying
            return None
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', _check(r, self.name).text, re.S)
        sku = None
        if m:
            try:
                variants = json.loads(m.group(1))["props"]["pageProps"]["product"]["product"]["variants"]
                sku = next((v["sku"] for v in variants if v.get("isPrimary")), variants[0]["sku"])
            except (KeyError, IndexError, ValueError, TypeError):
                pass
        self.cache[key] = sku
        return sku

    def list_products(self):
        urls = self._protein_urls()
        print(f"  {len(urls)} protein-looking products in sitemap")
        sku_to = {}
        for i, (epid, slug) in enumerate(urls.items(), 1):
            sku = self._sku_for(epid, slug)
            if sku:
                sku_to[str(sku)] = (epid, slug)
            if i % 50 == 0:
                print(f"  ...{i}/{len(urls)} product pages checked")
        items = []
        skus = list(sku_to)
        for i in range(0, len(skus), self.batch):
            chunk = skus[i:i + self.batch]
            r = _check(self.s.get(self.api, params={"sku": ",".join(chunk)}), self.name)
            time.sleep(DELAY)
            j = r.json()
            prices = {}
            for p in j.get("products", []):
                for pr in p.get("prices") or []:
                    prices[str(pr.get("sku"))] = pr.get("price") or {}
                for v in (p.get("product") or {}).get("variants") or []:
                    sku = str(v.get("sku"))
                    if sku in sku_to and sku in prices:
                        items.append(self._item(p["product"], v, prices[sku], *sku_to[sku]))
        return items

    def _item(self, prod, variant, price, epid, slug):
        attrs = {a.get("key"): a.get("value") for a in variant.get("attributes") or []}
        normal = to_float(((price.get("value") or {}).get("amount")))
        disc = to_float((((price.get("discounted") or {}).get("value") or {}).get("amount")))
        rrp = to_float(((price.get("rrp") or {}).get("amount")))
        flags = set(attrs.get("cwr-product-flags") or [])
        now = disc or normal
        # "was" = CW's own normal price when there's a discount; else RRP for catalogue specials
        was = normal if disc else (rrp if flags & self.special_flags else None)
        brand = attrs.get("cwr-brand")
        brand = brand.get("label", "") if isinstance(brand, dict) else (brand or "")
        imgs = variant.get("images") or []
        desc = re.sub(r"<[^>]+>", " ", prod.get("description") or "")
        unit = re.search(r"(\d{1,3}(?:\.\d)?)\s*g\s+(?:of\s+)?(?:[\w-]+\s+){0,3}protein", desc, re.I)
        promo = (price.get("discounted") or {}).get("description") or ("Catalogue" if "in_catalogue" in flags else "")
        return {
            "store": self.name, "id": epid, "name": prod.get("name") or slug, "brand": brand,
            "url": f"{self.base}/buy/{epid}/{slug}", "image": imgs[0].get("url") if imgs else None,
            "price": now, "was": was if was and was > (now or 0) else None,
            "on_special": bool(disc) or bool(flags & self.special_flags),
            "promo": promo, "size_text": prod.get("name") or slug,
            "_protein_unit": float(unit.group(1)) if unit and int(attrs.get("cwr-multipack-qty") or 1) == 1 else None,
        }

    def nutrition(self, item):
        return {}  # CW has no structured nutrition panel


STORES = {"woolworths": Woolworths, "coles": Coles, "chemist": ChemistWarehouse}
