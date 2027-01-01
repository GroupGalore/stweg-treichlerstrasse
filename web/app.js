/* Portal STWEG Treichlerstrasse 2 – Anmeldung per E-Mail-Code (Cognito), Daten über die eigene API. */
{
const CFG = window.APP_CONFIG || {};
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nf = new Intl.NumberFormat('de-CH', {minimumFractionDigits:2, maximumFractionDigits:2});
const chf = v => 'CHF ' + nf.format(+v || 0);
const pct = v => (100 * (+v || 0)).toLocaleString('de-CH', {minimumFractionDigits:1, maximumFractionDigits:1}) + ' %';
const dmy = s => { if (!s) return ''; const [y, m, d] = String(s).slice(0, 10).split('-'); return `${d}.${m}.${y}`; };
const surname = k => { const [a, b] = String(k || '').split(','); return b ? `${a} ${b.trim()[0]}.` : a; };
const store = { get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
                set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) {} } };

const S = { me: null, periods: {}, per: null, owner: null, view: null, mieter: {}, admin: null, busy: false, idToken: null, exp: 0 };
const cur = () => S.periods[S.per];
const ownerOf = id => cur()?.owners.find(o => o.id === id);
const isAdmin = () => S.me?.roles.includes('verwaltung');
const isOwner = () => S.me?.roles.includes('eigentuemer');

