"""Text der Mail mit dem Anmeldecode (Cognito-Ausloeser "Custom message").

Nur beim Versand ueber SES wirksam. Die 10 Minuten entsprechen AuthSessionValidity in infra/template.yaml. {####} ersetzt Cognito durch den Code.
"""
PORTAL = "https://treichlerstrasse2.group-galore.com"
BETREFF = "Dein Anmeldecode für das Portal Treichlerstrasse 2"
TEXT = (
    "<p>Hallo,</p>"
    "<p>Hier ist der Code mit dem Du dich in Deinem Eigentümer- und Mieterportal auf "
    f'<a href="{PORTAL}">{PORTAL}</a> anmeldest: <strong>{{####}}</strong></p>'
    "<p>Der Code ist 10 Minuten und nur einmal gültig.</p>"
    "<p>Herzliche Grüsse</p><p>Marc</p>"
)


def handler(event, context):
    print("Ausloeser:", event.get("triggerSource"))
    if event.get("triggerSource") == "CustomMessage_Authentication":
        event["response"]["emailSubject"] = BETREFF
        event["response"]["emailMessage"] = TEXT
    return event
