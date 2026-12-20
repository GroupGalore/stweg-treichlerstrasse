"""Erstellt je Eigentuemer ein PDF (Rechnung + Akonto-Schreiben seiner Wohnungen) aus der Excel-Abrechnung.

Aufruf:  python tools/make_pdfs.py AUSGABE_ORDNER Abrechnung.xlsx period-<Periode>.json [ANHANG.pdf ...]
Optionale Anhaenge (z.B. Bankverbindung, QR-Zahlteil) werden jedem PDF hinten angefuegt.
Die Anhaenge gehoeren nicht ins Repo, sie liegen beim Verwalter.
Braucht LibreOffice (soffice) und pypdf. Ergebnis: rg-<Periode>-<ID>_<Name>.pdf (der Name ist nur zum Finden; das Portal liest Periode und ID)
"""
import json, os, re, subprocess, sys, tempfile, unicodedata
from pypdf import PdfReader, PdfWriter


def main(dest, xlsx, period_json, *anhang):
    doc = json.load(open(period_json))
    per = doc["per"]
    with tempfile.TemporaryDirectory() as tmp:
        soffice = os.environ.get("SOFFICE", "soffice")
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, xlsx], check=True, capture_output=True)
        pdf = os.path.join(tmp, os.path.splitext(os.path.basename(xlsx))[0] + ".pdf")
        reader = PdfReader(pdf)
        pages = [(i, (pg.extract_text() or "")) for i, pg in enumerate(reader.pages)]
    unit_owner = {u["lang"]: u["owner"] for u in doc["einheiten"]}
    for o in doc["owners"]:
        rg = [i for i, t in pages if o["adr1"] in t and "Ausgaben und Erneuerungsfonds" in t and "Wohneinheit" in t]
        langs = [u["lang"] for u in doc["einheiten"] if u["owner"] == o["id"]]
        ak = [i for i, t in pages if "Akontozahlungen" in t and any(f"Betreff: {l}" in t for l in langs)]
        if not rg:
            print("WARNUNG: keine Rechnungsseite gefunden fuer", o["id"], o["kurz"])
            continue
        w = PdfWriter()
        for i in rg[:1] + ak:
            w.add_page(reader.pages[i])
        for a in anhang:
            for pg in PdfReader(a).pages:
                w.add_page(pg)
        name = re.sub(r"[^A-Za-z0-9_-]+", "", unicodedata.normalize("NFKD", o.get("kurz", "").replace(" u. ", "_und_").replace(", ", "_").replace(" ", "_")).encode("ascii", "ignore").decode())
        out = os.path.join(dest, f"rg-{per}-{o['id']}" + (f"_{name}" if name else "") + ".pdf")
        with open(out, "wb") as f:
            w.write(f)
        print(out, "Seiten:", len(w.pages))


if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    main(*sys.argv[1:])
