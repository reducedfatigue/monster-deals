import base64
import glob
import json
import mimetypes
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import urljoin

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
    "Nahkauf", "V-Markt", "Wasgau", "K+K",
]

STORE_CANONICAL = {
    "netto": "Netto Marken-Discount",
}

APP_NAME_PART = (
    r"(?:penny[\s\-]*|lidl[\s\-]*|netto[\s\-]*|edeka[\s\-]*|"
    r"rewe[\s\-]*|kaufland[\s\-]*|markt[\s\-]*)?"
    r"(?:app|plus|card|karte|bonus|genuss\+)"
)

APP_NAME_RE = re.compile(
    r"\b(penny[\s\-]*app|lidl[\s\-]*plus|kaufland[\s\-]*card|rewe[\s\-]*bonus|"
    r"netto[\s\-]*app|edeka[\s\-]*app|genuss\+|markt[\s\-]*app)\b",
    re.IGNORECASE,
)

APP_KEYWORDS = re.compile(
    r"\b(?:app|lidl\s*plus|kaufland\s*card|rewe\s*bonus|genuss\+|"
    r"penny\s*app|netto\s*app|edeka\s*app)\b",
    re.IGNORECASE,
)

NO_APP_RE = re.compile(
    rf"(?:ohne\s+(?:die\s+)?{APP_NAME_PART}\s*[:=\-–]?\s*(?:je\s*|nur\s*)?(\d+[.,]\d{{2}})"
    rf"|(\d+[.,]\d{{2}})\s*(?:€|eur)?\s*(?:\(\s*)?ohne\s+(?:die\s+)?{APP_NAME_PART})",
    re.IGNORECASE,
)

MIT_APP_RE = re.compile(
    rf"(?:(?:mit|per|über|via|nur\s+mit|nur\s+gültig\s+mit)\s+(?:der\s+|die\s+)?{APP_NAME_PART}\s*[:=\-–]?\s*(?:je\s*|nur\s*)?(\d+[.,]\d{{2}})"
    rf"|{APP_NAME_PART}[-\s]*preis\s*[:=\-–]?\s*(?:je\s*|nur\s*)?(\d+[.,]\d{{2}})"
    rf"|(\d+[.,]\d{{2}})\s*(?:€|eur)?\s*(?:\(\s*)?(?:nur\s+)?(?:gültig\s+)?(?:mit|per|über|via)\s+(?:der\s+|die\s+)?{APP_NAME_PART})",
    re.IGNORECASE,
)

TIER_AB_RE = re.compile(
    r"\bab\s*(\d{1,2})\s*(?:dosen?|flaschen?|stück|stk\.?)\s*"
    r"(?:für\s*)?(?:je\s*(?:dose|flasche|stück|stk\.?)?\s*|[:=\-–]\s*)?"
    r"(\d+[.,]\d{2})\s*(?:€|eur)?",
    re.IGNORECASE,
)

TIER_PACK_RE = re.compile(
    r"\b(\d{1,2})\s*(?:dosen?|flaschen?)\s*(?:für|zum\s*preis\s*von)\s*"
    r"(\d+[.,]\d{2})\s*(?:€|eur)?",
    re.IGNORECASE,
)

SAVINGS_BEFORE_RE = re.compile(r"(\d+[.,]\d{2})\s*(?:€|eur)?\s*sparen\b", re.IGNORECASE)
DISCOUNT_PCT_RE = re.compile(r"[-−]\s*(\d{1,2})\s*%")
PFAND_RE = re.compile(
    r"(?:zzgl\.?\s*(?:pfand\s*)?(\d+[.,]\d{2})\s*(?:€|eur)?(?:\s*pfand)?|(\d+[.,]\d{2})\s*(?:€|eur)?\s*pfand\b)",
    re.IGNORECASE,
)
REF_PRICE_RE = re.compile(
    r"\b(?:uvp|einzelpreis|normalpreis|statt|regulär(?:er\s*preis)?)\s*[:=\-]?\s*(\d+[.,]\d{2})",
    re.IGNORECASE,
)
VALID_UNTIL_RE = re.compile(
    r"\bbis\s+(\d{1,2}\.\d{1,2}\.(?:\d{2,4})?)",
    re.IGNORECASE,
)
NOTE_RE = re.compile(
    r"(ab\s+\d+\s+(?:dosen|flaschen)\s+bleibt\s+der\s+einzelpreis\s+gleich\.?)",
    re.IGNORECASE,
)


