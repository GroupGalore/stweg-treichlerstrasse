/* Verwaltung: Buchungen, Kontostände, Zahlungseingänge und Abschluss der laufenden Periode. */
{
const {$, esc, chf, dmy, api, S, cur, askConfirm, refreshPeriod} = window.PORTAL;
const heute = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
const TYP = {Minderung: 'Abzug', Info: 'nur Info, nicht verteilt', Direkt: 'direkt an eine Wohnung', Erneuerungsfonds: 'aus dem Erneuerungsfonds'};
let edit = null; /* null = Formular zu, -1 = neue Buchung, sonst Index */
const zahl = v => { const t = String(v).replace(/['’\s]/g, '').replace(',', '.'); return t === '' ? NaN : Number(t); };
const fmt = v => v == null ? '' : (+v).toFixed(2);
function sag(t, err) { $('buchMsg').textContent = t; $('buchMsg').className = 'msg' + (err ? ' err' : ''); }

function form() {
  const p = cur();
  if (edit == null) { $('buchForm').innerHTML = p.status === 'vorläufig' ? '<div class="tools"><button class="btn primary" data-b="neu">Neue Buchung</button></div>' : ''; return; }
  const b = edit < 0 ? {datum: [heute(), p.bis].sort()[0], status: 'Ist'} : p.buchungen[edit];
  $('buchForm').innerHTML = `<form class="letter" id="bForm"><h3>${edit < 0 ? 'Neue Buchung' : 'Buchung bearbeiten'}</h3>
   <div class="grid3">
    <div><label for="bDat">Datum</label><input type="date" id="bDat" required value="${esc(b.datum)}"></div>
    <div><label for="bKat">Kategorie</label><select id="bKat" required><option value="">Bitte wählen</option>${p.kategorien.map(k => `<option value="${k.nr}"${k.nr === b.kat ? ' selected' : ''}>${esc(k.name)}${TYP[k.typ] ? ` (${TYP[k.typ]})` : ''}</option>`).join('')}</select></div>
    <div><label for="bBet">Betrag in CHF</label><input type="text" inputmode="decimal" id="bBet" required value="${esc(fmt(b.betrag))}" autocomplete="off"></div>
    <div><label for="bKred">Firma oder Person</label><input type="text" id="bKred" required maxlength="160" list="bKreds" value="${esc(b.kred || '')}" autocomplete="off"><datalist id="bKreds">${[...new Set(p.buchungen.map(x => x.kred))].sort().map(k => `<option value="${esc(k)}">`).join('')}</datalist></div>
    <div><label for="bBes">Beschreibung, Rechnungsnummer</label><input type="text" id="bBes" maxlength="400" value="${esc(b.besch || '')}" autocomplete="off"></div>
    <div><label for="bSta">Status</label><select id="bSta"><option value="Ist">bezahlt</option><option value="Erwartet"${b.status === 'Erwartet' ? ' selected' : ''}>noch nicht bezahlt</option></select></div>
    <div id="bEinR"><label for="bEin">Wohnung</label><select id="bEin"><option value="">Bitte wählen</option>${p.einheiten.map(u => `<option value="${u.nr}"${u.nr === b.einheit ? ' selected' : ''}>${esc(u.kurz)} (${esc(p.owners.find(o => o.id === u.owner)?.kurz)})</option>`).join('')}</select></div>
   </div>
   <div class="tools" style="margin-top:14px"><button class="btn primary" type="submit">Speichern</button><button class="btn" type="button" data-b="zu">Abbrechen</button></div></form>`;
  const toggle = () => { $('bEinR').hidden = p.kategorien.find(k => k.nr === +$('bKat').value)?.typ !== 'Direkt'; };
  $('bKat').onchange = toggle; toggle();
  $('bForm').onsubmit = ev => { ev.preventDefault();
    const n = {datum: $('bDat').value, kat: +$('bKat').value, kred: $('bKred').value, besch: $('bBes').value, betrag: zahl($('bBet').value),
               einheit: $('bEin').value ? +$('bEin').value : null, status: $('bSta').value};
    if (!Number.isFinite(n.betrag)) { sag('Betrag: bitte eine Zahl angeben, zum Beispiel 1250.50', true); $('bBet').focus(); return; }
    const l = p.buchungen.slice(); if (edit < 0) l.push(n); else l[edit] = n;
    speichern('/api/admin/abrechnung', {buchungen: l}, 'Gespeichert.'); };
}

async function speichern(path, body, ok, method = 'POST') {
  if (S.busy) return; S.busy = true; sag('Wird gespeichert, die PDFs werden neu erstellt …');
  const p = cur();
  try { const n = await api(path, {method, body: {per: p.per, rev: p.rev || 0, ...body}});
        edit = null; refreshPeriod(n); window.renderBuchhaltung(); sag(`${ok} Zu verteilen nach Wertquote: ${chf(n.totals.total)}.`); }
  catch (e) { sag(e.message || 'Speichern nicht möglich.', true); }
  S.busy = false;
}

function konten() {
  const p = cur(), prov = p.status === 'vorläufig', rg = S.admin?.payments[p.per]?.rg || {}, k = p.bank || {};
  const offen = p.buchungen.filter(b => b.status === 'Erwartet');
  $('buchKonten').innerHTML = `<div class="grid2"><div>
   ${prov ? `<form class="letter" id="kForm"><h3>Kontostände</h3><div class="grid2" style="gap:0 16px">
     <div><label for="kBk">Betriebskonto in CHF</label><input type="text" inputmode="decimal" id="kBk" value="${esc(fmt(k.bk))}"></div><div><label for="kBkD">Stand per</label><input type="date" id="kBkD" value="${esc(k.bkDatum)}"></div>
     <div><label for="kEf">Erneuerungsfonds in CHF</label><input type="text" inputmode="decimal" id="kEf" value="${esc(fmt(k.ef))}"></div><div><label for="kEfD">Stand per</label><input type="date" id="kEfD" value="${esc(k.efDatum)}"></div></div>
     <div class="tools" style="margin-top:14px"><button class="btn" type="submit">Kontostände speichern</button></div></form>` : ''}
   <form class="letter" id="aForm"${prov ? ' style="margin-top:20px"' : ''}><h3>${prov ? 'Definitiv abschliessen' : 'Abschluss'}</h3>
   ${prov ? `<p class="note">Danach sehen die Eigentümer die Abrechnung als definitiv, und die PDFs werden zu Rechnungen mit QR-Zahlteil. Verschickt wird dabei noch nichts.</p>
     <div class="grid2" style="gap:0 16px"><div><label for="aDat">Rechnungsdatum</label><input type="date" id="aDat" required value="${heute()}"></div><div><label for="aFri">Zahlungsfrist in Tagen</label><input type="text" inputmode="numeric" id="aFri" required value="${esc(p.frist || 30)}"></div></div>
     ${offen.length ? `<p class="note">Noch nicht bezahlt: ${offen.map(b => `${esc(b.kred)} ${chf(b.betrag)}`).join(' · ')}</p>` : ''}
     <div class="tools" style="margin-top:14px"><button class="btn primary" type="submit">Abschliessen</button></div>`
    : `<p>Definitiv, Rechnungsdatum ${esc(dmy(p.reDatum))}.</p><div class="tools"><button class="btn" type="submit">Wieder öffnen</button></div>`}</form></div>
  <div class="letter"><h3>Zahlungseingänge ${esc(p.per)}</h3><p class="note">${prov ? 'Bereits eingegangene Zahlungen werden beim Abschluss von der Rechnung abgezogen.' : 'Später eingehende Zahlungen ändern die Rechnung nicht mehr.'} Mehrere Zahlungen bitte zusammenzählen. Feld leeren löscht den Eintrag.</p>
   ${p.owners.map(o => `<form class="zahl" data-o="${esc(o.id)}"><span>${esc(o.kurz)}<small class="note">${prov ? 'Hochrechnung' : 'Rechnung'} ${chf(o.betrag)}</small></span><input type="text" inputmode="decimal" aria-label="Bezahlter Betrag ${esc(o.kurz)}" placeholder="CHF" value="${esc(fmt(rg[o.id]?.betrag))}"><input type="date" aria-label="Zahlungsdatum ${esc(o.kurz)}" value="${esc(rg[o.id]?.datum || '')}"><button class="btn" type="submit">Speichern</button></form>`).join('')}
   ${prov ? `<h3 style="margin-top:26px">Vorauszahlungen Erneuerungsfonds</h3><p class="note">Nur freiwillige Einzahlungen auf das Fondskonto. Sie werden auf der Abrechnung bestätigt und ${+p.bis.slice(0, 4) + 1} verrechnet; der Rechnungsbetrag ändert sich nicht. Sichtbar nur für dich und die jeweilige Person.</p>
   ${p.owners.map(o => `<form class="zahl" data-v="${esc(o.id)}"><span>${esc(o.kurz)}</span><input type="text" inputmode="decimal" aria-label="Vorauszahlung ${esc(o.kurz)}" placeholder="CHF" value="${esc(fmt(o.efVoraus?.betrag))}"><input type="date" aria-label="Datum der Vorauszahlung ${esc(o.kurz)}" value="${esc(o.efVoraus?.datum || '')}"><button class="btn" type="submit">Speichern</button></form>`).join('')}` : ''}</div></div>`;
}

window.renderBuchhaltung = reset => {
  const p = cur(); if (!p) return;
  if (reset) { edit = null; sag(''); }
  const arch = p.status === 'archiv', prov = p.status === 'vorläufig';
  $('buch').hidden = arch; if (arch) return;
  $('buchPer').textContent = `Periode ${p.per}, ${prov ? 'in Arbeit' : 'definitiv abgeschlossen'}`;
  $('buchConfirm').innerHTML = '';
  form();
  $('buchTab').innerHTML = `<thead><tr><th>Datum</th><th>Kategorie</th><th>Firma oder Person</th><th>Beschreibung</th><th class="num">Betrag</th><th>Status</th><th></th></tr></thead><tbody>` +
    p.buchungen.map((b, i) => [b, i]).sort((x, y) => (y[0].datum || '').localeCompare(x[0].datum || '') || y[1] - x[1]).map(([b, i]) => { const k = p.kategorien.find(c => c.nr === b.kat);
      return `<tr><td>${esc(dmy(b.datum))}</td><td>${esc(k?.name)}</td><td>${esc(b.kred)}</td><td>${esc(b.besch)}${b.einheit ? ` (${esc(p.einheiten.find(u => u.nr === b.einheit)?.kurz)})` : ''}</td><td class="num">${b.typ === 'Minderung' ? '−' : ''}${chf(b.betrag)}</td><td>${b.status === 'Erwartet' ? '<span class="state open">nicht bezahlt</span>' : '<span class="state">bezahlt</span>'}</td>` +
        `<td>${prov ? `<div class="tools" style="flex-wrap:nowrap"><button class="btn" data-edit="${i}">Bearbeiten</button><button class="btn" data-weg="${i}" aria-label="Buchung löschen: ${esc(b.kred)} ${chf(b.betrag)}">Löschen</button></div>` : ''}</td></tr>`; }).join('') + '</tbody>';
  konten();
};

$('buch').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b || S.busy) return;
  if (b.dataset.b === 'neu') { edit = -1; sag(''); form(); $('bKat').focus(); }
  else if (b.dataset.b === 'zu') { edit = null; sag(''); form(); }
  else if (b.dataset.edit) { edit = +b.dataset.edit; sag(''); form(); $('buch').scrollIntoView({block: 'start'}); $('bBet').focus({preventScroll: true}); }
  else if (b.dataset.weg) { const i = +b.dataset.weg, x = cur().buchungen[i];
    askConfirm('buchConfirm', `Buchung ${x.kred}, ${chf(x.betrag)} vom ${dmy(x.datum)} löschen?`, () => speichern('/api/admin/abrechnung', {buchungen: cur().buchungen.filter((_, j) => j !== i)}, 'Gelöscht.'));
    $('buchConfirm').scrollIntoView({block: 'center'}); }
});
$('buch').addEventListener('submit', async e => {
  const f = e.target; if (f.id === 'bForm') return; e.preventDefault(); if (S.busy) return;
  const p = cur();
  if (f.id === 'kForm') {
    const bank = {bk: zahl($('kBk').value), bkDatum: $('kBkD').value, ef: zahl($('kEf').value), efDatum: $('kEfD').value};
    speichern('/api/admin/abrechnung', {buchungen: p.buchungen, bank}, 'Kontostände gespeichert.');
  } else if (f.id === 'aForm') {
    const zu = p.status === 'vorläufig', body = zu ? {aktion: 'definitiv', reDatum: $('aDat').value, frist: zahl($('aFri').value)} : {aktion: 'oeffnen'};
    askConfirm('buchConfirm', zu ? `${p.per} mit ${chf(p.totals.total)} definitiv abschliessen und die Rechnungen per ${dmy(body.reDatum)} erstellen?`
      : `${p.per} wieder öffnen? Die Eigentümer sehen die Abrechnung dann wieder als vorläufig. Bereits verschickte Rechnungen werden nicht zurückgezogen.`,
      () => speichern('/api/admin/abschluss', body, zu ? 'Abgeschlossen.' : 'Wieder geöffnet.'));
    $('buchConfirm').scrollIntoView({block: 'center'});
  } else if (f.dataset.v) {
    const [bet, dat] = f.querySelectorAll('input'), leer = !bet.value.trim();
    if (!leer && !Number.isFinite(zahl(bet.value))) { sag('Vorauszahlung: bitte eine Zahl angeben.', true); return; }
    speichern('/api/admin/vorauszahlung', {owner: f.dataset.v, betrag: leer ? 0 : zahl(bet.value), datum: dat.value}, `Vorauszahlung ${p.owners.find(o => o.id === f.dataset.v).kurz} gespeichert.`, 'PUT');
  } else if (f.dataset.o) {
    const [bet, dat] = f.querySelectorAll('input'), leer = !bet.value.trim();
    if (!leer && !Number.isFinite(zahl(bet.value))) { sag('Zahlung: bitte eine Zahl angeben.', true); return; }
    S.busy = true;
    try { S.admin.payments[p.per] = await api('/api/admin/zahlung', {method: 'PUT', body: {per: p.per, owner: f.dataset.o, betrag: leer ? 0 : zahl(bet.value), datum: dat.value}});
          refreshPeriod(p); konten(); sag(`Zahlung ${p.owners.find(o => o.id === f.dataset.o).kurz} gespeichert.`); }
    catch (err) { sag(err.message || 'Speichern nicht möglich.', true); }
    S.busy = false;
  }
});
}
