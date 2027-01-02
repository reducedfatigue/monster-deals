import base64
import hashlib
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

try:
    from zoneinfo import ZoneInfo
    BERLIN_TZ = ZoneInfo("Europe/Berlin")
except Exception:
    BERLIN_TZ = timezone(timedelta(hours=1))

MEINPROSPEKT_URL = "https://www.meinprospekt.de/angebote/monster-energy"

# Regionales PLZ-Raster über Deutschland (Stadt, PLZ, Breitengrad, Längengrad)
DE_PLZ_HUBS = [
    ("Hamburg", "20095", 53.5507515, 10.0017259),
    ("Kiel", "24103", 54.3233, 10.1228),
    ("Rostock", "18055", 54.0924, 12.0991),
    ("Bremen", "28195", 53.0793, 8.8017),
    ("Hannover", "30159", 52.3759, 9.7320),
    ("Berlin", "10178", 52.5200, 13.4050),
    ("Leipzig", "04109", 51.3397, 12.3731),
    ("Dresden", "01067", 51.0504, 13.7373),
    ("Essen", "45127", 51.4556, 7.0116),
    ("Köln", "50667", 50.9375, 6.9603),
    ("Frankfurt", "60311", 50.1109, 8.6821),
    ("Saarbrücken", "66111", 49.2402, 6.9969),
    ("Stuttgart", "70173", 48.7758, 9.1829),
    ("Nürnberg", "90402", 49.4521, 11.0767),
    ("München", "80331", 48.1351, 11.5820),
    ("Kempten", "87435", 47.7267, 10.3168),
]

WATCH_TERMS = ("budni", "scottie", "didi", "durstig")

FALLBACK_MODELS = [
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]

# Laufzeit- & Timeout-Steuerung
HUB_TIMEOUT_SEC = 12
HUB_PAUSE_SEC = 0.4
HUB_MAX_CONSECUTIVE_ERRORS = 3
VISION_TIMEOUT_SEC = 45
VISION_MAX_ATTEMPTS = 2
VISION_RETRY_WAIT_SEC = 4
VISION_MAX_CANDIDATES_PER_STORE = 3
VISION_TOTAL_BUDGET_SEC = 180
IMAGE_DOWNLOAD_TIMEOUT_SEC = 15
DETAIL_PAGE_TIMEOUT_SEC = 15
FALLBACK_TIMEOUT_SEC = 10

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
    "Accept": "image/png,image/jpeg,image/webp;q=0.8,*/*;q=0.5",
}

BAD_IMAGE_WORDS = (
    "logo", "icon", "placeholder", "pixel", "sprite", "favicon",
    "avatar", "badge", "blank", "spinner", "tracking", "analytics",
    "button", "arrow", "flag", "retailer",
)

BONIAL_FOLDER_RE = re.compile(r"content-media\.bonial\.biz/([0-9a-f\-]{16,})/", re.I)

STOP_HEADING_RE = re.compile(
    r"(?:ähnlich|weitere|andere|beliebt|passend|empfohl|kategorie|prospekte|häufig|faq|bewertung|info|marken|alternativ)",
    re.IGNORECASE,
)

INACTIVE_FALLBACK_RE = re.compile(
    r"\b(?:"
    r"kein\s+angebot(?:\s+verf[üu]gbar)?|"
    r"nicht\s+(?:im\s+angebot|verf[üu]gbar)|"
    r"aktuell\s+keine?\s+angebote?|"
    r"letzte\s+aktion|"
    r"vor\s+\d+\s+(?:tag|tagen|woche|wochen|monat|monaten)|"
    r"letzte\s+woche|"
    r"vor\s+kurzem|"
    r"abgelaufen|"
    r"beendet|"
    r"n[äa]chste\s+aktion|"
    r"keine\s+prognose|"
    r"bald\s+g[üu]ltig|"
    r"in\s+\d+\s+tagen?\s+g[üu]ltig|"
    r"preisverlauf|"
    r"preisalarm|"
    r"durchschnittspreis|"
    r"[üu]blicher\s+aktionspreis"
    r")\b",
    re.IGNORECASE,
)

# Spezifische Namen zuerst, mit Wortgrenzen gegen Teilwort-Treffer
STORE_PATTERNS = [
    (
        "Netto mit dem Scottie",
        re.compile(
            r"(?i:(?<![a-zäöüß])(?:netto\s*(?:\(\s*)?(?:(?:mit\s+(?:dem\s+)?)?scottie|mit\s+dem\s+hund|hunde[-\s]*netto|schwarz|aps|salling|dansk)(?:\s*\))?|hunde[-\s]*netto|netto[-\s]*scottie|netto[-\s]*schwarz|scottie[-\s]*netto)(?![a-zäöüß]))"
        ),
    ),
    (
        "Netto Marken-Discount",
        re.compile(
            r"(?i:(?<![a-zäöüß])(?:netto[-\s]+marken[-\s]*discount|netto\s*\(\s*rot\s*\)|netto[-\s]+md)(?![a-zäöüß]))"
        ),
    ),
    ("Aldi Nord", re.compile(r"(?i:(?<![a-zäöüß])aldi[-\s]+nord(?![a-zäöüß]))")),
    ("Aldi Süd", re.compile(r"(?i:(?<![a-zäöüß])aldi[-\s]+s[üu]d(?![a-zäöüß]))")),
    ("Budni", re.compile(r"(?i:(?<![a-zäöüß])(?:iwan\s+)?budni(?:kowsky)?(?![a-zäöüß]))")),
    ("Didi Durstig", re.compile(r"(?i:(?<![a-zäöüß])didi['’´`]?s?[-\s]*durstig(?![a-zäöüß]))")),
    ("Dursty", re.compile(r"(?i:(?<![a-zäöüß])dursty(?![a-zäöüß]))")),
    ("Getränke Hoffmann", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*hoffmann(?![a-zäöüß]))")),
    ("Getränke Ahlers", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*ahlers(?![a-zäöüß]))")),
    ("Getränke Essmann", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*essmann(?![a-zäöüß]))")),
    ("Getränke Quelle", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*quelle(?![a-zäöüß]))")),
    ("Getränke Star", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*star(?![a-zäöüß]))")),
    ("Getränke Göbel", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*g[öo]bel(?![a-zäöüß]))")),
    ("Getränke Pfeifer", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*pfeifer(?![a-zäöüß]))")),
    ("Getränkeland", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*land(?![a-zäöüß]))")),
    ("Getränkewelt", re.compile(r"(?i:(?<![a-zäöüß])getr[äa]nke[-\s]*welt(?![a-zäöüß]))")),
    ("Logo Getränke", re.compile(r"(?i:(?<![a-zäöüß])logo[-\s]*(?:getr[äa]nke(?:[-\s]*fachmarkt)?)(?![a-zäöüß]))")),
    ("Trink & Spare", re.compile(r"(?i:(?<![a-zäöüß])trink\s*(?:&|und)\s*spare(?![a-zäöüß]))")),
    ("Hol'ab!", re.compile(r"(?i:(?<![a-zäöüß])hol['’´]?\s*ab!?(?![a-zäöüß]))")),
    ("Trinkgut", re.compile(r"(?i:(?<![a-zäöüß])trinkgut(?![a-zäöüß]))")),
    ("Fristo", re.compile(r"(?i:(?<![a-zäöüß])fristo(?![a-zäöüß]))")),
    ("Sagasser", re.compile(r"(?i:(?<![a-zäöüß])sagasser(?![a-zäöüß]))")),
    ("Finkbeiner", re.compile(r"(?i:(?<![a-zäöüß])finkbeiner(?![a-zäöüß]))")),
    ("Orterer", re.compile(r"(?i:(?<![a-zäöüß])orterer(?![a-zäöüß]))")),
    ("GEFAKO", re.compile(r"(?i:(?<![a-zäöüß])gefako(?![a-zäöüß]))")),
    ("E-Center", re.compile(r"(?i:(?<![a-zäöüß])(?:e[-\s]*center|edeka[-\s]*center)(?![a-zäöüß]))")),
    ("Marktkauf", re.compile(r"(?i:(?<![a-zäöüß])marktkauf(?![a-zäöüß]))")),
    ("NP-Markt", re.compile(r"(?i:(?<![a-zäöüß])np[-\s]*(?:markt|discount)(?![a-zäöüß]))|(?<![a-zäöüß])NP(?![a-zäöüß0-9])")),
    ("diska", re.compile(r"(?i:(?<![a-zäöüß])diska(?![a-zäöüß]))")),
    ("nah & gut", re.compile(r"(?i:(?<![a-zäöüß])nah\s*(?:&|und)\s*gut(?![a-zäöüß]))")),
    ("Nahkauf", re.compile(r"(?i:(?<![a-zäöüß])nahkauf(?![a-zäöüß]))")),
    ("REWE", re.compile(r"(?i:(?<![a-zäöüß])rewe(?:\s*(?:center|city|markt|to\s*go|xl))?(?![a-zäöüß]))")),
    ("EDEKA", re.compile(r"(?i:(?<![a-zäöüß])edeka(?:\s*neukauf)?(?![a-zäöüß]))")),
    ("Lidl", re.compile(r"(?i:(?<![a-zäöüß])lidl(?![a-zäöüß]))")),
    ("Penny", re.compile(r"(?i:(?<![a-zäöüß])penny(?:[-\s]*markt)?(?![a-zäöüß]))")),
    ("Kaufland", re.compile(r"(?i:(?<![a-zäöüß])kaufland(?![a-zäöüß]))")),
    ("Globus", re.compile(r"(?i:(?<![a-zäöüß])globus(?![a-zäöüß]))(?!\s*baumarkt)")),
    ("Norma", re.compile(r"(?i:(?<![a-zäöüß])norma(?![a-zäöüß]))")),
    ("Tegut", re.compile(r"(?i:(?<![a-zäöüß])tegut(?![a-zäöüß]))")),
    ("V-Markt", re.compile(r"(?i:(?<![a-zäöüß])v[-\s]?markt(?![a-zäöüß]))")),
    ("Combi", re.compile(r"(?i:(?<![a-zäöüß])combi(?![a-zäöüß]))")),
    ("Famila", re.compile(r"(?i:(?<![a-zäöüß])famila(?:\s*(?:nordost|nordwest))?(?![a-zäöüß]))")),
    ("Markant", re.compile(r"(?i:(?<![a-zäöüß])markant(?![a-zäöüß]))")),
    ("Jibi", re.compile(r"(?i:(?<![a-zäöüß])jibi(?![a-zäöüß]))")),
    ("Inkoop", re.compile(r"(?i:(?<![a-zäöüß])inkoop(?![a-zäöüß]))")),
    ("Multi", re.compile(r"(?i:(?<![a-zäöüß])multi[-\s]*(?:markt|s[üu]d|nord)?(?![a-zäöüß]))(?=\s*(?:markt|s[üu]d|nord|prospekt|angebot|\d|$))")),
    ("Citti", re.compile(r"(?i:(?<![a-zäöüß])citti(?:[-\s]*markt)?(?![a-zäöüß]))")),
    ("Konsum", re.compile(r"(?i:(?<![a-zäöüß])konsum(?:\s*(?:leipzig|dresden|markt))?(?![a-zäöüß]))")),
    ("Feneberg", re.compile(r"(?i:(?<![a-zäöüß])feneberg(?![a-zäöüß]))")),
    ("Mix Markt", re.compile(r"(?i:(?<![a-zäöüß])mix[-\s]*markt(?![a-zäöüß]))")),
    ("CAP-Markt", re.compile(r"(?i:(?<![a-zäöüß])cap[-\s]*markt(?![a-zäöüß]))|(?<![a-zäöüß])CAP(?![a-zäöüß0-9])")),
    ("Tante Enso", re.compile(r"(?i:(?<![a-zäöüß])tante[-\s]*enso(?![a-zäöüß]))")),
    ("Simmel", re.compile(r"(?i:(?<![a-zäöüß])simmel(?![a-zäöüß]))")),
    ("Wasgau", re.compile(r"(?i:(?<![a-zäöüß])wasgau(?![a-zäöüß]))")),
    ("K+K", re.compile(r"(?i:(?<![a-zäöüß])(?:k\s*\+\s*k|klaas\s*(?:&|und)\s*kock)(?![a-zäöüß]))")),
    ("HIT", re.compile(r"(?i:(?<![a-zäöüß])hit[-\s]*(?:markt|supermarkt|verbraucher)(?![a-zäöüß]))|(?<![a-zäöüß])(?:HIT|Hit)(?![a-zäöüß])")),
    ("Rossmann", re.compile(r"(?i:(?<![a-zäöüß])rossmann(?![a-zäöüß]))")),
    ("Müller", re.compile(r"(?i:(?<![a-zäöüß])m[üu]ller(?![a-zäöüß]))(?!\s*(?:b[äa]ck|fleisch|metzg|milch))")),
    ("dm", re.compile(r"(?i:(?<![a-zäöüß])dm[-\s]+drogerie(?:\s+markt)?(?![a-zäöüß]))|(?<![a-zäöüß])dm(?![a-zäöüß0-9²³])")),
    ("Thomas Philipps", re.compile(r"(?i:(?<![a-zäöüß])thomas[-\s]*philipps(?![a-zäöüß]))")),
    ("Mäc-Geiz", re.compile(r"(?i:(?<![a-zäöüß])m[äa]c[-\s]*geiz(?![a-zäöüß]))")),
    ("Action", re.compile(r"(?i:(?<![a-zäöüß])action(?![a-zäöüß]))")),
    ("Jawoll", re.compile(r"(?i:(?<![a-zäöüß])jawoll(?![a-zäöüß]))")),
    ("Woolworth", re.compile(r"(?i:(?<![a-zäöüß])woolworth(?![a-zäöüß]))")),
    ("Zimmermann", re.compile(r"(?i:(?<![a-zäöüß])zimmermann(?![a-zäöüß]))")),
    ("Kodi", re.compile(r"(?i:(?<![a-zäöüß])kodi(?![a-zäöüß]))")),
    # Allgemeine Rückfall-Namen (werden bei spezifischem Treffer automatisch entfernt)
    ("Netto", re.compile(r"(?i:(?<![a-zäöüß])netto(?![a-zäöüß])(?!\s*(?:preis|betrag|gewicht|inhalt|menge|€|eur)))")),
    ("Aldi", re.compile(r"(?i:(?<![a-zäöüß])aldi(?![a-zäöüß]))")),
]

