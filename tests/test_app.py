"""Tests fuer das Backend (mit moto, ohne echtes AWS). Aufruf: python -m pytest tests"""
import json
import os
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("AWS_DEFAULT_REGION", "eu-central-2")

SAMPLE = {
    "per": "II-2026", "von": "2026-07-01", "bis": "2026-12-31", "perText": "01.07. – 31.12.2026",
    "status": "definitiv", "stand": None, "reDatum": "2027-01-15", "frist": 30, "akVorDatum": "02.07.2026",
    "akNeuText": "01.01. – 30.06.2027", "iban": "CH00 0000 0000 0000 0000 0", "bankName": "Beispielbank",
    "verwaltung": "Beispiel Verwaltung", "totals": {"total": 1000.0},
    "owners": [
        {"id": "E1", "kurz": "Muster, Anna", "adr1": "Frau Anna Muster", "betrag": 290.0, "total": 290.0, "stabz": 280.0,
         "lines": {"units": [{"nr": 1, "lang": "Wohnung A", "wq": 0.5, "anteil": 500.0}],
                   "direkt": [], "akonto": [{"kurz": "A", "monate": 6, "mt": 35, "betrag": -210.0}]},
         "akontoNeu": [{"nr": 1, "kurz": "A", "lang": "Wohnung A", "monate": 6, "hw": 35, "hz": 0, "ausgl": 0, "total": 210.0}]},
        {"id": "E2", "kurz": "Beispiel, Ben", "adr1": "Herrn Ben Beispiel", "betrag": 500.05, "total": 500.03, "stabz": 480.0,
         "lines": {"units": [{"nr": 2, "lang": "Wohnung B", "wq": 0.5, "anteil": 500.03}], "direkt": [], "akonto": []},
         "akontoNeu": []},
    ],
}


def ev(method, path, groups, owner="", email="x@example.ch", body=None, query=None):
    return {"requestContext": {"http": {"method": method},
                               "authorizer": {"jwt": {"claims": {"email": email, "cognito:groups": f"[{' '.join(groups)}]",
                                                                  "custom:owner": owner}}}},
            "rawPath": path, "body": json.dumps(body) if body is not None else None, "queryStringParameters": query}


@pytest.fixture
def env():
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="daten", CreateBucketConfiguration={"LocationConstraint": "eu-central-2"})
        cog = boto3.client("cognito-idp")
        pool = cog.create_user_pool(PoolName="p", UsernameAttributes=["email"],
                                    Schema=[{"Name": "owner", "AttributeDataType": "String", "Mutable": True},
                                            {"Name": "unit", "AttributeDataType": "String", "Mutable": True}])["UserPool"]["Id"]
        for g in ("verwaltung", "eigentuemer", "mieter"):
            cog.create_group(UserPoolId=pool, GroupName=g)
        os.environ.update(DATA_BUCKET="daten", USER_POOL_ID=pool, SENDER="verwaltung@example.ch", SITE_URL="https://portal.example")
        import importlib
        import app
        importlib.reload(app)
        app.put_json("data/periods/II-2026.json", SAMPLE)
        app.put_json("data/mieter.json", {"kontakt": {"name": "Verwaltung"}})
        sent = []
        app.send_mail = lambda to, subject, body, attachment=None: sent.append((to, subject, body, attachment))
        yield app, sent


def call(app, *a, **k):
    r = app.handler(ev(*a, **k), None)
    return r["statusCode"], json.loads(r["body"])


def test_roles(env):
    app, _ = env
    assert call(app, "GET", "/api/periods", ["mieter"])[0] == 403
    s, b = call(app, "GET", "/api/periods", ["eigentuemer"], owner="E1")
    assert s == 200 and b["periods"][0]["per"] == "II-2026" and b["owner"] == "E1"
    assert call(app, "GET", "/api/mieter", ["mieter"])[1]["kontakt"]["name"] == "Verwaltung"
    assert call(app, "GET", "/api/admin/state", ["eigentuemer"], owner="E1")[0] == 403
    assert call(app, "GET", "/api/me", [])[0] == 403


def test_pdf_access(env):
    app, _ = env
    app.s3().put_object(Bucket="daten", Key="pdf/II-2026/E1.pdf", Body=b"%PDF-1.4")
    assert call(app, "GET", "/api/pdf", ["eigentuemer"], owner="E2", query={"per": "II-2026", "owner": "E1"})[0] == 403
    s, b = call(app, "GET", "/api/pdf", ["eigentuemer"], owner="E1", query={"per": "II-2026", "owner": "E1"})
    assert s == 200 and "E1.pdf" in b["url"]
    s, b = call(app, "GET", "/api/periods", ["eigentuemer"], owner="E2")
    assert b["periods"][0]["pdfs"] == []


