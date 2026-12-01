"""Erzeugt aus der Excel-Abrechnung das Datenpaket fuer das Portal.

Aufruf:  python tools/export_data.py AUSGABE_ORDNER Abrechnung_I-2026.xlsx [Abrechnung_II-2026.xlsx ...]
Ergebnis: period-<Periode>.json und payments-<Periode>.json je Datei. Danach tools/make_pdfs.py.
Die Excel-Datei muss vorher einmal neu berechnet worden sein (in Excel speichern genuegt).
"""
import openpyxl, json, datetime as dt, sys
def d(v):
    return v.strftime("%Y-%m-%d") if isinstance(v,(dt.datetime,dt.date)) else v
def r2(x): return None if x is None or x=="" else round(float(x),2)
def extract(fn):
    wb=openpyxl.load_workbook(fn,data_only=True)
    sd,ov,ab,bu,kt=wb['Stammdaten'],wb['Übersicht'],wb['Abrechnung'],wb['Buchungen'],wb['Kategorien']
    g={sd[f'B{r}'].value:sd[f'C{r}'].value for r in range(5,36)}
    G=lambda k: g[k]
    per=G('Periode (Kürzel)')
    owners={}
    for r in range(39,49):
        if sd[f'A{r}'].value: owners[sd[f'A{r}'].value]=dict(id=sd[f'A{r}'].value,kurz=sd[f'B{r}'].value,adr1=sd[f'C{r}'].value,strasse=sd[f'D{r}'].value,ort=sd[f'E{r}'].value)
    units=[]
    for r in range(53,65):
        if sd[f'A{r}'].value is None: continue
        units.append(dict(nr=sd[f'A{r}'].value,kurz=sd[f'B{r}'].value,lang=sd[f'C{r}'].value,wq=sd[f'D{r}'].value,owner=sd[f'F{r}'].value,
            mieter=sd[f'H{r}'].value,verm=sd[f'J{r}'].value,hwBez=sd[f'K{r}'].value or 0,monBez=sd[f'L{r}'].value or 0,
            hwNeu=sd[f'N{r}'].value or 0,hzNeu=sd[f'O{r}'].value or 0,ausgl=sd[f'P{r}'].value or 0,ausglTxt=sd[f'Q{r}'].value))
    total=ov['E8'].value
    tot=dict(ausgIst=r2(ov['C5'].value),ausgErw=r2(ov['D5'].value),ausg=r2(ov['E5'].value),ef=r2(ov['E6'].value),mind=r2(ov['E7'].value),
             totalIst=r2(ov['C8'].value),totalErw=r2(ov['D8'].value),total=r2(total),stabz=r2(ov['E9'].value),
             infoIst=r2(ov['C11'].value),infoErw=r2(ov['D11'].value),direkt=r2(ov['E12'].value))
    kats=[]
    for r in range(36,72):
        a=ov[f'A{r}'].value
        if a in (None,""): continue
        typ=ov[f'C{r}'].value
        if typ=="Neutral": continue
        kats.append(dict(nr=a,name=ov[f'B{r}'].value,typ=typ,stabz=ov[f'D{r}'].value or None,total=r2(ov[f'E{r}'].value),erw=r2(ov[f'F{r}'].value),
                         n=ov[f'G{r}'].value,vgl=r2(ov[f'H{r}'].value) if ov[f'H{r}'].value not in (None,"") else None))
    book=[]
    for r in range(5,500):
        if bu[f'A{r}'].value!=per: continue
        if bu[f'E{r}'].value=="Neutral": continue
        book.append(dict(datum=d(bu[f'B{r}'].value),kat=bu[f'C{r}'].value,typ=bu[f'E{r}'].value,kred=bu[f'F{r}'].value,besch=bu[f'G{r}'].value,
                         betrag=r2(bu[f'H{r}'].value),einheit=bu[f'I{r}'].value,status=bu[f'M{r}'].value or "Ist"))
    ows=[]
    for r in range(6,16):
        oid=ab[f'A{r}'].value
        if not oid: continue
        o=dict(owners[oid]); mine=[u for u in units if u['owner']==oid]
        o.update(einheiten=[u['nr'] for u in mine],wq=ab[f'D{r}'].value,anteil=r2(ab[f'E{r}'].value),direkt=r2(ab[f'F{r}'].value),
                 akontoGut=r2(ab[f'G{r}'].value),total=r2(ab[f'H{r}'].value),betrag=r2(ab[f'I{r}'].value),stabz=r2(ab[f'J{r}'].value))
        o['lines']=dict(units=[dict(nr=u['nr'],lang=u['lang'],wq=u['wq'],anteil=r2(total*u['wq'])) for u in mine],
                        direkt=[dict(besch=b['besch'],betrag=b['betrag'],einheit=b['einheit']) for b in book if b['typ']=="Direkt" and b['einheit'] in o['einheiten']],
                        akonto=[dict(kurz=u['kurz'],monate=u['monBez'],mt=u['hwBez'],betrag=r2(-u['hwBez']*u['monBez'])) for u in mine if u['hwBez']])
        o['akontoNeu']=[dict(nr=u['nr'],kurz=u['kurz'],lang=u['lang'],monate=G('Akonto nächste Periode: Monate (autom.)'),hw=u['hwNeu'],hz=u['hzNeu'],ausgl=u['ausgl'],ausglTxt=u['ausglTxt'],
                             total=r2(G('Akonto nächste Periode: Monate (autom.)')*(u['hwNeu']+u['hzNeu'])+u['ausgl'])) for u in mine]
        ows.append(o)
    pay={"rg":{},"ak":{}}
    for r in range(6,16):
        if ab[f'A{r}'].value and ab[f'K{r}'].value not in (None,""): pay["rg"][ab[f'A{r}'].value]=dict(betrag=r2(ab[f'K{r}'].value),datum=d(ab[f'L{r}'].value))
    for r in range(22,40):
        if isinstance(ab[f'A{r}'].value,int) and ab[f'I{r}'].value not in (None,""): pay["ak"][str(ab[f'A{r}'].value)]=dict(betrag=r2(ab[f'I{r}'].value),datum=d(ab[f'J{r}'].value))
    stand=G('Stand Zwischenabrechnung (leer = definitiv)')
    doc=dict(per=per,von=d(G('Periode von')),bis=d(G('Periode bis')),perText=G('Periode (Text, automatisch)'),status="vorläufig" if stand else "definitiv",
             stand=d(stand),vgl=G('Vergleichsperiode'),reDatum=d(G('Rechnungsdatum')),frist=G('Zahlungsfrist (Tage)'),rundung=G('Rundung Rechnungsbetrag auf 5 Rappen'),
             akVorDatum=G('Akonto Vorperiode: Rechnungsdatum'),akNeuText=G('Akonto nächste Periode (Text, autom.)'),
             efJahr=G('Erneuerungsfonds: Jahresbeitrag'),
             bank=dict(bk=r2(G('Bankbestand Betriebskonto')),bkDatum=d(G('   per Datum')),ef=r2(G('Bankbestand Erneuerungsfondskonto')),
                       efDatum=d([sd[f'C{r}'].value for r in (30,)][0])),
             iban=G('IBAN Betriebskonto'),bankName=G('Bank'),verwaltung=G('Verwaltung (Unterschriftszeile)'),liegenschaft=G('Liegenschaft'),gemeinschaft=G('Gemeinschaft'),
             totals=tot,kategorien=kats,einheiten=[dict(nr=u['nr'],kurz=u['kurz'],lang=u['lang'],wq=u['wq'],owner=u['owner'],mieter=u['mieter']) for u in units],
             owners=ows,buchungen=book,updated=dt.date.today().isoformat())
    return doc,pay
if __name__ == "__main__":
    import os
    dest = sys.argv[1]
    os.makedirs(dest, exist_ok=True)
    for fn in sys.argv[2:]:
        doc, pay = extract(fn)
        json.dump(doc, open(os.path.join(dest, f"period-{doc['per']}.json"), "w"), ensure_ascii=False, indent=1, default=str)
        json.dump(pay, open(os.path.join(dest, f"payments-{doc['per']}.json"), "w"), ensure_ascii=False, indent=1, default=str)
        print(doc["per"], doc["status"], "Total", doc["totals"]["total"], "Eigentuemer", len(doc["owners"]))
