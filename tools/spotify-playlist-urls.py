#!/usr/bin/env python3
"""Écrit les URLs des chansons d'une playlist Spotify dans un fichier .txt.

Une URL par ligne, rien d'autre. Le fichier porte le nom de la playlist.

    python3 tools/spotify-playlist-urls.py https://open.spotify.com/playlist/37i9dQZF1DX7SeoIaFyTmA

Aucune dépendance externe : uniquement la bibliothèque standard.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
TOKEN_URL = "https://open.spotify.com/embed/api/token"
PLAYLIST_URL = "https://spclient.wg.spotify.com/playlist/v2/playlist/{playlist_id}"
EMBED_URL = "https://open.spotify.com/embed/playlist/{playlist_id}"
TRACK_URL = "https://open.spotify.com/track/{track_id}"

PLAYLIST_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")
PLAYLIST_PATH_RE = re.compile(r"/playlist/([0-9A-Za-z]{22})")
TRACK_URI_RE = re.compile(r"^spotify:track:([0-9A-Za-z]{22})$")


class SpotifyError(RuntimeError):
    pass


# --- HTTP -------------------------------------------------------------------


def http_get(url: str, headers: dict[str, str] | None = None, retries: int = 3) -> bytes:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    request_headers.update(headers or {})

    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            with urlopen(Request(url, headers=request_headers), timeout=30) as response:
                return response.read()
        except HTTPError as error:
            if error.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                last_error = error
                continue
            raise SpotifyError(f"HTTP {error.code} pour {url}") from error
        except URLError as error:
            last_error = error
            if attempt < retries - 1:
                continue
            raise SpotifyError(f"Connexion impossible à {url} : {error.reason}") from error

    raise SpotifyError(f"Échec de la requête {url} : {last_error}")


def fetch_anonymous_token() -> str:
    payload = json.loads(http_get(TOKEN_URL).decode("utf-8"))
    token = payload.get("accessToken")
    if not token:
        raise SpotifyError("Jeton anonyme Spotify indisponible.")
    return token


# --- Protobuf minimal -------------------------------------------------------


def _read_varint(buffer: bytes, position: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if position >= len(buffer):
            raise ValueError("varint tronqué")
        byte = buffer[position]
        position += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, position
        shift += 7
        if shift > 63:
            raise ValueError("varint trop long")


def _iter_fields(buffer: bytes):
    position = 0
    while position < len(buffer):
        key, position = _read_varint(buffer, position)
        field_number, wire_type = key >> 3, key & 0x7
        if wire_type == 0:
            value, position = _read_varint(buffer, position)
            yield field_number, wire_type, value
        elif wire_type == 2:
            length, position = _read_varint(buffer, position)
            end = position + length
            if end > len(buffer):
                raise ValueError("champ tronqué")
            yield field_number, wire_type, buffer[position:end]
            position = end
        elif wire_type == 5:
            position += 4
        elif wire_type == 1:
            position += 8
        else:
            raise ValueError(f"type de champ inconnu : {wire_type}")


def _first_bytes(fields, number: int) -> bytes | None:
    for field_number, wire_type, value in fields:
        if field_number == number and wire_type == 2:
            return value
    return None


def parse_playlist_protobuf(data: bytes) -> tuple[str | None, list[str]]:
    """Retourne (nom de la playlist, URIs des pistes) depuis la réponse playlist/v2."""
    fields = list(_iter_fields(data))

    name = None
    metadata = _first_bytes(fields, 3)
    if metadata:
        raw_name = _first_bytes(list(_iter_fields(metadata)), 1)
        if raw_name:
            name = raw_name.decode("utf-8", "replace")

    uris: list[str] = []
    contents = _first_bytes(fields, 5)
    if contents:
        for field_number, wire_type, value in _iter_fields(contents):
            if field_number != 3 or wire_type != 2:
                continue
            uri = _first_bytes(list(_iter_fields(value)), 1)
            if uri:
                uris.append(uri.decode("utf-8", "replace"))

    return name, uris


# --- Récupération -----------------------------------------------------------


def parse_playlist_id(value: str) -> str:
    value = value.strip()
    if value.startswith("spotify:playlist:"):
        candidate = value.rsplit(":", 1)[-1]
    else:
        match = PLAYLIST_PATH_RE.search(value)
        candidate = match.group(1) if match else value

    if not PLAYLIST_ID_RE.match(candidate):
        raise SpotifyError(f"URL ou identifiant de playlist invalide : {value}")
    return candidate


def fetch_playlist(playlist_id: str) -> tuple[str | None, list[str], bool]:
    """Retourne (nom, URIs, liste complète ?)."""
    try:
        token = fetch_anonymous_token()
        data = http_get(
            PLAYLIST_URL.format(playlist_id=playlist_id),
            headers={"Authorization": f"Bearer {token}"},
        )
        name, uris = parse_playlist_protobuf(data)
        if uris:
            return name, uris, True
    except (SpotifyError, ValueError) as error:
        print(f"  API interne indisponible ({error}), repli sur la page embed.", file=sys.stderr)

    return (*fetch_playlist_from_embed(playlist_id), False)


def fetch_playlist_from_embed(playlist_id: str) -> tuple[str | None, list[str]]:
    html = http_get(EMBED_URL.format(playlist_id=playlist_id)).decode("utf-8", "replace")
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S
    )
    if not match:
        raise SpotifyError("Impossible de lire la playlist (page embed illisible).")

    page_props = json.loads(match.group(1)).get("props", {}).get("pageProps", {})
    entity = (page_props.get("state") or {}).get("data", {}).get("entity")
    if not entity:
        raise SpotifyError("Playlist introuvable ou non publique.")

    name = entity.get("name") or entity.get("title")
    uris = [track["uri"] for track in entity.get("trackList") or [] if track.get("uri")]
    return name, uris


def track_urls(uris: list[str], unique: bool) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for uri in uris:
        match = TRACK_URI_RE.match(uri)
        if not match:
            continue  # piste locale, épisode de podcast, etc.
        track_id = match.group(1)
        if unique:
            if track_id in seen:
                continue
            seen.add(track_id)
        urls.append(TRACK_URL.format(track_id=track_id))
    return urls


# --- Sortie -----------------------------------------------------------------


def safe_filename(name: str | None, fallback: str) -> str:
    cleaned = unicodedata.normalize("NFC", name or "").strip()
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-")
    if cleaned.lower().endswith(".txt"):
        cleaned = cleaned[:-4].rstrip(" .-")
    if not cleaned:
        cleaned = fallback
    return f"{cleaned[:120].rstrip(' .-')}.txt"


def write_urls(urls: list[str], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(urls) + "\n", encoding="utf-8", newline="\n")


def process(target: str, out_dir: Path, unique: bool, to_stdout: bool) -> Path | None:
    playlist_id = parse_playlist_id(target)
    print(f"Playlist {playlist_id}…", file=sys.stderr)

    name, uris, complete = fetch_playlist(playlist_id)
    urls = track_urls(uris, unique)

    if not urls:
        raise SpotifyError("Aucune piste trouvée dans cette playlist.")
    if not complete:
        print(
            "  Attention : seules les 100 premières pistes sont accessibles via le repli.",
            file=sys.stderr,
        )

    if to_stdout:
        print("\n".join(urls))
        return None

    destination = out_dir / safe_filename(name, playlist_id)
    write_urls(urls, destination)
    print(f"  {len(urls)} URL → {destination}", file=sys.stderr)
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Écrit les URLs des chansons d'une playlist Spotify dans un fichier .txt "
        "(une URL par ligne, nommé d'après la playlist).",
    )
    parser.add_argument("playlists", nargs="+", metavar="URL", help="URL ou ID de playlist Spotify")
    parser.add_argument(
        "-o", "--out", default=".", metavar="DOSSIER", help="dossier de sortie (défaut : .)"
    )
    parser.add_argument(
        "--unique", action="store_true", help="supprimer les doublons en gardant le premier"
    )
    parser.add_argument(
        "--stdout", action="store_true", help="afficher les URLs au lieu d'écrire un fichier"
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out).expanduser()
    failures = 0
    for target in args.playlists:
        try:
            process(target, out_dir, args.unique, args.stdout)
        except SpotifyError as error:
            print(f"Erreur : {error}", file=sys.stderr)
            failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
