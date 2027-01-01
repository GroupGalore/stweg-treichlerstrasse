"""PDF je Eigentuemer: Rechnung (oder provisorische Berechnung) und Akonto-Rechnungen, je mit QR-Zahlteil."""
import io
import re
from datetime import date, timedelta

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

from abrechnung import voraus_text

W, H = A4
L, R = 20 * mm, W - 20 * mm
N, B, I = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
GRAU, ROT = HexColor("#e9e6e1"), HexColor("#b3261e")
GLAEUBIGER = ("STWEG Treichlerstrasse 2, Zürich", "Treichlerstrasse", "2", "8032", "Zürich")


def geld(v):
    v = round(float(v or 0) + 0.0, 2)
    return f"{'-' if v < 0 else ''}{abs(v):,.2f}".replace(",", "'")


def chf(v):
    v = round(float(v or 0) + 0.0, 2)
    return f"{'-' if v < 0 else ''}CHF {geld(abs(v))}"


def dmy(s):
    y, m, d = str(s)[:10].split("-")
    return f"{d}.{m}.{y}"


def adresse(o):
    """Strukturierte Adresse des Zahlers (Pflicht im QR-Code seit November 2025)."""
    name = re.sub(r"^(Herrn|Herr|Frau)\s+", "", o["adr1"]).strip()
    m = re.match(r"^(.*?)\s+(\d+\s*[a-zA-Z]?)$", o.get("strasse") or "")
    strasse, nr = (m.group(1), m.group(2)) if m else (o.get("strasse") or "", "")
    m = re.match(r"^(\d{4,5})\s+(.+)$", o.get("ort") or "")
    return (name[:70], strasse[:70], nr[:16], m.group(1) if m else "", (m.group(2) if m else o.get("ort") or "")[:35])


def qr_daten(iban, betrag, zahler, text):
    text = text.replace("–", "-")  # Gedankenstrich ist im Zeichensatz der QR-Rechnung nicht erlaubt
    z = ["SPC", "0200", "1", iban.replace(" ", ""), "S", *GLAEUBIGER, "CH"] + [""] * 7
    z += [f"{betrag:.2f}" if betrag else "", "CHF"]
    z += ["S", *zahler, "CH"] if zahler else [""] * 7
    z += ["NON", "", text[:140], "EPD"]
    return "\r\n".join(z)


