import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

import requests

try:
    from zoneinfo import ZoneInfo
    BERLIN_TZ = ZoneInfo("Europe/Berlin")
except Exception:
    BERLIN_TZ = timezone(timedelta(hours=1))

CACHE_FILE = "filialen.json"
REFRESH_DAYS = 14
RULE_VERSION = 2

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEADERS = {
    "User-Agent": "MonsterDealFinder/1.1 (GitHub Actions store cache)",
    "Content-Type": "application/x-www-form-urlencoded",
}

# Vier Quadranten über ganz Deutschland (south, west, north, east)
DE_QUADRANTS = [
    (47.2, 5.8, 51.1, 10.6),
    (47.2, 10.6, 51.1, 15.1),
    (51.1, 5.8, 55.1, 10.6),
    (51.1, 10.6, 55.1, 15.1),
]

NETTO_SCOTTIE_RE = re.compile(
    r"salling|dansk|netto\s*aps|\baps\s*&\s*co|scottie|mit\s+dem\s+hund|hunde[-\s]*netto|\bschwarz|(?:^|\/\/|\.)netto\.de(?:\/|$|\b)",
    re.I,
)
NETTO_MD_RE = re.compile(
    r"marken[-\s]*discount|netto-online\.de",
    re.I,
)

STORE_QUERIES = {
    "netto marken-discount": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Netto Marken-Discount", "Netto"],
        "exact_names": ["Netto Marken-Discount", "Netto"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": NETTO_SCOTTIE_RE,
    },
    "netto mit dem scottie": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Netto", "Netto mit dem Scottie"],
        "exact_names": ["Netto", "Netto mit dem Scottie"],
        "name_regex": r"^Netto.*(Scottie|Hund|schwarz)",
        "require_re": NETTO_SCOTTIE_RE,
        "exclude_re": NETTO_MD_RE,
    },
    "netto": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Netto", "Netto Marken-Discount"],
        "exact_names": ["Netto", "Netto Marken-Discount"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "budni": {
        "shop_types": ["chemist", "supermarket"],
        "exact_brands": ["BUDNI", "Budni", "Budnikowsky", "Iwan Budnikowsky"],
        "exact_names": ["BUDNI", "Budni", "Budnikowsky"],
        "name_regex": r"^Budni",
        "require_re": None,
        "exclude_re": None,
    },
    "didi durstig": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Didi Durstig", "Didi-Durstig"],
        "exact_names": ["Didi Durstig", "Didi-Durstig"],
        "name_regex": r"^Didi[ -]?Durstig",
        "require_re": None,
        "exclude_re": None,
    },
    "dursty": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Dursty", "DURSTY"],
        "exact_names": ["Dursty", "DURSTY"],
        "name_regex": r"^Dursty",
        "require_re": None,
        "exclude_re": None,
    },
    "trinkgut": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["trinkgut", "Trinkgut"],
        "exact_names": ["trinkgut", "Trinkgut"],
        "name_regex": r"^trinkgut",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke hoffmann": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Hoffmann"],
        "exact_names": ["Getränke Hoffmann"],
        "name_regex": r"Getr[äa]nke[ -]?Hoffmann",
        "require_re": None,
        "exclude_re": None,
    },
    "hol'ab!": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Hol'ab!", "Hol ab!", "Hol'ab", "Hol ab"],
        "exact_names": ["Hol'ab!", "Hol ab!", "Hol'ab", "Hol ab"],
        "name_regex": r"^Hol['’´ ]?ab",
        "require_re": None,
        "exclude_re": None,
    },
    "getränkeland": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränkeland", "GETRÄNKELAND"],
        "exact_names": ["Getränkeland", "GETRÄNKELAND"],
        "name_regex": r"^Getr[äa]nke[ -]?land",
        "require_re": None,
        "exclude_re": None,
    },
    "getränkewelt": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränkewelt", "GetränkeWelt"],
        "exact_names": ["Getränkewelt", "GetränkeWelt"],
        "name_regex": r"^Getr[äa]nke[ -]?welt",
        "require_re": None,
        "exclude_re": None,
    },
    "fristo": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["FRISTO", "Fristo"],
        "exact_names": ["FRISTO", "Fristo"],
        "name_regex": r"^Fristo",
        "require_re": None,
        "exclude_re": None,
    },
    "sagasser": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Sagasser", "SAGASSER"],
        "exact_names": ["Sagasser", "SAGASSER"],
        "name_regex": r"^Sagasser",
        "require_re": None,
        "exclude_re": None,
    },
    "finkbeiner": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Finkbeiner", "FINKBEINER"],
        "exact_names": ["Finkbeiner", "FINKBEINER"],
        "name_regex": r"^Finkbeiner",
        "require_re": None,
        "exclude_re": None,
    },
    "orterer": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Orterer", "ORTERER", "Orterer Getränkemärkte"],
        "exact_names": ["Orterer", "ORTERER"],
        "name_regex": r"^Orterer",
        "require_re": None,
        "exclude_re": None,
    },
    "trink & spare": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Trink & Spare", "Trink und Spare"],
        "exact_names": ["Trink & Spare", "Trink und Spare"],
        "name_regex": r"Trink\s*(&|und)\s*Spare",
        "require_re": None,
        "exclude_re": None,
    },
    "logo getränke": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Logo Getränke", "Logo Getränke-Fachmarkt", "logo Getränke"],
        "exact_names": ["Logo Getränke", "Logo Getränke-Fachmarkt", "Logo"],
        "name_regex": r"^Logo[ -]?Getr[äa]nke",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke ahlers": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Ahlers"],
        "exact_names": ["Getränke Ahlers"],
        "name_regex": r"Getr[äa]nke[ -]?Ahlers",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke essmann": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Essmann"],
        "exact_names": ["Getränke Essmann"],
        "name_regex": r"Getr[äa]nke[ -]?Essmann",
        "require_re": None,
        "exclude_re": None,
    },
    "gefako": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["GEFAKO", "Gefako"],
        "exact_names": ["GEFAKO", "Gefako"],
        "name_regex": r"^GEFAKO",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke quelle": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Quelle", "Getränkequelle"],
        "exact_names": ["Getränke Quelle", "Getränkequelle"],
        "name_regex": r"^Getr[äa]nke[ -]?quelle",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke star": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Star", "Getränkestar"],
        "exact_names": ["Getränke Star", "Getränkestar"],
        "name_regex": r"^Getr[äa]nke[ -]?star",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke göbel": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Göbel"],
        "exact_names": ["Getränke Göbel"],
        "name_regex": r"Getr[äa]nke[ -]?G[öo]bel",
        "require_re": None,
        "exclude_re": None,
    },
    "getränke pfeifer": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Pfeifer"],
        "exact_names": ["Getränke Pfeifer"],
        "name_regex": r"Getr[äa]nke[ -]?Pfeifer",
        "require_re": None,
        "exclude_re": None,
    },
    "dm": {
        "shop_types": ["chemist", "supermarket"],
        "exact_brands": ["dm", "dm-drogerie markt"],
        "exact_names": ["dm", "dm-drogerie markt"],
        "name_regex": r"^dm([ -]drogerie)?$",
        "require_re": None,
        "exclude_re": None,
    },
    "rossmann": {
        "shop_types": ["chemist"],
        "exact_brands": ["Rossmann", "ROSSMANN"],
        "exact_names": ["Rossmann", "ROSSMANN"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "müller": {
        "shop_types": ["chemist", "department_store"],
        "exact_brands": ["Müller"],
        "exact_names": ["Müller"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": re.compile(r"bäckerei|backhaus|fleischerei|metzgerei", re.I),
    },
    "penny": {
        "shop_types": ["supermarket"],
        "exact_brands": ["PENNY", "Penny", "Penny Markt", "Penny-Markt"],
        "exact_names": ["PENNY", "Penny", "Penny Markt", "Penny-Markt"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "v-markt": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["V-Markt", "V Markt"],
        "exact_names": ["V-Markt", "V Markt"],
        "name_regex": r"^V[ -]?Markt",
        "require_re": None,
        "exclude_re": re.compile(r"baumarkt", re.I),
    },
    "rewe": {
        "shop_types": ["supermarket"],
        "exact_brands": ["REWE", "REWE City", "REWE Center", "REWE Markt"],
        "exact_names": ["REWE", "REWE City", "REWE Center", "REWE Markt"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "nahkauf": {
        "shop_types": ["supermarket"],
        "exact_brands": ["nahkauf", "Nahkauf"],
        "exact_names": ["nahkauf", "Nahkauf"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "e-center": {
        "shop_types": ["supermarket"],
        "exact_brands": ["E-Center", "E Center", "EDEKA Center", "Edeka Center"],
        "exact_names": ["E-Center", "E Center", "EDEKA Center", "Edeka Center"],
        "name_regex": r"^(E[ -]?Center|EDEKA[ -]?Center)",
        "require_re": None,
        "exclude_re": None,
    },
    "edeka": {
        "shop_types": ["supermarket"],
        "exact_brands": ["EDEKA", "Edeka", "E Center", "E-Center", "EDEKA Center"],
        "exact_names": ["EDEKA", "Edeka"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "marktkauf": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["Marktkauf", "MARKTKAUF"],
        "exact_names": ["Marktkauf", "MARKTKAUF"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "np-markt": {
        "shop_types": ["supermarket"],
        "exact_brands": ["NP", "NP-Markt", "NP Markt", "NP-Discount"],
        "exact_names": ["NP", "NP-Markt", "NP Markt", "NP-Discount"],
        "name_regex": r"^NP([ -]?(Markt|Discount))?",
        "require_re": None,
        "exclude_re": None,
    },
    "diska": {
        "shop_types": ["supermarket"],
        "exact_brands": ["diska", "DISKA", "Diska"],
        "exact_names": ["diska", "DISKA", "Diska"],
        "name_regex": r"^diska",
        "require_re": None,
        "exclude_re": None,
    },
    "nah & gut": {
        "shop_types": ["supermarket"],
        "exact_brands": ["nah & gut", "nah und gut", "Nah & Gut"],
        "exact_names": ["nah & gut", "nah und gut", "Nah & Gut"],
        "name_regex": r"^nah\s*(&|und)\s*gut",
        "require_re": None,
        "exclude_re": None,
    },
    "lidl": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Lidl"],
        "exact_names": ["Lidl"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "aldi nord": {
        "shop_types": ["supermarket"],
        "exact_brands": ["ALDI Nord", "Aldi Nord"],
        "exact_names": ["ALDI Nord", "Aldi Nord"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "aldi süd": {
        "shop_types": ["supermarket"],
        "exact_brands": ["ALDI SÜD", "ALDI Süd", "Aldi Süd"],
        "exact_names": ["ALDI SÜD", "ALDI Süd", "Aldi Süd"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "aldi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["ALDI", "ALDI Nord", "ALDI SÜD", "Aldi"],
        "exact_names": ["ALDI", "Aldi"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "kaufland": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["Kaufland"],
        "exact_names": ["Kaufland"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "globus": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["Globus", "GLOBUS"],
        "exact_names": ["Globus", "GLOBUS"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": re.compile(r"baumarkt", re.I),
    },
    "norma": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Norma", "NORMA"],
        "exact_names": ["Norma", "NORMA"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "tegut": {
        "shop_types": ["supermarket"],
        "exact_brands": ["tegut...", "tegut", "Tegut"],
        "exact_names": ["tegut...", "tegut", "Tegut"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "hit": {
        "shop_types": ["supermarket"],
        "exact_brands": ["HIT", "Hit"],
        "exact_names": ["HIT", "Hit"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "combi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Combi"],
        "exact_names": ["Combi"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "famila": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["famila", "Famila", "famila Nordost", "famila Nordwest"],
        "exact_names": ["famila", "Famila"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "markant": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Markant", "MARKANT"],
        "exact_names": ["Markant", "MARKANT"],
        "name_regex": r"^Markant",
        "require_re": None,
        "exclude_re": re.compile(r"tank|fuel|gas", re.I),
    },
    "jibi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Jibi", "JIBI"],
        "exact_names": ["Jibi", "JIBI"],
        "name_regex": r"^Jibi",
        "require_re": None,
        "exclude_re": None,
    },
    "inkoop": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Inkoop", "INKOOP"],
        "exact_names": ["Inkoop", "INKOOP"],
        "name_regex": r"^Inkoop",
        "require_re": None,
        "exclude_re": None,
    },
    "multi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Multi", "MULTI", "Multi-Markt"],
        "exact_names": ["Multi", "MULTI", "Multi-Markt"],
        "name_regex": r"^Multi([ -]?(Markt|S[üu]d|Nord))",
        "require_re": None,
        "exclude_re": None,
    },
    "citti": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["CITTI", "Citti", "CITTI Markt"],
        "exact_names": ["CITTI", "Citti", "CITTI Markt"],
        "name_regex": r"^CITTI",
        "require_re": None,
        "exclude_re": None,
    },
    "konsum": {
        "shop_types": ["supermarket"],
        "exact_brands": ["KONSUM", "Konsum", "Konsum Leipzig", "Konsum Dresden"],
        "exact_names": ["KONSUM", "Konsum", "Konsum Leipzig", "Konsum Dresden"],
        "name_regex": r"^Konsum",
        "require_re": None,
        "exclude_re": None,
    },
    "feneberg": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Feneberg"],
        "exact_names": ["Feneberg"],
        "name_regex": r"^Feneberg",
        "require_re": None,
        "exclude_re": None,
    },
    "mix markt": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Mix Markt", "Mix-Markt"],
        "exact_names": ["Mix Markt", "Mix-Markt"],
        "name_regex": r"^Mix[ -]?Markt",
        "require_re": None,
        "exclude_re": None,
    },
    "cap-markt": {
        "shop_types": ["supermarket"],
        "exact_brands": ["CAP", "CAP-Markt", "CAP Markt"],
        "exact_names": ["CAP", "CAP-Markt", "CAP Markt"],
        "name_regex": r"^CAP([ -]?Markt)?$",
        "require_re": None,
        "exclude_re": None,
    },
    "tante enso": {
        "shop_types": ["supermarket", "convenience"],
        "exact_brands": ["Tante Enso"],
        "exact_names": ["Tante Enso"],
        "name_regex": r"^Tante[ -]?Enso",
        "require_re": None,
        "exclude_re": None,
    },
    "simmel": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Simmel", "SIMMEL"],
        "exact_names": ["Simmel", "SIMMEL"],
        "name_regex": r"^Simmel",
        "require_re": None,
        "exclude_re": None,
    },
    "wasgau": {
        "shop_types": ["supermarket"],
        "exact_brands": ["WASGAU", "Wasgau"],
        "exact_names": ["WASGAU", "Wasgau"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "k+k": {
        "shop_types": ["supermarket"],
        "exact_brands": ["K+K", "K+K Klaas & Kock"],
        "exact_names": ["K+K"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "action": {
        "shop_types": ["variety_store", "department_store", "discount", "supermarket"],
        "exact_brands": ["Action", "ACTION"],
        "exact_names": ["Action", "ACTION"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "thomas philipps": {
        "shop_types": ["variety_store", "department_store", "doityourself", "discount", "supermarket"],
        "exact_brands": ["Thomas Philipps"],
        "exact_names": ["Thomas Philipps"],
        "name_regex": r"^Thomas[ -]?Philipps",
        "require_re": None,
        "exclude_re": None,
    },
    "jawoll": {
        "shop_types": ["variety_store", "department_store", "discount", "supermarket"],
        "exact_brands": ["Jawoll", "JAWOLL"],
        "exact_names": ["Jawoll", "JAWOLL"],
        "name_regex": r"^Jawoll",
        "require_re": None,
        "exclude_re": None,
    },
    "woolworth": {
        "shop_types": ["department_store", "variety_store", "discount"],
        "exact_brands": ["Woolworth", "WOOLWORTH"],
        "exact_names": ["Woolworth", "WOOLWORTH"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "mäc-geiz": {
        "shop_types": ["variety_store", "discount", "department_store"],
        "exact_brands": ["Mäc-Geiz", "Mäc Geiz", "MÄC-GEIZ"],
        "exact_names": ["Mäc-Geiz", "Mäc Geiz", "MÄC-GEIZ"],
        "name_regex": r"^M[äa]c[ -]?Geiz",
        "require_re": None,
        "exclude_re": None,
    },
    "kodi": {
        "shop_types": ["variety_store", "department_store", "discount", "houseware"],
        "exact_brands": ["KODI", "Kodi"],
        "exact_names": ["KODI", "Kodi"],
        "name_regex": None,
        "require_re": None,
        "exclude_re": None,
    },
    "zimmermann": {
        "shop_types": ["variety_store", "department_store", "discount", "supermarket"],
        "exact_brands": ["Zimmermann", "Zimmermann Sonderposten"],
        "exact_names": ["Zimmermann", "Zimmermann Sonderposten"],
        "name_regex": r"^Zimmermann",
        "require_re": None,
        "exclude_re": re.compile(r"bäckerei|fleischerei|metzgerei|kfz|auto|friseur", re.I),
    },
}


def today_berlin() -> date:
    return datetime.now(BERLIN_TZ).date()


def get_rule(store_name: str) -> dict:
    key = store_name.strip().lower()
    if key in STORE_QUERIES:
        return STORE_QUERIES[key]
    escaped = re.sub(r'["\\]', "", store_name.strip())
    return {
        "shop_types": ["supermarket", "beverages", "chemist", "variety_store", "department_store"],
        "exact_brands": [escaped],
        "exact_names": [escaped],
        "name_regex": f"^{re.escape(escaped)}",
        "require_re": None,
        "exclude_re": None,
    }


def build_query(bbox: tuple, rule: dict, include_regex: bool = True) -> str:
    s, w, n, e = bbox
    bbox_str = f"{s},{w},{n},{e}"
    clauses = []
    seen = set()

    def add(clause: str):
        if clause not in seen:
            seen.add(clause)
            clauses.append(clause)

    for st in rule["shop_types"]:
        for brand in rule["exact_brands"]:
            add(f'node["shop"="{st}"]["brand"="{brand}"]({bbox_str});')
            add(f'way["shop"="{st}"]["brand"="{brand}"]({bbox_str});')
        for name in rule["exact_names"]:
            add(f'node["shop"="{st}"]["name"="{name}"]({bbox_str});')
            add(f'way["shop"="{st}"]["name"="{name}"]({bbox_str});')
        if include_regex and rule.get("name_regex"):
            rx = rule["name_regex"]
            add(f'node["shop"="{st}"]["name"~"{rx}",i]({bbox_str});')
            add(f'way["shop"="{st}"]["name"~"{rx}",i]({bbox_str});')
    return f"[out:json][timeout:45];({''.join(clauses)});out center;"


def build_tag_haystack(tags: dict) -> str:
    fields = ("brand", "name", "operator", "alt_name", "short_name", "website", "contact:website", "description")
    return " ".join(str(tags.get(k, "")) for k in fields if tags.get(k))


def query_overpass_quadrant(bbox: tuple, rule: dict, include_regex: bool) -> list:
    query = build_query(bbox, rule, include_regex=include_regex)
    last_err = None

    for endpoint in OVERPASS_ENDPOINTS:
        for attempt in range(1, 3):
            try:
                resp = requests.post(
                    endpoint,
                    headers=HEADERS,
                    data={"data": query},
                    timeout=55,
                )
                if resp.status_code in (429, 503, 504):
                    last_err = f"HTTP {resp.status_code} ({endpoint})"
                    if attempt == 1:
                        time.sleep(8)
                        continue
                    break
                if resp.status_code != 200:
                    last_err = f"HTTP {resp.status_code} ({endpoint}): {resp.text[:160]}"
                    break

                data = resp.json()
                remark = data.get("remark") or ""
                if re.search(r"runtime error|timed out|too many|out of memory", remark, re.I):
                    last_err = f"Overpass-Limit ({endpoint}): {remark[:120]}"
                    break

                coords = []
                exclude_re = rule.get("exclude_re")
                require_re = rule.get("require_re")
                for el in data.get("elements") or []:
                    tags = el.get("tags") or {}
                    haystack = build_tag_haystack(tags)
                    if exclude_re and exclude_re.search(haystack):
                        continue
                    if require_re and not require_re.search(haystack):
                        continue
                    lat = el.get("lat")
                    lon = el.get("lon")
                    if lat is None or lon is None:
                        center = el.get("center") or {}
                        lat = center.get("lat")
                        lon = center.get("lon")
                    if lat is None or lon is None:
                        continue
                    coords.append((round(float(lat), 3), round(float(lon), 3)))
                return coords
            except Exception as exc:
                last_err = f"{exc} ({endpoint})"
                if attempt == 1:
                    time.sleep(5)
                    continue
                break

    raise RuntimeError(last_err or "Overpass nicht erreichbar")


def fetch_store_coords(store_name: str):
    rule = get_rule(store_name)
    all_coords = set()

    for idx, bbox in enumerate(DE_QUADRANTS, start=1):
        if idx > 1:
            time.sleep(2)
        try:
            pts = query_overpass_quadrant(bbox, rule, include_regex=True)
        except Exception as err:
            if rule.get("name_regex"):
                print(f"  Quadrant {idx}/4 mit Regex fehlgeschlagen ({err}) -> versuche Exakt-Abfrage...")
                time.sleep(3)
                pts = query_overpass_quadrant(bbox, rule, include_regex=False)
            else:
                raise
        all_coords.update(pts)
        print(f"  Quadrant {idx}/4 OK: +{len(pts)} Punkte (gesamt {len(all_coords)})")

    return sorted([lat, lon] for lat, lon in all_coords)


def is_fresh(entry: dict, today: date) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("rule_version") != RULE_VERSION:
        return False
    coords = entry.get("coords")
    if not isinstance(coords, list) or not coords:
        return False
    u = entry.get("updated_at")
    if not u:
        return False
    try:
        dt = datetime.strptime(u, "%Y-%m-%d").date()
        return (today - dt).days < REFRESH_DAYS
    except ValueError:
        return False


def main():
    today = today_berlin()
    active_stores = []
    if os.path.exists("angebote.json"):
        try:
            with open("angebote.json", "r", encoding="utf-8") as f:
                data = json.load(f)
            seen = set()
            for d in data.get("deals") or []:
                s = (d.get("store") or "").strip()
                if s and s != "Unbekannter Markt" and s not in seen:
                    seen.add(s)
                    active_stores.append(s)
        except Exception as exc:
            print(f"::warning::angebote.json konnte nicht gelesen werden: {exc}")

    cache = {"updated_at": None, "stores": {}}
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict) and isinstance(loaded.get("stores"), dict):
                cache = loaded
        except Exception as exc:
            print(f"::warning::{CACHE_FILE} konnte nicht gelesen werden: {exc}")

    print(f"Aktive Märkte in angebote.json: {active_stores}")
    changed = False

    for store in active_stores:
        existing = cache["stores"].get(store)
        if is_fresh(existing, today):
            print(f" -> {store}: aktuell ({existing.get('count', len(existing['coords']))} Filialen aus Cache)")
            continue

        print(f" -> Lade Filialen für {store} (4 Deutschland-Quadranten)...")
        try:
            coords = fetch_store_coords(store)
            if coords:
                cache["stores"][store] = {
                    "rule_version": RULE_VERSION,
                    "updated_at": today.strftime("%Y-%m-%d"),
                    "count": len(coords),
                    "coords": coords,
                }
                changed = True
                print(f"    OK: {len(coords)} Standorte gespeichert.")
            else:
                print(f"::warning::0 Standorte für {store} gefunden – behalte bisherigen Cache.")
        except Exception as exc:
            print(f"::warning::Filial-Update für {store} fehlgeschlagen ({exc}) – nächster Lauf versucht es erneut.")

    if changed or not os.path.exists(CACHE_FILE):
        cache["updated_at"] = datetime.now(BERLIN_TZ).strftime("%d.%m.%Y %H:%M")
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
        print(f"{CACHE_FILE} geschrieben ({len(cache['stores'])} Märkte).")
    else:
        print(f"{CACHE_FILE} unverändert.")


if __name__ == "__main__":
    main()
