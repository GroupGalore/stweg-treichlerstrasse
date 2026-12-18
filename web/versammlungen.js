/* Versammlungen: Traktanden, Protokolle, Unterlagen und Nachrichten der Eigentümer. */
{
const P = window.PORTAL;
const {$, esc, dmy} = P;
const V = {data: null, edit: null, msg: {}, draft: {}};
const STATUS = {entwurf: 'Entwurf · nur für die Verwaltung sichtbar', geplant: 'Geplant', durchgefuehrt: 'Durchgeführt'};
const EXT = ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'gif', 'heic', 'docx', 'xlsx', 'pptx', 'txt', 'zip'], MAXF = 20;
const ICON = {pdf: 'PDF', docx: 'Word', xlsx: 'Excel', pptx: 'PowerPoint', txt: 'Text', zip: 'ZIP', heic: 'Bild', jpg: 'Bild', jpeg: 'Bild', png: 'Bild', webp: 'Bild', gif: 'Bild'};
const WT = ['Sonntag', 'Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag'];

async function load() {
  try { V.data = await P.api('/api/versammlungen'); render(); }
  catch (e) { if (e.status !== 401) $('versList').innerHTML = `<p class="msg err">${esc(e.message || 'Die Versammlungen konnten nicht geladen werden.')}</p>`; }
}
window.renderVersammlungen = load;

