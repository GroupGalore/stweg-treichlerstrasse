"""API fuer das Portal der STWEG Treichlerstrasse 2.

Eine Lambda-Funktion hinter API Gateway (HTTP API, Cognito-JWT). Rollen kommen aus den
Cognito-Gruppen: verwaltung (alles), eigentuemer (Abrechnungen + eigene PDF), mieter (Haus-Infos).
Daten liegen als JSON/PDF im privaten Bucket DATA_BUCKET:

  data/periods/<Periode>.json    Abrechnung einer Periode (Gesamtuebersicht)
  data/payments/<Periode>.json   Zahlungseingaenge (nur Verwaltung)
  data/sicherung/<Periode>/      Stand der Abrechnung vor jeder Aenderung im Portal
  data/contacts.json             Versandadressen + Anrede je Eigentuemer (nur Verwaltung)
  data/mieter.json               Haus-Infos fuer alle
  data/sendlog.json              Versandprotokoll (nur Verwaltung)
  pdf/<Periode>/<Eigentuemer>.pdf
  data/versammlungen.json        Versammlungen mit Traktanden; Dateien unter versammlungen/<id>/
  data/nachrichten/<id>/<m>.json Nachrichten der Eigentuemer zu einer Versammlung
"""
import base64
import html
import json
import os
import re
import unicodedata
import secrets
import string
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

import abrechnung

BUCKET = os.environ.get("DATA_BUCKET", "")
POOL = os.environ.get("USER_POOL_ID", "")
SENDER = os.environ.get("SENDER", "")
SITE_URL = os.environ.get("SITE_URL", "")
ROLES = ("verwaltung", "eigentuemer", "mieter")
PER = r"(?:[IVX]+-)?\d{4}"  # Halbjahr (I-2026) oder ganzes Jahr (2023)
PER_RE = re.compile(rf"^{PER}$")
OWNER_RE = re.compile(r"^E\d{1,3}$")
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def split_emails(v):
    return [x.strip().lower() for x in re.split(r"[,;\s]+", v or "") if x.strip()]

_s3 = _ses = _idp = None


def s3():
    # Regionale Adresse und SigV4: Zuerich ist eine Opt-in-Region, die globale S3-Adresse
    # leitet dort um, was signierte Browser-Uploads (CORS) abbrechen laesst.
    global _s3
    if not _s3:
        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        kw = {"config": Config(signature_version="s3v4", s3={"addressing_style": "virtual"})}
        if region:
            kw.update(region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com")
        _s3 = boto3.client("s3", **kw)
    return _s3


def ses():
    global _ses
    _ses = _ses or boto3.client("sesv2", region_name=os.environ.get("SES_REGION") or None)
    return _ses


def idp():
    global _idp
    _idp = _idp or boto3.client("cognito-idp")
    return _idp


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------------ helpers
def resp(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json; charset=utf-8",
                                               "cache-control": "no-store"},
            "body": json.dumps(body, ensure_ascii=False)}


def get_json(key, default=None):
    try:
        obj = s3().get_object(Bucket=BUCKET, Key=key)
        return json.loads(obj["Body"].read())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return default
        raise


def put_json(key, data):
    s3().put_object(Bucket=BUCKET, Key=key, Body=json.dumps(data, ensure_ascii=False).encode(),
                    ContentType="application/json")


def exists(key):
    try:
        s3().head_object(Bucket=BUCKET, Key=key)
        return True
    except ClientError:
        return False


def body_of(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        return json.loads(raw)
    except ValueError:
        raise HttpError(400, "Ungültige Anfrage")


def who(event):
    c = event["requestContext"]["authorizer"]["jwt"]["claims"]
    raw = c.get("cognito:groups", "")
    if isinstance(raw, list):
        groups = raw
    else:
        groups = [g for g in re.split(r"[\s,\[\]]+", str(raw)) if g]
    return {"email": c.get("email", ""), "groups": [g for g in groups if g in ROLES],
            "owner": c.get("custom:owner", ""), "unit": c.get("custom:unit", "")}


def need(user, *roles):
    if not any(r in user["groups"] for r in roles):
        raise HttpError(403, "Kein Zugriff")


def chf(v):
    v = round(float(v or 0) + 0.0, 2)
    s = f"{abs(v):,.2f}".replace(",", "'")
    return f"CHF {'-' if v < 0 else ''}{s}"


def pct(v):
    return f"{100 * float(v or 0):.1f} %"


def dmy(s):
    if not s:
        return ""
    y, m, d = str(s)[:10].split("-")
    return f"{d}.{m}.{y}"


def e(s):
    return html.escape(str(s if s is not None else ""))


def list_periods():
    out = []
    pag = s3().get_paginator("list_objects_v2")
    for page in pag.paginate(Bucket=BUCKET, Prefix="data/periods/"):
        for o in page.get("Contents", []):
            doc = get_json(o["Key"])
            if doc and doc.get("per"):
                out.append(doc)
    return sorted(out, key=lambda d: d.get("von", ""))


def period(per):
    if not PER_RE.match(per or ""):
        raise HttpError(400, "Ungültige Periode")
    doc = get_json(f"data/periods/{per}.json")
    if not doc:
        raise HttpError(404, "Periode nicht gefunden")
    return doc


# ------------------------------------------------------------------ e-mail
def build_mail(p, o, contact, with_akonto):
    prov = p.get("status") == "vorläufig"
    lines = o["lines"]
    rund = round(o["betrag"] - o["total"], 2)
    due = None
    if not prov and p.get("frist") and p.get("reDatum"):
        due = (date.fromisoformat(p["reDatum"]) + timedelta(days=int(p["frist"]))).isoformat()
    anrede = contact.get("anrede") or f"Hallo {vorname(o['kurz'])}"
    subject = f"{'Provisorische Berechnung' if prov else 'Abrechnung'} Ausgaben und Erneuerungsfonds {p['per']} – Treichlerstrasse 2"
    tr = lambda a, b, bold=False: (f"<tr><td>{'<b>' if bold else ''}{e(a)}{'</b>' if bold else ''}</td>"
                                   f"<td align=\"right\">{'<b>' if bold else ''}{e(b)}{'</b>' if bold else ''}</td></tr>")
    rows = [tr(f"{u['lang']} (Wertquote {pct(u['wq'])} von {chf(p['totals']['total'])})", chf(u["anteil"])) for u in lines["units"]]
    rows += [tr(d["besch"], chf(d["betrag"])) for d in lines["direkt"]]
    rows += [tr(f"./. Akonto Hauswartung {a['kurz']} ({a['monate']} × {chf(a['mt'])}, vom {p['akVorDatum']})", chf(a["betrag"])) for a in lines["akonto"]]
    rows.append(tr("Total", chf(o["total"])))
    if abs(rund) >= 0.005:
        rows.append(tr("Rundung", chf(rund)))
    bez = None if prov else o.get("bezahlt")
    offen = round(o["betrag"] - (bez["betrag"] if bez else 0), 2)
    if bez:
        rows.append(tr(f"Bereits bezahlt ({dmy(bez['datum'])})", chf(-bez["betrag"])))
    rows.append(tr("Hochrechnung" if prov else "Guthaben" if offen < 0 else "Zu bezahlen", chf(abs(offen)), True))
    b = [f"<p>{e(anrede)},</p>"]
    if prov:
        b.append(f"<p>Anbei die provisorische Berechnung der Ausgaben und des Erneuerungsfonds für die Periode "
                 f"{e(p['perText'])} (Stand {e(dmy(p.get('stand')))}). Es handelt sich noch nicht um eine Rechnung; "
                 f"die definitive Abrechnung folgt.</p>")
    else:
        b.append(f"<p>Anbei die Abrechnung der Ausgaben und des Erneuerungsfonds für die Periode {e(p['perText'])}.</p>")
    b.append("<table cellpadding=\"4\"><tr><th align=\"left\">Position</th><th align=\"right\">Betrag</th></tr>" + "".join(rows) + "</table>")
    if not prov and offen > 0:
        b.append(f"<p>{'Zahlbar bis ' + e(dmy(due)) + ' auf' if due else 'Zu überweisen auf'}: {e(p['iban'])}, {e(p['bankName'])}<br>"
                 f"Zahlungszweck: Ausgaben/EF {e(p['per'])} {e(o['kurz'])}</p>")
    if o.get("efVoraus"):
        b.append(f"<p>{e(abrechnung.voraus_text(p, o, chf, dmy))}</p>")
    b.append(f"<p>Davon steuerlich abzugsfähig (gemäss Auskunft Treuhänder): {e(chf(o['stabz']))}</p>")
    if with_akonto and o.get("akontoNeu"):
        ak = ["<h3>Akontozahlungen " + e(p["akNeuText"]) + "</h3><table cellpadding=\"4\"><tr><th align=\"left\">Wohnung</th>"
              "<th align=\"left\">Hauswartung</th><th align=\"left\">Heizung</th><th align=\"right\">Total</th></tr>"]
        for a in o["akontoNeu"]:
            hz = f"{a['monate']} × {chf(a['hz'])}" if a.get("hz") else "direkt durch Techem"
            ak.append(f"<tr><td>{e(a['lang'])}</td><td>{e(a['monate'])} × {e(chf(a['hw']))}</td><td>{e(hz)}</td><td align=\"right\">{e(chf(a['total']))}</td></tr>")
            if a.get("ausgl"):
                ak.append(f"<tr><td colspan=\"3\">{e(a.get('ausglTxt') or 'Ausgleich')}</td><td align=\"right\">{e(chf(a['ausgl']))}</td></tr>")
        ak.append(f"</table><p>Zahlungszweck: Akonto {e(p['akNeuText'])}</p>")
        b.append("".join(ak))
    if SITE_URL:
        b.append(f"<p>Die Übersicht der Gemeinschaft findest du im Portal: <a href=\"{e(SITE_URL)}\">{e(SITE_URL)}</a></p>")
    b.append(f"<p>Freundliche Grüsse<br>Die Stockwerkeigentümergemeinschaft, vertreten durch {e(p['verwaltung'])}</p>")
    return subject, "\n".join(b)


def html_to_text(h):
    t = re.sub(r"</(p|tr|h3)>", "\n", h)
    t = re.sub(r"<br>", "\n", t)
    t = re.sub(r"</td>", "  ", t)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(re.sub(r"\n{3,}", "\n\n", t)).strip()


def send_mail(to, subject, html_body, attachment=None):
    to = split_emails(to) if isinstance(to, str) else list(to)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("STWEG Treichlerstrasse 2", SENDER))
    msg["To"] = ", ".join(to)
    msg["Reply-To"] = SENDER
    msg.set_content(html_to_text(html_body))
    msg.add_alternative(f"<html><body style=\"font-family:Arial,sans-serif;font-size:14px\">{html_body}</body></html>", subtype="html")
    if attachment:
        name, data = attachment
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    ses().send_email(FromEmailAddress=SENDER, Destination={"ToAddresses": to},
                     Content={"Raw": {"Data": msg.as_bytes()}})


