import base64
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

try:
    from zoneinfo import ZoneInfo
    BERLIN_TZ = ZoneInfo("Europe/Berlin")
except Exception:
    BERLIN_TZ = timezone(timedelta(hours=1))

MEINPROSPEKT_URL = "https://www.meinprospekt.de/angebote/monster-energy"

FALLBACK_MODELS = [
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]

FALLBACK_URLS = [
    "https://www.aktionspreis.de/angebote/monster-energy-0-5l",
    "https://www.aktionspreis.de/angebote/monster-energy-zero-0-5l",
    "https://www.prospektangebote.de/anzeigen/angebote/monster-energy",
    "https://www.supermarktcheck.de/suche/?q=Monster+Energy",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}

IMAGE_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Referer": MEINPROSPEKT_URL,
    "Accept": "image/png,image/jpeg;q=0.9,*/*;q=0.5",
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

DATE_RANGE_RE = re.compile(
    r"(?:Mo\.?|Di\.?|Mi\.?|Do\.?|Fr\.?|Sa\.?|So\.?)?\s*"
    r"(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?"
    r"\s*[-–—]\s*"
    r"(?:Mo\.?|Di\.?|Mi\.?|Do\.?|Fr\.?|Sa\.?|So\.?)?\s*"
    r"(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?",
    re.IGNORECASE,
)

SINGLE_DATE_RE = re.compile(r"\bbis\s+(\d{1,2}\.\d{1,2}\.(?:\d{2,4})?)", re.IGNORECASE)
FROM_PRICE_RE = re.compile(r"\bab\s*(\d+[.,]\d{2})\s*€?", re.IGNORECASE)
UVP_RE = re.compile(r"\b(?:uvp|statt|normalpreis|einzelpreis)\s*[:=\-]?\s*(\d+[.,]\d{2})\s*€?", re.IGNORECASE)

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
SAVINGS_BEFORE_RE = re.compile(r"(\d+[.,]\d{2})\s*(?:€|eur)?\s*sparen\b", re.IGNORECASE)
DISCOUNT_PCT_RE = re.compile(r"[-−]\s*(\d{1,2})\s*%")
PFAND_RE = re.compile(
    r"(?:zzgl\.?\s*(?:pfand\s*)?(\d+[.,]\d{2})\s*(?:€|eur)?(?:\s*pfand)?|(\d+[.,]\d{2})\s*(?:€|eur)?\s*pfand\b)",
    re.IGNORECASE,
)
NOTE_RE = re.compile(
    r"(ab\s+\d+\s+(?:dosen|flaschen)\s+bleibt\s+der\s+einzelpreis\s+gleich\.?)",
    re.IGNORECASE,
)


def build_vision_prompt(store_hint: str, teaser_price=None) -> str:
    hint_lines = [f"Bekannter Markt laut Prospekt-Übersicht: {store_hint}"]
    if teaser_price is not None:
        hint_lines.append(f"Bekannter Einstiegspreis laut Übersicht: ab {teaser_price:.2f} €")
    context = "\n".join(hint_lines)

    return f"""Analysiere dieses zugeschnittene deutsche Supermarkt-Prospektbild für ein Monster Energy Drink Angebot sehr genau.
{context}

Dieses Bild stammt direkt aus der Monster-Energy-Angebotsliste dieses Marktes. Gib deshalb ausschließlich ein gültiges JSON-Array mit genau 1 Objekt zurück (kein Markdown, keine Erklärungen). Gib nur dann [] zurück, wenn offensichtlich ein völlig anderes Produkt ohne Bezug zu Monster Energy abgebildet ist.

Nutze exakt dieses JSON-Format:
{{
  "store": "{store_hint}",
  "product": "Produktname inkl. 0,5 l und Hinweis auf Sorten/Zero falls sichtbar",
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
    {{"min_qty": 2, "price": 0.99, "liter_price": 1.98, "discount_pct": 37, "savings": null}},
    {{"min_qty": 4, "price": 0.88, "liter_price": 1.76, "discount_pct": 44, "savings": 2.84}},
    {{"min_qty": 6, "price": 0.77, "liter_price": 1.54, "discount_pct": 51, "savings": 4.92}}
  ],
  "note": "Fußnote falls vorhanden (z.B. Ab 6 Dosen bleibt der Einzelpreis gleich.) oder null",
  "valid_until": "DD.MM.YYYY falls sichtbar, sonst null"
}}

Wichtige Regeln:
- Hochgestellte Fußnotenziffern direkt am Preis weglassen (z.B. 0.77³ -> 0.77, 0.88² -> 0.88).
- Lies auch kleinen Fließtext im Bild aufmerksam aus (z.B. Einzelpreis, Pfand, Grundpreis, "mit App", "ohne App", "Nur mit App", "ab 2/4/6 Dosen", Ersparnis-Kästchen wie "2.84 SPAREN" oder "4.92 SPAREN").
- Achte besonders auf App-Badges/Buttons wie "Nur mit App", "PENNY App", "Lidl Plus", "Kaufland Card", "Netto App" oder "REWE Bonus": Ein Preis in einem solchen Badge gehört zwingend in app_price (NICHT in price_no_app)! Der separate Preis daneben (z.B. im gelben Kreis oder neben "ohne App") gehört in price_no_app und single_price; tiers bleibt [].
- Gibt es eine Preisstaffelung (z.B. ab 2 / ab 4 / ab 6 Dosen), trage alle Staffeln in tiers ein und den Einzelpreis (falls sichtbar) in single_price und price_no_app; app_price und app_name bleiben null (außer eine Staffel gilt ausdrücklich nur mit App).
- Gibt es nur einen einfachen Angebotspreis ohne App-Badge und ohne Staffel (z.B. "0.88"), trage diesen in price_no_app und single_price ein; app_price und tiers bleiben null/leer.
- Nicht sichtbare oder wirklich unlesbare Felder zwingend auf null setzen, niemals erfinden. Zahlen immer als JSON-Zahl mit Punkt (z.B. 0.88) ausgeben."""