def decode_html(resp: requests.Response) -> str:
    try:
        return resp.content.decode("utf-8")
    except UnicodeDecodeError:
        return resp.content.decode(resp.encoding or "cp1252", errors="replace")


def to_float(value: str) -> float:
    return float(value.replace(",", "."))


def normalize_text(text: str) -> str:
    t = text.replace("\xa0", " ").replace("\u202f", " ").replace("−", "-")
    # Hochgestellte Fußnotenziffern direkt nach Preisen entfernen (z. B. 0.77³ -> 0.77, 0.88² -> 0.88)
    t = re.sub(r"(\d+[.,]\d{2})[¹²³⁴⁵⁶⁷⁸⁹⁰\*]+", r"\1", t)
    return " ".join(t.split())


def canonical_store(name: str):
    if not name:
        return None
    low = name.lower()
    for s in STORES:
        if s.lower() in low:
            return STORE_CANONICAL.get(s.lower(), s)
    return None


def clean_units_and_dates(text: str) -> str:
    t = text
    # Datumsangaben entfernen (z. B. 02.01.26, 29.12.2026)
    t = re.sub(r"\b(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.(?:\d{2,4}\b)?", " ", t)
    # Grundpreise / Literpreise in allen Schreibweisen entfernen
    t = re.sub(r"\(\s*1\s*l(?:iter)?\s*[:=]\s*\d+[.,]\d{2}\s*(?:€|eur|euro)?\s*\)", " ", t, flags=re.I)
    t = re.sub(r"\b1\s*l(?:iter)?\s*[:=]\s*\d+[.,]\d{2}\s*(?:€|eur|euro)?", " ", t, flags=re.I)
    t = re.sub(r"\(\s*\d+[.,]\d{2}\s*(?:€|eur|euro)?\s*/\s*(?:\d+[.,]?\d*\s*)?(?:l|liter|kg|g|ml)\s*\)", " ", t, flags=re.I)
    t = re.sub(r"\d+[.,]\d{2}\s*(?:€|eur|euro)?\s*/\s*(?:\d+[.,]?\d*\s*)?(?:l|liter|kg|g|ml)\b", " ", t, flags=re.I)
    t = re.sub(r"\d+[.,]\d{2}\s*(?:€|eur|euro)?\s*(?:pro|je)\s*(?:\d+[.,]?\d*\s*)?(?:l|liter|kg|g|ml)\b", " ", t, flags=re.I)
    # Füllmenge entfernen (z. B. 0,5 Liter, je 0,5 l)
    t = re.sub(r"\b(?:je\s*)?\d+[.,]\d+\s*(?:l|liter|ml)\b", " ", t, flags=re.I)
    # Pfand entfernen
    t = re.sub(r"\bzzgl\.?\s*(?:pfand\s*)?\d+[.,]\d{2}\s*(?:€|eur)?(?:\s*pfand)?(?:\s*pro\s*dose)?", " ", t, flags=re.I)
    t = re.sub(r"\b\d+[.,]\d{2}\s*(?:€|eur)?\s*pfand\b", " ", t, flags=re.I)
    t = re.sub(r"\bpfand\s*[:=\-]?\s*\d+[.,]\d{2}\s*(?:€|eur)?", " ", t, flags=re.I)
    return t