def test_contacts_preview_send(env):
    app, sent = env
    assert call(app, "PUT", "/api/admin/contacts/E1", ["verwaltung"], body={"email": "nope"})[0] == 400
    assert call(app, "PUT", "/api/admin/contacts/E1", ["verwaltung"], body={"email": "anna@example.ch"})[0] == 200
    s, b = call(app, "POST", "/api/admin/preview", ["verwaltung"], body={"per": "II-2026", "owner": "E1"})
    assert s == 200 and b["to"] == "anna@example.ch" and "CHF 290.00" in b["html"] and "Zahlbar bis 14.02.2027" in b["html"]
    app.s3().put_object(Bucket="daten", Key="pdf/II-2026/E1.pdf", Body=b"%PDF-1.4")
    s, b = call(app, "POST", "/api/admin/send", ["verwaltung"], body={"per": "II-2026", "owners": ["E1", "E2"]})
    assert [r["ok"] for r in b["results"]] == [True, False]
    assert sent[0][0] == "anna@example.ch" and sent[0][3][1] == b"%PDF-1.4"
    assert "Rundung" in call(app, "POST", "/api/admin/preview", ["verwaltung"], body={"per": "II-2026", "owner": "E2"})[1]["html"]
    s, b = call(app, "POST", "/api/admin/send", ["verwaltung"], email="admin@example.ch", body={"per": "II-2026", "owners": ["E2"], "test": True})
    assert b["results"][0]["to"] == "admin@example.ch" and sent[-1][1].startswith("[Test]")
    s, b = call(app, "PUT", "/api/admin/contacts/E2", ["verwaltung"], body={"email": "a@x.ch; B@y.ch"})
    assert b["contacts"]["E2"]["email"] == "a@x.ch, b@y.ch"
    call(app, "POST", "/api/admin/send", ["verwaltung"], body={"per": "II-2026", "owners": ["E2"]})
    assert sent[-1][0] == "a@x.ch, b@y.ch"
    log = call(app, "GET", "/api/admin/state", ["verwaltung"])[1]["sendlog"]
    assert len(log) == 2 and log[0]["owner"] == "E1"


def test_users_and_upload(env):
    app, sent = env
    s, b = call(app, "POST", "/api/admin/users", ["verwaltung"], body={"email": "Anna@Example.ch", "role": "eigentuemer", "owner": "E1"})
    assert s == 200 and b["created"] and b["users"][0]["owner"] == "E1" and b["users"][0]["role"] == "eigentuemer"
    assert sent[-1][0] == "anna@example.ch"
    s, b = call(app, "POST", "/api/admin/users", ["verwaltung"], body={"email": "anna@example.ch", "role": "mieter", "invite": False})
    assert not b["created"] and b["users"][0]["role"] == "mieter"
    assert call(app, "POST", "/api/admin/users", ["verwaltung"], body={"email": "x", "role": "mieter"})[0] == 400
    s, b = call(app, "POST", "/api/admin/upload-url", ["verwaltung"], body={"name": "rg-II-2026-E7.pdf"})
    assert b["key"] == "pdf/II-2026/E7.pdf"
    assert call(app, "POST", "/api/admin/upload-url", ["verwaltung"], body={"name": "contacts.json"})[1]["key"] == "data/contacts.json"
    assert call(app, "POST", "/api/admin/upload-url", ["verwaltung"], body={"name": "../x.json"})[0] == 400
    s, b = call(app, "DELETE", "/api/admin/users", ["verwaltung"], body={"email": "anna@example.ch"})
    assert b["users"] == []


def test_archive_year_periods(env):
    app, sent = env
    arch = dict(SAMPLE, per="2023", von="2023-01-01", status="archiv")
    app.put_json("data/periods/2023.json", arch)
    up = lambda n: call(app, "POST", "/api/admin/upload-url", ["verwaltung"], body={"name": n})[1].get("key")
    assert up("period-2023.json") == "data/periods/2023.json"
    assert up("rg-2023-E9.pdf") == "pdf/2023/E9.pdf"
    pers = [d["per"] for d in call(app, "GET", "/api/periods", ["verwaltung"])[1]["periods"]]
    assert "2023" in pers and "II-2026" in pers
    s, b = call(app, "POST", "/api/admin/send", ["verwaltung"], body={"per": "2023", "owners": ["E1"]})
    assert s == 400 and not sent
    assert call(app, "POST", "/api/admin/preview", ["verwaltung"], body={"per": "2023", "owner": "E1"})[0] == 400


