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

Le dossier `web/` est entièrement statique, **mais** la résolution fiable des
extraits exige le proxy `api/spotify-preview.js` (voir « Comment ça marche »).
Sans lui, l'app refuse de jouer plutôt que de risquer une mauvaise chanson.

| Hébergeur | Commande | Proxy |
|---|---|---|
| **Vercel** | voir la démarche ci-dessous | ✅ inclus (`api/`) |
| Netlify Drop / GitHub Pages / SFTP statique | glisser-déposer ou pousser `web/` | ❌ résolution stricte uniquement |

Sur iPhone : **Partager → Sur l'écran d'accueil** pour l'utiliser en plein écran comme une app.

### Déployer sur Vercel (démarche complète)

Vercel héberge le site **et** exécute le proxy (`api/spotify-preview.js`,
déjà au bon format). HTTPS est automatique — la caméra fonctionne donc
directement. Le plan gratuit (« Hobby ») suffit largement pour un jeu.

**Préparation (une seule fois)**

1. Créer un compte gratuit sur <https://vercel.com/signup> (connexion GitHub
   ou courriel ; aucun numéro de carte requis).
2. Installer la CLI (une seule fois) :

   ```bash
   npm install -g vercel
   # ou, sans installation globale :
   npx vercel@latest
   ```

**Déploiement**

3. Depuis la racine du dépôt, déployer le dossier `web/` :

   ```bash
   cd web
   vercel
   ```

   À la première exécution, la CLI pose quelques questions :

   | Question | Réponse |
   |---|---|
   | Set up and deploy? | `Y` |
   | Which scope? | votre compte |
   | Link to existing project? | `N` |
   | Project name | `exitoster` (ou autre) |
   | In which directory is your code located? | `./` (on est déjà dans `web/`) |

   > **Important** : déployer depuis `web/`, pas depuis la racine du dépôt.
   > Le projet contient `tools/`, `listes/`, `graphisme/`… qui n'ont rien à
   > faire en ligne, et `vercel.json` (la configuration du proxy) est dans
   > `web/`.

4. La CLI affiche une URL d'aperçu (`https://exitoster-xxxx.vercel.app`).
   Vérifier le proxy avant d'aller plus loin :

   ```bash
   curl "https://exitoster-xxxx.vercel.app/api/spotify-preview?id=4cOdK2wGLETKBW3PvgPWqT"
   # → {"previewUrl":"https://p.scdn.co/mp3-preview/…","title":"Never Gonna Give You Up","artist":"Rick Astley"}
   ```

   Si la réponse contient `previewUrl`, `title` et `artist`, tout est en place.

5. Mettre en production :

   ```bash
   vercel --prod
   ```

   L'URL de production (`https://exitoster.vercel.app` ou le domaine lié)
   sert alors l'app avec le proxy actif.

**Mises à jour**

Chaque `vercel --prod` depuis `web/` publie la version courante. Alternative
sans CLI : connecter le dépôt GitHub une fois sur <https://vercel.com/new>
(en réglant **Root Directory** sur `web`) — chaque `git push` redéploie
automatiquement.

**Vérification finale sur iPhone**

6. Ouvrir l'URL de production dans Safari, scanner un code QR : l'extrait
   doit jouer immédiatement. « Partager → Sur l'écran d'accueil » installe
   l'app en plein écran.

**Dépannage**

| Symptôme | Cause probable |
|---|---|
| « Extrait non confirmé » au scan | le proxy ne répond pas : vérifier l'URL `curl` de l'étape 4 |
| 404 sur `/api/spotify-preview` | déploiement fait depuis la racine du dépôt au lieu de `web/` |
| `502 Spotify a refusé la requête` | blocage temporaire côté Spotify : réessayer, le cache amortit |
| La caméra ne s'ouvre pas | l'URL doit être en `https://` (automatique sur Vercel) |

## Comment ça marche

```mermaid
flowchart TD
    A[Scan QR] --> B{Source reconnue ?}
    B -- non --> E[Message avec le contenu lu]
    B -- Spotify --> C[Proxy Spotify<br/>requis]
    C -- trouvé --> F[Lecture de l'extrait exact]
    C -- absent --> D[oEmbed → titre seul]
    D --> G[Deezer + iTunes]
    G -- résultat confirmé --> F
    G -- aucun confirmé --> X[Refus :<br/>extrait non confirmé]
    B -- Deezer --> I[API Deezer JSONP]
    I --> F
    F --> J[MediaSession<br/>titre neutre ♪]
```