def today_berlin() -> date:
    return datetime.now(BERLIN_TZ).date()


def strip_query(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def decode_html(resp: requests.Response) -> str:
    try:
        return resp.content.decode("utf-8")
    except UnicodeDecodeError:
        return resp.content.decode(resp.encoding or "cp1252", errors="replace")


def to_float(value: str) -> float:
    return float(value.replace(",", "."))


def safe_float(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s or s.lower() == "null":
        return None
    m = re.search(r"(\d+[.,]\d+|\d+)", s)
    return float(m.group(1).replace(",", ".")) if m else None


def safe_int(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return abs(value)
    if isinstance(value, float):
        return abs(int(round(value)))
    s = str(value).strip()
    if not s or s.lower() == "null":
        return None
    m = re.search(r"(\d+)", s)
    return int(m.group(1)) if m else None


def clean_str(value):
    if value is None:
        return None
    s = str(value).strip()
    return None if not s or s.lower() == "null" else s


def normalize_text(text: str) -> str:
    t = text.replace("\xa0", " ").replace("\u202f", " ").replace("−", "-")
    t = re.sub(r"(\d+[.,]\d{2})[¹²³⁴⁵⁶⁷⁸⁹⁰\*]+", r"\1", t)
    return " ".join(t.split())


def matched_stores(text: str) -> list:
    low = (text or "").lower()
    found = []
    for s in STORES:
        if s.lower() in low:
            canon = STORE_CANONICAL.get(s.lower(), s)
            if canon not in found:
                found.append(canon)
    return found


def canonical_store(text: str):
    ms = matched_stores(text)
    return ms[0] if ms else None


def parse_date_de(date_str):
    if not date_str:
        return None
    s = str(date_str).strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def is_expired(valid_until_str, today: date) -> bool:
    vdate = parse_date_de(valid_until_str)
    if vdate is None:
        return False
    return vdate < today


def parse_date_range(text: str, today: date = None):
    today = today or today_berlin()
    m = DATE_RANGE_RE.search(text or "")
    if not m:
        return None, None
    d1, m1, y1_s, d2, m2, y2_s = m.groups()
    d1, m1, d2, m2 = int(d1), int(m1), int(d2), int(m2)

    def norm_year(ys):
        if not ys:
            return None
        y = int(ys)
        return y + 2000 if y < 100 else y

    end_year = norm_year(y2_s)
    if end_year is None:
        try:
            cand = date(today.year, m2, d2)
            end_year = today.year + 1 if (today - cand).days > 180 else today.year
        except ValueError:
            return None, None

    start_year = norm_year(y1_s)
    if start_year is None:
        start_year = end_year - 1 if m1 > m2 else end_year

    try:
        d_start = date(start_year, m1, d1)
        d_end = date(end_year, m2, d2)
        return d_start.strftime("%d.%m.%Y"), d_end.strftime("%d.%m.%Y")
    except ValueError:
        return None, None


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


def detect_image_mime(data: bytes, header_mime: str):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if header_mime in ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"):
        return header_mime
    return None


def download_best_image(image_url: str):
    """Probiert bei Query-Parametern (z. B. ?impolicy=SEO-OFFER) auch die Bild-URL ohne Parameter."""
    base_url = strip_query(image_url)
    urls_to_try = [base_url, image_url] if base_url and base_url != image_url else [image_url]

    best = None
    for candidate_url in urls_to_try:
        try:
            resp = requests.get(candidate_url, headers=IMAGE_HEADERS, timeout=25)
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            size = len(resp.content)
            label = "ohne Query" if candidate_url == base_url and base_url != image_url else "Karten-URL"
            print(f"    Bild-Test ({label}): HTTP {resp.status_code} | {ctype or '-'} | {size} Bytes")
            if resp.status_code != 200 or not (2000 <= size <= 10 * 1024 * 1024):
                continue
            mime = detect_image_mime(resp.content, ctype)
            if not mime:
                continue
            if best is None or size > best[2]:
                best = (resp.content, mime, size, candidate_url)
        except Exception as e:
            print(f"    Bild-Abruf fehlgeschlagen ({candidate_url}): {e}")

    if best is None:
        return None
    raw_bytes, mime, size, chosen_url = best
    print(f"    -> Verwendetes Bild: {size} Bytes | {mime}")
    return raw_bytes, mime, chosen_url


def pick_best_image(tag, base_url: str):
    if not tag:
        return None
    candidates = []

    for attr in ("data-srcset", "srcset"):
        raw = (tag.get(attr) or "").strip()
        if not raw:
            continue
        pairs = re.findall(r"(\S+)\s+(\d+w|[\d.]+x)(?=\s*,|\s*$)", raw, flags=re.I)
        if pairs:
            for url_tok, desc in pairs:
                url_tok = url_tok.strip(",")
                if not url_tok or url_tok.startswith("data:"):
                    continue
                d_low = desc.lower()
                if d_low.endswith("w"):
                    score = int(d_low[:-1])
                else:
                    score = int(float(d_low[:-1]) * 400)
                candidates.append((score, url_tok))
        else:
            url_tok = raw.strip().split()[0].strip(",")
            if url_tok and not url_tok.startswith("data:"):
                candidates.append((450, url_tok))

    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        val = (tag.get(attr) or "").strip()
        if val and not val.startswith("data:"):
            score = 400 if attr == "src" else 500
            candidates.append((score, val))

    if not candidates:
        return None

    bad_words = ("logo", "icon", "placeholder", "pixel", "sprite", "favicon", "avatar", "badge", "blank", "spinner")
    normalized = []
    for score, raw_url in candidates:
        full_url = urljoin(base_url, raw_url)
        low_url = full_url.lower()
        if not full_url.startswith(("http://", "https://")) or low_url.endswith(".svg"):
            continue
        penalty = -2000 if any(b in low_url for b in bad_words) else 0
        normalized.append((score + penalty, full_url))

    if not normalized:
        return None
    normalized.sort(key=lambda x: x[0], reverse=True)
    return normalized[0][1]


def finalize_deal(raw: dict) -> dict:
    volume_l = safe_float(raw.get("volume_l")) or 0.5
    uvp = safe_float(raw.get("uvp"))
    single_price = safe_float(raw.get("single_price"))
    pfand = safe_float(raw.get("pfand"))
    app_price = safe_float(raw.get("app_price"))
    price_no_app = safe_float(raw.get("price_no_app"))
    teaser_price = safe_float(raw.get("teaser_price"))
    app_name = clean_str(raw.get("app_name"))

    if app_price is not None:
        app_price = round(app_price, 2)
    if price_no_app is not None:
        price_no_app = round(price_no_app, 2)
    if single_price is not None:
        single_price = round(single_price, 2)
    if uvp is not None:
        uvp = round(uvp, 2)
    if pfand is not None:
        pfand = round(pfand, 2)

    if app_price is not None and price_no_app is not None and abs(price_no_app - app_price) < 0.005:
        price_no_app = None

    ref_for_pct = uvp or single_price

    tier_map = {}
    for t in raw.get("tiers") or []:
        if not isinstance(t, dict):
            continue
        qty = safe_int(t.get("min_qty"))
        price_val = safe_float(t.get("price"))
        if not qty or qty < 2 or price_val is None:
            continue
        price = round(price_val, 2)
        if not (0.39 <= price <= 1.99):
            continue
        existing = tier_map.get(qty)
        if existing is None or price < existing["price"]:
            liter_val = safe_float(t.get("liter_price"))
            liter_price = round(liter_val, 2) if liter_val is not None else (round(price / volume_l, 2) if volume_l else None)
            disc = safe_int(t.get("discount_pct"))
            if disc is None:
                disc = calc_discount(ref_for_pct, price)
            sav_val = safe_float(t.get("savings"))
            savings = round(sav_val, 2) if sav_val is not None else (round((ref_for_pct - price) * qty, 2) if ref_for_pct and ref_for_pct > price else None)
            tier_map[qty] = {
                "min_qty": qty,
                "price": price,
                "liter_price": liter_price,
                "discount_pct": disc,
                "savings": savings,
            }
    tiers = [tier_map[q] for q in sorted(tier_map)]

    if price_no_app is None and tiers and single_price is not None:
        price_no_app = single_price
    if single_price is None and tiers and price_no_app is not None:
        single_price = price_no_app

    app_only = bool(app_price is not None and price_no_app is None and not tiers)

    candidates = []
    if app_price is not None:
        candidates.append((app_price, 1, True, False))
    if price_no_app is not None:
        candidates.append((price_no_app, 1, False, False))
    for t in tiers:
        candidates.append((t["price"], t["min_qty"], False, False))

    if candidates:
        best_price, best_min_qty, best_req_app, best_is_from = sorted(
            candidates, key=lambda x: (x[0], 1 if x[2] else 0, x[1])
        )[0]
        single_candidates = [c for c in candidates if c[1] == 1]
        single_can_best = min((c[0] for c in single_candidates), default=None)
        single_can_no_app = price_no_app
    elif teaser_price is not None:
        best_price = round(teaser_price, 2)
        best_min_qty = 1
        best_req_app = False
        best_is_from = bool(raw.get("price_is_from", True))
        single_can_best = None
        single_can_no_app = None
    else:
        return None

    app_disc = safe_int(raw.get("app_discount_pct"))
    if app_disc is None and app_price is not None:
        app_disc = calc_discount(ref_for_pct, app_price)

    no_app_disc = safe_int(raw.get("no_app_discount_pct"))
    if no_app_disc is None and price_no_app is not None:
        no_app_disc = calc_discount(ref_for_pct, price_no_app)

    return {
        "store": raw["store"],
        "product": clean_str(raw.get("product")) or "Monster Energy 0,5 l",
        "volume_l": volume_l,
        "pfand": pfand,
        "uvp": uvp,
        "single_price": single_price,
        "price_no_app": price_no_app,
        "app_only": app_only,
        "app_name": app_name if app_price is not None else None,
        "app_price": app_price,
        "app_discount_pct": app_disc,
        "no_app_discount_pct": no_app_disc,
        "tiers": tiers,
        "best_price": best_price,
        "best_price_min_qty": best_min_qty,
        "best_price_requires_app": best_req_app,
        "best_price_is_from": best_is_from,
        "single_can_best_price": single_can_best,
        "single_can_no_app_price": single_can_no_app,
        "note": clean_str(raw.get("note")),
        "valid_from": clean_str(raw.get("valid_from")),
        "valid_until": clean_str(raw.get("valid_until")),
        "image_url": clean_str(raw.get("image_url")),
        "vision_model": clean_str(raw.get("vision_model")),
        "source": clean_str(raw.get("source")) or "Web",
        "url": clean_str(raw.get("url")),
    }


def extract_gemini_text(body: dict) -> str:
    candidates = body.get("candidates") or []
    if not candidates:
        raise ValueError(f"Keine candidates in API-Antwort: {str(body)[:300]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text_parts = [
        p["text"] for p in parts
        if isinstance(p, dict) and isinstance(p.get("text"), str) and p.get("text").strip() and not p.get("thought")
    ]
    if not text_parts:
        text_parts = [
            p["text"] for p in parts
            if isinstance(p, dict) and isinstance(p.get("text"), str) and p.get("text").strip()
        ]
    if not text_parts:
        raise ValueError(f"Kein Text-Teil in API-Antwort: {str(candidates[0])[:300]}")
    return "\n".join(text_parts).strip()


def parse_gemini_json(raw_text: str) -> list:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.I).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        arr_match = re.search(r"\[.*\]", cleaned, flags=re.S)
        obj_match = re.search(r"\{.*\}", cleaned, flags=re.S)
        snippet = arr_match.group(0) if arr_match else (obj_match.group(0) if obj_match else None)
        if not snippet:
            raise
        data = json.loads(snippet)

    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("deals", "angebote", "offers", "items", "results"):
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
        return [data]
    return []


def extract_meinprospekt_validity(soup: BeautifulSoup, today: date) -> dict:
    validity = {}
    for el in soup.select("a, article, li, div"):
        text = normalize_text(el.get_text(" ", strip=True))
        if not (15 <= len(text) <= 280):
            continue
        stores = matched_stores(text)
        if len(stores) != 1:
            continue
        v_from, v_until = parse_date_range(text, today=today)
        if not v_until or is_expired(v_until, today):
            continue
        store = stores[0]
        existing = validity.get(store)
        if existing is None or len(text) < existing[2]:
            validity[store] = (v_from, v_until, len(text))
    return {s: (v[0], v[1]) for s, v in validity.items()}


def parse_json_ld_or_next(soup: BeautifulSoup, base_url: str, validity_map: dict) -> list:
    found = []
    seen = set()

    for script in soup.find_all("script"):
        s_type = (script.get("type") or "").lower()
        s_id = script.get("id") or ""
        if "ld+json" not in s_type and s_id != "__NEXT_DATA__":
            continue
        raw_txt = script.string or script.get_text()
        if not raw_txt or "monster" not in raw_txt.lower():
            continue
        try:
            data = json.loads(raw_txt)
        except Exception:
            continue

        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue

            blob = json.dumps(
                {k: node.get(k) for k in ("name", "title", "description", "seller", "brand", "publisher") if k in node},
                ensure_ascii=False,
            )
            if "monster" in blob.lower():
                store = canonical_store(blob)
                img = node.get("image") or node.get("imageUrl") or node.get("thumbnail")
                if isinstance(img, list) and img:
                    img = img[0]
                if isinstance(img, dict):
                    img = img.get("url")
                img_url = urljoin(base_url, img) if isinstance(img, str) and img else None

                price_val = None
                offers = node.get("offers")
                if isinstance(offers, dict) and offers.get("price") is not None:
                    price_val = safe_float(offers["price"])
                elif node.get("price") is not None:
                    price_val = safe_float(node["price"])

                if store and price_val and 0.39 <= price_val <= 1.79 and (store, img_url) not in seen:
                    seen.add((store, img_url))
                    v_from, v_until = validity_map.get(store, (None, None))
                    found.append({
                        "store": store,
                        "product": str(node.get("name") or node.get("title") or "Monster Energy 0,5 l")[:100],
                        "teaser_price": price_val,
                        "price_is_from": True,
                        "valid_from": v_from,
                        "valid_until": v_until,
                        "image_url": img_url,
                        "url": base_url,
                        "source": "MeinProspekt (JSON)",
                    })

            for v in node.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)

    return found


def extract_meinprospekt_cards(soup: BeautifulSoup, base_url: str, validity_map: dict) -> list:
    heading = None
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "p", "div"]):
        txt = normalize_text(tag.get_text(" ", strip=True))
        if len(txt) <= 80 and "angebote diese woche" in txt.lower():
            heading = tag
            break

    candidate_tags = []
    if heading:
        print(f"Abschnitt gefunden: '{normalize_text(heading.get_text(' ', strip=True))}'")
        for el in heading.find_all_next():
            if el.name in ("h2", "h3") and "monster" not in el.get_text(" ", strip=True).lower():
                break
            if el.name in ("a", "article", "li", "div"):
                candidate_tags.append(el)
    else:
        print("Hinweis: Überschrift 'Angebote diese Woche' im Roh-HTML nicht gefunden – durchsuche gesamte Seite.")
        candidate_tags = soup.select("a, article, li, div")

    raw_cards = []
    for el in candidate_tags:
        imgs = el.find_all("img")
        if len(imgs) != 1:
            continue
        text = normalize_text(el.get_text(" ", strip=True))
        if not (15 <= len(text) <= 320):
            continue
        stores = matched_stores(text)
        if len(stores) != 1:
            continue
        if not re.search(r"\d+[.,]\d{2}", text):
            continue

        img_url = pick_best_image(imgs[0], base_url)
        if not img_url:
            continue

        raw_cards.append((stores[0], img_url, len(text), el, text))

    best_per_key = {}
    for store, img_url, tlen, el, text in raw_cards:
        key = (store, img_url)
        if key not in best_per_key or tlen < best_per_key[key][0]:
            best_per_key[key] = (tlen, el, text)

    cards = []
    for (store, img_url), (_, el, text) in best_per_key.items():
        no_liter = re.sub(r"\(\s*1\s*l(?:iter)?\s*[:=]\s*\d+[.,]\d{2}\s*\)", " ", text, flags=re.I)
        no_liter = re.sub(r"\(\s*\d+[.,]\d{2}\s*€?\s*/\s*l(?:iter)?\s*\)", " ", no_liter, flags=re.I)
        no_liter = re.sub(r"\b\d+[.,]\d{2}\s*€?\s*(?:je|pro|/)\s*l(?:iter)?\b", " ", no_liter, flags=re.I)

        from_m = FROM_PRICE_RE.search(no_liter)
        uvp_m = UVP_RE.search(no_liter)
        uvp = to_float(uvp_m.group(1)) if uvp_m else None

        all_nums = [to_float(x) for x in re.findall(r"(\d+[.,]\d{2})", no_liter) if 0.39 <= to_float(x) <= 2.49]
        teaser_price = to_float(from_m.group(1)) if from_m else (min(all_nums) if all_nums else None)
        if uvp is None and teaser_price is not None:
            higher = [n for n in all_nums if 1.19 <= n <= 2.49 and n > teaser_price]
            uvp = max(higher) if higher else None

        if teaser_price is None or teaser_price > 1.79:
            continue

        link_tag = el if el.name == "a" and el.get("href") else el.find("a", href=True)
        link_url = urljoin(base_url, link_tag["href"]) if link_tag and link_tag.get("href") else base_url

        prod = "Monster Energy 0,5 l"
        if "energy-drink" in text.lower():
            prod = "Monster Energy-Drink 0,5 l"
        elif "energy drink" in text.lower():
            prod = "Monster Energy Drink 0,5 l"

        v_from, v_until = validity_map.get(store, (None, None))
        cards.append({
            "store": store,
            "product": prod,
            "volume_l": 0.5,
            "uvp": uvp,
            "teaser_price": teaser_price,
            "price_is_from": True,
            "valid_from": v_from,
            "valid_until": v_until,
            "image_url": img_url,
            "url": link_url,
            "source": "MeinProspekt (Detailbild)",
        })

    return cards


