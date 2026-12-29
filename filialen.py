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

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEADERS = {
    "User-Agent": "MonsterDealFinder/1.0 (GitHub Actions store cache)",
    "Content-Type": "application/x-www-form-urlencoded",
}

# Vier Quadranten über Deutschland (south, west, north, east)
DE_QUADRANTS = [
    (47.2, 5.8, 51.1, 10.6),
    (47.2, 10.6, 51.1, 15.1),
    (51.1, 5.8, 55.1, 10.6),
    (51.1, 10.6, 55.1, 15.1),
]

NETTO_MARKEN_RE = re.compile(r"marken[\s\-]*discount|netto-online\.de|\bedeka\b", re.I)
NETTO_SCOTTIE_RE = re.compile(
    r"salling|dansk|netto[\s\-]*aps|\baps\b|scottie|mit dem hund|"
    r"netto[\s\-]*nord|schwarzer?\s*netto|(?:^|//|\.)netto\.de(?![\w\-])",
    re.I,
)


def scottie_clauses(bbox_str: str) -> list:
    return [
        f'node["shop"="supermarket"]["operator"~"Netto.{{0,3}}ApS|Salling|Dansk",i]({bbox_str});',
        f'way["shop"="supermarket"]["operator"~"Netto.{{0,3}}ApS|Salling|Dansk",i]({bbox_str});',
        f'node["shop"="supermarket"]["brand"~"Salling|Dansk|Netto.{{0,3}}ApS",i]({bbox_str});',
        f'way["shop"="supermarket"]["brand"~"Salling|Dansk|Netto.{{0,3}}ApS",i]({bbox_str});',
        f'node["shop"="supermarket"]["name"~"Scottie|mit dem Hund|Netto.{{0,3}}ApS",i]({bbox_str});',
        f'way["shop"="supermarket"]["name"~"Scottie|mit dem Hund|Netto.{{0,3}}ApS",i]({bbox_str});',
        f'node["shop"="supermarket"]["website"~"netto\\\\.de",i]({bbox_str});',
        f'way["shop"="supermarket"]["website"~"netto\\\\.de",i]({bbox_str});',
        f'node["shop"="supermarket"]["contact:website"~"netto\\\\.de",i]({bbox_str});',
        f'way["shop"="supermarket"]["contact:website"~"netto\\\\.de",i]({bbox_str});',
    ]