1. Le code QR est décodé avec `BarcodeDetector` (Android/Chrome) ou `jsQR` (repli universel).
2. La source est identifiée :

   | Format du QR | Traitement |
   |---|---|
   | `open.spotify.com/track/{id}` | proxy Spotify (extrait exact), sinon replis validés |
   | `spotify:track:{id}` | idem |
   | `deezer.com/track/{id}` | extrait Deezer direct (l'ID est exact par définition) |
   | `deezer.com/album/{id}` | première piste de l'album |
   | `link.deezer.com/s/{code}` | lien court, résolu si le CORS le permet |
   | `spotify.link/{code}` | lien court, résolu si le CORS le permet |

3. **Le proxy Spotify est la source primaire.** La page embed publique de
   Spotify donne en un seul appel l'extrait officiel de 30 s **plus le titre
   et l'artiste** de la piste. L'extrait renvoyé est donc celui de la piste
   scannée, par définition.
4. **Sans proxy, aucun repli aveugle.** oEmbed ne donne que le titre, jamais
   l'artiste : sans artiste de référence, aucun résultat Deezer/iTunes ne
   peut être confirmé, et l'app affiche « Extrait non confirmé » au lieu de
   jouer une autre chanson (bug documenté dans [BUG-QR-CHANSON.md](BUG-QR-CHANSON.md)).
5. **Replis validés** (réservés à un futur mode sans proxy) : recherche
   Deezer `artist:"X" track:"Y"` puis « titre artiste », iTunes `term` +
   `artist` ; chaque résultat est comparé au titre nettoyé et à l'artiste
   principal avant d'être joué.
6. L'audio est joué par un `<audio>` de la page, et `navigator.mediaSession.metadata` est fixé à `♪` : l'écran verrouillé et le Centre de contrôle n'affichent rien.

## Mode « chanson complète » (prévu)

Le mode extrait (30 s) reste la source par défaut. Un futur mode permettra à
un joueur **abonné Spotify Premium** de s'identifier pour entendre la chanson
entière :

- **Connexion du joueur** : OAuth Spotify (Authorization Code + PKCE) — le
  jeton appartient au *joueur*, jamais au jeu. Le proxy Vercel échangera le
  code d'autorisation ; aucun secret dans le client.
- **Lecture** : Spotify Web Playback SDK — le navigateur du joueur devient
  un appareil Spotify Connect et streame la piste complète.
- **Repli automatique** : si aucun joueur Premium n'est connecté (ou si la
  connexion échoue), l'app retombe sur l'extrait de 30 s décrit ci-dessus.
  Le jeu reste jouable sans aucun compte.
- **Confidentialité du jeu** : le titre et l'artiste restent masqués à
  l'écran ; seuls les métadonnées neutres (`♪`) sont publiées.

Ce mode n'est pas implanté ; la structure de résolution (`resolveSource`)
est déjà prête à l'accueillir.

## Fichiers

| Fichier | Rôle |
|---|---|
| `index.html` | structure de l'interface |
| `styles.css` | thème sombre, zones sûres iOS |
| `app.js` | scan, résolution, lecture, métadonnées |
| `sw.js` | cache hors ligne de la coquille |
| `manifest.webmanifest` | installation sur l'écran d'accueil |
| `vendor/jsQR.js` | décodeur QR (vendorisé, aucun CDN requis) |
| `api/spotify-preview.js` | proxy (Vercel) : extrait + titre + artiste |
| `vercel.json` | réécriture de la route du proxy |

## Limites connues

- **Extraits de 30 s**, pas la chanson complète (sauf futur mode Premium, voir ci-dessus).
- Les URLs d'aperçu (Deezer, iTunes, Spotify) ne sont **pas documentées** : elles peuvent changer sans préavis.
- Certains morceaux n'ont **aucun extrait** disponible.
- **Sans proxy, l'app refuse de jouer** les pistes Spotify dont l'extrait ne peut pas être confirmé — c'est voulu (voir [BUG-QR-CHANSON.md](BUG-QR-CHANSON.md)). Déployez sur Vercel pour la résolution complète (voir « Déployer sur Vercel »).
- **Liens courts** (`link.deezer.com`, `spotify.link`) : ces domaines n'envoient pas d'en-tête CORS, donc la redirection est illisible depuis le navigateur. L'app affiche alors un message demandant le lien complet. Pour les accepter, il faut passer par le proxy serveur.
- Les webviews Instagram/Facebook n'ont pas accès à la caméra : ouvrir dans Safari ou Chrome.
- iOS peut bloquer la lecture automatique : le premier appui sur un bouton déverrouille l'audio, et le bouton ▶ sert de secours.
- L'index iTunes est partiel pour la musique latine récente : certains extraits n'existent que sur Deezer.
