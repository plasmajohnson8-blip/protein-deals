from parse import (categorise, energy_kcal, is_protein_product, nutrition_from_html,
                   nutrition_from_pairs, parse_size, protein_from_name)
from stores import Coles, Woolworths


def test_sizes():
    assert parse_size("4 x 375mL") == (1500, "mL")
    assert parse_size("4X375ML") == (1500, "mL")
    assert parse_size("12 Pack x 60g") == (720, "g")
    assert parse_size("60g x 12") == (720, "g")
    assert parse_size("1.5kg") == (1500, "g")
    assert parse_size("1L") == (1000, "mL")
    assert parse_size("Musashi High Protein Bar Choc 90g") == (90, "g")
    assert parse_size("12 pack") == (None, None)


def test_energy():
    assert round(energy_kcal("1500kJ")) == 359
    assert energy_kcal("358 Cal") == 358
    assert energy_kcal("1500kJ (358Cal)") == 358


def test_categories():
    assert categorise("Musashi High Protein Shake Chocolate", "mL", 375) == "rtd"
    assert categorise("Barebells Protein Bar Salty Peanut", "g", 55) == "bar"
    assert categorise("Optimum Nutrition Gold Standard Whey", "g", 2270) == "powder"
    assert categorise("Chobani Fit Protein Yoghurt", "g", 170) == "snack"


def test_filter():
    assert is_protein_product("High Protein Bar", "Musashi")
    assert is_protein_product("Gold Standard 100% Whey")
    assert not is_protein_product("Protein Shampoo Repair")
    assert not is_protein_product("Tim Tams")


def test_name_protein():
    assert protein_from_name("Musashi P45 Shake 375mL") == 45
    assert protein_from_name("Shake 50g Protein Vanilla") == 50


def test_woolworths_attrs():
    attrs = {
        "nutritionalinformation": '{"Attributes":[{"Name":"Energy Quantity Per 100g - Total - NIP","Value":"1650kJ"},'
                                  '{"Name":"Protein Quantity Per 100g - Total - NIP","Value":"33.3g"},'
                                  '{"Name":"Protein Quantity Per Serve - Total - NIP","Value":"20g"}]}',
        "servingsize-total-nip": "60g",
        "servingsperpack-total-nip": "1",
    }
    n = nutrition_from_pairs(Woolworths._pairs_from_attrs(attrs))
    assert n["protein_100"] == 33.3 and n["protein_serve"] == 20 and n["serve_g"] == 60
    assert round(n["kcal_100"]) == 394


def test_coles_nutrition():
    nut = {"servingSize": "375mL", "servingsPerPack": "1", "breakdown": [
        {"title": "Per 100mL", "nutrients": [{"nutrient": "Energy", "value": "290kJ"}, {"nutrient": "Protein", "value": "13.3g"}]},
        {"title": "Per Serve", "nutrients": [{"nutrient": "Energy", "value": "1090kJ"}, {"nutrient": "Protein", "value": "50g"}]},
    ]}
    n = nutrition_from_pairs(Coles._pairs(nut))
    assert n["protein_100"] == 13.3 and n["protein_serve"] == 50 and n["serves"] == 1


def test_html_table():
    html = """<table><tr><th></th><th>Per Serve (30g)</th><th>Per 100g</th></tr>
    <tr><td>Energy</td><td>490kJ</td><td>1630kJ</td></tr>
    <tr><td>Protein</td><td>24g</td><td>80g</td></tr></table>
    <p>Servings per pack: 33</p>"""
    n = nutrition_from_html(html)
    assert n["protein_100"] == 80 and n["protein_serve"] == 24


# ---------- shapes copied from the live sites (checked in Chrome, Nov 2026) ----------
import json
import stores
from parse import check


def test_woolworths_live_attr_names():
    attrs = {
        "servingsize-total-nip": "null", "servingsperpack-total-nip": "null",
        "nutritionalinformation": json.dumps({"Name": "Nutritional Information", "Attributes": [
            {"Name": "Energy kJ Quantity Per 100g - Total - NIP", "Value": "285.0kJ"},
            {"Name": "Energy kJ Quantity Per Serve - Total - NIP", "Value": "1140.0kJ"},
            {"Name": "Protein Quantity Per 100g - Total - NIP", "Value": "7.5g"},
            {"Name": "Protein Quantity Per Serve - Total - NIP", "Value": "30.0g"},
        ]}),
    }
    n = nutrition_from_pairs(Woolworths._pairs_from_attrs(attrs))
    assert n["protein_100"] == 7.5 and n["protein_serve"] == 30 and "serve_g" not in n
    assert round(n["kcal_100"], 1) == 68.1


def test_coles_live_shape():
    nut = {"servingsPerPackage": "1.00", "servingSize": "400ml", "breakdown": [
        {"title": "Per Serving", "nutrients": [{"nutrient": "Energy", "value": "1140 kJ"},
                                               {"nutrient": "Energy (Cal)", "value": "272 Cal"},
                                               {"nutrient": "Protein", "value": "30 g"}]},
        {"title": "Per 100g/ml", "nutrients": [{"nutrient": "Energy", "value": "285 kJ"},
                                               {"nutrient": "Energy (Cal)", "value": "68 Cal"},
                                               {"nutrient": "Protein", "value": "7.5 g"}]},
    ]}
    n = nutrition_from_pairs(Coles._pairs(nut))
    assert n == {"serve_g": 400, "serves": 1, "kcal_serve": 1140 / 4.184, "protein_serve": 30,
                 "kcal_100": 285 / 4.184, "protein_100": 7.5}


