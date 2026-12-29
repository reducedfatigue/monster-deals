import json
import re
from datetime import datetime
import requests
from bs4 import BeautifulSoup

URLS = [
    "https://www.aktionspreis.de/angebote/monster-energy-0-5l",
    "https://www.aktionspreis.de/angebote/monster-energy-zero-0-5l",
    "https://www.prospektangebote.de/anzeigen/angebote/monster-energy",
    "https://www.meinprospekt.de/angebote/monster-energy",
    "https://www.supermarktcheck.de/suche/?q=Monster+Energy",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "de-DE,de;q=0.9",
}

STORES = [
    "Netto Marken-Discount", "Netto", "REWE", "EDEKA", "Lidl",
    "Aldi Nord", "Aldi Süd", "Aldi", "Penny", "Kaufland",
    "Globus", "Norma", "Tegut", "HIT", "Marktkauf", "Combi",
    "Famila", "Rossmann", "Müller", "Trinkgut", "Getränke Hoffmann",
    "Nahkauf", "V-Markt", "Wasgau", "K+K"
]

APP_NAME_PART = (
    r"(?:penny[\s\-]*|lidl[\s\-]*|netto[\s\-]*|edeka[\s\-]*|"
    r"rewe[\s\-]*|kaufland[\s\-]*|markt[\s\-]*)?"
    r"(?:app|plus|card|karte|bonus|coupon|genuss\+)"
)

APP_KEYWORDS = re.compile(
    r"\b(?:app|lidl\s*plus|kaufland\s*card|rewe\s*bonus|genuss\+|penny\s*app|netto\s*app|edeka\s*app)\b",
    re.IGNORECASE,
)

EXPLICIT_NO_APP_PATTERNS = [
    re.compile(rf"ohne\s+(?:die\s+)?{APP_NAME_PART}\s*[:=\-–]?\s*(?:je\s*|nur\s*|ca\.?\s*)?(\d+[.,]\d{{2}})", re.I),
    re.compile(rf"(\d+[.,]\d{{2}})\s*€?\s*\*?\s*(?:\(\s*)?ohne\s+(?:die\s+)?{APP_NAME_PART}", re.I),
]

EXPLICIT_APP_PATTERNS = [
    re.compile(rf"(?:mit|per|über|via)\s+(?:der\s+|die\s+)?{APP_NAME_PART}\s*[:=\-–]?\s*(?:je\s*|nur\s*|ca\.?\s*)?(\d+[.,]\d{{2}})", re.I),
    re.compile(rf"{APP_NAME_PART}[-\s]*preis\s*[:=\-–]?\s*(?:je\s*|nur\s*)?(\d+[.,]\d{{2}})", re.I),
    re.compile(rf"(\d+[.,]\d{{2}})\s*€?\s*\*?\s*(?:\(\s*)?(?:mit|per|über|via)\s+(?:der\s+|die\s+)?{APP_NAME_PART}", re.I),
]


def to_float(value: str) -> float:
    return float(value.replace(",", "."))


def clean_noise(text: str) -> str:
    t = text

    # Grundpreise, Literpreise und Mengenangaben (z. B. "1,76 €/1 l", "1 l = 1,76 €", "0,50 l")
    t = re.sub(r"\d+[.,]\d{2}\s*€?\s*/\s*(?:\d+[.,]?\d*\s*)?(?:l|liter|kg|g|ml)\b", " ", t, flags=re.I)
    t = re.sub(r"\d+[.,]\d{2}\s*€?\s*(?:pro|je)\s*(?:\d+[.,]?\d*\s*)?(?:l|liter|kg|g|ml)\b", " ", t, flags=re.I)
    t = re.sub(r"\b(?:1\s*l(?:iter)?|literpreis|grundpreis|preis\s*(?:pro|je)\s*(?:1\s*)?l(?:iter)?|pro\s*l(?:iter)?|je\s*l(?:iter)?)\s*[:=\-]?\s*\d+[.,]\d{2}\s*€?", " ", t, flags=re.I)
    t = re.sub(r"\b\d+[.,]\d{2}\s*(?:l|liter)\b", " ", t, flags=re.I)

    # Pfand entfernen
    t = re.sub(r"(?:zzgl\.?|inkl\.?)\s*\d+[.,]\d{2}\s*€?\s*(?:pfand)?", " ", t, flags=re.I)
    t = re.sub(r"\d+[.,]\d{2}\s*€?\s*pfand\b", " ", t, flags=re.I)
    t = re.sub(r"\bpfand\s*[:=\-]?\s*\d+[.,]\d{2}\s*€?", " ", t, flags=re.I)

    # UVP, Streichpreise, Normalpreise und Ersparnisse entfernen
    t = re.sub(r"\b(?:uvp|statt|bisher|vorher|ehem\.?|normalpreis|regulär(?:er\s*preis)?|letzter\s*preis|sonst)\s*(?:preis|bisher|nur|ca\.?)?\s*[:=\-]?\s*\d+[.,]\d{2}\s*€?", " ", t, flags=re.I)
    t = re.sub(r"\d+[.,]\d{2}\s*€?\s*\*?\s*(?:uvp|normalpreis|regulär)\b", " ", t, flags=re.I)
    t = re.sub(r"\b(?:sparen|spare|du\s*sparst|ersparnis|rabatt|günstiger)\s*(?:sie\s*|dir\s*)?[:=\-]?\s*\d+[.,]\d{2}\s*€?", " ", t, flags=re.I)
    t = re.sub(r"(?<!\w)[-−]\d+[.,]\d{2}\s*€", " ", t)
    t = re.sub(r"\d+[.,]\d{2}\s*€?\s*(?:sparen|ersparnis|rabatt|günstiger|weniger)\b", " ", t, flags=re.I)

    return t


