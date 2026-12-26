#!/usr/bin/env python3
"""
Génère, pour chaque URL de piste, un code QR et un fichier JSON associés.

Chaque chanson obtient son propre dossier dans « canciones/ » :

    canciones/rick-astley-never-gonna-give-you-up/
        qr.png      -> code QR de l'URL
        info.json   -> titre, artiste, année, lien

Usage :
    python3 tools/make_cards_json.py <url> [<url> ...]
    python3 tools/make_cards_json.py --file urls.txt
    python3 tools/make_cards_json.py --file urls.txt --jobs 8

Exemples :
    python3 tools/make_cards_json.py https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT
    python3 tools/make_cards_json.py 4cOdK2wGLETKBW3PvgPWqT
    python3 tools/make_cards_json.py https://www.deezer.com/track/3135556
    python3 tools/make_cards_json.py --file mes-chansons.txt --out canciones

Le fichier de liste contient une URL par ligne ; les lignes vides et celles
commençant par « # » sont ignorées.

Les dossiers existants qui ne contiennent qu'un « info.txt » sont reconnus
(le lien y est relu) puis complétés par un « info.json ».
"""

import argparse
import json
import re
import sys
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import qrcode
from qrcode.constants import ERROR_CORRECT_M

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "canciones"

SPOTIFY_ID = re.compile(r"^[A-Za-z0-9]{22}$")
DEEZER_ID = re.compile(r"^\d+$")
NEXT_DATA = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">([\s\S]*?)</script>'
)
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
TIMEOUT = 15


# --------------------------------------------------------------------------
# Normalisation de l'entrée
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    url: str
    service: str  # "spotify" | "deezer"
    kind: str  # "track" | "album"
    id: str


def _host(url: str) -> str:
    match = re.match(r"^https?://([^/]+)", url)
    return match.group(1).lower() if match else ""


def parse_source(value: str) -> Source:
    """Normalise une entrée en URL canonique acceptée par l'app."""
    value = value.strip()

    if value.startswith("spotify:track:"):
        track_id = value[len("spotify:track:"):]
        if not SPOTIFY_ID.match(track_id):
            raise ValueError(f"identifiant Spotify invalide : {track_id!r}")
        return Source(f"https://open.spotify.com/track/{track_id}", "spotify", "track", track_id)

    if value.startswith("deezer:track:"):
        track_id = value[len("deezer:track:"):]
        if not DEEZER_ID.match(track_id):
            raise ValueError(f"identifiant Deezer invalide : {track_id!r}")
        return Source(f"https://www.deezer.com/track/{track_id}", "deezer", "track", track_id)

    # Identifiant nu
    if SPOTIFY_ID.match(value):
        return Source(f"https://open.spotify.com/track/{value}", "spotify", "track", value)
    if DEEZER_ID.match(value):
        return Source(f"https://www.deezer.com/track/{value}", "deezer", "track", value)

    if not value.startswith(("http://", "https://")):
        raise ValueError("entrez une URL complète ou un identifiant de piste")

    # Liens courts : illisibles depuis le navigateur (pas de CORS).
    if re.search(r"(^|\.)(spotify\.link|spotify\.app\.link)$", _host(value)):
        raise ValueError(
            "lien court Spotify : ouvrez-le dans un navigateur, puis copiez "
            "l'URL complète open.spotify.com/track/…"
        )
    if re.search(r"(^|\.)(link\.deezer\.com|deezer\.page\.link)$", _host(value)):
        raise ValueError(
            "lien court Deezer : ouvrez-le dans un navigateur, puis copiez "
            "l'URL complète deezer.com/track/…"
        )

    # Retire les paramètres de suivi et les préfixes de langue.
    value = re.sub(r"[?#].*$", "", value)
    value = re.sub(r"/(intl-[a-z]{2}|[a-z]{2}(-[a-z]{2})?)/", "/", value)

    host = _host(value)
    if re.search(r"(^|\.)spotify\.com$", host):
        service = "spotify"
    elif re.search(r"(^|\.)deezer\.com$", host):
        service = "deezer"
    else:
        raise ValueError("domaine non reconnu : utilisez Spotify ou Deezer")

    match = re.search(r"/(track|album)/([^/]+)", value)
    if not match:
        raise ValueError("URL sans piste ni album : utilisez /track/… ou /album/…")

    kind, item_id = match.group(1), match.group(2)
    pattern = SPOTIFY_ID if service == "spotify" else DEEZER_ID
    if not pattern.match(item_id):
        raise ValueError(f"identifiant {service} invalide : {item_id!r}")

    return Source(f"https://{host}/{kind}/{item_id}", service, kind, item_id)