SPECIFIC_OVERRIDES = {
    "Netto Marken-Discount": {"Netto"},
    "Netto mit dem Scottie": {"Netto"},
    "Aldi Nord": {"Aldi"},
    "Aldi Süd": {"Aldi"},
    "E-Center": {"EDEKA"},
    "Marktkauf": {"EDEKA"},
    "NP-Markt": {"EDEKA"},
    "diska": {"EDEKA"},
    "nah & gut": {"EDEKA"},
    "Nahkauf": {"REWE"},
    "Budni": {"EDEKA"},
}

DATE_RANGE_RE = re.compile(
    r"(?:Mo\.?|Di\.?|Mi\.?|Do\.?|Fr\.?|Sa\.?|So\.?)?\s*"
    r"(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?"
    r"(?:\s*[-–—]\s*|\s+bis\s+)"
    r"(?:Mo\.?|Di\.?|Mi\.?|Do\.?|Fr\.?|Sa\.?|So\.?)?\s*"
    r"(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?",
    re.IGNORECASE,
)

SINGLE_START_DATE_RE = re.compile(
    r"\bab\s+(?:Mo\.?|Di\.?|Mi\.?|Do\.?|Fr\.?|Sa\.?|So\.?)?\s*(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?",
    re.IGNORECASE,
)

UPCOMING_HINT_RE = re.compile(
    r"\b(?:n[äa]chste\s+woche|ab\s+n[äa]chster|vorschau|kommende[rn]?|bald\s+g[üu]ltig|demn[äa]chst)\b",
    re.IGNORECASE,
)

MAX_DEAL_SPAN_DAYS = 90

SINGLE_DATE_RE = re.compile(
    r"\bbis\s+(?:Mo\.?|Di\.?|Mi\.?|Do\.?|Fr\.?|Sa\.?|So\.?)?\s*(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?",
    re.IGNORECASE,
)
FROM_PRICE_RE = re.compile(r"\bab\s*(\d+[.,]\d{2})\s*€?", re.IGNORECASE)
UVP_RE = re.compile(r"\b(?:uvp|statt|normalpreis|einzelpreis)\s*[:=\-]?\s*(\d+[.,]\d{2})\s*€?", re.IGNORECASE)