def get_vision_config():
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    primary_model = os.environ.get("GEMINI_MODEL", "").strip().removeprefix("models/").strip()
    return api_key, primary_model


def get_vision_models(primary_model: str) -> list:
    models = []
    for m in [primary_model] + FALLBACK_MODELS:
        clean = (m or "").strip().removeprefix("models/").strip()
        if clean and clean not in models:
            models.append(clean)
    return models


def model_log_label(model_name: str, primary_model: str) -> str:
    return "GEMINI_MODEL (Secret)" if model_name == primary_model else model_name


def analyze_image_with_gemini(image_url: str, store_hint: str, valid_from, valid_until, teaser_price=None, exhausted_models=None):
    api_key, primary_model = get_vision_config()
    if not api_key or not primary_model:
        return None
    if exhausted_models is None:
        exhausted_models = set()

    img_data = download_best_image(image_url)
    if img_data is None:
        print(f"::warning::Kein gültiges Detailbild für {store_hint} geladen.")
        return None

    raw_bytes, mime, chosen_url = img_data
    b64 = base64.b64encode(raw_bytes).decode("utf-8")
    prompt = build_vision_prompt(store_hint, teaser_price=teaser_price)
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime, "data": b64}},
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json"},
    }

    models_to_try = get_vision_models(primary_model)
    for idx, model in enumerate(models_to_try):
        label = model_log_label(model, primary_model)
        if model in exhausted_models:
            print(f"    Überspringe {label} (Kontingent in diesem Lauf bereits erschöpft).")
            continue

        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        max_attempts = 2 if idx == 0 else 1

        for attempt in range(1, max_attempts + 1):
            try:
                print(f"    Sende an {label} (Versuch {attempt}/{max_attempts})...")
                resp = requests.post(
                    endpoint,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                    timeout=45,
                )
            except requests.exceptions.Timeout:
                print(f"    Timeout (45s) bei {label} -> wechsle auf nächstes Modell.")
                break
            except requests.exceptions.RequestException as e:
                print(f"    Verbindungsfehler bei {label}: {e}")
                if attempt < max_attempts:
                    time.sleep(5)
                    continue
                break

            if resp.status_code == 200:
                try:
                    raw_text = extract_gemini_text(resp.json())
                    items = parse_gemini_json(raw_text)
                except Exception as je:
                    print(f"    JSON-Fehler bei {label}: {je}")
                    break

                if not items:
                    print(f"    {label} gab [] zurück -> wechsle auf nächstes Modell.")
                    break

                item = items[0]
                has_price_info = (
                    bool(item.get("tiers"))
                    or safe_float(item.get("app_price")) is not None
                    or safe_float(item.get("price_no_app")) is not None
                    or safe_float(item.get("single_price")) is not None
                )
                if not has_price_info:
                    print(f"    {label} lieferte keine lesbaren Preise ({raw_text[:250]}) -> wechsle auf nächstes Modell.")
                    break

                item["store"] = store_hint or canonical_store(item.get("store"))
                item["valid_from"] = valid_from
                item["valid_until"] = valid_until or clean_str(item.get("valid_until"))
                item["image_url"] = chosen_url
                item["vision_model"] = "primary" if model == primary_model else model
                item["source"] = "MeinProspekt (Vision)"
                print(
                    f"    Vision-Erfolg mit {label} ({item['store']}): "
                    f"tiers={len(item.get('tiers') or [])} | "
                    f"app={item.get('app_price')} ({item.get('app_name')}) | "
                    f"ohne_app={item.get('price_no_app')} | uvp={item.get('uvp')}"
                )
                return item

            if resp.status_code == 429:
                err_preview = " ".join(resp.text.split())[:800]
                print(f"    API-Fehler 429 bei {label}: {err_preview}")
                print(f"::warning::Kontingent erschöpft (HTTP 429) bei {label} -> wechsle auf nächstes Modell.")
                exhausted_models.add(model)
                break

            if resp.status_code in (401, 403):
                err_preview = " ".join(resp.text.split())[:500]
                print(f"    API-Fehler {resp.status_code} bei {label}: {err_preview}")
                print(f"::warning::API-Key abgelehnt (HTTP {resp.status_code}) – bitte GEMINI_API_KEY prüfen.")
                return None

            if resp.status_code in (500, 503, 504) and attempt < max_attempts:
                err_preview = " ".join(resp.text.split())[:350]
                print(f"    API-Fehler {resp.status_code} bei {label}: {err_preview}")
                print("    Überlastung – warte 10 Sekunden für zweiten Versuch...")
                time.sleep(10)
                continue

            err_preview = " ".join(resp.text.split())[:500]
            print(f"    API-Fehler {resp.status_code} bei {label}: {err_preview}")
            break

    print(f"::warning::Vision-Analyse für {store_hint} auf allen Modellen fehlgeschlagen.")
    return None


