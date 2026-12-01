#!/usr/bin/env bash
# Einrichtung STWEG Treichlerstrasse 2 in AWS (einmalig).
# In der AWS CloudShell des STWEG-Kontos ausfuehren:  bash aws-einrichtung.sh
set -euo pipefail
REGION=eu-central-2
STACK=stweg-bootstrap

echo "== STWEG Treichlerstrasse 2: Einrichtung in AWS =="
echo "Konto: $(aws sts get-caller-identity --query Account --output text)"
read -rp "Absender-Adresse (verschickt Codes, Einladungen, Abrechnungen): " SENDER
read -rp "Deine Adresse fuer den Verwaltungszugang: " ADMIN

echo; echo "1/4  Region Zuerich aktivieren ..."
STATUS=$(aws account get-region-opt-status --region-name $REGION --query RegionOptStatus --output text)
if [ "$STATUS" != "ENABLED" ] && [ "$STATUS" != "ENABLED_BY_DEFAULT" ]; then
  [ "$STATUS" = "ENABLING" ] || aws account enable-region --region-name $REGION
  until [ "$(aws account get-region-opt-status --region-name $REGION --query RegionOptStatus --output text)" = "ENABLED" ]; do
    echo "     ... noch nicht bereit, warte 30 Sekunden"; sleep 30
  done
fi
echo "     Region Zuerich ist aktiv."

echo; echo "2/4  Grundeinrichtung (Rolle fuer GitHub, Absender bei SES) ..."
cat > /tmp/bootstrap.yaml <<'YAML'
AWSTemplateFormatVersion: "2010-09-09"
Description: >
  STWEG Treichlerstrasse 2 - Grundeinrichtung (einmalig von Hand in der AWS Console starten).
  Legt die Rolle an, mit der GitHub Actions die Website ausrollt, und meldet die
  Absender-Adresse bei Amazon SES an (AWS schickt danach ein Bestaetigungs-Mail).

Parameters:
  GitHubRepo:
    Type: String
    Default: GroupGalore/stweg-treichlerstrasse
    Description: GitHub-Repository (Organisation/Name), das ausrollen darf
  GitHubRepoWithIds:
    Type: String
    Default: GroupGalore@314179779/stweg-treichlerstrasse@1479065173
    Description: Dasselbe Repository im neuen GitHub-Format mit Organisations- und Repository-Nummer
  SenderEmail:
    Type: String
    Description: Absender fuer Anmelde-Codes, Einladungen und Abrechnungen (z. B. verwaltung@...)
  CreateGitHubOidcProvider:
    Type: String
    AllowedValues: ["true", "false"]
    Default: "true"
    Description: '"false" waehlen, falls in diesem Konto bereits ein GitHub-OIDC-Provider existiert'

Conditions:
  CreateOidc: !Equals [!Ref CreateGitHubOidcProvider, "true"]

Resources:
  GitHubOidcProvider:
    Type: AWS::IAM::OIDCProvider
    Condition: CreateOidc
    Properties:
      Url: https://token.actions.githubusercontent.com
      ClientIdList: [sts.amazonaws.com]

  DeployRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: stweg-github-deploy
      Description: Von GitHub Actions (nur Branch main des STWEG-Repositorys) zum Ausrollen verwendet
      MaxSessionDuration: 3600
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal:
              Federated: !Sub arn:aws:iam::${AWS::AccountId}:oidc-provider/token.actions.githubusercontent.com
            Action: sts:AssumeRoleWithWebIdentity
            Condition:
              StringEquals:
                token.actions.githubusercontent.com:aud: sts.amazonaws.com
                token.actions.githubusercontent.com:sub:
                  - !Sub repo:${GitHubRepo}:ref:refs/heads/main
                  - !Sub repo:${GitHubRepoWithIds}:ref:refs/heads/main
      # Eigenes Konto nur fuer die STWEG: Die Rolle darf hier alles ausrollen,
      # kann aber nur von Branch main dieses einen Repositorys verwendet werden.
      ManagedPolicyArns:
        - arn:aws:iam::aws:policy/AdministratorAccess

  SenderIdentity:
    Type: AWS::SES::EmailIdentity
    Properties:
      EmailIdentity: !Ref SenderEmail

Outputs:
  DeployRoleArn:
    Description: In GitHub als Variable AWS_ROLE_ARN eintragen
    Value: !GetAtt DeployRole.Arn
  Region:
    Description: In GitHub als Variable AWS_REGION eintragen
    Value: !Ref AWS::Region
YAML
OIDC=true
aws iam list-open-id-connect-providers --output text | grep -q token.actions.githubusercontent.com && OIDC=false
aws cloudformation deploy --region $REGION --stack-name $STACK --template-file /tmp/bootstrap.yaml \
  --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset \
  --parameter-overrides SenderEmail="$SENDER" CreateGitHubOidcProvider=$OIDC
ROLE=$(aws cloudformation describe-stacks --region $REGION --stack-name $STACK --query "Stacks[0].Outputs[?OutputKey=='DeployRoleArn'].OutputValue" --output text)

echo; echo "3/4  Mailversand freischalten lassen (Antrag Produktionszugang) ..."
aws sesv2 put-account-details --region $REGION --production-access-enabled --mail-type TRANSACTIONAL \
  --website-url https://github.com/GroupGalore/stweg-treichlerstrasse --contact-language EN \
  --use-case-description "Private portal of a Swiss condominium owners' association (8 units). Transactional emails only: one-time sign-in codes, account invitations and half-yearly statements to about 15 known recipients. No marketing. Recipients are added manually by the administrator." \
  && echo "     Antrag gestellt (Antwort von AWS meist in 1-2 Tagen)." \
  || echo "     Antrag nicht moeglich (evtl. schon gestellt) - siehe Meldung oben."
if [ "$ADMIN" != "$SENDER" ]; then
  aws sesv2 create-email-identity --region $REGION --email-identity "$ADMIN" >/dev/null 2>&1 \
    && echo "     Auch $ADMIN bekommt ein Bestaetigungs-Mail (damit du dich vor der Freischaltung anmelden kannst)." || true
fi

echo; echo "4/4  Fertig. Bitte diese Zeilen an Claude schicken:"
echo "--------------------------------------------------"
echo "AWS_ROLE_ARN=$ROLE"
echo "AWS_REGION=$REGION"
echo "SENDER_EMAIL=$SENDER"
echo "ADMIN_EMAIL=$ADMIN"
echo "--------------------------------------------------"
echo "Und: Bestaetigungslink im Mail 'Amazon Web Services - Email Address Verification Request' an $SENDER anklicken."
