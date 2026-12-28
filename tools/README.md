# Générer des codes QR pour Exitoster

## ⚠️ Avant d'imprimer : vérifier les dates

Les dates fournies par Spotify sont celles de l'**édition** (compilation,
remaster, remix), pas celles de la chanson : ~1 carte sur 3 était fausse
sur l'édition 2026. Passer `verifier_dates.py` et lire
[`DATES-CANONIQUES.md`](../DATES-CANONIQUES.md) **avant toute impression** :

```bash
.venv/bin/python tools/verifier_dates.py   # ajoute les colonnes de contrôle
# relancer 1-2 fois les jours suivants : MusicBrainz complète au fil de l'eau
```

## Règle d'or

Le QR doit contenir **l'URL complète de la piste**, pas un lien de partage raccourci.

| ✅ Accepté | ❌ Refusé |
|---|---|
| `https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT` | `https://spotify.link/abc123` |
| `https://www.deezer.com/track/3135556` | `https://link.deezer.com/s/xyz` |
| `https://www.deezer.com/album/302127` | `https://deezer.page.link/xyz` |

Les liens courts ne peuvent pas être résolus dans le navigateur : ces domaines n'envoient pas d'en-tête CORS, donc la redirection est illisible. L'app affiche alors un message d'erreur explicite.

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Vérification automatique des QR (bibliothèque système, hors venv)
brew install zbar
```

## Méthode 1 — l'outil du projet (recommandé)

```bash
.venv/bin/python tools/make-qr.py <url> [<url> ...]
.venv/bin/python tools/make-qr.py --file urls.txt [--jobs 8] [--out dossier]
```

Pour chaque chanson, l'outil crée un dossier dans `canciones/` contenant le
code QR et un fichier texte avec les métadonnées :

```
canciones/rick-astley-never-gonna-give-you-up/
├── qr.png      # code QR de l'URL
└── info.txt    # titre, artiste, année, lien
```

```text
Titre : Never Gonna Give You Up
Artiste : Rick Astley
Année : 1987
Lien : https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT
```

Le nom du dossier est dérivé de l'artiste et du titre. Relancer la même URL
réutilise le dossier existant au lieu d'en créer un doublon.

### Variante JSON — `make_cards_json.py`

`tools/make_cards_json.py` est une copie de `make-qr.py` qui écrit les
métadonnées dans `info.json` au lieu de `info.txt` :

```bash
.venv/bin/python tools/make_cards_json.py --file urls.txt --jobs 8
```

```json
{
  "titre": "Never Gonna Give You Up",
  "artiste": "Rick Astley",
  "annee": "1987",
  "lien": "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"
}
```

Les dossiers existants qui ne contiennent qu'un `info.txt` sont reconnus : le
lien y est relu pour réutiliser le dossier, puis un `info.json` y est ajouté.
`make-qr.py` reste inchangé et continue d'écrire `info.txt`.

### Exemples

```bash
# URL complète (paramètres de suivi retirés automatiquement)
.venv/bin/python tools/make-qr.py \
  "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT?si=abc123"

# Identifiant nu
.venv/bin/python tools/make-qr.py 4cOdK2wGLETKBW3PvgPWqT

# Deezer (piste ou album)
.venv/bin/python tools/make-qr.py https://www.deezer.com/fr/track/3135556
.venv/bin/python tools/make-qr.py https://www.deezer.com/album/302127
```

### Génération par lot

Créez un fichier texte avec une URL par ligne (les lignes vides et celles
commençant par `#` sont ignorées), puis :

```bash
.venv/bin/python tools/make-qr.py --file mes-chansons.txt --jobs 8
```

`--jobs` règle le nombre de générations en parallèle (défaut : 4). Les
doublons dans la liste sont éliminés automatiquement.

Sortie :

```
✓ canciones/rick-astley-never-gonna-give-you-up
  Never Gonna Give You Up — Rick Astley (1987)
  Vérification : OK
✓ canciones/daft-punk-harder-better-faster-stronger
  Harder, Better, Faster, Stronger — Daft Punk (2001)
  Vérification : OK

2/2 génération(s) réussie(s) → /…/canciones
```