def scrape_meinprospekt(today: date, vision_cache: dict):
    api_key, primary_model = get_vision_config()
    key_status = f"gesetzt ({len(api_key)} Zeichen)" if api_key else "FEHLT"
    fallback_info = ", ".join(FALLBACK_MODELS)
    print(f"Secrets-Check: GEMINI_API_KEY={key_status} | GEMINI_MODEL={'gesetzt' if primary_model else 'FEHLT'} | Fallbacks=[{fallback_info}]")
    print(f"Prüfe Hauptquelle: {MEINPROSPEKT_URL}")

    try:
        resp = requests.get(MEINPROSPEKT_URL, headers=HEADERS, timeout=20, allow_redirects=True)
        print(f"Status: {resp.status_code} | Länge: {len(resp.content)} Bytes | Ziel: {resp.url}")
        if resp.status_code != 200:
            return []

        html = decode_html(resp)
        soup = BeautifulSoup(html, "html.parser")
        title = normalize_text(soup.title.get_text()) if soup.title else "-"
        page_text = normalize_text(soup.get_text(" ", strip=True))
        print(
            f"Diagnose: Title='{title[:60]}' | "
            f"'monster energy'={('monster energy' in page_text.lower())} | "
            f"'__NEXT_DATA__'={bool(soup.find('script', id='__NEXT_DATA__'))}"
        )

        validity_map = extract_meinprospekt_validity(soup, today)
        print(f"Gefundene Gültigkeiten: {validity_map}")

        cards = extract_meinprospekt_cards(soup, resp.url, validity_map)
        if not cards:
            cards = parse_json_ld_or_next(soup, resp.url, validity_map)
        print(f"Gefundene MeinProspekt-Detailkarten: {len(cards)}")

        has_vision = bool(api_key and primary_model)
        exhausted_models = set()
        results = []
        for idx, card in enumerate(cards):
            img_url = card.get("image_url")
            store = card["store"]
            print(f" -> Karte: {store} | ab {card.get('teaser_price')} € | bis {card.get('valid_until')} | Bild={bool(img_url)}")

            ckey = strip_query(img_url)
            if ckey and ckey in vision_cache:
                cached = dict(vision_cache[ckey])
                cached["valid_from"] = card.get("valid_from") or cached.get("valid_from")
                cached["valid_until"] = card.get("valid_until") or cached.get("valid_until")
                cached["url"] = card.get("url") or MEINPROSPEKT_URL
                cached["_priority"] = 4
                print("    (Vollständiges Vision-Ergebnis aus Cache wiederverwendet)")
                results.append(cached)
                continue

            if img_url and has_vision:
                if idx > 0:
                    time.sleep(1)
                vision_item = analyze_image_with_gemini(
                    img_url,
                    store,
                    card.get("valid_from"),
                    card.get("valid_until"),
                    teaser_price=card.get("teaser_price"),
                    exhausted_models=exhausted_models,
                )
                if vision_item:
                    vision_item["url"] = card.get("url") or MEINPROSPEKT_URL
                    vision_item["_priority"] = 4
                    results.append(vision_item)
                    continue

            card["_priority"] = 2
            results.append(card)

        if not has_vision and cards:
            print("::warning::GEMINI_API_KEY oder GEMINI_MODEL fehlt -> nur Detailbilder ohne Staffel-/App-Auswertung gespeichert.")
        return results
    except Exception as e:
        print(f"Fehler bei MeinProspekt: {e}")
        return []