def _three_owners(app):
    p = json.loads(json.dumps(SAMPLE))
    p["owners"] = [dict(p["owners"][0], id="E1", kurz="Muster, Anna", wq=0.6, einheiten=[1]),
                   dict(p["owners"][1], id="E2", kurz="Beispiel, Ben", wq=0.25, einheiten=[2]),
                   dict(p["owners"][1], id="E3", kurz="Dritt, Cleo", wq=0.15, einheiten=[3])]
    p["bank"] = {"ef": 50000, "efDatum": "2026-12-31"}
    app.put_json("data/periods/II-2026.json", p)


def test_projekt_split_and_tally(env):
    app, _ = env
    _three_owners(app)
    owners, _ = app.current_owners()
    sp = app.split_costs({"ef": 4000, "schluessel": "gleich"}, owners, 10000)
    assert sp["ef"] == 4000 and sp["rest"] == 6000
    assert [r["ef"] for r in sp["rows"]] == [2400, 1000, 600]          # EF immer nach Wertquote
    assert [r["rest"] for r in sp["rows"]] == [2000, 2000, 2000]
    assert sum(r["total"] for r in sp["rows"]) == 10000
    sp = app.split_costs({"ef": 20000}, owners, 10000)                 # Entnahme hoechstens Kosten
    assert sp["ef"] == 10000 and sp["rest"] == 0
    v = lambda **k: {o: {"stimme": s} for o, s in k.items()}
    t = app.tally({"regel": "einfach"}, owners, v(E2="ja", E3="ja", E1="nein"))
    assert t["stand"] == "angenommen" and not t["zirkular"]
    t = app.tally({"regel": "doppelt"}, owners, v(E2="ja", E3="ja", E1="nein"))
    assert t["stand"] == "abgelehnt"                                   # 2 von 3 Koepfen, aber nur 40 % Wertquote
    t = app.tally({"regel": "doppelt"}, owners, v(E1="ja"))
    assert t["stand"] == "offen"
    t = app.tally({"regel": "einstimmig"}, owners, v(E1="ja", E2="ja", E3="ja"))
    assert t["stand"] == "angenommen" and t["zirkular"]
    # Stimmrecht pro Wohnung: E1 mit zwei Wohnungen hat zwei Stimmen
    two = [dict(owners[0], stimmen=2), owners[1], owners[2]]
    t = app.tally({"regel": "einfach"}, two, v(E1="ja", E2="nein", E3="nein"))
    assert t["n"] == 4 and t["stimmen"]["ja"] == 2 and t["stand"] == "angenommen"     # 2:2, Wertquoten 60 % entscheiden
    assert "Wertquoten" in t["hinweis"]
    t = app.tally({"regel": "einfach"}, two, v(E1="nein", E2="ja", E3="ja"))
    assert t["stand"] == "abgelehnt"                                                   # 2:2, Ja nur 40 % Wertquote


