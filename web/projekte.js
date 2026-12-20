/* Investitionsentscheide: Projekte, Angebote, Kostenaufteilung und Abstimmung. */
{
const P = window.PORTAL;
const {$, esc, chf, pct, dmy} = P;
const Q = {data: null, open: null, edit: null, sel: {}, msg: {}};
const STATUS = {entwurf: 'Entwurf', info: 'Zur Information', offen: 'Abstimmung offen', abgeschlossen: 'Abgeschlossen'};
const KEY = {wertquote: 'nach Wertquote', gleich: 'zu gleichen Teilen', individuell: 'individueller Schlüssel'};
const VOTE = {ja: 'Ja', nein: 'Nein', enthaltung: 'Enthaltung'};
const DEF_REGEL = {notwendig: 'einfach', nuetzlich: 'doppelt', luxurioes: 'einstimmig', verwaltung: 'doppelt', andere: 'einfach'};

async function load() {
  try { Q.data = await P.api('/api/projekte'); render(); }
  catch (e) { if (e.status !== 401) $('projList').innerHTML = `<p class="msg err">${esc(e.message || 'Die Projekte konnten nicht geladen werden.')}</p>`; }
}
window.renderProjekte = load;

const ownerName = id => Q.data.owners.find(o => o.id === id)?.kurz || id;
const offerSel = p => Q.sel[p.id] || p.angebote.find(a => a.empfohlen)?.id || p.angebote[0]?.id;

function statusPill(p) {
  const t = p.tally;
  if (p.status === 'abgeschlossen') return `<span class="pill${t.stand === 'angenommen' ? ' okp' : ' prov'}">Abgeschlossen · ${t.stand === 'angenommen' ? 'angenommen' : t.stand === 'stichentscheid' ? 'Stichentscheid der Verwaltung' : 'nicht angenommen'}</span>`;
  if (p.status === 'offen') return `<span class="pill prov">${p.fristVorbei ? 'Frist abgelaufen' : 'Abstimmung offen bis ' + esc(dmy(p.frist))}</span>`;
  if (p.status === 'info') return '<span class="pill">Zur Information · Abstimmung noch nicht eröffnet</span>';
  return '<span class="pill">Entwurf · nur für die Verwaltung sichtbar</span>';
}

function render() {
  const d = Q.data, me = d.owner;
  $('projAdmin').hidden = !P.isAdmin();
  const list = d.projekte;
  if (!list.length) {
    $('projList').innerHTML = `<p class="empty">${P.isAdmin() ? 'Noch keine Projekte. Mit «Neues Projekt» legst du den ersten Antrag an.' : 'Zurzeit liegen keine Investitionsanträge vor.'}</p>`;
    return;
  }
  if (!Q.open || !list.some(p => p.id === Q.open)) Q.open = (list.find(p => p.status === 'offen') || list[0]).id;
  $('projList').innerHTML = (list.length < 2 ? '' : `<div class="tabs proj-tabs" role="group" aria-label="Projekte">${list.map(p =>
    `<button type="button" data-open="${esc(p.id)}" aria-pressed="${p.id === Q.open}">${esc(p.titel)}${p.status === 'offen' ? ' · offen' : p.status === 'entwurf' ? ' · Entwurf' : p.status === 'info' ? ' · zur Information' : ''}</button>`).join('')}</div>`) +
    list.filter(p => p.id === Q.open).map(p => Q.edit === p.id ? editor(p) : card(p, me)).join('');
}

function card(p, me) {
  const aid = offerSel(p), a = p.angebote.find(x => x.id === aid), sp = a ? p.splits[a.id] : null;
  const desc = esc(p.beschreibung || '').split(/\n{2,}/).map(x => `<p>${x.replace(/\n/g, '<br>')}</p>`).join('');
  let h = `<article class="proj">
   <div class="proj-head">${statusPill(p)}<h2>${esc(p.titel)}</h2><p class="note">${esc(p.kategorieText)} · Beschluss: ${esc(d_regel(p))}</p></div>
   <div class="grid2">
    <div>
     <div class="proj-desc">${desc || '<p class="note">Keine Beschreibung.</p>'}</div>
     ${(p.dateien || []).length ? `<h3 style="margin-top:18px">Unterlagen zum Projekt</h3>${attachments(p, {id: 'x', dateien: p.dateien})}` : ''}
     <h3 style="margin-top:22px">Angebote</h3>
     <div class="scroll"><table class="data stack"><thead><tr><th></th><th>Anbieter</th><th>Datum</th><th class="num">Betrag</th><th></th></tr></thead><tbody>
     ${p.angebote.map(x => `<tr class="${x.id === aid ? 'sel' : ''}"><td><label class="chk" style="min-height:0;margin:0"><input type="radio" name="off-${esc(p.id)}" data-off="${esc(x.id)}" data-pid="${esc(p.id)}" ${x.id === aid ? 'checked' : ''} aria-label="Kostenaufteilung für ${esc(x.firma)} anzeigen"></label></td>
       <td><b>${esc(x.firma || 'Angebot')}</b>${x.empfohlen ? ' <span class="pill">Antrag</span>' : ''}${x.notiz ? `<br><span class="note">${esc(x.notiz)}</span>` : ''}${attachments(p, x)}</td>
       <td>${esc(dmy(x.datum))}</td><td class="num">${chf(x.betrag)}</td>
       <td>${x.pdf ? `<button class="btn" data-pdf="${esc(x.id)}" data-pid="${esc(p.id)}">PDF</button>` : ''}</td></tr>`).join('')}
     </tbody></table></div>
     <p class="note">Abgestimmt wird über den Antrag (markiertes Angebot). Mit der Auswahl siehst du die Kostenaufteilung der anderen Angebote.</p>
    </div>
    <div>${sp ? sumBox(p, a, sp) : '<p class="note">Noch kein Angebot erfasst.</p>'}</div>
   </div>
   ${sp ? splitTable(p, sp, me) : ''}
   ${p.status === 'entwurf' ? '' : p.status === 'info' ? '<div class="vote"><p class="note">Dieses Projekt ist zur Information freigegeben. Über die Abstimmung informiert die Verwaltung separat.</p></div>' : voteBox(p, me)}
   ${P.isAdmin() ? adminBar(p) : ''}
  </article>`;
  return h;
}
const d_regel = p => Q.data.regeln[p.regel] || '';
const ICON = {pdf: 'PDF', docx: 'Word', xlsx: 'Excel', pptx: 'PowerPoint', txt: 'Text', zip: 'ZIP', heic: 'Bild'};
function attachments(p, x) {
  const ds = x.dateien || []; if (!ds.length) return '';
  const imgs = ds.filter(d => d.thumb), docs = ds.filter(d => !d.thumb);
  return `<div class="att">${imgs.map(d => `<button type="button" class="thumb" data-file="${esc(d.id)}" data-aid="${esc(x.id)}" data-pid="${esc(p.id)}" data-inline="1" title="${esc(d.name)}"><img src="${esc(d.thumb)}" alt="${esc(d.name)}" loading="lazy"></button>`).join('')}
    ${docs.map(d => `<button type="button" class="filechip" data-file="${esc(d.id)}" data-aid="${esc(x.id)}" data-pid="${esc(p.id)}"><b>${esc(ICON[d.ext] || d.ext.toUpperCase())}</b> ${esc(d.name)}</button>`).join('')}</div>`;
}

function sumBox(p, a, sp) {
  const ef = Q.data.ef, me = Q.data.owner, mine = sp.rows.find(r => r.id === me);
  return `<div class="letter"><h3>Kosten: ${esc(a.firma || 'Angebot')}</h3>
   <div class="figs" style="margin-top:10px">
    <div class="fig-row"><span>Kosten gemäss Angebot</span><span>${chf(sp.betrag)}</span></div>
    ${sp.ef ? `<div class="fig-row"><span>− Entnahme Erneuerungsfonds</span><span>${chf(sp.ef)}</span></div>` : ''}
    <div class="fig-row tot"><span>Von den Eigentümern zu bezahlen</span><span>${chf(sp.rest)}</span></div>
    <div class="fig-row sub"><span>Verteilung ${esc(KEY[p.schluessel])}${sp.ef ? ', Entnahme aus dem Fonds nach Wertquote' : ''}</span><span></span></div>
    ${sp.ef && ef != null ? `<div class="fig-row sub"><span>Stand Erneuerungsfonds per ${esc(dmy(Q.data.efDatum))}</span><span>${chf(ef)}</span></div>` : ''}
   </div>
   ${mine ? `<p class="note" style="margin-top:16px">Dein Anteil</p><div class="big">${chf(mine.rest)}</div>${sp.ef ? `<p class="note">zusätzlich zu bezahlen; dazu ${chf(mine.ef)} aus deinem Anteil am Erneuerungsfonds</p>` : ''}` : ''}
  </div>`;
}

function splitTable(p, sp, me) {
  return `<div><h3>Kostenaufteilung auf die Eigentümer</h3>
   <div class="scroll" style="margin-top:10px"><table class="data stack"><thead><tr><th>Eigentümer</th><th class="num">${p.schluessel === 'wertquote' ? 'Wertquote' : 'Schlüssel'}</th>${sp.ef ? '<th class="num">aus Erneuerungsfonds</th>' : ''}<th class="num">zu bezahlen</th>${sp.ef ? '<th class="num">Anteil total</th>' : ''}</tr></thead><tbody>
   ${sp.rows.map(r => `<tr class="${r.id === me ? 'sel' : ''}"><td>${esc(r.kurz)}${r.id === me ? ' <span class="note">(du)</span>' : ''}</td><td class="num">${pct(r.faktor)}</td>${sp.ef ? `<td class="num">${chf(r.ef)}</td>` : ''}<td class="num"><b>${chf(r.rest)}</b></td>${sp.ef ? `<td class="num">${chf(r.total)}</td>` : ''}</tr>`).join('')}
   </tbody><tfoot><tr><td>Total</td><td class="num">${pct(sp.rows.reduce((s, r) => s + r.faktor, 0))}</td>${sp.ef ? `<td class="num">${chf(sp.ef)}</td>` : ''}<td class="num">${chf(sp.rest)}</td>${sp.ef ? `<td class="num">${chf(sp.betrag)}</td>` : ''}</tr></tfoot></table></div></div>`;
}

function bar(label, val, need, txt) {
  return `<div class="vbar"><div class="vlab"><span>${label}</span><span>${txt}</span></div><div class="track"><i style="width:${Math.min(100, val * 100).toFixed(1)}%"></i><b style="left:${(need * 100).toFixed(1)}%" title="erforderlich"></b></div></div>`;
}

function voteBox(p, me) {
  const t = p.tally, st = t.stimmen, n = t.n, open = p.status === 'offen' && !p.fristVorbei;
  const mine = p.meineStimme?.stimme, canVote = open && P.isOwner() && Q.data.owners.some(o => o.id === me);
  const needK = t.regel === 'einstimmig' ? 1 : 0.5, needW = t.regel === 'doppelt' ? 0.5 : null;
  let h = `<div class="vote"><div class="grid2"><div>
    <h3>Abstimmung</h3><p class="note">Erforderlich: ${esc(t.regelText)}. Gemäss Reglement hat jede Wohnung eine Stimme (${n} Stimmen). Massgebend sind alle Wohnungen, nicht nur die abgegebenen Stimmen.</p>
    ${bar('Ja-Stimmen nach Wohnungen', st.ja / n, needK, `${st.ja} von ${n}`)}
    ${needW != null ? bar('Ja-Stimmen nach Wertquoten', t.wq.ja, needW, pct(t.wq.ja)) : ''}
    <p class="tally-line">Stimmen: ${st.ja} Ja · ${st.nein} Nein · ${st.enthaltung} Enthaltung · ${t.offen} ausstehend</p>
    <p class="state ${t.stand === 'angenommen' ? 'ok' : t.stand === 'abgelehnt' ? 'bad' : 'open'}">${
      p.status === 'abgeschlossen' ? (t.stand === 'angenommen' ? 'Antrag angenommen' : t.stand === 'stichentscheid' ? 'Stimmengleichheit: Stichentscheid der Verwaltung' : 'Antrag nicht angenommen') + (t.am ? ` (abgeschlossen am ${esc(dmy(t.am))})` : '')
      : t.stand === 'stichentscheid' ? 'Stimmengleichheit auch nach Wertquoten: Stichentscheid der Verwaltung.' : t.stand === 'angenommen' ? 'Die erforderliche Mehrheit ist erreicht.' : t.stand === 'abgelehnt' ? 'Die erforderliche Mehrheit kann nicht mehr erreicht werden.' : 'Die erforderliche Mehrheit ist noch nicht erreicht.'}</p>
    ${t.hinweis ? `<p class="note"><b>${esc(t.hinweis)}</b> (Reglement: bei Stimmengleichheit entscheidet das Mehr nach Wertquoten, danach der Stichentscheid der Verwaltung.)</p>` : ''}
    <p class="note">${t.zirkular ? 'Alle Eigentümer haben zugestimmt: Gemäss Reglement kann die Versammlung dazu ausbleiben, der Beschluss ist gefasst.'
      : 'Gemäss Reglement ersetzt die Abstimmung im Portal die Versammlung nur, wenn alle Eigentümer dem Antrag zustimmen (ebenso Art. 712m Abs. 2 i.V.m. Art. 66 Abs. 2 ZGB). Sonst gilt das Resultat als Meinungsbild, und der Beschluss wird an der Versammlung gefasst.'}</p>
    ${p.splits && p.ef ? '<p class="note">Entnahmen aus dem Erneuerungsfonds brauchen einen Beschluss der Versammlung oder die Zustimmung aller (Reglement § 12 Abs. 2).</p>' : ''}
    ${p.inKompetenz ? '<p class="note">Der Antrag liegt mit höchstens CHF 5\'000 in der Kompetenz der Verwaltung (Reglement § 16 Abs. 2). Die Abstimmung dient hier als Meinungsbild.</p>' : ''}
   </div><div>`;
  if (canVote) {
    h += `<div class="letter"><h3>Deine Stimme</h3>${mine ? `<p class="note">Du hast am ${esc(dmy(p.meineStimme.zeit))} mit <b>${VOTE[mine]}</b> gestimmt. Bis zum Ende der Frist kannst du deine Stimme ändern.</p>` : `<p class="note">Bitte bis am ${esc(dmy(p.frist))} abstimmen.</p>`}
      <label for="kom-${esc(p.id)}">Bemerkung (optional, nach Abschluss für alle sichtbar)</label><textarea id="kom-${esc(p.id)}" rows="2" maxlength="1000">${esc(p.meineStimme?.kommentar || '')}</textarea>
      <div class="tools" style="margin-top:12px">${Object.entries(VOTE).map(([k, l]) => `<button class="btn${mine === k ? ' primary' : ''}" data-vote="${k}" data-pid="${esc(p.id)}" aria-pressed="${mine === k}">${l}</button>`).join('')}</div>
      <p class="msg" role="status">${esc(Q.msg[p.id] || '')}</p></div>`;
  } else if (P.isOwner() && mine) {
    h += `<p class="note">Deine Stimme: <b>${VOTE[mine]}</b></p>`;
  }
  const names = Q.data.owners.map(o => {
    const v = p.stimmen?.[o.id];
    return `<tr><td>${esc(o.kurz)}${o.stimmen > 1 ? ` <span class="note">(${o.stimmen} Wohnungen, ${o.stimmen} Stimmen)</span>` : ''}</td><td>${v ? `<b>${VOTE[v.stimme]}</b>${v.kommentar ? `<br><span class="note">${esc(v.kommentar)}</span>` : ''}` : p.abgestimmt.includes(o.id) ? '<span class="state ok">abgestimmt</span>' : '<span class="note">ausstehend</span>'}</td></tr>`;
  }).join('');
  h += `<h3 style="margin-top:18px">${p.stimmen ? 'Stimmen' : 'Stimmabgabe'}</h3><table class="data"><tbody>${names}</tbody></table>
    ${p.stimmen || p.status === 'abgeschlossen' ? '' : '<p class="note">Wie jemand gestimmt hat, wird nach Abschluss der Abstimmung angezeigt.</p>'}
   </div></div></div>`;
  return h;
}

function adminBar(p) {
  const b = (act, label, cls = '') => `<button class="btn ${cls}" data-act="${act}" data-pid="${esc(p.id)}">${label}</button>`;
  let h = '<div class="admin-bar"><h3>Verwaltung</h3><div class="tools">';
  h += b('edit', 'Bearbeiten');
  if (p.status === 'entwurf') h += b('info', 'Für Eigentümer sichtbar machen', 'primary') + b('open', 'Abstimmung eröffnen') + b('delete', 'Löschen');
  if (p.status === 'info') h += b('open', 'Abstimmung eröffnen', 'primary') + b('draft', 'Wieder auf Entwurf');
  if (p.status === 'offen') h += b('mail-eroeffnet', 'Einladung an alle senden', 'primary') + b('mail-erinnerung', 'Erinnerung an Ausstehende') + b('close', 'Abstimmung abschliessen', 'warn');
  if (p.status === 'abgeschlossen') h += b('mail-ergebnis', 'Ergebnis an alle senden', 'primary');
  if (p.status === 'offen' || p.status === 'abgeschlossen') h += b('mail-test', 'Testmail an mich') + b('reset', 'Stimmen zurücksetzen');
  h += `</div><div id="conf-${esc(p.id)}"></div><p class="msg" role="status" id="amsg-${esc(p.id)}">${esc(Q.msg['a' + p.id] || '')}</p></div>`;
  return h;
}

/* ---------- Editor ---------- */
function editor(p) {
  const isNew = !p.id || p.id === 'neu', d = Q.data;
  const opt = (obj, v) => Object.entries(obj).map(([k, l]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${esc(l)}</option>`).join('');
  return `<form class="letter proj-edit" id="projForm" data-pid="${esc(p.id || 'neu')}">
   <h2>${isNew ? 'Neues Projekt' : 'Projekt bearbeiten'}</h2>
   ${p.abgestimmt?.length ? '<p class="msg err">Es wurden schon Stimmen abgegeben: Kosten, Angebote und Mehrheitsregel sind gesperrt, bis die Stimmen zurückgesetzt werden.</p>' : ''}
   <label for="fTitel">Titel</label><input type="text" id="fTitel" maxlength="160" required value="${esc(p.titel || '')}">
   <label for="fBeschr">Beschreibung (Ausgangslage, Massnahme, Termine)</label><textarea id="fBeschr" rows="8" maxlength="20000">${esc(p.beschreibung || '')}</textarea>
   <div id="fProjFiles">${fileBlock(p.dateien, 'Unterlagen zum Projekt (Projektskizzen, Bilder, Pläne)')}</div>
   <div class="grid3">
    <div><label for="fKat">Art der Massnahme</label><select id="fKat">${opt(d.kategorien, p.kategorie || 'nuetzlich')}</select></div>
    <div><label for="fRegel">Erforderliche Mehrheit</label><select id="fRegel">${opt(d.regeln, p.regel || DEF_REGEL[p.kategorie || 'nuetzlich'])}</select></div>
    <div><label for="fFrist">Abstimmen bis</label><input type="date" id="fFrist" value="${esc(p.frist || '')}"></div>
   </div>
   <p class="note">Stimmrecht pro Wohnung (Reglement). Mehrheiten für bauliche Massnahmen nach ZGB: notwendig (Art. 647c) einfaches Mehr, nützlich (Art. 647d) doppeltes Mehr, luxuriös (Art. 647e) Einstimmigkeit. Bis CHF 5'000 entscheidet die Verwaltung (§ 16 Abs. 2).</p>
   <h3 style="margin-top:22px">Angebote</h3>
   <p class="note">Das markierte Angebot ist der Antrag, über den abgestimmt wird.</p>
   <div id="fOffers">${(p.angebote?.length ? p.angebote : [{empfohlen: true}]).map(offerRow).join('')}</div>
   <button class="btn" type="button" data-act="addoffer">Angebot hinzufügen</button>
   <h3 style="margin-top:22px">Finanzierung</h3>
   <div class="grid3">
    <div><label for="fEF">Entnahme Erneuerungsfonds (CHF)</label><input type="text" inputmode="decimal" id="fEF" value="${esc(p.ef || '')}" placeholder="0"></div>
    <div><label for="fKey">Verteilung des Rests</label><select id="fKey">${opt(KEY, p.schluessel || 'wertquote')}</select></div>
    <div class="note" style="align-self:end">${d.ef != null ? `Erneuerungsfonds per ${esc(dmy(d.efDatum))}: ${chf(d.ef)}` : ''}</div>
   </div>
   <div id="fInd" ${p.schluessel === 'individuell' ? '' : 'hidden'}><table class="data"><tbody>${d.owners.map(o =>
     `<tr><td>${esc(o.kurz)}</td><td class="num">WQ ${pct(o.wq)}</td><td style="width:9em"><input type="text" inputmode="decimal" data-ind="${esc(o.id)}" value="${esc(p.individuell?.[o.id] ?? (o.wq * 100).toFixed(1))}" aria-label="Anteil ${esc(o.kurz)} in Prozent"></td></tr>`).join('')}</tbody></table></div>
   <div class="tools" style="margin-top:20px"><button class="btn primary" type="submit">Speichern</button><button class="btn" type="button" data-act="cancel">Abbrechen</button></div>
   <p class="msg" role="status" id="fMsg"></p>
  </form>`;
}
function offerRow(a) {
  return `<div class="offer" data-aid="${esc(a.id || '')}" data-haspdf="${a.pdf ? 1 : ''}">
   <label class="chk off-pick"><input type="radio" name="fEmpf" ${a.empfohlen ? 'checked' : ''}> Antrag</label>
   <div><label>Anbieter</label><input type="text" data-f="firma" maxlength="120" value="${esc(a.firma || '')}"></div>
   <div><label>Datum</label><input type="date" data-f="datum" value="${esc(a.datum || '')}"></div>
   <div><label>Betrag (CHF)</label><input type="text" inputmode="decimal" data-f="betrag" value="${esc(a.betrag ?? '')}"></div>
   <div class="off-wide"><label>Bemerkung</label><input type="text" data-f="notiz" maxlength="2000" value="${esc(a.notiz || '')}"></div>
   <div class="off-wide tools"><label class="note" style="margin:0">Angebot als PDF ${a.pdf ? '(vorhanden, neues ersetzt es)' : ''}</label><input type="file" accept=".pdf,application/pdf" data-f="file"></div>
   <div class="off-wide">${fileBlock(a.dateien, 'Weitere Dateien (Produktbeschreibungen, Bilder, Pläne)')}</div>
   <div class="off-wide tools"><button class="btn" type="button" data-act="deloffer">Angebot entfernen</button></div>
  </div>`;
}
const EXT = ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'gif', 'heic', 'docx', 'xlsx', 'pptx', 'txt', 'zip'], MAXF = 20;
const ACCEPT = EXT.map(e => '.' + e).join(',');
function fileBlock(dateien, label) {
  return `<div class="fblock"><label>${label}</label>
    <ul class="flist">${(dateien || []).map(d => `<li data-did="${esc(d.id)}" data-ext="${esc(d.ext)}" data-name="${esc(d.name)}"><span>${esc(d.name)}</span><button class="btn" type="button" data-act="deldatei">Entfernen</button></li>`).join('')}</ul>
    <input type="file" multiple accept="${ACCEPT}" data-f="extra"><span class="note"> PDF, Bilder (JPG, PNG, WebP, HEIC), Word, Excel, PowerPoint, ZIP; höchstens ${MAXF} Dateien</span></div>`;
}
const readBlock = el => ({dateien: [...el.querySelectorAll('.flist li')].map(li => ({id: li.dataset.did, ext: li.dataset.ext, name: li.dataset.name})),
                          extra: [...el.querySelector('[data-f=extra]').files]});
async function uploadExtra(pid, folder, target, files, msg) {
  const used = new Set(target.dateien.map(d => d.id));
  for (const f of files) {
    let n = 1; while (used.has('d' + n)) n++; const did = 'd' + n; used.add(did);
    const ext = f.name.split('.').pop().toLowerCase();
    msg.textContent = `${f.name} wird hochgeladen …`;
    const j = await P.api('/api/admin/upload-url', {method: 'POST', body: {name: `proj-${pid}-${folder}-${did}.${ext}`}});
    const r = await fetch(j.url, {method: 'PUT', headers: {'content-type': j.contentType}, body: f});
    if (!r.ok) throw {message: `Upload von ${f.name} fehlgeschlagen (${r.status})`};
    target.dateien = [...target.dateien, {id: did, ext, name: f.name}];
  }
  return files.length > 0;
}
const num = v => { const x = parseFloat(String(v || '').replace(/['’\s]/g, '').replace(',', '.')); return isFinite(x) ? x : 0; };

async function saveForm(form) {
  const pid = form.dataset.pid, msg = $('fMsg');
  const offers = [...form.querySelectorAll('.offer')].map(r => ({
    id: r.dataset.aid || null, firma: r.querySelector('[data-f=firma]').value.trim(), datum: r.querySelector('[data-f=datum]').value,
    betrag: num(r.querySelector('[data-f=betrag]').value), notiz: r.querySelector('[data-f=notiz]').value.trim(),
    empfohlen: r.querySelector('input[type=radio]').checked, pdf: !!r.dataset.haspdf, file: r.querySelector('[data-f=file]').files[0],
    ...readBlock(r.querySelector('.fblock'))}))
    .filter(a => a.firma || a.betrag || a.file || a.extra.length || a.dateien.length);
  const pf = readBlock($('fProjFiles'));
  for (const a of [...offers, pf]) {
    const bad = a.extra.find(f => !EXT.includes(f.name.split('.').pop().toLowerCase()));
    if (bad) { msg.className = 'msg err'; msg.textContent = `Dateityp nicht erlaubt: ${bad.name}`; return; }
    if (a.dateien.length + a.extra.length > MAXF) { msg.className = 'msg err'; msg.textContent = `Höchstens ${MAXF} Dateien pro Projekt bzw. Angebot.`; return; }
  }
  const ind = {}; form.querySelectorAll('[data-ind]').forEach(i => ind[i.dataset.ind] = num(i.value));
  const body = {id: pid === 'neu' ? undefined : pid, titel: $('fTitel').value.trim(), beschreibung: $('fBeschr').value,
    kategorie: $('fKat').value, regel: $('fRegel').value, frist: $('fFrist').value, ef: num($('fEF').value), schluessel: $('fKey').value,
    individuell: ind, angebote: offers.map(({file, extra, ...a}) => a), dateien: pf.dateien};
  msg.className = 'msg'; msg.textContent = 'Wird gespeichert …';
  try {
    let p = await P.api('/api/admin/projekte', {method: 'POST', body});
    // PDFs der Angebote hochladen (Zuordnung über die Reihenfolge)
    let changed = false;
    for (let i = 0; i < offers.length; i++) {
      const f = offers[i].file; if (!f) continue;
      const aid = p.angebote[i].id;
      msg.textContent = `PDF ${f.name} wird hochgeladen …`;
      const j = await P.api('/api/admin/upload-url', {method: 'POST', body: {name: `proj-${p.id}-${aid}.pdf`}});
      const r = await fetch(j.url, {method: 'PUT', headers: {'content-type': j.contentType}, body: f});
      if (!r.ok) throw {message: `Upload von ${f.name} fehlgeschlagen (${r.status})`};
      p.angebote[i].pdf = true; changed = true;
    }
    // weitere Dateien zum Projekt und zu den Angeboten
    p.dateien = (p.dateien || []).map(({thumb, ...d}) => d);
    if (await uploadExtra(p.id, 'x', p, pf.extra, msg)) changed = true;
    for (let i = 0; i < offers.length; i++) {
      const ang = p.angebote[i]; ang.dateien = (ang.dateien || []).map(({thumb, ...d}) => d);
      if (await uploadExtra(p.id, ang.id, ang, offers[i].extra, msg)) changed = true;
    }
    if (changed) p = await P.api('/api/admin/projekte', {method: 'POST', body: {...p, angebote: p.angebote, dateien: p.dateien}});
    Q.edit = null; Q.open = p.id; await load();
  } catch (e) { msg.className = 'msg err'; msg.textContent = e.message || 'Speichern nicht möglich.'; }
}

function confirmBox(pid, text, act, label) {
  $('conf-' + pid).innerHTML = `<div class="confirm"><p>${text}</p><div class="tools"><button class="btn warn" data-act="${act}" data-pid="${esc(pid)}" data-ok="1">${label}</button><button class="btn" data-act="noconf" data-pid="${esc(pid)}">Abbrechen</button></div></div>`;
}

async function adminAction(act, pid, ok) {
  const p = Q.data.projekte.find(x => x.id === pid), say = t => { Q.msg['a' + pid] = t; const el = $('amsg-' + pid); if (el) el.textContent = t; };
  try {
    if (act === 'edit') { Q.edit = pid; render(); return; }
    if (act === 'noconf') { $('conf-' + pid).innerHTML = ''; return; }
    if (act === 'open') {
      if (!ok) return confirmBox(pid, `Abstimmung über «${esc(p.titel)}» eröffnen? Danach sehen alle Eigentümer das Projekt. Die Einladung per E-Mail verschickst du anschliessend separat.`, 'open', 'Eröffnen');
      await P.api('/api/admin/projekte/status', {method: 'POST', body: {id: pid, status: 'offen'}}); Q.msg['a' + pid] = 'Die Abstimmung ist eröffnet.';
    }
    if (act === 'info') {
      await P.api('/api/admin/projekte/status', {method: 'POST', body: {id: pid, status: 'info'}}); Q.msg['a' + pid] = 'Alle Eigentümer sehen das Projekt jetzt (ohne Abstimmung).';
    }
    if (act === 'draft') {
      await P.api('/api/admin/projekte/status', {method: 'POST', body: {id: pid, status: 'entwurf'}}); Q.msg['a' + pid] = 'Das Projekt ist wieder ein Entwurf und nur für die Verwaltung sichtbar.';
    }
    if (act === 'close') {
      if (!ok) return confirmBox(pid, `Abstimmung jetzt abschliessen? Ausstehende Eigentümer können danach nicht mehr abstimmen, und alle sehen die einzelnen Stimmen.`, 'close', 'Abschliessen');
      await P.api('/api/admin/projekte/status', {method: 'POST', body: {id: pid, status: 'abgeschlossen'}}); Q.msg['a' + pid] = 'Die Abstimmung ist abgeschlossen.';
    }
    if (act === 'reset') {
      if (!ok) return confirmBox(pid, `Alle ${p.abgestimmt.length} abgegebenen Stimmen löschen? Das lässt sich nicht rückgängig machen. Die Abstimmung ist danach wieder offen.`, 'reset', 'Stimmen löschen');
      await P.api('/api/admin/projekte/reset', {method: 'POST', body: {id: pid}}); Q.msg['a' + pid] = 'Die Stimmen sind zurückgesetzt.';
    }
    if (act === 'delete') {
      if (!ok) return confirmBox(pid, `Entwurf «${esc(p.titel)}» löschen?`, 'delete', 'Löschen');
      await P.api('/api/admin/projekte', {method: 'DELETE', body: {id: pid}}); Q.open = null;
    }
    if (act.startsWith('mail-')) {
      const art = act.slice(5), test = art === 'test';
      const what = {eroeffnet: 'die Einladung an alle Eigentümer', erinnerung: 'eine Erinnerung an alle, die noch nicht abgestimmt haben', ergebnis: 'das Ergebnis an alle Eigentümer'}[art];
      if (!test && !ok) return confirmBox(pid, `Jetzt ${what} senden?`, act, 'Senden');
      say('Wird gesendet …');
      const j = await P.api('/api/admin/projekte/mail', {method: 'POST', body: {id: pid, test, art: test ? (p.status === 'abgeschlossen' ? 'ergebnis' : 'eroeffnet') : art}});
      const okN = j.results.filter(r => r.ok).length, bad = j.results.filter(r => !r.ok);
      say(test ? (okN ? 'Testmail an dich gesendet.' : 'Testmail konnte nicht gesendet werden.')
        : `${okN} E-Mail(s) gesendet.` + (bad.length ? ' Nicht gesendet: ' + bad.map(r => `${ownerName(r.owner)} (${r.error})`).join(', ') : ''));
      $('conf-' + pid).innerHTML = ''; return;
    }
    await load();
  } catch (e) { say(e.message || 'Aktion nicht möglich.'); }
}

$('vProj').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.open) { Q.open = b.dataset.open; Q.edit = null; render(); return; }
  if (b.id === 'projNew') { Q.edit = 'neu'; Q.open = 'neu'; $('projList').innerHTML = editor({}); return; }
  if (b.dataset.pdf) {
    try { const j = await P.api(`/api/projekt-pdf?id=${encodeURIComponent(b.dataset.pid)}&a=${encodeURIComponent(b.dataset.pdf)}`); location.href = j.url; }
    catch (err) { alertMsg(b.dataset.pid, err.message); } return;
  }
  if (b.dataset.file) {
    const w = b.dataset.inline ? window.open('', '_blank') : null;
    try { const j = await P.api(`/api/projekt-datei?id=${encodeURIComponent(b.dataset.pid)}&a=${encodeURIComponent(b.dataset.aid)}&d=${encodeURIComponent(b.dataset.file)}${b.dataset.inline ? '&inline=1' : ''}`);
          if (w) w.location = j.url; else location.href = j.url; }
    catch (err) { if (w) w.close(); alertMsg(b.dataset.pid, err.message); } return;
  }
  if (b.dataset.vote) {
    const pid = b.dataset.pid;
    try {
      const v = await P.api(`/api/projekte/${pid}/stimme`, {method: 'POST', body: {stimme: b.dataset.vote, kommentar: $('kom-' + pid)?.value || ''}});
      const i = Q.data.projekte.findIndex(x => x.id === pid); Q.data.projekte[i] = v;
      Q.msg[pid] = `Danke, deine Stimme (${VOTE[b.dataset.vote]}) ist gespeichert.`; render();
    } catch (err) { Q.msg[pid] = err.message || 'Die Stimme konnte nicht gespeichert werden.'; render(); }
    return;
  }
  const act = b.dataset.act; if (!act) return;
  if (act === 'addoffer') { $('fOffers').insertAdjacentHTML('beforeend', offerRow({})); return; }
  if (act === 'deloffer') { b.closest('.offer').remove(); return; }
  if (act === 'deldatei') { b.closest('li').remove(); return; }
  if (act === 'cancel') { Q.edit = null; if (Q.open === 'neu') Q.open = null; render(); return; }
  adminAction(act, b.dataset.pid, !!b.dataset.ok);
});
function alertMsg(pid, t) { Q.msg[pid] = t; render(); }
$('vProj').addEventListener('change', e => {
  const t = e.target;
  if (t.dataset.off) { Q.sel[t.dataset.pid] = t.dataset.off; render(); }
  if (t.id === 'fKey') $('fInd').hidden = t.value !== 'individuell';
  if (t.id === 'fKat') $('fRegel').value = DEF_REGEL[t.value] || 'einfach';
});
$('vProj').addEventListener('submit', e => { if (e.target.id === 'projForm') { e.preventDefault(); saveForm(e.target); } });
}
