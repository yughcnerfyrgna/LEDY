/**
 * Exitoster — scanne un code QR Spotify et joue un extrait audio
 * sans jamais afficher le nom du morceau ni l'artiste.
 */

const $ = (id) => document.getElementById(id);

const els = {
  disc: $("disc"),
  status: $("status"),
  hint: $("hint"),
  scan: $("scan"),
  play: $("play"),
  scanner: $("scanner"),
  video: $("video"),
  close: $("close"),
};

const ICON_PLAY = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
const ICON_PAUSE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';

const SILENT_WAV =
  "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=";

const audio = new Audio();
audio.preload = "auto";

let audioUnlocked = false;
let scanning = false;
let scanStream = null;
let scanFrame = 0;
let hasTrack = false;

/* ------------------------------------------------------------------ */
/* Métadonnées neutres                                                 */
/* ------------------------------------------------------------------ */

function publishNeutralMetadata() {
  if (!("mediaSession" in navigator)) return;

  navigator.mediaSession.metadata = new MediaMetadata({
    title: "♪",
    artist: "",
    album: "",
    artwork: [],
  });

  const handlers = {
    play: () => audio.play().catch(() => {}),
    pause: () => audio.pause(),
    stop: () => {
      audio.pause();
      audio.currentTime = 0;
    },
  };

  for (const [action, handler] of Object.entries(handlers)) {
    try {
      navigator.mediaSession.setActionHandler(action, handler);
    } catch {
      /* action non supportée par ce navigateur */
    }
  }
}

/* ------------------------------------------------------------------ */
/* Déverrouillage audio (iOS exige un geste utilisateur)               */
/* ------------------------------------------------------------------ */

function unlockAudio() {
  if (audioUnlocked) return;
  audioUnlocked = true;

  const probe = new Audio(SILENT_WAV);
  probe.volume = 0;
  probe.play().catch(() => {});
}

/* ------------------------------------------------------------------ */
/* Résolution : code QR -> URL d'extrait                               */
/* ------------------------------------------------------------------ */

/**
 * Analyse le contenu d'un code QR.
 * Renvoie une source de piste, ou null si le contenu n'est pas reconnu.
 *
 * Sources reconnues :
 *   - https://open.spotify.com/track/{id}   (et /intl-xx/track/{id})
 *   - spotify:track:{id}
 *   - https://www.deezer.com/track/{id}     (et /fr/track/{id})
 *   - https://www.deezer.com/album/{id}     (première piste)
 *   - https://link.deezer.com/s/{code}      (lien court, résolu plus tard)
 *   - https://spotify.link/{code}           (lien court, résolu plus tard)
 */
function parseTrackSource(payload) {
  const value = String(payload || "").trim();
  if (!value) return null;

  if (value.startsWith("spotify:track:")) {
    const id = value.slice("spotify:track:".length);
    return isSpotifyId(id) ? { provider: "spotify", id } : null;
  }

  if (value.startsWith("deezer:track:")) {
    const id = value.slice("deezer:track:".length);
    return /^\d+$/.test(id) ? { provider: "deezer", id } : null;
  }

  let url;
  try {
    url = new URL(value);
  } catch {
    return null;
  }

  if (!/^https?:$/.test(url.protocol)) return null;

  const host = url.hostname.toLowerCase();
  const parts = url.pathname.split("/").filter(Boolean);

  // Liens courts : le fournisseur est connu, l'identifiant reste à résoudre.
  if (host === "spotify.link" || host === "spotify.app.link") {
    return { provider: "spotify", shortUrl: url.href };
  }
  if (host === "link.deezer.com" || host === "deezer.page.link") {
    return { provider: "deezer", shortUrl: url.href };
  }

  if (/(^|\.)spotify\.com$/.test(host)) {
    const index = parts.indexOf("track");
    if (index === -1) return null;
    const id = parts[index + 1];
    return isSpotifyId(id) ? { provider: "spotify", id } : null;
  }

  if (/(^|\.)deezer\.com$/.test(host)) {
    const index = parts.findIndex((part) => part === "track" || part === "album");
    if (index === -1) return null;
    const id = parts[index + 1];
    if (!/^\d+$/.test(id || "")) return null;
    return { provider: "deezer", id, kind: parts[index] };
  }

  return null;
}

function isSpotifyId(id) {
  return typeof id === "string" && /^[A-Za-z0-9]{22}$/.test(id);
}

