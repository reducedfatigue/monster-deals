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

APP_KEYWORDS = re.compile(
    r"\b(app|lidl\s*plus|kaufland\s*card|rewe\s*bonus|genuss\+|penny\s*app|netto\s*app|edeka\s*app)\b",
    re.IGNORECASE,
)


def extract_prices(text: str):
    # Literpreise (z. B. "2,01 €/l") und Pfand entfernen
    cleaned = re.sub(r"\d+[.,]\d{2}\s*€?\s*/\s*(l|liter|kg)", "", text, flags=re.I)
    cleaned = re.sub(r"(1\s*l|liter|pfand|uvp|statt)\s*[:=]?\s*\d+[.,]\d{2}", "", cleaned, flags=re.I)

    matches = re.findall(r"(\d+[.,]\d{2})", cleaned)
    valid_prices = sorted(set(
        float(m.replace(",", "."))
        for m in matches
        if 0.59 <= float(m.replace(",", ".")) <= 1.79
    ))
    return valid_prices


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
                if len(text) < 10 or len(text) > 450:
                    continue

                if "monster" not in text.lower() and "monster" not in url.lower():
                    continue

                prices = extract_prices(text)
                if not prices:
                    continue

                # Der Hauptpreis muss ein echtes Angebot sein (max. 1,39 €)
                main_price = prices[0]
                if main_price > 1.39:
                    continue

                store = find_store(text)
                if not store:
                    img = block.find("img", alt=True)
                    if img:
                        store = find_store(img["alt"])

                if not store:
                    continue

                app_only = bool(APP_KEYWORDS.search(text))
                # Wenn App-Deal und ein zweiter höherer Preis im Text steht -> Preis ohne App
                regular_price = prices[1] if (app_only and len(prices) > 1) else None

                deals.append({
                    "store": store,
                    "product": "Monster Energy 0,5l",
                    "price": main_price,
                    "app_only": app_only,
                    "regular_price": regular_price,
                    "info": text[:140],
                    "url": resp.url,
                })
                found_on_url += 1

            print(f" -> {found_on_url} Roh-Treffer auf dieser Seite")

        except Exception as e:
            print(f"Fehler bei {url}: {e}")

    # Pro Supermarkt das günstigste Angebot behalten
    best_per_store = {}
    for d in deals:
        s = d["store"]
        if s not in best_per_store or d["price"] < best_per_store[s]["price"]:
            best_per_store[s] = d

    sorted_deals = sorted(best_per_store.values(), key=lambda x: x["price"])

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "deals": sorted_deals,
    }

    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Fertig: {len(sorted_deals)} Angebote gespeichert.")
    for d in sorted_deals:
        app_txt = f" [APP | ohne App: {d['regular_price']:.2f} €]" if d["app_only"] and d["regular_price"] else (" [NUR APP]" if d["app_only"] else "")
        print(f" -> {d['store']}: {d['price']:.2f} €{app_txt}")


if __name__ == "__main__":
    fetch_deals()
