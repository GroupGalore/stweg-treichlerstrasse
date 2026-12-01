"""Importiert die frueheren Excel-Abrechnungen (2022 bis II-2025) als Archivperioden fuers Portal.

Aufruf: python3 -I import_hist.py <src-dir> <out-dir> <period-I-2026.json>
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

import openpyxl

SRC, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)

TEMPLATE = json.load(open(sys.argv[3]))  # aktuelle Periode als Vorlage fuer Stammdaten
UNITS = TEMPLATE["einheiten"]

OWNERS = {
    "E1": ("Martino, Miriam", ["martino"]),
    "E2": ("Moretti, Marco", ["moretti"]),
    "E3": ("Jacksch, Stefanie", ["jacksch, s", "jacksch, stefanie"]),
    "E4": ("Siegrist, Madeleine", ["siegrist"]),
    "E5": ("Jacksch, Josefine", ["jacksch, j", "jacksch, josefine"]),
    "E6": ("Zuegg, Robert u. Theres", ["zuegg"]),
    "E7": ("Hasler, Anita", ["hasler"]),
    "E8": ("Hellstern, Hedwig (Vorbesitz)", ["hellstern"]),
    "E9": ("Belewitsch, Eveline (Vorbesitz)", ["belewitsch"]),
}
UNIT_OWNERS = {
    "2022": {1: "E8", 2: "E2", 3: "E9", 4: "E4", 5: "E9", 6: "E6", 7: "E6", 8: "E8"},
    "mid": {1: "E1", 2: "E2", 3: "E3", 4: "E4", 5: "E5", 6: "E6", 7: "E6", 8: "E8"},
    "2025": {1: "E1", 2: "E2", 3: "E3", 4: "E4", 5: "E5", 6: "E6", 7: "E6", 8: "E7"},
}

PERIODS = [
    dict(per="2022", file="2022_Ausgaben", von="2022-01-01", bis="2022-12-31", sheet="Gesamtkosten 2022",
         cats=(16, 61), heat=[], mind=[], tot=dict(ausg="E5", ef="E6", total="E7"), units="2022"),
    dict(per="2023", file="2023_Akontozahlungen", von="2023-01-01", bis="2023-12-31", sheet="Ausgaben Einnahmen 2023",
         cats=(18, 84), heat=[88, 89, 90, 91], mind=[], tot=dict(ausg="E4", ef="E5", total="E6"), units="mid"),
    dict(per="I-2024", file="2024-I_", von="2024-01-01", bis="2024-07-31", sheet="Ausgaben Einnahmen I-2024",
         cats=(18, 73), heat=[77, 78], mind=[], tot=dict(ausg="E2", ef="E3", total="E4"), units="mid"),
    dict(per="II-2024", file="2024-II_", von="2024-08-01", bis="2024-12-31", sheet="Ausgaben Einnahmen I-2024",
         cats=(18, 73), heat=[78], mind=[], tot=dict(ausg="E2", ef="E3", total="E4"), units="mid"),
    dict(per="I-2025", file="2025-I_", von="2025-01-01", bis="2025-06-30", sheet="Ausgaben Einnahmen I-2025",
         cats=(22, 77), heat=[81, 82], mind=[85, 86, 87], tot=dict(ausg="E5", ef="E6", mind="E7", total="E8"),
         units="2025", bank=("E101", "E113", "2025-06-30"), stabz="G19"),
    dict(per="II-2025", file="2025-II_", von="2025-07-01", bis="2025-12-31", sheet="Ausgaben Einnahmen II-2025",
         cats=(22, 81), heat=[85, 86, 89, 90], mind=[93, 94, 95, 96], tot=dict(ausg="E5", ef="E6", mind="E7", total="E8"),
         units="2025", bank=("E109", "E121", "2025-12-31"), stabz="G19"),
]
MONTHS = {m: i + 1 for i, m in enumerate(
    "januar februar märz april mai juni juli august september oktober november dezember".split())}


def r2(x):
    return round(float(x or 0) + 1e-9, 2)


def txt(v):
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%d.%m.%Y")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def iso(v):
    return v.date().isoformat() if isinstance(v, dt.datetime) else None


def num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace("'", "").replace("´", ""))
        except ValueError:
            return None
    return None


def owner_of_sheet(title):
    t = title.lower()
    for oid, (_, keys) in OWNERS.items():
        if any(k in t for k in keys):
            return oid
    return None


def flag_info(ws, r):
    f = txt(ws.cell(r, 6).value).lower()
    return "nicht inkludiert" in f


def parse_cats(ws, a, b):
    cats, books, cur = [], [], None
    for r in range(a, b + 1):
        A, B, C, D, E = (ws.cell(r, c).value for c in range(1, 6))
        if isinstance(A, int) and isinstance(B, str):
            kasse = txt(B).lower() == "kasse"  # Bargeldbezug: keine Ausgabe, nicht im Total der Excel
            cur = dict(nr=len(cats) + 1, name=txt(B) + (" (Bargeld, nicht im Total)" if kasse else ""), typ="Info" if kasse else "Ausgabe", stabz=None, total=r2(E), erw=0.0, n=0, vgl=None)
            cats.append(cur)
            continue
        val = num(E)
        if cur is None or val is None or abs(val) < 0.005:
            continue
        info = flag_info(ws, r) or cur["typ"] == "Info"
        kred = txt(B) or cur["name"]
        besch = txt(C) if not isinstance(D, str) else " ".join(x for x in (txt(C), txt(D)) if x)
        books.append(dict(datum=iso(D), kat=cur["nr"], typ="Info" if info else "Ausgabe", kred=kred,
                          besch=besch, betrag=r2(val),
                          einheit=None, status="Ist"))
        if not info:
            cur["n"] += 1
    return cats, books


def parse_rows(ws, rows, nr, name, typ):
    books, total = [], 0.0
    for r in rows:
        B, C, D, E = (ws.cell(r, c).value for c in range(2, 6))
        val = num(E)
        if val is None:
            continue
        info = flag_info(ws, r)
        t = "Info" if (info and typ == "Minderung") else typ
        books.append(dict(datum=iso(D), kat=nr, typ=t, kred=txt(B) or name,
                          besch=" ".join(x for x in (txt(C), "" if isinstance(D, dt.datetime) else txt(D)) if x),
                          betrag=r2(val), einheit=None, status="Ist"))
        if t == typ:
            total += val
    return books, r2(total)


def sheet_date(ws):
    for row in ws.iter_rows(max_row=20):
        for c in row:
            v = c.value
            if isinstance(v, str) and v.strip().startswith("Zürich,"):
                rest = v.strip()[7:].strip()
                if not rest:
                    for c2 in row[c.column:]:
                        if isinstance(c2.value, dt.datetime):
                            return c2.value.date().isoformat()
                m = re.match(r"(\d{1,2})\.\s*(\w+)\s+(\d{4})", rest)
                if m and m.group(2).lower() in MONTHS:
                    return dt.date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()
    return None


def parse_invoice(ws):
    """Liest ein Rechnungsblatt: Adresse, Wohneinheiten, Direktbelastungen, Akonto, Total."""
    strings = []
    for row in ws.iter_rows(max_row=12):
        for c in row:
            if isinstance(c.value, str) and c.value.strip():
                strings.append(c.value.strip())
    i = next((k for k, s in enumerate(strings) if s.startswith("Stockwerkeigentümergemeinschaft")), -1)
    addr = strings[i + 1:i + 4] if i >= 0 else []
    units, direkt, akonto, total, mode = [], [], [], None, None
    for row in ws.iter_rows(min_row=13):
        vals = [c.value for c in row]
        s = " ".join(txt(v) for v in vals if isinstance(v, str)).lower()
        if "zu überweisen" in s:
            break
        if "direkten verrechnung" in s:
            mode = "direkt"; continue
        if s.startswith("akontozahlung"):
            mode = "akonto"; continue
        if "total" in s and any(num(v) is not None and not isinstance(v, str) for v in vals):
            nums = [num(v) for v in vals if num(v) is not None and not isinstance(v, str)]
            if nums and ("total" in [txt(v).lower() for v in vals]):
                total = nums[-1]
                continue
        nums = [(k, num(v)) for k, v in enumerate(vals) if num(v) is not None and not isinstance(v, str)]
        label = next((txt(v) for v in vals if isinstance(v, str) and not v.strip().lower().startswith(("total", "wertquote", "anteil", "summe"))), "")
        if not nums:
            continue
        wq = [x for k, x in nums if 0.01 < x < 0.5 and k > 0]
        if mode is None and wq and len(nums) >= 2:
            units.append(dict(lang=label, wq=wq[0], anteil=r2(nums[-1][1])))
        elif mode in (None, "direkt") and label and not wq:
            direkt.append(dict(besch=label, betrag=r2(nums[-1][1])))
        elif mode == "akonto" and label:
            menge = [txt(v) for v in vals[1:3]]
            akonto.append(dict(text=f"./. Akonto {label} ({' × '.join(m for m in menge if m)})", betrag=r2(nums[-1][1])))
    anteil = r2(sum(u["anteil"] for u in units))
    rest = sum(d["betrag"] for d in direkt) + sum(a["betrag"] for a in akonto)
    if total is None:
        total = anteil + rest
    elif abs(total - anteil - rest) > 0.01:
        direkt.append(dict(besch="Übrige Positionen gemäss Rechnung", betrag=r2(total - anteil - rest)))
    return dict(addr=addr, units=units, direkt=direkt, akonto=akonto, anteil=anteil, total=r2(total))


report = []
pdf_jobs = {}
for P in PERIODS:
    f = next(SRC.glob(f"*{P['file']}*.xlsx"))
    wb = openpyxl.load_workbook(f, data_only=True)
    ws = wb[P["sheet"]]
    g = lambda ref: num(ws[ref].value) or 0.0
    cats, books = parse_cats(ws, *P["cats"])
    hb, htot = parse_rows(ws, P["heat"], 20, "Heizkosten", "Info")
    mb, mtot = parse_rows(ws, P["mind"], 30, "Aufwandsminderungen", "Minderung")
    if hb:
        cats.append(dict(nr=20, name="Heizkosten (über Akonto/Techem abgerechnet)", typ="Info", stabz=None, total=htot, erw=0.0, n=len(hb), vgl=None))
    if mb:
        cats.append(dict(nr=30, name="Aufwandsminderungen", typ="Minderung", stabz=None, total=mtot, erw=0.0, n=len(mb), vgl=None))
    ausg, ef, total = g(P["tot"]["ausg"]), g(P["tot"]["ef"]), g(P["tot"]["total"])
    mind = abs(g(P["tot"]["mind"])) if "mind" in P["tot"] else 0.0
    catsum = sum(c["total"] for c in cats if c["typ"] == "Ausgabe")
    if abs(catsum - ausg) > 0.05:
        report.append(f"{P['per']}: Summe der Kategorien {catsum:.2f} ≠ ausgewiesene Ausgaben {ausg:.2f} (Differenz {ausg - catsum:.2f})")
    if abs(ausg + ef - mind - total) > 0.05:
        report.append(f"{P['per']}: Ausgaben {ausg:.2f} + EF {ef:.2f} − Minderungen {mind:.2f} ≠ Total {total:.2f}")

    # Rechnungsblaetter je Eigentuemer
    inv_sheets, akz_sheets = {}, {}
    for s in wb.worksheets:
        oid = owner_of_sheet(s.title)
        if not oid or s.title == P["sheet"]:
            continue
        is_inv = ("Rng" in s.title) or (P["per"] == "2022")
        (inv_sheets if is_inv else akz_sheets).setdefault(oid, []).append(s.title)
    umap = UNIT_OWNERS[P["units"]]
    stabz_owner = {}
    if P.get("stabz"):
        for r in range(11, 19):
            nm = txt(ws.cell(r, 2).value).lower()
            oid = next((k for k, (_, keys) in OWNERS.items() if any(x.split(",")[0] in nm for x in keys) and
                        (k not in ("E3", "E5") or (("stefanie" in nm) == (k == "E3")))), None)
            if oid:
                stabz_owner[oid] = stabz_owner.get(oid, 0) + (num(ws.cell(r, 7).value) or 0)
    owners, reDatum = [], None
    for oid in sorted(set(umap.values()) | set(inv_sheets), key=lambda x: int(x[1:])):
        if oid not in inv_sheets:
            report.append(f"{P['per']}: kein Rechnungsblatt für {OWNERS[oid][0]}")
            continue
        parts = [parse_invoice(wb[t]) for t in inv_sheets[oid]]
        reDatum = reDatum or sheet_date(wb[inv_sheets[oid][0]])
        my_units = [n for n, o in umap.items() if o == oid]
        wq = round(sum(next(u["wq"] for u in UNITS if u["nr"] == n) for n in my_units), 3)
        lines_units = [dict(nr=None, lang=u["lang"], wq=u["wq"], anteil=u["anteil"]) for p in parts for u in p["units"]]
        anteil_inv = r2(sum(p["anteil"] for p in parts))
        betrag = r2(sum(p["total"] for p in parts))
        direkt = [d for p in parts for d in p["direkt"]]
        akonto = [a for p in parts for a in p["akonto"]]
        soll = r2(total * wq)
        hinweis = None
        inv_wq = round(sum(u["wq"] for u in lines_units), 3)
        if abs(anteil_inv - soll) > 1:
            hinweis = (f"Rechnung damals: Anteil CHF {anteil_inv:,.2f} (Wertquote {inv_wq * 100:.1f} %). "
                       f"Nach Wertquote {wq * 100:.1f} % der Gesamtabrechnung wären es CHF {soll:,.2f}.").replace(",", "'")
            report.append(f"{P['per']}: {OWNERS[oid][0]}: Rechnung {anteil_inv:.2f} (WQ {inv_wq}) statt {soll:.2f} (WQ {wq})")
        a = parts[0]["addr"] + ["", "", ""]
        owners.append(dict(
            id=oid, kurz=OWNERS[oid][0], adr1=a[0], strasse=a[1], ort=a[2], einheiten=my_units, wq=wq,
            anteil=anteil_inv, direkt=r2(sum(d["betrag"] for d in direkt)), akontoGut=r2(-sum(x["betrag"] for x in akonto)),
            total=betrag, betrag=betrag, stabz=r2(stabz_owner[oid]) if oid in stabz_owner else None, hinweis=hinweis,
            lines=dict(units=lines_units, direkt=direkt, akonto=akonto), akontoNeu=[]))
        pdf_jobs[f"{P['per']}|{oid}"] = dict(file=f.name, sheets=inv_sheets[oid] + akz_sheets.get(oid, []))
    bank = None
    if P.get("bank"):
        bank = dict(bk=r2(g(P["bank"][0])), bkDatum=P["bank"][2], ef=r2(g(P["bank"][1])), efDatum=P["bank"][2])
    von, bis = dt.date.fromisoformat(P["von"]), dt.date.fromisoformat(P["bis"])
    doc = dict(
        per=P["per"], von=P["von"], bis=P["bis"],
        perText=f"{von:%d.%m.} – {bis:%d.%m.%Y}", status="archiv", stand=None, vgl=None,
        reDatum=reDatum, frist=30, rundung="Nein", akVorDatum=None, akNeuText=None, efJahr=None, bank=bank,
        iban=TEMPLATE["iban"], bankName=TEMPLATE["bankName"], verwaltung=TEMPLATE["verwaltung"],
        liegenschaft=TEMPLATE["liegenschaft"], gemeinschaft=TEMPLATE["gemeinschaft"],
        quelle=f.name[9:],
        totals=dict(ausgIst=r2(ausg), ausgErw=0.0, ausg=r2(ausg), ef=r2(ef), mind=r2(mind), totalIst=r2(total),
                    totalErw=0.0, total=r2(total), stabz=r2(g(P["stabz"])) if P.get("stabz") else None,
                    infoIst=htot, infoErw=0.0, direkt=r2(sum(o["direkt"] for o in owners))),
        einheiten=[dict(u, owner=umap[u["nr"]], mieter=None) for u in UNITS],
        owners=owners, kategorien=cats, buchungen=sorted(books + hb + mb, key=lambda b: (b["datum"] or "9")),
        updated=dt.date.today().isoformat(),
    )
    json.dump(doc, open(OUT / f"period-{P['per']}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{P['per']:8} Ausg {ausg:10.2f} EF {ef:8.2f} Mind {mind:8.2f} Total {total:10.2f} | Eigentümer "
          + ", ".join(f"{o['id']} {o['betrag']:.2f}" for o in owners))
json.dump(pdf_jobs, open(OUT / "pdf_jobs.json", "w"), ensure_ascii=False, indent=1)
print("\nAUFFÄLLIGKEITEN:")
print("\n".join(report))