/* ---------------- Anmeldung (Cognito, passwortlos per E-Mail-Code) ---------------- */
async function cognito(target, body) {
  const r = await fetch(`https://cognito-idp.${CFG.region}.amazonaws.com/`, {
    method: 'POST', headers: {'content-type': 'application/x-amz-json-1.1', 'x-amz-target': 'AWSCognitoIdentityProviderService.' + target},
    body: JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw {code: (j.__type || '').split('#').pop(), message: j.message || ''};
  return j;
}
function setTokens(res) {
  S.idToken = res.IdToken;
  S.exp = Date.now() + (res.ExpiresIn || 3600) * 1000 - 60000;
  if (res.RefreshToken) store.set('stweg.rt', res.RefreshToken);
}
async function refresh() {
  const rt = store.get('stweg.rt');
  if (!rt) return false;
  try { const j = await cognito('InitiateAuth', {AuthFlow: 'REFRESH_TOKEN_AUTH', ClientId: CFG.clientId, AuthParameters: {REFRESH_TOKEN: rt}});
        setTokens(j.AuthenticationResult); return true; }
  catch (e) { store.set('stweg.rt', null); return false; }
}
let loginSession = null, loginEmail = '';
function loginMsg(t, err) { $('loginMsg').textContent = t; $('loginMsg').className = 'msg' + (err ? ' err' : ''); }
$('loginForm').addEventListener('submit', async ev => {
  ev.preventDefault(); if (S.busy) return; S.busy = true; $('loginBtn').disabled = true;
  try {
    if (!loginSession) {
      loginEmail = $('email').value.trim().toLowerCase();
      const j = await cognito('InitiateAuth', {AuthFlow: 'USER_AUTH', ClientId: CFG.clientId, AuthParameters: {USERNAME: loginEmail, PREFERRED_CHALLENGE: 'EMAIL_OTP'}});
      if (j.ChallengeName !== 'EMAIL_OTP') throw {code: 'challenge', message: j.ChallengeName};
      loginSession = j.Session;
      $('codeRow').hidden = false; $('restart').hidden = false; $('email').readOnly = true;
      $('loginBtn').textContent = 'Anmelden'; $('code').focus();
      loginMsg(`Falls für ${loginEmail} ein Zugang besteht, ist ein Code unterwegs. Bitte auch im Spam-Ordner nachsehen.`);
    } else {
      const j = await cognito('RespondToAuthChallenge', {ChallengeName: 'EMAIL_OTP', ClientId: CFG.clientId, Session: loginSession,
        ChallengeResponses: {USERNAME: loginEmail, EMAIL_OTP_CODE: $('code').value.trim()}});
      if (!j.AuthenticationResult) { loginSession = j.Session || loginSession; throw {code: 'CodeMismatchException'}; }
      setTokens(j.AuthenticationResult); loginSession = null; $('login').hidden = true; await start();
    }
  } catch (e) {
    const c = e.code;
    loginMsg(c === 'CodeMismatchException' ? 'Der Code stimmt nicht. Bitte nochmals eingeben.'
      : c === 'ExpiredCodeException' || c === 'NotAuthorizedException' ? 'Der Code ist abgelaufen. Bitte einen neuen anfordern.'
      : c === 'UserNotFoundException' ? 'Für diese Adresse besteht kein Zugang. Bitte bei der Verwaltung melden.'
      : c === 'TooManyRequestsException' || c === 'LimitExceededException' ? 'Zu viele Versuche. Bitte in einigen Minuten erneut versuchen.'
      : `Anmeldung nicht möglich. Bitte später erneut versuchen. (Technischer Hinweis: ${c || (e instanceof TypeError ? 'keine Verbindung zum Anmeldedienst' : e.message || 'unbekannt')})`, true);
    if (c === 'ExpiredCodeException' || c === 'NotAuthorizedException') resetLogin(false);
  }
  S.busy = false; $('loginBtn').disabled = false;
});
function resetLogin(clearMsg = true) {
  loginSession = null; $('codeRow').hidden = true; $('restart').hidden = true; $('email').readOnly = false; $('code').value = '';
  $('loginBtn').textContent = 'Code anfordern'; if (clearMsg) loginMsg('');
}
$('restart').addEventListener('click', () => resetLogin());
$('logout').addEventListener('click', async () => {
  const rt = store.get('stweg.rt');
  if (rt) cognito('RevokeToken', {ClientId: CFG.clientId, Token: rt}).catch(() => {});
  store.set('stweg.rt', null); location.hash = ''; location.reload();
});

async function api(path, opts = {}) {
  if (!S.idToken || Date.now() > S.exp) { if (!(await refresh())) { showLogin(); throw {status: 401}; } }
  const r = await fetch(CFG.apiUrl + path, {method: opts.method || 'GET', headers: {authorization: 'Bearer ' + S.idToken, 'content-type': 'application/json'},
    body: opts.body ? JSON.stringify(opts.body) : undefined});
  if (r.status === 401) { store.set('stweg.rt', null); showLogin(); throw {status: 401}; }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw {status: r.status, message: j.error || 'Fehler ' + r.status};
  return j;
}

/* ---------------- Navigation ---------------- */
const VIEWS = {abrechnung: 'vAbr', projekte: 'vProj', versammlungen: 'vVers', haus: 'vHaus', verwaltung: 'vAdm'};
function allowedViews() {
  const v = [];
  if (isAdmin() || isOwner()) v.push(['abrechnung', 'Abrechnungen'], ['projekte', 'Investitionen'], ['versammlungen', 'Versammlungen']);
  v.push(['haus', 'Haus-Infos']);
  if (isAdmin()) v.push(['verwaltung', 'Verwaltung']);
  return v;
}
function renderNav() {
  const v = allowedViews();
  $('nav').hidden = v.length < 2;
  $('nav').innerHTML = v.map(([k, t]) => `<button type="button" data-v="${k}" aria-pressed="${k === S.view}">${t}</button>`).join('');
}
function show(view) {
  const ok = allowedViews().map(x => x[0]);
  S.view = ok.includes(view) ? view : ok[0];
  if (location.hash.slice(1) !== S.view) history.replaceState(null, '', '#' + S.view);
  for (const [k, id] of Object.entries(VIEWS)) $(id).hidden = k !== S.view;
  const withPeriods = !['haus', 'projekte', 'versammlungen'].includes(S.view) && Object.keys(S.periods).length;
  $('lead').hidden = !withPeriods; $('tabs').hidden = !withPeriods;
  renderNav();
  if (S.view === 'projekte') { $('title').textContent = 'Investitionsentscheide'; $('sub').textContent = 'Projekte, Angebote und dein Kostenanteil – und deine Stimme dazu.'; window.renderProjekte?.(); }
  else if (S.view === 'versammlungen') { $('title').textContent = 'Versammlungen'; $('sub').textContent = 'Traktanden der nächsten Sitzung, Protokolle der letzten Jahre und eure Nachrichten dazu.'; window.renderVersammlungen?.(); }
  else if (S.view === 'haus') renderHaus();
  else if (cur()) renderAll();
  if (S.view === 'verwaltung') loadAdmin();
}
$('nav').addEventListener('click', e => { const b = e.target.closest('button'); if (b) show(b.dataset.v); });
window.addEventListener('hashchange', () => { if (S.me) show(location.hash.slice(1)); });

/* ---------------- Abrechnungen ---------------- */
function renderTabs() {
  const keys = Object.keys(S.periods).sort((a, b) => (S.periods[a].von < S.periods[b].von ? 1 : -1));
  $('tabs').innerHTML = keys.map(k => `<button type="button" data-p="${esc(k)}" aria-pressed="${k === S.per}">${esc(k)}${S.periods[k].status === 'vorläufig' ? ' · vorläufig' : S.periods[k].status === 'archiv' ? ' · Archiv' : ''}</button>`).join('');
}
$('tabs').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; S.per = b.dataset.p; if (!ownerOf(S.owner)) S.owner = isAdmin() ? '' : S.me.owner; renderAll(); if (S.view === 'verwaltung') { renderAdmin(); window.renderBuchhaltung?.(true); } });
function renderHead() {
  const p = cur(), t = p.totals, prov = p.status === 'vorläufig', arch = p.status === 'archiv';
  $('title').textContent = `${p.per}: ${chf(t.total)} ${prov ? 'werden voraussichtlich' : 'wurden'} nach Wertquote verteilt`;
  $('sub').innerHTML = `Periode ${esc(p.perText)} <span class="pill${prov ? ' prov' : ''}">${prov ? 'Vorläufig · Stand ' + esc(dmy(p.stand)) : arch ? 'Archiv · übernommen aus der damaligen Excel-Abrechnung' : 'Definitiv abgerechnet'}</span>`;
  $('bigLabel').textContent = prov ? `Hochrechnung, davon ${chf(t.totalErw)} noch erwartet` : 'Total der Periode';
  const rows = [['Ausgaben', t.ausg], ['+ Einlage Erneuerungsfonds', t.ef], ['− Aufwandsminderungen', -t.mind]];
  $('figs').innerHTML = rows.map(r => `<div class="fig-row"><span>${r[0]}</span><span>${chf(r[1])}</span></div>`).join('') +
    `<div class="fig-row tot"><span>Zu verteilen nach Wertquote</span><span>${chf(t.total)}</span></div>` +
    `<div class="fig-row sub"><span>Direkt einzelnen Wohnungen belastet</span><span>${chf(t.direkt)}</span></div>` +
    (arch && !t.infoIst ? '' : `<div class="fig-row sub"><span>${arch ? 'Heizkosten (separat abgerechnet, nicht verteilt)' : 'Fernwärme (via Techem, nicht verteilt)'}</span><span>${chf((t.infoIst || 0) + (t.infoErw || 0))}</span></div>`) +
    (p.bank ? `<div class="fig-row"><span>Betriebskonto per ${esc(dmy(p.bank.bkDatum))}</span><span>${chf(p.bank.bk)}</span></div>` +
    `<div class="fig-row"><span>Erneuerungsfonds per ${esc(dmy(p.bank.efDatum))}</span><span>${chf(p.bank.ef)}</span></div>` : '');
}
const houseSvg = $('house');
function drawHouse() {
  const p = cur(); if (!p || $('lead').hidden) return;
  const W = houseSvg.clientWidth, H = houseSvg.clientHeight; if (!W || !H) return;
  const narrow = W < 520, m = narrow ? 14 : 28, roofH = H * .21, ground = H - 34, bodyTop = m + roofH;
  const floors = [{k: '4', h: 1}, {k: '3', h: 1}, {k: '2', h: 1}, {k: 'EG', h: 1.7}], tot = floors.reduce((a, f) => a + f.h, 0);
  const fh = (ground - bodyTop) / tot, x0 = m - 3, x1 = W - m + 3, stairW = narrow ? 44 : 92, half = (x1 - x0 - stairW) / 2;
  let y = bodyTop, out = '';
  out += `<defs><filter id="h-rough" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency=".04" numOctaves="2" seed="5"/><feDisplacementMap in="SourceGraphic" scale="2.2"/></filter><filter id="h-line" filterUnits="userSpaceOnUse" x="0" y="0" width="${W}" height="${H}"><feTurbulence type="fractalNoise" baseFrequency=".04" numOctaves="2" seed="5"/><feDisplacementMap in="SourceGraphic" scale="2.2"/></filter><pattern id="h-tiles" x="${x0 + 5}" y="${m + 20}" width="20" height="24" patternUnits="userSpaceOnUse"><path d="M0 12H20M0 24H20M5 0V12M15 12V24" fill="none" stroke="var(--ink)" stroke-opacity=".2" stroke-width="1"/></pattern></defs>`;
  /* Vorderansicht: man schaut auf die vordere Dachfläche. Jede Hälfte gehört zur Atelier-Maisonette im 4. OG darunter */
  const eave = bodyTop + 2, flatY = m + 20, tipL = x0 + 5, tipR = x1 - 5, roofL = x0 + half + stairW - 5;
  /* Umriss einer Maisonette: Wohnung plus Dachhälfte darüber, als eine Fläche mit einem Rahmen */
  const maisonette = (i, ux, uy, uw, uh) => {
    const inner = i === 0 ? ux + uw : ux, dach = roofL, outer = i === 0 ? ux : ux + uw;
    if (i === 1) return `M${outer} ${uy + uh} L${outer} ${eave} L${tipR} ${eave} L${tipR} ${flatY} L${inner} ${flatY} L${inner} ${uy + uh} Z`;
    /* links: das Dachgeschoss reicht über den Treppenaufgang bis zur rechten Wohnung; Dachterrasse als Balken über das ganze Dach */
    return `M${outer} ${uy + uh} L${outer} ${eave} L${tipL} ${eave} L${tipL} ${m} L${tipR} ${m} L${tipR} ${flatY - 7} L${dach} ${flatY - 7} L${dach} ${eave} L${inner} ${eave} L${inner} ${uy + uh} Z`;
  };
  /* Dachfläche: Ziegel vom First bis zum Boden des 4. OG (innen nur Dachschrägen), pro Wohnung oben zwei Dachfenster und darunter, direkt über der Traufe, zwei Lukarnen mit Dreiecksgiebel */
  const skH = narrow ? 30 : 40, skY = flatY + 10, lukH = narrow ? 58 : 70;
  const roofFace = (i, ux, uw, yb) => { const a = i === 0 ? tipL : ux, b = i === 0 ? roofL : tipR;
    const ww = narrow ? 30 : 48, bh = lukH * .69, gh = lukH * .31, wy = yb - bh;
    const fenster = (i === 0 ? [ux + uw * .28, ux + uw - ww / 2 - 9] : [ux + ww / 2 + 9, ux + uw * .72]).map(c => { const l = c - ww / 2;
      return `<g filter="url(#h-line)" pointer-events="none" stroke="var(--ink)" stroke-linejoin="round"><rect x="${l}" y="${wy}" width="${ww}" height="${bh}" fill="var(--rule)" stroke-width="1.4"/>` +
        `<path d="M${l - 5} ${wy} L${c} ${wy - gh} L${l + ww + 5} ${wy} Z" fill="var(--rule)" stroke-width="1.6"/><path d="M${l + 5} ${wy - 4} L${c} ${wy - gh + 6} L${l + ww - 5} ${wy - 4} Z" fill="none" stroke-width=".8"/>` +
        `<rect x="${l + 6}" y="${wy + 6}" width="${ww - 12}" height="${bh - 10}" fill="color-mix(in srgb, #7fa9c4 45%, var(--card))" stroke-width="1"/><path d="M${c} ${wy + 6} V${yb - 4} M${l + 6} ${wy + 6 + (bh - 10) * .3} H${l + ww - 6}" fill="none" stroke-width="1"/></g>`; }).join('');
    const dachfenster = [.25, .75].map(t => { const fw = skH * .8, wx = a + (b - a) * t - fw / 2;
      return `<g filter="url(#h-line)" pointer-events="none" stroke="var(--ink)"><rect x="${wx}" y="${skY}" width="${fw}" height="${skH}" fill="var(--card)" stroke-width="1.5"/>` +
        `<rect x="${wx + 4}" y="${skY + 4}" width="${fw - 8}" height="${skH - 8}" fill="color-mix(in srgb, #7fa9c4 45%, var(--card))" stroke-width=".9"/></g>`; }).join('');
    return `<rect x="${a}" y="${flatY}" width="${b - a}" height="${eave - flatY}" fill="url(#h-tiles)" pointer-events="none"/>` +
      `<rect x="${i === 0 ? ux : x0 + half - 5}" y="${eave}" width="${i === 0 ? uw : ux + uw - (x0 + half - 5)}" height="${yb - eave}" fill="url(#h-tiles)" pointer-events="none"/>` +
      `<path d="${i === 0 ? `M${a} ${flatY} H${b}` : ''}" fill="none" stroke="var(--ink)" stroke-width="1.3" filter="url(#h-line)" pointer-events="none"/>` + dachfenster + fenster; };
  out += `<rect x="${tipL}" y="${flatY}" width="${tipR - tipL}" height="${eave - flatY}" fill="var(--rule)"/>`;
  out += `<rect x="${tipL}" y="${bodyTop}" width="${tipR - tipL}" height="${ground - bodyTop}" fill="var(--rule)"/>`;
  /* allgemeine Fläche (Hauseingang) hat eine eigene Farbe */
  const allgemein = 'color-mix(in srgb, #5b86a3 38%, var(--card))';
  /* Treppenhaus von vorne: je Geschoss links der Lauf zum Zwischenpodest, rechts der Lauf zum nächsten Geschoss */
  const sl = x0 + half, sm = sl + stairW / 2, sr = sl + stairW, top4 = bodyTop + fh, etagen = [[ground, fh * .85], [ground - fh * .85, fh * .85], [top4 + 2 * fh, fh], [top4 + fh, fh]];
  const lauf = (cx, yb, hh, w0, w1) => { const n = narrow ? 5 : 6; let d = '';
    for (let k = 0; k < n; k++) { const w = w0 + (w1 - w0) * k / n, v = w0 + (w1 - w0) * (k + 1) / n, y0 = yb - hh * k / n, y1 = yb - hh * (k + 1) / n;
      d += `M${cx - w / 2} ${y0} V${y1} M${cx + w / 2} ${y0} V${y1} M${cx - Math.max(w, v) / 2} ${y1} H${cx + Math.max(w, v) / 2} `; } return d; };
  const hw = stairW / 2, tr = etagen.map(([yb, eh]) => lauf(sl + hw / 2 + 1, yb, eh / 2, hw * .8, hw * .58) + `M${sl + 3} ${yb - eh / 2} H${sr - 3} ` + lauf(sm + hw / 2 - 1, yb - eh / 2, eh / 2, hw * .58, hw * .8) + `M${sl} ${yb - eh} H${sr} `).join('');
  out += `<g pointer-events="none"><title>Treppenhaus</title><rect x="${sl}" y="${eave}" width="${stairW}" height="${ground - eave}" fill="color-mix(in srgb, var(--rule) 30%, var(--card))"/>` +
    `<path d="${tr}" fill="none" stroke="var(--ink)" stroke-width="${narrow ? .8 : 1.1}"/></g>`;
  floors.forEach(f => { const h = fh * f.h; ['L', 'R'].forEach((side, i) => {
    const u = p.einheiten.find(e => (f.k === 'EG' ? e.kurz.startsWith('EG') : e.kurz.startsWith(f.k + '.')) && e.kurz.trim().endsWith(side));
    const ux = x0 + i * (half + stairW) + 5, uy = y + 5, uw = half - 10, uh = h - 10;
    if (!u) { out += f.k === '4' ? `<path d="${maisonette(i, ux, uy, uw, uh)}" fill="var(--blue3)"/>` : `<rect x="${ux}" y="${uy}" width="${uw}" height="${uh}" fill="var(--blue3)"/>`; return; }
    const o = ownerOf(u.owner), on = u.owner === S.owner, share = p.totals.total * u.wq;
    const col = `var(--c${((u.nr - 1) % 8) + 1})`;
    const fill = on ? col : `color-mix(in srgb, ${col} 30%, var(--card))`, ink = on ? '#fff' : 'var(--ink)', stroke = on ? col : `color-mix(in srgb, ${col} 30%, var(--card))`;
    /* Wohnungsteil auf der Strassenseite, der vor dem Treppenhaus liegt: schraffiert */
    /* im 4. OG reicht die rechte Wohnung über das ganze Treppenhaus bis an die Mauer der linken */
    const grenze = f.k === '4' ? sl - 5 : sm, vx = i === 0 ? ux + uw : grenze, vw = (i === 0 ? grenze : ux) - vx, vy = f.k === '4' ? eave : uy, vh = uy + uh - vy;
    const vor = vw <= 0 ? '' : `<pattern id="h-vor${u.nr}" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(${i === 0 ? 45 : -45})"><rect width="7" height="7" fill="${col}" fill-opacity="${on ? .3 : .12}"/><path d="M0 0V7" stroke="${col}" stroke-width="${on ? 5 : 3}" stroke-opacity="${on ? .9 : .6}"/></pattern>` +
      `<rect x="${vx}" y="${vy}" width="${vw}" height="${vh}" fill="url(#h-vor${u.nr})" stroke="var(--ink)" stroke-width="${on ? 1.8 : .9}" filter="url(#h-rough)"/>`;
    /* EG rechts: nur ein Raum gehört zur Wohnung, rechts davon liegt der Hauseingang zum Innenhof */
    const egOben = ground - fh * .85, ex = ux + uw * .5;
    const form = f.k === 'EG' && i === 1 ? `M${ux} ${uy} H${ux + uw} V${egOben - 3} H${ex} V${uy + uh} H${ux} Z` : `M${ux} ${uy} H${ux + uw} V${uy + uh} H${ux} Z`;
    const nm = narrow ? surname(o?.kurz) : (o?.kurz || '');
    const sn = String(o?.kurz || '').split(',')[0].trim(), mi = (u.mieter || '').trim();
    const bew = !mi ? '' : (sn && mi.includes(sn) ? 'selbst bewohnt' : (narrow ? mi : `Mieter/in: ${mi}`));
    const click = ' class="unit" tabindex="0" role="button"';
    const lines = [[`${u.kurz} · ${pct(u.wq)}`, 12, 400], [nm, narrow ? 13 : 15, 700]];
    if (bew) lines.push([bew, narrow ? 11.5 : 13, 400, true]);
    lines.push([chf(share), narrow ? 12.5 : 14, 600]);
    const lh = narrow ? 16 : 19, cx = ux + uw / 2, top = (f.k === '4' ? (skY + skH + uy + uh - lukH) / 2 : f.k === 'EG' ? (uy + egOben) / 2 : uy + uh / 2) - (lines.length - 1) * lh / 2 + 4;
    out += `<g data-o="${esc(u.owner)}"${click} aria-label="${esc(u.lang)}, ${esc(o?.kurz)}${mi ? ', ' + esc(bew) : ''}">${vor}${f.k === '4'
        ? `<path d="${maisonette(i, ux, uy, uw, uh)}" fill="${fill}" filter="url(#h-rough)"/><path d="${maisonette(i, ux, uy, uw, uh)}" fill="none" stroke="var(--ink)" stroke-width="${on ? 2.6 : 1.3}" stroke-linejoin="round" filter="url(#h-rough)"/>${roofFace(i, ux, uw, uy + uh)}`
        : `<path d="${form}" fill="${fill}" filter="url(#h-rough)"/><path d="${form}" fill="none" stroke="var(--ink)" stroke-width="${on ? 2.6 : 1.3}" filter="url(#h-rough)"/>`}` +
      lines.map(([t, fs, fw, it], i) => `<text x="${cx}" y="${top + i * lh}" text-anchor="middle" font-size="${fs}" font-weight="${fw}"${it ? ' font-style="italic"' : ''} fill="${ink}" style="stroke:${stroke}">${esc(t)}</text>`).join('') + `</g>`;
  }); y += h; });
  /* Hauseingang mit Innenhof: graue Glastür mit Oberlicht */
  const ea = x0 + half + stairW + 5 + (half - 10) * .5 + 6, eb = tipR, et = ground - fh * .85 + 4, ec = (ea + eb) / 2;
  const dw = (eb - ea) * .8, dh = (ground - et) * .7, dl = ec - dw / 2, dr = ec + dw / 2, dt = ground - dh, ol = dt + dh * .24, g3 = dw / 3, gp = narrow ? 2.5 : 4;
  const glas = 'color-mix(in srgb, #8fb3b5 45%, var(--card))';
  out += `<g stroke="var(--ink)" stroke-linejoin="round" filter="url(#h-line)"><title>Hauseingang mit Innenhof</title><rect x="${ea}" y="${et}" width="${eb - ea}" height="${ground - et}" fill="${allgemein}" stroke-width="1.3"/>` +
    `<rect x="${dl}" y="${dt}" width="${dw}" height="${dh}" fill="#b9bdbf" stroke-width="1.3"/>` +
    `<path d="M${dl + gp} ${dt + gp} H${dr - g3 - gp / 2} V${ol - gp / 2} H${dl + gp} Z M${dr - g3 + gp / 2} ${dt + gp} H${dr - gp} V${ol - gp / 2} H${dr - g3 + gp / 2} Z" fill="${glas}" stroke-width=".8"/>` +
    [0, 1, 2].map(k => { const l = dl + g3 * k + gp, q = dl + g3 * (k + 1) - gp, hoch = ol + gp, tief = ol + gp + dh * .1, yl = k === 0 ? tief : hoch, yr = k === 2 ? tief : hoch;
      return `<path d="M${l} ${ground - dh * .12} V${yl} Q${(l + q) / 2} ${hoch - (k === 1 ? gp / 2 : 0)} ${q} ${yr} V${ground - dh * .12} Z" fill="${glas}" stroke-width=".8"/>`; }).join('') +
    `<path d="M${dl + g3} ${ol} V${ground} M${dl + 2 * g3} ${ol} V${ground} M${dl} ${ol} H${dr}" fill="none" stroke-width=".8"/></g>` +
    `<text x="${ec}" y="${(et + dt) / 2 + 4}" text-anchor="middle" font-size="${narrow ? 10.5 : 12}" font-weight="600" fill="var(--ink)" style="stroke:${allgemein}" pointer-events="none">Allgemein</text>`;
  /* Traufe am Boden des 4. OG */
  out += `<rect x="${tipL}" y="${top4 - 4}" width="${tipR - tipL}" height="8" fill="var(--rule)" stroke="var(--ink)" stroke-width="1.3" filter="url(#h-rough)" pointer-events="none"/>`;
  /* Balkone an der Fassade: verbinden im 1., 2. und 3. OG die linke und die rechte Wohnung, gemeinsam genutzt */
  const bw = stairW + (narrow ? 6 : 52), bh = narrow ? 17 : 24, bl = sm - bw / 2, br = sm + bw / 2, nb = narrow ? 9 : 20;
  [ground - fh * .85, top4 + 2 * fh, top4 + fh].forEach(by => { const o = by - bh; let d = `M${bl} ${by} V${o} H${br} V${by}`;
    for (let k = 1; k < nb; k++) d += ` M${bl + bw * k / nb} ${o} V${by}`;
    out += `<g pointer-events="none"><title>Balkon, von beiden Wohnungen genutzt</title><rect x="${bl}" y="${o}" width="${bw}" height="${bh}" fill="var(--card)" fill-opacity=".55"/>` +
      `<path d="${d}" fill="none" stroke="var(--ink)" stroke-width="1"/><path d="M${bl} ${o} H${br}" stroke="var(--ink)" stroke-width="2"/>` +
      `<rect x="${bl - 4}" y="${by}" width="${bw + 8}" height="${narrow ? 5 : 7}" fill="var(--rule)" stroke="var(--ink)" stroke-width="1.2" filter="url(#h-rough)"/></g>`; });
  out += `<rect x="0" y="${ground}" width="${W}" height="${H - ground}" fill="var(--blue3)"/><line x1="0" x2="${W}" y1="${ground}" y2="${ground}" stroke="var(--ink)" stroke-width="2"/>`;
  out += `<text x="${x0}" y="${H - 12}" font-size="13" fill="var(--mute)">${narrow ? 'Anteil je Wohnung' : `Anteil je Wohnung an ${esc(chf(p.totals.total))}`}</text>`;
  houseSvg.innerHTML = out;
}
new ResizeObserver(drawHouse).observe($('houseBox'));
houseSvg.addEventListener('click', e => { if (e.detail > 1) return; const g = e.target.closest('.unit'); if (g) pickOwner(g.dataset.o); });
houseSvg.addEventListener('dblclick', e => { e.preventDefault(); pickOwner(isAdmin() ? '' : S.me.owner); });
houseSvg.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { const g = e.target.closest('.unit'); if (g) { e.preventDefault(); pickOwner(g.dataset.o); } } });