def pdf_for(per, owner):
    key = f"pdf/{per}/{owner}.pdf"
    try:
        return s3().get_object(Bucket=BUCKET, Key=key)["Body"].read()
    except ClientError:
        return None


# ------------------------------------------------------------------ users
def random_password():
    chars = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(chars) for _ in range(32))
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw):
            return pw + "!"  # erfuellt auch Richtlinien, die ein Sonderzeichen verlangen


def ensure_user(email, role, owner="", unit=""):
    email = email.strip().lower()
    if not EMAIL_RE.match(email) or role not in ROLES:
        raise HttpError(400, "E-Mail oder Rolle ungültig")
    if owner and not OWNER_RE.match(owner):
        raise HttpError(400, "Eigentümer-ID ungültig")
    attrs = [{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"},
             {"Name": "custom:owner", "Value": owner or ""}, {"Name": "custom:unit", "Value": str(unit or "")}]
    created = False
    try:
        idp().admin_create_user(UserPoolId=POOL, Username=email, UserAttributes=attrs, MessageAction="SUPPRESS")
        created = True
    except ClientError as err:
        if err.response["Error"]["Code"] != "UsernameExistsException":
            raise
        idp().admin_update_user_attributes(UserPoolId=POOL, Username=email, UserAttributes=attrs[2:])
    # Anmeldung nur per E-Mail-Code: zufaelliges, nie mitgeteiltes Passwort setzt den Status auf CONFIRMED.
    if created:
        idp().admin_set_user_password(UserPoolId=POOL, Username=email, Password=random_password(), Permanent=True)
    for g in idp().admin_list_groups_for_user(UserPoolId=POOL, Username=email).get("Groups", []):
        if g["GroupName"] != role:
            idp().admin_remove_user_from_group(UserPoolId=POOL, Username=email, GroupName=g["GroupName"])
    idp().admin_add_user_to_group(UserPoolId=POOL, Username=email, GroupName=role)
    return created


def vorname(kurz):
    """«Zuegg, Robert u. Theres» -> «Robert und Theres»"""
    v = kurz.split(",", 1)[1].strip() if "," in kurz else kurz
    return v.replace(" u. ", " und ")


def invite(email, role):
    what = {"verwaltung": "den Verwaltungsbereich", "eigentuemer": "die Abrechnungen der Gemeinschaft und deine eigene Abrechnung",
            "mieter": "Informationen und Mitteilungen rund um das Haus"}[role]
    body = (f"<p>Hallo</p><p>Für dich wurde ein Zugang zum Portal der Stockwerkeigentümergemeinschaft Treichlerstrasse 2 eingerichtet. "
            f"Dort findest du {e(what)}.</p>"
            f"<p><a href=\"{e(SITE_URL)}\">{e(SITE_URL)}</a></p>"
            f"<p>Zum Anmelden gibst du diese E-Mail-Adresse ein. Du erhältst dann einen Code per E-Mail; ein Passwort brauchst du nicht.</p>"
            f"<p>Freundliche Grüsse<br>Die Verwaltung</p>")
    send_mail(email, "Dein Zugang zum Portal Treichlerstrasse 2", body)


def note_visit(email):
    """Merkt sich erste und letzte Anmeldung (Portalbesuch) je Zugang; neuer Besuch nach 30 Minuten Pause."""
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        return
    try:
        key = f"data/zugriffe/{email}.json"
        z = get_json(key, {}) or {}
        now = datetime.now(timezone.utc)
        last = z.get("letzte")
        if not last or (now - datetime.fromisoformat(last)).total_seconds() > 1800:
            z["besuche"] = int(z.get("besuche") or 0) + 1
        z.setdefault("erste", now.isoformat(timespec="seconds"))
        z["letzte"] = now.isoformat(timespec="seconds")
        put_json(key, z)
    except Exception as ex:  # Protokoll darf die Anmeldung nie verhindern
        print("Zugriff nicht vermerkt:", type(ex).__name__)


def list_users():
    users, token = [], None
    while True:
        kw = {"UserPoolId": POOL, "Limit": 60}
        if token:
            kw["PaginationToken"] = token
        r = idp().list_users(**kw)
        for u in r.get("Users", []):
            a = {x["Name"]: x["Value"] for x in u.get("Attributes", [])}
            groups = [g["GroupName"] for g in idp().admin_list_groups_for_user(UserPoolId=POOL, Username=u["Username"]).get("Groups", [])]
            z = get_json(f"data/zugriffe/{a.get('email', '').lower()}.json", {}) or {}
            users.append({"email": a.get("email", ""), "role": groups[0] if groups else "", "owner": a.get("custom:owner", ""),
                          "unit": a.get("custom:unit", ""), "status": u.get("UserStatus"), "enabled": u.get("Enabled", True),
                          "erste": z.get("erste"), "letzte": z.get("letzte"), "besuche": z.get("besuche", 0)})
        token = r.get("PaginationToken")
        if not token:
            return sorted(users, key=lambda x: (ROLES.index(x["role"]) if x["role"] in ROLES else 9, x["email"]))


# ------------------------------------------------------------------ upload
def upload_key(name):
    m = re.match(rf"^period-({PER})\.json$", name)
    if m:
        return f"data/periods/{m.group(1)}.json", "application/json"
    m = re.match(rf"^payments-({PER})\.json$", name)
    if m:
        return f"data/payments/{m.group(1)}.json", "application/json"
    if name == "mieter.json":
        return "data/mieter.json", "application/json"
    if name == "contacts.json":
        return "data/contacts.json", "application/json"
    m = re.match(rf"^rg-({PER})-(E\d{{1,3}})(?:_[A-Za-z0-9_-]{{1,80}})?\.pdf$", name)
    if m:
        return f"pdf/{m.group(1)}/{m.group(2)}.pdf", "application/pdf"
    m = re.match(r"^proj-(p[0-9a-f]{8})-(a\d{1,2}|x)-(d\d{1,2})\.([a-z]{3,4})$", name)
    if m and m.group(4) in DATEI_TYPEN:
        return f"projekte/{m.group(1)}/{m.group(2)}/{m.group(3)}.{m.group(4)}", DATEI_TYPEN[m.group(4)]
    if name == "versammlungen.json":
        return "data/versammlungen.json", "application/json"
    if name == "versammlungen-import.json":
        return "data/import/versammlungen.json", "application/json"
    m = re.match(r"^vers-(v[0-9a-f]{8})-(d\d{1,2})\.([a-z]{3,4})$", name)
    if m and m.group(3) in DATEI_TYPEN:
        return f"versammlungen/{m.group(1)}/{m.group(2)}.{m.group(3)}", DATEI_TYPEN[m.group(3)]
    m = re.match(r"^proj-(p[0-9a-f]{8})-(a\d{1,2})\.pdf$", name)
    if m:
        return f"projekte/{m.group(1)}/{m.group(2)}.pdf", "application/pdf"
    raise HttpError(400, f"Dateiname nicht erkannt: {name}")



# ------------------------------------------------------------------ Investitionsentscheide
PID_RE = re.compile(r"^p[0-9a-f]{8}$")
AID_RE = re.compile(r"^a\d{1,2}$")
KATEGORIEN = {"notwendig": "Notwendige bauliche Massnahme (Art. 647c ZGB)",
              "nuetzlich": "Nützliche bauliche Massnahme (Art. 647d ZGB)",
              "luxurioes": "Luxuriöse bauliche Massnahme (Art. 647e ZGB)",
              "verwaltung": "Wichtigere Verwaltungshandlung (Art. 647b ZGB)",
              "andere": "Anderer Beschluss"}
# Reglement: «Jeder Stockwerkeigentümer besitzt pro Wohnung ein Stimmrecht»; bei Stimmengleichheit
# entscheiden die Wertquoten, danach der Stichentscheid der Verwaltung.
REGELN = {"einfach": "Mehrheit aller Wohnungsstimmen",
          "doppelt": "Mehrheit aller Wohnungsstimmen, die zugleich mehr als die Hälfte der Wertquoten vertritt",
          "einstimmig": "Zustimmung aller Eigentümer"}
KOMPETENZ_VERWALTUNG = 5000.0  # Reglement § 16 Abs. 2
STIMMEN = ("ja", "nein", "enthaltung")
DID_RE = re.compile(r"^d\d{1,2}$")
DATEI_TYPEN = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
               "webp": "image/webp", "gif": "image/gif", "heic": "image/heic",
               "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
               "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
               "txt": "text/plain", "zip": "application/zip"}