def test_projekt_flow(env):
    app, sent = env
    _three_owners(app)
    adm = lambda m, p, b=None: call(app, m, p, ["verwaltung"], email="v@example.ch", body=b)
    s, p = adm("POST", "/api/admin/projekte", {"titel": "Dachsanierung", "kategorie": "nuetzlich", "regel": "doppelt",
                                               "ef": 1000, "angebote": [{"firma": "A AG", "betrag": 9000}, {"firma": "B AG", "betrag": 7000, "empfohlen": True}]})
    assert s == 200 and p["status"] == "entwurf" and [a["id"] for a in p["angebote"]] == ["a1", "a2"]
    pid = p["id"]
    assert call(app, "GET", "/api/projekte", ["eigentuemer"], owner="E1")[1]["projekte"] == []   # Entwurf unsichtbar
    assert call(app, "GET", "/api/projekte", ["mieter"])[0] == 403
    # zur Information: sichtbar, aber keine Stimmabgabe
    assert adm("POST", "/api/admin/projekte/status", {"id": pid, "status": "info"})[1]["status"] == "info"
    assert [x["id"] for x in call(app, "GET", "/api/projekte", ["eigentuemer"], owner="E1")[1]["projekte"]] == [pid]
    assert call(app, "POST", f"/api/projekte/{pid}/stimme", ["eigentuemer"], owner="E1", body={"stimme": "ja"})[0] == 409
    assert adm("POST", "/api/admin/projekte/status", {"id": pid, "status": "entwurf"})[1]["status"] == "entwurf"
    assert adm("POST", "/api/admin/projekte/status", {"id": pid, "status": "offen"})[0] == 400  # keine Frist
    p["frist"] = "2999-01-31"
    assert adm("POST", "/api/admin/projekte", p)[0] == 200
    assert adm("POST", "/api/admin/projekte/status", {"id": pid, "status": "offen"})[1]["status"] == "offen"
    up = adm("POST", "/api/admin/upload-url", {"name": f"proj-{pid}-a2.pdf"})[1]
    assert up["key"] == f"projekte/{pid}/a2.pdf"
    # Abstimmen
    vote = lambda o, st: call(app, "POST", f"/api/projekte/{pid}/stimme", ["eigentuemer"], owner=o, body={"stimme": st})
    assert vote("E1", "vielleicht")[0] == 400
    assert call(app, "POST", f"/api/projekte/{pid}/stimme", ["mieter"], body={"stimme": "ja"})[0] == 403
    s, v = vote("E1", "nein")
    assert s == 200 and v["meineStimme"]["stimme"] == "nein" and "stimmen" not in v   # Einzelstimmen erst nach Abschluss
    s, v = vote("E1", "ja")                                                          # Stimme aendern
    assert v["tally"]["stimmen"]["ja"] == 1 and v["tally"]["abgegeben"] == 1
    vote("E2", "nein")
    # Kosten aendern geht nicht mehr, Beschreibung schon
    p2 = dict(p, beschreibung="Neu")
    assert adm("POST", "/api/admin/projekte", dict(p2, ef=0))[0] == 409
    assert adm("POST", "/api/admin/projekte", p2)[0] == 200
    app.put_json("data/contacts.json", {k: {"email": f"{k}@example.ch"} for k in ("E1", "E2", "E3")})
    s, r = adm("POST", "/api/admin/projekte/mail", {"id": pid, "art": "erinnerung"})
    assert s == 200 and [x["owner"] for x in r["results"]] == ["E3"]
    assert "Dein Anteil" in sent[-1][2]
    s, p = adm("POST", "/api/admin/projekte/status", {"id": pid, "status": "abgeschlossen"})
    assert p["tally"]["stand"] == "abgelehnt"           # 60 % Wertquote, aber nur 1 von 3 Koepfen (doppeltes Mehr)
    assert vote("E3", "ja")[0] == 409                                                # geschlossen
    o = call(app, "GET", "/api/projekte", ["eigentuemer"], owner="E2")[1]["projekte"][0]
    assert o["stimmen"]["E1"]["stimme"] == "ja"
    assert adm("DELETE", "/api/admin/projekte", {"id": pid})[0] == 409


def test_projekt_dateien(env):
    app, _ = env
    _three_owners(app)
    adm = lambda m, p, b=None, q=None: call(app, m, p, ["verwaltung"], email="v@example.ch", body=b, query=q)
    p = adm("POST", "/api/admin/projekte", {"titel": "Lift", "angebote": [{"firma": "A AG", "betrag": 9000}]})[1]
    pid = p["id"]
    up = adm("POST", "/api/admin/upload-url", {"name": f"proj-{pid}-a1-d1.jpg"})[1]
    assert up["key"] == f"projekte/{pid}/a1/d1.jpg" and up["contentType"] == "image/jpeg"
    assert adm("POST", "/api/admin/upload-url", {"name": f"proj-{pid}-a1-d1.exe"})[0] == 400
    for k in ("a1/d1.jpg", "a1/d2.pdf"):
        app.s3().put_object(Bucket="daten", Key=f"projekte/{pid}/{k}", Body=b"x")
    p["angebote"][0]["dateien"] = [{"id": "d1", "ext": "jpg", "name": "Ansicht.jpg"}, {"id": "d2", "ext": "pdf", "name": "Produktblatt"}]
    s, v = adm("POST", "/api/admin/projekte", p)
    assert s == 200 and "thumb" in v["angebote"][0]["dateien"][0] and "thumb" not in v["angebote"][0]["dateien"][1]
    assert adm("POST", "/api/admin/projekte", dict(p, angebote=[dict(p["angebote"][0], dateien=[{"id": "x", "ext": "pdf"}])]))[0] == 400
    s, r = adm("GET", "/api/projekt-datei", q={"id": pid, "a": "a1", "d": "d2"})
    assert s == 200 and "Produktblatt.pdf" in r["url"]
    # Entwurf: Eigentuemer sehen keine Dateien
    assert call(app, "GET", "/api/projekt-datei", ["eigentuemer"], owner="E1", query={"id": pid, "a": "a1", "d": "d2"})[0] == 404
    # Datei entfernen loescht auch das Objekt
    p["angebote"][0]["dateien"] = p["angebote"][0]["dateien"][:1]
    adm("POST", "/api/admin/projekte", p)
    assert not app.exists(f"projekte/{pid}/a1/d2.pdf") and app.exists(f"projekte/{pid}/a1/d1.jpg")
    # Projekt-Anhaenge
    assert adm("POST", "/api/admin/upload-url", {"name": f"proj-{pid}-x-d1.png"})[1]["key"] == f"projekte/{pid}/x/d1.png"
    app.s3().put_object(Bucket="daten", Key=f"projekte/{pid}/x/d1.png", Body=b"x")
    s, v = adm("POST", "/api/admin/projekte", dict(p, dateien=[{"id": "d1", "ext": "png", "name": "Skizze.png"}]))
    assert s == 200 and v["dateien"][0]["thumb"]
    assert adm("GET", "/api/projekt-datei", q={"id": pid, "a": "x", "d": "d1"})[0] == 200
    adm("POST", "/api/admin/projekte", dict(p, dateien=[]))
    assert not app.exists(f"projekte/{pid}/x/d1.png")