def test_live_names():
    assert protein_from_name("Chobani 30G Protein Yoghurt Drink Peaches & Cream 400mL") == 30
    assert is_protein_product("Musashi High Protein Bar Competition Pack")  # "pet" inside a word is fine
    assert not is_protein_product("Pet Protein Treats")


def test_checks():
    assert check({"protein_100": 7.5, "kcal_100": 68}, 400) == []
    assert "energy too low for the protein listed" in check({"protein_100": 80, "kcal_100": 200}, 1000)
    assert "per-serve and per-100g values disagree" in check({"protein_100": 7.5, "protein_serve": 60, "serve_g": 400}, 400)
    assert check({"protein_100": 20}, None) == ["no pack size"]


# ---------- end-to-end with a fake network ----------
class FakeResp:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return self._body if not isinstance(self._body, str) else json.loads(self._body)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, routes):
        self.routes, self.headers, self.calls = routes, {}, []

    def _get(self, url, params=None, **kw):
        self.calls.append((url, params))
        for key, fn in self.routes:
            if key in url:
                return fn(url, params or {})
        return FakeResp("", 404)

    get = post = _get


def cw_product(epid, sku, name, normal, disc, rrp, flags, desc=""):
    return {"product": {"name": name, "description": desc, "variants": [{"sku": sku, "isPrimary": True,
            "images": [{"url": f"https://img/{epid}.jpg"}],
            "attributes": [{"key": "cwr-product-flags", "value": flags}, {"key": "cwr-multipack-qty", "value": 1},
                           {"key": "cwr-brand", "value": {"label": "Musashi"}}]}]},
            "prices": [{"sku": sku, "price": {"value": {"amount": normal},
                        "discounted": {"value": {"amount": disc}, "description": "10% Off Sell Price"} if disc else None,
                        "rrp": {"amount": rrp}}}]}


def test_chemist_end_to_end(monkeypatch):
    sitemap = ("<loc>https://www.chemistwarehouse.com.au/buy/93123/musashi-high-protein-bar-peanut-butter-90g</loc>"
               "<loc>https://www.chemistwarehouse.com.au/buy/91340/musashi-100-whey-vanilla-2kg</loc>"
               "<loc>https://www.chemistwarehouse.com.au/buy/1/femfresh-daily-wash-250ml</loc>")
    page = lambda sku: FakeResp('<script id="__NEXT_DATA__" type="application/json">' + json.dumps(
        {"props": {"pageProps": {"product": {"product": {"variants": [{"sku": sku, "isPrimary": True}]}}}}}) + "</script>")
    prods = {"2687657": cw_product("93123", "2687657", "Musashi High Protein Bar Peanut Butter 90g", 3.44, 3.10, 6.89,
                                   ["50_off", "in_catalogue"], "packs 45g of high-quality protein"),
             "2683955": cw_product("91340", "2683955", "Musashi 100% Whey Vanilla 2kg", 92.99, None, 154.99, [])}
    routes = [
        ("products.xml", lambda u, p: FakeResp(sitemap)),
        ("/buy/93123/", lambda u, p: page("2687657")),
        ("/buy/91340/", lambda u, p: page("2683955")),
        ("api.chemistwarehouse", lambda u, p: FakeResp({"products": [prods[s] for s in p["sku"].split(",")]})),
        ("chemistwarehouse.com.au/", lambda u, p: FakeResp("<html></html>")),
    ]
    monkeypatch.setattr(stores, "session", lambda: FakeSession(routes))
    monkeypatch.setattr(stores, "DELAY", 0)
    cache = {}
    cw = stores.ChemistWarehouse(cache)
    items = {i["id"]: i for i in cw.list_products()}
    assert set(items) == {"93123", "91340"}  # femfresh filtered out by the sitemap keyword match
    bar, whey = items["93123"], items["91340"]
    assert bar["price"] == 3.10 and bar["was"] == 3.44 and bar["on_special"] and bar["_protein_unit"] == 45
    assert whey["price"] == 92.99 and whey["was"] is None and not whey["on_special"]
    assert cache["cwsku:93123"] == "2687657"
    # second run uses the cached SKUs and doesn't refetch product pages
    cw2 = stores.ChemistWarehouse(cache)
    cw2.list_products()
    assert not any("/buy/" in u for u, _ in cw2.s.calls)


def test_coles_specials_pass(monkeypatch):
    home = '<script id="__NEXT_DATA__">{"buildId":"B1"}</script>'
    def search(u, p):
        if p.get("page", 1) > 1:
            return FakeResp({"pageProps": {"searchResults": {"results": [], "noOfResults": 1}}})
        special = p.get("filter_Special") == "all"
        return FakeResp({"pageProps": {"searchResults": {"noOfResults": 1, "results": [{
            "_type": "PRODUCT", "id": 1054581 if special else 2, "name": "Protein Smoothie Chocolate", "brand": "Dairy Farmers",
            "size": "400mL", "imageUris": [{"uri": "/1/1054581.jpg"}],
            "pricing": {"now": 3.3, "was": 4.55 if special else 0, "promotionType": "SPECIAL" if special else None}}]}}})
    routes = [("search/products", search), ("coles.com.au/", lambda u, p: FakeResp(home))]
    monkeypatch.setattr(stores, "session", lambda: FakeSession(routes))
    monkeypatch.setattr(stores, "DELAY", 0)
    items = {i["id"]: i for i in stores.Coles().list_products()}
    s = items["1054581"]
    assert s["on_special"] and s["was"] == 4.55 and s["image"].endswith("/1/1054581.jpg")
    assert s["url"].endswith("/product/dairy-farmers-protein-smoothie-chocolate-400ml-1054581")  # matches live URL
    assert not items["2"]["on_special"] and items["2"]["was"] is None