def clean_all_noise(text: str) -> str:
    t = clean_units_and_dates(text)
    # UVP / Einzelpreis / Streichpreise entfernen (wurden vorher separat ausgelesen)
    t = re.sub(
        r"\b(?:uvp|statt|bisher|vorher|ehem\.?|normalpreis|einzelpreis|regulär(?:er\s*preis)?|letzter\s*preis|sonst)"
        r"\s*(?:preis|bisher|nur|ca\.?)?\s*[:=\-]?\s*\d+[.,]\d{2}\s*(?:€|eur)?",
        " ", t, flags=re.I,
    )
    # Ersparnisse und Rabatte entfernen
    t = re.sub(r"\b(?:sparen|spare|du\s*sparst|ersparnis|rabatt|günstiger)\s*(?:sie\s*|dir\s*)?[:=\-]?\s*\d+[.,]\d{2}\s*(?:€|eur)?", " ", t, flags=re.I)
    t = re.sub(r"\d+[.,]\d{2}\s*(?:€|eur)?\s*(?:sparen|ersparnis|rabatt|günstiger|weniger)\b", " ", t, flags=re.I)
    t = re.sub(r"[-−]\s*\d+[.,]\d{2}\s*€", " ", t)
    t = re.sub(r"[-−]\s*\d{1,2}\s*%", " ", t)
    return t


def first_capture(pattern: re.Pattern, text: str):
    m = pattern.search(text)
    if not m:
        return None
    for g in m.groups():
        if g:
            return g
    return None


def calc_discount(ref, price):
    if ref and price and ref > price > 0:
        return int(((ref - price) / ref) * 100)
    return None


def parse_valid_date(date_str):
    if not date_str:
        return None
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except ValueError:
            continue
    return None


def finalize_deal(raw: dict) -> dict:
    volume_l = raw.get("volume_l") or 0.5
    uvp = raw.get("uvp")
    single_price = raw.get("single_price") or uvp
    ref_for_pct = uvp or single_price

    # Tiers bereinigen, sortieren und fehlende Felder exakt berechnen
    tier_map = {}
    for t in raw.get("tiers") or []:
        qty = int(t["min_qty"])
        price = round(float(t["price"]), 2)
        if qty < 2 or not (0.39 <= price <= 1.99):
            continue
        existing = tier_map.get(qty)
        if existing is None or price < existing["price"]:
            liter_price = t.get("liter_price")
            if liter_price is None and volume_l:
                liter_price = round(price / volume_l, 2)
            disc = t.get("discount_pct")
            if disc is None:
                disc = calc_discount(ref_for_pct, price)
            savings = t.get("savings")
            if savings is None and ref_for_pct and ref_for_pct > price:
                savings = round((ref_for_pct - price) * qty, 2)
            tier_map[qty] = {
                "min_qty": qty,
                "price": price,
                "liter_price": liter_price,
                "discount_pct": disc,
                "savings": savings,
            }
    tiers = [tier_map[q] for q in sorted(tier_map)]

    app_price = round(float(raw["app_price"]), 2) if raw.get("app_price") is not None else None
    price_no_app = round(float(raw["price_no_app"]), 2) if raw.get("price_no_app") is not None else None

    if price_no_app is None and tiers and single_price is not None:
        price_no_app = round(float(single_price), 2)

    app_only = bool(app_price is not None and price_no_app is None and not tiers)

    # Besten Dosenpreis und App-/Mengen-Bedingung ermitteln
    candidates = []
    if app_price is not None:
        candidates.append((app_price, 1, True))
    if price_no_app is not None:
        candidates.append((price_no_app, 1, False))
    for t in tiers:
        candidates.append((t["price"], t["min_qty"], False))

    if not candidates:
        return None

    # Bei gleichem Preis: ohne App und kleinere Mindestmenge bevorzugen
    best_price, best_min_qty, best_req_app = sorted(
        candidates, key=lambda x: (x[0], 1 if x[2] else 0, x[1])
    )[0]

    single_candidates = [c for c in candidates if c[1] == 1]
    single_can_best = min((c[0] for c in single_candidates), default=None)

    app_disc = raw.get("app_discount_pct")
    if app_disc is None and app_price is not None:
        app_disc = calc_discount(ref_for_pct, app_price)

    no_app_disc = raw.get("no_app_discount_pct")
    if no_app_disc is None and price_no_app is not None:
        no_app_disc = calc_discount(ref_for_pct, price_no_app)

    return {
        "store": raw["store"],
        "product": raw.get("product") or "Monster Energy 0,5 l",
        "volume_l": volume_l,
        "pfand": raw.get("pfand"),
        "uvp": round(float(uvp), 2) if uvp is not None else None,
        "single_price": round(float(single_price), 2) if single_price is not None else None,
        "price_no_app": price_no_app,
        "app_only": app_only,
        "app_name": raw.get("app_name") if app_price is not None else None,
        "app_price": app_price,
        "app_discount_pct": app_disc,
        "no_app_discount_pct": no_app_disc,
        "tiers": tiers,
        "best_price": best_price,
        "best_price_min_qty": best_min_qty,
        "best_price_requires_app": best_req_app,
        "single_can_best_price": single_can_best,
        "single_can_no_app_price": price_no_app,
        "note": raw.get("note"),
        "valid_until": raw.get("valid_until"),
        "source": raw.get("source") or "Web",
        "url": raw.get("url"),
    }


