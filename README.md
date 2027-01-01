# Portal STWEG Treichlerstrasse 2

Geschütztes Portal für die Stockwerkeigentümergemeinschaft Treichlerstrasse 2, 8032 Zürich.

| Wer | sieht |
|---|---|
| **Eigentümer/innen** | Gesamtübersicht jeder Abrechnung (wie bisher), die eigene Abrechnung mit PDF, Akonto, Haus-Infos |
| **Mieter/innen** | nur Haus-Infos: Mitteilungen, Kontakt, Waschküche, Wärmeverbrauch des Hauses |
| **Verwaltung** | alles, dazu Zahlungseingänge, Versand per E-Mail (mit PDF), Zugänge, Daten-Upload, Mitteilungen |

Anmeldung **ohne Konto und ohne Passwort**: E-Mail-Adresse eingeben, Code aus dem Mail eintippen.
Zugänge legt nur die Verwaltung an.

## Aufbau

| Teil | Dienst | Inhalt |
|---|---|---|
| Website | S3 + CloudFront | `web/` (keine Daten) |
| Anmeldung | Cognito (Essentials, E-Mail-Code) | Gruppen `verwaltung`, `eigentuemer`, `mieter` |
| API | API Gateway + Lambda | `backend/app.py`, prüft bei jeder Anfrage die Rolle |
| Daten | privater S3-Bucket | Abrechnungen (JSON), PDFs, Kontakte, Versandprotokoll |
| Mail | SES | Anmelde-Codes, Einladungen, Abrechnungen mit PDF |

Die Abrechnungsdaten liegen **nie** in diesem Repository. Sie werden über den Verwaltungsbereich
hochgeladen. Eigentümer können technisch nur ihr eigenes PDF abrufen; Zahlungen, Adressen und
Versand sieht nur die Verwaltung.

Region: **Europa (Zürich), `eu-central-2`**. Alle Daten bleiben in der Schweiz
(CloudFront liefert nur die Website-Dateien weltweit aus).

---

## Einrichtung: schnellster Weg (CloudShell-Skript)

1. In der AWS Console ins **STWEG-Konto** wechseln, Region **Europa (Frankfurt)** wählen
   (Zürich ist erst nach Schritt 2 sichtbar) und oben das Symbol **CloudShell** öffnen.
2. In CloudShell **Aktionen → Datei hochladen** → `tools/aws-einrichtung.sh`, dann
   `bash aws-einrichtung.sh` eingeben. Das Skript fragt nach den zwei E-Mail-Adressen, aktiviert
   die Region Zürich, legt die Grundeinrichtung an und beantragt den Mailversand.
3. Die vier Zeilen am Schluss in `infra/deploy.env` eintragen (oder Claude schicken) und auf
   `main` pushen – das Portal wird dann automatisch ausgerollt.
4. Bestätigungslink im Mail von AWS anklicken.

Die Schritte unten beschreiben dasselbe von Hand.

## Einrichtung von Hand (einmalig, ca. 45 Minuten plus Wartezeit bei AWS)

### 1. Region Zürich aktivieren
Zürich muss pro Konto eingeschaltet werden.
AWS Console im **STWEG-Konto** → oben rechts auf den Kontonamen → **Konto** → Abschnitt
**AWS-Regionen** → *Europa (Zürich)* → **Aktivieren**. Das dauert einige Minuten.

### 2. Grundeinrichtung starten
1. Oben rechts die Region **Europa (Zürich)** wählen.
2. Dienst **CloudFormation** → **Stack erstellen** → *Mit neuen Ressourcen*.
3. *Vorlagendatei hochladen* → `infra/bootstrap.yaml` aus diesem Repository
   (auf GitHub die Datei öffnen → *Download raw file*).
4. Stackname `stweg-bootstrap`. Parameter:
   - `SenderEmail`: Absenderadresse, z. B. `verwaltung@…` (muss ein Postfach sein, das du liest)
   - `GitHubRepo`: so lassen (`GroupGalore/stweg-treichlerstrasse`)
   - `CreateGitHubOidcProvider`: `true` (neues Konto)
5. Unten bestätigen, dass IAM-Ressourcen erstellt werden → **Senden**.
6. Wenn der Status *CREATE_COMPLETE* ist: Reiter **Ausgaben** → `DeployRoleArn` kopieren.

### 3. Absenderadresse bestätigen
AWS schickt an die `SenderEmail` ein Mail *«Amazon Web Services – Email Address Verification Request»*.
Den Link darin anklicken. **Ohne diesen Schritt schlägt Schritt 5 fehl.**