def first_match_in_range(patterns, text: str, min_val: float, max_val: float):
    for pattern in patterns:
        for m in pattern.findall(text):
            val = to_float(m)
            if min_val <= val <= max_val:
                return val
    return None


def parse_offer_prices(text: str):
    app_only = bool(APP_KEYWORDS.search(text))
    cleaned = clean_noise(text)

    matches = re.findall(r"(\d+[.,]\d{2})", cleaned)
    all_prices = sorted(set(
        to_float(m) for m in matches if 0.59 <= to_float(m) <= 1.79
    ))

    if app_only:
        explicit_app = first_match_in_range(EXPLICIT_APP_PATTERNS, cleaned, 0.59, 1.39)
        explicit_no_app = first_match_in_range(EXPLICIT_NO_APP_PATTERNS, cleaned, 0.59, 1.99)

        if explicit_app is not None:
            main_price = explicit_app
        else:
            candidates = [p for p in all_prices if p <= 1.39]
            main_price = candidates[0] if candidates else None

        if main_price is None:
            return None

        if explicit_no_app is not None and explicit_no_app > main_price:
            regular_price = explicit_no_app
            regular_source = "explicit"
        else:
            # Ohne ausdrücklichen Text nur Preise bis 1,39 € und nicht den ~2x Literpreis akzeptieren
            inferred = [
                p for p in all_prices
                if main_price < p <= 1.39 and abs(p - 2 * main_price) > 0.03
            ]
            if inferred:
                regular_price = inferred[0]
                regular_source = "inferred"
            else:
                regular_price = None
                regular_source = "none"
    else:
        candidates = [p for p in all_prices if p <= 1.39]
        if not candidates:
            return None
        main_price = candidates[0]
        regular_price = None
        regular_source = "none"

    return main_price, app_only, regular_price, regular_source, all_prices


def find_store(text: str):
    lower = text.lower()
    for store in STORES:
        if store.lower() in lower:
            return store
    return None


def fetch_deals():
    deals = []

    for url in URLS:
        found_on_url = 0
        try:
            print(f"Prüfe: {url}")
            resp = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            print(f"Status: {resp.status_code} | Ziel: {resp.url}")

            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue

            soup = BeautifulSoup(resp.text, "html.parser")

            for block in soup.select(
                "article, tr, li, div[class*='angebot'], div[class*='offer'], "
                "div[class*='item'], div[class*='card'], div[class*='product']"
            ):
                text = " ".join(block.get_text(" ", strip=True).split())
                if len(text) < 10 or len(text) > 350:
                    continue

                if "monster" not in text.lower() and "monster" not in url.lower():
                    continue

                parsed = parse_offer_prices(text)
                if parsed is None:
                    continue

                main_price, app_only, regular_price, regular_source, debug_prices = parsed

                store = find_store(text)
                if not store:
                    img = block.find("img", alt=True)
                    if img:
                        store = find_store(img["alt"])

                if not store:
                    continue

                deals.append({
                    "store": store,
                    "product": "Monster Energy 0,5l",
                    "price": main_price,
                    "app_only": app_only,
                    "regular_price": regular_price,
                    "regular_source": regular_source,
                    "debug_prices": debug_prices,
                    "info": text[:160],
                    "url": resp.url,
                })
                found_on_url += 1

            print(f" -> {found_on_url} Roh-Treffer auf dieser Seite")

        except Exception as e:
            print(f"Fehler bei {url}: {e}")

    # Pro Supermarkt besten Treffer behalten (günstigster Preis, bei Gleichstand expliziter/saubererer Block)
    source_rank = {"explicit": 2, "inferred": 1, "none": 0}
    best_per_store = {}
    for d in deals:
        s = d["store"]
        if s not in best_per_store:
            best_per_store[s] = d
            continue

        cur = best_per_store[s]
        if d["price"] < cur["price"]:
            best_per_store[s] = d
        elif d["price"] == cur["price"]:
            d_rank = source_rank[d["regular_source"]]
            c_rank = source_rank[cur["regular_source"]]
            if d_rank > c_rank or (d_rank == c_rank and len(d["info"]) < len(cur["info"])):
                best_per_store[s] = d

    sorted_internal = sorted(best_per_store.values(), key=lambda x: x["price"])
    sorted_deals = [
        {k: v for k, v in d.items() if k not in ("regular_source", "debug_prices")}
        for d in sorted_internal
    ]

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "deals": sorted_deals,
    }

    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Fertig: {len(sorted_internal)} Angebote gespeichert.")
    for d in sorted_internal:
        if d["app_only"] and d["regular_price"] is not None:
            app_txt = f" [APP | ohne App ({d['regular_source']}): {d['regular_price']:.2f} €]"
        elif d["app_only"]:
            app_txt = " [NUR APP | kein Ohne-App-Preis gefunden]"
        else:
            app_txt = ""
        print(f" -> {d['store']}: {d['price']:.2f} €{app_txt}")
        print(f"    Text: {d['info']}")
        print(f"    Erkannte Preise nach Filter: {d['debug_prices']}")


if __name__ == "__main__":
    fetch_deals()
