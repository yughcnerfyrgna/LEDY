# Bug : ce n'est pas la bonne chanson qui joue au scan

**Date :** 2026-12-29 · **Statut :** ✅ corrigé (voir « Correctif appliqué » plus bas)
**Application concernée :** `web/` (Exitoster)

## Symptôme

Parfois, au scan d'un code QR, ce n'est pas la bonne chanson qui joue. Pourtant,
quand on ouvre le même code avec la caméra de l'iPhone (qui l'ouvre directement
dans Spotify), la bonne chanson se lance.

**Le QR n'est pas en cause.** Il encode l'URL Spotify exacte, par exemple
`https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT`, et elle est
toujours correcte : c'est ce que confirme l'ouverture directe dans Spotify.

## Cause racine

L'app ne lit pas l'audio de Spotify (impossible hors de l'app Spotify). Elle
résout un *extrait* de 30 s par cette chaîne :

```
QR → ID Spotify → [proxy Vercel ?] → oEmbed (titre SEUL) → recherche Deezer → iTunes
                                            ↓
                        L'ARTISTE EST PERDU ICI
```

1. `parseTrackSource` ([app.js](app.js)) extrait l'identifiant Spotify du QR —
   cette étape est fiable.
2. `spotifyPreview` ([app.js:325](app.js)) tente le proxy Vercel
   ([api/spotify-preview.js](api/spotify-preview.js)), qui renvoie l'extrait
   **exact** de Spotify. S'il est actif, tout va bien.
3. Sans proxy (hébergement statique, Netlify, GitHub Pages…), `fetchTitle`
   ([app.js:181](app.js)) appelle l'oEmbed Spotify, qui ne renvoie
   **que le titre**, jamais l'artiste (vérifié : le JSON complet ne contient
   ni `artist` ni `subtitle`).
4. `deezerPreview` ([app.js:210](app.js)) cherche alors sur Deezer avec le
   titre seul et `limit=1`, puis joue **aveuglément le premier résultat**,
   quel que soit l'artiste. `itunesPreview` ([app.js:288](app.js)) fait la
   même chose : premier résultat, artiste ignoré.

Or Spotify identifie la chanson par **titre + artiste**. En jetant l'artiste,
l'app transforme une recherche exacte en loterie : n'importe quelle version
d'un titre homonyme peut gagner.

## Preuve (40 titres réels des listes du projet)

Recherche « titre seul, `limit=1` » — ce que fait l'app — sur un échantillon
des 733 URLs de [listes/](../listes). 4 écarts graves et 3 bénins :

| QR scanne (chanson réelle) | Ce que l'app joue (résultat Deezer n°1) |
|---|---|
| « Un Año » (Reik/Sech…) | ❌ **« Cantares de Navidad » — Los Hispanos** |
| « Liza Love » | ❌ **« love the rain » — Lisa** (titre différent en plus !) |
| « Boquita de Caramelo » | ❌ **« Amanecido » — Cumbia All Stars** |
| « Sigue Sin Mí » | ⚠️ même titre, autre interprétation que le QR |
| « Loco (Tu Forma de Ser) » | ⚠️ version studio/live ≠ version du QR |
| « Yo Perreo Sola - Remix » | ⚠️ variante d'édition |