BILDER = ("jpg", "jpeg", "png", "webp", "gif")
MAX_DATEIEN = 20


def now_ch():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Zurich"))
    except Exception:
        return datetime.now(timezone.utc) + timedelta(hours=1)


def current_owners():
    """Eigentümer und Wertquoten aus der neuesten laufenden (nicht archivierten) Periode."""
    docs = [d for d in list_periods() if d.get("status") != "archiv"]
    if not docs:
        raise HttpError(409, "Keine aktuelle Abrechnungsperiode mit Eigentümern vorhanden")
    d = docs[-1]
    return [{"id": o["id"], "kurz": o["kurz"], "wq": float(o["wq"]), "stimmen": max(1, len(o.get("einheiten") or [1]))}
            for o in d["owners"]], d


def r2(v):
    return round(float(v) + 1e-9, 2)


def split_costs(proj, owners, betrag):
    """Verteilt Kosten: EF-Entnahme nach Wertquote, Rest nach gewähltem Schlüssel."""
    betrag = float(betrag or 0)
    ef = min(float(proj.get("ef") or 0), betrag)
    rest = betrag - ef
    sw = sum(o["wq"] for o in owners) or 1
    key = proj.get("schluessel", "wertquote")
    ind = proj.get("individuell") or {}
    rows = []
    for o in owners:
        if key == "gleich":
            f = 1 / len(owners)
        elif key == "individuell":
            f = float(ind.get(o["id"], 0)) / 100
        else:
            f = o["wq"] / sw
        rows.append({"id": o["id"], "kurz": o["kurz"], "wq": o["wq"], "faktor": round(f, 6),
                     "ef": r2(ef * o["wq"] / sw), "rest": r2(rest * f)})
    for r in rows:
        r["total"] = r2(r["ef"] + r["rest"])
    return {"betrag": r2(betrag), "ef": r2(ef), "rest": r2(rest), "rows": rows}


def load_votes(pid):
    out = {}
    pag = s3().get_paginator("list_objects_v2")
    for page in pag.paginate(Bucket=BUCKET, Prefix=f"data/votes/{pid}/"):
        for o in page.get("Contents", []):
            oid = o["Key"].rsplit("/", 1)[-1][:-5]
            v = get_json(o["Key"])
            if v and OWNER_RE.match(oid):
                out[oid] = v
    return out


def tally(proj, owners, votes):
    """Zählt nach Wohnungsstimmen (ein Stimmrecht pro Wohnung) und Wertquoten, Basis: alle Wohnungen."""
    n = sum(o.get("stimmen", 1) for o in owners)
    sw = sum(o["wq"] for o in owners) or 1
    cnt = {k: 0 for k in STIMMEN}
    wq = {k: 0.0 for k in STIMMEN}
    for o in owners:
        st = (votes.get(o["id"]) or {}).get("stimme")
        if st in cnt:
            cnt[st] += o.get("stimmen", 1)
            wq[st] += o["wq"] / sw
    offen = n - sum(cnt.values())
    wq_offen = max(0.0, 1 - sum(wq.values()))
    regel = proj.get("regel", "einfach")
    hinweis = ""
    # Stimmengleichheit (alle haben abgestimmt, Ja = Nein): Wertquoten entscheiden, dann Stichentscheid
    gleich = offen == 0 and cnt["ja"] == cnt["nein"] and cnt["ja"] > 0
    kopf = cnt["ja"] > n / 2
    if gleich and regel != "einstimmig":
        if abs(wq["ja"] - wq["nein"]) < 1e-9:
            hinweis = "Stimmengleichheit auch nach Wertquoten: Stichentscheid der Verwaltung."
        else:
            kopf = wq["ja"] > wq["nein"]
            hinweis = "Stimmengleichheit: entschieden nach Wertquoten."
    quote = wq["ja"] > 0.5
    if regel == "einstimmig":
        ok = cnt["ja"] == n
        moeglich = cnt["nein"] == 0 and cnt["enthaltung"] == 0
    elif regel == "doppelt":
        ok = kopf and quote
        moeglich = (cnt["ja"] + offen) >= n / 2 and (wq["ja"] + wq_offen) > 0.5
    else:
        ok = kopf
        moeglich = (cnt["ja"] + offen) >= n / 2
    stand = "angenommen" if ok else ("stichentscheid" if hinweis.startswith("Stimmengleichheit auch") else
                                     "abgelehnt" if not moeglich or offen == 0 else "offen")
    return {"n": n, "abgegeben": n - offen, "offen": offen, "stimmen": cnt,
            "wq": {k: round(v, 4) for k, v in wq.items()}, "regel": regel, "regelText": REGELN.get(regel, ""),
            "mehrheit": ok, "stand": stand, "hinweis": hinweis,
            "zirkular": cnt["ja"] == n}


def frist_vorbei(proj):
    f = proj.get("frist")
    return bool(f) and now_ch().date().isoformat() > f


def load_projects():
    return get_json("data/projekte.json", {"projekte": []})["projekte"]


def save_projects(lst):
    put_json("data/projekte.json", {"projekte": lst})


def find_project(lst, pid):
    if not PID_RE.match(pid or ""):
        raise HttpError(400, "Ungültiges Projekt")
    for p in lst:
        if p["id"] == pid:
            return p
    raise HttpError(404, "Projekt nicht gefunden")


def clean_dateien(lst):
    dateien, seen = [], set()
    for d in (lst or [])[:MAX_DATEIEN]:
        did, ext = str(d.get("id") or ""), str(d.get("ext") or "").lower()
        if not DID_RE.match(did) or ext not in DATEI_TYPEN or did in seen:
            raise HttpError(400, "Ungültige Datei")
        seen.add(did)
        dateien.append({"id": did, "ext": ext, "name": str(d.get("name") or f"{did}.{ext}")[:120].strip()})
    return dateien


