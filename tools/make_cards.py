#!/usr/bin/env python3
"""
Génère pour chaque dossier (qr.png + info.json) deux PNG 2" square à 300 DPI :
  - <slug>-recto.png  (QR + motif cercles rose pâle + fleurs minimalistes)
  - <slug>-verso.png  (artiste / date / titre, fond coloré)
Taille image : 744 x 744 px (2" + 36px bleed par côté à 300 DPI).
Zone sûre : 612 x 612 px (36 px de marge interne).

Le fond du verso alterne par groupe de 4 cartes :
rose pâle -> jaune pâle -> bleu pâle -> oranger pâle -> (recommence)

Usage:
    python make_cards_png.py [dossier_racine] [-o dossier_sortie]
"""

import argparse
import json
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# ---- Paramètres impression (300 DPI) ----
DPI = 300
BLEED = 36
IMG = 744
SAFE = 36
SAFE_BOX = (SAFE, SAFE, IMG - SAFE, IMG - SAFE)  # 612x612 centrale

BLACK = (17, 17, 17)
GREY = (85, 85, 85)
WHITE = (255, 255, 255)

# ---- Palette rose pâle (motif recto) ----
PINK_LIGHT = (247, 214, 220)   # cercles très pâles
PINK_MID = (238, 186, 198)     # cercles un peu plus présents
PINK_FLOWER = (232, 170, 186)  # pétales de fleurs
FLOWER_CENTER = (214, 140, 160)

# ---- Fonds colorés du verso (pâles), alternés par groupe de 4 ----
VERSO_BG = [
    (250, 226, 230),   # rose pâle
    (250, 244, 210),   # jaune pâle
    (219, 234, 246),   # bleu pâle
    (252, 231, 214),   # oranger pâle
]


