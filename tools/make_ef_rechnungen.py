"""Rechnungen fuer eine freiwillige Einlage in den Erneuerungsfonds (ohne festen Betrag, mit QR-Zahlteil).

Aufruf: python tools/make_ef_rechnungen.py period-<Periode>.json AUSGABE_ORDNER IBAN_FONDS DATUM FRIST JAHR
Die Abrechnungsdaten und die IBAN liegen nicht im Repository.
"""
import json, sys, io, os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle, Frame
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from svglib.svglib import svg2rlg
from reportlab.graphics import renderPDF
from qrbill import QRBill

KOPF = ("STWEG Treichlerstrasse 2", "Treichlerstrasse 2", "8032 Zürich")
AUBERGINE = colors.HexColor("#5b3d6b")


def chf(x):
    return f"{x:,.2f}".replace(",", "'")


def main(period_json, out, iban, datum, frist, jahr):
    d = json.load(open(period_json, encoding="utf-8"))
    units = {e["nr"]: e.get("kurz", "") for e in d.get("einheiten", [])}
    os.makedirs(out, exist_ok=True)
    st = ParagraphStyle("t", fontName="Helvetica", fontSize=9, leading=12.3)
    for o in d["owners"]:
        lage = " und ".join(units.get(n, str(n)) for n in o["einheiten"])
        wq = round(o["wq"] * 1000)
        fn = os.path.join(out, f"ef-{jahr}-{o['id']}.pdf")
        c = canvas.Canvas(fn, pagesize=A4)
        W, H = A4
        c.setFont("Helvetica-Bold", 10); c.drawString(20*mm, H-20*mm, KOPF[0])
        c.setFont("Helvetica", 9)
        for i, t in enumerate(KOPF[1:] + ("stweg@group-galore.com · 079 197 78 96",)):
            c.drawString(20*mm, H-24.5*mm-i*4.3*mm, t)
        y = H-50*mm
        for t in (o["adr1"], o["strasse"], o["ort"]):
            c.setFont("Helvetica", 10.5); c.drawString(120*mm, y, t); y -= 5*mm
        c.setFont("Helvetica", 9.5); c.drawString(20*mm, H-78*mm, f"Zürich, {datum}")
        c.setFillColor(AUBERGINE); c.setFont("Helvetica-Bold", 13.5)
        c.drawString(20*mm, H-88*mm, f"Rechnung: Freiwillige Einlage in den Erneuerungsfonds {jahr}")
        c.setFillColor(colors.black)
        r10, r20 = o["wq"] * 10000, o["wq"] * 20000
        txt = [
            f"Einheit {lage}, Wertquote {wq}/1000",
            f"An der Versammlung vom 16.12.2026 wurde die bisherige Einlage in den Erneuerungsfonds von CHF 10'000 pro Jahr "
            f"als zu niedrig beurteilt; die Verwaltung empfiehlt rund CHF 20'000 pro Jahr. Auf Wunsch aus der Gemeinschaft "
            f"erhalten Sie die Möglichkeit, noch im Jahr {jahr} eine <b>freiwillige zusätzliche Einlage</b> in den Erneuerungsfonds zu leisten. "
            f"Diese Rechnung ist separat von den Akonto-Rechnungen und der Abrechnung. Den Betrag bestimmen Sie selbst.",
        ]
        tab = Table([["Richtwerte für Ihre Einheit", "Betrag"],
                     ["Anteil an CHF 10'000 (Differenz zur empfohlenen Jahreseinlage)", f"CHF {chf(r10)}"],
                     ["Anteil an CHF 20'000 (empfohlene Jahreseinlage)", f"CHF {chf(r20)}"]],
                    colWidths=[130*mm, 40*mm], spaceBefore=8, spaceAfter=10)
        tab.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 9), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
                                 ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, AUBERGINE),
                                 ("LINEBELOW", (0, -1), (-1, -1), 0.3, colors.grey), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
        notes = [
            f"<b>Zahlbar bis {frist}</b> auf das Konto des Erneuerungsfonds (nicht das Betriebskonto), damit die Gutschrift noch im Jahr {jahr} erfolgt. "
            "Bitte den QR-Zahlteil unten verwenden; der Betrag ist offen und wird von Ihnen eingetragen.",
            f"Ihre Zahlung wird als Einlage in den Erneuerungsfonds {jahr} verbucht und in der Abrechnung bestätigt. "
            "Wie zusätzliche Einlagen einzelner Eigentümer bei künftigen Einlagen berücksichtigt werden, entscheidet die Versammlung vom 24.02.2027.",
            "Ob und in welchem Umfang die Einlage steuerlich abzugsfähig ist, klären Sie bitte mit Ihrer Steuerberatung. Diese Rechnung ist keine Steuerberatung.",
        ]
        sp = ParagraphStyle("s", parent=st, spaceAfter=5)
        flow = [Paragraph(t, ParagraphStyle("e", parent=st, spaceAfter=6)) for t in txt] + [tab] + [Paragraph(t, sp) for t in notes]
        Frame(20*mm, 106*mm, 170*mm, H-90*mm-106*mm, showBoundary=0, leftPadding=0, rightPadding=0, topPadding=0).addFromList(flow, c)
        if flow:
            raise SystemExit("Text passt nicht auf die Seite")
        bill = QRBill(account=iban, language="de",
                      creditor={"name": "STWEG Treichlerstrasse 2, Zürich", "street": "Treichlerstrasse", "house_num": "2", "pcode": "8032", "city": "Zürich", "country": "CH"},
                      debtor={"name": o["adr1"].replace("Herrn ", "").replace("Frau ", ""), "line1": o["strasse"], "line2": o["ort"], "country": "CH"},
                      additional_information=f"Freiwillige Einlage Erneuerungsfonds {jahr}, {o['id']} {lage}")
        buf = io.StringIO(); bill.as_svg(buf, full_page=False); svg = buf.getvalue().encode()
        drawing = svg2rlg(io.BytesIO(svg))
        sx = 210*mm / drawing.width
        drawing.scale(sx, sx); drawing.width *= sx; drawing.height *= sx
        renderPDF.draw(drawing, c, 0, 0)
        c.showPage(); c.save()
        print(fn)


if __name__ == "__main__":
    main(*sys.argv[1:7])
