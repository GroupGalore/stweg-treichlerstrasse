"""API fuer das Portal der STWEG Treichlerstrasse 2.

Eine Lambda-Funktion hinter API Gateway (HTTP API, Cognito-JWT). Rollen kommen aus den
Cognito-Gruppen: verwaltung (alles), eigentuemer (Abrechnungen + eigene PDF), mieter (Haus-Infos).
Daten liegen als JSON/PDF im privaten Bucket DATA_BUCKET:

  data/periods/<Periode>.json    Abrechnung einer Periode (Gesamtuebersicht)
  data/payments/<Periode>.json   Zahlungseingaenge (nur Verwaltung)
  data/contacts.json             Versandadressen + Anrede je Eigentuemer (nur Verwaltung)
  data/mieter.json               Haus-Infos fuer alle
  data/sendlog.json              Versandprotokoll (nur Verwaltung)
  pdf/<Periode>/<Eigentuemer>.pdf
"""
import base64
import html
import json
import os
import re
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
    anrede = contact.get("anrede") or f"Guten Tag {o['adr1']}"
    subject = f"{'Provisorische Berechnung' if prov else 'Abrechnung'} Ausgaben und Erneuerungsfonds {p['per']} – Treichlerstrasse 2"
    tr = lambda a, b, bold=False: (f"<tr><td>{'<b>' if bold else ''}{e(a)}{'</b>' if bold else ''}</td>"
                                   f"<td align=\"right\">{'<b>' if bold else ''}{e(b)}{'</b>' if bold else ''}</td></tr>")
    rows = [tr(f"{u['lang']} (Wertquote {pct(u['wq'])} von {chf(p['totals']['total'])})", chf(u["anteil"])) for u in lines["units"]]
    rows += [tr(d["besch"], chf(d["betrag"])) for d in lines["direkt"]]
    rows += [tr(f"./. Akonto Hauswartung {a['kurz']} ({a['monate']} × {chf(a['mt'])}, vom {p['akVorDatum']})", chf(a["betrag"])) for a in lines["akonto"]]
    rows.append(tr("Total", chf(o["total"])))
    if abs(rund) >= 0.005:
        rows.append(tr("Rundung", chf(rund)))
    rows.append(tr("Hochrechnung" if prov else "Zu bezahlen", chf(o["betrag"]), True))
    b = [f"<p>{e(anrede)},</p>"]
    if prov:
        b.append(f"<p>Anbei die provisorische Berechnung der Ausgaben und des Erneuerungsfonds für die Periode "
                 f"{e(p['perText'])} (Stand {e(dmy(p.get('stand')))}). Es handelt sich noch nicht um eine Rechnung; "
                 f"die definitive Abrechnung folgt.</p>")
    else:
        b.append(f"<p>Anbei die Abrechnung der Ausgaben und des Erneuerungsfonds für die Periode {e(p['perText'])}.</p>")
    b.append("<table cellpadding=\"4\"><tr><th align=\"left\">Position</th><th align=\"right\">Betrag</th></tr>" + "".join(rows) + "</table>")
    if not prov:
        b.append(f"<p>{'Zahlbar bis ' + e(dmy(due)) + ' auf' if due else 'Zu überweisen auf'}: {e(p['iban'])}, {e(p['bankName'])}<br>"
                 f"Zahlungszweck: Ausgaben/EF {e(p['per'])} {e(o['kurz'])}</p>")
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
        b.append(f"<p>Die Übersicht der Gemeinschaft finden Sie im Portal: <a href=\"{e(SITE_URL)}\">{e(SITE_URL)}</a></p>")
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


def invite(email, role):
    what = {"verwaltung": "den Verwaltungsbereich", "eigentuemer": "die Abrechnungen der Gemeinschaft und Ihre eigene Abrechnung",
            "mieter": "Informationen und Mitteilungen rund um das Haus"}[role]
    body = (f"<p>Guten Tag</p><p>Für Sie wurde ein Zugang zum Portal der Stockwerkeigentümergemeinschaft Treichlerstrasse 2 eingerichtet. "
            f"Dort finden Sie {e(what)}.</p>"
            f"<p><a href=\"{e(SITE_URL)}\">{e(SITE_URL)}</a></p>"
            f"<p>Zum Anmelden geben Sie diese E-Mail-Adresse ein. Sie erhalten dann einen Code per E-Mail; ein Passwort brauchen Sie nicht.</p>"
            f"<p>Freundliche Grüsse<br>Die Verwaltung</p>")
    send_mail(email, "Ihr Zugang zum Portal Treichlerstrasse 2", body)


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
            users.append({"email": a.get("email", ""), "role": groups[0] if groups else "", "owner": a.get("custom:owner", ""),
                          "unit": a.get("custom:unit", ""), "status": u.get("UserStatus"), "enabled": u.get("Enabled", True)})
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
    m = re.match(rf"^rg-({PER})-(E\d{{1,3}})\.pdf$", name)
    if m:
        return f"pdf/{m.group(1)}/{m.group(2)}.pdf", "application/pdf"
    raise HttpError(400, f"Dateiname nicht erkannt: {name}")


# ------------------------------------------------------------------ routes
def route(method, path, event):
    user = who(event)
    if not user["groups"]:
        raise HttpError(403, "Diesem Zugang ist keine Rolle zugewiesen")
    admin = "verwaltung" in user["groups"]

    if method == "GET" and path == "/api/me":
        return {"email": user["email"], "roles": user["groups"], "owner": user["owner"], "unit": user["unit"]}

    if method == "GET" and path == "/api/periods":
        need(user, "verwaltung", "eigentuemer")
        docs = list_periods()
        for d in docs:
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
        url = s3().generate_presigned_url("get_object", ExpiresIn=300, Params={
            "Bucket": BUCKET, "Key": key, "ResponseContentDisposition": f'attachment; filename="Abrechnung-{per}-{owner}.pdf"'})
        return {"url": url}

    if not path.startswith("/api/admin/"):
        raise HttpError(404, "Unbekannte Adresse")
    need(user, "verwaltung")
    b = body_of(event) if method in ("POST", "PUT", "DELETE") else {}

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