APP_NAME_PART = (
    r"(?:penny[\s\-]*|lidl[\s\-]*|netto[\s\-]*|edeka[\s\-]*|"
    r"rewe[\s\-]*|kaufland[\s\-]*|budni[\s\-]*|markt[\s\-]*)?"
    r"(?:app|plus|card|karte|bonus|genuss\+)"
)
APP_NAME_RE = re.compile(
    r"\b(penny[\s\-]*app|lidl[\s\-]*plus|kaufland[\s\-]*card|rewe[\s\-]*bonus|"
    r"netto[\s\-]*app|edeka[\s\-]*app|budni[\s\-]*app|genuss\+|markt[\s\-]*app)\b",
    re.IGNORECASE,
)
APP_KEYWORDS = re.compile(
    r"\b(?:app|lidl\s*plus|kaufland\s*card|rewe\s*bonus|genuss\+|"
    r"penny\s*app|netto\s*app|edeka\s*app|budni\s*app)\b",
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


def build_location_cookie(city: str, plz: str, lat: float, lon: float) -> str:
    payload = json.dumps(
        {
            "lat": str(lat),
            "lng": str(lon),
            "city": city,
            "zip": plz,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return quote(payload, safe="")


def build_vision_prompt(store_hint: str) -> str:
    hint_label = store_hint or "unbekannt"
    return f"""Analysiere dieses Bild eines deutschen Supermarkt-, Drogerie-, Sonderposten- oder Getränkemarkt-Angebots für Monster Energy (Hinweis: {hint_label}).
Gib ausschließlich ein gültiges JSON-Array mit genau 1 Objekt zurück (kein Markdown, keine Erklärungen).

ZUERST prüfen (Felder "is_monster_energy" und "is_flyer_with_prices"):
- Setze "is_monster_energy": false NUR DANN, wenn im Bild offensichtlich ein völlig anderes Produkt (z.B. Red Bull, Rockstar, Cola, Bier, Lebensmittel) und KEIN Monster Energy zu sehen ist. Sonst true.
- Setze "is_flyer_with_prices": true NUR DANN, wenn im Bild selbst tatsächlich aufgedruckte Verkaufspreise, Prospekttext, Rabatt-Badges oder App-Preisboxen sichtbar sind.
- Setze "is_flyer_with_prices": false, wenn das Bild nur ein freigestelltes Produktfoto / eine einzelne Dose (z.B. auf weißem oder neutralem Hintergrund) OHNE aufgedruckte Preisangaben ist.
- Wenn "is_monster_energy": false oder "is_flyer_with_prices": false ist, MÜSSEN alle Preisfelder (pfand, uvp, single_price, price_no_app, app_name, app_price, app_discount_pct, no_app_discount_pct) zwingend null sein und tiers muss [] sein. Niemals Preise raten oder aus dem Gedächtnis ergänzen!

Schema (nutze echte ausgelesene Werte oder null; niemals Platzhalter erfinden):
{{
  "is_monster_energy": true,
  "is_flyer_with_prices": false,
  "detected_store": null,
  "netto_variant": null,
  "store": "{hint_label}",
  "product": null,
  "volume_l": null,
  "pfand": null,
  "uvp": null,
  "single_price": null,
  "price_no_app": null,
  "app_name": null,
  "app_price": null,
  "app_discount_pct": null,
  "no_app_discount_pct": null,
  "tiers": [],
  "note": null,
  "valid_from": null,
  "valid_until": null
}}

Regeln zur Markterkennung:
- "detected_store": exakter Name der Handelskette laut Logo/Text im Bild (z.B. "Budni", "Didi Durstig", "Netto mit dem Scottie", "Netto Marken-Discount"), sonst null.
- "netto_variant": NUR bei Netto-Angeboten "scottie" (gelb-schwarzer Netto mit schwarzem Scottie-Hund / Netto ApS) oder "marken-discount" (rot-gelber Netto Marken-Discount), sonst null.

Regeln, wenn "is_monster_energy": true und "is_flyer_with_prices": true ist:
- Jedes Element in "tiers" hat die Schlüssel: min_qty (int), price (float), liter_price (float oder null), discount_pct (positiver int oder null), savings (float oder null).
- Hochgestellte Fußnotenziffern direkt nach Preisen weglassen (z.B. hochgestellte 2 oder 3 am Preis entfernen).
- Wenn "versch. Sorten" oder mehrere Dosen abgebildet sind, im Feld "product" entsprechend allgemein beschreiben (z.B. mit Hinweis "versch. Sorten").
- Achte genau auf App-Buttons / App-Boxen ("Nur mit App", Markt-App, Plus, Card, Bonus): Ein Preis in einer App-Box oder hinter "mit ... App" gehört zwingend in "app_price" (NICHT in "price_no_app") und der App-Name in "app_name".
- Der separate reguläre Angebotspreis ohne App (z.B. im Kreis daneben oder hinter "ohne App") gehört in "price_no_app" und "single_price" (mit zugehörigem Rabatt in "no_app_discount_pct"). "tiers" bleibt dann [].
- Gibt es eine Preisstaffelung ("ab X Dosen je ..."), trage alle Staffeln in "tiers" ein und den sichtbaren Einzelpreis in "single_price" und "price_no_app".
- Gibt es nur einen einzigen Angebotspreis ohne App-Hinweis und ohne Staffel, trage diesen in "price_no_app" und "single_price" ein.
- "valid_from" und "valid_until": NUR ausfüllen, wenn der Gültigkeitszeitraum tatsächlich im Bild abgedruckt ist (Format "TT.MM.JJJJ", fehlendes Jahr passend ergänzen); sonst zwingend null.
- Nicht sichtbare oder unlesbare Felder immer auf null setzen. Zahlen immer als JSON-Zahl mit Punkt ausgeben."""


def today_berlin() -> date:
    return datetime.now(BERLIN_TZ).date()


def strip_query(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def extract_bonial_folder_id(url: str):
    m = BONIAL_FOLDER_RE.search(url or "")
    return m.group(1).lower() if m else None


def extract_non_generic_image_filename(url: str):
    clean = strip_query(url or "")
    m = re.search(r"content-media\.bonial\.biz/[^/]+/([^/]+)$", clean, flags=re.I)
    if not m:
        return None
    fname = m.group(1).lower()
    stem = re.sub(r"\.(?:jpe?g|png|webp)$", "", fname)
    if stem in ("main", "thumb", "thumbnail", "preview", "offer", "image") or len(stem) < 12:
        return None
    return stem


def bonial_sibling_main_urls(url: str) -> list:
    if not url:
        return []
    clean = strip_query(url)
    m = re.match(r"^(https?://content-media\.bonial\.biz/[^/]+)/([^/]+)$", clean, flags=re.I)
    if not m:
        return []
    folder, fname = m.group(1), m.group(2).lower()
    if fname.startswith("main."):
        return []
    return [f"{folder}/main.jpg", f"{folder}/main.png"]


def is_bad_image_url(url: str) -> bool:
    if not url:
        return True
    low = url.lower()
    if not low.startswith(("http://", "https://")):
        return True
    path_low = strip_query(low)
    if path_low.endswith((".svg", ".gif")):
        return True
    return any(b in path_low for b in BAD_IMAGE_WORDS)


def is_foreign_image(url: str, other_folder_ids: set, other_img_bases: set) -> bool:
    if not url:
        return True
    base = strip_query(url)
    if base in other_img_bases:
        return True
    fid = extract_bonial_folder_id(url)
    if fid and fid in other_folder_ids:
        return True
    return False


def strip_liter_prices(text: str) -> str:
    t = re.sub(r"\(\s*\d*\s*l(?:iter)?\s*[:=]?\s*\d+[.,]\d{2}\s*(?:€|eur)?\s*\)", " ", text, flags=re.I)
    t = re.sub(r"\(\s*\d+[.,]\d{2}\s*(?:€|eur)?\s*/\s*\d*\s*l(?:iter)?\s*\)", " ", t, flags=re.I)
    t = re.sub(r"\b\d+[.,]\d{2}\s*(?:€|eur)?\s*(?:je|pro|/)\s*\d*\s*l(?:iter)?\b", " ", t, flags=re.I)
    t = re.sub(r"\b1\s*l(?:iter)?\s*[:=]\s*\d+[.,]\d{2}\s*(?:€|eur)?", " ", t, flags=re.I)
    return t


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
    t = (text or "").replace("\xa0", " ").replace("\u202f", " ").replace("−", "-")
    t = re.sub(r"(\d+[.,]\d{2})[¹²³⁴⁵⁶⁷⁸⁹⁰\*]+", r"\1", t)
    return " ".join(t.split())


def extract_retailer_slug_text(href: str) -> str:
    if not href:
        return ""
    path = urlsplit(href).path.lower()
    parts = [p for p in path.split("/") if p]
    generic = {
        "angebote", "angebot", "prospekte", "prospekt", "filialen",
        "filiale", "haendler", "markt", "maerkte", "supermarkt",
        "discounter", "drogerie", "getraenkemarkt", "monster",
        "energy", "drink", "monster-energy", "deals", "detail",
        "suche", "anzeigen", "aktuelle", "woche",
    }
    kept = []
    for p in parts:
        if re.fullmatch(r"[\da-f\-]{20,}", p) or re.fullmatch(r"\d+", p):
            continue
        if p in generic:
            continue
        cleaned = re.sub(r"[-_]+", " ", p).strip()
        if cleaned:
            kept.append(cleaned)
    return " ".join(kept[:2])


def matched_stores(text: str) -> list:
    if not text:
        return []
    working = text
    found = []
    for canon, pattern in STORE_PATTERNS:
        hits = list(pattern.finditer(working))
        if not hits:
            continue
        if canon not in found:
            found.append(canon)
        chars = list(working)
        for m in hits:
            for i in range(m.start(), m.end()):
                chars[i] = " "
        working = "".join(chars)

    if len(found) > 1:
        drop = set()
        for s in found:
            drop |= SPECIFIC_OVERRIDES.get(s, set())
        filtered = [s for s in found if s not in drop]
        if filtered:
            found = filtered

    return found


def canonical_store(text: str):
    ms = matched_stores(text)
    return ms[0] if ms else None


def guess_unknown_store_name(img_alt: str, href: str):
    stop = {
        "monster", "energy", "drink", "zero", "ultra", "angebot", "angebote",
        "prospekt", "prospekte", "woche", "dose", "dosen", "versch", "sorten",
        "bild", "vorschau", "detailbild", "flyer", "logo", "preis", "supermarkt",
    }
    for source in (img_alt or "", extract_retailer_slug_text(href)):
        cleaned = normalize_text(re.sub(r"\b\d+[.,]\d{2}\b|€|\b0[.,]5\s*l\b", " ", source))
        if not cleaned:
            continue
        words = [w for w in re.split(r"[\s,|/–—]+", cleaned) if w]
        kept = [w for w in words if w.lower().strip(".,:;-()") not in stop and len(w) >= 2]
        if kept and len(" ".join(kept[:3])) <= 36:
            guess = " ".join(kept[:3]).strip(" .,-:;")
            if guess and not guess.isdigit():
                return guess
    return None


def resolve_vision_store(store_hint: str, item: dict) -> str:
    netto_variant = (clean_str(item.get("netto_variant")) or "").lower()
    detected_raw = clean_str(item.get("detected_store")) or clean_str(item.get("store"))

    if store_hint in ("Netto", "Netto Marken-Discount", "Netto mit dem Scottie"):
        if "scottie" in netto_variant or "hund" in netto_variant or "schwarz" in netto_variant:
            return "Netto mit dem Scottie"
        if "marken" in netto_variant or "rot" in netto_variant:
            return "Netto Marken-Discount"
        if detected_raw:
            det = canonical_store(detected_raw)
            if det in ("Netto mit dem Scottie", "Netto Marken-Discount"):
                return det
        return store_hint

    if not store_hint or store_hint == "Unbekannter Markt":
        if detected_raw:
            det = canonical_store(detected_raw)
            return det or detected_raw[:60]
        return store_hint or "Unbekannter Markt"

    return store_hint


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


def parse_single_date(text: str, today: date = None):
    today = today or today_berlin()
    m = SINGLE_DATE_RE.search(text or "")
    if not m:
        return None
    d, mo, y_s = int(m.group(1)), int(m.group(2)), m.group(3)
    if y_s:
        y = int(y_s)
        year = y + 2000 if y < 100 else y
    else:
        try:
            cand = date(today.year, mo, d)
            year = today.year + 1 if (today - cand).days > 180 else today.year
        except ValueError:
            return None
    try:
        return date(year, mo, d).strftime("%d.%m.%Y")
    except ValueError:
        return None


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


def parse_single_start_date(text: str, today: date = None):
    today = today or today_berlin()
    m = SINGLE_START_DATE_RE.search(text or "")
    if not m:
        return None
    d, mo, y_s = int(m.group(1)), int(m.group(2)), m.group(3)
    if y_s:
        y = int(y_s)
        year = y + 2000 if y < 100 else y
    else:
        try:
            cand = date(today.year, mo, d)
            year = today.year + 1 if (today - cand).days > 180 else today.year
        except ValueError:
            return None
    try:
        return date(year, mo, d).strftime("%d.%m.%Y")
    except ValueError:
        return None


def parse_any_date_to_berlin(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        if not (1e9 <= ts <= 2.5e9):
            return None
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(BERLIN_TZ).date()
        except Exception:
            return None
    s = str(value).strip()
    if not s or s.lower() == "null":
        return None
    if re.fullmatch(r"\d{10,13}", s):
        return parse_any_date_to_berlin(int(s))
    d_de = parse_date_de(s)
    if d_de is not None and 2024 <= d_de.year <= 2032:
        return d_de
    iso = re.sub(r"Z$", "+00:00", s)
    iso = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso)
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone(BERLIN_TZ)
        d_res = dt.date()
        return d_res if 2024 <= d_res.year <= 2032 else None
    except ValueError:
        return None


def normalize_date_str(value, today: date = None):
    today = today or today_berlin()
    d = parse_any_date_to_berlin(value)
    if d is not None:
        return d.strftime("%d.%m.%Y")
    s = clean_str(value)
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.?", s)
    if m:
        day, mo = int(m.group(1)), int(m.group(2))
        try:
            cand = date(today.year, mo, day)
            year = today.year + 1 if (today - cand).days > 180 else today.year
            return date(year, mo, day).strftime("%d.%m.%Y")
        except ValueError:
            return None
    return None


def is_sane_date_span(d_from: date, d_until: date) -> bool:
    if d_from and d_until:
        return d_from <= d_until and (d_until - d_from).days <= MAX_DEAL_SPAN_DAYS
    return True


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
    base_url = strip_query(image_url)
    urls_to_try = [base_url, image_url] if base_url and base_url != image_url else [image_url]

    best = None
    for candidate_url in urls_to_try:
        try:
            resp = requests.get(candidate_url, headers=IMAGE_HEADERS, timeout=IMAGE_DOWNLOAD_TIMEOUT_SEC)
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            size = len(resp.content)
            label = "ohne Query" if candidate_url == base_url and base_url != image_url else "Original"
            print(f"      Bild-Abruf ({label}): HTTP {resp.status_code} | {ctype or '-'} | {size} Bytes")
            if resp.status_code != 200 or not (2000 <= size <= 10 * 1024 * 1024):
                continue
            mime = detect_image_mime(resp.content, ctype)
            if not mime:
                continue
            if best is None or size > best[2]:
                best = (resp.content, mime, size, candidate_url)
            if candidate_url == base_url and base_url != image_url and size >= 12000:
                break
        except Exception as e:
            print(f"      Bild-Fehler ({candidate_url}): {e}")

    if best is None:
        return None
    raw_bytes, mime, size, chosen_url = best
    print(f"      -> Geladen: {size} Bytes | {mime} | {chosen_url}")
    return raw_bytes, mime, chosen_url


def pick_best_image_from_tag(tag, base_url: str):
    if not tag:
        return None
    candidates = []

    tags_to_check = [tag]
    parent = getattr(tag, "parent", None)
    if parent is not None and getattr(parent, "name", None) == "picture":
        tags_to_check.extend(parent.find_all("source"))

    for t in tags_to_check:
        for attr in ("data-srcset", "srcset"):
            raw = (t.get(attr) or "").strip()
            if not raw:
                continue
            pairs = re.findall(r"(\S+)\s+(\d+w|[\d.]+x)(?=\s*,|\s*$)", raw, flags=re.I)
            if pairs:
                for url_tok, desc in pairs:
                    url_tok = url_tok.strip(",")
                    if not url_tok or url_tok.startswith("data:"):
                        continue
                    d_low = desc.lower()
                    score = int(d_low[:-1]) if d_low.endswith("w") else int(float(d_low[:-1]) * 400)
                    candidates.append((score, url_tok))
            else:
                url_tok = raw.strip().split()[0].strip(",")
                if url_tok and not url_tok.startswith("data:"):
                    candidates.append((450, url_tok))

        for attr in ("data-src", "data-lazy-src", "data-original", "src"):
            val = (t.get(attr) or "").strip()
            if val and not val.startswith("data:"):
                score = 400 if attr == "src" else 500
                candidates.append((score, val))

    if not candidates:
        return None

    normalized = []
    for score, raw_url in candidates:
        full_url = urljoin(base_url, raw_url)
        if is_bad_image_url(full_url):
            continue
        normalized.append((score, full_url))

    if not normalized:
        return None
    normalized.sort(key=lambda x: x[0], reverse=True)
    return normalized[0][1]


def collect_images_from_json_node(node, base_url: str, other_folder_ids: set, other_img_bases: set, path="", out=None):
    if out is None:
        out = []
    if isinstance(node, dict):
        for k, v in node.items():
            sub_path = f"{path}.{k}" if path else str(k)
            if isinstance(v, str):
                s = v.strip()
                if s.startswith("//"):
                    s = "https:" + s
                if s.startswith(("http://", "https://", "/")):
                    low_s = s.lower()
                    low_k = str(k).lower()
                    looks_img = (
                        "content-media.bonial.biz" in low_s
                        or bool(re.search(r"\.(?:jpe?g|png|webp)(?:\?|$)", low_s))
                        or any(w in low_k for w in ("image", "img", "photo", "media", "crop", "cutout"))
                    )
                    if looks_img:
                        full = urljoin(base_url, s)
                        if not is_bad_image_url(full) and not is_foreign_image(full, other_folder_ids, other_img_bases):
                            out.append((sub_path, full))
            elif isinstance(v, (dict, list)):
                collect_images_from_json_node(v, base_url, other_folder_ids, other_img_bases, sub_path, out)
    elif isinstance(node, list):
        for idx, item in enumerate(node[:25]):
            collect_images_from_json_node(item, base_url, other_folder_ids, other_img_bases, f"{path}[{idx}]", out)
    return out


def collect_text_hints_from_json(node, out=None):
    if out is None:
        out = []
    if len(out) >= 12:
        return out
    hint_keys = ("desc", "price", "info", "condition", "subtitle", "note", "legal", "title", "name")
    hint_words = ("app", "pfand", "uvp", "einzelpreis", "ab ", "dosen", "ohne", "mit ", "sorten", "€")
    if isinstance(node, dict):
        for k, v in node.items():
            if len(out) >= 12:
                break
            if isinstance(v, str) and any(hk in str(k).lower() for hk in hint_keys):
                txt = normalize_text(v)
                if 3 <= len(txt) <= 200 and any(w in txt.lower() for w in hint_words):
                    entry = f"{k}: {txt}"
                    if entry not in out:
                        out.append(entry)
            elif isinstance(v, (dict, list)):
                collect_text_hints_from_json(v, out)
    elif isinstance(node, list):
        for item in node[:15]:
            collect_text_hints_from_json(item, out)
    return out


def is_single_offer_node(node: dict, blob: str, folder_id: str, other_folder_ids: set, store: str) -> bool:
    if len(blob) > 8000:
        return False
    blob_low = blob.lower()

    found_folders = {m.lower() for m in BONIAL_FOLDER_RE.findall(blob)}
    if other_folder_ids & found_folders:
        return False
    if len(found_folders) > 2:
        return False

    if folder_id:
        if folder_id not in blob_low:
            return False
    else:
        store_token = (store or "").lower().split()[0]
        if not store_token or store_token == "unbekannter":
            return False
        if not (store_token in blob_low and "monster" in blob_low and "content-media.bonial.biz" in blob_low):
            return False

    for k, v in node.items():
        if isinstance(v, list) and len(v) > 1 and str(k).lower() not in ("images", "image", "media", "assets"):
            child_folders = set()
            for item in v:
                if isinstance(item, dict):
                    item_blob = json.dumps(item, ensure_ascii=False)
                    child_folders |= {m.lower() for m in BONIAL_FOLDER_RE.findall(item_blob)}
            if len(child_folders) >= 2:
                return False

    return True


def parse_next_data_dict(soup: BeautifulSoup, tag_prefix: str):
    if soup is None:
        return None
    script = soup.find("script", id="__NEXT_DATA__")
    if not script:
        return None
    raw = script.string or script.get_text()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception as e:
        print(f"    __NEXT_DATA__ JSON-Fehler ({tag_prefix}): {e}")
        return None


def extract_active_location(data):
    if data is None:
        return None
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        loc = node.get("location")
        if isinstance(loc, dict) and loc.get("zip") and loc.get("city") and loc.get("lat") is not None and loc.get("lng") is not None:
            return loc
        for v in node.values():
            if isinstance(v, (dict, list)):
                stack.append(v)
    return None


def extract_from_next_data(data, base_url: str, folder_id: str, store: str, other_folder_ids: set, other_img_bases: set, tag_prefix: str):
    if data is None:
        return [], []

    matched_nodes = []
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue

        try:
            blob = json.dumps(node, ensure_ascii=False)
        except Exception:
            continue

        if is_single_offer_node(node, blob, folder_id, other_folder_ids, store):
            imgs = collect_images_from_json_node(node, base_url, other_folder_ids, other_img_bases)
            if imgs:
                key_bonus = 0 if len(node) >= 3 else 1
                matched_nodes.append((key_bonus, len(blob), node, imgs))

        for v in node.values():
            if isinstance(v, (dict, list)):
                stack.append(v)

    matched_nodes.sort(key=lambda x: (x[0], x[1]))
    found_imgs = []
    text_hints = []
    for _, _, node, imgs in matched_nodes[:2]:
        for kpath, url in imgs:
            found_imgs.append((f"{tag_prefix}:{kpath}", url))
        for h in collect_text_hints_from_json(node):
            if h not in text_hints and len(text_hints) < 10:
                text_hints.append(h)

    return found_imgs, text_hints


SKIP_DATE_KEY_RE = re.compile(r"(publish|creat|updat|modif|fetch|crawl|last_?seen|scrap|index)", re.I)

OFFER_DATE_DICT_KEYS = (
    ("validityDates", ("from", "to")),
    ("validityDates", ("validFrom", "validUntil")),
    ("validityDates", ("startDate", "endDate")),
    ("validity", ("from", "to")),
    ("validity", ("validFrom", "validUntil")),
    ("validity", ("start", "end")),
    ("validity", ("startDate", "endDate")),
    ("offerValidity", ("from", "to")),
    ("period", ("from", "to")),
    ("period", ("start", "end")),
)

OFFER_DATE_PAIR_KEYS = (
    ("validFrom", "validUntil"),
    ("validFrom", "validTo"),
    ("validityFrom", "validityTo"),
    ("validity_from", "validity_to"),
    ("valid_from", "valid_until"),
    ("validFromDate", "validUntilDate"),
    ("startDate", "endDate"),
    ("dateFrom", "dateTo"),
    ("startsAt", "endsAt"),
)


def extract_dates_from_dict(node: dict, depth: int = 0):
    if not isinstance(node, dict) or depth > 2:
        return None, None, None
    key_map = {str(k).lower(): k for k in node.keys()}

    # 1. Verschachtelte Gültigkeits-Objekte (z.B. validityDates: {from, to})
    for container_key, (fk, tk) in OFFER_DATE_DICT_KEYS:
        real_ck = key_map.get(container_key.lower())
        if not real_ck:
            continue
        sub = node.get(real_ck)
        if not isinstance(sub, dict):
            continue
        sub_map = {str(k).lower(): k for k in sub.keys()}
        d_from = parse_any_date_to_berlin(sub.get(sub_map.get(fk.lower())))
        d_until = parse_any_date_to_berlin(sub.get(sub_map.get(tk.lower())))
        if (d_from or d_until) and is_sane_date_span(d_from, d_until):
            return (
                d_from.strftime("%d.%m.%Y") if d_from else None,
                d_until.strftime("%d.%m.%Y") if d_until else None,
                real_ck,
            )

    # 2. Direkte Von/Bis-Schlüssel auf diesem Knoten
    for fk, tk in OFFER_DATE_PAIR_KEYS:
        rk_f = key_map.get(fk.lower())
        rk_t = key_map.get(tk.lower())
        if not rk_f and not rk_t:
            continue
        if (rk_f and SKIP_DATE_KEY_RE.search(rk_f)) or (rk_t and SKIP_DATE_KEY_RE.search(rk_t)):
            continue
        d_from = parse_any_date_to_berlin(node.get(rk_f)) if rk_f else None
        d_until = parse_any_date_to_berlin(node.get(rk_t)) if rk_t else None
        if (d_from or d_until) and is_sane_date_span(d_from, d_until):
            lbl = f"{rk_f or '-'}..{rk_t or '-'}"
            return (
                d_from.strftime("%d.%m.%Y") if d_from else None,
                d_until.strftime("%d.%m.%Y") if d_until else None,
                lbl,
            )

    # 3. Zugehöriges Unterobjekt (z.B. brochure / offer / deal) ohne fremde Felder
    for nested_name in ("validity", "offer", "deal", "brochure", "leaflet"):
        real_nk = key_map.get(nested_name)
        if real_nk and isinstance(node.get(real_nk), dict):
            nf, nu, nlbl = extract_dates_from_dict(node[real_nk], depth + 1)
            if nu or nf:
                return nf, nu, f"{real_nk}.{nlbl}"

    return None, None, None


def extract_offer_dates_from_next_data(data, folder_id: str, store: str, other_folder_ids: set):
    if data is None or (not folder_id and (not store or store == "Unbekannter Markt")):
        return None, None, None

    candidates = []
    stack = [(data, [])]
    while stack:
        node, parents = stack.pop()
        if isinstance(node, list):
            for item in node:
                stack.append((item, parents))
            continue
        if not isinstance(node, dict):
            continue

        try:
            blob = json.dumps(node, ensure_ascii=False)
        except Exception:
            continue

        if len(blob) <= 18000:
            blob_low = blob.lower()
            found_folders = {m.lower() for m in BONIAL_FOLDER_RE.findall(blob)}
            has_foreign = bool(other_folder_ids & found_folders)
            if not has_foreign and len(found_folders) <= 2:
                matches_offer = False
                if folder_id:
                    matches_offer = folder_id in blob_low
                else:
                    store_token = store.lower().split()[0]
                    matches_offer = (
                        len(store_token) >= 3
                        and store_token in blob_low
                        and "monster" in blob_low
                        and "content-media.bonial.biz" in blob_low
                    )
                if matches_offer:
                    vf, vu, lbl = extract_dates_from_dict(node)
                    if vu or vf:
                        # Nur gültige Einzelangebots-/Prospektknoten bevorzugen
                        valid_bonus = 0 if (lbl and "valid" in lbl.lower()) else 1
                        both_bonus = 0 if (vf and vu) else 1
                        candidates.append((both_bonus, valid_bonus, len(blob), vf, vu, lbl))
                    elif parents:
                        # Direkt übergeordneten Knoten prüfen, sofern er keine fremden Ordner enthält
                        p_node = parents[-1]
                        if isinstance(p_node, dict):
                            try:
                                p_blob = json.dumps(p_node, ensure_ascii=False)
                            except Exception:
                                p_blob = ""
                            if 0 < len(p_blob) <= 18000:
                                p_folders = {m.lower() for m in BONIAL_FOLDER_RE.findall(p_blob)}
                                if not (other_folder_ids & p_folders) and len(p_folders) <= 2:
                                    pvf, pvu, plbl = extract_dates_from_dict(p_node)
                                    if pvu or pvf:
                                        valid_bonus = 0 if (plbl and "valid" in plbl.lower()) else 1
                                        both_bonus = 0 if (pvf and pvu) else 1
                                        candidates.append((both_bonus, valid_bonus, len(p_blob), pvf, pvu, f"parent.{plbl}"))

        next_parents = parents[-1:] + [node]
        for v in node.values():
            if isinstance(v, (dict, list)):
                stack.append((v, next_parents))

    if not candidates:
        return None, None, None
    candidates.sort(key=lambda x: (x[0], x[1], x[2]))
    _, _, _, vf, vu, lbl = candidates[0]
    return vf, vu, lbl


def inspect_offer_detail_page(offer_url: str, folder_id: str, store: str, other_folder_ids: set, other_img_bases: set):
    if not offer_url:
        return [], []
    parsed = urlsplit(offer_url)
    if "meinprospekt.de" not in parsed.netloc.lower():
        return [], []
    if strip_query(offer_url) == strip_query(MEINPROSPEKT_URL):
        return [], []

    try:
        print(f"    Prüfe Detailseite: {offer_url}")
        resp = requests.get(offer_url, headers=HEADERS, timeout=DETAIL_PAGE_TIMEOUT_SEC, allow_redirects=True)
        print(f"    Detailseite HTTP {resp.status_code} | {len(resp.content)} Bytes")
        if resp.status_code != 200:
            return [], []

        soup = BeautifulSoup(decode_html(resp), "html.parser")
        imgs = []

        for meta_prop in ("og:image", "twitter:image"):
            tag = soup.find("meta", attrs={"property": meta_prop}) or soup.find("meta", attrs={"name": meta_prop})
            if tag and tag.get("content"):
                full = urljoin(resp.url, tag["content"].strip())
                if not is_bad_image_url(full) and not is_foreign_image(full, other_folder_ids, other_img_bases):
                    imgs.append((f"detail-{meta_prop}", full))

        if folder_id:
            for img_tag in soup.find_all("img"):
                best = pick_best_image_from_tag(img_tag, resp.url)
                if not best or is_bad_image_url(best):
                    continue
                if extract_bonial_folder_id(best) == folder_id:
                    imgs.append(("detail-img", best))

        detail_data = parse_next_data_dict(soup, "detail-json")
        json_imgs, hints = extract_from_next_data(
            detail_data, resp.url, folder_id, store, other_folder_ids, other_img_bases, "detail-json"
        )
        imgs.extend(json_imgs)

        for tag in soup.select("p, span, li, div"):
            txt = normalize_text(tag.get_text(" ", strip=True))
            if 12 <= len(txt) <= 180 and any(k in txt.lower() for k in ("app", "pfand", "uvp", "einzelpreis", "ab 2", "ab 4", "ab 6")):
                if txt not in hints and len(hints) < 10:
                    hints.append(f"html: {txt}")

        return imgs, hints
    except Exception as e:
        print(f"    Detailseite fehlgeschlagen: {e}")
        return [], []


def score_image_candidate(url: str, label: str, folder_id: str) -> int:
    clean = strip_query(url).lower()
    lbl = (label or "").lower()
    score = 0

    if re.search(r"/main\.(?:jpg|jpeg|png|webp)$", clean):
        score += 120
    if any(w in lbl for w in ("dealimage", "offerimage", "flyerimage", "mainimage", "cutout", "clipping")):
        score += 80
    if "og:image" in lbl or "twitter:image" in lbl:
        score += 60
    if "bonial-main" in lbl:
        score += 20
    if "detail-img" in lbl or "detail-json" in lbl or "list-json" in lbl:
        score += 45
    if "card-img" in lbl:
        score += 25

    if folder_id and extract_bonial_folder_id(url) == folder_id:
        score += 30

    if any(w in lbl or w in clean for w in ("productimage", "product_image", "packshot", "stock")):
        score -= 40
    if any(w in lbl or w in clean for w in ("brochure", "cover", "retailer", "logo")):
        score -= 60

    return score


def build_image_candidates(card: dict, listing_next_data, other_folder_ids: set, other_img_bases: set) -> list:
    card_url = card.get("image_url")
    store = card["store"]
    folder_id = extract_bonial_folder_id(card_url)

    raw_list = []
    if card_url:
        for sib in bonial_sibling_main_urls(card_url):
            raw_list.append(("bonial-main", sib))
        raw_list.append(("card-img", card_url))

    if listing_next_data is not None:
        l_imgs, l_hints = extract_from_next_data(
            listing_next_data, MEINPROSPEKT_URL, folder_id, store, other_folder_ids, other_img_bases, "list-json"
        )
        raw_list.extend(l_imgs)
        if l_hints:
            print(f"    JSON-Hinweise ({store}): {' | '.join(l_hints[:4])}")

    d_imgs, d_hints = inspect_offer_detail_page(card.get("url"), folder_id, store, other_folder_ids, other_img_bases)
    raw_list.extend(d_imgs)
    if d_hints:
        print(f"    Detail-Hinweise ({store}): {' | '.join(d_hints[:4])}")

    extra_sibs = []
    for _, u in raw_list:
        if not is_foreign_image(u, other_folder_ids, other_img_bases):
            for sib in bonial_sibling_main_urls(u):
                extra_sibs.append(("bonial-main-json", sib))
    raw_list.extend(extra_sibs)

    best_per_base = {}
    for label, url in raw_list:
        if is_bad_image_url(url) or is_foreign_image(url, other_folder_ids, other_img_bases):
            continue
        base = strip_query(url)
        sc = score_image_candidate(url, label, folder_id)
        if base not in best_per_base or sc > best_per_base[base][0]:
            best_per_base[base] = (sc, url, label)

    ordered = sorted(best_per_base.values(), key=lambda x: x[0], reverse=True)
    print(f"    Bild-Kandidaten ({store}): {len(ordered)} gefunden (fremde Ordner gesperrt: {len(other_folder_ids)})")
    for sc, u, lbl in ordered[:6]:
        print(f"      [{sc:>3}] {lbl}: {u}")
    return ordered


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

    result = {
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
        "card_image_url": clean_str(raw.get("card_image_url")),
        "is_monster_energy": raw.get("is_monster_energy"),
        "is_flyer_with_prices": bool(raw["is_flyer_with_prices"]) if raw.get("is_flyer_with_prices") is not None else None,
        "vision_model": clean_str(raw.get("vision_model")),
        "source": clean_str(raw.get("source")) or "Web",
        "url": clean_str(raw.get("url")),
    }
    sha = clean_str(raw.get("image_sha256"))
    if sha and re.fullmatch(r"[0-9a-f]{64}", sha):
        result["image_sha256"] = sha
    return result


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


def collect_element_store_text(el, img_tag, base_url: str) -> tuple:
    text = normalize_text(el.get_text(" ", strip=True))
    alt = normalize_text(img_tag.get("alt") or "") if img_tag else ""
    title = normalize_text(img_tag.get("title") or "") if img_tag else ""
    aria = normalize_text(el.get("aria-label") or "")
    link_tag = el if el.name == "a" and el.get("href") else el.find("a", href=True)
    href = urljoin(base_url, link_tag["href"]) if link_tag and link_tag.get("href") else ""
    slug_text = extract_retailer_slug_text(href)
    combined = " | ".join(part for part in (text, alt, title, aria, slug_text) if part)
    return text, alt, title, href, combined


def extract_meinprospekt_validity(soup: BeautifulSoup, base_url: str, today: date) -> dict:
    """Liest Prospekt-Zeiträume je Händler aus dem HTML und bevorzugt AKTIV gültige
    Zeiträume (v_from <= heute <= v_until) strikt vor kommenden Vorschau-Prospekten."""
    best = {}
    for el in soup.select("a, article, li, div"):
        text = normalize_text(el.get_text(" ", strip=True))
        if not (12 <= len(text) <= 280):
            continue
        img = el.find("img")
        _, _, _, _, combined = collect_element_store_text(el, img, base_url)
        stores = matched_stores(combined)
        if len(stores) != 1:
            continue
        store = stores[0]

        found_ranges = []
        for m in DATE_RANGE_RE.finditer(text):
            vf, vu = parse_date_range(m.group(0), today=today)
            if vu and not is_expired(vu, today):
                found_ranges.append((vf, vu))
        if not found_ranges:
            vu_single = parse_single_date(text, today=today)
            if vu_single and not is_expired(vu_single, today):
                found_ranges.append((None, vu_single))
        if not found_ranges:
            continue

        prev_h = el.find_previous(["h2", "h3", "h4"])
        prev_htxt = normalize_text(prev_h.get_text(" ", strip=True)) if prev_h else ""
        has_upcoming_word = bool(UPCOMING_HINT_RE.search(text) or UPCOMING_HINT_RE.search(prev_htxt))

        for vf, vu in found_ranges:
            df = parse_date_de(vf)
            du = parse_date_de(vu)
            if not du or not is_sane_date_span(df, du):
                continue
            is_active = (du >= today) and (df is None or df <= today) and not (df is None and has_upcoming_word)
            rank_key = (
                0 if is_active else 1,            # 0 = aktuell gültig schlägt 1 = kommend!
                0 if df is not None else 1,       # kompletter Zeitraum schlägt reines Enddatum
                1 if has_upcoming_word else 0,    # kein "Vorschau/nächste Woche"-Hinweis bevorzugt
                len(text),                        # engstes DOM-Element als Tie-Breaker
            )
            tag = "page-active" if is_active else "page-upcoming"
            prev = best.get(store)
            if prev is None or rank_key < prev[0]:
                best[store] = (rank_key, vf, vu, tag)

    return {s: (v[1], v[2], v[3]) for s, v in best.items()}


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

            node_title = str(node.get("name") or node.get("title") or "")
            if "monster" in node_title.lower():
                blob = json.dumps(
                    {k: node.get(k) for k in ("name", "title", "description", "seller", "brand", "publisher", "retailer", "url") if k in node},
                    ensure_ascii=False,
                )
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
                    nv_from, nv_until, n_dlbl = extract_dates_from_dict(node)
                    if nv_until or nv_from:
                        v_from, v_until = nv_from, nv_until
                        date_src = f"json-ld:{n_dlbl}"
                        date_rank = 4
                    else:
                        v_entry = validity_map.get(store)
                        if v_entry:
                            v_from, v_until, date_src = v_entry[0], v_entry[1], v_entry[2]
                            date_rank = 2 if date_src == "page-active" else 1
                        else:
                            v_from, v_until, date_src, date_rank = None, None, "none", 0
                    node_url = node.get("url")
                    offer_url = urljoin(base_url, node_url) if isinstance(node_url, str) and node_url else base_url
                    found.append({
                        "store": store,
                        "store_known": True,
                        "product": node_title[:100] or "Monster Energy 0,5 l",
                        "teaser_price": price_val,
                        "price_is_from": True,
                        "valid_from": v_from,
                        "valid_until": v_until,
                        "_date_source": date_src,
                        "_date_rank": date_rank,
                        "image_url": img_url,
                        "url": offer_url,
                        "source": "MeinProspekt (JSON)",
                    })

            for v in node.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)

    return found


def extract_meinprospekt_cards(soup: BeautifulSoup, base_url: str, validity_map: dict, verbose: bool = False, listing_next_data=None, today: date = None) -> list:
    today = today or today_berlin()
    heading = None
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "p", "div"]):
        txt = normalize_text(tag.get_text(" ", strip=True))
        if len(txt) <= 80 and "angebote diese woche" in txt.lower():
            heading = tag
            break

    candidate_tags = []
    if heading:
        if verbose:
            print(f"Abschnitt gefunden: '{normalize_text(heading.get_text(' ', strip=True))}'")
        for el in heading.find_all_next():
            if el.name in ("h2", "h3"):
                htxt = normalize_text(el.get_text(" ", strip=True)).lower()
                if "monster" not in htxt or STOP_HEADING_RE.search(htxt):
                    if verbose:
                        print(f"Abschnittsende bei Überschrift: '{htxt[:60]}'")
                    break
            if el.name in ("a", "article", "li", "div"):
                candidate_tags.append(el)
    else:
        if verbose:
            print("Hinweis: Überschrift 'Angebote diese Woche' im Roh-HTML nicht gefunden – durchsuche gesamte Seite.")
        candidate_tags = soup.select("a, article, li, div")

    raw_cards = []
    for el in candidate_tags:
        all_imgs = el.find_all("img")
        if not all_imgs or len(all_imgs) > 3:
            continue
        content_imgs = [(im, pick_best_image_from_tag(im, base_url)) for im in all_imgs]
        content_imgs = [(im, u) for im, u in content_imgs if u]
        if len(content_imgs) != 1:
            continue
        main_img, img_url = content_imgs[0]

        text, alt, title, href, combined = collect_element_store_text(el, main_img, base_url)
        extra_alt = " ".join(
            normalize_text(f"{im.get('alt') or ''} {im.get('title') or ''}")
            for im in all_imgs if im is not main_img
        ).strip()
        if extra_alt:
            combined = f"{combined} | {extra_alt}"

        if not (12 <= len(text) <= 340):
            continue
        if not re.search(r"\d+[.,]\d{2}", text):
            continue

        visible_text_low = f"{text} {alt} {title}".lower()
        href_path_low = urlsplit(href).path.lower() if href else ""
        offer_has_monster = (
            "monster" in visible_text_low
            or (bool(href) and strip_query(href) != strip_query(base_url) and "monster" in href_path_low)
        )
        if not offer_has_monster:
            continue

        stores = matched_stores(combined)
        if len(stores) > 1:
            continue

        if len(stores) == 1:
            store_name = stores[0]
            known = True
        else:
            if not heading or not href:
                continue
            store_name = guess_unknown_store_name(alt, href) or "Unbekannter Markt"
            known = False

        raw_cards.append((store_name, known, img_url, len(text), el, text, href))

    best_per_img = {}
    for store_name, known, img_url, tlen, el, text, href in raw_cards:
        key = strip_query(img_url)
        if key not in best_per_img or (known and not best_per_img[key][1]) or (known == best_per_img[key][1] and tlen < best_per_img[key][2]):
            best_per_img[key] = (store_name, known, tlen, el, text, href, img_url)

    folder_by_img = {k: extract_bonial_folder_id(v[6]) for k, v in best_per_img.items()}
    store_by_img = {k: v[0] for k, v in best_per_img.items()}

    cards = []
    for key, (store_name, known, _, el, text, href, img_url) in best_per_img.items():
        no_liter = strip_liter_prices(text)

        from_m = FROM_PRICE_RE.search(no_liter)
        uvp_m = UVP_RE.search(no_liter)
        uvp_val = to_float(uvp_m.group(1)) if uvp_m else None
        uvp = uvp_val if uvp_val is not None and 0.99 <= uvp_val <= 2.99 else None

        all_nums = [to_float(x) for x in re.findall(r"(\d+[.,]\d{2})", no_liter) if 0.39 <= to_float(x) <= 2.49]
        teaser_price = to_float(from_m.group(1)) if from_m else (min(all_nums) if all_nums else None)

        if teaser_price is None or teaser_price > 1.79:
            continue
        if uvp is not None and uvp <= teaser_price:
            uvp = None

        link_url = href or base_url

        prod = "Monster Energy 0,5 l"
        if "energy-drink" in text.lower():
            prod = "Monster Energy-Drink 0,5 l"
        elif "energy drink" in text.lower():
            prod = "Monster Energy Drink 0,5 l"

        own_folder = folder_by_img.get(key)
        other_store_folders = {
            fid for ok, fid in folder_by_img.items()
            if fid and fid != own_folder and store_by_img.get(ok) != store_name
        }

        v_from, v_until, date_src, date_rank = None, None, "none", 0

        # 1. Exakte Angebotsdaten aus __NEXT_DATA__ (höchste Priorität)
        if listing_next_data is not None:
            j_from, j_until, j_lbl = extract_offer_dates_from_next_data(
                listing_next_data, own_folder, store_name, other_store_folders
            )
            if j_until or j_from:
                v_from, v_until = j_from, j_until
                date_src = f"json-offer:{j_lbl}"
                date_rank = 4

        # 2. Datum direkt im Kartentext
        if date_rank < 3:
            c_from, c_until = parse_date_range(text, today=today)
            if c_until:
                v_from, v_until, date_src, date_rank = c_from, c_until, "card-text", 3
            else:
                c_end = parse_single_date(text, today=today)
                c_start = parse_single_start_date(text, today=today)
                if c_end:
                    v_from, v_until, date_src, date_rank = c_start, c_end, "card-text", 3
                elif c_start:
                    v_from, v_until, date_src, date_rank = c_start, None, "card-text", 3

        # 3. Seitenweiter Prospekt-Fallback (bevorzugt aktiv gültige Zeiträume!)
        if date_rank == 0:
            v_entry = validity_map.get(store_name)
            if v_entry:
                v_from, v_until, date_src = v_entry[0], v_entry[1], v_entry[2]
                date_rank = 2 if date_src == "page-active" else 1
        elif not v_until:
            v_entry = validity_map.get(store_name)
            if v_entry and v_entry[1]:
                df_cur = parse_date_de(v_from)
                du_fb = parse_date_de(v_entry[1])
                if not df_cur or (du_fb and is_sane_date_span(df_cur, du_fb)):
                    v_until = v_entry[1]

        cards.append({
            "store": store_name,
            "store_known": known,
            "product": prod,
            "volume_l": 0.5,
            "uvp": uvp,
            "teaser_price": teaser_price,
            "price_is_from": True,
            "valid_from": v_from,
            "valid_until": v_until,
            "_date_source": date_src,
            "_date_rank": date_rank,
            "image_url": img_url,
            "url": link_url,
            "source": "MeinProspekt (Detailbild)",
        })

    return cards


def fetch_meinprospekt_hub(city: str, plz: str, lat: float, lon: float) -> tuple:
    cookie_val = build_location_cookie(city, plz, lat, lon)
    hub_headers = {**HEADERS, "Cookie": f"location={cookie_val}"}
    resp = requests.get(
        MEINPROSPEKT_URL,
        headers=hub_headers,
        timeout=HUB_TIMEOUT_SEC,
        allow_redirects=True,
    )
    if resp.status_code != 200:
        return None, resp.url, resp.status_code
    return decode_html(resp), resp.url, resp.status_code


def collect_cards_across_germany(today: date) -> tuple:
    unique_cards = {}
    next_data_by_key = {}
    watch_hits_total = set()
    consecutive_errors = 0
    hubs_ok = 0

    print(f"Starte deutschlandweites PLZ-Raster ({len(DE_PLZ_HUBS)} Standorte via location-Cookie)...")

    for idx, (city, plz, lat, lon) in enumerate(DE_PLZ_HUBS):
        if idx > 0:
            time.sleep(HUB_PAUSE_SEC)
        try:
            html, final_url, status_code = fetch_meinprospekt_hub(city, plz, lat, lon)
        except Exception as exc:
            consecutive_errors += 1
            print(f"  Hub {plz} {city}: Fehler ({exc})")
            if consecutive_errors >= HUB_MAX_CONSECUTIVE_ERRORS:
                print("::warning::Zu viele aufeinanderfolgende MeinProspekt-Fehler – breche PLZ-Raster ab.")
                break
            continue

        if not html:
            consecutive_errors += 1
            print(f"  Hub {plz} {city}: HTTP {status_code}")
            if consecutive_errors >= HUB_MAX_CONSECUTIVE_ERRORS:
                print("::warning::Zu viele aufeinanderfolgende HTTP-Fehler – breche PLZ-Raster ab.")
                break
            continue

        consecutive_errors = 0
        hubs_ok += 1

        soup = BeautifulSoup(html, "html.parser")
        hub_next = parse_next_data_dict(soup, f"hub-{plz}")
        active_loc = extract_active_location(hub_next)
        loc_info = f"{active_loc.get('zip')} {active_loc.get('city')}" if active_loc else "-"

        hub_hits = [w for w in WATCH_TERMS if w in html.lower()]
        watch_hits_total.update(hub_hits)

        hub_validity = extract_meinprospekt_validity(soup, final_url, today)
        if idx == 0 and hub_validity:
            v_summary = ", ".join(f"{s}={vf or '?'}–{vu} [{src_t}]" for s, (vf, vu, src_t) in sorted(hub_validity.items()))
            print(f"  Prospekt-Zeiträume ({plz}): {v_summary}")
        hub_cards = extract_meinprospekt_cards(soup, final_url, hub_validity, verbose=(idx == 0), listing_next_data=hub_next, today=today)
        if not hub_cards:
            hub_cards = parse_json_ld_or_next(soup, final_url, hub_validity)

        new_count = 0
        for card in hub_cards:
            fid = extract_bonial_folder_id(card.get("image_url"))
            non_gen_fn = extract_non_generic_image_filename(card.get("image_url"))
            if non_gen_fn and card.get("store") != "Unbekannter Markt":
                # Identisches regionales Bild (z.B. d4741243...jpg über mehrere Scottie-/Penny-Ordner) sofort zusammenlegen
                dedup_key = f"{card['store']}::{non_gen_fn}::{card.get('teaser_price')}::{card.get('valid_from') or ''}::{card.get('valid_until') or ''}"
            else:
                dedup_key = fid or strip_query(card.get("image_url") or "") or f"{card['store']}::{card.get('teaser_price')}::{card.get('url')}"
            if dedup_key not in unique_cards:
                card["found_in_hubs"] = [plz]
                card["_dedup_key"] = dedup_key
                unique_cards[dedup_key] = card
                next_data_by_key[dedup_key] = hub_next
                new_count += 1
            else:
                existing = unique_cards[dedup_key]
                if plz not in existing["found_in_hubs"]:
                    existing["found_in_hubs"].append(plz)
                if not existing.get("store_known") and card.get("store_known"):
                    existing["store"] = card["store"]
                    existing["store_known"] = True
                if card.get("_date_rank", 0) > existing.get("_date_rank", 0):
                    existing["valid_from"] = card.get("valid_from")
                    existing["valid_until"] = card.get("valid_until")
                    existing["_date_source"] = card.get("_date_source")
                    existing["_date_rank"] = card.get("_date_rank", 0)
                elif not existing.get("valid_until") and card.get("valid_until"):
                    existing["valid_from"] = card.get("valid_from")
                    existing["valid_until"] = card.get("valid_until")
                    existing["_date_source"] = card.get("_date_source")
                    existing["_date_rank"] = card.get("_date_rank", 0)
                ex_main = bool(re.search(r"/main\.(?:jpg|jpeg|png|webp)(?:\?|$)", strip_query(existing.get("image_url") or "").lower()))
                new_main = bool(re.search(r"/main\.(?:jpg|jpeg|png|webp)(?:\?|$)", strip_query(card.get("image_url") or "").lower()))
                if new_main and not ex_main:
                    existing["image_url"] = card["image_url"]
                    next_data_by_key[dedup_key] = hub_next

        stores_lbl = ", ".join(c["store"] for c in hub_cards) or "-"
        watch_lbl = f" | Suchbegriffe={hub_hits}" if hub_hits else ""
        print(f"  Hub {plz} {city} [Server-Ort: {loc_info}]: {len(hub_cards)} Karten (+{new_count} neu) | {stores_lbl}{watch_lbl}")

    print(
        f"PLZ-Raster fertig: {hubs_ok}/{len(DE_PLZ_HUBS)} Hubs OK | "
        f"{len(unique_cards)} eindeutige Karten | "
        f"Suchbegriffe gesamt={sorted(watch_hits_total) or 'keine'}"
    )
    return list(unique_cards.values()), next_data_by_key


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


def all_models_unavailable(primary_model: str, exhausted_models: set, model_failures: dict) -> bool:
    blocked = exhausted_models | {m for m, cnt in model_failures.items() if cnt >= 2}
    models = get_vision_models(primary_model)
    return not models or all(m in blocked for m in models)


def model_log_label(model_name: str, primary_model: str) -> str:
    return "GEMINI_MODEL (Secret)" if model_name == primary_model else model_name


def analyze_single_image_with_gemini(
    raw_bytes: bytes,
    mime: str,
    chosen_url: str,
    store_hint: str,
    valid_from,
    valid_until,
    exhausted_models: set,
    model_failures: dict,
    vision_deadline: float,
    date_source: str = "none",
    date_rank: int = 0,
    today: date = None,
):
    today = today or today_berlin()
    api_key, primary_model = get_vision_config()
    if not api_key or not primary_model:
        return "error", None

    b64 = base64.b64encode(raw_bytes).decode("utf-8")
    payload = {
        "contents": [{
            "parts": [
                {"text": build_vision_prompt(store_hint)},
                {"inline_data": {"mime_type": mime, "data": b64}},
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json"},
    }

    models_to_try = get_vision_models(primary_model)
    for idx, model in enumerate(models_to_try):
        remaining_sec = vision_deadline - time.monotonic()
        if remaining_sec <= 1:
            print("      Vision-Zeitbudget für diesen Lauf erreicht – breche ab.")
            return "budget", None

        label = model_log_label(model, primary_model)
        if model in exhausted_models:
            print(f"      Überspringe {label} (Kontingent/Modell in diesem Lauf nicht verfügbar).")
            continue
        if model_failures.get(model, 0) >= 2:
            print(f"      Überspringe {label} (in diesem Lauf bereits 2× überlastet/Timeout).")
            continue

        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        max_attempts = VISION_MAX_ATTEMPTS if idx == 0 else 1

        for attempt in range(1, max_attempts + 1):
            remaining_sec = vision_deadline - time.monotonic()
            if remaining_sec <= 1:
                print("      Vision-Zeitbudget für diesen Lauf erreicht – breche ab.")
                return "budget", None
            req_timeout = max(10, min(VISION_TIMEOUT_SEC, int(remaining_sec)))

            t_call = time.monotonic()
            try:
                print(f"      Sende an {label} (Versuch {attempt}/{max_attempts}, Timeout {req_timeout}s)...")
                resp = requests.post(
                    endpoint,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                    timeout=req_timeout,
                )
            except requests.exceptions.Timeout:
                model_failures[model] = model_failures.get(model, 0) + 1
                print(f"      Timeout ({req_timeout}s) bei {label} (Fehler {model_failures[model]}/2) -> wechsle Modell.")
                break
            except requests.exceptions.RequestException as e:
                model_failures[model] = model_failures.get(model, 0) + 1
                print(f"      Verbindungsfehler bei {label} (Fehler {model_failures[model]}/2): {e}")
                break

            elapsed = time.monotonic() - t_call
            if resp.status_code == 200:
                model_failures.pop(model, None)
                try:
                    raw_text = extract_gemini_text(resp.json())
                    items = parse_gemini_json(raw_text)
                except Exception as je:
                    print(f"      JSON-Fehler bei {label} nach {elapsed:.1f}s: {je}")
                    break

                if not items:
                    print(f"      {label} gab [] zurück ({elapsed:.1f}s).")
                    return "packshot", None

                item = items[0]
                if item.get("is_monster_energy") is False:
                    print(f"      {label} ({elapsed:.1f}s): Bild zeigt KEIN Monster Energy -> verwerfe Bild.")
                    return "not_monster", None

                is_flyer = item.get("is_flyer_with_prices")
                has_price_info = (
                    bool(item.get("tiers"))
                    or safe_float(item.get("app_price")) is not None
                    or safe_float(item.get("price_no_app")) is not None
                    or safe_float(item.get("single_price")) is not None
                )

                if is_flyer is False or not has_price_info:
                    print(
                        f"      {label} ({elapsed:.1f}s): kein Prospekt mit sichtbaren Preisen "
                        f"(is_flyer_with_prices={is_flyer}, preise={has_price_info}) -> teste nächsten Kandidaten."
                    )
                    return "packshot", None

                item["store"] = resolve_vision_store(store_hint, item)
                vis_from = normalize_date_str(item.get("valid_from"), today=today)
                vis_until = normalize_date_str(item.get("valid_until"), today=today)
                df_vis = parse_date_de(vis_from)
                du_vis = parse_date_de(vis_until)
                if not is_sane_date_span(df_vis, du_vis) or (du_vis and du_vis < today):
                    vis_from, vis_until = None, None
                if (vis_from or vis_until) and date_rank < 3:
                    eff_from = vis_from or valid_from
                    eff_until = vis_until or valid_until
                    if is_sane_date_span(parse_date_de(eff_from), parse_date_de(eff_until)):
                        item["valid_from"] = eff_from
                        item["valid_until"] = eff_until
                        item["_date_source"] = "vision-printed"
                        item["_date_rank"] = 4
                    else:
                        item["valid_from"] = valid_from
                        item["valid_until"] = valid_until
                        item["_date_source"] = date_source
                        item["_date_rank"] = date_rank
                else:
                    item["valid_from"] = valid_from or vis_from
                    item["valid_until"] = valid_until or vis_until
                    item["_date_source"] = date_source
                    item["_date_rank"] = date_rank
                item["image_url"] = chosen_url
                item["is_monster_energy"] = True
                item["is_flyer_with_prices"] = True
                item["vision_model"] = "primary" if model == primary_model else model
                item["source"] = "MeinProspekt (Vision)"
                print(
                    f"      Vision-Erfolg mit {label} in {elapsed:.1f}s ({item['store']}): "
                    f"tiers={len(item.get('tiers') or [])} | "
                    f"app={item.get('app_price')} ({item.get('app_name')}) | "
                    f"ohne_app={item.get('price_no_app')} | uvp={item.get('uvp')}"
                )
                return "ok", item

            if resp.status_code in (429, 404):
                err_preview = " ".join(resp.text.split())[:800]
                print(f"      API-Fehler {resp.status_code} bei {label} ({elapsed:.1f}s): {err_preview}")
                print(f"::warning::HTTP {resp.status_code} bei {label} -> wechsle auf nächstes Modell.")
                exhausted_models.add(model)
                break

            if resp.status_code in (401, 403):
                err_preview = " ".join(resp.text.split())[:500]
                print(f"      API-Fehler {resp.status_code} bei {label}: {err_preview}")
                print(f"::warning::API-Key abgelehnt (HTTP {resp.status_code}) – bitte GEMINI_API_KEY prüfen.")
                return "fatal", None

            if resp.status_code in (500, 502, 503, 504):
                model_failures[model] = model_failures.get(model, 0) + 1
                err_preview = " ".join(resp.text.split())[:350]
                print(f"      API-Fehler {resp.status_code} bei {label} ({elapsed:.1f}s, Fehler {model_failures[model]}/2): {err_preview}")
                if (
                    attempt < max_attempts
                    and model_failures[model] < 2
                    and (vision_deadline - time.monotonic()) > (VISION_RETRY_WAIT_SEC + 10)
                ):
                    print(f"      Kurzer zweiter Versuch in {VISION_RETRY_WAIT_SEC}s...")
                    time.sleep(VISION_RETRY_WAIT_SEC)
                    continue
                break

            err_preview = " ".join(resp.text.split())[:500]
            print(f"      API-Fehler {resp.status_code} bei {label} ({elapsed:.1f}s): {err_preview}")
            break

    return "error", None


def apply_cached_vision_dates(cached_copy: dict, card: dict):
    """Übernimmt bei Cache-Treffern die neuen/präziseren Datumsangaben der Karte,
    ohne dass alte fehlerhafte Cache-Daten eine korrigierte Angabe überschreiben."""
    card_until = card.get("valid_until")
    card_from = card.get("valid_from")
    if card_until:
        cached_copy["valid_from"] = card_from
        cached_copy["valid_until"] = card_until
        cached_copy["_date_source"] = card.get("_date_source", "card")
        cached_copy["_date_rank"] = card.get("_date_rank", 1)
    elif card_from and not cached_copy.get("valid_from"):
        cached_copy["valid_from"] = card_from


def analyze_store_candidates(
    card: dict,
    listing_next_data,
    other_folder_ids: set,
    other_img_bases: set,
    exhausted_models: set,
    model_failures: dict,
    vision_deadline: float,
    digest_cache: dict = None,
    failed_digests: set = None,
    today: date = None,
):
    store = card["store"]
    today = today or today_berlin()
    digest_cache = digest_cache if digest_cache is not None else {}
    failed_digests = failed_digests if failed_digests is not None else set()
    card_img_base = strip_query(card.get("image_url") or "")
    candidates = build_image_candidates(card, listing_next_data, other_folder_ids, other_img_bases)
    seen_hashes = set()
    best_fallback_url = card.get("image_url")
    best_fallback_set = False
    vision_calls = 0
    saw_not_monster = False

    for score, cand_url, lbl in candidates:
        if vision_calls >= VISION_MAX_CANDIDATES_PER_STORE:
            break
        if time.monotonic() >= vision_deadline:
            print(f"::warning::Vision-Zeitbudget erreicht – {store} wird beim nächsten Lauf geprüft.")
            break
        if is_foreign_image(cand_url, other_folder_ids, other_img_bases):
            continue
        print(f"    Prüfe Bild-Kandidat [{score}] {lbl}: {cand_url}")
        img_data = download_best_image(cand_url)
        if img_data is None:
            continue

        raw_bytes, mime, chosen_url = img_data
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if digest in seen_hashes:
            print("      (Identische Bilddaten bereits geprüft – überspringe.)")
            continue
        seen_hashes.add(digest)

        if not best_fallback_set:
            best_fallback_url = chosen_url
            best_fallback_set = True

        # Identische Bilddatei desselben Händlers (anderer regionaler Bonial-Ordner) sofort wiederverwenden
        d_cached = digest_cache.get((store, digest))
        if d_cached is not None:
            reused = dict(d_cached)
            reused["image_url"] = chosen_url
            reused["image_sha256"] = digest
            if card_img_base:
                reused["card_image_url"] = card_img_base
            apply_cached_vision_dates(reused, card)
            print(f"      (Identische Bilddaten via SHA-256-Cache wiederverwendet: {store} – kein API-Aufruf nötig.)")
            return "ok", reused, chosen_url

        if (store, digest) in failed_digests:
            print(f"      (Identische Bilddaten sind in diesem Lauf bereits fehlgeschlagen – überspringe API-Wiederholung.)")
            return "error", None, best_fallback_url

        vision_calls += 1
        status, item = analyze_single_image_with_gemini(
            raw_bytes,
            mime,
            chosen_url,
            store,
            card.get("valid_from"),
            card.get("valid_until"),
            exhausted_models,
            model_failures,
            vision_deadline,
            date_source=card.get("_date_source", "none"),
            date_rank=card.get("_date_rank", 0),
            today=today,
        )
        if status == "ok" and item:
            item["image_sha256"] = digest
            if card_img_base:
                item["card_image_url"] = card_img_base
            digest_cache[(item["store"], digest)] = item
            digest_cache[(store, digest)] = item
            return "ok", item, chosen_url
        if status == "not_monster":
            saw_not_monster = True
            continue
        if status in ("error", "fatal", "budget"):
            if status == "error":
                failed_digests.add((store, digest))
            if status == "budget":
                print(f"::warning::Vision-Zeitbudget für {store} erreicht – bestes eigenes Bild wird hinterlegt.")
            else:
                print(f"::warning::Vision-Analyse für {store} abgebrochen (API-Fehler/Timeout) – bestes eigenes Bild wird hinterlegt.")
            return status, None, best_fallback_url

    if saw_not_monster:
        return "not_monster", None, None

    print(f"::warning::Kein Prospektbild mit lesbaren Preisen für {store} unter den geprüften Kandidaten gefunden.")
    return "no_flyer", None, best_fallback_url


def price_matches_cached(teaser_price, cached: dict) -> bool:
    if teaser_price is None:
        return False
    for k in ("best_price", "single_price", "app_price", "price_no_app"):
        val = safe_float(cached.get(k))
        if val is not None and abs(val - teaser_price) <= 0.02:
            return True
    return False


def scrape_meinprospekt(today: date, vision_cache: dict, vision_by_store: dict, digest_cache: dict = None):
    api_key, primary_model = get_vision_config()
    key_status = f"gesetzt ({len(api_key)} Zeichen)" if api_key else "FEHLT"
    fallback_info = ", ".join(FALLBACK_MODELS)
    print(f"Secrets-Check: GEMINI_API_KEY={key_status} | GEMINI_MODEL={'gesetzt' if primary_model else 'FEHLT'} | Fallbacks=[{fallback_info}]")

    try:
        cards, next_data_by_key = collect_cards_across_germany(today)

        card_folders = {idx: extract_bonial_folder_id(c.get("image_url")) for idx, c in enumerate(cards)}
        card_img_bases = {idx: strip_query(c.get("image_url")) for idx, c in enumerate(cards) if c.get("image_url")}
        used_img_bases_by_store = {}

        has_vision = bool(api_key and primary_model)
        exhausted_models = set()
        model_failures = {}
        failed_digests = set()
        run_digest_cache = dict(digest_cache or {})
        vision_deadline = time.monotonic() + VISION_TOTAL_BUDGET_SEC
        results = []

        for idx, card in enumerate(cards):
            img_url = card.get("image_url")
            store = card["store"]
            v_from = card.get("valid_from")
            v_until = card.get("valid_until")
            d_src = card.get("_date_source", "none")
            own_folder = card_folders.get(idx)

            # Nur Ordner und Bilder ANDERER Märkte sperren – regionale Kopien desselben Markts dürfen den Cache nutzen!
            other_folder_ids = {
                fid for i, fid in card_folders.items()
                if i != idx and fid and fid != own_folder and cards[i]["store"] != store
            }
            used_by_others = set()
            for st_used, bases in used_img_bases_by_store.items():
                if st_used != store:
                    used_by_others |= bases
            other_img_bases = {
                b for i, b in card_img_bases.items()
                if i != idx and b and cards[i]["store"] != store
            } | used_by_others

            hubs = card.get("found_in_hubs") or []
            hubs_str = f"{len(hubs)}/{len(DE_PLZ_HUBS)}" + (f" {hubs}" if len(hubs) <= 4 else "")
            date_lbl = f"{v_from or '?'}–{v_until or '?'} [{d_src}]"

            print(f" -> Karte: {store} | ab {card.get('teaser_price')} € | {date_lbl} | Regionen={hubs_str} | Ordner={own_folder or '-'} | Karten-Bild={img_url}")

            ckey = strip_query(img_url)
            cached = vision_cache.get(ckey) if ckey else None
            if cached is not None and store not in ("Netto", "Unbekannter Markt") and cached.get("store") != store:
                cached = None

            if cached is None and v_until and store not in ("Netto", "Unbekannter Markt"):
                cand_cached = vision_by_store.get((store, v_from or "", v_until))
                if cand_cached is None and not v_from:
                    cand_cached = vision_by_store.get((store, v_until))
                if cand_cached is not None and price_matches_cached(card.get("teaser_price"), cand_cached):
                    cached = cand_cached

            if cached is not None and is_foreign_image(cached.get("image_url"), other_folder_ids, other_img_bases):
                print("    (Cache-Eintrag verworfen – Bild gehört zu anderem Markt!)")
                cached = None

            if cached is not None:
                cached_copy = dict(cached)
                apply_cached_vision_dates(cached_copy, card)
                cached_copy["url"] = card.get("url") or MEINPROSPEKT_URL
                if ckey and not cached_copy.get("card_image_url"):
                    cached_copy["card_image_url"] = ckey
                cached_copy["_priority"] = 4
                if cached_copy.get("image_url"):
                    used_img_bases_by_store.setdefault(cached_copy["store"], set()).add(strip_query(cached_copy["image_url"]))
                if cached_copy.get("valid_until") and cached_copy.get("store") not in ("Netto", "Unbekannter Markt"):
                    vision_by_store[(cached_copy["store"], cached_copy.get("valid_from") or "", cached_copy["valid_until"])] = cached_copy
                print(f"    (Geprüftes Prospekt-Vision-Ergebnis aus Cache wiederverwendet: {cached_copy['store']})")
                results.append(cached_copy)
                continue

            if has_vision:
                if time.monotonic() >= vision_deadline:
                    print("    (Vision-Zeitbudget aufgebraucht – behalte Detailbild für nächsten Lauf.)")
                elif all_models_unavailable(primary_model, exhausted_models, model_failures):
                    print("    (Alle Vision-Modelle in diesem Lauf überlastet/erschöpft – behalte Detailbild.)")
                else:
                    card_next_data = next_data_by_key.get(card.get("_dedup_key"))
                    v_status, vision_item, fallback_img = analyze_store_candidates(
                        card,
                        card_next_data,
                        other_folder_ids,
                        other_img_bases,
                        exhausted_models,
                        model_failures,
                        vision_deadline,
                        digest_cache=run_digest_cache,
                        failed_digests=failed_digests,
                        today=today,
                    )
                    if v_status == "ok" and vision_item:
                        vision_item["url"] = card.get("url") or MEINPROSPEKT_URL
                        vision_item["_priority"] = 4
                        if vision_item.get("image_url"):
                            used_img_bases_by_store.setdefault(vision_item["store"], set()).add(strip_query(vision_item["image_url"]))
                        # In-run regional cache sofort füllen, damit nachfolgende Ordner derselben Kette keine Extra-Aufrufe brauchen
                        if vision_item.get("valid_until") and vision_item["store"] not in ("Netto", "Unbekannter Markt"):
                            vision_by_store[(vision_item["store"], vision_item.get("valid_from") or "", vision_item["valid_until"])] = vision_item
                        results.append(vision_item)
                        continue
                    if v_status == "not_monster":
                        print(f"    -> Karte '{store}' verworfen (kein Monster Energy im Bild).")
                        continue
                    if fallback_img and not is_foreign_image(fallback_img, other_folder_ids, other_img_bases):
                        card["image_url"] = fallback_img

            if card.get("image_url"):
                used_img_bases_by_store.setdefault(store, set()).add(strip_query(card["image_url"]))
            card["_priority"] = 2
            results.append(card)

        if not has_vision and cards:
            print("::warning::GEMINI_API_KEY oder GEMINI_MODEL fehlt -> nur Detailbilder ohne Staffel-/App-Auswertung gespeichert.")
        return results
    except Exception as e:
        print(f"Fehler bei MeinProspekt: {e}")
        return []


def clean_units_and_dates(text: str) -> str:
    t = strip_liter_prices(text)
    t = re.sub(r"\b(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.(?:\d{2,4}\b)?", " ", t)
    t = re.sub(r"\b(?:je\s*)?\d+[.,]\d+\s*(?:l|liter|ml)\b", " ", t, flags=re.I)
    t = re.sub(r"\bzzgl\.?\s*\d+[.,]\d{2}\s*€?\s*(?:pfand)?", " ", t, flags=re.I)
    t = re.sub(r"\b\d+[.,]\d{2}\s*€?\s*pfand\b", " ", t, flags=re.I)
    return t


def parse_fallback_text(raw_text: str, store_hint=None, url=None, today: date = None, monster_verified=None):
    today = today or today_berlin()
    text = normalize_text(raw_text)
    if not (10 <= len(text) <= 450):
        return None
    if INACTIVE_FALLBACK_RE.search(text):
        return None

    if monster_verified is False:
        return None
    if monster_verified is None and "monster" not in text.lower():
        return None

    store = store_hint or canonical_store(text)
    if not store:
        return None

    v_from, v_until = parse_date_range(text, today=today)
    if not v_until:
        v_until = parse_single_date(text, today=today)
    v_until_date = parse_date_de(v_until)
    if v_until_date is None or v_until_date < today:
        return None
    v_from_date = parse_date_de(v_from)
    if v_from_date is not None and v_from_date > today:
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
        t_fb = time.monotonic()
        try:
            print(f"Fallback-Quelle: {url}")
            resp = requests.get(url, headers=HEADERS, timeout=FALLBACK_TIMEOUT_SEC, allow_redirects=True)
            print(f"  HTTP {resp.status_code} ({time.monotonic() - t_fb:.1f}s)")
            if resp.status_code != 200 or "fehler" in resp.url.lower():
                continue
            fb_html = decode_html(resp)
            fb_hits = [w for w in WATCH_TERMS if w in fb_html.lower()]
            print(f"  Text-Treffer: {fb_hits or 'keine'}")
            soup = BeautifulSoup(fb_html, "html.parser")
            for block in soup.select("article, tr, li, div[class*='angebot'], div[class*='offer'], div[class*='card']"):
                img = block.find("img")
                text, alt, title, href, combined = collect_element_store_text(block, img, resp.url)
                visible_low = f"{text} {alt} {title}".lower()
                href_path_low = urlsplit(href).path.lower() if href else ""
                monster_ok = (
                    "monster" in visible_low
                    or (bool(href) and strip_query(href) != strip_query(resp.url) and "monster" in href_path_low)
                )
                if not monster_ok:
                    continue

                stores = matched_stores(combined)
                if len(stores) != 1:
                    continue
                hint = stores[0]
                if hint in skip_stores:
                    continue
                item = parse_fallback_text(
                    text,
                    store_hint=hint,
                    url=href or resp.url,
                    today=today,
                    monster_verified=monster_ok,
                )
                if item:
                    found.append(item)
        except Exception as e:
            print(f"Fallback-Fehler ({url}, {time.monotonic() - t_fb:.1f}s): {e}")
    return found


def load_active_cached(today: date):
    vision_cache = {}
    vision_by_store = {}
    digest_cache = {}
    screenshot_cache = {}
    previous_active_deals = []
    if not os.path.exists("angebote.json"):
        return vision_cache, vision_by_store, digest_cache, screenshot_cache, previous_active_deals
    try:
        with open("angebote.json", "r", encoding="utf-8") as f:
            old = json.load(f)
        deals = old.get("deals", [])

        # Nur Bild-URLs markieren, die bei 2+ VERSCHIEDENEN Märkten vorkommen
        stores_per_img = {}
        for d in deals:
            st = d.get("store") or ""
            for u in (d.get("image_url"), d.get("card_image_url")):
                b = strip_query(u or "")
                if b:
                    stores_per_img.setdefault(b, set()).add(st)
        tainted_imgs = {b for b, sts in stores_per_img.items() if len(sts) > 1}
        if tainted_imgs:
            print(f"Cache-Bereinigung: {len(tainted_imgs)} marktübergreifend doppelt zugeordnete Bild-URL(s) verworfen.")

        for d in deals:
            v_until = d.get("valid_until")
            v_from = d.get("valid_from") or ""
            if not v_until or is_expired(v_until, today):
                continue
            if d.get("is_monster_energy") is False:
                continue

            previous_active_deals.append(d)

            src = d.get("source") or ""
            vm = (d.get("vision_model") or "").lower()
            img_url = d.get("image_url") or ""
            img_base = strip_query(img_url)
            card_img_base = strip_query(d.get("card_image_url") or "")
            sha = clean_str(d.get("image_sha256"))
            if img_base and img_base in tainted_imgs:
                continue
            has_rich_data = bool(d.get("tiers")) or d.get("app_price") is not None or d.get("price_no_app") is not None
            verified_flyer = (
                d.get("is_flyer_with_prices") is True
                or bool(d.get("tiers"))
                or d.get("app_price") is not None
                or bool(re.search(r"/main\.(?:jpg|jpeg|png|webp)(?:\?|$)", img_url.lower()))
            )
            if src == "MeinProspekt (Vision)" and "lite" not in vm and img_url and has_rich_data and verified_flyer:
                vision_cache[img_base] = d
                if card_img_base and card_img_base not in tainted_imgs:
                    vision_cache[card_img_base] = d
                if sha and re.fullmatch(r"[0-9a-f]{64}", sha) and d.get("store") not in ("Netto", "Unbekannter Markt"):
                    digest_cache[(d["store"], sha)] = d
                if d.get("store") not in ("Netto", "Unbekannter Markt"):
                    vision_by_store[(d["store"], v_from, v_until)] = d
                    vision_by_store.setdefault((d["store"], v_until), d)
            elif "Prospekt (Screenshot)" in src:
                screenshot_cache[(d["store"], v_from, v_until)] = d
    except Exception as e:
        print(f"Cache konnte nicht gelesen werden: {e}")
    return vision_cache, vision_by_store, digest_cache, screenshot_cache, previous_active_deals


def _deal_media_keys(d: dict) -> set:
    store = d.get("store") or ""
    keys = set()
    for u in (d.get("image_url"), d.get("card_image_url")):
        b = strip_query(u or "")
        if b:
            keys.add((store, "url", b))
    sha = clean_str(d.get("image_sha256"))
    if sha:
        keys.add((store, "sha", sha))
    return keys


def merge_all(raw_items: list, screenshot_cache: dict, today: date, previous_active_deals: list = None) -> list:
    # Laufende und kommende Angebote je Markt + Zeitraum getrennt behalten!
    by_key = {}
    new_media_keys = set()
    new_store_until = set()

    for item in raw_items:
        if is_expired(item.get("valid_until"), today):
            continue
        store_key = item["store"]
        if store_key == "Unbekannter Markt":
            uk = extract_bonial_folder_id(item.get("image_url")) or strip_query(item.get("image_url") or "")
            store_key = f"{store_key}::{uk}"
        vf = clean_str(item.get("valid_from")) or ""
        vu = clean_str(item.get("valid_until")) or ""
        group_key = (store_key, vf, vu)
        by_key.setdefault(group_key, []).append(item)
        new_media_keys |= _deal_media_keys(item)
        if vu:
            new_store_until.add((item["store"], vu))

    # Einträge ohne valid_from demselben (store, valid_until)-Deal zuordnen, falls eindeutig
    for gkey in list(by_key.keys()):
        st, vf, vu = gkey
        if vf or not vu or gkey not in by_key:
            continue
        matches = [k for k in by_key if k[0] == st and k[2] == vu and k[1]]
        if len(matches) == 1:
            by_key[matches[0]].extend(by_key.pop(gkey))

    # Noch gültige Deals aus der vorherigen angebote.json beibehalten,
    # wenn sie im neuen Lauf (z.B. am Samstagmorgen) bereits vom Montagsprospekt verdrängt wurden –
    # ABER nicht wiederbeleben, wenn dasselbe Bild/Hash im neuen Lauf mit korrigiertem Datum steckt!
    for prev in (previous_active_deals or []):
        p_vu = clean_str(prev.get("valid_until")) or ""
        p_vf = clean_str(prev.get("valid_from")) or ""
        if not p_vu or is_expired(p_vu, today):
            continue
        p_store = prev.get("store") or ""
        if not p_store:
            continue
        if _deal_media_keys(prev) & new_media_keys:
            continue
        p_key = (p_store, p_vf, p_vu)
        if p_key in by_key:
            continue
        if not p_vf and (p_store, p_vu) in new_store_until:
            continue
        prev_copy = dict(prev)
        prev_src = prev_copy.get("source") or ""
        if prev_src == "MeinProspekt (Vision)":
            prev_copy["_priority"] = 4
        elif "Prospekt (Screenshot)" in prev_src:
            prev_copy["_priority"] = 3
        elif prev_src == "MeinProspekt (Detailbild)":
            prev_copy["_priority"] = 2
        else:
            prev_copy["_priority"] = 1
        by_key.setdefault(p_key, []).append(prev_copy)

    for (store, v_from, v_until), s_deal in screenshot_cache.items():
        if is_expired(v_until, today):
            continue
        s_key = (store, v_from or "", v_until or "")
        existing = by_key.get(s_key, [])
        if any(i.get("_priority", 1) >= 4 for i in existing):
            continue
        s_copy = dict(s_deal)
        s_copy["_priority"] = 3
        mp_match = next((i for i in existing if i.get("image_url")), None)
        if mp_match:
            s_copy["image_url"] = mp_match["image_url"]
            s_copy["url"] = mp_match.get("url") or s_copy.get("url")
        by_key.setdefault(s_key, []).append(s_copy)

    final = []
    for _, items in by_key.items():
        items.sort(
            key=lambda x: (
                x.get("_priority", 1),
                x.get("_date_rank", 0),
                len(x.get("tiers") or []),
                1 if x.get("app_price") is not None else 0,
                1 if x.get("image_url") else 0,
            ),
            reverse=True,
        )
        winner = dict(items[0])
        if not winner.get("image_url"):
            img_donor = next((i for i in items if i.get("image_url")), None)
            if img_donor:
                winner["image_url"] = img_donor["image_url"]
        fin = finalize_deal(winner)
        if fin:
            final.append(fin)

    def sort_key(d):
        df = parse_date_de(d.get("valid_from"))
        is_upcoming = 1 if (df is not None and df > today) else 0
        return (is_upcoming, d["best_price"], 1 if d["best_price_requires_app"] else 0, d["best_price_min_qty"])

    final.sort(key=sort_key)
    return final


def run_self_test():
    today = date(2026, 12, 29)
    print("=== SELBSTTEST (Stand 29.12.2026) ===")

    # Cookie-Format exakt gegen Browser-Ausgabe prüfen
    expected_cookie = "%7B%22lat%22%3A%2253.5507515%22%2C%22lng%22%3A%2210.0017259%22%2C%22city%22%3A%22Hamburg%22%2C%22zip%22%3A%2220095%22%7D"
    assert build_location_cookie("Hamburg", "20095", 53.5507515, 10.0017259) == expected_cookie

    assert extract_active_location(
        {"props": {"location": {"lat": 53.5507515, "lng": 10.0017259, "city": "Hamburg", "zip": "20095"}}}
    )["zip"] == "20095"

    assert parse_single_date("gültig bis Sa. 02.01.", today=today) == "02.01.2027"
    assert parse_single_date("bis 02.01.2027", today=today) == "02.01.2027"

    for sample in (
        "Netto Marken-Discount Monster Energy 0,77 €",
        "Netto mit dem Scottie Monster Energy 0,88 €",
        "Budni Monster Energy 0,99 €",
        "Didi's Durstig Monster Energy 0,88 €",
    ):
        print(f"  {sample!r} -> {matched_stores(sample)}")

    assert parse_fallback_text(
        "REWE letzte Aktion 0,99 € letzte Woche. kein Angebot verfügbar.",
        store_hint="REWE",
        url="https://www.aktionspreis.de/angebote/rewe/monster-0-5l",
        today=today,
        monster_verified=True,
    ) is None
    assert parse_fallback_text(
        "EDEKA in 3 Tagen gültig, bis 01.01.2027. 0,99 € bald gültig.",
        store_hint="EDEKA",
        url="https://www.aktionspreis.de/angebote/edeka/monster-0-5l",
        today=today,
        monster_verified=True,
    ) is None
    assert parse_fallback_text(
        "E-Center Red Bull Energy Drink 0,99 € gültig bis 02.01.2027",
        store_hint="E-Center",
        url="https://www.aktionspreis.de/angebote/monster-energy-0-5l",
        today=today,
        monster_verified=False,
    ) is None
    assert parse_fallback_text(
        "REWE Monster Energy 0,5 l 0,99 €",
        store_hint="REWE",
        url="https://www.supermarktcheck.de/suche/?q=Monster+Energy",
        today=today,
        monster_verified=True,
    ) is None
    assert parse_fallback_text(
        "Budni Monster Energy 0,5 l 0,99 € gültig bis Sa. 02.01.",
        store_hint="Budni",
        url="https://www.aktionspreis.de/angebote/budni/monster-0-5l",
        today=today,
        monster_verified=True,
    ) is not None
    assert STOP_HEADING_RE.search("ähnliche angebote") is not None
    assert STOP_HEADING_RE.search("weitere angebote diese woche") is not None

    assert not all_models_unavailable("gemini-helium", set(), {"gemini-helium": 1, "gemini-3.8-flash": 1, "gemini-4-hydrogen": 1})
    assert all_models_unavailable("gemini-helium", {"gemini-4-hydrogen"}, {"gemini-helium": 2, "gemini-3.8-flash": 2})
    # Neue Tests: Zeitraum-Erkennung, __NEXT_DATA__, bis-Format, Merge aktiv+kommend, UUID-Dedup
    t_sat = date(2027, 1, 2)
    assert parse_date_range("28.12. bis 02.01.2027", today=t_sat) == ("28.12.2026", "02.01.2027")
    assert parse_date_range("Mo. 04.01. - Sa. 09.01.", today=t_sat) == ("04.01.2027", "09.01.2027")
    assert parse_single_start_date("ab Mo. 04.01.", today=t_sat) == "04.01.2027"
    assert parse_single_start_date("ab 0,77 €", today=t_sat) is None
    assert parse_any_date_to_berlin("2026-12-27T23:00:00.000Z") == date(2026, 12, 28)
    assert parse_any_date_to_berlin("2027-01-02T22:59:59.999Z") == date(2027, 1, 2)
    assert parse_any_date_to_berlin("2026-12-28T00:00:00+0100") == date(2026, 12, 28)
    assert parse_any_date_to_berlin(1766876400000) == date(2025, 12, 28)

    # extract_meinprospekt_validity: AKTIV schlägt kürzeren KOMMEND-Teaser!
    fake_html = """
    <div>
      <a href="/netto-marken-discount/prospekt-1">Netto Marken-Discount Prospekt aktuell 28.12. - 02.01.2027 jetzt ansehen</a>
      <a href="/netto-marken-discount/prospekt-2">Netto Marken-Discount 04.01. - 09.01.</a>
      <a href="/penny/prospekt-1">Penny 04.01. - 09.01.</a>
    </div>
    """
    v_map = extract_meinprospekt_validity(BeautifulSoup(fake_html, "html.parser"), MEINPROSPEKT_URL, t_sat)
    assert v_map["Netto Marken-Discount"] == ("28.12.2026", "02.01.2027", "page-active"), v_map
    assert v_map["Penny"] == ("04.01.2027", "09.01.2027", "page-upcoming"), v_map

    # extract_offer_dates_from_next_data: liest Angebotsdatum statt publishedAt / anderem Markt
    fake_next = {
        "props": {
            "offers": [
                {
                    "title": "Monster Energy",
                    "publishedFrom": "2027-01-01T10:00:00Z",
                    "validityDates": {"from": "2026-12-27T23:00:00.000Z", "to": "2027-01-02T22:59:59.000Z"},
                    "offerImages": [{"url": "https://content-media.bonial.biz/119350fa-33d2-4b65-af78-ef3d0b42fa6f/main.jpg"}],
                },
                {
                    "title": "Monster Energy",
                    "validityDates": {"from": "2027-01-04", "to": "2027-01-09"},
                    "offerImages": [{"url": "https://content-media.bonial.biz/be2a098c-25d8-41ae-9aa8-f14172f25d84/main.jpg"}],
                },
            ]
        }
    }
    jf, ju, _ = extract_offer_dates_from_next_data(
        fake_next, "119350fa-33d2-4b65-af78-ef3d0b42fa6f", "Netto Marken-Discount", {"be2a098c-25d8-41ae-9aa8-f14172f25d84"}
    )
    assert (jf, ju) == ("28.12.2026", "02.01.2027"), (jf, ju)

    # Nicht-generischer Bild-Dateiname
    assert extract_non_generic_image_filename("https://content-media.bonial.biz/74bbdbb7-143b-42f4-a7fb-b0ef7cc5c820/d4741243-80cb-4751-b631-7188c52913ee.jpg?impolicy=SEO-OFFER") == "d4741243-80cb-4751-b631-7188c52913ee"
    assert extract_non_generic_image_filename("https://content-media.bonial.biz/119350fa-33d2-4b65-af78-ef3d0b42fa6f/main.jpg") is None

    # merge_all: behält AKTIV + KOMMEND getrennt, verwirft aber altes falsches Datum für dasselbe Bild!
    new_run = [
        {
            "store": "Netto Marken-Discount",
            "single_price": 0.99,
            "price_no_app": 0.99,
            "valid_from": "04.01.2027",
            "valid_until": "09.01.2027",
            "image_url": "https://content-media.bonial.biz/aaaa1111-1111-1111-1111-111111111111/main.jpg",
            "source": "MeinProspekt (Vision)",
            "_priority": 4,
        },
        {
            "store": "Penny",
            "single_price": 0.88,
            "price_no_app": 0.88,
            "valid_from": "28.12.2026",
            "valid_until": "02.01.2027",
            "image_url": "https://content-media.bonial.biz/be2a098c-25d8-41ae-9aa8-f14172f25d84/main.jpg",
            "source": "MeinProspekt (Vision)",
            "_priority": 4,
        },
    ]
    prev_old = [
        {
            "store": "Netto Marken-Discount",
            "single_price": 0.77,
            "price_no_app": 0.77,
            "valid_from": "28.12.2026",
            "valid_until": "02.01.2027",
            "image_url": "https://content-media.bonial.biz/bbbb2222-2222-2222-2222-222222222222/main.jpg",
            "source": "MeinProspekt (Vision)",
        },
        {
            # Altes falsches Datum für dasselbe Penny-Bild -> darf NICHT doppelt auftauchen!
            "store": "Penny",
            "single_price": 0.88,
            "price_no_app": 0.88,
            "valid_from": "04.01.2027",
            "valid_until": "09.01.2027",
            "image_url": "https://content-media.bonial.biz/be2a098c-25d8-41ae-9aa8-f14172f25d84/main.jpg",
            "source": "MeinProspekt (Vision)",
        },
    ]
    merged = merge_all(new_run, {}, t_sat, previous_active_deals=prev_old)
    assert [(d["store"], d["valid_from"], d["valid_until"]) for d in merged] == [
        ("Netto Marken-Discount", "28.12.2026", "02.01.2027"),
        ("Penny", "28.12.2026", "02.01.2027"),
        ("Netto Marken-Discount", "04.01.2027", "09.01.2027"),
    ], merged

    # Wenn derselbe Markt in zwei Wochen denselben Thumbnail-Dateinamen wiederverwendet (anderer Ordner), bleiben beide Deals erhalten
    recycled_new = [{
        "store": "Penny", "single_price": 0.99, "price_no_app": 0.99,
        "valid_from": "04.01.2027", "valid_until": "09.01.2027",
        "image_url": "https://content-media.bonial.biz/cccc3333-3333-3333-3333-333333333333/main.jpg",
        "card_image_url": "https://content-media.bonial.biz/cccc3333-3333-3333-3333-333333333333/2365c31b-35be-4972-b17f-704d9d33d5c9.jpg",
        "source": "MeinProspekt (Vision)", "_priority": 4,
    }]
    recycled_prev = [{
        "store": "Penny", "single_price": 0.88, "price_no_app": 0.88,
        "valid_from": "28.12.2026", "valid_until": "02.01.2027",
        "image_url": "https://content-media.bonial.biz/dddd4444-4444-4444-4444-444444444444/main.jpg",
        "card_image_url": "https://content-media.bonial.biz/dddd4444-4444-4444-4444-444444444444/2365c31b-35be-4972-b17f-704d9d33d5c9.jpg",
        "source": "MeinProspekt (Vision)",
    }]
    recycled_merged = merge_all(recycled_new, {}, t_sat, previous_active_deals=recycled_prev)
    assert len(recycled_merged) == 2, recycled_merged

    print("Alle Cookie-, Datums-, Cache-, Merge-, Filter- & Ausfall-Tests OK!")


def fetch_deals():
    t0 = time.monotonic()
    today = today_berlin()
    vision_cache, vision_by_store, digest_cache, screenshot_cache, previous_active = load_active_cached(today)
    print(
        f"Aktives Datum (Berlin): {today.strftime('%d.%m.%Y')} | "
        f"Cache: {len(vision_cache)} URL-Schlüssel, {len(digest_cache)} Hash-Schlüssel, "
        f"{len(screenshot_cache)} Screenshot, {len(previous_active)} aktive Alt-Deals"
    )

    t_mp = time.monotonic()
    mp_items = scrape_meinprospekt(today, vision_cache, vision_by_store, digest_cache=digest_cache)
    print(f"Zeit MeinProspekt (16 Hubs + Vision): {time.monotonic() - t_mp:.1f}s")

    # Nur Märkte überspringen, für die bereits ein AKTUELL GÜLTIGES Vision-/Screenshot-Angebot vorliegt
    def is_active_item(valid_from_str):
        df = parse_date_de(valid_from_str)
        return df is None or df <= today

    covered_stores = {
        i["store"] for i in mp_items
        if i.get("_priority", 1) >= 3 and is_active_item(i.get("valid_from"))
    } | {
        s for (s, vf, _) in screenshot_cache if is_active_item(vf)
    }

    t_fb = time.monotonic()
    fb_items = scrape_fallback_urls(today, skip_stores=covered_stores)
    print(f"Zeit Fallbacks: {time.monotonic() - t_fb:.1f}s")

    final_deals = merge_all(mp_items + fb_items, screenshot_cache, today, previous_active_deals=previous_active)

    output = {
        "updated_at": datetime.now(BERLIN_TZ).strftime("%d.%m.%Y %H:%M"),
        "deals": final_deals,
    }
    with open("angebote.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Fertig in {time.monotonic() - t0:.1f}s: {len(final_deals)} gültige Angebote gespeichert.")
    for d in final_deals:
        df = parse_date_de(d.get("valid_from"))
        state = "KOMMEND" if (df is not None and df > today) else "AKTIV"
        print(
            f" -> [{state}] {d['store']}: ab {d['best_price']:.2f} € | "
            f"Staffeln={len(d['tiers'])} | App={d['app_price']} | OhneApp={d['price_no_app']} | "
            f"{d.get('valid_from') or '?'}–{d.get('valid_until') or '-'} | Quelle: {d['source']} | Bild={d.get('image_url')}"
        )


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_self_test()
    else:
        fetch_deals()