def clean_units_and_dates(text: str) -> str:
    t = text
    t = re.sub(r"\b(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.(?:\d{2,4}\b)?", " ", t)
    t = re.sub(r"\d+[.,]\d{2}\s*(?:€|eur|euro)?\s*(?:/|pro|je)\s*(?:1\s*)?(?:l|liter|kg|g|ml)\b", " ", t, flags=re.I)
    t = re.sub(r"\(\s*1\s*l(?:iter)?\s*[:=]\s*\d+[.,]\d{2}\s*\)", " ", t, flags=re.I)
    t = re.sub(r"\b(?:je\s*)?\d+[.,]\d+\s*(?:l|liter|ml)\b", " ", t, flags=re.I)
    t = re.sub(r"\bzzgl\.?\s*\d+[.,]\d{2}\s*€?\s*(?:pfand)?", " ", t, flags=re.I)
    t = re.sub(r"\b\d+[.,]\d{2}\s*€?\s*pfand\b", " ", t, flags=re.I)
    return t


def parse_fallback_text(raw_text: str, store_hint=None, url=None, today: date = None):
    today = today or today_berlin()
    text = normalize_text(raw_text)
    if not (10 <= len(text) <= 450):
        return None
    if "monster" not in text.lower() and (not url or "monster" not in url.lower()):
        return None
    store = store_hint or canonical_store(text)
    if not store:
        return None

    v_from, v_until = parse_date_range(text, today=today)
    if not v_until:
        v_until = first_capture(SINGLE_DATE_RE, text)
    if is_expired(v_until, today):
        return None

    no_units = clean_units_and_dates(text)
    pfand_s = first_capture(PFAND_RE, text)
    pfand = to_float(pfand_s) if pfand_s and 0.08 <= to_float(pfand_s) <= 0.50 else None
    uvp_m = UVP_RE.search(text)
    uvp = to_float(uvp_m.group(1)) if uvp_m else None
    note_m = NOTE_RE.search(text)
    note = note_m.group(1) if note_m else None

    tiers = []
    consumed = []
    for m in TIER_AB_RE.finditer(no_units):
        qty, price = int(m.group(1)), to_float(m.group(2))
        if 2 <= qty <= 24 and 0.45 <= price <= 1.49:
            before = no_units[max(0, m.start() - 30):m.start()]
            after = no_units[m.end():min(len(no_units), m.end() + 25)]
            sav = SAVINGS_BEFORE_RE.findall(before)
            pct = DISCOUNT_PCT_RE.search(before[-15:]) or DISCOUNT_PCT_RE.search(after[:15])
            tiers.append({
                "min_qty": qty,
                "price": price,
                "liter_price": round(price * 2, 2),
                "discount_pct": int(pct.group(1)) if pct else calc_discount(uvp, price),
                "savings": to_float(sav[-1]) if sav else None,
            })
            consumed.append(m.span())

    rem_chars = list(no_units)
    for a, b in consumed:
        for i in range(a, b):
            rem_chars[i] = " "
    rem_clean = re.sub(
        r"\b(?:uvp|statt|normalpreis|einzelpreis)\s*[:=\-]?\s*\d+[.,]\d{2}\s*€?",
        " ", "".join(rem_chars), flags=re.I,
    )
    rem_clean = re.sub(r"\d+[.,]\d{2}\s*€?\s*sparen\b|[-−]\s*\d+[.,]\d{2}\s*€", " ", rem_clean, flags=re.I)

    has_app = bool(APP_KEYWORDS.search(text))
    app_name_m = APP_NAME_RE.search(text)
    app_name = app_name_m.group(1).strip() if app_name_m else ("Markt-App" if has_app else None)

    exp_app = first_capture(MIT_APP_RE, rem_clean)
    exp_no_app = first_capture(NO_APP_RE, rem_clean)
    app_price = to_float(exp_app) if exp_app and 0.49 <= to_float(exp_app) <= 1.49 else None
    price_no_app = to_float(exp_no_app) if exp_no_app and 0.49 <= to_float(exp_no_app) <= 1.69 else None

    nums = sorted(set(to_float(x) for x in re.findall(r"(\d+[.,]\d{2})", rem_clean) if 0.49 <= to_float(x) <= 1.49))
    if has_app:
        if app_price is None and nums:
            app_price = nums[0]
        if price_no_app is None and app_price is not None:
            others = [p for p in nums if app_price < p <= 1.45 and abs(p - 2 * app_price) > 0.03]
            if others:
                price_no_app = others[0]
    elif price_no_app is None and not tiers and nums:
        price_no_app = nums[0]

    if not tiers and app_price is None and price_no_app is None:
        return None

    return {
        "store": store,
        "product": "Monster Energy 0,5 l",
        "volume_l": 0.5,
        "pfand": pfand,
        "uvp": uvp,
        "single_price": uvp if tiers else None,
        "price_no_app": price_no_app,
        "app_name": app_name,
        "app_price": app_price,
        "tiers": tiers,
        "note": note,
        "valid_from": v_from,
        "valid_until": v_until,
        "source": "Web-Fallback",
        "url": url,
        "_priority": 1,
    }