Le taux d'erreur grave est d'environ **8 % de l'échantillon** ; il grimpe pour
les titres très repris (« Amiga », « Sola », « Vive », « Perros », « Aún » :
jusqu'à 4 artistes différents pour un même titre dans les listes).

## Pourquoi « ça marche dans la caméra »

La caméra de l'iPhone ouvre l'URL **telle quelle** dans Spotify, qui utilise
l'identifiant du QR : c'est la bonne chanson par définition. Le bug n'existe
que dans la chaîne *QR → extrait audio* de l'app web.

## Correctif proposé

Réintroduire l'artiste dans la résolution, puis comparer avant de jouer :

1. **Artiste au proxy.** [api/spotify-preview.js](api/spotify-preview.js)
   lit déjà l'entité embed (`entity.audioPreview.url`) : renvoyer aussi
   `entity.artists` et `entity.name`.
2. **Artiste via l'embed côté client.** Sans proxy, remplacer oEmbed par une
   lecture de la page d'intégration — bloquée par CORS, donc en pratique :
   garder oEmbed pour le titre et **contraindre la recherche Deezer avec
   l'artiste quand on l'a** (proxy), sinon :
3. **Filtres Deezer exacts.** Chercher `artist:"X" track:"Y"` au lieu du
   titre brut, et valider le résultat avec `normalize()`
   ([app.js:277](app.js)) : `normalize(titre_Deezer) === normalize(titre_oEmbed)`.
4. **iTunes : même exigence.** Conserver le test d'égalité `exact`
   (déjà écrit, [app.js:299-301](app.js)) mais le rendre bloquant : si aucun
   résultat ne correspond, afficher « Aucun extrait disponible » plutôt que
   de jouer une autre chanson.

Autrement dit : **ne jamais jouer un résultat dont le titre ne correspond pas
exactement** à celui de la piste scannée — une fausse note silencieuse vaut
mieux qu'une mauvaise chanson.

## Fichiers impliqués

| Fichier | Rôle dans le bug |
|---|---|
| [web/app.js](app.js) | `fetchTitle`, `deezerPreview`, `itunesPreview`, `resolveSpotifyPreview` |
| [web/api/spotify-preview.js](api/spotify-preview.js) | proxy : donne l'extrait exact + artistes (à enrichir) |
| [web/README.md](README.md) | à mettre à jour (section « Comment ça marche ») |

## Correctif appliqué (2026-12-29)

**Principe : ne jamais jouer un résultat non confirmé.**

1. **Proxy enrichi** ([api/spotify-preview.js](api/spotify-preview.js)) :
   renvoie désormais `previewUrl` **+ `title` + `artist`** lus dans la même
   page embed (aucun appel supplémentaire), avec cache mémoire d'une heure.
   L'extrait Spotify est celui de la piste scannée, par définition : c'est la
   source primaire, sans validation nécessaire.
2. **Validation stricte côté client** ([app.js](app.js)) : nouvelle fonction
   `matchesTrack()` — un résultat Deezer/iTunes n'est joué que si le titre
   nettoyé **et** l'artiste principal correspondent à la piste scannée.
   - Titre : comparaison par tokens après `cleanTitle()`, en ignorant les
     mots d'édition (« salsa version », « en vivo », « with… ») — Spotify
     écrit « X - Salsa Version », Deezer « X (Salsa Version) » ou
     « X Salsa Version » : même piste.
   - Artiste : comparaison sur l'**artiste principal** (« Bad Bunny &
     Bomba Estéreo » → « Bad Bunny »), insensible aux accents.
3. **Recherche Deezer en deux temps** : filtre strict
   `artist:"X" track:"Y"` (capricieux sur la ponctuation), puis repli
   « titre artiste » ; la validation stricte s'applique aux deux.
4. **iTunes** : `term` + `artist` (paramètres distincts de l'API), même
   validation bloquante.
5. **Sans proxy** : oEmbed ne donne que le titre — sans artiste de référence,
   aucun résultat ne peut être confirmé, donc l'app **refuse de jouer** et
   affiche un message clair. C'est le comportement strict demandé : une
   fausse note silencieuse vaut mieux qu'une mauvaise chanson.

### Mesures (échantillons réels des listes du projet)

| Test | Résultat |
|---|---|
| 30 pistes (Top 50 Colombia, Salsa, Reggaeton) via le proxy | 30/30 extraits exacts |
| Mêmes 30 pistes, repli Deezer validé | 30/30 confirmés |
| Mêmes 30 pistes, repli iTunes validé | 25/30 (index iTunes partiel, refus sans faux positif) |
| « Suave » (Luis Miguel) — l'ancienne app jouait « Suavemente » (Elvis Crespo) | ✅ bon extrait |
| Paires inexistantes (titre inventé, artiste fantôme, sans artiste) | ✅ refusées |

### Déploiement

Le correctif n'est effectif que si le proxy répond : déployer sur **Vercel**
(`vercel --prod` depuis `web/`, déjà prêt — démarche complète dans le
[README](README.md)). En hébergement statique pur (SFTP, GitHub Pages),
l'app reste utilisable mais refuse les extraits non confirmables.
