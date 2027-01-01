"""Berechnung der Halbjahresabrechnung aus den Buchungen (gleiche Regeln wie die fruehere Excel-Datei).

Total   = Ausgaben + Einlage Erneuerungsfonds - Aufwandsminderungen, verteilt nach Wertquote.
Direkt  = einer Wohnung belastet, Info (Fernwaerme) und Erneuerungsfonds = nur Ausweis, nicht im Total.
Steuer  = Total minus Kategorien mit «Nein».
"""
import copy
import math
import re
from decimal import ROUND_HALF_UP, Decimal

DATUM_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RAPPEN, FUENFER = Decimal("0.01"), Decimal("0.05")


class Fehler(ValueError):
    pass


def D(v):
    return Decimal(str(v or 0))


def r2(v):
    return float(D(v).quantize(RAPPEN, ROUND_HALF_UP))


def r5(v):
    """Auf 5 Rappen runden."""
    return float((D(v) / FUENFER).quantize(Decimal("1"), ROUND_HALF_UP) * FUENFER)


def berechne(doc):
    """Gibt eine neu gerechnete Kopie der Periode zurueck. Aendert nur abgeleitete Werte."""
    d = copy.deepcopy(doc)
    buch = d["buchungen"]

    def summe(f):
        return sum((D(b["betrag"]) for b in buch if f(b)), Decimal(0))

    def typ(t, status=None):
        return summe(lambda b: b["typ"] == t and (status is None or (b.get("status") or "Ist") == status))

    for k in d["kategorien"]:
        mine = [b for b in buch if b["kat"] == k["nr"]]
        k["total"] = r2(sum((D(b["betrag"]) for b in mine), Decimal(0)))
        k["erw"] = r2(sum((D(b["betrag"]) for b in mine if b.get("status") == "Erwartet"), Decimal(0)))
        k["n"] = len(mine)
    ef = D(d["totals"].get("ef"))
    ausg, mind = typ("Ausgabe"), typ("Minderung")
    total = ausg + ef - mind
    ist = typ("Ausgabe", "Ist") + ef - typ("Minderung", "Ist")
    nein = {k["nr"] for k in d["kategorien"] if k["typ"] == "Ausgabe" and k.get("stabz") == "Nein"}
    stabz = total - summe(lambda b: b["kat"] in nein)
    d["totals"].update(
        ausgIst=r2(typ("Ausgabe", "Ist")), ausgErw=r2(typ("Ausgabe", "Erwartet")), ausg=r2(ausg), mind=r2(mind),
        totalIst=r2(ist), totalErw=r2(total - ist), total=r2(total), stabz=r2(stabz),
        infoIst=r2(typ("Info", "Ist")), infoErw=r2(typ("Info", "Erwartet")), direkt=r2(typ("Direkt")))
    for o in d["owners"]:
        lines = o["lines"]
        for u in lines["units"]:
            u["anteil"] = r2(total * D(u["wq"]))
        wq = sum((D(u["wq"]) for u in lines["units"]), Decimal(0))
        mine = [b for b in buch if b["typ"] == "Direkt" and b.get("einheit") in o["einheiten"]]
        lines["direkt"] = [{"besch": b["besch"], "betrag": r2(b["betrag"]), "einheit": b["einheit"]} for b in mine]
        direkt = sum((D(b["betrag"]) for b in mine), Decimal(0))
        akonto = -sum((D(a["betrag"]) for a in lines["akonto"]), Decimal(0))
        summe_o = total * wq + direkt - akonto
        o.update(anteil=r2(total * wq), direkt=r2(direkt), akontoGut=r2(akonto), total=r2(summe_o),
                 betrag=r5(summe_o) if d.get("rundung") == "Ja" else r2(summe_o), stabz=r2(stabz * wq))
    return d


def abweichungen(doc):
    """Vergleicht gespeicherte und neu gerechnete Werte; leer = die Berechnung stimmt ueberein."""
    neu, out = berechne(doc), []
    for k in ("ausg", "ef", "mind", "total", "stabz", "direkt"):
        if abs(float(doc["totals"].get(k) or 0) - neu["totals"][k]) > 0.011:
            out.append(k)
    for a, b in zip(doc["owners"], neu["owners"]):
        if any(abs(float(a.get(k) or 0) - b[k]) > 0.011 for k in ("anteil", "direkt", "akontoGut", "total", "betrag")):
            out.append(a["id"])
    return out


def zahl(v, was="Betrag"):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise Fehler(f"{was}: bitte eine Zahl angeben")
    if not math.isfinite(x) or abs(x) > 10_000_000:
        raise Fehler(f"{was}: ungültige Zahl")
    return r2(x)


def datum(v, was="Datum"):
    import datetime as dt
    v = str(v or "")
    try:
        if not DATUM_RE.match(v):
            raise ValueError
        dt.date.fromisoformat(v)
    except ValueError:
        raise Fehler(f"{was}: bitte ein gültiges Datum angeben")
    return v


def pruefe_buchungen(doc, liste):
    """Prueft und bereinigt die Buchungen. Der Typ kommt immer aus der Kategorie."""
    if not isinstance(liste, list) or len(liste) > 500:
        raise Fehler("Ungültige Buchungen")
    kats = {k["nr"]: k for k in doc["kategorien"]}
    einheiten = {u["nr"] for u in doc["einheiten"]}
    out = []
    for b in liste:
        if not isinstance(b, dict) or b.get("kat") not in kats:
            raise Fehler("Bitte eine Kategorie wählen")
        typ = kats[b["kat"]]["typ"]
        kred = str(b.get("kred") or "").strip()[:160]
        if not kred:
            raise Fehler("Bitte angeben, von wem die Rechnung oder Gutschrift ist")
        betrag = zahl(b.get("betrag"))
        if not betrag:
            raise Fehler("Der Betrag darf nicht null sein")
        einheit = None
        if typ == "Direkt":
            einheit = b.get("einheit")
            if einheit not in einheiten:
                raise Fehler("Bei einer Direktverrechnung bitte die Wohnung wählen")
        out.append({"datum": datum(b.get("datum")), "kat": b["kat"], "typ": typ, "kred": kred,
                    "besch": str(b.get("besch") or "").strip()[:400], "betrag": betrag, "einheit": einheit,
                    "status": "Erwartet" if b.get("status") == "Erwartet" else "Ist"})
    return out


def voraus_text(p, o, chf, dmy):
    """Bestaetigung einer Vorauszahlung in den Erneuerungsfonds (Rechnungs-PDF und E-Mail)."""
    v = o["efVoraus"]
    return (f"Vorauszahlung Erneuerungsfonds: {chf(v['betrag'])}, eingegangen am {dmy(v['datum'])}. "
            f"Sie wird {int(p['bis'][:4]) + 1} mit den Einlagen verrechnet und ist im obigen Betrag nicht enthalten.")