STORE_QUERIES = {
    "netto marken-discount": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Netto Marken-Discount"],
        "exact_names": ["Netto Marken-Discount"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": NETTO_SCOTTIE_RE,
    },
    "netto mit dem scottie": {
        "shop_types": ["supermarket"],
        "exact_brands": [],
        "exact_names": [],
        "name_regex": None,
        "custom_clauses": scottie_clauses,
        "include_re": NETTO_SCOTTIE_RE,
        "exclude_re": NETTO_MARKEN_RE,
    },
    "netto": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Netto", "Netto Marken-Discount"],
        "exact_names": ["Netto", "Netto Marken-Discount"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "budni": {
        "shop_types": ["chemist", "supermarket"],
        "exact_brands": ["Budni", "BUDNI", "Budnikowsky"],
        "exact_names": ["Budni", "BUDNI", "Budnikowsky"],
        "name_regex": r"^Budni",
        "include_re": None,
        "exclude_re": None,
    },
    "penny": {
        "shop_types": ["supermarket"],
        "exact_brands": ["PENNY", "Penny", "Penny Markt", "Penny-Markt"],
        "exact_names": ["PENNY", "Penny", "Penny Markt", "Penny-Markt"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "v-markt": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["V-Markt", "V Markt"],
        "exact_names": ["V-Markt", "V Markt"],
        "name_regex": r"^V[ -]?Markt",
        "include_re": None,
        "exclude_re": re.compile(r"baumarkt", re.I),
    },
    "getränkeland": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränkeland", "GETRÄNKELAND"],
        "exact_names": ["Getränkeland", "GETRÄNKELAND"],
        "name_regex": r"^Getr(ä|ae)nke[\s\-]*land",
        "include_re": None,
        "exclude_re": None,
    },
    "getränkewelt": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränkewelt", "GETRÄNKEWELT"],
        "exact_names": ["Getränkewelt", "GETRÄNKEWELT"],
        "name_regex": r"^Getr(ä|ae)nke[\s\-]*welt",
        "include_re": None,
        "exclude_re": None,
    },
    "didi durstig": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Didi Durstig", "Didi's Durstig", "Didi-Durstig"],
        "exact_names": ["Didi Durstig", "Didi's Durstig", "Didi-Durstig"],
        "name_regex": r"didi.{0,4}durstig",
        "include_re": None,
        "exclude_re": None,
    },
    "trinkgut": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["trinkgut", "Trinkgut"],
        "exact_names": ["trinkgut", "Trinkgut"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "getränke hoffmann": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränke Hoffmann"],
        "exact_names": ["Getränke Hoffmann"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "dursty": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Dursty", "DURSTY"],
        "exact_names": ["Dursty", "DURSTY"],
        "name_regex": r"^Dursty",
        "include_re": None,
        "exclude_re": None,
    },
    "fristo": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Fristo", "FRISTO"],
        "exact_names": ["Fristo", "FRISTO"],
        "name_regex": r"^Fristo",
        "include_re": None,
        "exclude_re": None,
    },
    "orterer": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Orterer", "ORTERER"],
        "exact_names": ["Orterer", "ORTERER"],
        "name_regex": r"^Orterer",
        "include_re": None,
        "exclude_re": None,
    },
    "sagasser": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Sagasser", "SAGASSER"],
        "exact_names": ["Sagasser", "SAGASSER"],
        "name_regex": r"^Sagasser",
        "include_re": None,
        "exclude_re": None,
    },
    "trink & spare": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Trink & Spare", "Trink und Spare"],
        "exact_names": ["Trink & Spare", "Trink und Spare"],
        "name_regex": r"^Trink.{0,4}(&|und).{0,4}Spare",
        "include_re": None,
        "exclude_re": None,
    },
    "hol'ab!": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Hol'ab!", "Hol'ab", "Hol ab!"],
        "exact_names": ["Hol'ab!", "Hol'ab", "Hol ab!"],
        "name_regex": r"^Hol.{0,2}ab",
        "include_re": None,
        "exclude_re": None,
    },
    "finkbeiner": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Finkbeiner"],
        "exact_names": ["Finkbeiner"],
        "name_regex": r"^Finkbeiner",
        "include_re": None,
        "exclude_re": None,
    },
    "getränke quelle": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Getränkequelle", "Getränke Quelle"],
        "exact_names": ["Getränkequelle", "Getränke Quelle"],
        "name_regex": r"^Getr(ä|ae)nke[\s\-]*quelle",
        "include_re": None,
        "exclude_re": None,
    },
    "logo getränke": {
        "shop_types": ["beverages", "supermarket"],
        "exact_brands": ["Logo", "Logo Getränke-Fachmarkt"],
        "exact_names": ["Logo", "Logo Getränke-Fachmarkt"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": re.compile(r"logop[äa]die|logistik|webdesign|werbe|druck", re.I),
    },
    "rewe": {
        "shop_types": ["supermarket"],
        "exact_brands": ["REWE", "REWE City", "REWE Center", "REWE Markt"],
        "exact_names": ["REWE", "REWE City", "REWE Center", "REWE Markt"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "edeka": {
        "shop_types": ["supermarket"],
        "exact_brands": ["EDEKA", "Edeka", "E Center", "E-Center", "EDEKA Center"],
        "exact_names": ["EDEKA", "Edeka"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "e-center": {
        "shop_types": ["supermarket"],
        "exact_brands": ["E Center", "E-Center", "EDEKA Center"],
        "exact_names": ["E Center", "E-Center", "EDEKA Center"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "np-markt": {
        "shop_types": ["supermarket"],
        "exact_brands": ["NP", "NP-Markt", "NP Markt"],
        "exact_names": ["NP", "NP-Markt", "NP Markt"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "diska": {
        "shop_types": ["supermarket"],
        "exact_brands": ["diska", "Diska"],
        "exact_names": ["diska", "Diska"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "nah & gut": {
        "shop_types": ["supermarket", "convenience"],
        "exact_brands": ["nah & gut", "nah und gut"],
        "exact_names": ["nah & gut", "nah und gut"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "lidl": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Lidl"],
        "exact_names": ["Lidl"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "aldi nord": {
        "shop_types": ["supermarket"],
        "exact_brands": ["ALDI Nord", "Aldi Nord"],
        "exact_names": ["ALDI Nord", "Aldi Nord"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "aldi süd": {
        "shop_types": ["supermarket"],
        "exact_brands": ["ALDI SÜD", "ALDI Süd", "Aldi Süd"],
        "exact_names": ["ALDI SÜD", "ALDI Süd", "Aldi Süd"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "aldi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["ALDI", "ALDI Nord", "ALDI SÜD", "Aldi"],
        "exact_names": ["ALDI", "Aldi"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "kaufland": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Kaufland"],
        "exact_names": ["Kaufland"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "globus": {
        "shop_types": ["supermarket", "department_store"],
        "exact_brands": ["Globus", "GLOBUS"],
        "exact_names": ["Globus", "GLOBUS"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": re.compile(r"baumarkt", re.I),
    },
    "norma": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Norma", "NORMA"],
        "exact_names": ["Norma", "NORMA"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "tegut": {
        "shop_types": ["supermarket"],
        "exact_brands": ["tegut...", "tegut", "Tegut"],
        "exact_names": ["tegut...", "tegut", "Tegut"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "hit": {
        "shop_types": ["supermarket"],
        "exact_brands": ["HIT", "Hit"],
        "exact_names": ["HIT", "Hit"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "marktkauf": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Marktkauf", "MARKTKAUF"],
        "exact_names": ["Marktkauf", "MARKTKAUF"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "combi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Combi"],
        "exact_names": ["Combi"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "famila": {
        "shop_types": ["supermarket"],
        "exact_brands": ["famila", "Famila"],
        "exact_names": ["famila", "Famila"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "markant": {
        "shop_types": ["supermarket"],
        "exact_brands": ["MARKANT", "Markant"],
        "exact_names": ["MARKANT", "Markant"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "jibi": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Jibi", "JIBI"],
        "exact_names": ["Jibi", "JIBI"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "konsum": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Konsum", "Konsum Leipzig", "Konsum Dresden"],
        "exact_names": ["Konsum", "Konsum Leipzig", "Konsum Dresden"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "feneberg": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Feneberg"],
        "exact_names": ["Feneberg"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "simmel": {
        "shop_types": ["supermarket"],
        "exact_brands": ["Simmel"],
        "exact_names": ["Simmel"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "cap-markt": {
        "shop_types": ["supermarket", "convenience"],
        "exact_brands": ["CAP", "CAP-Markt", "CAP Markt"],
        "exact_names": ["CAP", "CAP-Markt", "CAP Markt"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "rossmann": {
        "shop_types": ["chemist"],
        "exact_brands": ["Rossmann", "ROSSMANN"],
        "exact_names": ["Rossmann", "ROSSMANN"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "müller": {
        "shop_types": ["chemist", "department_store"],
        "exact_brands": ["Müller"],
        "exact_names": ["Müller"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": re.compile(r"bäckerei|backhaus|fleischerei|metzgerei", re.I),
    },
    "dm": {
        "shop_types": ["chemist"],
        "exact_brands": ["dm", "dm-drogerie markt", "dm drogerie markt"],
        "exact_names": ["dm", "dm-drogerie markt"],
        "name_regex": r"^dm[\s\-]*drogerie",
        "include_re": None,
        "exclude_re": None,
    },
    "nahkauf": {
        "shop_types": ["supermarket"],
        "exact_brands": ["nahkauf", "Nahkauf"],
        "exact_names": ["nahkauf", "Nahkauf"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "wasgau": {
        "shop_types": ["supermarket"],
        "exact_brands": ["WASGAU", "Wasgau"],
        "exact_names": ["WASGAU", "Wasgau"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
    },
    "k+k": {
        "shop_types": ["supermarket"],
        "exact_brands": ["K+K", "K+K Klaas & Kock"],
        "exact_names": ["K+K"],
        "name_regex": None,
        "include_re": None,
        "exclude_re": None,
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
        "shop_types": ["supermarket"],
        "exact_brands": [escaped],
        "exact_names": [escaped],
        "name_regex": f"^{re.escape(escaped)}",
        "include_re": None,
        "exclude_re": None,
    }


def build_query(bbox: tuple, rule: dict, include_regex: bool = True) -> str:
    s, w, n, e = bbox
    bbox_str = f"{s},{w},{n},{e}"
    custom_fn = rule.get("custom_clauses")
    if custom_fn:
        clauses = custom_fn(bbox_str)
    else:
        clauses = []
        for st in rule["shop_types"]:
            for brand in rule["exact_brands"]:
                clauses.append(f'node["shop"="{st}"]["brand"="{brand}"]({bbox_str});')
                clauses.append(f'way["shop"="{st}"]["brand"="{brand}"]({bbox_str});')
            for name in rule["exact_names"]:
                clauses.append(f'node["shop"="{st}"]["name"="{name}"]({bbox_str});')
                clauses.append(f'way["shop"="{st}"]["name"="{name}"]({bbox_str});')
            if include_regex and rule.get("name_regex"):
                rx = rule["name_regex"]
                clauses.append(f'node["shop"="{st}"]["name"~"{rx}",i]({bbox_str});')
                clauses.append(f'way["shop"="{st}"]["name"~"{rx}",i]({bbox_str});')
    return f"[out:json][timeout:20];({''.join(clauses)});out center;"


def query_overpass_quadrant(bbox: tuple, rule: dict, include_regex: bool) -> list:
    query = build_query(bbox, rule, include_regex=include_regex)
    last_err = None

    for endpoint in OVERPASS_ENDPOINTS:
        try:
            resp = requests.post(
                endpoint,
                headers=HEADERS,
                data={"data": query},
                timeout=25,
            )
            if resp.status_code in (429, 503, 504):
                last_err = f"HTTP {resp.status_code} ({endpoint})"
                continue
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code} ({endpoint}): {resp.text[:160]}"
                break

            data = resp.json()
            remark = data.get("remark") or ""
            if re.search(r"runtime error|timed out|too many|out of memory", remark, re.I):
                last_err = f"Overpass-Limit ({endpoint}): {remark[:120]}"
                continue

            coords = []
            include_re = rule.get("include_re")
            exclude_re = rule.get("exclude_re")
            for el in data.get("elements") or []:
                tags = el.get("tags") or {}
                haystack = " ".join(
                    str(tags.get(k, ""))
                    for k in ("brand", "name", "operator", "alt_name", "website", "contact:website")
                )
                if include_re and not include_re.search(haystack):
                    continue
                if exclude_re and exclude_re.search(haystack):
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
            continue

    raise RuntimeError(last_err or "Overpass nicht erreichbar")


def fetch_store_coords(store_name: str):
    rule = get_rule(store_name)
    all_coords = set()

    for idx, bbox in enumerate(DE_QUADRANTS, start=1):
        if idx > 1:
            time.sleep(1.5)
        try:
            pts = query_overpass_quadrant(bbox, rule, include_regex=True)
        except Exception as err:
            if rule.get("name_regex") and not rule.get("custom_clauses"):
                print(f"  Quadrant {idx}/4 mit Regex fehlgeschlagen ({err}) -> versuche Exakt-Abfrage...")
                time.sleep(2)
                pts = query_overpass_quadrant(bbox, rule, include_regex=False)
            else:
                raise
        all_coords.update(pts)
        print(f"  Quadrant {idx}/4 OK: +{len(pts)} Punkte (gesamt {len(all_coords)})")

    return sorted([lat, lon] for lat, lon in all_coords)


def is_fresh(entry: dict, today: date) -> bool:
    if not isinstance(entry, dict):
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
                if s and s not in seen:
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
