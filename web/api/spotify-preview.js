/**
 * Proxy optionnel : extrait l'URL d'aperçu Spotify côté serveur.
 *
 * La page open.spotify.com/embed/track/{id} n'envoie pas d'en-tête CORS,
 * donc le navigateur ne peut pas la lire. Cette fonction fait la requête
 * côté serveur et renvoie uniquement l'URL de l'extrait.
 *
 * Déploiement : Vercel (dossier /api). Sans ce fichier, l'app se rabat
 * automatiquement sur Deezer puis iTunes.
 */

const TRACK_ID = /^[A-Za-z0-9]{22}$/;
const NEXT_DATA = /<script id="__NEXT_DATA__" type="application\/json">([\s\S]*?)<\/script>/;

export default async function handler(request, response) {
  const id = new URL(request.url, "http://localhost").searchParams.get("id");

  if (!id || !TRACK_ID.test(id)) {
    response.status(400).json({ error: "Identifiant de piste invalide." });
    return;
  }

  try {
    const upstream = await fetch(`https://open.spotify.com/embed/track/${id}`, {
      headers: {
        "User-Agent":
          "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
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

    response.setHeader("Cache-Control", "public, max-age=3600");
    response.status(200).json({ previewUrl });
  } catch {
    response.status(500).json({ error: "Erreur serveur." });
  }
}
