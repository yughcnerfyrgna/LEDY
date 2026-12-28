#!/usr/bin/env python3
"""
Vérifie les années de graphisme/canciones.xlsx auprès de plusieurs sources
(Deezer, iTunes, Discogs, Wikidata, MusicBrainz) et ajoute des colonnes de
recoupement, plus une colonne « controverse » qui signale les années
douteuses à corriger à la main sur les cartes.

Colonnes ajoutées (E à J) :
    E  isrc_deezer         ISRC de la piste (clé de recoupement)
    F  annee_itunes        plus ancienne date iTunes/Apple Music de la piste
    G  annee_discogs      plus ancienne année d'un « master » Discogs
    H  annee_wikidata     date de publication (P577) de l'entité chanson
    I  annee_musicbrainz  first-release-date MusicBrainz (via ISRC)
    J  controverse        ✅ concorde / ⚠️ divergence / ❔ aucune source

Usage :
    .venv/bin/python tools/verifier_dates.py [--limit N]

Le jeton Discogs et le contact sont lus dans choses.txt (non commité).
Les réponses sont mises en cache dans tools/.date-cache.json : une reprise
après interruption ne refait pas les appels déjà réussis.
"""

import argparse
import json
import re
import shutil
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import openpyxl
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parent.parent
XLSX = ROOT / "graphisme" / "canciones.xlsx"
BACKUP = ROOT / "graphisme" / "canciones.avant-dates.xlsx"
CACHE_FILE = ROOT / "tools" / ".date-cache.json"
CREDS_FILE = ROOT / "choses.txt"
TIMEOUT = 25
WORKERS = 3

# Segments de titre derrière un « - » à ignorer : versions, remasters, lives…
NOISE_SUBSTRINGS = (
    "remast", "remix", "unplugged", "acoustic", "acustic", "karaoke",
    "instrumental", "salsa", "spanish", "espanol", "english", "deluxe",
    "bonus", "radio", "version", "versi", "mix", "edit", "en vivo", "live",
    "mtv", "reggaeton", "acapella", "acapela", "editada", "extended",
)
FEAT = re.compile(r"\s*[\(\[]\s*(feat\.?|with|con|ft\.?)\s*[^\)\]]*?[\)\]]", re.I)
SONG_CLASSES = {"Q7366", "Q1345566", "Q207592"}  # chanson, single, composition


# --------------------------------------------------------------------------
# Accès réseau avec limite de débit par service
# --------------------------------------------------------------------------

def load_creds():
    values = {}
    if CREDS_FILE.is_file():
        for line in CREDS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


CREDS = load_creds()
UA = (
    "LEDY/1.0 (https://github.com/yughcnerfyrgna/LEDY; "
    f"contact: {CREDS.get('LEDY_CONTACT', 'non fourni')})"
)
DISCOGS_TOKEN = CREDS.get("DISCOGS_TOKEN", "")

_gates = {name: threading.Lock() for name in ("deezer", "itunes", "discogs", "wikidata", "musicbrainz")}
_last_call = {name: 0.0 for name in _gates}
PACE = {"deezer": 1.0, "itunes": 0.4, "wikidata": 0.3, "discogs": 1.1, "musicbrainz": 1.1}


def fetch_json(service, url, extra_headers=None):
    """GET JSON, en respectant le débit propre à chaque service."""
    with _gates[service]:
        wait = _last_call[service] + PACE[service] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[service] = time.monotonic()
        headers = {"User-Agent": UA}
        if extra_headers:
            headers.update(extra_headers)
        request = Request(url, headers=headers)
        with urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))


# --------------------------------------------------------------------------
# Normalisation et appariement titre / artiste
# --------------------------------------------------------------------------

def norm(text):
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text.lower())
    return text.strip()


NOISE_SUBSTRINGS = tuple(norm(s) for s in (
    "remast", "remix", "unplugged", "acoustic", "acustic", "karaoke",
    "instrumental", "salsa", "spanish", "espanol", "english", "deluxe",
    "bonus", "radio", "version", "versi", "mix", "edit", "en vivo", "live",
    "mtv", "reggaeton", "acapella", "acapela", "editada", "extended",
))