/** Requête JSONP : contourne l'absence de CORS sur api.deezer.com. */
function jsonp(url) {
  return new Promise((resolve, reject) => {
    const name = `dzcb_${Math.random().toString(36).slice(2)}`;
    const script = document.createElement("script");
    const timer = setTimeout(() => fail(new Error("Délai dépassé")), 8000);

    function cleanup() {
      clearTimeout(timer);
      delete window[name];
      script.remove();
    }

    function fail(error) {
      cleanup();
      reject(error);
    }

    window[name] = (data) => {
      cleanup();
      resolve(data);
    };

    script.onerror = () => fail(new Error("Requête Deezer échouée"));
    script.src = `${url}${url.includes("?") ? "&" : "?"}output=jsonp&callback=${name}`;
    document.head.appendChild(script);
  });
}

/** Titre du morceau via oEmbed Spotify (CORS ouvert). */
async function fetchTitle(trackId) {
  const target = `https://open.spotify.com/track/${trackId}`;
  const response = await fetch(
    `https://open.spotify.com/oembed?url=${encodeURIComponent(target)}`
  );
  if (!response.ok) throw new Error("Métadonnées Spotify indisponibles");

  const data = await response.json();
  const title = typeof data.title === "string" ? data.title.trim() : "";
  if (!title) throw new Error("Titre introuvable");
  return title;
}

/**
 * Normalise un texte pour comparaison : minuscules, sans accents,
 * uniquement lettres et chiffres (renvoie une liste de mots).
 */
function normalize(text) {
  return String(text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
}

function sameWords(a, b) {
  const x = normalize(a).join(" ");
  const y = normalize(b).join(" ");
  return x.length > 0 && x === y;
}

/**
 * Retire les suffixes d'édition que les plateformes ajoutent au titre
 * (« - Remastered 2011 », « (Radio Edit) », « - Live », « - En Vivo »…),
 * qui font échouer la recherche Deezer. Même liste de bruit que
 * tools/verifier_dates.py (voir DATES-CANONIQUES.md § 5.1).
 */
function cleanTitle(title) {
  const stripped = String(title || "")
    .replace(/\s*[([][^)\]]*(remaster|remastered|radio edit|live|version|edit|mix|mono|stereo|deluxe|bonus|feat\.?|featuring|with|con|from |remix|unplugged|acoustic|acustic|karaoke|instrumental|en vivo|editada|extended)[^)\]]*[)\]]/gi, "")
    .replace(/\s+-\s+[^-]*(remaster|remastered|radio edit|live|version|edit|mix|mono|stereo|deluxe|bonus|feat\.?|featuring|remix|unplugged|acoustic|acustic|karaoke|instrumental|en vivo|editada|extended)[^-]*$/gi, "")
    .replace(/\s{2,}/g, " ")
    .trim();

  return stripped || String(title || "").trim();
}

/**
 * Artiste principal d'une chaîne multi-artistes (« Bad Bunny & Bomba Estéreo »
 * → « Bad Bunny »). La comparaison d'artiste se fait sur ce premier nom.
 * Pas de séparateur « y »/« et » : ils avalent des noms (« Bunny », « Yandel »).
 */
function leadArtist(name) {
  return String(name || "").split(/\s*(?:&|feat\.?|with|con|,)\s*/i)[0].trim();
}

/**
 * Vérifie qu'un résultat de recherche correspond à la piste scannée :
 * même titre nettoyé, et même artiste principal. C'est le garde-fou du
 * bug « mauvaise chanson » : un résultat non confirmé n'est jamais joué.
 *
 * La comparaison de titre ignore les mots d'édition (« salsa version »,
 * « en vivo »…) : Spotify écrit « X - Salsa Version », Deezer « X (Salsa
 * Version) » ou « X Salsa Version » — c'est la même piste.
 */
const EDITION_NOISE = new Set([
  "remaster", "remastered", "radio", "edit", "live", "version", "editada",
  "mix", "mono", "stereo", "deluxe", "bonus", "feat", "featuring", "remix",
  "unplugged", "acoustic", "acustic", "karaoke", "instrumental", "en", "vivo",
  "mtv", "reggaeton", "acapella", "extended", "salsa", "spanish", "espanol",
  "english",
]);

function titleTokens(title) {
  return normalize(cleanTitle(title)).filter((word) => !EDITION_NOISE.has(word));
}

function sameTitle(a, b) {
  const x = titleTokens(a);
  const y = titleTokens(b);
  return x.length > 0 && x.join(" ") === y.join(" ");
}

function matchesTrack(resultTitle, resultArtist, wantedTitle, wantedArtist) {
  if (!wantedArtist) return false; // sans artiste de référence, aucune validation possible
  if (!sameTitle(resultTitle, wantedTitle)) return false;
  return sameWords(leadArtist(resultArtist), leadArtist(wantedArtist));
}