def extract_tiers(text_no_units: str, ref_price=None):
    tiers = []
    consumed_spans = []

    for m in TIER_AB_RE.finditer(text_no_units):
        qty = int(m.group(1))
        price = to_float(m.group(2))
        if not (2 <= qty <= 24 and 0.45 <= price <= 1.49):
            continue

        before = text_no_units[max(0, m.start() - 30):m.start()]
        after = text_no_units[m.end():min(len(text_no_units), m.end() + 25)]

        sav_matches = SAVINGS_BEFORE_RE.findall(before)
        savings = to_float(sav_matches[-1]) if sav_matches else None

        pct_match = DISCOUNT_PCT_RE.search(before[-15:]) or DISCOUNT_PCT_RE.search(after[:15])
        disc = int(pct_match.group(1)) if pct_match else calc_discount(ref_price, price)

        tiers.append({
            "min_qty": qty,
            "price": price,
            "liter_price": round(price * 2, 2),
            "discount_pct": disc,
            "savings": savings,
        })
        consumed_spans.append(m.span())

    if not tiers:
        for m in TIER_PACK_RE.finditer(text_no_units):
            qty = int(m.group(1))
            total = to_float(m.group(2))
            if not (2 <= qty <= 24):
                continue
            unit_price = round(total / qty, 2)
            if 0.45 <= unit_price <= 1.49:
                tiers.append({
                    "min_qty": qty,
                    "price": unit_price,
                    "liter_price": round(unit_price * 2, 2),
                    "discount_pct": calc_discount(ref_price, unit_price),
                    "savings": None,
                })
                consumed_spans.append(m.span())

    # Entferne Staffel-Ausschnitte aus dem Resttext, damit Staffelpreise nicht als Einzelpreis gelten
    remaining = list(text_no_units)
    for start, end in consumed_spans:
        for i in range(start, end):
            remaining[i] = " "
    return tiers, "".join(remaining)