def test_versammlungen(env):
    app, _ = env
    adm = lambda m, p, b=None, q=None: call(app, m, p, ["verwaltung"], email="v@example.ch", body=b, query=q)
    own = lambda m, p, o="E1", email="anna@example.ch", b=None, q=None: call(app, m, p, ["eigentuemer"], owner=o, email=email, body=b, query=q)
    assert adm("POST", "/api/admin/versammlungen", {"titel": "ohne Datum"})[0] == 400
    s, v = adm("POST", "/api/admin/versammlungen", {"datum": "2099-12-16", "zeit": "19:00", "ort": "Waschküche",
               "traktanden": [{"titel": "Begrüssung"}, {"titel": "Abrechnung", "text": "II-2026"}, {"titel": ""}]})
    vid = v["id"]
    assert s == 200 and v["status"] == "entwurf" and len(v["traktanden"]) == 2 and v["nachrichten"] == []
    # Entwurf: fuer Eigentuemer unsichtbar
    assert own("GET", "/api/versammlungen")[1]["versammlungen"] == []
    assert own("POST", f"/api/versammlungen/{vid}/nachrichten", b={"text": "Hallo"})[0] == 404
    assert call(app, "GET", "/api/versammlungen", ["mieter"])[0] == 403
    # Protokoll einer frueheren Versammlung mit Datei
    s, alt = adm("POST", "/api/admin/versammlungen", {"datum": "2025-12-10", "status": "durchgefuehrt"})
    up = adm("POST", "/api/admin/upload-url", {"name": f"vers-{alt['id']}-d1.pdf"})[1]
    assert up["key"] == f"versammlungen/{alt['id']}/d1.pdf"
    app.s3().put_object(Bucket="daten", Key=up["key"], Body=b"%PDF")
    adm("POST", "/api/admin/versammlungen", dict(alt, dateien=[{"id": "d1", "ext": "pdf", "name": "Protokoll 2025", "kat": "protokoll"}]))
    v["status"] = "geplant"
    adm("POST", "/api/admin/versammlungen", v)
    lst = own("GET", "/api/versammlungen")[1]["versammlungen"]
    assert [x["id"] for x in lst] == [vid, alt["id"]] and lst[1]["dateien"][0]["kat"] == "protokoll" and lst[1]["vorbei"]
    s, r = own("GET", "/api/versammlung-datei", q={"id": alt["id"], "d": "d1"})
    assert s == 200 and "Protokoll%202025.pdf" in r["url"] or "Protokoll 2025.pdf" in r["url"]
    # Nachrichten
    assert own("POST", f"/api/versammlungen/{vid}/nachrichten", b={"text": "  "})[0] == 400
    s, x = own("POST", f"/api/versammlungen/{vid}/nachrichten", b={"text": "Bitte Velokeller traktandieren", "art": "antrag", "traktandum": 2})
    assert s == 200 and x["nachrichten"][0]["von"] == "Muster, Anna" and x["nachrichten"][0]["eigene"] and x["nachrichten"][0]["traktandum"] == 2
    assert "email" not in x["nachrichten"][0]
    mid = x["nachrichten"][0]["id"]
    # anderer Eigentuemer sieht sie, darf sie nicht loeschen
    y = own("GET", "/api/versammlungen", o="E2", email="ben@example.ch")[1]["versammlungen"][0]["nachrichten"][0]
    assert not y["eigene"] and not y["loeschbar"]
    assert own("DELETE", f"/api/versammlungen/{vid}/nachrichten/{mid}", o="E2", email="ben@example.ch")[0] == 403
    # zweite Adresse desselben Eigentuemers darf
    assert own("GET", "/api/versammlungen", email="anna2@example.ch")[1]["versammlungen"][0]["nachrichten"][0]["loeschbar"]
    s, x = adm("POST", f"/api/versammlungen/{vid}/nachrichten", {"text": "Ist vorgemerkt."})
    assert x["nachrichten"][1]["von"] == "Verwaltung"
    assert own("DELETE", f"/api/versammlungen/{vid}/nachrichten/{mid}")[0] == 200
    assert len(adm("GET", "/api/versammlungen")[1]["versammlungen"][0]["nachrichten"]) == 1
    # Loeschen der Versammlung entfernt Dateien und Nachrichten
    assert adm("DELETE", "/api/admin/versammlungen", {"id": alt["id"]})[0] == 200
    assert not app.exists(f"versammlungen/{alt['id']}/d1.pdf")
    adm("DELETE", "/api/admin/versammlungen", {"id": vid})
    assert app.s3().list_objects_v2(Bucket="daten", Prefix="data/nachrichten/").get("KeyCount", 0) == 0