function renderLetter() {
  const p = cur(), o = ownerOf(S.owner);
  if (!o) {
    $('letter').innerHTML = isAdmin() ? '<p class="empty">Wohnung im Hausbild anklicken oder Eigentümer wählen, um die Abrechnung zu sehen.</p>' : '<p class="empty">Für deinen Zugang ist keine Abrechnung hinterlegt.</p>';
    $('akonto').innerHTML = ''; $('stmtTitle').textContent = isAdmin() ? 'Abrechnung je Eigentümer' : 'Deine Abrechnung'; $('pdfBtn').hidden = true; $('pdfNote').textContent = ''; return; }
  const prov = p.status === 'vorläufig', rund = +(o.betrag - o.total).toFixed(2), L = o.lines;
  let rows = `<tr class="hd"><td>Wohneinheit</td><td class="num">Wertquote</td><td class="num">Anteil</td></tr>`;
  rows += L.units.map(u => `<tr><td>${esc(u.lang)}</td><td class="num">${pct(u.wq)}</td><td class="num">${chf(u.anteil)}</td></tr>`).join('');
  rows += L.direkt.map(d => `<tr><td colspan="2">${esc(d.besch)}</td><td class="num">${chf(d.betrag)}</td></tr>`).join('');
  rows += L.akonto.map(a => `<tr><td colspan="2">${a.text ? esc(a.text) : `./. Akonto Hauswartung ${esc(a.kurz)} (${esc(a.monate)} × ${chf(a.mt)}, vom ${esc(p.akVorDatum)})`}</td><td class="num">${chf(a.betrag)}</td></tr>`).join('');
  rows += `<tr class="sum"><td colspan="2">Total</td><td class="num">${chf(o.total)}</td></tr>`;
  if (Math.abs(rund) >= .005) rows += `<tr><td colspan="2">Rundung</td><td class="num">${chf(rund)}</td></tr>`;
  const bez = prov ? null : o.bezahlt, offen = +(o.betrag - (bez?.betrag || 0)).toFixed(2);
  if (bez) rows += `<tr><td colspan="2">Bereits bezahlt (${esc(dmy(bez.datum))})</td><td class="num">${chf(-bez.betrag)}</td></tr>`;
  rows += `<tr class="pay"><td colspan="2">${offen < 0 ? 'Guthaben' : prov ? 'Hochrechnung' : p.status === 'archiv' ? 'In Rechnung gestellt' : 'Zu bezahlen'}</td><td class="num">${chf(Math.abs(offen))}</td></tr>`;
  $('letter').innerHTML = `<div class="addr">${esc(o.adr1)}<br>${esc(o.strasse)}<br>${esc(o.ort)}</div>` +
    `<h3>${prov ? 'Provisorische Berechnung, keine Rechnung' : 'Rechnung'}: Ausgaben und Erneuerungsfonds ${esc(p.per)}</h3>` +
    `<p class="note" style="margin:4px 0 14px">Periode ${esc(p.perText)} · ${esc(p.liegenschaft)}</p><table>${rows}</table>` +
    (o.efVoraus ? `<p class="note" style="margin-top:12px">Vorauszahlung Erneuerungsfonds: ${chf(o.efVoraus.betrag)}, eingegangen am ${esc(dmy(o.efVoraus.datum))}. Sie wird ${+p.bis.slice(0, 4) + 1} mit den Einlagen verrechnet und ist im obigen Betrag nicht enthalten.</p>` : '') +
    (o.hinweis && isAdmin() ? `<p class="note" style="margin-top:12px"><b>Hinweis (nur für die Verwaltung sichtbar):</b> ${esc(o.hinweis)}</p>` : '') +
    `<div class="foot">${p.status === 'archiv' ? `Rechnung vom ${esc(dmy(p.reDatum))}` : `${esc(p.iban)}, ${esc(p.bankName)} · Zahlungszweck: Ausgaben/EF ${esc(p.per)} ${esc(o.kurz)}`}${o.stabz != null ? `<br>Davon steuerlich abzugsfähig (gemäss Auskunft Treuhänder): ${chf(o.stabz)}` : ''}</div>`;
  $('akonto').innerHTML = o.akontoNeu.length ? `<h3>Akontozahlungen ${esc(p.akNeuText)}</h3><div class="scroll"><table class="data"><thead><tr><th>Wohnung</th><th class="num">Hauswartung</th><th class="num">Heizung</th><th class="num">Total</th></tr></thead><tbody>` +
    o.akontoNeu.map(a => `<tr><td>${esc(a.kurz)}</td><td class="num">${esc(a.monate)} × ${chf(a.hw)}</td><td class="num">${a.hz ? `${esc(a.monate)} × ${chf(a.hz)}` : 'via Techem'}</td><td class="num">${chf(a.total)}</td></tr>` +
      (a.ausgl ? `<tr><td colspan="3">${esc(a.ausglTxt || 'Ausgleich')}</td><td class="num">${chf(a.ausgl)}</td></tr>` : '')).join('') + `</tbody></table></div>` : '';
  const mine = !isAdmin() && o.id === S.me.owner;
  $('stmtTitle').textContent = mine ? 'Deine Abrechnung' : `Abrechnung ${o.kurz}`;
  const hasPdf = (p.pdfs || []).includes(o.id);
  $('pdfBtn').hidden = !hasPdf; $('pdfNote').textContent = !hasPdf && !isAdmin() && !mine ? 'Das PDF steht nur der jeweiligen Eigentümerin bzw. dem Eigentümer zur Verfügung.' : hasPdf ? (p.status === 'archiv' ? 'Original-Rechnung und Akonto-Rechnungen von damals.' : `Seite 1: ${p.status === 'vorläufig' ? 'provisorische Berechnung' : 'Rechnung'} laufende Kosten. Danach je Wohnung die Akonto-Rechnung ${p.akNeuText || ''}.`) : 'PDF folgt mit der definitiven Abrechnung.';
}
$('pdfBtn').addEventListener('click', async () => {
  try { const j = await api(`/api/pdf?per=${encodeURIComponent(S.per)}&owner=${encodeURIComponent(S.owner)}`); location.href = j.url; }
  catch (e) { $('pdfNote').textContent = e.message || 'PDF nicht verfügbar.'; }
});
function renderOwners() {
  const p = cur();
  $('ownerPick').hidden = false;
  $('houseHint').textContent = isAdmin() ? 'Wohnung anklicken, um deren Abrechnung zu sehen. Doppelklick hebt die Auswahl auf.' : 'Wohnung anklicken, um deren Abrechnung zu sehen. Doppelklick: zurück zur eigenen Abrechnung.';
  $('ownerSel').innerHTML = (isAdmin() ? '<option value="">– bitte wählen –</option>' : '') + p.owners.map(o => `<option value="${esc(o.id)}"${o.id === S.owner ? ' selected' : ''}>${esc(o.kurz)}</option>`).join('');
}
function renderCats() {
  const p = cur(), ks = p.kategorien.filter(k => k.total || k.vgl), max = Math.max(1, ...ks.map(k => Math.max(k.total || 0, k.vgl || 0)));
  $('catTitle').textContent = p.vgl ? `Ausgaben nach Kategorie, verglichen mit ${p.vgl}` : 'Ausgaben nach Kategorie';
  $('lgVgl').hidden = !p.vgl; $('lgVglT').textContent = p.vgl || ''; $('lgCurT').textContent = (p.per || '') + ' bezahlt';
  $('cats').innerHTML = ks.map(k => { const ist = (k.total || 0) - (k.erw || 0);
    const typ = k.typ === 'Ausgabe' ? '' : ` (${k.typ === 'Minderung' ? 'Abzug' : k.typ === 'Info' ? 'nur Info' : k.typ === 'Erneuerungsfonds' ? 'aus Erneuerungsfonds, nicht im Total' : 'direkt'})`;
    const v = p.vgl && k.vgl != null, kr = {};
    p.buchungen.filter(b => b.kat === k.nr).forEach(b => { const n = (b.kred || '–').trim(); kr[n] = (kr[n] || 0) + (+b.betrag || 0); });
    const ke = Object.entries(kr).sort((x, y) => y[1] - x[1]);
    const doppelt = ke.length === 1 && k.name.toLowerCase().includes(ke[0][0].split(/[ ,(]/)[0].toLowerCase());
    const krs = doppelt ? '' : ke.map(([n, b]) => `${esc(n)} ${chf(b)}`).join(' · ');
    return `<div class="cat"><span>${esc(k.name)}${esc(typ)}${krs ? `<small class="kred">${krs}</small>` : ''}</span><div class="track${v ? ' two' : ''}" aria-hidden="true"><i style="width:${100 * ist / max}%"></i>${k.erw ? `<i class="erw" style="left:${100 * ist / max}%;width:${100 * k.erw / max}%"></i>` : ''}${v ? `<s style="width:${100 * k.vgl / max}%"></s>` : ''}</div><span class="num">${chf(k.total)}${v ? `<small>${esc(p.vgl)}: ${chf(k.vgl)}</small>` : ''}</span></div>`; }).join('');
}
function renderDist() {
  const p = cur(), f = k => p.owners.reduce((a, o) => a + (+o[k] || 0), 0);
  $('dist').innerHTML = `<thead><tr><th>Eigentümer</th><th class="num">Wertquote</th><th class="num">Anteil</th><th class="num">Direkt</th><th class="num">./. Akonto</th><th class="num">${p.status === 'vorläufig' ? 'Hochrechnung' : 'Betrag'}</th></tr></thead><tbody>` +
    p.owners.map(o => `<tr class="${o.id === S.owner ? 'sel' : ''}"><td>${esc(o.kurz)}</td><td class="num">${pct(o.wq)}</td><td class="num">${chf(o.anteil)}</td><td class="num">${chf(o.direkt)}</td><td class="num">${chf(-o.akontoGut)}</td><td class="num"><b>${chf(o.betrag)}</b></td></tr>`).join('') +
    `</tbody><tfoot><tr><td>Total</td><td class="num">${pct(f('wq'))}</td><td class="num">${chf(f('anteil'))}</td><td class="num">${chf(f('direkt'))}</td><td class="num">${chf(-f('akontoGut'))}</td><td class="num">${chf(f('betrag'))}</td></tr></tfoot>`;
  $('distNote').textContent = p.totals.stabz != null ? `Davon steuerlich abzugsfähig gesamt ${chf(p.totals.stabz)} (Wasser und Finanzkosten ausgenommen).` : p.status === 'archiv' ? 'Beträge wie damals in Rechnung gestellt.' : '';
  $('bookSum').textContent = `Alle Belege der Periode (${p.buchungen.length})`;
  $('book').innerHTML = `<thead><tr><th>Datum</th><th>Kreditor</th><th>Beschreibung</th><th class="num">Betrag</th><th>Status</th></tr></thead><tbody>` +
    p.buchungen.map((b, i) => [b, i]).sort((x, y) => (y[0].datum || '').localeCompare(x[0].datum || '') || x[1] - y[1]).map(([b]) => `<tr><td>${esc(dmy(b.datum))}</td><td>${esc(b.kred)}</td><td>${esc(b.besch)}${b.typ === 'Minderung' ? ' (Abzug)' : b.typ === 'Info' ? ' (nur Info)' : b.typ === 'Direkt' ? ' (direkt)' : b.typ === 'Erneuerungsfonds' ? ' (aus Erneuerungsfonds)' : ''}</td><td class="num">${chf(b.betrag)}</td><td>${b.status === 'Erwartet' ? `<span class="state open">${p.status === 'definitiv' ? 'noch nicht bezahlt' : 'erwartet'}</span>` : 'bezahlt'}</td></tr>`).join('') + '</tbody>';
  $('foot').textContent = `Abrechnung STWEG Treichlerstrasse 2, Periode ${p.per}, nachgeführt am ${dmy(p.updated)} durch die Verwaltung.`;
}
function pickOwner(id) { if (!isAdmin() && !id) id = S.me.owner; if (id && !ownerOf(id)) return; S.owner = id || ''; renderOwners(); renderLetter(); renderDist(); drawHouse(); }
$('ownerSel').addEventListener('change', e => pickOwner(e.target.value));
function renderAll() { if (!cur()) return; renderTabs(); renderHead(); renderOwners(); renderLetter(); renderCats(); renderDist(); requestAnimationFrame(drawHouse); }

/* ---------------- Haus-Infos ---------------- */
function renderHaus() {
  const m = S.mieter || {}, k = m.kontakt || {};
  $('title').textContent = 'Treichlerstrasse 2: Infos für alle im Haus';
  $('sub').textContent = m.updated ? `Zuletzt aktualisiert am ${dmy(m.updated)}` : '';
  const news = (m.mitteilungen || []).slice().sort((a, b) => (a.datum < b.datum ? 1 : -1));
  $('news').innerHTML = news.length ? news.map(n => `<article class="news"><span class="note">${esc(dmy(n.datum))}</span><h3>${esc(n.titel)}</h3><p>${esc(n.text)}</p></article>`).join('') : '<p class="empty">Zurzeit keine Mitteilungen.</p>';
  $('kontakt').innerHTML = `<h3>Kontakt Verwaltung</h3><p>${esc(k.name || '')}${k.tel ? `<br>Telefon ${esc(k.tel)}` : ''}${k.email ? `<br>${esc(k.email)}` : ''}</p>${k.hinweis ? `<p class="note">${esc(k.hinweis)}</p>` : ''}`;
  $('infos').innerHTML = (m.infos || []).map(i => `<div class="info"><h3>${esc(i.titel)}</h3><p>${esc(i.text)}</p></div>`).join('');
  const w = m.waerme || [], max = Math.max(1, ...w.map(x => +x.kwh || 0));
  $('heat').innerHTML = w.length ? w.map(x => `<div class="cat"><span>${esc(x.q)}</span><div class="track" aria-hidden="true"><i style="width:${100 * (+x.kwh || 0) / max}%"></i></div><span class="num">${nf.format(+x.kwh || 0).replace('.00', '')} kWh</span></div>`).join('') : '<p class="empty">Noch keine Werte.</p>';
  $('foot').textContent = 'Portal der STWEG Treichlerstrasse 2';
}

/* ---------------- Verwaltung ---------------- */
async function loadAdmin() {
  $('sendMsg').textContent = 'Wird geladen …';
  try { S.admin = await api('/api/admin/state'); $('sendMsg').textContent = ''; renderAdmin(); window.renderBuchhaltung?.(); renderUsers(); renderNewsAdm(); }
  catch (e) { if (e.status !== 401) say(e.message || 'Laden nicht möglich.', true); }
}
function say(t, err) { $('sendMsg').textContent = t; $('sendMsg').className = 'msg' + (err ? ' err' : ''); }
function lastSent(id) { const l = (S.admin?.sendlog || []).filter(x => x.owner === id && x.per === S.per).sort((a, b) => (a.at < b.at ? 1 : -1))[0]; return l ? l.at : null; }
function renderAdmin() {
  if (!S.admin || !cur()) return;
  const p = cur(), pay = S.admin.payments[S.per] || {rg: {}}, C = S.admin.contacts, arch = p.status === 'archiv';
  $('admPer').textContent = `Periode ${p.per}${p.status === 'vorläufig' ? ' (vorläufig: Mails gehen als provisorische Berechnung raus)' : arch ? ' (Archiv: kein Versand, Adressen gelten für alle Perioden)' : ''}`;
  $('allBtn').hidden = arch; $('testBtn').hidden = arch;
  $('allBtn').textContent = `Alle senden (${p.owners.filter(o => C[o.id]?.email).length})`;
  $('adm').innerHTML = `<thead><tr><th>Eigentümer</th><th>E-Mail</th><th>Anrede im Mail</th><th class="num">Betrag</th><th>Zahlung</th><th>Versand</th><th></th></tr></thead><tbody>` +
    p.owners.map(o => { const c = C[o.id] || {}, r = pay.rg?.[o.id], diff = r ? o.betrag - r.betrag : null, ls = lastSent(o.id);
      const st = p.status !== 'definitiv' ? (r ? `<span class="state ok">${esc(chf(r.betrag))} am ${esc(dmy(r.datum))}</span>` : '<span class="note">–</span>') : !r ? '<span class="state open">offen</span>' : Math.abs(diff) <= .5 ? `<span class="state ok">bezahlt ${esc(dmy(r.datum))}</span>` : `<span class="state bad">${diff > 0 ? 'Teilzahlung' : 'Überzahlung'} ${esc(chf(r.betrag))}</span>`;
      return `<tr><td>${esc(o.kurz)}${(p.pdfs || []).includes(o.id) ? '<br><span class="note">mit PDF</span>' : ''}</td><td><input type="email" multiple id="em-${esc(o.id)}" value="${esc(c.email || '')}" placeholder="name@beispiel.ch, zweite@…" autocomplete="off"></td>` +
        `<td><input type="text" id="an-${esc(o.id)}" value="${esc(c.anrede || '')}" placeholder="Guten Tag ${esc(o.adr1)}"></td><td class="num">${chf(o.betrag)}</td><td>${st}</td>` +
        `<td>${ls ? `<span class="state ok">gesendet ${esc(dmy(ls))}</span>` : '<span class="note">noch nicht</span>'}</td>` +
        `<td><div class="tools"><button class="btn" data-save="${esc(o.id)}">Speichern</button>${arch ? '' : `<button class="btn" data-prev="${esc(o.id)}">Vorschau</button><button class="btn primary" data-send="${esc(o.id)}"${c.email ? '' : ' disabled'}>Senden</button>`}</div></td></tr>`; }).join('') + '</tbody>';
  const lp = S.periods[Object.keys(S.periods).sort((a, b) => (S.periods[a].von > S.periods[b].von ? 1 : -1)).pop()] || p;
  const owners = lp.owners.map(o => `<option value="${esc(o.id)}">${esc(o.kurz)}</option>`).join('');
  if ($('uOwner').innerHTML !== owners) $('uOwner').innerHTML = owners;
  $('uUnit').innerHTML = lp.einheiten.map(u => `<option value="${esc(u.nr)}">${esc(u.kurz)} (${esc(u.mieter || '')})</option>`).join('');
}
function askConfirm(box, text, go) {
  $(box).innerHTML = `<div class="confirm"><p style="margin-top:0">${esc(text)}</p><div class="tools"><button class="btn warn" data-yes>Ja</button><button class="btn" data-no>Abbrechen</button></div></div>`;
  $(box).querySelector('[data-no]').onclick = () => $(box).innerHTML = '';
  $(box).querySelector('[data-yes]').onclick = () => { $(box).innerHTML = ''; go(); };
}
async function send(owners, test) {
  S.busy = true; say(test ? 'Testmail wird gesendet …' : `${owners.length} E-Mail(s) werden gesendet …`);
  try {
    const j = await api('/api/admin/send', {method: 'POST', body: {per: S.per, owners, test, withAkonto: $('withAk').checked}});
    const bad = j.results.filter(r => !r.ok);
    say(bad.length ? `${j.results.length - bad.length} gesendet, ${bad.length} nicht: ` + bad.map(r => `${ownerOf(r.owner)?.kurz} (${r.error})`).join('; ') : test ? `Testmail an ${j.results[0]?.to} gesendet.` : `${j.results.length} E-Mail(s) gesendet.`, !!bad.length);
    if (!test) await loadAdmin();
  } catch (e) { say(e.message || 'Versand nicht möglich.', true); }
  S.busy = false;
}
$('vAdm').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b || S.busy) return;
  const p = cur();
  if (b.dataset.save) { const id = b.dataset.save; S.busy = true;
    try { const j = await api('/api/admin/contacts/' + id, {method: 'PUT', body: {email: $('em-' + id).value.trim(), anrede: $('an-' + id).value.trim()}});
          S.admin.contacts = j.contacts; say(`Gespeichert: ${ownerOf(id).kurz}.`); renderAdmin(); }
    catch (err) { say(err.message, true); } S.busy = false; return; }
  if (b.dataset.prev) { try { const j = await api('/api/admin/preview', {method: 'POST', body: {per: S.per, owner: b.dataset.prev, withAkonto: $('withAk').checked}});
      $('preview').innerHTML = `<div class="preview"><p><b>An:</b> ${esc(j.to || '(keine Adresse)')}<br><b>Betreff:</b> ${esc(j.subject)}<br><b>Beilage:</b> ${j.pdf ? 'PDF der Abrechnung' : 'keine (noch kein PDF hochgeladen)'}</p>${j.html}</div>`;
      $('preview').scrollIntoView({behavior: 'smooth', block: 'start'}); } catch (err) { say(err.message, true); } return; }
  if (b.dataset.send) { const o = ownerOf(b.dataset.send);
    askConfirm('confirm', `${p.status === 'vorläufig' ? 'Provisorische Berechnung' : 'Abrechnung'} ${p.per} an ${o.kurz} (${S.admin.contacts[o.id]?.email}) senden?`, () => send([o.id], false)); return; }
  if (b.id === 'testBtn') { send([S.owner || p.owners[0].id], true); return; }
  if (b.id === 'allBtn') { const list = p.owners.filter(o => S.admin.contacts[o.id]?.email).map(o => o.id);
    if (!list.length) { say('Noch keine E-Mail-Adressen erfasst.', true); return; }
    askConfirm('confirm', `${list.length} E-Mails (${p.status === 'vorläufig' ? 'provisorische Berechnung' : 'Abrechnung'} ${p.per}) senden?${p.owners.length - list.length ? ` ${p.owners.length - list.length} ohne Adresse werden übersprungen.` : ''}`, () => send(list, false)); return; }
  if (b.dataset.del) { const em = b.dataset.del;
    askConfirm('userConfirm', `Zugang ${em} löschen? Die Person kann sich danach nicht mehr anmelden.`, async () => {
      try { S.admin.users = (await api('/api/admin/users', {method: 'DELETE', body: {email: em}})).users; renderUsers(); } catch (err) { $('userMsg').textContent = err.message; } }); return; }
  if (b.dataset.unnews != null) { const m = S.mieter; const list = (m.mitteilungen || []).slice().sort((a, c) => (a.datum < c.datum ? 1 : -1)); list.splice(+b.dataset.unnews, 1);
    await saveHouse({mitteilungen: list}); return; }
  if (b.id === 'uploadBtn') upload();
});
const ROLE = {verwaltung: 'Verwaltung', eigentuemer: 'Eigentümer/in', mieter: 'Mieter/in'};
function renderUsers() {
  const us = S.admin?.users || [], p = cur();
  $('usersTitle').textContent = `Bestehende Zugänge (${us.length})`;
  const who = u => u.role === 'eigentuemer' ? (p?.owners.find(o => o.id === u.owner)?.kurz || u.owner) : u.role === 'mieter' ? (p?.einheiten.find(x => String(x.nr) === String(u.unit))?.kurz || '') : '';
  const ts = iso => { const d = new Date(iso); return `${dmy(iso.slice(0, 10))} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
  const seen = us.filter(u => u.letzte).length;
  $('usersTitle').textContent = `Bestehende Zugänge (${us.length}, davon ${seen} schon im Portal)`;
  $('users').innerHTML = `<thead><tr><th>E-Mail</th><th>Rolle</th><th>Zuordnung</th><th>Zuletzt im Portal</th><th></th></tr></thead><tbody>` +
    us.map(u => `<tr><td>${esc(u.email)}</td><td>${esc(ROLE[u.role] || '–')}</td><td>${esc(who(u))}</td><td>${u.letzte ? `${esc(ts(u.letzte))}<br><span class="note">${u.besuche}× seit ${esc(dmy(u.erste.slice(0, 10)))}</span>` : '<span class="note">noch nie</span>'}</td><td>${u.email === S.me.email ? '<span class="note">du</span>' : `<button class="btn" data-del="${esc(u.email)}">Löschen</button>`}</td></tr>`).join('') + '</tbody>';
}
$('uRole').addEventListener('change', () => { $('uOwnerRow').hidden = $('uRole').value !== 'eigentuemer'; $('uUnitRow').hidden = $('uRole').value !== 'mieter'; });
$('userForm').addEventListener('submit', async ev => {
  ev.preventDefault(); if (S.busy) return; S.busy = true;
  const role = $('uRole').value;
  try { const j = await api('/api/admin/users', {method: 'POST', body: {email: $('uEmail').value.trim(), role, owner: role === 'eigentuemer' ? $('uOwner').value : '', unit: role === 'mieter' ? $('uUnit').value : '', invite: $('uInvite').checked}});
        S.admin.users = j.users; renderUsers();
        $('userMsg').textContent = `${j.created ? 'Zugang angelegt' : 'Zugang aktualisiert'}${j.invited ? ', Einladung gesendet.' : '.'}${j.error ? ' Einladung nicht gesendet: ' + j.error : ''}`;
        $('userMsg').className = 'msg' + (j.error ? ' err' : ''); $('uEmail').value = ''; }
  catch (err) { $('userMsg').textContent = err.message || 'Nicht möglich.'; $('userMsg').className = 'msg err'; }
  S.busy = false;
});
async function upload() {
  const files = [...$('files').files]; if (!files.length) return;
  S.busy = true; $('uploadLog').innerHTML = '';
  for (const f of files) {
    const li = document.createElement('li'); li.textContent = f.name + ' …'; $('uploadLog').append(li);
    try { if (f.name.endsWith('.json')) JSON.parse(await f.text());
          const j = await api('/api/admin/upload-url', {method: 'POST', body: {name: f.name}});
          const r = await fetch(j.url, {method: 'PUT', headers: {'content-type': j.contentType}, body: f});
          li.textContent = f.name + (r.ok ? ' hochgeladen' : ' Fehler ' + r.status); }
    catch (e) { li.textContent = f.name + ': ' + (e.message || 'keine gültige Datei'); }
  }
  S.busy = false; $('files').value = ''; await loadData(); loadAdmin();
}
function renderNewsAdm() {
  const list = (S.mieter.mitteilungen || []).slice().sort((a, b) => (a.datum < b.datum ? 1 : -1));
  $('newsAdm').innerHTML = list.map((n, i) => `<div class="fig-row"><span>${esc(dmy(n.datum))} · ${esc(n.titel)}</span><button class="btn" data-unnews="${i}">Entfernen</button></div>`).join('');
}
async function saveHouse(part) {
  try { S.mieter = await api('/api/admin/mieter', {method: 'PUT', body: part}); $('houseMsg').textContent = 'Gespeichert.'; renderNewsAdm(); }
  catch (e) { $('houseMsg').textContent = e.message || 'Speichern nicht möglich.'; }
}
$('houseForm').addEventListener('submit', async ev => {
  ev.preventDefault(); const t = $('nTitle').value.trim(), x = $('nText').value.trim(); if (!t) return;
  await saveHouse({mitteilungen: [...(S.mieter.mitteilungen || []), {datum: new Date().toISOString().slice(0, 10), titel: t, text: x}]});
  $('nTitle').value = ''; $('nText').value = '';
});

/* ---------------- Start ---------------- */
function showLogin() {
  for (const id of ['vAbr', 'vProj', 'vVers', 'vHaus', 'vAdm', 'lead', 'nav', 'subbar']) $(id).hidden = true;
  $('title').textContent = 'Portal Treichlerstrasse 2'; $('sub').textContent = 'Für Eigentümer, Mieterinnen und Mieter sowie die Verwaltung.';
  $('login').hidden = false;
}
async function loadData() {
  const [m, p] = await Promise.all([api('/api/mieter'), (isAdmin() || isOwner()) ? api('/api/periods') : Promise.resolve({periods: []})]);
  S.mieter = m || {}; S.periods = {}; p.periods.forEach(d => S.periods[d.per] = d);
  const keys = Object.keys(S.periods).sort((a, b) => (S.periods[a].von > S.periods[b].von ? 1 : -1));
  if (!S.periods[S.per]) S.per = keys[keys.length - 1] || null;
  if (!S.owner || !ownerOf(S.owner)) S.owner = isAdmin() ? '' : S.me.owner;
}
async function start() {
  try {
    S.me = await api('/api/me');
    $('whoami').textContent = S.me.email; $('subbar').hidden = false;
    await loadData();
    show(location.hash.slice(1));
  } catch (e) {
    if (e.status === 403) { $('sub').textContent = 'Deinem Zugang ist noch keine Rolle zugewiesen. Bitte bei der Verwaltung melden.'; $('subbar').hidden = false; }
    else if (e.status !== 401) $('sub').textContent = 'Die Daten konnten nicht geladen werden. Bitte später erneut versuchen.';
  }
}
window.PORTAL = {$, esc, chf, pct, dmy, api, isAdmin, isOwner, S, cur, askConfirm, refreshPeriod: p => { S.periods[p.per] = p; renderAll(); renderAdmin(); }};
if (!CFG.apiUrl || !CFG.clientId) { $('sub').textContent = 'Konfiguration fehlt (config.js).'; }
else refresh().then(ok => ok ? start() : showLogin());
}
