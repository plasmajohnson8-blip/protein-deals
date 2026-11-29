"""Store-agnostic parsing helpers: pack sizes, nutrition panels, categories."""
import re

from bs4 import BeautifulSoup

KJ_PER_KCAL = 4.184

PROTEIN_WORDS = ("protein", "whey", "wpi", "wpc", "isolate", "casein")
PROTEIN_BRANDS = (
    "musashi", "optimum nutrition", "bulk nutrients", "ehplabs", "ehp labs", "macro mike",
    "quest", "barebells", "fulfil", "yopro", "yo pro", "rokeby", "vital strength", "max's",
    "body science", "bsc", "aussie bodies", "international protein", "muscle nation",
    "clif builders", "oh yeah", "pure protein", "myprotein", "dymatize", "rule 1",
    "bodyscience", "plant power", "nothing naughty", "happy way", "atp science",
)
EXCLUDE_WORDS = (
    "shampoo", "conditioner", "hair", "dog", "cat ", "pet", "keratin", "mask", "serum",
    "lotion", "nail", "kitten", "puppy",
    # non-food stuff that shares brand names (e.g. "Wagner Body Science" braces at CW)
    "brace", "bandage", "sling", "collar", "shaker", "wrist", "knee", "ankle", "tape", "strap",
    "glove", "belt", "towel",
)
# Supplements that aren't protein foods. Only excluded when the name has no protein word,
# so "Protein + Creatine Ball" stays but "Musashi Glutamine" goes.
NOT_PROTEIN_SUPPS = (
    "pre workout", "pre-workout", "preworkout", "amino", "eaa", "eaas", "bcaa", "creatine",
    "glutamine", "electrolyte", "hydration", "energy drink", "fat burner", "thermo", "caffeine",
)
MIN_PROTEIN_PER_100 = {"g": 8, "mL": 2}  # below this it's not really a protein product

_NUM = r"(\d+(?:\.\d+)?)"