def test_zugriffe(env):
    app, _ = env
    call(app, "GET", "/api/me", ["eigentuemer"], owner="E1", email="Anna@Example.ch")
    call(app, "GET", "/api/me", ["eigentuemer"], owner="E1", email="anna@example.ch")
    z = app.get_json("data/zugriffe/anna@example.ch.json")
    assert z["besuche"] == 1 and z["erste"] and z["letzte"]


def test_hinweis_nur_verwaltung(env):
    app, _ = env
    d = app.get_json("data/periods/II-2026.json") or {}
    for per in [k["Key"] for k in app.s3().list_objects_v2(Bucket="daten", Prefix="data/periods/").get("Contents", [])]:
        doc = app.get_json(per); doc["owners"][0]["hinweis"] = "intern"; app.put_json(per, doc)
    own = call(app, "GET", "/api/periods", ["eigentuemer"], owner="E1")[1]["periods"]
    assert all("hinweis" not in o for d in own for o in d["owners"])
    adm = call(app, "GET", "/api/periods", ["verwaltung"], email="v@example.ch")[1]["periods"]
    assert any(o.get("hinweis") == "intern" for d in adm for o in d["owners"])


def test_versammlungen_import(env):
    app, _ = env
    adm = lambda m, p, b=None: call(app, m, p, ["verwaltung"], email="v@example.ch", body=b)
    s, v = adm("POST", "/api/admin/versammlungen", {"datum": "2099-12-16", "status": "geplant"})
    assert adm("POST", "/api/admin/upload-url", {"name": "versammlungen-import.json"})[1]["key"] == "data/import/versammlungen.json"
    app.put_json("data/import/versammlungen.json", {"versammlungen": [
        {"id": "v00000001", "datum": "2023-03-08", "status": "durchgefuehrt", "traktanden": [{"titel": "Verwaltung"}], "dateien": []},
        {"id": v["id"], "datum": "1999-01-01", "status": "durchgefuehrt"}]})
    lst = call(app, "GET", "/api/versammlungen", ["eigentuemer"], owner="E1")[1]["versammlungen"]
    assert [x["id"] for x in lst] == [v["id"], "v00000001"] and lst[0]["datum"] == "2099-12-16"
    assert not app.exists("data/import/versammlungen.json")


def test_versammlung_protokolltext(env):
    app, _ = env
    s, v = call(app, "POST", "/api/admin/versammlungen", ["verwaltung"], email="v@example.ch",
                body={"datum": "2026-12-16", "status": "durchgefuehrt", "protokoll": "ENTSCHEIDE\n- Fenster abdichten"})
    assert s == 200 and v["protokoll"].startswith("ENTSCHEIDE")
    lst = call(app, "GET", "/api/versammlungen", ["eigentuemer"], owner="E1")[1]["versammlungen"]
    assert lst[0]["protokoll"] == "ENTSCHEIDE\n- Fenster abdichten"


def test_upload_rg_mit_name(env):
    app, _ = env
    r = call(app, "POST", "/api/admin/upload-url", ["verwaltung"], email="v@example.ch", body={"name": "rg-II-2026-E3_Jacksch_Stefanie.pdf"})[1]
    assert r["key"] == "pdf/II-2026/E3.pdf"