def clean_title(title):
    """Supprime (feat…) et les segments « - Remaster / - Live / … »."""
    title = FEAT.sub(" ", title)
    title = title.replace("’", "'")
    segments = [s.strip(" '\"") for s in re.split(r"\s+-\s+", title)]
    if not segments or not segments[0]:
        return title.strip()
    kept = [segments[0]]
    for segment in segments[1:]:
        if not segment:
            continue
        n = norm(segment)
        if any(word in n for word in NOISE_SUBSTRINGS):
            continue
        kept.append(segment)
    return " ".join(kept).strip()


# Vocabulaire trop générique pour l'appariement d'artiste : un seul token
# commun suffit actuellement, donc éliminer les mots passe-partout.
ARTIST_STOPWORDS = {
    "alejandro", "bueno", "buena", "cruz", "de", "del", "dj", "el",
    "juan", "la", "las", "los", "martin", "rey", "reina", "rosa",
    "santa", "santo", "santos", "the", "vida", "vives", "y",
}


def artist_match(doc_artist, other_artist):
    doc_tokens = {
        t for t in norm(doc_artist).split()
        if len(t) >= 4 and t not in ARTIST_STOPWORDS
    }
    other_tokens = {
        t for t in norm(other_artist).split()
        if len(t) >= 4 and t not in ARTIST_STOPWORDS
    }
    common = doc_tokens & other_tokens
    if not common:
        return False
    if len(common) >= 2:
        return True
    # Un seul token commun : l'accepter s'il est distinctif (≥ 5 lettres)
    # ou s'il forme à lui seul l'identité d'un des deux côtés (ex. un
    # duo contre un de ses membres).
    token = next(iter(common))
    return len(token) >= 5 or len(doc_tokens) == 1 or len(other_tokens) == 1


def titles_match(doc_title, other_title):
    a, b = norm(doc_title), norm(other_title)
    if not a or not b:
        return False
    if a == b:
        return True
    ta = [t for t in a.split() if len(t) >= 3]
    tb = [t for t in b.split() if len(t) >= 3]
    if not ta or not tb:
        return False
    short, long = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(short) <= 2:
        return len(short) >= 2 and set(short) <= set(long)
    inter = set(ta) & set(tb)
    return len(inter) >= 2 and len(inter) >= 0.5 * min(len(ta), len(tb))


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------

def deezer_isrc(artist, title):
    data = fetch_json(
        "deezer",
        "https://api.deezer.com/search?q=" + quote(f"{artist} {title}") + "&limit=25",
    )
    for item in data.get("data", []):
        if not artist_match(artist, (item.get("artist") or {}).get("name", "")):
            continue
        if not titles_match(title, item.get("title", "")):
            continue
        if item.get("isrc"):
            return item["isrc"]
    return ""


def itunes_year(artist, title):
    data = fetch_json(
        "itunes",
        "https://itunes.apple.com/search?term=" + quote(f"{artist} {title}")
        + "&entity=song&limit=25",
    )
    years = []
    for item in data.get("results", []):
        if not artist_match(artist, item.get("artistName", "")):
            continue
        track = re.sub(r"\((feat|with|ft)[^)]*\)", "", item.get("trackName", ""))
        if not titles_match(title, track):
            continue
        year = (item.get("releaseDate") or "")[:4]
        # 1900 est la valeur « inconnue » d'iTunes ; au-delà de 2027, bruit.
        if year.isdigit() and 1950 <= int(year) <= 2027:
            years.append(int(year))
    return min(years) if years else None


def discogs_year(artist, title):
    if not DISCOGS_TOKEN:
        return None
    data = fetch_json(
        "discogs",
        "https://api.discogs.com/database/search?type=master&q="
        + quote(f"{artist} {title}") + f"&token={DISCOGS_TOKEN}",
    )
    years = []
    for item in data.get("results", []):
        parts = (item.get("title") or "").split(" - ")
        head, rest = parts[0], " ".join(parts[1:])
        if not artist_match(artist, head):
            continue
        # Le master doit porter la chanson, sinon c'est une autre œuvre
        # (album, compilation) qui contrefait la réponse.
        if rest and not titles_match(title, rest):
            continue
        # L'API renvoie l'année en chaîne de caractères (ou absente).
        year = item.get("year")
        if isinstance(year, str) and year.isdigit() and 1900 < int(year) < 2100:
            years.append(int(year))
    return min(years) if years else None


