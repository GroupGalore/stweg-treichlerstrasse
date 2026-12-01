"""Erzeugt je Eigentuemer und Periode ein PDF aus den Original-Rechnungsblaettern.

Blendet in einer Kopie der Excel-Datei alle anderen Blaetter aus (workbook.xml),
damit Formeln, Layout und Bilder unveraendert bleiben, und druckt mit LibreOffice.
"""
import html
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from pypdf import PdfReader, PdfWriter

SRC, OUT = Path(sys.argv[1]), Path(sys.argv[2])
jobs = json.load(open(OUT / "pdf_jobs.json"))
tmp = OUT / "tmp"
shutil.rmtree(tmp, ignore_errors=True)
tmp.mkdir()


def only_sheets(src, dst, keep):
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        for item in zi.infolist():
            data = zi.read(item.filename)
            if item.filename == "xl/workbook.xml":
                x = data.decode("utf-8")
                names = [html.unescape(n) for n in re.findall(r'<sheet [^>]*name="([^"]*)"', x)]
                first = next(i for i, n in enumerate(names) if n in keep)

                def fix(m):
                    tag = re.sub(r'\s+state="[^"]*"', "", m.group(0))
                    name = html.unescape(re.search(r'name="([^"]*)"', tag).group(1))
                    return tag if name in keep else tag.replace("<sheet ", '<sheet state="hidden" ', 1)
                x = re.sub(r"<sheet [^>]*/>", fix, x)
                x = re.sub(r'\s(activeTab|firstSheet)="\d+"', "", x)
                x = re.sub(r"<workbookView\b", f'<workbookView activeTab="{first}" firstSheet="{first}"', x)
                data = x.encode("utf-8")
            elif re.match(r"xl/worksheets/sheet\d+\.xml$", item.filename):
                data = re.sub(rb'tabSelected="1"', b'tabSelected="0"', data)
                # damalige Werte drucken (keine Neuberechnung, z. B. HEUTE())
                data = re.sub(rb"<f\b[^>]*/>", b"", data)
                data = re.sub(rb"<f\b[^>]*>.*?</f>", b"", data, flags=re.S)
                # auf eine Seitenbreite einpassen
                if b"<pageSetup" in data:
                    data = re.sub(rb"\s(fitToWidth|fitToHeight|scale)=\"\d+\"", b"", data)
                    data = re.sub(rb"<pageSetup\b", b'<pageSetup fitToWidth="1" fitToHeight="0"', data, count=1)
                    if b"<pageSetUpPr" in data:
                        data = re.sub(rb"<pageSetUpPr\b[^>]*/>", b'<pageSetUpPr fitToPage="1"/>', data)
                    elif re.search(rb"<sheetPr\b[^>]*/>", data):
                        data = re.sub(rb"<sheetPr\b([^>]*)/>", rb'<sheetPr\1><pageSetUpPr fitToPage="1"/></sheetPr>', data, count=1)
                    elif b"<sheetPr" in data:
                        data = re.sub(rb"(<sheetPr\b[^>]*>)", rb'\1<pageSetUpPr fitToPage="1"/>', data, count=1)
                    else:
                        data = re.sub(rb"(<worksheet\b[^>]*>)", rb'\1<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>', data, count=1)
            zo.writestr(item, data)


for key, job in jobs.items():
    per, oid = key.split("|")
    parts = []
    for i, sheet in enumerate(job["sheets"]):
        x = tmp / f"{per}-{oid}-{i}.xlsx"
        only_sheets(SRC / job["file"], x, {sheet})
        subprocess.run(["soffice", "--headless", "--calc", "--convert-to", "pdf", "--outdir", str(tmp), str(x)],
                       check=True, capture_output=True, timeout=180, env={**__import__("os").environ, "LANG": "de_CH.UTF-8", "LC_ALL": "de_CH.UTF-8"})
        parts.append(x.with_suffix(".pdf"))
    w = PdfWriter()
    for p in parts:
        for page in PdfReader(p).pages:
            w.add_page(page)
    target = OUT / f"rg-{per}-{oid}.pdf"
    with open(target, "wb") as fh:
        w.write(fh)
    print(target.name, len(w.pages), "Seite(n)", "|", ", ".join(job["sheets"]))
shutil.rmtree(tmp)