### 4. Mailversand freischalten lassen (Produktionszugang)
Neue Konten dürfen nur an bestätigte Adressen senden – auch die Anmelde-Codes.
Dienst **Amazon SES** (Region Zürich) → **Konto-Dashboard** → **Produktionszugang anfordern**:
- Mail-Typ: *Transaktional*
- Website: die Portal-Adresse (nach Schritt 5) oder `https://github.com/GroupGalore/stweg-treichlerstrasse`
- Beschreibung (Vorschlag): *«Private portal of a Swiss condominium owners' association (8 units).
  Transactional emails only: one-time sign-in codes, account invitations and half-yearly statements
  to about 15 known recipients. No marketing. Recipients are added manually by the administrator.»*

Die Prüfung dauert meist 1–2 Tage. Bis dahin: unter **SES → Identitäten → Identität erstellen**
die eigene Adresse (falls nicht gleich `SenderEmail`) bestätigen, dann kann man sich schon testen.

### 5. GitHub verbinden und ausrollen
Statt der Variablen unten kann man die vier Werte auch in die Datei `infra/deploy.env` schreiben
(`AWS_ROLE_ARN=…` usw., eine Zeile pro Wert) und auf `main` pushen.

1. Repository auf GitHub → **Settings → Secrets and variables → Actions → Reiter Variables**
   → **New repository variable**, vier Mal:

   | Name | Wert |
   |---|---|
   | `AWS_ROLE_ARN` | `DeployRoleArn` aus Schritt 2 |
   | `AWS_REGION` | `eu-central-2` |
   | `SENDER_EMAIL` | dieselbe Adresse wie in Schritt 2 |
   | `ADMIN_EMAIL` | deine Adresse für den Verwaltungszugang |

2. **Actions → Ausrollen → Run workflow**. Dauert beim ersten Mal ca. 10 Minuten.
3. Am Ende steht in der Zusammenfassung die **Portal-Adresse** (`https://….cloudfront.net`).
   An `ADMIN_EMAIL` geht eine Einladung (sobald SES freigeschaltet oder die Adresse bestätigt ist; sonst einfach die Portal-Adresse öffnen und anmelden).

### 6. Erste Schritte im Portal
1. Portal öffnen, mit `ADMIN_EMAIL` anmelden (Code kommt per Mail).
2. **Verwaltung → Daten hochladen**: alle Dateien aus dem Datenpaket auswählen (ZIP vorher entpacken).
3. **Versand und Zahlungen**: E-Mail-Adressen der Eigentümer eintragen und je *Speichern*.
4. **Testmail an mich** senden und prüfen.
5. **Zugänge**: Eigentümer (mit Zuordnung) und Mieter (mit Wohnung) einladen.

---

## Laufende Buchhaltung

Die Abrechnung wird im Portal geführt: **Verwaltung → Buchungen und Abschluss**. Die Excel-Datei braucht es nicht mehr.

1. Rechnungen und Gutschriften als Buchung erfassen, Kontostände und Zahlungseingänge nachführen.
   Nach jedem Speichern rechnet `backend/abrechnung.py` die Verteilung neu, und `backend/rechnung_pdf.py` erstellt die PDFs.
2. **Abschliessen** macht die Periode definitiv: Die PDFs werden zu Rechnungen mit QR-Zahlteil, bereits erfasste Zahlungen werden abgezogen.
3. Versand wie bisher unter **Versand und Zahlungen**.

Vor jeder Änderung wird der alte Stand unter `data/sicherung/<Periode>/` im Daten-Bucket abgelegt.
Der Upload von Datenpaketen bleibt für Archiv und Sonderfälle; eine `period`-Datei ersetzt die ganze Periode.

Dateinamen im Datenpaket: `period-<Periode>.json`, `payments-<Periode>.json`, `mieter.json`, `contacts.json` (Versandadressen),
`rg-<Periode>-<Eigentümer-ID>.pdf` (z. B. `rg-II-2026-E1.pdf`).

## Änderungen am Portal
Jede Änderung in `web/`, `backend/` oder `infra/` auf Branch `main` wird automatisch getestet und
ausgerollt (GitHub Actions, Workflow *Ausrollen*). Die Rolle in AWS kann nur von Branch `main`
dieses Repositorys verwendet werden.

## Kosten (Schätzung)
Für 8 Wohnungen und rund 15 Personen wenige Franken pro Monat: Cognito ist bis 10'000 aktive
Nutzer/Monat gratis, Lambda/API/S3/SES liegen bei diesem Volumen im Rappenbereich, CloudFront hat
ein grosses Gratiskontingent.

## Sicherheit
- Daten-Bucket privat, verschlüsselt, mit Versionierung (gelöschte/überschriebene Dateien 1 Jahr wiederherstellbar).
- Benutzerverzeichnis und Daten-Bucket bleiben erhalten, auch wenn der Stack gelöscht wird.
- Anmelde-Sitzungen laufen nach 30 Tagen ab; *Abmelden* widerruft die Sitzung.
- Lokale Tests: `pip install "moto[s3,cognitoidp]" pytest boto3 && python -m pytest tests`.