def zahlteil(c, iban, betrag, zahler, text):
    """Empfangsschein und Zahlteil (210 x 105 mm) unten auf der Seite."""
    c.setStrokeColor(black); c.setFillColor(black); c.setLineWidth(.5); c.setDash(3, 3)
    c.line(0, 105 * mm, W, 105 * mm); c.line(62 * mm, 0, 62 * mm, 105 * mm); c.setDash()
    c.setFont(N, 7); c.drawCentredString(W / 2, 106.5 * mm, "Vor der Einzahlung abzutrennen")
    text = text.replace("–", "-")
    konto = [iban, GLAEUBIGER[0], f"{GLAEUBIGER[1]} {GLAEUBIGER[2]}", f"{GLAEUBIGER[3]} {GLAEUBIGER[4]}"]
    zahl = [zahler[0], f"{zahler[1]} {zahler[2]}".strip(), f"{zahler[3]} {zahler[4]}"] if zahler else None

    def ecken(x, y, b, h):
        k = 3 * mm
        c.setLineWidth(.75)
        for cx, cy, dx, dy in ((x, y, 1, 1), (x + b, y, -1, 1), (x, y + h, 1, -1), (x + b, y + h, -1, -1)):
            c.line(cx, cy, cx + dx * k, cy); c.line(cx, cy, cx, cy + dy * k)

    def block(x, y, titel, zeilen, kopf, gr, breite, ab):
        c.setFont(B, kopf); c.drawString(x, y, titel); y -= ab
        c.setFont(N, gr)
        for z in zeilen:
            for t in simpleSplit(z, N, gr, breite):
                c.drawString(x, y, t); y -= ab
        return y - ab * .55

    # Empfangsschein
    x, br = 5 * mm, 52 * mm
    c.setFont(B, 11); c.drawString(x, 96 * mm, "Empfangsschein")
    y = block(x, 90 * mm, "Konto / Zahlbar an", konto, 6, 8, br, 9)
    if zahl:
        block(x, y, "Zahlbar durch", zahl, 6, 8, br, 9)
    else:
        c.setFont(B, 6); c.drawString(x, y, "Zahlbar durch (Name/Adresse)"); ecken(x, y - 22 * mm, 52 * mm, 20 * mm)
    c.setFont(B, 6); c.drawString(x, 34 * mm, "Währung"); c.drawString(x + 13 * mm, 34 * mm, "Betrag")
    c.setFont(N, 8); c.drawString(x, 30.5 * mm, "CHF")
    if betrag:
        c.drawString(x + 13 * mm, 30.5 * mm, geld(betrag).replace("'", " "))
    else:
        ecken(x + 22 * mm, 25 * mm, 30 * mm, 10 * mm)
    c.setFont(B, 6); c.drawRightString(57 * mm, 20 * mm, "Annahmestelle")
    # Zahlteil
    x = 67 * mm
    c.setFont(B, 11); c.drawString(x, 96 * mm, "Zahlteil")
    q = QrCodeWidget(qr_daten(iban, betrag, zahler, text), barLevel="M", barBorder=0, barWidth=46 * mm, barHeight=46 * mm)
    d = Drawing(46 * mm, 46 * mm); d.add(q)
    renderPDF.draw(d, c, x, 42 * mm)
    cx, cy = x + 23 * mm, 65 * mm
    c.setFillColor(white); c.rect(cx - 3.5 * mm, cy - 3.5 * mm, 7 * mm, 7 * mm, stroke=0, fill=1)
    c.setFillColor(black); c.rect(cx - 3 * mm, cy - 3 * mm, 6 * mm, 6 * mm, stroke=0, fill=1)
    c.setFillColor(white)
    c.rect(cx - .6 * mm, cy - 1.95 * mm, 1.2 * mm, 3.9 * mm, stroke=0, fill=1)
    c.rect(cx - 1.95 * mm, cy - .6 * mm, 3.9 * mm, 1.2 * mm, stroke=0, fill=1)
    c.setFillColor(black)
    c.setFont(B, 8); c.drawString(x, 34 * mm, "Währung"); c.drawString(x + 16 * mm, 34 * mm, "Betrag")
    c.setFont(N, 10); c.drawString(x, 29.5 * mm, "CHF")
    if betrag:
        c.drawString(x + 16 * mm, 29.5 * mm, geld(betrag).replace("'", " "))
    else:
        ecken(x + 11 * mm, 17 * mm, 40 * mm, 15 * mm)
    x, br = 118 * mm, 87 * mm
    y = block(x, 96 * mm, "Konto / Zahlbar an", konto, 8, 10, br, 11.5)
    y = block(x, y, "Zusätzliche Informationen", [text], 8, 10, br, 11.5)
    if zahl:
        block(x, y, "Zahlbar durch", zahl, 8, 10, br, 11.5)
    else:
        c.setFont(B, 8); c.drawString(x, y, "Zahlbar durch (Name/Adresse)"); ecken(x, y - 27 * mm, 65 * mm, 25 * mm)


