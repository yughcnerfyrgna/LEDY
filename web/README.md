# Exitoster

Scannez le code QR d'une chanson Spotify et écoutez-la **sans jamais voir son nom ni son artiste**.

Webapp autonome : aucun compte développeur, aucun App Store, fonctionne sur iPhone et Android.

## Démarrage

Environnement Python local (une seule fois, depuis la racine du dépôt) :

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Puis lancer le serveur :

```bash
.venv/bin/python -m http.server 8765 --directory web
```

Ou, sans venv, si `python3` suffit :

```bash
cd web
python3 -m http.server 8765
```

Puis ouvrez <http://localhost:8765>.

> La caméra exige un contexte sécurisé. `localhost` est accepté ; en production il faut du **HTTPS**.

## Déploiement

Le dossier `web/` est entièrement statique.

| Hébergeur | Commande |
|---|---|
| Netlify Drop | glisser-déposer `web/` sur <https://app.netlify.com/drop> |
| GitHub Pages | pousser `web/` sur une branche `gh-pages` |
| Vercel | `vercel --prod` depuis `web/` (active aussi le proxy Spotify) |

Sur iPhone : **Partager → Sur l'écran d'accueil** pour l'utiliser en plein écran comme une app.

## Comment ça marche

```mermaid
flowchart TD
    A[Scan QR] --> B{Source reconnue ?}
    B -- non --> E[Message avec le contenu lu]
    B -- Spotify --> C[Proxy Spotify<br/>optionnel]
    C -- trouvé --> F[Lecture]
    C -- absent --> D[oEmbed → titre]
    D --> G[Deezer JSONP]
    G -- trouvé --> F
    G -- absent --> H[iTunes Search]
    H --> F
    B -- Deezer --> I[API Deezer JSONP]
    I --> F
    F --> J[MediaSession<br/>titre neutre ♪]
```

1. Le code QR est décodé avec `BarcodeDetector` (Android/Chrome) ou `jsQR` (repli universel).
2. La source est identifiée :

   | Format du QR | Traitement |
   |---|---|
   | `open.spotify.com/track/{id}` | extrait Spotify, sinon Deezer, sinon iTunes |
   | `spotify:track:{id}` | idem |
   | `deezer.com/track/{id}` | extrait Deezer direct |
   | `deezer.com/album/{id}` | première piste de l'album |
   | `link.deezer.com/s/{code}` | lien court, résolu si le CORS le permet |
   | `spotify.link/{code}` | lien court, résolu si le CORS le permet |

3. L'audio est joué par un `<audio>` de la page, et `navigator.mediaSession.metadata` est fixé à `♪` : l'écran verrouillé et le Centre de contrôle n'affichent rien.

## Fichiers

| Fichier | Rôle |
|---|---|
| `index.html` | structure de l'interface |
| `styles.css` | thème sombre, zones sûres iOS |
| `app.js` | scan, résolution, lecture, métadonnées |
| `sw.js` | cache hors ligne de la coquille |
| `manifest.webmanifest` | installation sur l'écran d'accueil |
| `vendor/jsQR.js` | décodeur QR (vendorisé, aucun CDN requis) |
| `api/spotify-preview.js` | proxy optionnel (Vercel) |
| `vercel.json` | réécriture de la route du proxy |

## Limites connues

- **Extraits de 30 s**, pas la chanson complète. Aucune API publique ne permet de lire un morceau Spotify entier hors de l'app Spotify.
- Les URLs d'aperçu (Deezer, iTunes, Spotify) ne sont **pas documentées** : elles peuvent changer sans préavis.
- Certains morceaux n'ont **aucun extrait** disponible.
- **Liens courts** (`link.deezer.com`, `spotify.link`) : ces domaines n'envoient pas d'en-tête CORS, donc la redirection est illisible depuis le navigateur. L'app affiche alors un message demandant le lien complet. Pour les accepter, il faut passer par le proxy serveur.
- Les webviews Instagram/Facebook n'ont pas accès à la caméra : ouvrir dans Safari ou Chrome.
- iOS peut bloquer la lecture automatique : le premier appui sur un bouton déverrouille l'audio, et le bouton ▶ sert de secours.
- Le proxy Spotify est un contournement de l'absence de CORS ; sans lui, Deezer et iTunes prennent le relais.
