# Dates canoniques — guide pour les éditions futures du jeu

Ce document rassemble ce qui a été appris en décembre 2026 lors de la
vérification des dates de l'édition « Canciones » (300 chansons latines),
pour ne pas recommencer les mêmes erreurs ni refaire les mêmes découvertes.

## 1. Le problème : les dates Spotify sont des dates d'édition

Spotify (embed comme API Web) expose `album.release_date` : la date de sortie
de **cette édition** — pas la date de création de la chanson. Concrètement :

| Cas | Le lien Spotify pointe vers… | Date affichée |
|---|---|---|
| Compilation | « 100 Hits Latino » | année de la compilation |
| Remaster | « Remastered 2025 » | année du remaster |
| Remix / radio edit | version dérivée | année du remix |
| Réédition numérique | re-dépot digital | année du re-dépot |

Exemples réels détectés sur l'édition 2026 :

- « Bemba Colorá » (Celia Cruz) : Spotify disait **2025**, vrai ≈ **1966**.
- « Abran Paso » (Ismael Miranda) : Spotify **2024** (remaster), vrai **1971**.
- « Los Hombres No Deben Llorar » (King Clave) : Spotify **2022**, vrai **1974**.
- « El Cantante » (Héctor Lavoe) : Spotify **2013** (compilation), vrai **1969**.

Sur 300 cartes : **102 étaient inexactes** (34 %), 57 par un écart ≥ 5 ans.

**Règle n° 1 : ne jamais faire imprimer des cartes sans passer
`tools/verifier_dates.py` d'abord.**

## 2. Quelle date viser : la première publication de l'enregistrement

Trois dates coexistent :

1. **L'œuvre** (la composition) ;
2. **L'enregistrement** (cette version précise, avec ses reprises/remix) ;
3. **L'édition** (ce que donne Spotify).

Pour des cartes de jeu, la bonne date est **la première parution de
l'enregistrement** : « Imagine » → 1971, même si le lien QR pointe vers un
remaster 2011. Un remix ou un feat. est un cas à juger humainement, source
par source (voir règle de décision ci-dessous).

## 3. Les sources : hiérarchie, jetons et pièges techniques

| Source | Jeton requis | Couverture constatée | Apporte | Pièges |
|---|---|---|---|---|
| **Deezer** | aucun | 94 % (282/300) | **ISRC** de la piste | la clé de tout : gratuite, sans auth |
| **iTunes / Apple** | aucun | 90 % | `releaseDate` par piste | `1900` = « inconnu » (à filtrer < 1950) ; dates de remasters récents |
| **Discogs** (master) | token perso | 47 % | année de l'édition **originale** | `year` est une **chaîne**, pas un entier ; confondre l'album et la chanson |
| **MusicBrainz** | aucun (UA obligatoire) | 18–53 % selon charge serveur | `first-release-date` (date canonique véritable) | souvent **503** ; 1 req/s ; `inc=recordings` interdit sur `/isrc` |
| **Wikidata** | aucun | 4 % (11/300) | P577 (date de publication) | quasi vide sur le répertoire latin |
| **Spotify API Web** | **inutilisable** | — | `external_ids.isrc`, `album_type` | **403 : exige un compte Premium** du propriétaire de l'app |

Points clés :

- **Pas besoin de Spotify.** L'ISRC nécessaire au recoupement s'obtient
  gratuitement via l'API de recherche Deezer. Créer une app Spotify et passer
  par l'OAuth est une perte de temps si le compte propriétaire n'est pas
  Premium (erreur réelle : `Active premium subscription required`).
- **L'ISRC est la clé de jointure** : unique par enregistrement, il relie
  Deezer → MusicBrainz sans ambiguïté de titre.
- MusicBrainz est la source la plus propre conceptuellement, mais ses
  serveurs saturent : on l'interroge en opportuniste avec cache, et on
  relance le script quelques heures plus tard pour combler la colonne.

## 4. Autorisations à aller chercher (checklist)

Seulement **deux choses**, valables pour toutes les éditions :

1. **Un token Discogs** — gratuit : <https://www.discogs.com/settings/developers>,
   « Generate new token ».