def parse_offer_text(raw_text: str, store_hint=None, url=None, source="Web", priority=1):
    text = normalize_text(raw_text)
    if len(text) < 10:
        return None
    if "monster" not in text.lower() and (not url or "monster" not in url.lower()):
        return None

    store = store_hint or canonical_store(text)
    if not store:
        return None

    pfand_str = first_capture(PFAND_RE, text)
    pfand = to_float(pfand_str) if pfand_str and 0.08 <= to_float(pfand_str) <= 0.50 else None

    uvp_matches = [to_float(x) for x in REF_PRICE_RE.findall(text) if 1.19 <= to_float(x) <= 2.49]
    uvp = max(uvp_matches) if uvp_matches else None

    single_m = re.search(r"\beinzelpreis\s*[:=\-]?\s*(\d+[.,]\d{2})", text, re.I)
    single_price = to_float(single_m.group(1)) if single_m else None

    valid_until = first_capture(VALID_UNTIL_RE, text)
    note_m = NOTE_RE.search(text)
    note = note_m.group(1) if note_m else None

    app_name_m = APP_NAME_RE.search(text)
    app_name = app_name_m.group(1).strip() if app_name_m else ("Markt-App" if APP_KEYWORDS.search(text) else None)
    has_app = bool(APP_KEYWORDS.search(text))

    # 1. Preisstaffelungen zuerst sauber extrahieren
    no_units = clean_units_and_dates(text)
    tiers, text_without_tiers = extract_tiers(no_units, ref_price=single_price or uvp)

    # 2. Explizite "mit App"- und "ohne App"-Preise auslesen
    clean_text = clean_all_noise(text_without_tiers)

    explicit_app_str = first_capture(MIT_APP_RE, clean_text)
    explicit_no_app_str = first_capture(NO_APP_RE, clean_text)

    app_price = to_float(explicit_app_str) if explicit_app_str and 0.49 <= to_float(explicit_app_str) <= 1.49 else None
    price_no_app = to_float(explicit_no_app_str) if explicit_no_app_str and 0.49 <= to_float(explicit_no_app_str) <= 1.69 else None

    # 3. Verbleibende Einzelpreise analysieren
    rem_prices = sorted(set(
        to_float(m) for m in re.findall(r"(\d+[.,]\d{2})", clean_text)
        if 0.49 <= to_float(m) <= 1.49
    ))

    if has_app:
        if app_price is None and rem_prices:
            if price_no_app is not None:
                lower = [p for p in rem_prices if p < price_no_app]
                if lower:
                    app_price = lower[0]
            else:
                app_price = rem_prices[0]

        if price_no_app is None and app_price is not None:
            # Zweiter Preis > App-Preis (und nicht versehentlich ~2x App-Preis = Literpreis)
            others = [
                p for p in rem_prices
                if app_price < p <= 1.45 and abs(p - 2 * app_price) > 0.03
            ]
            if others:
                price_no_app = others[0]
    else:
        if price_no_app is None and not tiers and rem_prices:
            price_no_app = rem_prices[0]

    # Kein verwertbares Angebot vorhanden
    if not tiers and app_price is None and price_no_app is None:
        return None

    # Rabatt-Prozente bei eindeutigem Kontext mitnehmen
    app_disc = None
    no_app_disc = None
    if app_price is not None:
        m = re.search(rf"[-−]\s*(\d{{1,2}})\s*%\s*{re.escape(f'{app_price:.2f}'.replace('.', '.'))}", text.replace(",", "."))
        if m:
            app_disc = int(m.group(1))
    if price_no_app is not None:
        m = re.search(rf"[-−]\s*(\d{{1,2}})\s*%\s*{re.escape(f'{price_no_app:.2f}'.replace('.', '.'))}", text.replace(",", "."))
        if m:
            no_app_disc = int(m.group(1))

    # Produktvariante leicht ableiten
    product = "Monster Energy 0,5 l"
    if "zero" in text.lower() or "ultra" in text.lower():
        product = "Monster Energy 0,5 l (auch Zero)"

    return {
        "store": store,
        "product": product,
        "volume_l": 0.5,
        "pfand": pfand,
        "uvp": uvp,
        "single_price": single_price,
        "price_no_app": price_no_app,
        "app_name": app_name,
        "app_price": app_price,
        "app_discount_pct": app_disc,
        "no_app_discount_pct": no_app_disc,
        "tiers": tiers,
        "note": note,
        "valid_until": valid_until,
        "source": source,
        "url": url,
        "_priority": priority,
        "_app_prices_seen": {app_price} if app_price is not None else set(),
    }