La vérification relit le PNG produit et le compare au contenu attendu. Elle
signale `ÉCHEC` si le QR est illisible ou si le contenu diffère. Le code de
sortie vaut `1` dès qu'une entrée échoue, ce qui permet d'enchaîner les lots
dans un script.

Si les métadonnées sont indisponibles (réseau, page modifiée), le QR est
quand même généré et `info.txt` indique `Inconnu` pour les champs manquants.

## Extraire les URLs d'une playlist Spotify

`tools/spotify-playlist-urls.py` transforme une playlist en liste d'URLs de
pistes, directement utilisable avec `make-qr.py --file`.

```bash
python3 tools/spotify-playlist-urls.py "https://open.spotify.com/playlist/37i9dQZF1DX7SeoIaFyTmA"
# → Salsa Classics.txt
```

Le fichier ne contient que les URLs, une par ligne, sans métadonnées. Son nom
est celui de la playlist (caractères interdits remplacés par `-`).

| Option | Effet |
|---|---|
| `-o DOSSIER` | dossier de sortie (défaut : `.`) |
| `--unique` | supprime les doublons en gardant la première occurrence |
| `--stdout` | affiche les URLs au lieu d'écrire un fichier |

Plusieurs playlists peuvent être passées d'un coup. L'identifiant nu
(`37i9dQZF1DX7SeoIaFyTmA`) et l'URI `spotify:playlist:…` sont aussi acceptés.

Aucune dépendance : le script utilise l'API interne de Spotify avec un jeton
anonyme, ce qui donne la liste complète (testé sur une playlist de 10 000
pistes). Si cette API échoue, il se replie sur la page *embed*, limitée aux
100 premières pistes ; un avertissement le signale. Les pistes locales
(« Not Available on Spotify ») et les épisodes sont ignorés.

```bash
# Playlist → QR, en deux commandes
python3 tools/spotify-playlist-urls.py "https://open.spotify.com/playlist/…" -o tools
.venv/bin/python tools/make-qr.py --file "tools/Salsa Classics.txt" --jobs 8
```

## Méthode 2 — récupérer l'URL complète depuis un lien court

1. Ouvrir le lien court dans un navigateur.
2. Attendre la redirection vers `open.spotify.com/track/…` ou `deezer.com/track/…`.
3. Copier l'URL de la barre d'adresse.
4. La passer à `make-qr.py`.

## Méthode 3 — en ligne

N'importe quel générateur convient, à condition de coller l'URL complète :

- <https://www.qr-code-generator.com>
- <https://api.qrserver.com/v1/create-qr-code/?size=400x400&data=URL_ENCODÉE>

## Réglages qui garantissent la lisibilité

| Paramètre | Valeur | Pourquoi |
|---|---|---|
| Correction d'erreur | **M (15 %)** | tolère les reflets et l'angle de la caméra |
| Zone de silence | **4 modules** | minimum du standard ISO 18004 ; sans elle, beaucoup de lecteurs échouent |
| Taille | **≥ 300 px** | en dessous, la caméra manque de détails |
| Contraste | noir sur blanc | jamais de QR clair sur fond sombre |
| Format | PNG ou SVG | le JPEG crée des artefacts qui brouillent les modules |

## Vérifier un QR avant de l'imprimer

```bash
brew install zbar
.venv/bin/pip install -r requirements.txt
.venv/bin/python tools/make-qr.py <lien>   # affiche « Vérification : OK »
```

Ou simplement : scanner le QR avec l'app. Si elle affiche le contenu lu dans le message d'erreur, c'est que le décodage fonctionne et que le problème vient du lien, pas du QR.

## Erreurs fréquentes

| Symptôme | Cause |
|---|---|
| « ne contient pas de lien musical : « https://spotify.link/… » » | lien court → utiliser l'URL complète |
| « Lien Deezer non reconnu » | URL d'album ou de playlist au lieu d'une piste |
| Le QR ne se scanne pas du tout | trop petit, pas de zone de silence, ou contraste insuffisant |
| Le QR se scanne mais rien ne joue | morceau sans extrait disponible (30 s) |
