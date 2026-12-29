import json
import re
from datetime import datetime
import requests
from bs4 import BeautifulSoup

URLS = [
    "https://www.aktionspreis.de/angebote/monster-energy-0-5l",
    "https://www.aktionspreis.de/angebote/monster-energy-zero-0-5l",
    "https://www.aktionspreis.de/suche?q=Monster+Energy",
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
    "REWE", "EDEKA", "Lidl", "Aldi Nord", "Aldi Süd", "Aldi",
    "Penny", "Netto Marken-Discount", "Netto", "Kaufland",
    "Globus", "Norma", "Tegut", "HIT", "Marktkauf", "Combi",
    "Famila", "Rossmann", "Müller", "Trinkgut", "Getränke Hoffmann",
    "Nahkauf", "V-Markt", "Wasgau", "K+K"
]


def extract_price(text: str):
    match = re.search(r"(\d+[.,]\d{2})\s*€?", text)
    if match:
        val = float(match.group(1).replace(",", "."))
        if 0.49 <= val <= 2.50:  # Nur realistische Einzeldosen-Preise
            return val
    return None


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
            print(f"Status: {resp.status_code} | Ziel-URL: {resp.url}")

            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue

            soup = BeautifulSoup(resp.text, "html.parser")

            # Durchsucht gängige Angebots-Container, Zeilen und Karten
            for block in soup.select("article, tr, li, div[class*='angebot'], div[class*='offer'], div[class*='price']"):
                text = " ".join(block.get_text(" ", strip=True).split())
                if len(text) < 10 or len(text) > 350:
                    continue

                price = extract_price(text)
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

    # Duplikate entfernen (pro Markt + Preis nur einmal) und sortieren
    unique_deals = {(d["store"], d["price"]): d for d in deals}.values()
    sorted_deals = sorted(unique_deals, key=lambda x: x["price"])

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "deals": sorted_deals,
    }

    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Fertig: {len(sorted_deals)} Angebote gespeichert.")


if __name__ == "__main__":
    fetch_deals()