def to_float(text):
    """'25.3g' -> 25.3, '<1g' -> 0.5 (ish), '1,520kJ' -> 1520. None if no number."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).replace(",", "").strip()
    m = re.search(_NUM, s)
    if not m:
        return None
    v = float(m.group(1))
    if s.startswith("<"):
        v = v / 2
    return v


def energy_kcal(text):
    """Energy string -> kcal. Handles '1500kJ', '358 Cal', '1500kJ (358Cal)', bare numbers (assumed kJ)."""
    if text is None:
        return None
    s = str(text).replace(",", "")
    kcal = re.search(_NUM + r"\s*(?:k?cal|calories)\b", s, re.I)
    if kcal:
        return float(kcal.group(1))
    kj = re.search(_NUM + r"\s*kj", s, re.I)
    if kj:
        return float(kj.group(1)) / KJ_PER_KCAL
    v = to_float(s)
    return v / KJ_PER_KCAL if v is not None else None


def pack_count(text):
    """How many units in the pack: '4 x 375mL' -> 4, '500ml 4 Pack' -> 4, 'Twin Pack' -> 2, '90g' -> 1."""
    s = str(text or "").lower()
    m = re.search(r"(\d+)\s*(?:pack|pk)?\s*x\s*\d", s) or re.search(r"(\d+)\s*(?:pack|pk)\b", s) \
        or re.search(r"\bx\s*(\d+)\b", s)
    if m:
        return max(1, int(m.group(1)))
    return 2 if re.search(r"\btwin\s*pack\b", s) else 1


def parse_size(text, count_after_multiplies=False):
    """Pack size text -> (total amount, unit) with unit 'g' or 'mL'. (None, None) if unknown.

    A count BEFORE the size always multiplies: '4 x 375mL' -> 1500, '12 Pack x 60g' -> 720, '4x90g' -> 360.
    A count AFTER the size depends on the store:
      Woolies writes the TOTAL first (verified via unit price): '368g x 8 pack' -> 368, '205g 5 pack' -> 205
      Chemist Warehouse writes PER UNIT first: 'Protein Water 500ml 4 Pack' -> 2000 (count_after_multiplies=True)
    """
    if not text:
        return None, None
    s = str(text).lower().replace(",", "")
    m = re.search(_NUM + r"\s*(kg|g|ml|l)\b", s)
    if not m:
        return None, None
    amount, unit = float(m.group(1)), m.group(2)
    if unit == "kg":
        amount, unit = amount * 1000, "g"
    elif unit == "l":
        amount, unit = amount * 1000, "mL"
    elif unit == "ml":
        unit = "mL"
    before = re.search(r"(\d+)\s*(?:pack|pk)?\s*x\s*" + re.escape(m.group(0)), s)
    count = int(before.group(1)) if before else 1
    if not before and count_after_multiplies:
        count = pack_count(s[m.end():])
    return amount * count, unit


def size_from_unit_price(price, unit_price, measure_qty, measure_unit):
    """Total pack size from the store's own unit price, e.g. $5.50 at $1.49/100g -> 369g.
    Returns (amount, unit) or (None, None) for per-each pricing."""
    try:
        price, unit_price, measure_qty = float(price), float(unit_price), float(measure_qty)
    except (TypeError, ValueError):
        return None, None
    u = str(measure_unit or "").lower()
    scale = {"g": (1, "g"), "kg": (1000, "g"), "ml": (1, "mL"), "l": (1000, "mL")}.get(u)
    if not scale or unit_price <= 0 or measure_qty <= 0:
        return None, None
    return round(price / unit_price * measure_qty * scale[0]), scale[1]


def best_size(parsed, from_unit_price):
    """Prefer the exact parsed size when it agrees (within 8%) with the unit-price size, else trust
    the unit price (it's the store's own maths), else whatever we have."""
    (pa, pu), (ua, uu) = parsed, from_unit_price
    if pa and ua and pu == uu:
        return parsed if abs(pa - ua) / ua <= 0.08 else from_unit_price
    return from_unit_price if ua else parsed


def categorise(name, size_unit, pack_amount, protein_100=None):
    n = name.lower()
    if size_unit == "mL":
        return "rtd"
    if re.search(r"\bbars?\b", n):
        return "bar"
    if (re.search(r"\b(powder|whey|isolate|wpi|wpc|casein|sachets?|serves)\b", n)
            or (protein_100 and protein_100 >= 50)
            or (size_unit == "g" and pack_amount and pack_amount >= 1000)):
        return "powder"
    if re.search(r"\b(shake|drink|smoothie|iced coffee|rtd)\b", n):
        # a "shake" sold by the gram in a big tub is a powder (e.g. "Daily Shake Vanilla 900g")
        return "powder" if size_unit == "g" and pack_amount and pack_amount >= 300 else "rtd"
    return "snack"


def is_protein_product(name, brand=""):
    text = f"{brand} {name}".lower()
    if any(re.search(rf"\b{re.escape(w.strip())}s?\b", text) for w in EXCLUDE_WORDS):
        return False
    has_protein_word = any(w in text for w in PROTEIN_WORDS)
    if not has_protein_word and any(re.search(rf"\b{re.escape(w)}\b", text) for w in NOT_PROTEIN_SUPPS):
        return False
    return has_protein_word or any(b in text for b in PROTEIN_BRANDS)


def enough_protein(nut, unit):
    """Drop things like protein lattes (3g/100g) or 'protein' water with 0g, once we know the label."""
    p100 = nut.get("protein_100")
    if p100 is None and nut.get("protein_serve") and nut.get("serve_g"):
        p100 = nut["protein_serve"] / nut["serve_g"] * 100
    if p100 is None:
        return True  # unknown: keep it, the app shows it as missing nutrition
    return p100 >= MIN_PROTEIN_PER_100.get(unit or "g", 8)


def _basis(label):
    """Is this label about per-100 or per-serve?"""
    l = label.lower()
    if "100" in l:
        return "100"
    if "serv" in l:
        return "serve"
    return None


def nutrition_from_pairs(pairs):
    """pairs: iterable of (label, value). Label must mention the nutrient AND the basis,
    e.g. ('Protein Per 100g', '25g') or ('Energy Quantity Per Serve', '600kJ').
    Also understands ('Serving Size', '60g') and ('Servings Per Pack', '12')."""
    out = {}
    for label, value in pairs:
        if value in (None, ""):
            continue
        l = str(label).lower()
        basis = _basis(l)
        if "serving size" in l or l.strip() in ("serve size", "servingsize"):
            out.setdefault("serve_g", to_float(value))
        elif "servings per" in l or "serves per" in l or "servingsper" in l:
            out.setdefault("serves", to_float(value))
        elif "protein" in l and basis:
            out.setdefault(f"protein_{basis}", to_float(value))
        elif "energy" in l and basis:
            out.setdefault(f"kcal_{basis}", energy_kcal(value))
    return {k: v for k, v in out.items() if v is not None}


def nutrition_from_html(html):
    """Find a nutrition table in a product page and pull protein + energy."""
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        text = table.get_text(" ", strip=True).lower()
        if "protein" not in text or "energy" not in text:
            continue
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]
        rows = [r for r in rows if r]
        header = next((r for r in rows if any(_basis(c) for c in r)), None)
        pairs = []
        for r in rows:
            first = r[0].lower()
            if "serving size" in first or "servings per" in first:
                pairs.append((r[0], r[-1]))
                continue
            if header and r is not header and len(r) == len(header):
                for col, cell in zip(header[1:], r[1:]):
                    pairs.append((f"{r[0]} {col}", cell))
        found = nutrition_from_pairs(pairs)
        if "protein_100" in found or "protein_serve" in found:
            return found
    # Text fallback: "Serving size: 60g" style lines
    text = soup.get_text("\n")
    pairs = []
    for label in ("Serving size", "Servings per pack"):
        m = re.search(label + r"\s*[:\-]?\s*([\d.]+\s*\w*)", text, re.I)
        if m:
            pairs.append((label, m.group(1)))
    return nutrition_from_pairs(pairs)


def protein_from_name(name):
    """Names like 'Musashi P45' or 'Shake 50g Protein' give protein per unit."""
    m = re.search(r"(\d{2,3})\s*g\s*(?:of\s*)?protein", name, re.I) or re.search(r"\bP(\d{2})\b", name)
    return float(m.group(1)) if m else None


# Protein is ~17 kJ/g, so 10g of protein can't come with less than 10*17/4.184 = 40.6 kcal.
# Anything under MIN_KCAL_PER_10G_PROTEIN means the label was misread.
MIN_KCAL_PER_10G_PROTEIN = 38  # a little under 40.6 to allow for label rounding


def check(nut, pack_amount):
    """Return a list of human-readable problems with a product's data (empty = looks fine)."""
    flags = []
    p100, k100 = nut.get("protein_100"), nut.get("kcal_100")
    ps, ks, sg = nut.get("protein_serve"), nut.get("kcal_serve"), nut.get("serve_g")
    if p100 and p100 > 100:
        flags.append("protein over 100g per 100g")
    for p, k in ((p100, k100), (ps, ks)):
        if p and k and 10 * k / p < MIN_KCAL_PER_10G_PROTEIN:
            flags.append("energy too low for the protein listed")
            break
    if ps and sg and ps > sg:
        flags.append("more protein than the serving weighs")
    if p100 and ps and sg and abs(p100 * sg / 100 - ps) / ps > 0.25:
        flags.append("per-serve and per-100g values disagree")
    if (p100 or ps) and not pack_amount:
        flags.append("no pack size")
    return flags


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
