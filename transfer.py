#!/usr/bin/env python3
"""Déplace X sous-dossiers tirés au hasard de 'canciones' vers 'keep'."""

import random
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent   # 'canciones' et 'keep' sont ici
SRC = BASE / "canciones"
DST = BASE / "keep"

def main():
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("Usage : python transfert.py <nombre_de_dossiers>")

    n = int(sys.argv[1])
    DST.mkdir(exist_ok=True)

    sous_dossiers = [d for d in SRC.iterdir() if d.is_dir()]
    if n > len(sous_dossiers):
        sys.exit(f"Demandé {n}, mais seulement {len(sous_dossiers)} sous-dossiers disponibles.")

    choisis = random.sample(sous_dossiers, n)

    for d in choisis:
        cible = DST / d.name
        if cible.exists():
            print(f"⚠ {d.name} existe déjà dans 'keep' → ignoré")
            continue
        shutil.move(str(d), str(cible))   # déplace le dossier avec son contenu
        print(f"✔ {d.name}")

    print(f"\n{n} dossier(s) déplacé(s) vers {DST}")

if __name__ == "__main__":
    main()