def kopf(c, p, o, titel, unter):
    prov = p["status"] == "vorläufig"
    if prov:
        c.setFillColor(ROT); c.setFont(B, 9); c.drawString(L, H - 16 * mm, f"VORLÄUFIG – Stand {dmy(p['stand'])}"); c.setFillColor(black)
    x, y = 118 * mm, H - 24 * mm
    c.setFont(N, 6.5); c.drawString(x, y, p["gemeinschaft"]); y -= 5 * mm
    c.setFont(N, 10)
    for t in (o["adr1"], o["strasse"], o["ort"]):
        c.drawString(x, y, t); y -= 4.6 * mm
    c.setFont(N, 9.5); c.drawRightString(R, H - 50 * mm, f"Zürich, {dmy(p['stand'] if prov else p['reDatum'])}")
    y = H - 58 * mm
    c.setFont(B, 13); c.drawString(L, y, titel); y -= 5.2 * mm
    for i, t in enumerate(unter):
        c.setFont(B if i == 0 else N, 9.5); c.drawString(L, y, t); y -= 4.5 * mm
    return y - 2.5 * mm


def zeile(c, y, sp, font=N, gr=9.5, ab=4.9 * mm):
    """sp: Liste (x, Text, rechtsbuendig). Lange Texte ganz links brechen um."""
    c.setFont(font, gr)
    zusatz = 0
    for x, t, rechts in sp:
        if rechts:
            c.drawRightString(x, y, t)
        else:
            teile = simpleSplit(t, font, gr, 128 * mm) if x == L else [t]
            for i, s in enumerate(teile):
                c.drawString(x, y - i * 4.3 * mm, s)
            zusatz = max(zusatz, len(teile) - 1)
    return y - ab - zusatz * 4.3 * mm


def balken(c, y, sp):
    c.setFillColor(GRAU); c.rect(L - 1.5 * mm, y - 1.6 * mm, R - L + 3 * mm, 5.8 * mm, stroke=0, fill=1); c.setFillColor(black)
    return zeile(c, y, sp, B, 9, 6 * mm)


def faellig(p):
    if p["status"] == "vorläufig" or not p.get("frist") or not p.get("reDatum"):
        return None
    return dmy((date.fromisoformat(p["reDatum"]) + timedelta(days=int(p["frist"]))).isoformat())


def fuss(c, y, p):
    c.setFont(N, 9)
    bis = faellig(p)
    c.drawString(L, y, f"{'Zahlbar bis ' + bis + ' auf' if bis else 'Konto:'} {p['iban']}, {p['bankName']}")
    c.drawString(L, y - 4.5 * mm, f"Die Stockwerkeigentümergemeinschaft, vertreten durch {p['verwaltung']}")
    return y - 4.5 * mm