# ---------------- Buchhaltung im Portal
def _buch_periode(app):
    """Erfundene Periode: zwei Eigentuemer, drei Wohnungen."""
    import abrechnung
    def owner(i, kurz, units):
        return {"id": i, "kurz": kurz, "adr1": f"Frau {kurz.split(', ')[1]} {kurz.split(',')[0]}", "strasse": "Musterweg 3a", "ort": "8000 Zürich",
                "einheiten": [u[0] for u in units], "wq": sum(u[1] for u in units),
                "lines": {"units": [{"nr": n, "lang": f"Wohnung {n}", "wq": w, "anteil": 0} for n, w in units], "direkt": [],
                          "akonto": [{"kurz": f"W{n}", "monate": 6, "mt": 30, "betrag": -180.0} for n, w in units]},
                "akontoNeu": [{"nr": n, "kurz": f"W{n}", "lang": f"Wohnung {n}", "monate": 6, "hw": 30, "hz": 0, "ausgl": 0, "total": 180.0} for n, w in units]}
    kat = lambda nr, name, typ, st=None: {"nr": nr, "name": name, "typ": typ, "stabz": st, "vgl": 0}
    buch = lambda k, t, b, e=None, s="Ist": {"datum": "2026-08-01", "kat": k, "typ": t, "kred": "Firma", "besch": "x", "betrag": b, "einheit": e, "status": s}
    p = dict(SAMPLE, status="vorläufig", stand="2026-12-20", rundung="Ja", gemeinschaft="STWEG Beispiel", liegenschaft="Beispiel 1",
             iban="CH93 0076 2011 6238 5295 7", bank={"bk": 1, "bkDatum": "2026-12-01", "ef": 2, "efDatum": "2026-12-01"},
             totals={"ef": 5000.0}, kategorien=[kat(1, "Strom", "Ausgabe", "Ja"), kat(2, "Wasser", "Ausgabe", "Nein"), kat(20, "Wärme", "Info"),
                                                kat(30, "Münzen", "Minderung"), kat(40, "Direkt", "Direkt"), kat(60, "EF", "Erneuerungsfonds")],
             einheiten=[{"nr": n, "kurz": f"W{n}", "lang": f"Wohnung {n}", "wq": w, "owner": o} for n, w, o in ((1, .5, "E1"), (2, .3, "E2"), (3, .2, "E2"))],
             owners=[owner("E1", "Muster, Anna", [(1, .5)]), owner("E2", "Beispiel, Bea", [(2, .3), (3, .2)])],
             buchungen=[buch(1, "Ausgabe", 1000), buch(2, "Ausgabe", 200), buch(20, "Info", 900), buch(30, "Minderung", 100), buch(40, "Direkt", 50.03, 3)])
    p = abrechnung.berechne(p)
    app.put_json("data/periods/II-2026.json", p)
    return p


def test_buchhaltung_rechnen_und_speichern(env):
    app, _ = env
    p = _buch_periode(app)
    assert p["totals"]["total"] == 6100 and p["totals"]["stabz"] == 5900 and p["totals"]["infoIst"] == 900
    e2 = p["owners"][1]
    assert e2["anteil"] == 3050 and e2["direkt"] == 50.03 and e2["total"] == 2740.03 and e2["betrag"] == 2740.05
    neu = p["buchungen"] + [{"datum": "2026-12-31", "kat": 1, "typ": "Info", "kred": "Werk", "besch": "", "betrag": 300, "status": "Erwartet"}]
    body = {"per": "II-2026", "rev": 0, "buchungen": neu}
    for rolle in ("eigentuemer", "mieter"):
        for m, pfad in (("POST", "abrechnung"), ("POST", "abschluss"), ("PUT", "zahlung")):
            assert call(app, m, "/api/admin/" + pfad, [rolle], owner="E1", body=body)[0] == 403
    s, n = call(app, "POST", "/api/admin/abrechnung", ["verwaltung"], body=body)
    assert s == 200 and n["rev"] == 1 and n["buchungen"][-1]["typ"] == "Ausgabe"      # Typ kommt aus der Kategorie
    assert n["totals"]["total"] == 6400 and n["totals"]["totalErw"] == 300 and n["pdfs"] == ["E1", "E2"]
    assert app.pdf_for("II-2026", "E2").startswith(b"%PDF")
    assert call(app, "POST", "/api/admin/abrechnung", ["verwaltung"], body=body)[0] == 409    # alte Version
    for falsch in ({"kat": 99}, {"kat": 40}, {"betrag": "abc"}, {"betrag": 0}, {"betrag": float("nan")}, {"datum": "2026-02-31"}, {"kred": ""}):
        b = dict(body, rev=1, buchungen=[dict(neu[0], **falsch)])
        assert call(app, "POST", "/api/admin/abrechnung", ["verwaltung"], body=b)[0] == 400, falsch
    bank = {"bk": 21064.3, "bkDatum": "2026-12-31", "ef": 68711.2, "efDatum": "2026-12-20"}
    assert call(app, "POST", "/api/admin/abrechnung", ["verwaltung"], body=dict(body, rev=1, bank=bank))[1]["bank"] == bank


def test_buchhaltung_schutz_bei_abweichung(env):
    app, _ = env
    p = _buch_periode(app)
    p["totals"]["total"] += 1
    app.put_json("data/periods/II-2026.json", p)
    s, b = call(app, "POST", "/api/admin/abrechnung", ["verwaltung"], body={"per": "II-2026", "buchungen": p["buchungen"]})
    assert s == 409 and "nichts geändert" in b["error"]