/**
 * Extrait Deezer validé : cherche la paire (titre, artiste) exacte.
 * 1. recherche stricte `artist:"X" track:"Y"` (capricieuse sur la ponctuation) ;
 * 2. repli « titre artiste » en termes simples ;
 * 3. validation stricte du résultat avant de renvoyer quoi que ce soit.
 * Renvoie null plutôt qu'un résultat non confirmé.
 */
async function deezerPreview(title, artist) {
  const wanted = cleanTitle(title);
  let data = await jsonp(
    `https://api.deezer.com/search?q=${encodeURIComponent(
      `artist:"${artist}" track:"${wanted}"`
    )}&limit=6`
  ).catch(() => null);

  let results = data?.data || [];
  if (!results.length) {
    data = await jsonp(
      `https://api.deezer.com/search?q=${encodeURIComponent(
        `${wanted} ${artist}`
      )}&limit=6`
    ).catch(() => null);
    results = data?.data || [];
  }

  for (const item of results) {
    if (matchesTrack(item.title, item.artist?.name, title, artist)) {
      const preview = item.preview;
      if (typeof preview === "string" && preview.startsWith("https://")) {
        return preview;
      }
    }
  }
  return null;
}

/** Détails d'une piste Deezer par identifiant (JSONP). */
async function deezerTrack(trackId) {
  const data = await jsonp(`https://api.deezer.com/track/${encodeURIComponent(trackId)}`);
  if (!data || data.error) throw new Error("Piste Deezer introuvable.");

  const preview = data.preview;
  if (typeof preview !== "string" || !preview.startsWith("https://")) {
    throw new Error("Aucun extrait audio disponible pour ce morceau.");
  }

  return { previewUrl: preview, title: data.title };
}

/** Première piste d'un album Deezer (JSONP). */
async function deezerAlbum(albumId) {
  const data = await jsonp(`https://api.deezer.com/album/${encodeURIComponent(albumId)}`);
  const track = data?.tracks?.data?.[0];
  if (!track?.id) throw new Error("Album Deezer introuvable.");
  return deezerTrack(track.id);
}

/**
 * Résout un lien court Deezer.
 * link.deezer.com répond en 302 vers l'URL canonique, mais sans CORS :
 * on tente la redirection, sinon on demande à l'utilisateur le lien complet.
 */
async function resolveDeezerShortLink(shortUrl) {
  try {
    const response = await fetch(shortUrl, { redirect: "follow" });
    const finalUrl = response.url;
    const source = parseTrackSource(finalUrl);
    if (source?.id) return source;
  } catch {
    /* CORS bloque la redirection */
  }

  throw new Error(
    "Lien Deezer raccourci non lisible. Utilisez le lien complet « deezer.com/track/… »."
  );
}

/**
 * Résout un lien court Spotify.
 * spotify.link renvoie une page HTML (pas de redirection HTTP) : on y
 * cherche l'URL canonique.
 */
async function resolveSpotifyShortLink(shortUrl) {
  try {
    const response = await fetch(shortUrl, { redirect: "follow" });
    const finalUrl = response.url;
    const direct = parseTrackSource(finalUrl);
    if (direct?.id) return direct;

    const html = await response.text();
    const match = html.match(/https:\/\/open\.spotify\.com\/track\/[A-Za-z0-9]{22}/);
    if (match) {
      const source = parseTrackSource(match[0]);
      if (source?.id) return source;
    }
  } catch {
    /* CORS bloque la lecture */
  }

  throw new Error(
    "Lien Spotify raccourci non lisible. Utilisez le lien complet « open.spotify.com/track/… »."
  );
}

/**
 * Extrait iTunes validé : `term` + `artist` sont des paramètres distincts
 * de l'API, puis validation stricte (titre exact, artiste principal).
 * Renvoie null plutôt qu'un résultat non confirmé.
 */
async function itunesPreview(title, artist) {
  const params = new URLSearchParams({
    term: cleanTitle(title),
    artist,
    entity: "song",
    limit: "15",
    country: "CA",
  });

  const response = await fetch(`https://itunes.apple.com/search?${params}`);
  if (!response.ok) return null;

  const data = await response.json();
  const results = Array.isArray(data.results) ? data.results : [];

  for (const item of results) {
    if (matchesTrack(item.trackName, item.artistName, title, artist)) {
      const preview = item.previewUrl;
      if (typeof preview === "string" && preview.startsWith("https://")) {
        return preview;
      }
    }
  }
  return null;
}

