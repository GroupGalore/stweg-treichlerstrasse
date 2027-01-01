import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import anmeldemail


def test_anmeldecode_text():
    r = anmeldemail.handler({"triggerSource": "CustomMessage_Authentication", "response": {}}, None)["response"]
    assert r["emailMessage"].count("{####}") == 1 and r["emailSubject"]


def test_andere_mails_unveraendert():
    assert anmeldemail.handler({"triggerSource": "CustomMessage_ForgotPassword", "response": {}}, None)["response"] == {}