const para = t => esc(t || '').split(/\n{2,}/).map(x => `<p>${x.replace(/\n/g, '<br>')}</p>`).join('');
/* Protokolltext: Leerzeile trennt Abschnitte; Zeilen mit «-», «•» oder «1.» werden Listen; kurze Zeile in GROSSBUCHSTABEN wird Zwischentitel */
function protoHtml(t) {
  return (t || '').replace(/\r/g, '').split(/\n{2,}/).map(block => {
    const lines = block.split('\n').filter(l => l.trim());
    if (!lines.length) return '';
    let h = '';
    if (lines[0].trim().length <= 60 && lines[0] === lines[0].toUpperCase() && /[A-ZÄÖÜ]/.test(lines[0])) h = `<h4>${esc(lines.shift().trim())}</h4>`;
    if (!lines.length) return h;
    if (lines.every(l => /^\s*([-•*]|\d+[.)])\s+/.test(l))) {
      const ol = /^\s*\d/.test(lines[0]);
      return h + `<${ol ? 'ol' : 'ul'}>${lines.map(l => `<li>${esc(l.replace(/^\s*([-•*]|\d+[.)])\s+/, ''))}</li>`).join('')}</${ol ? 'ol' : 'ul'}>`;
    }
    return h + `<p>${lines.map(esc).join('<br>')}</p>`;
  }).join('');
}
const when = v => { const d = new Date(v.datum + 'T12:00'); return `${WT[d.getDay()]}, ${dmy(v.datum)}${v.zeit ? ', ' + v.zeit + ' Uhr' : ''}`; };
const zeit = iso => { const d = new Date(iso); return `${dmy(iso.slice(0, 10))}, ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

function render() {
  const lst = V.data.versammlungen;
  $('versAdmin').hidden = !P.isAdmin();
  if (V.edit) { $('versList').innerHTML = editor(V.edit === 'neu' ? {} : lst.find(v => v.id === V.edit) || {}); return; }
  if (!lst.length) { $('versList').innerHTML = `<p class="empty">${P.isAdmin() ? 'Noch keine Versammlungen erfasst. Mit «Neue Versammlung» legen Sie die nächste Sitzung oder ein früheres Protokoll an.' : 'Zurzeit sind keine Versammlungen erfasst.'}</p>`; return; }
  const next = lst.filter(v => !v.vorbei && v.status !== 'durchgefuehrt'), past = lst.filter(v => !next.includes(v));
  let h = '';
  if (next.length) h += `<div class="sect-h"><h2>${next.length > 1 ? 'Kommende Versammlungen' : 'Nächste Versammlung'}</h2></div>` + next.map(v => card(v, true)).join('');
  if (past.length) h += `<div class="sect-h" style="margin-top:clamp(28px,4vw,52px)"><h2>Frühere Versammlungen und Protokolle</h2></div>` +
    past.map(v => `<details class="vers-past" ${V.msg[v.id] || V.draft[v.id] ? 'open' : ''}><summary><b>${esc(when(v))}</b>&nbsp;· ${esc(v.titel || v.artText)}${protokolle(v).length ? ' · Protokoll' : ''}</summary>${card(v, false)}</details>`).join('');
  $('versList').innerHTML = h;
}

const protokolle = v => (v.dateien || []).filter(d => d.kat === 'protokoll');

function card(v, upcoming) {
  const files = k => (v.dateien || []).filter(d => d.kat === k);
  const proj = V.data.projekte || {};
  return `<article class="proj vers">
   <div class="proj-head">${v.status === 'entwurf' ? `<span class="pill">${STATUS.entwurf}</span>` : ''}
    ${upcoming ? `<h2>${esc(when(v))}</h2>${v.ort ? `<p class="vers-ort">Ort: ${esc(v.ort)}</p>` : ''}<p class="note">${esc(v.titel || v.artText)}</p>` : (v.ort ? `<p class="vers-ort">Ort: ${esc(v.ort)}</p><p class="note">${esc(v.artText)}</p>` : '')}</div>
   <div class="grid2">
    <div>
     ${v.hinweis ? `<div class="proj-desc">${para(v.hinweis)}</div>` : ''}
     <h3>Traktanden</h3>
     ${v.traktanden?.length ? `<ol class="trakt">${v.traktanden.map(t => `<li><b>${esc(t.titel)}</b>${t.projekt && proj[t.projekt] ? ` · <a href="#projekte">Projekt «${esc(proj[t.projekt])}» ansehen</a>` : ''}${t.text ? `<div class="note">${para(t.text)}</div>` : ''}</li>`).join('')}</ol>`
       : `<p class="note">${upcoming ? 'Die Traktandenliste folgt mit der Einladung.' : 'Keine Traktanden erfasst.'}</p>`}
     ${v.protokoll ? `<h3>Protokoll</h3><div class="proto-text">${protoHtml(v.protokoll)}</div>` : ''}
    </div>
    <div>
     ${protokolle(v).length ? `<h3>${v.protokoll ? 'Dokumente zur Versammlung' : 'Protokoll'}</h3>${fileList(v, protokolle(v))}` : (!upcoming && !v.protokoll ? '<p class="note">Zu dieser Versammlung ist noch kein Protokoll hochgeladen.</p>' : '')}
     ${files('einladung').length ? `<h3>Einladung</h3>${fileList(v, files('einladung'))}` : ''}
     ${files('beilage').length ? `<h3>Unterlagen</h3>${fileList(v, files('beilage'))}` : ''}
    </div>
   </div>
   ${messages(v, upcoming)}
   ${P.isAdmin() ? `<div class="admin-bar"><h3>Verwaltung</h3><div class="tools"><button class="btn" data-act="edit" data-vid="${esc(v.id)}">Bearbeiten</button>${v.protokoll ? `<button class="btn" data-act="copy" data-vid="${esc(v.id)}">Protokolltext für E-Mail kopieren</button>` : ''}${v.status === 'entwurf' ? `<button class="btn primary" data-act="publish" data-vid="${esc(v.id)}">Für Eigentümer sichtbar machen</button>` : ''}<button class="btn" data-act="delete" data-vid="${esc(v.id)}">Löschen</button></div><div id="vconf-${esc(v.id)}"></div></div>` : ''}
  </article>`;
}

function fileList(v, ds) {
  return `<div class="att">${ds.map(d => `<button type="button" class="filechip" data-file="${esc(d.id)}" data-vid="${esc(v.id)}"><b>${esc(ICON[d.ext] || d.ext.toUpperCase())}</b> ${esc(d.name)}</button>`).join('')}</div>`;
}

function messages(v, upcoming) {
  const arten = V.data.nachrichtArten, ms = v.nachrichten || [];
  const opts = upcoming ? ['nachricht', 'antrag'] : ['nachricht', 'protokoll'];
  const d = V.draft[v.id] || {};
  return `<div class="vote msgs"><h3>Nachrichten der Eigentümer${ms.length ? ` (${ms.length})` : ''}</h3>
   <p class="note">${upcoming ? 'Fragen, Hinweise oder Anträge zur Traktandenliste. Alle Eigentümer und die Verwaltung sehen Ihre Nachricht.' : 'Bemerkungen zum Protokoll oder Nachfragen. Alle Eigentümer und die Verwaltung sehen Ihre Nachricht.'}</p>
   ${ms.length ? `<ul class="msglist">${ms.map(m => `<li class="${m.von === 'Verwaltung' ? 'vw' : ''}${m.eigene ? ' mine' : ''}">
      <div class="mhead"><b>${esc(m.von)}</b><span class="note">${esc(zeit(m.zeit))}</span>${m.art !== 'nachricht' ? `<span class="pill${m.art === 'antrag' ? ' prov' : ''}">${esc(arten[m.art] || '')}</span>` : ''}${m.traktandum && v.traktanden?.[m.traktandum - 1] ? `<span class="note">zu Traktandum ${m.traktandum}: ${esc(v.traktanden[m.traktandum - 1].titel)}</span>` : ''}</div>
      ${para(m.text)}${m.loeschbar ? `<button class="btn mini" data-delmsg="${esc(m.id)}" data-vid="${esc(v.id)}">Löschen</button>` : ''}</li>`).join('')}</ul>` : '<p class="empty" style="margin:8px 0">Noch keine Nachrichten.</p>'}
   <form class="letter msgform" data-vid="${esc(v.id)}">
    <label for="mt-${esc(v.id)}">${P.isAdmin() ? 'Nachricht als Verwaltung' : 'Ihre Nachricht'}</label>
    <textarea id="mt-${esc(v.id)}" rows="3" maxlength="4000" required>${esc(d.text || '')}</textarea>
    <div class="grid3">
     <div><label for="ma-${esc(v.id)}">Art</label><select id="ma-${esc(v.id)}">${opts.map(k => `<option value="${k}" ${d.art === k ? 'selected' : ''}>${esc(arten[k])}</option>`).join('')}</select></div>
     ${v.traktanden?.length ? `<div><label for="mr-${esc(v.id)}">Bezug</label><select id="mr-${esc(v.id)}"><option value="">allgemein</option>${v.traktanden.map((t, i) => `<option value="${i + 1}" ${String(d.tr) === String(i + 1) ? 'selected' : ''}>Traktandum ${i + 1}: ${esc(t.titel)}</option>`).join('')}</select></div>` : '<div></div>'}
     <div style="align-self:end"><button class="btn primary" type="submit">Senden</button></div>
    </div>
    <p class="msg" role="status">${esc(V.msg[v.id] || '')}</p>
   </form></div>`;
}

/* ---------- Editor (Verwaltung) ---------- */
function editor(v) {
  const isNew = !v.id, d = V.data;
  const opt = (obj, cur) => Object.entries(obj).map(([k, l]) => `<option value="${k}" ${k === cur ? 'selected' : ''}>${esc(l)}</option>`).join('');
  const st = {entwurf: 'Entwurf (nur Verwaltung)', geplant: 'Geplant (für Eigentümer sichtbar)', durchgefuehrt: 'Durchgeführt'};
  return `<form class="letter proj-edit" id="versForm" data-vid="${esc(v.id || 'neu')}">
   <h2>${isNew ? 'Neue Versammlung' : 'Versammlung bearbeiten'}</h2>
   <div class="grid3">
    <div><label for="vDatum">Datum</label><input type="date" id="vDatum" required value="${esc(v.datum || '')}"></div>
    <div><label for="vZeit">Zeit</label><input type="text" id="vZeit" placeholder="19:00" maxlength="5" value="${esc(v.zeit || '')}"></div>
    <div><label for="vStatus">Status</label><select id="vStatus">${opt(st, v.status || 'entwurf')}</select></div>
   </div>
   <div class="grid3">
    <div><label for="vArt">Art</label><select id="vArt">${opt(d.arten, v.art || 'ordentlich')}</select></div>
    <div><label for="vOrt">Ort</label><input type="text" id="vOrt" maxlength="200" value="${esc(v.ort || '')}"></div>
    <div><label for="vTitel">Titel (optional)</label><input type="text" id="vTitel" maxlength="160" value="${esc(v.titel || '')}" placeholder="z.B. Ordentliche Versammlung 2026"></div>
   </div>
   <label for="vHinweis">Hinweis an die Eigentümer (optional)</label><textarea id="vHinweis" rows="3" maxlength="4000">${esc(v.hinweis || '')}</textarea>
   <label for="vProto">Protokoll als Text (optional)</label><textarea id="vProto" rows="14" maxlength="30000" placeholder="Wird unter den Traktanden angezeigt und kann für die E-Mail kopiert werden.">${esc(v.protokoll || '')}</textarea>
   <p class="note">Eine Leerzeile beginnt einen neuen Abschnitt. Zeilen mit «-» oder «•» werden Aufzählungen, mit «1.» nummerierte Listen. Eine kurze Zeile in GROSSBUCHSTABEN wird zum Zwischentitel.</p>
   <h3 style="margin-top:22px">Traktanden</h3>
   <div id="vTrakt">${(v.traktanden?.length ? v.traktanden : [{}]).map(traktRow).join('')}</div>
   <button class="btn" type="button" data-act="addtr">Traktandum hinzufügen</button>
   <h3 style="margin-top:22px">Dateien</h3>
   <ul class="flist" id="vFiles">${(v.dateien || []).map(fileRow).join('')}</ul>
   <div class="tools"><select id="vKat" aria-label="Art der neuen Dateien">${opt(d.kategorien, 'protokoll')}</select><input type="file" multiple accept="${EXT.map(e => '.' + e).join(',')}" id="vUpload"></div>
   <p class="note">Wählen Sie zuerst die Art (Protokoll, Einladung, Beilage) und dann die Dateien. PDF, Bilder, Word, Excel, PowerPoint, ZIP; höchstens ${MAXF} Dateien.</p>
   <div class="tools" style="margin-top:20px"><button class="btn primary" type="submit">Speichern</button><button class="btn" type="button" data-act="cancel">Abbrechen</button></div>
   <p class="msg" role="status" id="vMsg"></p>
  </form>`;
}
function traktRow(t) {
  const proj = V.data.projekte || {};
  return `<div class="trow">
   <div class="off-wide"><label>Titel</label><input type="text" data-f="titel" maxlength="200" value="${esc(t.titel || '')}"></div>
   <div class="off-wide"><label>Erläuterung (optional)</label><textarea data-f="text" rows="2" maxlength="4000">${esc(t.text || '')}</textarea></div>
   ${Object.keys(proj).length ? `<div><label>Verknüpftes Investitionsprojekt</label><select data-f="projekt"><option value="">–</option>${Object.entries(proj).map(([k, l]) => `<option value="${k}" ${k === t.projekt ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>` : ''}
   <div class="tools" style="align-self:end"><button class="btn" type="button" data-act="up">↑</button><button class="btn" type="button" data-act="deltr">Entfernen</button></div>
  </div>`;
}
function fileRow(d) {
  const kat = V.data.kategorien;
  return `<li data-did="${esc(d.id)}" data-ext="${esc(d.ext)}" data-name="${esc(d.name)}"><span>${esc(d.name)}</span>
   <select data-f="kat" aria-label="Art">${Object.entries(kat).map(([k, l]) => `<option value="${k}" ${k === d.kat ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>
   <button class="btn" type="button" data-act="delfile">Entfernen</button></li>`;
}

async function saveForm(form) {
  const msg = $('vMsg'), vid = form.dataset.vid;
  const tr = [...form.querySelectorAll('.trow')].map(r => ({titel: r.querySelector('[data-f=titel]').value.trim(), text: r.querySelector('[data-f=text]').value.trim(),
    projekt: r.querySelector('[data-f=projekt]')?.value || ''})).filter(t => t.titel);
  let dateien = [...$('vFiles').querySelectorAll('li')].map(li => ({id: li.dataset.did, ext: li.dataset.ext, name: li.dataset.name, kat: li.querySelector('[data-f=kat]').value}));
  const neu = [...$('vUpload').files], kat = $('vKat').value;
  const bad = neu.find(f => !EXT.includes(f.name.split('.').pop().toLowerCase()));
  if (bad) { msg.className = 'msg err'; msg.textContent = `Dateityp nicht erlaubt: ${bad.name}`; return; }
  if (dateien.length + neu.length > MAXF) { msg.className = 'msg err'; msg.textContent = `Höchstens ${MAXF} Dateien pro Versammlung.`; return; }
  const body = {id: vid === 'neu' ? undefined : vid, datum: $('vDatum').value, zeit: $('vZeit').value.trim(), status: $('vStatus').value,
    art: $('vArt').value, ort: $('vOrt').value.trim(), titel: $('vTitel').value.trim(), hinweis: $('vHinweis').value, protokoll: $('vProto').value, traktanden: tr, dateien};
  msg.className = 'msg'; msg.textContent = 'Wird gespeichert …';
  try {
    let v = await P.api('/api/admin/versammlungen', {method: 'POST', body});
    if (neu.length) {
      const used = new Set(dateien.map(d => d.id));
      for (const f of neu) {
        let n = 1; while (used.has('d' + n)) n++; const did = 'd' + n; used.add(did);
        const ext = f.name.split('.').pop().toLowerCase();
        msg.textContent = `${f.name} wird hochgeladen …`;
        const j = await P.api('/api/admin/upload-url', {method: 'POST', body: {name: `vers-${v.id}-${did}.${ext}`}});
        const r = await fetch(j.url, {method: 'PUT', headers: {'content-type': j.contentType}, body: f});
        if (!r.ok) throw {message: `Upload von ${f.name} fehlgeschlagen (${r.status})`};
        dateien.push({id: did, ext, name: f.name.replace(/\.[^.]+$/, ''), kat});
      }
      v = await P.api('/api/admin/versammlungen', {method: 'POST', body: {...body, id: v.id, dateien}});
    }
    V.edit = null; await load();
  } catch (e) { msg.className = 'msg err'; msg.textContent = e.message || 'Speichern nicht möglich.'; }
}

$('vVers').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.id === 'versNew') { V.edit = 'neu'; render(); return; }
  if (b.dataset.file) {
    const w = window.open('', '_blank');
    try { const j = await P.api(`/api/versammlung-datei?id=${encodeURIComponent(b.dataset.vid)}&d=${encodeURIComponent(b.dataset.file)}&inline=1`); w.location = j.url; }
    catch (err) { w?.close(); V.msg[b.dataset.vid] = err.message; render(); } return;
  }
  if (b.dataset.delmsg) {
    if (!b.dataset.ok) { b.dataset.ok = 1; b.textContent = 'Wirklich löschen?'; b.classList.add('warn'); return; }
    try { const v = await P.api(`/api/versammlungen/${b.dataset.vid}/nachrichten/${b.dataset.delmsg}`, {method: 'DELETE'}); replace(v); }
    catch (err) { V.msg[b.dataset.vid] = err.message; render(); } return;
  }
  const act = b.dataset.act, vid = b.dataset.vid; if (!act) return;
  if (act === 'addtr') { $('vTrakt').insertAdjacentHTML('beforeend', traktRow({})); return; }
  if (act === 'deltr') { b.closest('.trow').remove(); return; }
  if (act === 'up') { const r = b.closest('.trow'); r.previousElementSibling?.before(r); return; }
  if (act === 'delfile') { b.closest('li').remove(); return; }
  if (act === 'cancel') { V.edit = null; render(); return; }
  if (act === 'edit') { V.edit = vid; render(); return; }
  const v = V.data.versammlungen.find(x => x.id === vid);
  if (act === 'publish') {
    try { await P.api('/api/admin/versammlungen', {method: 'POST', body: {...v, status: 'geplant'}}); await load(); }
    catch (err) { V.msg[vid] = err.message; render(); } return;
  }
  if (act === 'delete') {
    $('vconf-' + vid).innerHTML = `<div class="confirm"><p>Versammlung vom ${esc(dmy(v.datum))} mit allen Dateien und ${v.nachrichten.length} Nachricht(en) löschen? Das lässt sich nicht rückgängig machen.</p><div class="tools"><button class="btn warn" data-act="delok" data-vid="${esc(vid)}">Löschen</button><button class="btn" data-act="noconf" data-vid="${esc(vid)}">Abbrechen</button></div></div>`; return;
  }
  if (act === 'copy') {
    const head = `Protokoll der Versammlung vom ${when(v)}${v.ort ? ', ' + v.ort : ''}\n\n`;
    try { await navigator.clipboard.writeText(head + v.protokoll); b.textContent = 'Kopiert ✓'; }
    catch { b.textContent = 'Kopieren nicht möglich'; }
    setTimeout(() => { b.textContent = 'Protokolltext für E-Mail kopieren'; }, 2500); return;
  }
  if (act === 'noconf') { $('vconf-' + vid).innerHTML = ''; return; }
  if (act === 'delok') {
    try { await P.api('/api/admin/versammlungen', {method: 'DELETE', body: {id: vid}}); await load(); }
    catch (err) { V.msg[vid] = err.message; render(); }
  }
});
function replace(v) { const i = V.data.versammlungen.findIndex(x => x.id === v.id); V.data.versammlungen[i] = v; render(); }
function keepDraft(e) {
  const f = e.target.closest('.msgform'); if (!f) return; const vid = f.dataset.vid;
  V.draft[vid] = {text: $('mt-' + vid).value, art: $('ma-' + vid).value, tr: $('mr-' + vid)?.value || ''};
}
$('vVers').addEventListener('input', keepDraft);
$('vVers').addEventListener('change', keepDraft);
$('vVers').addEventListener('submit', async e => {
  e.preventDefault();
  if (e.target.id === 'versForm') return saveForm(e.target);
  const f = e.target.closest('.msgform'); if (!f) return;
  const vid = f.dataset.vid, text = $('mt-' + vid).value.trim(); if (!text) return;
  const btn = f.querySelector('button[type=submit]'); btn.disabled = true;
  try {
    const tr = $('mr-' + vid)?.value;
    const v = await P.api(`/api/versammlungen/${vid}/nachrichten`, {method: 'POST', body: {text, art: $('ma-' + vid).value, traktandum: tr ? +tr : null}});
    delete V.draft[vid]; V.msg[vid] = 'Danke, Ihre Nachricht ist veröffentlicht.'; replace(v);
  } catch (err) { V.msg[vid] = err.message || 'Die Nachricht konnte nicht gesendet werden.'; V.draft[vid] = {text, art: $('ma-' + vid).value, tr: $('mr-' + vid)?.value}; render(); }
});
}