def scrape_fallback_urls(today: date, skip_stores: set) -> list:
    found = []
    for url in FALLBACK_URLS:
        try:
            print(f"Fallback-Quelle: {url}")
            resp = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue
            soup = BeautifulSoup(decode_html(resp), "html.parser")
            for block in soup.select("article, tr, li, div[class*='angebot'], div[class*='offer'], div[class*='card']"):
                text = block.get_text(" ", strip=True)
                img = block.find("img", alt=True)
                hint = canonical_store(text) or (canonical_store(img["alt"]) if img else None)
                if not hint or hint in skip_stores:
                    continue
                item = parse_fallback_text(text, store_hint=hint, url=resp.url, today=today)
                if item:
                    found.append(item)
        except Exception as e:
            print(f"Fallback-Fehler ({url}): {e}")
    return found


def load_active_cached(today: date):
    vision_cache = {}
    screenshot_cache = {}
    if not os.path.exists("angebote.json"):
        return vision_cache, screenshot_cache
    try:
        with open("angebote.json", "r", encoding="utf-8") as f:
            old = json.load(f)
        for d in old.get("deals", []):
            v_until = d.get("valid_until")
            if not v_until or is_expired(v_until, today):
                continue
            src = d.get("source") or ""
            vm = (d.get("vision_model") or "").lower()
            has_rich_data = bool(d.get("tiers")) or d.get("app_price") is not None or d.get("price_no_app") is not None
            if src == "MeinProspekt (Vision)" and "lite" not in vm and d.get("image_url") and has_rich_data:
                vision_cache[strip_query(d["image_url"])] = d
            elif "Prospekt (Screenshot)" in src:
                screenshot_cache[(d["store"], v_until)] = d
    except Exception as e:
        print(f"Cache konnte nicht gelesen werden: {e}")
    return vision_cache, screenshot_cache