def parse_flyer_images_with_gemini():
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "").strip()
    image_paths = sorted(
        p for pattern in ("prospekte/*.jpg", "prospekte/*.jpeg", "prospekte/*.png", "prospekte/*.webp")
        for p in glob.glob(pattern)
    )

    if not image_paths:
        return []
    if not api_key or not model:
        print(
            f"Hinweis: {len(image_paths)} Bild(er) in prospekte/ gefunden, "
            "aber GEMINI_API_KEY oder GEMINI_MODEL ist nicht als GitHub-Secret gesetzt."
        )
        return []

    prompt = """Analysiere dieses deutsche Supermarkt-Prospektbild für Monster Energy Drink Angebote.
Gib ausschließlich ein gültiges JSON-Array zurück (keine Erklärungen, kein Markdown).
Wenn kein Monster Energy Angebot zu sehen ist, gib [] zurück.

Für jedes Monster Energy Angebot nutze exakt diese Struktur:
{
  "store": "Marktname (z.B. Netto Marken-Discount, Penny, Lidl, REWE, EDEKA, Kaufland)",
  "product": "Produktname inkl. 0,5 l und Hinweis auf Zero/Sorten falls sichtbar",
  "volume_l": 0.5,
  "pfand": 0.25,
  "uvp": 1.59,
  "single_price": 1.59,
  "price_no_app": 0.99,
  "app_name": "PENNY App oder null",
  "app_price": 0.88,
  "app_discount_pct": 44,
  "no_app_discount_pct": 37,
  "tiers": [
    {"min_qty": 2, "price": 0.99, "liter_price": 1.98, "discount_pct": 37, "savings": null}
  ],
  "note": "Fußnote falls vorhanden (z.B. Ab 6 Dosen bleibt der Einzelpreis gleich.) oder null",
  "valid_until": "DD.MM.YYYY falls sichtbar, sonst null"
}

Wichtige Regeln:
- Ignoriere hochgestellte Fußnotenziffern direkt am Preis (0.77³ -> 0.77, 0.88² -> 0.88).
- Unterscheide strikt zwischen Preis MIT App (app_price), Preis OHNE App (price_no_app) und Staffelpreisen (tiers).
- Trage bei Staffelangeboten (z.B. ab 2 / ab 4 / ab 6 Dosen) den Einzelpreis in single_price und price_no_app ein.
- Setze nicht sichtbare Werte auf null, nicht raten."""

    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    results = []

    for path in image_paths:
        try:
            print(f"Analysiere Prospektbild: {path}")
            mime = mimetypes.guess_type(path)[0] or "image/jpeg"
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")

            payload = {
                "contents": [{
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": mime, "data": b64}},
                    ]
                }],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
            }

            resp = requests.post(
                endpoint,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=45,
            )
            resp.raise_for_status()
            body = resp.json()
            raw_json = body["candidates"][0]["content"]["parts"][0]["text"].strip()
            raw_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json, flags=re.I)
            parsed_items = json.loads(raw_json)
            if isinstance(parsed_items, dict):
                parsed_items = [parsed_items]

            fname_store = canonical_store(os.path.basename(path))
            for item in parsed_items:
                store = canonical_store(item.get("store")) or fname_store
                if not store:
                    continue
                item["store"] = store
                item["source"] = "Prospekt (Vision)"
                item["url"] = None
                item["_priority"] = 3
                item["_app_prices_seen"] = {item["app_price"]} if item.get("app_price") is not None else set()
                results.append(item)
                print(f" -> Vision-Treffer: {store}")
        except Exception as e:
            print(f"Fehler bei Vision-Analyse von {path}: {e}")

    return results