def test_abschluss_mit_zahlung(env):
    app, _ = env
    p = _buch_periode(app)
    z = lambda **k: call(app, "PUT", "/api/admin/zahlung", ["verwaltung"], body=dict({"per": "II-2026", "owner": "E2", "betrag": 2000, "datum": "2026-12-18"}, **k))
    assert z()[1]["rg"]["E2"]["betrag"] == 2000 and z(owner="E9")[0] == 400 and z(datum="")[0] == 400
    ab = lambda **k: call(app, "POST", "/api/admin/abschluss", ["verwaltung"], body=dict({"per": "II-2026", "reDatum": "2027-01-15", "frist": 30}, **k))
    assert ab(rev=0, frist=0)[0] == 400
    s, n = ab(rev=0)
    assert s == 200 and n["status"] == "definitiv" and n["stand"] is None
    html = call(app, "POST", "/api/admin/preview", ["verwaltung"], body={"per": "II-2026", "owner": "E2"})[1]["html"]
    assert "Bereits bezahlt (18.12.2026)" in html and "CHF 740.05" in html and "Zahlbar bis 14.02.2027" in html
    see = lambda o: {x["id"]: x.get("bezahlt") for x in call(app, "GET", "/api/periods", ["eigentuemer"], owner=o)[1]["periods"][0]["owners"]}
    assert see("E1") == {"E1": None, "E2": None} and see("E2")["E2"]["betrag"] == 2000   # Zahlungen sieht nur der Eigentuemer selbst
    assert call(app, "POST", "/api/admin/abrechnung", ["verwaltung"], body={"per": "II-2026", "rev": 1, "buchungen": p["buchungen"]})[0] == 409
    s, n = ab(rev=1, aktion="oeffnen")
    assert n["status"] == "vorläufig" and "bezahlt" not in n["owners"][1]


def test_qr_rechnung_inhalt(env):
    import rechnung_pdf as r
    o = {"adr1": "Frau Anna Muster", "strasse": "Musterweg 3a", "ort": "8000 Zürich"}
    assert r.adresse(o) == ("Anna Muster", "Musterweg", "3a", "8000", "Zürich")
    z = r.qr_daten("CH93 0076 2011 6238 5295 7", 1234.5, r.adresse(o), "Akonto 01.01. – 30.06.2027").split("\r\n")
    assert len(z) == 31 and z[:4] == ["SPC", "0200", "1", "CH9300762011623852957"] and z[18:20] == ["1234.50", "CHF"]
    assert z[20:27] == ["S", "Anna Muster", "Musterweg", "3a", "8000", "Zürich", "CH"] and z[27:] == ["NON", "", "Akonto 01.01. - 30.06.2027", "EPD"]


def test_vorauszahlung_erneuerungsfonds(env):
    app, _ = env
    p = _buch_periode(app)
    v = lambda rolle="verwaltung", **k: call(app, "PUT", "/api/admin/vorauszahlung", [rolle], owner="E2",
                                             body=dict({"per": "II-2026", "rev": 0, "owner": "E2", "betrag": 1500, "datum": "2026-12-29"}, **k))
    assert v("eigentuemer")[0] == 403 and v(owner="E9")[0] == 400 and v(datum="")[0] == 400 and v(betrag=-1)[0] == 400
    s, n = v()
    assert s == 200 and n["owners"][1]["efVoraus"]["betrag"] == 1500
    assert n["owners"][1]["betrag"] == p["owners"][1]["betrag"] and n["totals"] == p["totals"]     # aendert keine Betraege
    see = lambda o: [x.get("efVoraus") for x in call(app, "GET", "/api/periods", ["eigentuemer"], owner=o)[1]["periods"][0]["owners"]]
    assert see("E1") == [None, None] and see("E2")[1]["betrag"] == 1500
    s, n = call(app, "POST", "/api/admin/abschluss", ["verwaltung"], body={"per": "II-2026", "rev": 1, "reDatum": "2027-01-20", "frist": 30})
    assert n["owners"][1]["efVoraus"]["datum"] == "2026-12-29"                                     # bleibt beim Abschluss erhalten
    html = call(app, "POST", "/api/admin/preview", ["verwaltung"], body={"per": "II-2026", "owner": "E2"})[1]["html"]
    assert "Vorauszahlung Erneuerungsfonds: CHF 1'500.00, eingegangen am 29.12.2026" in app.html.unescape(html) and "wird 2027" in html
    assert v(rev=2)[0] == 409
