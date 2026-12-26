
## l'app 

Dossier Exitoster

`source .venv/bin/activate`

`cd web && python3 -m http.server 8765`

Uploader via Transmit

## PLaylist to liste 

`python3 tools/spotify-playlist-urls.py "https://open.spotify.com/playlist/37i9dQZF1DX7SeoIaFyTmA"`


## Générer les cartes chanson

### Faire les paires qr/texte

Le fichier chansons.txt contient les lien vers l'url spotify de chaque chanson. Un lien par ligne. Pas d'espace, rien.

`.venv/bin/python tools/make-qr.py --file tools/chansons.txt --jobs 8`

### Make Excel

`python3 make_excel.py`

Prend les chansons dans 'canciones' et les met dans un Excel

### Faire les cartes png

`python3 tools/make_cards.py canciones -o cartes.pdf`

Les paires qr/texte sont dans le dossier 'canciones'