2. **Un courriel de contact** — obligatoire dans le `User-Agent` de
   MusicBrainz (politesse d'usage : le serveur répond mieux et ne bloque pas).

Les mettre dans `choses.txt` à la racine (déjà dans `.gitignore`) :

```
LEDY_CONTACT=prenom@courriel
DISCOGS_TOKEN=xxxxxxxx
```

Pas besoin de : Spotify OAuth (Premium obligatoire), clé Genius, etc.

## 5. Règles d'appariement — les faux positifs rencontrés

### 5.1 Nettoyage des titres

Avant toute recherche, retirer du titre :

- `(feat. …)`, `(with …)` et variants crochets ;
- les segments après ` - ` contenant : *remaster, remix, unplugged, acoustic,
  karaoke, instrumental, salsa, spanish, deluxe, radio, version, mix, edit,
  live, en vivo, MTV, reggaeton, acapella, extended*.

« Bemba Colorá - Remastered 2025 » → chercher « Bemba Colorá ».
Sans ce nettoyage, toutes les recherches échouent (0 résultat).

### 5.2 Stopwords d'artistes

Un seul token commun suffit à déclarer deux artistes identiques — donc
« Rauw Alejandro » matchait « **Alejandro** Montiel » (titre *Desesperados*
de 2026, faux positif réel observé, Δ = 5 ans d'erreur sur la carte).

Mots exclus de la comparaison (liste dans `ARTIST_STOPWORDS`) :
`alejandro, cruz, martin, rey, reina, rosa, santa, santo, santos, vida, vives,
the, el, la, los, las, de, del, y, dj…`

Règle finale validée (16/16 tests) :

- ≥ 2 tokens communs distincts → match ;
- 1 seul token commun → accepté seulement s'il fait **≥ 5 lettres**, ou s'il
  constitue à lui seul l'identité d'un des deux côtés (cas duo → membre).

### 5.3 Valeurs sentinelles

- iTunes : `releaseDate` = `1900` signifie « inconnu » → filtrer toute année
  `< 1950` (et `> 2027` pour couvrir l'année en cours + 1).
- Discogs : `year` arrive en **chaîne** (`"1997"`). Un `isinstance(year, int)`
  rejette silencieusement 100 % des résultats — bug réel qui a coûté une
  passe complète.

## 6. Règle de décision de la colonne « controverse »

Pour chaque chanson, après collecte :

- **✅ concorde** : toutes les sources à ± 1 an du document → rien à faire.
- **⚠️ divergence** : au moins une source s'écarte de ≥ 2 ans → **jugement
  humain obligatoire**. La référence proposée = année où ≥ 2 sources
  concordent, sinon la plus ancienne.
- **❔ aucune source** : probablement correct mais invérifiable automatiquement.

La machine **propose**, l'humain **décide**. Aucune source n'est fiable à
100 % : c'est le croisement qui fait la preuve, et la relecture humaine qui
fait la correction.

## 7. Processus recommandé pour une édition future

1. Construire les playlists et générer les cartes
   (`spotify-playlist-urls.py` puis `make-qr.py` / `make_cards_json.py`).
2. Produire le fichier Excel des cartes (`make_excel.py`).
3. **Lancer `tools/verifier_dates.py` AVANT impression** —
   `.venv/bin/python tools/verifier_dates.py`
4. Relancer 1–2 fois sur les jours suivants pour laisser MusicBrainz
   compléter (le cache rend chaque relance quasi gratuite).
5. Trier par la colonne `controverse`, corriger **à la main** les ⚠️ en
   s'aidant des colonnes de dates (vérifier en ligne sur
   MusicBrainz/Discogs pour les cas litigieux).
6. Corriger les cartes concernées, re-générer, puis imprimer.
7. Archiver l'Excel vérifié : il sert aussi de registre pour le futur.

Colonnes ajoutées par le script (E→J) : `isrc_deezer`, `annee_itunes`,
`annee_discogs`, `annee_wikidata`, `annee_musicbrainz`, `controverse`.
Sauvegarde automatique de l'original en `*.avant-dates.xlsx`.

## 8. Ce que l'outil fait seul / ne fait pas

**Fait seul** : débit par service (Deezer 1 s, Discogs 1,1 s, iTunes 0,4 s,
MusicBrainz 1,1 s), cache persistant (`tools/.date-cache.json`), reprise
après interruption, détection de disponibilité MusicBrainz en cours de run,
filtrages des sentinelles, coloration ✅/⚠️.

**Ne fait pas** : la décision finale. Ne corrige pas l'Excel source.
Ne remplace pas la relecture humaine des ⚠️.

## 9. Chiffres observés (édition 2026, 300 chansons latines)

À garder en tête pour calibrer les attentes d'une prochaine édition :

- année Spotify fausse dans **~1 cas sur 3** ;
- ISRC Deezer trouvé : **94 %** ; iTunes : **90 %** ; Discogs : **47 %** ;
  Wikidata : **4 %** ;
- écart médian des cartes fausses : 8–15 ans ; maximum observé : 59 ans
  (Bemba Colorá).

## 10. Leçons diverses (petites, mais qui font perdre une heure chacune)

- L'`ISRC` via l'API MusicBrainz : ne **pas** passer `inc=recordings`
  (réponse 400 « not a valid inc parameter for the isrc resource ») ;
  sans paramètre, la réponse contient déjà les enregistrements.
- User-Agent avec courriel obligatoire pour MusicBrainz, sinon ralentissement
  consenti puis blocage.
- Wikidata : l'endpoint SPARQL refuse les UA vides (403) ; l'API
  `Special:EntityData/{QID}.json` et `wbsearchentities` fonctionnent bien.
- Deezer ne demande rien du tout : parfait pour du script jetable.
- Toujours tester le type réel d'un champ d'API sur un exemple avant d'écrire
  le filtre (cf. `year` Discogs en chaîne).
- Sauvegarder l'Excel **avant** écriture (`*.avant-dates.xlsx`) et purger les
  clés de cache correspondant à un changement de logique (des réponses justes
  peuvent être mises en cache avec un filtre faux, et survivre au correctif).
