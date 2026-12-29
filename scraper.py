import base64
import json
import mimetypes
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

try:
    from zoneinfo import ZoneInfo
    BERLIN_TZ = ZoneInfo("Europe/Berlin")
except Exception:
    BERLIN_TZ = timezone(timedelta(hours=1))

MEINPROSPEKT_URL = "https://www.meinprospekt.de/angebote/monster-energy"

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
LITER_PRICE_RE = re.compile(
    r"(?:1\s*l(?:iter)?\s*[:=]\s*(\d+[.,]\d{2})|(\d+[.,]\d{2})\s*€?\s*/\s*l(?:iter)?)",
    re.IGNORECASE,
)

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

VISION_PROMPT = """Analysiere dieses deutsche Supermarkt-Prospektbild für Monster Energy Drink Angebote.
Gib ausschließlich ein gültiges JSON-Array zurück (kein Markdown, keine Erklärungen).
Wenn kein Monster Energy Angebot zu sehen ist, gib [] zurück.

Für jedes Monster Energy Angebot nutze exakt dieses JSON-Format:
{
  "store": "Marktname oder null",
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
    {"min_qty": 2, "price": 0.99, "liter_price": 1.98, "discount_pct": 37, "savings": null}
  ],
  "note": "Fußnote falls vorhanden (z.B. Ab 6 Dosen bleibt der Einzelpreis gleich.) oder null",
  "valid_until": "DD.MM.YYYY falls sichtbar, sonst null"
}

Regeln:
- Hochgestellte Fußnotenziffern direkt am Preis weglassen (0.77³ -> 0.77, 0.88² -> 0.88).
- Strikt unterscheiden zwischen Preis MIT App (app_price), Preis OHNE App (price_no_app) und Staffelpreisen (tiers).
- Bei Staffelpreisen (z.B. ab 2 / ab 4 / ab 6 Dosen) den Einzelpreis in single_price und price_no_app eintragen.
- Nicht sichtbare Felder auf null setzen, niemals raten."""


def today_berlin() -> date:
    return datetime.now(BERLIN_TZ).date()


def decode_html(resp: requests.Response) -> str:
    try:
        return resp.content.decode("utf-8")
    except UnicodeDecodeError:
        return resp.content.decode(resp.encoding or "cp1252", errors="replace")


def to_float(value: str) -> float:
    return float(value.replace(",", "."))


def normalize_text(text: str) -> str:
    t = text.replace("\xa0", " ").replace("\u202f", " ").replace("−", "-")
    t = re.sub(r"(\d+[.,]\d{2})[¹²³⁴⁵⁶⁷⁸⁹⁰\*]+", r"\1", t)
    return " ".join(t.split())


def matched_stores(text: str) -> list:
    low = (text or "").lower()
    found = []
    for s in STORES:
        # "Netto Marken-Discount" und "Netto" zusammenzählen, nicht doppelt werten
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
    """Erkennt Bereiche wie 'Mo. 28.12. - Sa. 2.1.2027' inkl. Jahreswechsel."""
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


def pick_best_image(tag, base_url: str):
    if not tag:
        return None
    candidates = []

    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        val = (tag.get(attr) or "").strip()
        if val and not val.startswith("data:"):
            candidates.append((1000, val))

    for attr in ("data-srcset", "srcset"):
        raw = (tag.get(attr) or "").strip()
        if not raw:
            continue
        for url_tok, w_tok in re.findall(r"(https?://\S+|//\S+|/\S+)(?:\s+(\d+)w|\s+[\d.]+x)?", raw):
            url_tok = url_tok.rstrip(",")
            if not url_tok.startswith("data:"):
                candidates.append((int(w_tok) if w_tok else 500, url_tok))

    if not candidates:
        return None

    bad_words = ("logo", "icon", "placeholder", "pixel", "sprite", "favicon", "avatar")
    normalized = []
    for score, raw_url in candidates:
        full_url = urljoin(base_url, raw_url)
        if not full_url.startswith(("http://", "https://")):
            continue
        penalty = -1000 if any(b in full_url.lower() for b in bad_words) else 0
        normalized.append((score + penalty, full_url))

    if not normalized:
        return None
    normalized.sort(key=lambda x: x[0], reverse=True)
    return normalized[0][1]


def finalize_deal(raw: dict) -> dict:
    volume_l = raw.get("volume_l") or 0.5
    uvp = raw.get("uvp")
    single_price = raw.get("single_price")
    ref_for_pct = uvp or single_price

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
    teaser_price = round(float(raw["teaser_price"]), 2) if raw.get("teaser_price") is not None else None

    if price_no_app is None and tiers and single_price is not None:
        price_no_app = round(float(single_price), 2)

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
        # MeinProspekt-HTML-Fallback: nur "ab X,XX €" bekannt, Rest steht im Detailbild
        best_price = teaser_price
        best_min_qty = 1
        best_req_app = False
        best_is_from = bool(raw.get("price_is_from", True))
        single_can_best = None
        single_can_no_app = None
    else:
        return None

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
        "best_price_is_from": best_is_from,
        "single_can_best_price": single_can_best,
        "single_can_no_app_price": single_can_no_app,
        "note": raw.get("note"),
        "valid_from": raw.get("valid_from"),
        "valid_until": raw.get("valid_until"),
        "image_url": raw.get("image_url"),
        "source": raw.get("source") or "Web",
        "url": raw.get("url"),
    }