def load_font(size, bold=False):
    """Essaie plusieurs polices système, sinon fallback par défaut."""
    names = ["Helvetica-Bold.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf"] if bold \
            else ["Helvetica.ttf", "Arial.ttf", "DejaVuSans.ttf"]
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def parse_info(path: Path) -> dict:
    """Lit les métadonnées d'un info.json (clés déjà en minuscules)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"  ⚠ {path.parent.name}: info.json illisible ({exc})", file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        print(f"  ⚠ {path.parent.name}: info.json n'est pas un objet JSON", file=sys.stderr)
        return {}
    return {str(k).strip().lower(): str(v).strip() for k, v in data.items()}


def find_dirs(root: Path):
    """Dossiers contenant qr.png + info.json, triés par nom."""
    return sorted(
        (d for d in root.iterdir()
         if d.is_dir() and (d / "qr.png").exists() and (d / "info.json").exists()),
        key=lambda d: d.name,
    )


def centered_text(draw, y, text, font, fill):
    """Dessine du texte centré horizontalement sur IMG à la hauteur y (top)."""
    bbox = draw.textbbox((0, 0), text, font=font)
    w = bbox[2] - bbox[0]
    x = (IMG - w) / 2
    draw.text((x, y), text, font=font, fill=fill)


# ---------- Motifs recto ----------
def draw_flower(draw, cx, cy, r, petal_color, center_color, petals=5):
    """Fleur minimaliste : pétales ronds + cœur."""
    for i in range(petals):
        ang = (2 * math.pi / petals) * i
        px = cx + math.cos(ang) * r * 0.9
        py = cy + math.sin(ang) * r * 0.9
        pr = r * 0.62
        draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=petal_color)
    cr = r * 0.55
    draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=center_color)


def draw_pattern(card, qr_size):
    """Cercles rose pâle dans les coins + fleurs minimalistes, hors du QR, dans la zone sûre."""
    draw = ImageDraw.Draw(card, "RGBA")

    # --- Cercles concentriques pâles dans les 4 coins ---
    corners = [(SAFE_BOX[0], SAFE_BOX[1]), (SAFE_BOX[2], SAFE_BOX[1]),
               (SAFE_BOX[0], SAFE_BOX[3]), (SAFE_BOX[2], SAFE_BOX[3])]
    for (ox, oy) in corners:
        for i, r in enumerate((70, 105, 140, 175)):
            color = PINK_LIGHT if i % 2 == 0 else PINK_MID
            draw.ellipse([ox - r, oy - r, ox + r, oy + r], outline=color, width=6)

    # --- Fleurs minimalistes dans les coins (hors QR) ---
    flower_spots = [
        (SAFE_BOX[0] + 40, SAFE_BOX[1] + 40, 26),
        (SAFE_BOX[2] - 40, SAFE_BOX[1] + 55, 20),
        (SAFE_BOX[0] + 55, SAFE_BOX[3] - 40, 22),
        (SAFE_BOX[2] - 45, SAFE_BOX[3] - 45, 28),
    ]
    for (fx, fy, fr) in flower_spots:
        draw_flower(draw, fx, fy, fr, PINK_FLOWER, FLOWER_CENTER)


def make_recto(qr_path: Path, out: Path, seed_name: str):
    # Graine basée sur le nom → motif stable par carte
    random.seed(seed_name)

    card = Image.new("RGB", (IMG, IMG), WHITE)

    # QR dans la zone sûre (70% pour laisser respirer le motif)
    qr_size = int((SAFE_BOX[2] - SAFE_BOX[0]) * 0.70)  # ~428 px
    # Motif AVANT le QR (le QR sera collé par-dessus, donc jamais recouvert)
    draw_pattern(card, qr_size)

    qr = Image.open(qr_path).convert("RGB")
    qr = qr.resize((qr_size, qr_size), Image.LANCZOS)
    # Marge blanche autour du QR (quiet zone) pour la lisibilité
    pad = 14
    qr_frame = Image.new("RGB", (qr_size + 2 * pad, qr_size + 2 * pad), WHITE)
    qr_frame.paste(qr, (pad, pad))
    pos = ((IMG - qr_frame.width) // 2, (IMG - qr_frame.height) // 2)
    card.paste(qr_frame, pos)

    card.save(out, dpi=(DPI, DPI))
    print(f"  recto → {out.name}")


# ---------- Verso ----------
def make_verso(info: dict, out: Path, bg_color):
    card = Image.new("RGB", (IMG, IMG), bg_color)
    draw = ImageDraw.Draw(card)

    artiste = info.get("artiste", "")
    annee = info.get("annee", "")
    titre = info.get("titre", "")

    f_art = load_font(34)
    f_date = load_font(150, bold=True)
    f_titre = load_font(46)

    cy = IMG // 2
    # Artiste (au-dessus de la date)
    centered_text(draw, cy - 170, artiste.upper(), f_art, GREY)
    # Année (gros, centrée)
    b = draw.textbbox((0, 0), annee, font=f_date)
    h = b[3] - b[1]
    centered_text(draw, cy - h // 2 - 20, annee, f_date, BLACK)
    # Titre (sous la date)
    centered_text(draw, cy + 110, titre, f_titre, BLACK)

    card.save(out, dpi=(DPI, DPI))
    print(f"  verso → {out.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=".", help="dossier racine")
    ap.add_argument("-o", "--output", default="out", help="dossier de sortie")
    args = ap.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        sys.exit(f"Dossier introuvable : {root}")

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)

    dirs = find_dirs(root)
    if not dirs:
        sys.exit("Aucun dossier valide (qr.png + info.json) trouvé.")

    for i, d in enumerate(dirs):
        info = parse_info(d / "info.json")
        print(f"→ {d.name}: {info.get('artiste')} – {info.get('titre')} ({info.get('annee')})")
        make_recto(d / "qr.png", out_dir / f"{d.name}-recto.png", d.name)
        # Alterne la couleur du verso par groupe de 4 cartes
        bg = VERSO_BG[(i // 4) % len(VERSO_BG)]
        make_verso(info, out_dir / f"{d.name}-verso.png", bg)

    print(f"\nTerminé : {len(dirs)} cartes → {len(dirs)*2} PNG dans {out_dir}/")


if __name__ == "__main__":
    main()