def erstelle(p, o):
    """Gibt das PDF eines Eigentuemers als Bytes zurueck."""
    prov = p["status"] == "vorläufig"
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"{'Provisorische Berechnung' if prov else 'Abrechnung'} {p['per']} {o['kurz']}")
    c.setAuthor("STWEG Treichlerstrasse 2")
    zahler = adresse(o)
    # Seite 1: Abrechnung
    y = kopf(c, p, o, "Provisorische Berechnung – keine Rechnung" if prov else "Rechnung",
             [f"Ausgaben und Erneuerungsfonds {p['per']} ({p['perText']})", p["liegenschaft"]])
    x2, x3 = 142 * mm, 160 * mm
    y = balken(c, y, [(L, "Wohneinheit", 0), (x2, "Total der Periode", 1), (x3 + 1 * mm, "Wertquote", 1), (R, "Anteil", 1)])
    for u in o["lines"]["units"]:
        y = zeile(c, y, [(L, u["lang"], 0), (x2, chf(p["totals"]["total"]), 1), (x3, f"{100 * u['wq']:.1f} %", 1), (R, chf(u["anteil"]), 1)])
    if o["lines"]["direkt"]:
        y = balken(c, y - 1.5 * mm, [(L, "Direkt verrechnet", 0)])
        for d in o["lines"]["direkt"]:
            y = zeile(c, y, [(L, d["besch"], 0), (R, chf(d["betrag"]), 1)])
    if o["lines"]["akonto"]:
        y = balken(c, y - 1.5 * mm, [(L, f"Abzüglich Akonto Hauswartung vom {p['akVorDatum']}", 0)])
        for a in o["lines"]["akonto"]:
            y = zeile(c, y, [(L, f"{a['kurz']}: {a['monate']} × {chf(a['mt'])}", 0), (R, chf(a["betrag"]), 1)])
    c.setLineWidth(.6); c.line(118 * mm, y + 3.2 * mm, R, y + 3.2 * mm); y -= 1 * mm
    rund = round(o["betrag"] - o["total"], 2)
    bez = None if prov else o.get("bezahlt")
    y = zeile(c, y, [(118 * mm, "Total", 0), (R, chf(o["total"]), 1)])
    if abs(rund) >= .005:
        y = zeile(c, y, [(118 * mm, "Rundung", 0), (R, chf(rund), 1)])
    offen = o["betrag"]
    if bez:
        y = zeile(c, y, [(118 * mm, f"Bereits bezahlt ({dmy(bez['datum'])})", 0), (R, chf(-bez["betrag"]), 1)])
        offen = round(o["betrag"] - bez["betrag"], 2)
    text = "Hochrechnung" if prov else "Guthaben" if offen < 0 else "Zu bezahlen"
    y = zeile(c, y - .6 * mm, [(118 * mm, text, 0), (R, chf(abs(offen)), 1)], B, 11.5, 5.5 * mm)
    c.setLineWidth(1); c.line(118 * mm, y + 3.6 * mm, R, y + 3.6 * mm)
    if o.get("efVoraus"):
        c.setFont(N, 9)
        for t in simpleSplit(voraus_text(p, o, chf, dmy), N, 9, R - L):
            c.drawString(L, y - 1 * mm, t); y -= 4.3 * mm
        y -= 1.5 * mm
    c.setFont(I, 8.5); c.drawString(L, y - 1 * mm, f"Davon steuerlich abzugsfähig (gemäss Auskunft Treuhänder): {chf(o['stabz'])}")
    y = fuss(c, y - 6.5 * mm, p)
    if y < 110 * mm:  # viele Positionen: Zahlteil auf eine eigene Seite
        c.showPage()
    if prov:
        zahlteil(c, p["iban"], None, None, f"Ausgaben/EF {p['per']} {o['kurz']}")
    elif offen > 0:
        zahlteil(c, p["iban"], offen, zahler, f"Ausgaben/EF {p['per']} {o['kurz']}")
    c.showPage()
    # Danach je Wohnung: Akonto naechste Periode
    for a in o.get("akontoNeu") or []:
        y = kopf(c, p, o, "Akontozahlungen" if prov else "Rechnung Akontozahlungen", [p["akNeuText"], a["lang"], p["liegenschaft"]])
        y = balken(c, y, [(L, "Leistung", 0), (x2 - 18 * mm, "Monate", 1), (x3, "pro Monat", 1), (R, "Summe", 1)])
        for t, v in (("Hauswartung / Treppenhausreinigung", a["hw"]), ("Heizkosten", a["hz"])):
            if v:
                y = zeile(c, y, [(L, t, 0), (x2 - 18 * mm, str(a["monate"]), 1), (x3, chf(v), 1), (R, chf(a["monate"] * v), 1)])
        if a.get("ausgl"):
            y = zeile(c, y, [(L, a.get("ausglTxt") or "Ausgleich", 0), (R, chf(a["ausgl"]), 1)])
        c.setLineWidth(.6); c.line(118 * mm, y + 3.2 * mm, R, y + 3.2 * mm)
        y = zeile(c, y - 1.6 * mm, [(118 * mm, "Total", 0), (R, chf(a["total"]), 1)], B, 11.5, 9 * mm)
        fuss(c, y, p)
        if a["total"] > 0:
            zahlteil(c, p["iban"], None if prov else a["total"], None if prov else zahler, f"Akonto {p['akNeuText']} {a['kurz']}")
        c.showPage()
    c.save()
    return buf.getvalue()