def merge_all(raw_items: list, screenshot_cache: dict, today: date) -> list:
    by_store = {}
    for item in raw_items:
        if is_expired(item.get("valid_until"), today):
            continue
        by_store.setdefault(item["store"], []).append(item)

    for (store, v_until), s_deal in screenshot_cache.items():
        if is_expired(v_until, today):
            continue
        existing = by_store.get(store, [])
        if any(i.get("_priority", 1) >= 4 for i in existing):
            continue
        s_copy = dict(s_deal)
        s_copy["_priority"] = 3
        mp_match = next((i for i in existing if i.get("image_url")), None)
        if mp_match:
            s_copy["image_url"] = mp_match["image_url"]
            s_copy["url"] = mp_match.get("url") or s_copy.get("url")
        by_store.setdefault(store, []).append(s_copy)

    final = []
    for store, items in by_store.items():
        items.sort(
            key=lambda x: (
                x.get("_priority", 1),
                len(x.get("tiers") or []),
                1 if x.get("app_price") is not None else 0,
                1 if x.get("image_url") else 0,
            ),
            reverse=True,
        )
        fin = finalize_deal(items[0])
        if fin:
            final.append(fin)

    final.sort(key=lambda d: (d["best_price"], 1 if d["best_price_requires_app"] else 0, d["best_price_min_qty"]))
    return final