def scrape_web_deals():
    raw_deals = []
    detail_links = set()

    for url in URLS:
        found = 0
        try:
            print(f"Prüfe: {url}")
            resp = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            print(f"Status: {resp.status_code} | Ziel: {resp.url}")
            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue

            soup = BeautifulSoup(decode_html(resp), "html.parser")

            # Verlinkte Detailseiten auf aktionspreis.de sammeln (oft vollständiger)
            if "aktionspreis.de" in resp.url:
                for a in soup.find_all("a", href=True):
                    href = urljoin(resp.url, a["href"])
                    low_href = href.lower()
                    if "monster" in low_href and any(s.lower().split()[0] in low_href for s in STORES):
                        if href != resp.url:
                            detail_links.add(href)

            for block in soup.select(
                "article, tr, li, div[class*='angebot'], div[class*='offer'], "
                "div[class*='item'], div[class*='card'], div[class*='product']"
            ):
                text = block.get_text(" ", strip=True)
                if len(text) < 10 or len(text) > 500:
                    continue
                img = block.find("img", alt=True)
                store_hint = canonical_store(text) or (canonical_store(img["alt"]) if img else None)
                parsed = parse_offer_text(text, store_hint=store_hint, url=resp.url, source="Web", priority=1)
                if parsed:
                    raw_deals.append(parsed)
                    found += 1

            print(f" -> {found} Roh-Treffer")
        except Exception as e:
            print(f"Fehler bei {url}: {e}")

    # Bis zu 5 Detailseiten nachladen, um fehlende "ohne App"-Infos oder Staffeln zu ergänzen
    for durl in list(detail_links)[:5]:
        try:
            time.sleep(0.5)
            resp = requests.get(durl, headers=HEADERS, timeout=12, allow_redirects=True)
            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue
            soup = BeautifulSoup(decode_html(resp), "html.parser")
            for block in soup.select("main, article, div[class*='angebot'], div[class*='detail'], div[class*='offer']"):
                text = block.get_text(" ", strip=True)
                if len(text) < 15 or len(text) > 900:
                    continue
                parsed = parse_offer_text(text, url=resp.url, source="Web-Detail", priority=2)
                if parsed:
                    raw_deals.append(parsed)
        except Exception as e:
            print(f"Detailseite übersprungen ({durl}): {e}")

    return raw_deals


def load_active_screenshot_deals():
    """Behält verifizierte Prospekt-Deals aus der vorhandenen angebote.json, solange valid_until in der Zukunft liegt."""
    if not os.path.exists("angebote.json"):
        return []
    try:
        with open("angebote.json", "r", encoding="utf-8") as f:
            old = json.load(f)
        today = datetime.now().date()
        kept = []
        for d in old.get("deals", []):
            if "Prospekt" not in (d.get("source") or ""):
                continue
            vdate = parse_valid_date(d.get("valid_until"))
            if vdate and vdate >= today:
                d_copy = dict(d)
                d_copy["_priority"] = 3
                d_copy["_app_prices_seen"] = {d["app_price"]} if d.get("app_price") is not None else set()
                kept.append(d_copy)
        return kept
    except Exception:
        return []


def merge_store_deals(raw_deals: list) -> list:
    by_store = {}
    for d in raw_deals:
        by_store.setdefault(d["store"], []).append(d)

    merged_final = []
    for store, items in by_store.items():
        # Falls Vision-/Prospekt-Eintrag vorhanden, gewinnt dieser direkt
        max_prio = max(i.get("_priority", 1) for i in items)
        if max_prio >= 3:
            best_vision = sorted(
                [i for i in items if i.get("_priority", 1) >= 3],
                key=lambda x: (len(x.get("tiers") or []), 1 if x.get("price_no_app") is not None else 0),
                reverse=True,
            )[0]
            fin = finalize_deal(best_vision)
            if fin:
                merged_final.append(fin)
            continue

        # Alle Preise sammeln, die irgendwo für diesen Markt an eine App gekoppelt wurden
        # -> verhindert, dass verschachtelte Unter-DIVs ohne das Wort "App" eine Warnung löschen
        app_prices_seen = set()
        for i in items:
            app_prices_seen |= i.get("_app_prices_seen", set())

        # Reichste Staffel wählen
        best_tiers = []
        for i in items:
            t = i.get("tiers") or []
            if len(t) > len(best_tiers):
                best_tiers = t

        app_candidates = [i["app_price"] for i in items if i.get("app_price") is not None]
        app_price = min(app_candidates) if app_candidates else None

        no_app_candidates = [
            i["price_no_app"] for i in items
            if i.get("price_no_app") is not None and i["price_no_app"] not in app_prices_seen
        ]
        price_no_app = min(no_app_candidates) if no_app_candidates else None

        # App-Name, UVP, Einzelpreis, Pfand, Notiz, Datum aus dem vollständigsten Treffer übernehmen
        pick = lambda key: next((i.get(key) for i in sorted(items, key=lambda x: -x.get("_priority", 1)) if i.get(key) is not None), None)
        merged = {
            "store": store,
            "product": pick("product") or "Monster Energy 0,5 l",
            "volume_l": 0.5,
            "pfand": pick("pfand"),
            "uvp": pick("uvp"),
            "single_price": pick("single_price"),
            "price_no_app": price_no_app,
            "app_name": pick("app_name"),
            "app_price": app_price,
            "tiers": best_tiers,
            "note": pick("note"),
            "valid_until": pick("valid_until"),
            "source": pick("source") or "Web",
            "url": pick("url"),
        }
        fin = finalize_deal(merged)
        if fin:
            merged_final.append(fin)

    merged_final.sort(key=lambda d: (d["best_price"], 1 if d["best_price_requires_app"] else 0, d["best_price_min_qty"]))
    return merged_final


