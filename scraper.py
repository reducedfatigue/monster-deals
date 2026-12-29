import json
import re
from datetime import datetime
import requests
from bs4 import BeautifulSoup

URL = "https://www.aktionspreis.de/angebote/monster-energy"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

def parse_price(text: str) -> float:
    match = re.search(r"(\d+[.,]\d{2})", text)
    if match:
        return float(match.group(1).replace(",", "."))
    return 99.99

def fetch_deals():
    resp = requests.get(URL, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    deals = []
    for card in soup.select(".angebot, .offer-item, article"):
        text = " ".join(card.get_text(" ", strip=True).split())
        if "monster" not in text.lower():
            continue

        price = parse_price(text)
        if price >= 5.00:
            continue

        img = card.find("img", alt=True)
        store = img["alt"].strip() if img else "Supermarkt"

        deals.append({
            "store": store,
            "product": "Monster Energy 0,5l",
            "price": price,
            "info": text[:120],
            "url": URL
        })

    unique_deals = {(d["store"], d["price"]): d for d in deals}.values()
    sorted_deals = sorted(unique_deals, key=lambda x: x["price"])

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "deals": sorted_deals
    }

    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"{len(sorted_deals)} Angebote gespeichert.")

if __name__ == "__main__":
    fetch_deals()