def run_self_test():
    today = date(2026, 12, 29)
    print("=== SELBSTTEST (Stand 29.12.2026) ===")
    for s in ("Mo. 28.12. - Sa. 2.1.2027", "Mo. 28.12. - So. 3.1.2027"):
        print(s, "->", parse_date_range(s, today=today))
    print("Query-Strip:", strip_query("https://content-media.bonial.biz/abc/main.jpg?impolicy=SEO-OFFER"))
    print("Modell-Kette:", get_vision_models("gemini-helium"))
    fake_thinking_body = {
        "candidates": [{
            "content": {
                "parts": [
                    {"thought": True, "text": "Prüfe Preise im Bild..."},
                    {"text": '[{"store":"Penny","app_price":"0,88","price_no_app":"0,99"}]'},
                ]
            }
        }]
    }
    parsed = parse_gemini_json(extract_gemini_text(fake_thinking_body))
    print("Thinking-JSON-Test:", parsed)
    print("Finalize-Test:", finalize_deal(parsed[0]))


def fetch_deals():
    today = today_berlin()
    vision_cache, screenshot_cache = load_active_cached(today)
    print(f"Aktives Datum (Berlin): {today.strftime('%d.%m.%Y')} | Cache: {len(vision_cache)} Vision, {len(screenshot_cache)} Screenshot")

    mp_items = scrape_meinprospekt(today, vision_cache)
    covered_stores = {i["store"] for i in mp_items} | {s for (s, _) in screenshot_cache}
    fb_items = scrape_fallback_urls(today, skip_stores=covered_stores)

    final_deals = merge_all(mp_items + fb_items, screenshot_cache, today)

    output = {
        "updated_at": datetime.now(BERLIN_TZ).strftime("%d.%m.%Y %H:%M"),
        "deals": final_deals,
    }
    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Fertig: {len(final_deals)} gültige Angebote gespeichert.")
    for d in final_deals:
        print(
            f" -> {d['store']}: ab {d['best_price']:.2f} € | "
            f"Staffeln={len(d['tiers'])} | App={d['app_price']} | OhneApp={d['price_no_app']} | "
            f"bis {d.get('valid_until') or '-'} | Quelle: {d['source']}"
        )


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_self_test()
    else:
        fetch_deals()
