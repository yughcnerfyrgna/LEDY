/**
 * Proxy optionnel : extrait l'URL d'aperçu Spotify côté serveur.
 *
 * La page open.spotify.com/embed/track/{id} n'envoie pas d'en-tête CORS,
 * donc le navigateur ne peut pas la lire. Cette fonction fait la requête
 * côté serveur et renvoie l'URL de l'extrait **plus le titre et l'artiste**
 * de la piste : l'app s'en sert pour valider les résultats des replis
 * Deezer/iTunes (voir BUG-QR-CHANSON.md).
 *
 * Déploiement : Vercel (dossier /api, voir README « Déployer sur Vercel »).
 * Sans ce fichier, l'app se rabat automatiquement sur Deezer puis iTunes —
 * mais sans artiste de référence, elle refuse alors de jouer un résultat
 * non confirmé.
 */

const TRACK_ID = /^[A-Za-z0-9]{22}$/;
const NEXT_DATA = /<script id="__NEXT_DATA__" type="application\/json">([\s\S]*?)<\/script>/;

const UA =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " +
  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36";

// Cache mémoire : la page embed est stable, inutile de la recharger à chaque scan.
const CACHE_TTL = 3600 * 1000;
const cache = new Map();

function readCache(id) {
  const entry = cache.get(id);
  if (!entry) return null;
  if (Date.now() - entry.at > CACHE_TTL) {
    cache.delete(id);
    return null;
  }
  return entry.value;
}

function writeCache(id, value) {
  if (cache.size > 500) cache.clear();
  cache.set(id, { at: Date.now(), value });
}

export default async function handler(request, response) {
  const id = new URL(request.url, "http://localhost").searchParams.get("id");

  if (!id || !TRACK_ID.test(id)) {
    response.status(400).json({ error: "Identifiant de piste invalide." });
    return;
  }

  const cached = readCache(id);
  if (cached) {
    response.setHeader("Cache-Control", "public, max-age=3600");
    response.status(cached.status).json(cached.body);
    return;
  }

  try {
    const upstream = await fetch(`https://open.spotify.com/embed/track/${id}`, {
      headers: {
        "User-Agent": UA,
        "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8",
      },
    });

    if (!upstream.ok) {
      response.status(502).json({ error: "Spotify a refusé la requête." });
      return;
    }

    const html = await upstream.text();
    const match = html.match(NEXT_DATA);

    if (!match) {
      response.status(404).json({ error: "Aucun extrait disponible." });
      return;
    }

    const page = JSON.parse(match[1]);
    const entity = page?.props?.pageProps?.state?.data?.entity;
    const previewUrl = entity?.audioPreview?.url;

    if (typeof previewUrl !== "string" || !previewUrl.startsWith("https://")) {
      response.status(404).json({ error: "Aucun extrait disponible." });
      return;
    }

    const body = {
      previewUrl,
      title: (entity.name || entity.title || "").trim(),
      artist: ((entity.artists || [])[0] || {}).name || "",
    };

    writeCache(id, { status: 200, body });
    response.setHeader("Cache-Control", "public, max-age=3600");
    response.status(200).json(body);
  } catch {
    response.status(500).json({ error: "Erreur serveur." });
  }
}
