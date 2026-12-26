import json, os, glob
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage

ROOT = "/Users/martialmaheux/S2/projets/Exitoster/canciones"
OUT  = os.path.join(ROOT, "canciones.xlsx")

wb = Workbook()
ws = wb.active
ws.title = "Canciones"
ws.append(["titre", "annee", "artiste", "lien", "qr"])

row = 2
for dossier in sorted(glob.glob(os.path.join(ROOT, "*"))):
    if not os.path.isdir(dossier):
        continue

    info_path = os.path.join(dossier, "info.json")
    if not os.path.isfile(info_path):
        print("⚠ pas de info.json :", os.path.basename(dossier))
        continue

    with open(info_path, encoding="utf-8") as f:
        info = json.load(f)

    ws.cell(row=row, column=1, value=info.get("titre", ""))
    ws.cell(row=row, column=2, value=info.get("annee", ""))
    ws.cell(row=row, column=3, value=info.get("artiste", ""))

    lien = info.get("lien", "")
    c = ws.cell(row=row, column=4, value=lien)
    if lien:
        c.hyperlink = lien
        c.style = "Hyperlink"

    qr_files = [
        p for p in glob.glob(os.path.join(dossier, "*"))
        if os.path.splitext(p)[1].lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp")
    ]
    if not qr_files:
        print("⚠ pas de QR dans :", os.path.basename(dossier))
    else:
        qr = qr_files[0]
        img = XLImage(qr)
        img.width, img.height = 100, 100
        ws.add_image(img, f"E{row}")

    row += 1

for col, w in zip("ABCDE", (40, 10, 30, 55, 15)):
    ws.column_dimensions[col].width = w

wb.save(OUT)
print("✅ Fichier créé :", OUT)