def extract_meinprospekt_validity(soup: BeautifulSoup, today: date) -> dict:
    """Liest aus der oberen Prospekt-Übersicht die Gültigkeitszeiträume je Markt."""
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
    """Fallback falls meinprospekt.de Angebotsdaten als JSON im HTML-Script einbettet."""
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
                    try:
                        price_val = float(str(offers["price"]).replace(",", "."))
                    except ValueError:
                        pass
                elif node.get("price") is not None:
                    try:
                        price_val = float(str(node["price"]).replace(",", "."))
                    except ValueError:
                        pass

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
    """Liest die Angebotskarten inkl. Detailbildern unter 'Angebote diese Woche'."""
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

        store = stores[0]
        raw_cards.append((store, img_url, len(text), el, text))

    # Innersten (kürzesten) Block pro (Markt, Bild-URL) behalten
    best_per_key = {}
    for store, img_url, tlen, el, text in raw_cards:
        key = (store, img_url)
        if key not in best_per_key or tlen < best_per_key[key][0]:
            best_per_key[key] = (tlen, el, text)

    cards = []
    for (store, img_url), (_, el, text) in best_per_key.items():
        # Literpreis entfernen, damit er nicht als Dosenpreis gezählt wird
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


def analyze_image_with_gemini(image_url: str, store_hint: str, valid_from, valid_until):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "").strip()
    if not api_key or not model:
        return None

    try:
        img_headers = dict(HEADERS)
        img_headers["Referer"] = MEINPROSPEKT_URL
        img_resp = requests.get(image_url, headers=img_headers, timeout=20)
        img_resp.raise_for_status()
        raw_bytes = img_resp.content
        if len(raw_bytes) < 2000 or len(raw_bytes) > 10 * 1024 * 1024:
            print(f" -> Bild übersprungen (ungewöhnliche Größe: {len(raw_bytes)} Bytes)")
            return None

        mime = (img_resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not mime.startswith("image/"):
            mime = mimetypes.guess_type(image_url)[0] or "image/jpeg"

        b64 = base64.b64encode(raw_bytes).decode("utf-8")
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{
                "parts": [
                    {"text": VISION_PROMPT},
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
        items = json.loads(raw_json)
        if isinstance(items, dict):
            items = [items]
        if not items:
            return None

        item = items[0]
        item["store"] = store_hint or canonical_store(item.get("store"))
        item["valid_from"] = valid_from
        item["valid_until"] = valid_until or item.get("valid_until")
        item["image_url"] = image_url
        item["source"] = "MeinProspekt (Vision)"
        return item
    except Exception as e:
        print(f" -> Vision-Analyse fehlgeschlagen ({store_hint}): {e}")
        return None


def scrape_meinprospekt(today: date, vision_cache: dict):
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

        has_vision = bool(os.environ.get("GEMINI_API_KEY", "").strip() and os.environ.get("GEMINI_MODEL", "").strip())
        results = []
        for card in cards:
            img_url = card.get("image_url")
            store = card["store"]
            print(f" -> Karte: {store} | ab {card.get('teaser_price')} € | bis {card.get('valid_until')} | Bild={bool(img_url)}")

            if img_url and img_url in vision_cache:
                cached = dict(vision_cache[img_url])
                cached["valid_from"] = card.get("valid_from") or cached.get("valid_from")
                cached["valid_until"] = card.get("valid_until") or cached.get("valid_until")
                cached["url"] = card.get("url") or MEINPROSPEKT_URL
                cached["_priority"] = 4
                print(f"    (Vision-Ergebnis aus Cache wiederverwendet)")
                results.append(cached)
                continue

            if img_url and has_vision:
                vision_item = analyze_image_with_gemini(
                    img_url, store, card.get("valid_from"), card.get("valid_until")
                )
                if vision_item:
                    vision_item["url"] = card.get("url") or MEINPROSPEKT_URL
                    vision_item["_priority"] = 4
                    results.append(vision_item)
                    continue

            card["_priority"] = 2
            results.append(card)

        if not has_vision and cards:
            print("Hinweis: GEMINI_API_KEY / GEMINI_MODEL nicht gesetzt -> App zeigt Detailbilder direkt an.")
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
            # Nur Einträge mit gültigem Enddatum in Gegenwart/Zukunft behalten
            if not v_until or is_expired(v_until, today):
                continue
            src = d.get("source") or ""
            if src == "MeinProspekt (Vision)" and d.get("image_url"):
                vision_cache[d["image_url"]] = d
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

    # Noch gültige Screenshot-Einträge ergänzen (werden nach valid_until automatisch entfernt)
    for (store, v_until), s_deal in screenshot_cache.items():
        if is_expired(v_until, today):
            continue
        existing = by_store.get(store, [])
        if any(i.get("_priority", 1) >= 4 for i in existing):
            continue
        s_copy = dict(s_deal)
        s_copy["_priority"] = 3
        # Falls MeinProspekt ein aktuelles Detailbild für dieselbe Woche gefunden hat, mit verknüpfen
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
        best = items[0]
        fin = finalize_deal(best)
        if fin:
            final.append(fin)

    final.sort(key=lambda d: (d["best_price"], 1 if d["best_price_requires_app"] else 0, d["best_price_min_qty"]))
    return final


def run_self_test():
    today = date(2026, 12, 29)
    print("=== SELBSTTEST (Stand 29.12.2026) ===")
    for s in ("Mo. 28.12. - Sa. 2.1.2027", "Mo. 28.12. - So. 3.1.2027"):
        print(s, "->", parse_date_range(s, today=today))
    print("Abgelaufen (27.12.2026)?", is_expired("27.12.2026", today))
    print("Abgelaufen (02.01.2027)?", is_expired("02.01.2027", today))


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
            f"bis {d.get('valid_until') or '-'} | Quelle: {d['source']} | "
            f"Bild: {'ja' if d.get('image_url') else 'nein'}"
        )


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_self_test()
    else:
        fetch_deals()