def canonical(value: str) -> str:
    """URL canonique d'une entrée (compatibilité avec l'ancienne API)."""
    return parse_source(value).url


# --------------------------------------------------------------------------
# Métadonnées
# --------------------------------------------------------------------------


@dataclass
class Metadata:
    title: str = ""
    artist: str = ""
    year: str = ""


def _get(url: str, *, as_json: bool = False) -> str | dict:
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8",
        },
    )
    with urlopen(request, timeout=TIMEOUT) as response:
        payload = response.read()
    if as_json:
        return json.loads(payload.decode("utf-8"))
    return payload.decode("utf-8", "replace")


def _spotify_first_track_year(entity: dict) -> str:
    """Année de sortie d'un album, lue sur sa première piste."""
    tracks = entity.get("trackList") or []
    if not tracks:
        return ""

    uri = tracks[0].get("uri") or ""
    track_id = uri.rsplit(":", 1)[-1]
    if not SPOTIFY_ID.match(track_id):
        return ""

    try:
        html = _get(f"https://open.spotify.com/embed/track/{track_id}")
        match = NEXT_DATA.search(html)
        if not match:
            return ""
        page = json.loads(match.group(1))
        track = (
            page.get("props", {})
            .get("pageProps", {})
            .get("state", {})
            .get("data", {})
            .get("entity")
            or {}
        )
        iso = (track.get("releaseDate") or {}).get("isoString") or ""
        return iso[:4]
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError):
        return ""


def _spotify_metadata(source: Source) -> Metadata:
    """Titre, artiste et année depuis la page d'intégration Spotify."""
    try:
        html = _get(f"https://open.spotify.com/embed/{source.kind}/{source.id}")
        match = NEXT_DATA.search(html)
        if match:
            page = json.loads(match.group(1))
            entity = (
                page.get("props", {})
                .get("pageProps", {})
                .get("state", {})
                .get("data", {})
                .get("entity")
                or {}
            )
            artists = entity.get("artists") or []
            iso = (entity.get("releaseDate") or {}).get("isoString") or ""
            meta = Metadata(
                title=(entity.get("name") or entity.get("title") or "").strip(),
                artist=(
                    (artists[0].get("name") or "").strip()
                    if artists
                    else (entity.get("subtitle") or "").strip()
                ),
                year=iso[:4],
            )
            # Les albums n'exposent pas leur date : on prend celle de la 1re piste.
            if meta.title and not meta.year and source.kind == "album":
                meta.year = _spotify_first_track_year(entity)
            if meta.title:
                return meta
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError):
        pass

    # Repli : oEmbed ne donne que le titre.
    data = _get(
        f"https://open.spotify.com/oembed?url={quote(source.url, safe='')}",
        as_json=True,
    )
    title = data.get("title") if isinstance(data, dict) else ""
    return Metadata(title=(title or "").strip())


def _deezer_metadata(source: Source) -> Metadata:
    data = _get(f"https://api.deezer.com/{source.kind}/{source.id}", as_json=True)
    if not isinstance(data, dict) or data.get("error"):
        raise ValueError("piste Deezer introuvable")

    return Metadata(
        title=(data.get("title") or "").strip(),
        artist=((data.get("artist") or {}).get("name") or "").strip(),
        year=(data.get("release_date") or "")[:4],
    )


def fetch_metadata(source: Source) -> Metadata:
    """Récupère les métadonnées ; renvoie des champs vides en cas d'échec."""
    try:
        if source.service == "spotify":
            return _spotify_metadata(source)
        return _deezer_metadata(source)
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError):
        return Metadata()


# --------------------------------------------------------------------------
# Génération
# --------------------------------------------------------------------------


def slugify(text: str, fallback: str = "chanson") -> str:
    text = unicodedata.normalize("NFD", text)
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:80].strip("-") or fallback


def build_qr(url: str, path: Path) -> None:
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=10,
        border=4,  # zone de silence : 4 modules, minimum du standard
    )
    qr.add_data(url)
    qr.make(fit=True)
    qr.make_image(fill_color="black", back_color="white").save(path)