def wd_years(entity, property_id):
    years = []
    for claim in entity.get("claims", {}).get(property_id, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(value, dict):
            stamp = value.get("time", "")
        else:
            stamp = ""
        year = stamp[1:5]
        if year.isdigit():
            years.append(int(year))
    return years


def wd_labels(qid):
    data = fetch_json(
        "wikidata",
        "https://www.wikidata.org/w/api.php?action=wbgetentities&ids="
        + qid + "&props=labels&languages=en%7Ces%7Cfr&format=json",
    )
    labels = data.get("entities", {}).get(qid, {}).get("labels", {})
    return " ".join(v.get("value", "") for v in labels.values())


def wikidata_year(artist, title):
    candidates, seen = [], set()
    for language in ("en", "es"):
        data = fetch_json(
            "wikidata",
            "https://www.wikidata.org/w/api.php?action=wbsearchentities&search="
            + quote(title) + f"&language={language}&type=item&format=json&limit=10",
        )
        for hit in data.get("search", []):
            qid = hit.get("id", "")
            if qid.startswith("Q") and qid not in seen:
                seen.add(qid)
                candidates.append(qid)
    for qid in candidates[:6]:
        try:
            data = fetch_json("wikidata", f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")
        except (HTTPError, URLError, TimeoutError, ValueError):
            continue
        entity = data.get("entities", {}).get(qid)
        if not entity:
            continue
        types = set()
        for claim in entity.get("claims", {}).get("P31", []):
            value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
            types.add(value.get("id", ""))
        if not (types & SONG_CLASSES):
            continue
        performers = []
        for claim in entity.get("claims", {}).get("P175", []):
            value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
            if value.get("id"):
                performers.append(value["id"])
        if performers:
            if not any(artist_match(artist, wd_labels(p)) for p in performers[:3]):
                continue
        else:
            descriptions = entity.get("descriptions", {})
            merged = " ".join(v.get("value", "") for v in descriptions.values() if isinstance(v, dict))
            if not artist_match(artist, merged):
                continue
        years = wd_years(entity, "P577")
        if years:
            return min(years)
    return None


def musicbrainz_year(isrc):
    data = fetch_json(
        "musicbrainz", f"https://musicbrainz.org/ws/2/isrc/{isrc}?fmt=json"
    )
    years = []
    for recording in data.get("recordings", []):
        year = (recording.get("first-release-date") or "")[:4]
        if year.isdigit():
            years.append(int(year))
    return min(years) if years else None


def musicbrainz_alive():
    try:
        fetch_json(
            "musicbrainz",
            "https://musicbrainz.org/ws/2/recording?query=recording:%22never%20gonna%22&limit=1&fmt=json",
        )
        return True
    except (HTTPError, URLError, TimeoutError, ValueError):
        return False


# --------------------------------------------------------------------------
# Cache et traitement
# --------------------------------------------------------------------------

_cache_lock = threading.Lock()
STATS = {"errors": 0}


def cache_load():
    if CACHE_FILE.is_file():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


CACHE = cache_load()


def cache_flush():
    with _cache_lock:
        CACHE_FILE.write_text(json.dumps(CACHE, ensure_ascii=False), encoding="utf-8")


def lookup(key, fn, *args):
    with _cache_lock:
        if key in CACHE:
            return CACHE[key]
    try:
        value = fn(*args)
    except (HTTPError, URLError, TimeoutError, ConnectionError, ValueError, json.JSONDecodeError):
        with _cache_lock:
            STATS["errors"] += 1
        return None
    with _cache_lock:
        CACHE[key] = value
    return value


def build_flag(doc_year, years):
    """Message de la colonne « controverse »."""
    if not years:
        return "❔ aucune source trouvée"
    detail = ", ".join(f"{k}={v}" for k, v in sorted(years.items()))
    spread = max(years.values()) - min(years.values())
    far = {k: v for k, v in years.items() if doc_year and abs(v - doc_year) >= 2}
    if not far and spread < 2:
        return f"✅ concorde ({detail})"
    if spread < 2:
        verdict = max(years.values())
        return f"⚠️ toutes les sources disent {verdict}, document dit {doc_year}"
    return f"⚠️ sources divergent : {detail} (document {doc_year})"


def process_row(item, state):
    row, doc_title, doc_year, artist = item
    match = re.match(r"\d{4}", str(doc_year or ""))
    y_doc = int(match.group()) if match else 0
    title = clean_title(str(doc_title or ""))
    out = {"isrc": "", "itunes": None, "discogs": None, "wikidata": None, "musicbrainz": None}
    if title and artist:
        key = norm(artist) + "::" + norm(title)
        out["isrc"] = lookup("dz::" + key, deezer_isrc, artist, title) or ""
        out["itunes"] = lookup("it::" + key, itunes_year, artist, title)
        out["discogs"] = lookup("dg::" + key, discogs_year, artist, title)
        out["wikidata"] = lookup("wd::" + key, wikidata_year, artist, title)
        if out["isrc"] and state["mb_alive"]:
            out["musicbrainz"] = lookup("mb::" + out["isrc"], musicbrainz_year, out["isrc"])
    with _cache_lock:
        state["done"] += 1
        done = state["done"]
    if done % 50 == 0:
        cache_flush()
    if out["isrc"] and not state["mb_alive"] and done % 60 == 0:
        state["mb_alive"] = musicbrainz_alive()
    print(f"  [{done}]", title, "—", artist, flush=True)
    return row, y_doc, out


def main():
    parser = argparse.ArgumentParser(description="Ajoute des colonnes de vérification de dates.")
    parser.add_argument("--limit", type=int, default=0, help="limiter aux N premières chansons")
    args = parser.parse_args()

    wb = openpyxl.load_workbook(XLSX)
    ws = wb.active
    total = ws.max_row - 1
    items = []
    for i in range(total if not args.limit else min(total, args.limit)):
        row = i + 2
        items.append((
            row,
            ws.cell(row, 1).value or "",
            ws.cell(row, 2).value or "",
            ws.cell(row, 3).value or "",
        ))

    state = {"done": 0, "mb_alive": musicbrainz_alive()}
    print(f"MusicBrainz disponible : {state['mb_alive']}", flush=True)
    print(f"Vérification de {len(items)} chansons ({WORKERS} fils)…", flush=True)

    results = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(process_row, item, state) for item in items]
        for future in as_completed(futures):
            row, y_doc, out = future.result()
            results[row] = (y_doc, out)
    cache_flush()

    # ---- écriture ---------------------------------------------------------
    headers = ["isrc_deezer", "annee_itunes", "annee_discogs", "annee_wikidata",
               "annee_musicbrainz", "controverse"]
    for column, header in enumerate(headers, start=5):
        cell = ws.cell(1, column, header)
        cell.font = Font(bold=True)
    warn_fill = PatternFill(fill_type="solid", start_color="FDE3E3")
    ok_fill = PatternFill(fill_type="solid", start_color="E6F6E6")

    counts = {"ok": 0, "warn": 0, "none": 0, "mb": 0}
    warned = []
    for row, (y_doc, out) in sorted(results.items()):
        years = {k: out[k] for k in ("itunes", "discogs", "wikidata", "musicbrainz") if out.get(k)}
        flag = build_flag(y_doc, years)
        ws.cell(row, 5, out["isrc"])
        ws.cell(row, 6, out["itunes"] or "")
        ws.cell(row, 7, out["discogs"] or "")
        ws.cell(row, 8, out["wikidata"] or "")
        ws.cell(row, 9, out["musicbrainz"] or "")
        cell = ws.cell(row, 10, flag)
        if flag.startswith("⚠️"):
            cell.fill = warn_fill
            counts["warn"] += 1
            warned.append((row, y_doc, years))
        elif flag.startswith("✅"):
            cell.fill = ok_fill
            counts["ok"] += 1
        else:
            counts["none"] += 1
        if out.get("musicbrainz"):
            counts["mb"] += 1

    widths = {"E": 15, "F": 13, "G": 14, "H": 15, "I": 17, "J": 78}
    for column, width in widths.items():
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "A2"

    if not BACKUP.is_file():
        shutil.copy2(XLSX, BACKUP)
    wb.save(XLSX)

    print(f"\nErreurs réseau (non mises en cache) : {STATS['errors']}")
    print(f"MusicBrainz trouvé pour {counts['mb']} pistes")
    print(f"Résultat : {counts['ok']} ✅ / {counts['warn']} ⚠️ / {counts['none']} ❔")
    print("\n--- Chansons à vérifier ---")
    for row, y_doc, years in warned:
        print(f"ligne {row}  document {y_doc}  sources {years}")
    print(f"\nSauvegardé : {XLSX}")
    print(f"Copie originale : {BACKUP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