/**
 * Extrait Spotify via le proxy optionnel (api/spotify-preview).
 * Renvoie l'extrait exact **et** les métadonnées (titre, artiste) qui
 * servent à valider les replis. Absent en hébergement statique :
 * on ne sonde qu'une seule fois.
 */
let proxyAvailable = null;

async function spotifyPreview(trackId) {
  if (proxyAvailable === false) return null;

  try {
    const response = await fetch(`./api/spotify-preview?id=${encodeURIComponent(trackId)}`);
    proxyAvailable = response.ok;

    if (!response.ok) return null;

    const data = await response.json();
    const url = data?.previewUrl;
    if (typeof url !== "string" || !url.startsWith("https://")) return null;

    return {
      url,
      title: typeof data.title === "string" ? data.title.trim() : "",
      artist: typeof data.artist === "string" ? data.artist.trim() : "",
    };
  } catch {
    proxyAvailable = false;
    return null;
  }
}

/**
 * Chaîne de résolution pour une piste Spotify.
 *
 * 1. Proxy : l'extrait Spotify est celui de la piste scannée, par
 *    définition — aucune validation nécessaire.
 * 2. Sans proxy : oEmbed ne donne que le titre, jamais l'artiste. Sans
 *    artiste de référence, aucun résultat Deezer/iTunes ne peut être
 *    confirmé : on refuse de jouer plutôt que de risquer une autre
 *    chanson (voir BUG-QR-CHANSON.md).
 *
 * Le mode « chanson complète » (futur) se branchera ici : un joueur
 * Premium s'identifie (OAuth via le proxy), et le Web Playback SDK
 * Spotify remplace l'extrait. Tant qu'aucun joueur n'est connecté,
 * l'extrait de 30 s reste la seule source.
 */
async function resolveSpotifyPreview(trackId) {
  const direct = await spotifyPreview(trackId);
  if (direct) return direct.url;

  const title = await fetchTitle(trackId);

  // Sans artiste de référence, matchesTrack() refuse tout résultat :
  // les deux appels ci-dessous ne peuvent aboutir qu'à un refus.
  const deezer = await deezerPreview(title, "").catch(() => null);
  if (deezer) return deezer;

  const itunes = await itunesPreview(title, "").catch(() => null);
  if (itunes) return itunes;

  throw new Error(
    "Extrait non confirmé pour ce morceau (proxy Spotify absent). " +
      "Déployez l'app sur Vercel pour une résolution fiable (voir README)."
  );
}

/** Résout une source de piste (Spotify ou Deezer) en URL d'extrait. */
async function resolveSource(source) {
  if (source.shortUrl) {
    source =
      source.provider === "deezer"
        ? await resolveDeezerShortLink(source.shortUrl)
        : await resolveSpotifyShortLink(source.shortUrl);
  }

  if (source.provider === "deezer") {
    return source.kind === "album"
      ? (await deezerAlbum(source.id)).previewUrl
      : (await deezerTrack(source.id)).previewUrl;
  }

  return resolveSpotifyPreview(source.id);
}

/* ------------------------------------------------------------------ */
/* Lecture                                                             */
/* ------------------------------------------------------------------ */

async function playSource(source) {
  setStatus("Chargement de l'extrait…");

  try {
    const previewUrl = await resolveSource(source);

    audio.src = previewUrl;
    publishNeutralMetadata();

    await audio.play();

    hasTrack = true;
    els.play.disabled = false;
    els.disc.classList.add("active");
  } catch (error) {
    setStatus(error.message || "Lecture impossible.");
  }
}

function togglePlayback() {
  if (!hasTrack) return;
  if (audio.paused) {
    audio.play().catch(() => setStatus("Lecture bloquée par le navigateur."));
  } else {
    audio.pause();
  }
}

audio.addEventListener("play", () => {
  els.play.innerHTML = ICON_PAUSE;
  els.play.setAttribute("aria-label", "Pause");
  els.disc.classList.add("playing");
  setStatus("Lecture en cours");
});

audio.addEventListener("pause", () => {
  els.play.innerHTML = ICON_PLAY;
  els.play.setAttribute("aria-label", "Lecture");
  els.disc.classList.remove("playing");
  if (hasTrack) setStatus("En pause");
});

audio.addEventListener("ended", () => {
  els.play.innerHTML = ICON_PLAY;
  els.disc.classList.remove("playing");
  setStatus("Scannez le code QR d'une chanson");
});

audio.addEventListener("error", () => {
  if (audio.src) setStatus("Impossible de lire cet extrait.");
});

function setStatus(message) {
  els.status.textContent = message;
}