def with_thumbs(pid, folder, dateien):
    out = []
    for d in dateien or []:
        d = dict(d)
        if d["ext"] in BILDER:
            d["thumb"] = s3().generate_presigned_url("get_object", ExpiresIn=3600, Params={
                "Bucket": BUCKET, "Key": f"projekte/{pid}/{folder}/{d['id']}.{d['ext']}",
                "ResponseContentType": DATEI_TYPEN[d["ext"]], "ResponseContentDisposition": "inline"})
        out.append(d)
    return out


def all_files(proj):
    """Alle Anhänge eines Projekts als (Ordner, id, ext); Ordner «x» = Projekt, sonst Angebots-ID."""
    files = {("x", d["id"], d["ext"]) for d in proj.get("dateien", [])}
    files |= {(a["id"], d["id"], d["ext"]) for a in proj.get("angebote", []) for d in a.get("dateien", [])}
    return files


def clean_project(b, old=None):
    def txt(k, n):
        v = str(b.get(k, "") or "").strip()
        if len(v) > n:
            raise HttpError(400, f"{k} ist zu lang")
        return v
    p = dict(old or {})
    p["titel"] = txt("titel", 160)
    if not p["titel"]:
        raise HttpError(400, "Bitte einen Titel angeben")
    p["beschreibung"] = txt("beschreibung", 20000)
    p["kategorie"] = b.get("kategorie") if b.get("kategorie") in KATEGORIEN else "andere"
    p["regel"] = b.get("regel") if b.get("regel") in REGELN else "einfach"
    f = str(b.get("frist") or "")
    if f and not re.match(r"^\d{4}-\d{2}-\d{2}$", f):
        raise HttpError(400, "Ungültige Frist")
    p["frist"] = f
    p["schluessel"] = b.get("schluessel") if b.get("schluessel") in ("wertquote", "gleich", "individuell") else "wertquote"
    p["individuell"] = {}
    if p["schluessel"] == "individuell":
        ind = {k: float(v or 0) for k, v in (b.get("individuell") or {}).items() if OWNER_RE.match(k)}
        if abs(sum(ind.values()) - 100) > 0.05 or any(v < 0 for v in ind.values()):
            raise HttpError(400, "Der individuelle Schlüssel muss zusammen 100 % ergeben")
        p["individuell"] = ind
    try:
        p["ef"] = max(0.0, float(b.get("ef") or 0))
    except (TypeError, ValueError):
        raise HttpError(400, "Ungültige Entnahme aus dem Erneuerungsfonds")
    ang = []
    for i, a in enumerate((b.get("angebote") or [])[:10]):
        aid = a.get("id") if AID_RE.match(str(a.get("id") or "")) else None
        try:
            betrag = float(a.get("betrag") or 0)
        except (TypeError, ValueError):
            raise HttpError(400, "Ungültiger Angebotsbetrag")
        dateien = clean_dateien(a.get("dateien"))
        ang.append({"id": aid, "firma": str(a.get("firma") or "")[:120].strip(), "betrag": r2(betrag),
                    "datum": str(a.get("datum") or "")[:10], "notiz": str(a.get("notiz") or "")[:2000].strip(),
                    "empfohlen": bool(a.get("empfohlen")), "pdf": bool(a.get("pdf")), "dateien": dateien})
    used = {a["id"] for a in ang if a["id"]}
    n = 1
    for a in ang:
        if not a["id"]:
            while f"a{n}" in used:
                n += 1
            a["id"] = f"a{n}"
            used.add(a["id"])
    if ang and sum(a["empfohlen"] for a in ang) != 1:
        for a in ang:
            a["empfohlen"] = False
        ang[0]["empfohlen"] = True
    p["angebote"] = ang
    p["dateien"] = clean_dateien(b.get("dateien"))
    return p


def chosen_offer(proj):
    return next((a for a in proj.get("angebote", []) if a.get("empfohlen")), None)


COST_FIELDS = ("regel", "schluessel", "individuell", "ef", "angebote")


def project_view(proj, owners, user, admin):
    votes = load_votes(proj["id"])
    t = tally(proj, owners, votes)
    closed = proj.get("status") == "abgeschlossen"
    v = dict(proj)
    v["kategorieText"] = KATEGORIEN.get(proj.get("kategorie"), "")
    a = chosen_offer(proj)
    v["inKompetenz"] = bool(a) and a["betrag"] <= KOMPETENZ_VERWALTUNG
    v["fristVorbei"] = frist_vorbei(proj)
    v["splits"] = {a["id"]: split_costs(proj, owners, a["betrag"]) for a in proj.get("angebote", [])}
    v["angebote"] = [dict(a, dateien=with_thumbs(proj["id"], a["id"], a.get("dateien"))) for a in proj.get("angebote", [])]
    v["dateien"] = with_thumbs(proj["id"], "x", proj.get("dateien"))
    v["tally"] = proj.get("ergebnis") if closed and proj.get("ergebnis") else t
    v["abgestimmt"] = sorted(votes)
    mine = votes.get(user["owner"])
    v["meineStimme"] = mine
    if admin or closed:
        v["stimmen"] = {k: {"stimme": x.get("stimme"), "kommentar": x.get("kommentar", ""), "zeit": x.get("zeit")}
                        for k, x in votes.items()}
    return v


def project_mail(proj, owners, o, art):
    a = chosen_offer(proj)
    sp = split_costs(proj, owners, a["betrag"]) if a else None
    row = next((r for r in sp["rows"] if r["id"] == o["id"]), None) if sp else None
    titel = {"eroeffnet": "Abstimmung", "erinnerung": "Erinnerung: Abstimmung", "ergebnis": "Ergebnis der Abstimmung"}[art]
    subject = f"{titel}: {proj['titel']} (STWEG Treichlerstrasse 2)"
    parts = [f"<p>Hallo {e(vorname(o['kurz']))}</p>"]
    if art == "ergebnis":
        t = proj.get("ergebnis") or {}
        st = t.get("stimmen", {})
        parts.append(f"<p>Die Abstimmung über <b>{e(proj['titel'])}</b> ist abgeschlossen: "
                     f"{st.get('ja', 0)} Ja, {st.get('nein', 0)} Nein, {st.get('enthaltung', 0)} Enthaltungen "
                     f"({t.get('abgegeben', 0)} von {t.get('n', 0)} Wohnungsstimmen).</p>")
        parts.append("<p><b>" + ("Der Antrag ist angenommen." if t.get("stand") == "angenommen" else "Der Antrag ist nicht angenommen.") + "</b></p>")
    else:
        parts.append(f"<p>Im Portal liegt ein Investitionsantrag zur Abstimmung bereit: <b>{e(proj['titel'])}</b>.</p>")
        if a and row:
            parts.append(f"<p>Kosten gemäss empfohlenem Angebot ({e(a['firma'])}): {chf(a['betrag'])}"
                         + (f", davon {chf(sp['ef'])} aus dem Erneuerungsfonds" if sp["ef"] else "")
                         + f".<br>Dein Anteil: <b>{chf(row['total'])}</b>"
                         + (f" (davon {chf(row['rest'])} zusätzlich zu bezahlen)" if sp["ef"] else "") + ".</p>")
        if proj.get("frist"):
            parts.append(f"<p>Bitte stimme bis am <b>{dmy(proj['frist'])}</b> ab.</p>")
    parts.append(f'<p><a href="{e(SITE_URL)}/#projekte">Zum Portal</a></p><p>Freundliche Grüsse<br>Die Verwaltung</p>')
    return subject, "".join(parts)


# ------------------------------------------------------------------ Versammlungen
VID_RE = re.compile(r"^v[0-9a-f]{8}$")
MID_RE = re.compile(r"^m\d{20}[0-9a-f]{6}$")
VERS_STATUS = ("entwurf", "geplant", "durchgefuehrt")
VERS_ART = {"ordentlich": "Ordentliche Versammlung", "ausserordentlich": "Ausserordentliche Versammlung"}
DATEI_KAT = {"einladung": "Einladung", "protokoll": "Protokoll", "beilage": "Beilage"}
NACHRICHT_ART = {"nachricht": "Nachricht", "antrag": "Antrag zur Traktandenliste", "protokoll": "Bemerkung zum Protokoll"}
MAX_NACHRICHT = 4000


def load_meetings():
    lst = get_json("data/versammlungen.json", {"versammlungen": []})["versammlungen"]
    imp = get_json("data/import/versammlungen.json")
    if imp:
        # Import (z.B. Protokolle der Vorjahre): neue Versammlungen ergaenzen, bestehende bleiben unveraendert
        known = {v["id"] for v in lst}
        neu = [v for v in imp.get("versammlungen", []) if VID_RE.match(str(v.get("id", ""))) and v["id"] not in known]
        lst += neu
        save_meetings(lst)
        s3().delete_object(Bucket=BUCKET, Key="data/import/versammlungen.json")
        print("Versammlungen importiert:", len(neu))
    return lst