def run_self_test():
    samples = [
        (
            "Netto Marken-Discount",
            "beim Kauf von 6 Dosen 4.92 sparen Monster Energy Drink taurin- & koffeinhaltig "
            "versch. Sorten 0,5 Liter zzgl. Pfand 0.25 pro Dose Einzelpreis: 1.59 (3.18 / l) "
            "ab 2 Dosen (1.98 / l) ab 4 Dosen (1.76 / l) ab 6 Dosen (1.54 / l) "
            "*Ab 6 Dosen bleibt der Einzelpreis gleich. -37% ab 2 Dosen je 0.99 1.59 "
            "2.84 SPAREN ab 4 Dosen je 0.88 1.59 -44% 4.92 SPAREN ab 6 Dosen je 0.77³ 1.59 -51%",
        ),
        (
            "Penny",
            "MONSTER Energy-Drink Versch. Sorten, koffein- und taurinhaltig, zzgl. 0.25 Pfand, "
            "je 0,5 l (1 l = 1.98) mit PENNY App 0.88 (1 l = 1.76) -37% 0.99 UVP 1.59 "
            "-44% 0.88² Nur mit App",
        ),
        (
            "Penny",
            "noch 4 Tage gültig, bis 02.01.26 0,88 € -45 % Tiefstpreis 1,76 € je Liter | nur gültig mit Penny App",
        ),
    ]
    print("=== SELBSTTEST ===")
    for store, txt in samples:
        raw = parse_offer_text(txt, store_hint=store, source="Test")
        fin = finalize_deal(raw) if raw else None
        print(json.dumps(fin, ensure_ascii=False, indent=2))


def fetch_deals():
    all_raw = []
    all_raw.extend(load_active_screenshot_deals())
    all_raw.extend(parse_flyer_images_with_gemini())
    all_raw.extend(scrape_web_deals())

    final_deals = merge_store_deals(all_raw)

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "deals": final_deals,
    }

    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Fertig: {len(final_deals)} Angebote gespeichert.")
    for d in final_deals:
        if d["tiers"]:
            t_str = ", ".join(f"ab {t['min_qty']}: {t['price']:.2f} €" for t in d["tiers"])
            print(f" -> {d['store']}: Staffel [{t_str}] | Einzelpreis: {d['single_price']} €")
        elif d["app_price"] is not None:
            no_app = f"{d['price_no_app']:.2f} €" if d["price_no_app"] is not None else "unbekannt"
            print(f" -> {d['store']}: mit App {d['app_price']:.2f} € | ohne App: {no_app}")
        else:
            print(f" -> {d['store']}: {d['best_price']:.2f} €")


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_self_test()
    else:
        fetch_deals()