/* ------------------------------------------------------------------ */
/* Scanner                                                             */
/* ------------------------------------------------------------------ */

async function startScan() {
  if (scanning) return;

  if (!navigator.mediaDevices?.getUserMedia) {
    setStatus("Caméra indisponible. Ouvrez cette page dans Safari ou Chrome.");
    return;
  }

  scanning = true;
  els.scanner.hidden = false;
  setStatus("Ouverture de la caméra…");

  try {
    scanStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" } },
      audio: false,
    });

    els.video.srcObject = scanStream;
    await els.video.play();

    setStatus("Visez le code QR");
    await scanLoop();
  } catch (error) {
    stopScan();
    setStatus(cameraErrorMessage(error));
  }
}

function cameraErrorMessage(error) {
  switch (error?.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "Accès caméra refusé. Autorisez-le dans les réglages du navigateur.";
    case "NotFoundError":
    case "OverconstrainedError":
      return "Aucune caméra détectée sur cet appareil.";
    case "NotReadableError":
      return "La caméra est déjà utilisée par une autre application.";
    default:
      return "Caméra indisponible. Ouvrez cette page dans Safari ou Chrome.";
  }
}

/** Message d'erreur qui indique ce qui a réellement été lu dans le QR. */
function unrecognizedMessage(payload) {
  const value = String(payload || "").trim();
  const preview = value.length > 60 ? `${value.slice(0, 60)}…` : value;

  if (/deezer/i.test(value)) {
    return `Lien Deezer non reconnu : « ${preview} ». Utilisez deezer.com/track/…`;
  }
  if (/spotify/i.test(value)) {
    return `Lien Spotify non reconnu : « ${preview} ». Utilisez open.spotify.com/track/…`;
  }
  return `Ce code QR ne contient pas de lien musical : « ${preview} »`;
}

async function scanLoop() {
  const detector = await createDetector();
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", { willReadFrequently: true });
  let lastScan = 0;

  const tick = async (time) => {
    if (!scanning) return;

    const video = els.video;
    if (video.readyState >= video.HAVE_ENOUGH_DATA) {
      // jsQR est coûteux : on limite à ~8 analyses par seconde.
      if (detector.kind === "jsqr" && time - lastScan < 120) {
        scanFrame = requestAnimationFrame(tick);
        return;
      }
      lastScan = time;

      const payload = await detector.detect(video, canvas, context);
      if (payload) {
        const source = parseTrackSource(payload);
        stopScan();

        if (source) {
          playSource(source);
        } else {
          setStatus(unrecognizedMessage(payload));
        }
        return;
      }
    }

    scanFrame = requestAnimationFrame(tick);
  };

  scanFrame = requestAnimationFrame(tick);
}

async function createDetector() {
  if ("BarcodeDetector" in window) {
    try {
      const formats = await window.BarcodeDetector.getSupportedFormats();
      if (formats.includes("qr_code")) {
        const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
        return {
          kind: "native",
          detect: async (video) => {
            const codes = await detector.detect(video);
            return codes[0]?.rawValue || null;
          },
        };
      }
    } catch {
      /* repli sur jsQR */
    }
  }

  if (typeof window.jsQR !== "function") {
    throw new Error("Bibliothèque de scan indisponible.");
  }

  return {
    kind: "jsqr",
    detect: async (video, canvas, context) => {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      context.drawImage(video, 0, 0, canvas.width, canvas.height);

      const image = context.getImageData(0, 0, canvas.width, canvas.height);
      const code = window.jsQR(image.data, image.width, image.height, {
        inversionAttempts: "dontInvert",
      });
      return code?.data || null;
    },
  };
}

function stopScan() {
  scanning = false;
  cancelAnimationFrame(scanFrame);

  if (scanStream) {
    for (const track of scanStream.getTracks()) track.stop();
    scanStream = null;
  }

  els.video.srcObject = null;
  els.scanner.hidden = true;
}

/* ------------------------------------------------------------------ */
/* Événements                                                          */
/* ------------------------------------------------------------------ */

els.scan.addEventListener("click", () => {
  unlockAudio();
  startScan();
});

els.play.addEventListener("click", () => {
  unlockAudio();
  togglePlayback();
});

els.close.addEventListener("click", stopScan);

document.addEventListener("visibilitychange", () => {
  if (document.hidden && scanning) stopScan();
});

window.addEventListener("pagehide", () => {
  if (scanning) stopScan();
});

/* ------------------------------------------------------------------ */
/* Service worker (hors ligne)                                         */
/* ------------------------------------------------------------------ */

if ("serviceWorker" in navigator && location.protocol === "https:") {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  });
}