def save_meetings(lst):
    put_json("data/versammlungen.json", {"versammlungen": lst})


def find_meeting(lst, vid, admin=True):
    if not VID_RE.match(vid or ""):
        raise HttpError(400, "Ungültige Versammlung")
    for v in lst:
        if v["id"] == vid and (admin or v.get("status") != "entwurf"):
            return v
    raise HttpError(404, "Versammlung nicht gefunden")


def clean_meeting(b, old=None):
    v = dict(old or {})
    d = str(b.get("datum") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        raise HttpError(400, "Bitte ein Datum angeben")
    z = str(b.get("zeit") or "")
    if z and not re.match(r"^\d{2}:\d{2}$", z):
        raise HttpError(400, "Ungültige Uhrzeit")
    v.update(datum=d, zeit=z, ort=str(b.get("ort") or "")[:200].strip(),
             art=b.get("art") if b.get("art") in VERS_ART else "ordentlich",
             titel=str(b.get("titel") or "")[:160].strip(),
             status=b.get("status") if b.get("status") in VERS_STATUS else (v.get("status") or "entwurf"),
             hinweis=str(b.get("hinweis") or "")[:4000].strip(),
             protokoll=str(b.get("protokoll") or "")[:30000].strip())
    tr = []
    for t in (b.get("traktanden") or [])[:40]:
        titel = str(t.get("titel") or "").strip()[:200]
        if titel:
            tr.append({"titel": titel, "text": str(t.get("text") or "").strip()[:4000],
                       "projekt": t.get("projekt") if PID_RE.match(str(t.get("projekt") or "")) else ""})
    v["traktanden"] = tr
    ds = clean_dateien(b.get("dateien"))
    kats = {str(x.get("id")): x.get("kat") for x in (b.get("dateien") or [])}
    for x in ds:
        x["kat"] = kats.get(x["id"]) if kats.get(x["id"]) in DATEI_KAT else "beilage"
    v["dateien"] = ds
    return v


def load_messages(vid):
    out, token = [], None
    while True:
        kw = {"Bucket": BUCKET, "Prefix": f"data/nachrichten/{vid}/"}
        if token:
            kw["ContinuationToken"] = token
        r = s3().list_objects_v2(**kw)
        for o in r.get("Contents", []):
            m = get_json(o["Key"])
            if m:
                out.append(m)
        token = r.get("NextContinuationToken")
        if not token:
            return sorted(out, key=lambda m: m["id"])


def message_view(m, user, admin):
    x = {k: m.get(k) for k in ("id", "zeit", "text", "art", "von", "owner", "traktandum")}
    x["eigene"] = m.get("email") == user["email"] or (bool(user["owner"]) and m.get("owner") == user["owner"] and m.get("von") != "Verwaltung")
    x["loeschbar"] = admin or x["eigene"]
    return x


def meeting_view(v, user, admin, with_messages=True):
    x = dict(v)
    x["artText"] = VERS_ART.get(v.get("art"), "")
    x["vorbei"] = v.get("datum", "") < now_ch().date().isoformat()
    if with_messages:
        x["nachrichten"] = [message_view(m, user, admin) for m in load_messages(v["id"])]
    return x


def meeting_sort(lst):
    today = now_ch().date().isoformat()
    kommend = sorted([v for v in lst if v.get("datum", "") >= today and v.get("status") != "durchgefuehrt"], key=lambda v: v["datum"])
    rest = sorted([v for v in lst if v not in kommend], key=lambda v: v.get("datum", ""), reverse=True)
    return kommend + rest


# ------------------------------------------------------------------ Buchhaltung (nur Verwaltung)
def bearbeitbar(b, status):
    """Laedt die Periode zum Aendern; prueft Status, Version und ob die Berechnung den Bestand trifft."""
    p = period(b.get("per"))
    if p.get("status") != status:
        raise HttpError(409, "Diese Abrechnung ist archiviert und lässt sich nicht ändern" if p.get("status") == "archiv" else
                        "Diese Abrechnung ist definitiv abgeschlossen. Bitte zuerst wieder öffnen." if p.get("status") == "definitiv" else
                        "Diese Abrechnung ist nicht abgeschlossen")
    if int(b.get("rev") or 0) != int(p.get("rev") or 0):
        raise HttpError(409, "Die Abrechnung wurde inzwischen an anderer Stelle geändert. Bitte die Seite neu laden.")
    diff = abrechnung.abweichungen(p)
    if diff:
        raise HttpError(409, "Die gespeicherten Beträge stimmen nicht mit den Buchungen überein (" + ", ".join(diff) +
                        "). Zur Sicherheit wurde nichts geändert.")
    return p


def speichere_periode(alt, neu):
    """Erstellt zuerst alle PDF, sichert den alten Stand und schreibt dann Abrechnung und PDF."""
    import rechnung_pdf  # erst hier laden, damit die uebrigen Anfragen schnell bleiben
    neu["rev"] = int(alt.get("rev") or 0) + 1
    neu["updated"] = now_ch().date().isoformat()
    pdfs = {o["id"]: rechnung_pdf.erstelle(neu, o) for o in neu["owners"]}
    per = neu["per"]
    put_json(f"data/sicherung/{per}/{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{alt.get('rev') or 0}.json", alt)
    put_json(f"data/periods/{per}.json", neu)
    for oid, data in pdfs.items():
        s3().put_object(Bucket=BUCKET, Key=f"pdf/{per}/{oid}.pdf", Body=data, ContentType="application/pdf")
    neu["pdfs"] = sorted(pdfs)
    return neu


def buchhaltung(method, path, b):
    if method == "POST" and path == "/api/admin/abrechnung":
        alt = bearbeitbar(b, "vorläufig")
        neu = dict(alt, buchungen=abrechnung.pruefe_buchungen(alt, b.get("buchungen")))
        if b.get("bank") is not None:
            k = b["bank"]
            neu["bank"] = {"bk": abrechnung.zahl(k.get("bk"), "Betriebskonto"), "bkDatum": abrechnung.datum(k.get("bkDatum"), "Betriebskonto"),
                           "ef": abrechnung.zahl(k.get("ef"), "Erneuerungsfonds"), "efDatum": abrechnung.datum(k.get("efDatum"), "Erneuerungsfonds")}
        neu["stand"] = now_ch().date().isoformat()
        return speichere_periode(alt, abrechnung.berechne(neu))

    if method == "POST" and path == "/api/admin/abschluss":
        if b.get("aktion") == "oeffnen":
            alt = bearbeitbar(b, "definitiv")
            neu = dict(alt, status="vorläufig", stand=now_ch().date().isoformat())
            neu["owners"] = [{k: v for k, v in o.items() if k != "bezahlt"} for o in alt["owners"]]
        else:
            alt = bearbeitbar(b, "vorläufig")
            frist = int(abrechnung.zahl(b.get("frist"), "Zahlungsfrist"))
            if not 1 <= frist <= 365:
                raise HttpError(400, "Zahlungsfrist: bitte 1 bis 365 Tage angeben")
            neu = dict(alt, status="definitiv", stand=None, reDatum=abrechnung.datum(b.get("reDatum"), "Rechnungsdatum"), frist=frist)
            rg = get_json(f"data/payments/{alt['per']}.json", {}).get("rg", {})
            neu["owners"] = [dict(o, bezahlt=rg[o["id"]]) if rg.get(o["id"]) else dict(o) for o in alt["owners"]]
        return speichere_periode(alt, abrechnung.berechne(neu))

    if method == "PUT" and path == "/api/admin/vorauszahlung":
        # Vorauszahlung in den Erneuerungsfonds: wird auf der Abrechnung bestaetigt, aendert den Betrag nicht
        alt = bearbeitbar(b, "vorläufig")
        if b.get("owner") not in {o["id"] for o in alt["owners"]}:
            raise HttpError(400, "Eigentümer ungültig")
        betrag = abrechnung.zahl(b.get("betrag") or 0)
        if betrag < 0:
            raise HttpError(400, "Der Betrag darf nicht negativ sein")
        neu = abrechnung.berechne(alt)
        o = next(o for o in neu["owners"] if o["id"] == b["owner"])
        o.pop("efVoraus", None)
        if betrag:
            o["efVoraus"] = {"betrag": betrag, "datum": abrechnung.datum(b.get("datum"))}
        return speichere_periode(alt, neu)

    if method == "PUT" and path == "/api/admin/zahlung":
        p = period(b.get("per"))
        if p.get("status") == "archiv" or b.get("owner") not in {o["id"] for o in p["owners"]}:
            raise HttpError(400, "Eigentümer oder Periode ungültig")
        pay = get_json(f"data/payments/{p['per']}.json", {"rg": {}, "ak": {}})
        betrag = abrechnung.zahl(b.get("betrag") or 0)
        if betrag < 0:
            raise HttpError(400, "Der Betrag darf nicht negativ sein")
        if betrag:
            pay.setdefault("rg", {})[b["owner"]] = {"betrag": betrag, "datum": abrechnung.datum(b.get("datum"))}
        else:
            pay.setdefault("rg", {}).pop(b["owner"], None)
        put_json(f"data/payments/{p['per']}.json", pay)
        return pay
    return None


# ------------------------------------------------------------------ routes
def route(method, path, event):
    user = who(event)
    if not user["groups"]:
        raise HttpError(403, "Diesem Zugang ist keine Rolle zugewiesen")
    admin = "verwaltung" in user["groups"]

    if method == "GET" and path == "/api/me":
        note_visit(user["email"])
        return {"email": user["email"], "roles": user["groups"], "owner": user["owner"], "unit": user["unit"]}

    if method == "GET" and path == "/api/periods":
        need(user, "verwaltung", "eigentuemer")
        docs = list_periods()
        for d in docs:
            if not admin:
                for o in d.get("owners", []):
                    o.pop("hinweis", None)
                    if o["id"] != user["owner"]:
                        o.pop("bezahlt", None)
                        o.pop("efVoraus", None)
            d["pdfs"] = [o["id"] for o in d.get("owners", []) if (admin or o["id"] == user["owner"]) and exists(f"pdf/{d['per']}/{o['id']}.pdf")]
        return {"periods": docs, "owner": user["owner"]}

    if method == "GET" and path == "/api/mieter":
        return get_json("data/mieter.json", {})

    if method == "GET" and path == "/api/pdf":
        need(user, "verwaltung", "eigentuemer")
        q = event.get("queryStringParameters") or {}
        per, owner = q.get("per", ""), q.get("owner", "")
        if not PER_RE.match(per) or not OWNER_RE.match(owner):
            raise HttpError(400, "Ungültige Anfrage")
        if not admin and owner != user["owner"]:
            raise HttpError(403, "Kein Zugriff")
        key = f"pdf/{per}/{owner}.pdf"
        if not exists(key):
            raise HttpError(404, "Für diese Abrechnung gibt es noch kein PDF")
        doc = get_json(f"data/periods/{per}.json", {}) or {}
        kurz = next((o.get("kurz", "") for o in doc.get("owners", []) if o.get("id") == owner), "")
        name = re.sub(r"[^A-Za-z0-9_-]+", "", unicodedata.normalize("NFKD", kurz.replace(" u. ", "_und_").replace(", ", "_").replace(" ", "_")).encode("ascii", "ignore").decode())
        fn = f"Abrechnung_{per}_{name or owner}.pdf"
        url = s3().generate_presigned_url("get_object", ExpiresIn=300, Params={
            "Bucket": BUCKET, "Key": key, "ResponseContentDisposition": f'attachment; filename="{fn}"'})
        return {"url": url}


    # ---------------- Investitionsentscheide (Eigentümer und Verwaltung)
    if method == "GET" and path == "/api/projekte":
        need(user, "verwaltung", "eigentuemer")
        owners, d = current_owners()
        lst = [p for p in load_projects() if admin or p.get("status") in ("info", "offen", "abgeschlossen")]
        lst.sort(key=lambda p: ({"offen": 0, "info": 1, "entwurf": 2, "abgeschlossen": 3}.get(p.get("status"), 3), p.get("frist") or "9999", p.get("erstellt", "")))
        return {"projekte": [project_view(p, owners, user, admin) for p in lst], "owners": owners,
                "ef": (d.get("bank") or {}).get("ef"), "efDatum": (d.get("bank") or {}).get("efDatum"),
                "kategorien": KATEGORIEN, "regeln": REGELN, "owner": user["owner"]}

    if method == "GET" and path == "/api/projekt-pdf":
        need(user, "verwaltung", "eigentuemer")
        q = event.get("queryStringParameters") or {}
        proj = find_project(load_projects(), q.get("id", ""))
        aid = q.get("a", "")
        if not AID_RE.match(aid) or (not admin and proj.get("status") == "entwurf"):
            raise HttpError(404, "Nicht gefunden")
        a = next((x for x in proj.get("angebote", []) if x["id"] == aid), None)
        key = f"projekte/{proj['id']}/{aid}.pdf"
        if not a or not exists(key):
            raise HttpError(404, "Zu diesem Angebot gibt es kein PDF")
        fn = re.sub(r"[^A-Za-z0-9._-]+", "-", f"Angebot-{a['firma'] or aid}")[:60] + ".pdf"
        url = s3().generate_presigned_url("get_object", ExpiresIn=300, Params={
            "Bucket": BUCKET, "Key": key, "ResponseContentDisposition": f'attachment; filename="{fn}"'})
        return {"url": url}

    if method == "GET" and path == "/api/projekt-datei":
        need(user, "verwaltung", "eigentuemer")
        q = event.get("queryStringParameters") or {}
        proj = find_project(load_projects(), q.get("id", ""))
        if not admin and proj.get("status") == "entwurf":
            raise HttpError(404, "Nicht gefunden")
        folder = q.get("a", "")
        src = proj if folder == "x" else next((x for x in proj.get("angebote", []) if x["id"] == folder), None)
        d = next((x for x in (src or {}).get("dateien", []) if x["id"] == q.get("d")), None)
        if not d:
            raise HttpError(404, "Datei nicht gefunden")
        key = f"projekte/{proj['id']}/{folder}/{d['id']}.{d['ext']}"
        if not exists(key):
            raise HttpError(404, "Datei nicht gefunden")
        fn = re.sub(r"[^A-Za-z0-9._ -]+", "-", d["name"]).strip() or f"{d['id']}.{d['ext']}"
        if not fn.lower().endswith("." + d["ext"]):
            fn += "." + d["ext"]
        disp = "inline" if q.get("inline") and d["ext"] in BILDER + ("pdf",) else "attachment"
        url = s3().generate_presigned_url("get_object", ExpiresIn=300, Params={
            "Bucket": BUCKET, "Key": key, "ResponseContentType": DATEI_TYPEN[d["ext"]],
            "ResponseContentDisposition": f'{disp}; filename="{fn}"'})
        return {"url": url}

    m = re.match(r"^/api/projekte/(p[0-9a-f]{8})/stimme$", path)
    if method == "POST" and m:
        need(user, "eigentuemer")
        if not OWNER_RE.match(user["owner"] or ""):
            raise HttpError(403, "Dein Zugang ist keinem Eigentümer zugeordnet")
        proj = find_project(load_projects(), m.group(1))
        if proj.get("status") != "offen":
            raise HttpError(409, "Die Abstimmung ist nicht offen")
        if frist_vorbei(proj):
            raise HttpError(409, "Die Abstimmungsfrist ist abgelaufen")
        owners, _ = current_owners()
        if user["owner"] not in {o["id"] for o in owners}:
            raise HttpError(403, "Kein Stimmrecht für diesen Zugang")
        b = body_of(event)
        st = b.get("stimme")
        if st not in STIMMEN:
            raise HttpError(400, "Bitte Ja, Nein oder Enthaltung wählen")
        vote = {"stimme": st, "kommentar": str(b.get("kommentar") or "")[:1000].strip(),
                "zeit": datetime.now(timezone.utc).isoformat(timespec="seconds"), "email": user["email"]}
        put_json(f"data/votes/{proj['id']}/{user['owner']}.json", vote)
        return project_view(proj, owners, user, admin)

    # ---------------- Versammlungen (Eigentümer und Verwaltung)
    if method == "GET" and path == "/api/versammlungen":
        need(user, "verwaltung", "eigentuemer")
        lst = [v for v in load_meetings() if admin or v.get("status") != "entwurf"]
        projekte = {p["id"]: p["titel"] for p in load_projects() if admin or p.get("status") != "entwurf"}
        return {"versammlungen": [meeting_view(v, user, admin) for v in meeting_sort(lst)],
                "projekte": projekte, "kategorien": DATEI_KAT, "arten": VERS_ART, "nachrichtArten": NACHRICHT_ART}

    if method == "GET" and path == "/api/versammlung-datei":
        need(user, "verwaltung", "eigentuemer")
        q = event.get("queryStringParameters") or {}
        v = find_meeting(load_meetings(), q.get("id", ""), admin)
        d = next((x for x in v.get("dateien", []) if x["id"] == q.get("d")), None)
        key = f"versammlungen/{v['id']}/{d['id']}.{d['ext']}" if d else ""
        if not d or not exists(key):
            raise HttpError(404, "Datei nicht gefunden")
        fn = re.sub(r"[^A-Za-z0-9._ -]+", "-", d["name"]).strip() or f"{d['id']}.{d['ext']}"
        if not fn.lower().endswith("." + d["ext"]):
            fn += "." + d["ext"]
        disp = "inline" if q.get("inline") and d["ext"] in BILDER + ("pdf",) else "attachment"
        url = s3().generate_presigned_url("get_object", ExpiresIn=300, Params={
            "Bucket": BUCKET, "Key": key, "ResponseContentType": DATEI_TYPEN[d["ext"]],
            "ResponseContentDisposition": f'{disp}; filename="{fn}"'})
        return {"url": url}

    m = re.match(r"^/api/versammlungen/(v[0-9a-f]{8})/nachrichten$", path)
    if method == "POST" and m:
        need(user, "verwaltung", "eigentuemer")
        v = find_meeting(load_meetings(), m.group(1), admin)
        b = body_of(event)
        text = str(b.get("text") or "").strip()
        if not text:
            raise HttpError(400, "Bitte eine Nachricht eingeben")
        if len(text) > MAX_NACHRICHT:
            raise HttpError(400, f"Die Nachricht ist zu lang (höchstens {MAX_NACHRICHT} Zeichen)")
        if not admin and not OWNER_RE.match(user["owner"] or ""):
            raise HttpError(403, "Dein Zugang ist keinem Eigentümer zugeordnet")
        if len(load_messages(v["id"])) >= 500:
            raise HttpError(409, "Zu dieser Versammlung sind keine weiteren Nachrichten möglich")
        von = "Verwaltung" if admin and b.get("alsVerwaltung", True) else ""
        if not von:
            docs = [d for d in list_periods() if d.get("status") != "archiv"] or list_periods()
            owners = docs[-1].get("owners", []) if docs else []
            von = next((o.get("kurz") for o in owners if o.get("id") == user["owner"]), None) or user["owner"]
        tr = b.get("traktandum")
        tr = int(tr) if isinstance(tr, int) and 0 < tr <= len(v.get("traktanden", [])) else None
        ts = datetime.now(timezone.utc)
        msg = {"id": "m" + ts.strftime("%Y%m%d%H%M%S%f") + secrets.token_hex(3), "zeit": ts.isoformat(timespec="seconds"),
               "text": text, "art": b.get("art") if b.get("art") in NACHRICHT_ART else "nachricht",
               "von": von, "owner": "" if von == "Verwaltung" else user["owner"], "email": user["email"], "traktandum": tr}
        put_json(f"data/nachrichten/{v['id']}/{msg['id']}.json", msg)
        return meeting_view(v, user, admin)

    m = re.match(r"^/api/versammlungen/(v[0-9a-f]{8})/nachrichten/(m\d{20}[0-9a-f]{6})$", path)
    if method == "DELETE" and m:
        need(user, "verwaltung", "eigentuemer")
        v = find_meeting(load_meetings(), m.group(1), admin)
        key = f"data/nachrichten/{v['id']}/{m.group(2)}.json"
        msg = get_json(key)
        if not msg:
            raise HttpError(404, "Nachricht nicht gefunden")
        if not message_view(msg, user, admin)["loeschbar"]:
            raise HttpError(403, "Nur eigene Nachrichten können gelöscht werden")
        s3().delete_object(Bucket=BUCKET, Key=key)
        return meeting_view(v, user, admin)

    if not path.startswith("/api/admin/"):
        raise HttpError(404, "Unbekannte Adresse")
    need(user, "verwaltung")
    b = body_of(event) if method in ("POST", "PUT", "DELETE") else {}

    try:
        r = buchhaltung(method, path, b)
    except abrechnung.Fehler as err:
        raise HttpError(400, str(err))
    if r is not None:
        return r

    if method == "GET" and path == "/api/admin/state":
        pays = {}
        for d in list_periods():
            pays[d["per"]] = get_json(f"data/payments/{d['per']}.json", {"rg": {}, "ak": {}})
        return {"contacts": get_json("data/contacts.json", {}), "payments": pays,
                "sendlog": get_json("data/sendlog.json", [])[-300:], "users": list_users()}

    if method == "PUT" and path.startswith("/api/admin/contacts/"):
        oid = path.rsplit("/", 1)[1]
        if not OWNER_RE.match(oid):
            raise HttpError(400, "Eigentümer-ID ungültig")
        emails = split_emails(b.get("email"))
        bad = [x for x in emails if not EMAIL_RE.match(x)]
        if bad:
            raise HttpError(400, "E-Mail-Adresse ungültig: " + ", ".join(bad))
        email = ", ".join(emails)
        contacts = get_json("data/contacts.json", {})
        contacts[oid] = {"email": email, "anrede": (b.get("anrede") or "").strip()[:200]}
        put_json("data/contacts.json", contacts)
        return {"ok": True, "contacts": contacts}

    if method == "PUT" and path == "/api/admin/mieter":
        doc = {k: b.get(k) for k in ("kontakt", "infos", "mitteilungen", "waerme") if k in b}
        cur = get_json("data/mieter.json", {})
        cur.update(doc)
        cur["updated"] = date.today().isoformat()
        put_json("data/mieter.json", cur)
        return cur

    if method == "POST" and path in ("/api/admin/preview", "/api/admin/send") and \
            period(b.get("per")).get("status") == "archiv":
        raise HttpError(400, "Archivperiode: kein Versand. Das PDF kann im Portal geladen werden.")

    if method == "POST" and path == "/api/admin/preview":
        p = period(b.get("per"))
        o = next((x for x in p["owners"] if x["id"] == b.get("owner")), None)
        if not o:
            raise HttpError(404, "Eigentümer nicht gefunden")
        contact = get_json("data/contacts.json", {}).get(o["id"], {})
        subject, body = build_mail(p, o, contact, bool(b.get("withAkonto", True)))
        return {"to": contact.get("email", ""), "subject": subject, "html": body,
                "pdf": exists(f"pdf/{p['per']}/{o['id']}.pdf")}

    if method == "POST" and path == "/api/admin/send":
        p = period(b.get("per"))
        contacts = get_json("data/contacts.json", {})
        test = bool(b.get("test"))
        ids = b.get("owners") or []
        targets = [o for o in p["owners"] if o["id"] in ids]
        if test:
            targets = targets[:1] or p["owners"][:1]
        results, log = [], get_json("data/sendlog.json", [])
        for i, o in enumerate(targets):
            contact = contacts.get(o["id"], {})
            to = user["email"] if test else contact.get("email", "")
            if not to:
                results.append({"owner": o["id"], "ok": False, "error": "Keine E-Mail-Adresse"})
                continue
            subject, body = build_mail(p, o, contact, bool(b.get("withAkonto", True)))
            pdf = pdf_for(p["per"], o["id"])
            try:
                if i:
                    time.sleep(1.1)  # SES-Sandbox erlaubt 1 Mail pro Sekunde
                send_mail(to, ("[Test] " if test else "") + subject, body,
                          (f"Abrechnung-{p['per']}-{o['kurz'].split(',')[0]}.pdf", pdf) if pdf else None)
                results.append({"owner": o["id"], "ok": True, "to": to, "pdf": bool(pdf)})
                if not test:
                    log.append({"per": p["per"], "owner": o["id"], "to": to, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "pdf": bool(pdf), "by": user["email"]})
            except ClientError as err:
                results.append({"owner": o["id"], "ok": False, "error": err.response["Error"].get("Message", "SES-Fehler")})
        if not test:
            put_json("data/sendlog.json", log[-1000:])
        return {"results": results}


    if method == "POST" and path == "/api/admin/projekte":
        lst = load_projects()
        pid = b.get("id")
        if pid:
            old = find_project(lst, pid)
            new = clean_project(b, old)
            core = lambda q: [q.get(k) for k in COST_FIELDS[:-1]] + [[(a["id"], a["firma"], a["betrag"], a["empfohlen"]) for a in q.get("angebote", [])]]
            if old.get("status") != "entwurf" and load_votes(pid) and core(new) != core(old):
                raise HttpError(409, "Es wurden schon Stimmen abgegeben. Kosten, Angebote und Regeln lassen sich erst nach dem Zurücksetzen der Stimmen ändern.")
            lst[lst.index(old)] = new
            for folder, did, ext in all_files(old) - all_files(new):
                s3().delete_object(Bucket=BUCKET, Key=f"projekte/{pid}/{folder}/{did}.{ext}")
        else:
            new = clean_project(b)
            new.update(id="p" + secrets.token_hex(4), status="entwurf",
                       erstellt=datetime.now(timezone.utc).isoformat(timespec="seconds"), von=user["email"])
            lst.append(new)
        save_projects(lst)
        owners, _ = current_owners()
        return project_view(new, owners, user, True)

    if method == "DELETE" and path == "/api/admin/projekte":
        lst = load_projects()
        proj = find_project(lst, b.get("id"))
        if proj.get("status") != "entwurf":
            raise HttpError(409, "Nur Entwürfe können gelöscht werden")
        lst.remove(proj)
        save_projects(lst)
        return {"ok": True}

    if method == "POST" and path == "/api/admin/projekte/status":
        lst = load_projects()
        proj = find_project(lst, b.get("id"))
        st = b.get("status")
        owners, _ = current_owners()
        if st == "offen":
            if not proj.get("frist"):
                raise HttpError(400, "Bitte zuerst eine Abstimmungsfrist setzen")
            if not chosen_offer(proj):
                raise HttpError(400, "Bitte zuerst mindestens ein Angebot erfassen")
            proj.pop("ergebnis", None)
            proj["eroeffnet"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        elif st == "abgeschlossen":
            if proj.get("status") != "offen":
                raise HttpError(409, "Nur offene Abstimmungen können abgeschlossen werden")
            res = tally(proj, owners, load_votes(proj["id"]))
            if res["stand"] != "stichentscheid":
                res["stand"] = "angenommen" if res["mehrheit"] else "abgelehnt"
            res["am"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            res["owners"] = owners
            proj["ergebnis"] = res
        elif st == "info":
            if proj.get("status") not in ("entwurf", "info"):
                raise HttpError(409, "Nur Entwürfe können zur Information freigegeben werden")
        elif st == "entwurf":
            if load_votes(proj["id"]):
                raise HttpError(409, "Es gibt bereits Stimmen. Bitte zuerst die Stimmen zurücksetzen.")
        else:
            raise HttpError(400, "Ungültiger Status")
        proj["status"] = st
        save_projects(lst)
        return project_view(proj, owners, user, True)

    if method == "POST" and path == "/api/admin/projekte/reset":
        lst = load_projects()
        proj = find_project(lst, b.get("id"))
        keys = [f"data/votes/{proj['id']}/{k}.json" for k in load_votes(proj["id"])]
        for k in keys:
            s3().delete_object(Bucket=BUCKET, Key=k)
        proj.pop("ergebnis", None)
        if proj.get("status") == "abgeschlossen":
            proj["status"] = "offen"
        save_projects(lst)
        owners, _ = current_owners()
        return project_view(proj, owners, user, True)

    if method == "POST" and path == "/api/admin/projekte/mail":
        proj = find_project(load_projects(), b.get("id"))
        art = b.get("art")
        if art not in ("eroeffnet", "erinnerung", "ergebnis"):
            raise HttpError(400, "Ungültige Mitteilung")
        if proj.get("status") == "entwurf":
            raise HttpError(409, "Entwürfe werden nicht verschickt")
        owners, _ = current_owners()
        contacts = get_json("data/contacts.json", {})
        votes = load_votes(proj["id"])
        test = bool(b.get("test"))
        targets = owners[:1] if test else [o for o in owners if art != "erinnerung" or o["id"] not in votes]
        results = []
        for i, o in enumerate(targets):
            to = user["email"] if test else contacts.get(o["id"], {}).get("email", "")
            if not to:
                results.append({"owner": o["id"], "ok": False, "error": "Keine E-Mail-Adresse"})
                continue
            subject, body = project_mail(proj, owners, o, art)
            try:
                if i:
                    time.sleep(1.1)
                send_mail(to, ("[Test] " if test else "") + subject, body)
                results.append({"owner": o["id"], "ok": True, "to": to})
            except ClientError as err:
                results.append({"owner": o["id"], "ok": False, "error": err.response["Error"].get("Message", "SES-Fehler")})
        return {"results": results}

    if method == "POST" and path == "/api/admin/versammlungen":
        lst = load_meetings()
        if b.get("id"):
            old = find_meeting(lst, b["id"])
            new = clean_meeting(b, old)
            lst[lst.index(old)] = new
            gone = {(d["id"], d["ext"]) for d in old.get("dateien", [])} - {(d["id"], d["ext"]) for d in new["dateien"]}
            for did, ext in gone:
                s3().delete_object(Bucket=BUCKET, Key=f"versammlungen/{new['id']}/{did}.{ext}")
        else:
            new = clean_meeting(b)
            new.update(id="v" + secrets.token_hex(4), erstellt=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            lst.append(new)
        save_meetings(lst)
        return meeting_view(new, user, True)

    if method == "DELETE" and path == "/api/admin/versammlungen":
        lst = load_meetings()
        v = find_meeting(lst, b.get("id"))
        lst.remove(v)
        save_meetings(lst)
        for prefix in (f"versammlungen/{v['id']}/", f"data/nachrichten/{v['id']}/"):
            for o in s3().list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", []):
                s3().delete_object(Bucket=BUCKET, Key=o["Key"])
        return {"ok": True}

    if method == "POST" and path == "/api/admin/upload-url":
        key, ctype = upload_key(str(b.get("name", "")))
        url = s3().generate_presigned_url("put_object", ExpiresIn=600,
                                          Params={"Bucket": BUCKET, "Key": key, "ContentType": ctype})
        return {"url": url, "key": key, "contentType": ctype}

    if method == "POST" and path == "/api/admin/users":
        created = ensure_user(b.get("email", ""), b.get("role", ""), b.get("owner", ""), b.get("unit", ""))
        mailed, err = False, None
        if b.get("invite", True):
            try:
                invite(b["email"].strip().lower(), b["role"])
                mailed = True
            except ClientError as ex:
                err = ex.response["Error"].get("Message", "SES-Fehler")
        return {"created": created, "invited": mailed, "error": err, "users": list_users()}

    if method == "DELETE" and path == "/api/admin/users":
        email = (b.get("email") or "").strip().lower()
        if email == user["email"].lower():
            raise HttpError(400, "Den eigenen Zugang kann man nicht löschen")
        idp().admin_delete_user(UserPoolId=POOL, Username=email)
        return {"users": list_users()}

    raise HttpError(404, "Unbekannte Adresse")


# ------------------------------------------------------------------ CloudFormation custom resource
def cfn_respond(event, status, reason=""):
    body = json.dumps({"Status": status, "Reason": reason[:300] or "ok", "PhysicalResourceId": "admin-user",
                       "StackId": event["StackId"], "RequestId": event["RequestId"],
                       "LogicalResourceId": event["LogicalResourceId"], "Data": {}}).encode()
    req = urllib.request.Request(event["ResponseURL"], data=body, method="PUT",
                                 headers={"content-type": "", "content-length": str(len(body))})
    urllib.request.urlopen(req, timeout=10)


def handle_cfn(event):
    reason = ""
    try:
        if event["RequestType"] in ("Create", "Update"):
            email = event["ResourceProperties"]["Email"]
            created = ensure_user(email, "verwaltung")
            if created:
                try:
                    invite(email.strip().lower(), "verwaltung")
                except ClientError as ex:
                    reason = "Einladung nicht gesendet: " + ex.response["Error"].get("Message", "")
    except Exception as ex:  # das Ausrollen soll daran nicht scheitern
        reason = f"Admin-Zugang nicht angelegt: {ex}"
    cfn_respond(event, "SUCCESS", reason)


def handler(event, context):
    if "RequestType" in event and "ResponseURL" in event:
        return handle_cfn(event)
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath", "")
    try:
        return resp(200, route(method, path, event))
    except HttpError as err:
        return resp(err.status, {"error": err.message})
    except ClientError as err:
        print("AWS-Fehler", err)
        return resp(502, {"error": "Fehler bei AWS: " + err.response["Error"].get("Message", "")})