def verify(path: Path, expected: str) -> str:
    """
    Décode le PNG produit et compare au contenu attendu.
    Renvoie "ok", "echec" ou "ignore" (décodeur absent).
    """
    try:
        from PIL import Image
        from pyzbar.pyzbar import decode
    except ImportError:
        return "ignore"

    try:
        result = decode(Image.open(path))
    except Exception:
        return "ignore"

    if not result:
        return "echec"
    return "ok" if result[0].data.decode("utf-8") == expected else "echec"


def write_info(path: Path, meta: Metadata, url: str) -> None:
    """Écrit les métadonnées en JSON (UTF-8, accents lisibles)."""
    data = {
        "titre": meta.title or "Inconnu",
        "artiste": meta.artist or "Inconnu",
        "annee": meta.year or "Inconnue",
        "lien": url,
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def read_info_link(path: Path) -> str:
    """Lien d'un dossier existant, lu dans info.json puis info.txt."""
    info_json = path / "info.json"
    if info_json.is_file():
        try:
            data = json.loads(info_json.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("lien"):
                return str(data["lien"])
        except (OSError, ValueError):
            pass

    info_txt = path / "info.txt"
    if info_txt.is_file():
        for line in info_txt.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition(":")
            if key.strip().lower() == "lien":
                return value.strip()

    return ""


def song_folder(out: Path, meta: Metadata, source: Source) -> Path:
    """Dossier dédié à la chanson, réutilisé si la même URL est régénérée."""
    base = slugify(f"{meta.artist} {meta.title}", fallback=source.id)
    candidate = out / base
    suffix = 2

    while candidate.exists():
        if read_info_link(candidate) == source.url:
            return candidate
        candidate = out / f"{base}-{suffix}"
        suffix += 1

    return candidate


@dataclass
class Result:
    url: str
    folder: Path | None = None
    meta: Metadata | None = None
    error: str = ""
    verification: str = "ignore"


def generate(value: str, out: Path) -> Result:
    try:
        source = parse_source(value)
    except ValueError as error:
        return Result(url=value, error=str(error))

    meta = fetch_metadata(source)
    folder = song_folder(out, meta, source)
    folder.mkdir(parents=True, exist_ok=True)

    qr_path = folder / "qr.png"
    build_qr(source.url, qr_path)
    write_info(folder / "info.json", meta, source.url)

    return Result(
        url=source.url,
        folder=folder,
        meta=meta,
        verification=verify(qr_path, source.url),
    )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def read_list(path: Path) -> list[str]:
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            entries.append(line)
    return entries


def dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for value in values:
        key = value.strip()
        if key and key not in seen:
            seen.add(key)
            unique.append(key)
    return unique


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Génère un code QR et un fichier JSON par chanson.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("urls", nargs="*", help="URL ou identifiant de piste")
    parser.add_argument(
        "-f", "--file", type=Path, help="fichier texte : une URL par ligne"
    )
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"dossier de sortie (défaut : {DEFAULT_OUT})",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=4,
        help="générations en parallèle (défaut : 4)",
    )
    args = parser.parse_args(argv)

    values = list(args.urls)
    if args.file:
        if not args.file.is_file():
            print(f"Erreur : fichier introuvable : {args.file}", file=sys.stderr)
            return 1
        values.extend(read_list(args.file))

    values = dedupe(values)
    if not values:
        parser.print_help()
        return 1

    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    lock = threading.Lock()
    failures = 0

    def run(value: str) -> None:
        nonlocal failures
        result = generate(value, out)
        with lock:
            if result.error:
                failures += 1
                print(f"✗ {value}\n  {result.error}", file=sys.stderr)
                return

            meta = result.meta or Metadata()
            print(f"✓ {result.folder.relative_to(out.parent)}")
            print(
                f"  {meta.title or 'Titre inconnu'} — "
                f"{meta.artist or 'Artiste inconnu'} "
                f"({meta.year or 'année inconnue'})"
            )
            if result.verification == "echec":
                failures += 1
                print("  Vérification : ÉCHEC — le QR ne se relit pas", file=sys.stderr)
            elif result.verification == "ok":
                print("  Vérification : OK")

    workers = max(1, min(args.jobs, len(values)))
    if workers == 1:
        for value in values:
            run(value)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(run, values))

    print(f"\n{len(values) - failures}/{len(values)} génération(s) réussie(s) → {out}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
