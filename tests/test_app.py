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
