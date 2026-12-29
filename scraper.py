import json
import re
from datetime import datetime
import requests
from bs4 import BeautifulSoup

URLS = [
    "https://www.aktionspreis.de/angebote/monster-energy-0-5l",
    "https://www.aktionspreis.de/angebote/monster-energy-zero-0-5l",
    "https://www.prospektangebote.de/anzeigen/angebote/monster-energy",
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


def extract_deal_price(text: str):
    # Literpreise (z. B. "2,01 €/l" oder "1l = 2,01") und Pfand entfernen
    cleaned = re.sub(r"\d+[.,]\d{2}\s*€?\s*/\s*(l|liter|kg)", "", text, flags=re.I)
    cleaned = re.sub(r"(1\s*l|liter|pfand|uvp|statt)\s*[:=]?\s*\d+[.,]\d{2}", "", cleaned, flags=re.I)

    matches = re.findall(r"(\d+[.,]\d{2})", cleaned)
    valid_prices = []
    for m in matches:
        val = float(m.replace(",", "."))
        # Nur realistische Aktionspreise für eine 0,5l-Dose (0,59 € bis 1,39 €)
        if 0.59 <= val <= 1.39:
            valid_prices.append(val)

    # Wenn mehrere Preise im Block stehen, nimm den günstigsten
    return min(valid_prices) if valid_prices else None


def find_store(text: str):
    lower = text.lower()
    for store in STORES:
        if store.lower() in lower:
            return store
    return None


def fetch_deals():
    deals = []

    for url in URLS:
        try:
            print(f"Prüfe: {url}")
            resp = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            print(f"Status: {resp.status_code} | Ziel: {resp.url}")

            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue

            soup = BeautifulSoup(resp.text, "html.parser")

            for block in soup.select("article, tr, li, div[class*='angebot'], div[class*='offer'], div[class*='item'], div[class*='card']"):
                text = " ".join(block.get_text(" ", strip=True).split())
                if len(text) < 10 or len(text) > 300:
                    continue

                # Muss sich wirklich um Monster handeln
                if "monster" not in text.lower() and "monster" not in url.lower():
                    continue

                price = extract_deal_price(text)
                if price is None:
                    continue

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
                    "price": price,
                    "info": text[:120],
                    "url": resp.url,
                })

        except Exception as e:
            print(f"Fehler bei {url}: {e}")

    # Pro Supermarkt nur das jeweils günstigste Angebot behalten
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
        print(f" -> {d['store']}: {d['price']:.2f} € ({d['info'][:60]}...)")


if __name__ == "__main__":
    fetch_deals()
