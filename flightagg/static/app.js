/* Fellowship Flights frontend. Vanilla JS, no build, no dependencies.
   Rule: API data only ever reaches the DOM through el()/textContent, never innerHTML. */
(() => {
'use strict';

/* ============================== helpers ============================== */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'hidden' || k === 'selected') n[k] = v;
    else n.setAttribute(k, v === true ? '' : v);
  }
  add(n, kids);
  return n;
}
function add(n, kids) {
  for (const k of kids) {
    if (k === null || k === undefined || k === false) continue;
    if (Array.isArray(k)) add(n, k);
    else n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return n;
}

const NS = 'http://www.w3.org/2000/svg';
const ICONS = {
  plane: ['M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z'],
  swap: ['M8 3 4 7l4 4', 'M4 7h16', 'm16 21 4-4-4-4', 'M20 17H4'],
  pin: ['M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z', 'c:12,10,3'],
  cal: ['r:3,4,18,18,2', 'M16 2v4', 'M8 2v4', 'M3 10h18'],
  users: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'c:9,7,4', 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75'],
  search: ['c:11,11,8', 'm21 21-4.3-4.3'],
  bell: ['M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9', 'M10.3 21a1.94 1.94 0 0 0 3.4 0'],
  flag: ['M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z', 'M4 22v-7'],
  heart: ['M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z'],
  history: ['M3 12a9 9 0 1 0 3-6.7L3 8', 'M3 3v5h5', 'M12 7v5l4 2'],
  globe: ['c:12,12,10', 'M2 12h20', 'M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z'],
  arrow: ['M5 12h14', 'm12 5 7 7-7 7'],
  chev: ['m9 18 6-6-6-6'],
  x: ['M18 6 6 18', 'm6 6 12 12'],
  info: ['c:12,12,10', 'M12 16v-4', 'M12 8h.01'],
  filter: ['M3 6h18', 'M7 12h10', 'M10 18h4'],
  plus: ['M12 5v14', 'M5 12h14'],
  edit: ['M12 20h9', 'M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z'],
};
function icon(name, size = 16, sw = 2) {
  const s = document.createElementNS(NS, 'svg');
  s.setAttribute('class', 'ic');
  s.setAttribute('width', size); s.setAttribute('height', size);
  s.setAttribute('viewBox', '0 0 24 24');
  s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor');
  s.setAttribute('stroke-width', sw); s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round');
  s.setAttribute('aria-hidden', 'true'); s.setAttribute('focusable', 'false');
  for (const p of ICONS[name]) {
    let n;
    if (p.startsWith('c:')) { const [cx, cy, r] = p.slice(2).split(','); n = document.createElementNS(NS, 'circle'); n.setAttribute('cx', cx); n.setAttribute('cy', cy); n.setAttribute('r', r); }
    else if (p.startsWith('r:')) { const [x, y, w, h, rx] = p.slice(2).split(','); n = document.createElementNS(NS, 'rect'); n.setAttribute('x', x); n.setAttribute('y', y); n.setAttribute('width', w); n.setAttribute('height', h); n.setAttribute('rx', rx); }
    else { n = document.createElementNS(NS, 'path'); n.setAttribute('d', p); }
    s.append(n);
  }
  return s;
}

// [IATA, city, airport name]
const AIRPORTS = [
  ['JFK', 'New York', 'John F. Kennedy'], ['EWR', 'Newark', 'Newark Liberty'], ['LGA', 'New York', 'LaGuardia'],
  ['LAX', 'Los Angeles', 'Los Angeles Intl'], ['SFO', 'San Francisco', 'San Francisco Intl'], ['ORD', 'Chicago', "O'Hare"],
  ['ATL', 'Atlanta', 'Hartsfield-Jackson'], ['DFW', 'Dallas', 'Dallas/Fort Worth'], ['DEN', 'Denver', 'Denver Intl'],
  ['SEA', 'Seattle', 'Seattle-Tacoma'], ['MIA', 'Miami', 'Miami Intl'], ['BOS', 'Boston', 'Logan'],
  ['IAD', 'Washington', 'Dulles'], ['LAS', 'Las Vegas', 'Harry Reid'], ['PHX', 'Phoenix', 'Sky Harbor'],
  ['MCO', 'Orlando', 'Orlando Intl'], ['IAH', 'Houston', 'George Bush'], ['YYZ', 'Toronto', 'Pearson'],
  ['YVR', 'Vancouver', 'Vancouver Intl'], ['MEX', 'Mexico City', 'Benito Juarez'], ['CUN', 'Cancun', 'Cancun Intl'],
  ['LHR', 'London', 'Heathrow'], ['LGW', 'London', 'Gatwick'], ['CDG', 'Paris', 'Charles de Gaulle'],
  ['AMS', 'Amsterdam', 'Schiphol'], ['FRA', 'Frankfurt', 'Frankfurt Airport'], ['MAD', 'Madrid', 'Barajas'],
  ['BCN', 'Barcelona', 'El Prat'], ['FCO', 'Rome', 'Fiumicino'], ['MUC', 'Munich', 'Munich Airport'],
  ['ZRH', 'Zurich', 'Zurich Airport'], ['DUB', 'Dublin', 'Dublin Airport'], ['LIS', 'Lisbon', 'Humberto Delgado'],
  ['IST', 'Istanbul', 'Istanbul Airport'], ['DXB', 'Dubai', 'Dubai Intl'], ['DOH', 'Doha', 'Hamad Intl'],
  ['HND', 'Tokyo', 'Haneda'], ['NRT', 'Tokyo', 'Narita'], ['ICN', 'Seoul', 'Incheon'],
  ['SIN', 'Singapore', 'Changi'], ['HKG', 'Hong Kong', 'Hong Kong Intl'], ['BKK', 'Bangkok', 'Suvarnabhumi'],
  ['DEL', 'Delhi', 'Indira Gandhi'], ['SYD', 'Sydney', 'Kingsford Smith'], ['MEL', 'Melbourne', 'Tullamarine'],
  ['GRU', 'Sao Paulo', 'Guarulhos'], ['JNB', 'Johannesburg', 'O.R. Tambo'], ['CAI', 'Cairo', 'Cairo Intl'],
];
const AP = Object.fromEntries(AIRPORTS.map(a => [a[0], a]));
const cityOf = c => (AP[c] ? AP[c][1] : c);
const apLabel = c => (AP[c] ? `${AP[c][1]} (${c})` : c);

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const CABINS = { economy: 'Economy', premium: 'Premium economy', business: 'Business', first: 'First' };
// Estimates for display / prefill only (mirrors the server's static table; the server stays the source of truth).
const USD_PER = { USD: 1, EUR: 0.92, GBP: 0.79, CAD: 1.36, AUD: 1.52, JPY: 150, MXN: 17 };

const pad = n => String(n).padStart(2, '0');
const isoDate = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const dateUTC = s => { const [y, m, d] = s.slice(0, 10).split('-').map(Number); return Date.UTC(y, m - 1, d); };
const fmtShort = s => { const [y, m, d] = s.slice(0, 10).split('-').map(Number); return `${MONTHS[m - 1]} ${d}${y === new Date().getFullYear() ? '' : `, ${y}`}`; };
const fmtTime = s => { const [h, m] = s.slice(11, 16).split(':').map(Number); return `${h % 12 || 12}:${pad(m)} ${h < 12 ? 'AM' : 'PM'}`; };
const fmtMin = v => { const m = v % 1440, h = Math.floor(m / 60); return `${h % 12 || 12}:${pad(m % 60)} ${h < 12 ? 'AM' : 'PM'}`; };
const fmtDur = m => `${Math.floor(m / 60)}h ${pad(m % 60)}m`.replace(/ 0(\d)m/, ' $1m');
const fmtTs = ts => { const d = new Date(ts * 1000); return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${fmtTime(`0000-00-00T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`)}`; };
const fmtLocalTs = ts => { const d = new Date(ts * 1000); return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`; };
// For real instants (record times). fmtTs is for flight times, which are airport clocks stored as UTC.
const fmtLocalDateTime = ts => { const d = new Date(ts * 1000); return `${fmtLocalTs(ts)}, ${fmtTime(`0000-00-00T${pad(d.getHours())}:${pad(d.getMinutes())}`)}`; };
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
// Cents only when the amount is not whole. `slack`: rounding drift allowed in a total of rounded per-traveler fares.
function money(v, cur, slack = 0.005) {
  const digits = cur === 'JPY' || Math.abs(v - Math.round(v)) <= slack ? 0 : 2;
  try { return new Intl.NumberFormat('en-US', { style: 'currency', currency: cur, minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v); }
  catch (e) { return `${v.toFixed(digits)} ${cur}`; }
}
function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return 'moments ago';
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 86400) return plural(Math.round(s / 3600), 'hour') + ' ago';
  return plural(Math.round(s / 86400), 'day') + ' ago';
}
function safeUrl(u) {
  try { const x = new URL(u); return x.protocol === 'http:' || x.protocol === 'https:' ? x.href : ''; } catch (e) { return ''; }
}
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
let uid = 0;
const nid = p => `${p}${++uid}`;
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* storage unavailable */ } },
};

/* ============================== state + api ============================== */
const S = {
  user: null,
  view: 'flights',
  currency: 'USD',
  q: null, data: null, base: null, req: 0, ctl: null,
  tab: 'best',
  f: null,
  page: { out: 20, ret: 20 },
  favs: new Set(store.get('ff.favs', [])),
  admin: { tab: 'reports', status: 'open' },
};
// In-memory caches (cleared when the signed-in user changes): identical searches for ~60s, booking options per flight.
const SEARCH_TTL = 60000, SEARCH_CACHE_MAX = 8;
const searchCache = new Map(); // full param string -> { t, d }
const bookingCache = new Map(); // "flight_id|passengers|currency" -> { t, options }
let cacheUser = null;
function cacheGet(key) {
  const e = searchCache.get(key);
  if (!e) return null;
  if (Date.now() - e.t > SEARCH_TTL) { searchCache.delete(key); return null; }
  searchCache.delete(key); searchCache.set(key, e); // refresh LRU position
  return e.d;
}
function cachePut(key, d) {
  searchCache.delete(key); searchCache.set(key, { t: Date.now(), d });
  while (searchCache.size > SEARCH_CACHE_MAX) searchCache.delete(searchCache.keys().next().value);
}
const freshFilters = () => ({ stops: 'any', airlines: null, maxPrice: null, after: 0, before: 1440 });

class ApiError extends Error { constructor(status, msg) { super(msg); this.status = status; } }
async function api(path, { method = 'GET', body, signal } = {}) {
  const opt = { method, credentials: 'same-origin', headers: {}, signal };
  if (method !== 'GET') { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body || {}); }
  let r;
  try { r = await fetch(path, opt); } catch (e) {
    if (e && e.name === 'AbortError') throw e; // caller cancelled on purpose
    throw new ApiError(0, 'Network error. Check your connection and try again.');
  }
  let data = null;
  try { data = await r.json(); } catch (e) { if (e && e.name === 'AbortError') throw e; /* non-JSON body */ }
  if (!r.ok) throw new ApiError(r.status, (data && (data.error || data.message)) || `Request failed (${r.status})`);
  return data;
}

/* ============================== toast ============================== */
// One live region that is always in the page: regions inserted together with their text are often not read out.
let sayTimer = 0;
function announce(text) {
  const box = $('#srStatus');
  box.textContent = '';
  clearTimeout(sayTimer);
  sayTimer = setTimeout(() => { box.textContent = text; }, 100);
}
function toast(msg, { kind, action } = {}) {
  const box = $('#toasts');
  const t = el('div', { class: 'toast' + (kind === 'bad' ? ' bad' : '') }, el('span', { text: msg }));
  if (action) t.append(el('button', { type: 'button', text: action.label, onclick: () => { t.remove(); action.fn(); $('#main').focus({ preventScroll: true }); } }));
  box.append(t);
  setTimeout(() => t.remove(), action ? 9000 : 5000);
}

/* ============================== modal ============================== */
let modal = null;
const MODAL_BEHIND = ['.skip', '.topbar', '#main', '.foot'];
const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
function openModal({ wide = false, onClose } = {}) {
  closeModal(true);
  const prev = document.activeElement;
  const dialog = el('div', { class: 'dialog' + (wide ? ' wide' : ''), role: 'dialog', 'aria-modal': 'true' });
  const overlay = el('div', { class: 'overlay' }, dialog);
  overlay.addEventListener('mousedown', e => { if (e.target === overlay) closeModal(); });
  // on document, not the overlay: a button disabled while submitting drops focus to <body>
  const onKey = e => {
    if (e.key === 'Escape') { e.preventDefault(); closeModal(); }
    else if (e.key === 'Tab') {
      const f = $$(FOCUSABLE, dialog).filter(n => n.offsetParent !== null);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1], out = !dialog.contains(document.activeElement);
      if (e.shiftKey && (out || document.activeElement === first)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (out || document.activeElement === last)) { e.preventDefault(); first.focus(); }
    }
  };
  document.addEventListener('keydown', onKey);
  $('#modalRoot').append(overlay);
  document.body.style.overflow = 'hidden';
  for (const s of MODAL_BEHIND) { const n = $(s); if (n) n.inert = true; }
  modal = { overlay, dialog, prev, onClose, onKey };
  return dialog;
}
function closeModal(silent) {
  if (!modal) return;
  const m = modal; modal = null;
  document.removeEventListener('keydown', m.onKey);
  m.overlay.remove();
  document.body.style.overflow = '';
  for (const s of MODAL_BEHIND) { const n = $(s); if (n) n.inert = false; }
  if (!silent && m.prev && document.contains(m.prev)) m.prev.focus();
  if (m.onClose) m.onClose();
}
function focusFirst(dialog) {
  const t = dialog.querySelector('input:not([type=hidden]),select,textarea') || dialog.querySelector('button');
  if (t) t.focus();
}
function dlgHead(dialog, { ic, amber, eyebrow, title, desc }) {
  const tid = nid('dt'), did = nid('dd');
  dialog.setAttribute('aria-labelledby', tid);
  if (desc) dialog.setAttribute('aria-describedby', did); else dialog.removeAttribute('aria-describedby');
  dialog.replaceChildren(
    el('button', { type: 'button', class: 'dlg-x', 'aria-label': 'Close dialog', onclick: () => closeModal() }, icon('x', 13, 2.6)),
    el('div', { class: 'dlg-ic' + (amber ? ' amber' : ''), 'aria-hidden': 'true' }, icon(ic, 18)),
    el('p', { class: 'dlg-eyebrow', text: eyebrow }),
    el('h2', { class: 'dlg-title', id: tid, text: title }),
    desc ? el('p', { class: 'dlg-desc', id: did, text: desc }) : null,
  );
}
function labeled(label, input, optional) {
  const id = nid('f');
  input.id = id;
  return el('div', null, el('label', { class: 'lbl', for: id }, label, optional ? el('em', { text: ' (optional)' }) : null), input);
}
const inp = (attrs) => el('input', { class: 'inp', ...attrs });
// Re-enable a submit button; while it was disabled the browser moved focus to <body>.
function idle(btn, label) {
  btn.disabled = false; btn.replaceChildren(label);
  if (document.activeElement === document.body) btn.focus();
}

/* ============================== auth ============================== */
function updateAuth() {
  const u = S.user;
  const btn = $('#authBtn'), who = $('#who');
  const who2 = u ? u.email : null;
  if (who2 !== cacheUser) { cacheUser = who2; searchCache.clear(); bookingCache.clear(); }
  btn.textContent = u ? 'Log out' : 'Sign in';
  who.hidden = !u;
  who.textContent = u ? (u.name || u.email) : '';
  who.title = u ? u.email : '';
  $('#navAdmin').hidden = !(u && u.role === 'admin');
  if (S.view === 'admin' && !(u && u.role === 'admin')) navigate('flights');
}

function openAuth(mode = 'signin', opts = {}) {
  const dialog = openModal();
  const render = (m, extra = {}) => {
    const msg = el('div', { class: 'dlg-msg err', role: 'alert', hidden: true });
    const note = extra.notice ? el('div', { class: 'dlg-msg ok', id: nid('note'), role: 'status', text: extra.notice }) : null;
    const showErr = t => { msg.textContent = t; msg.hidden = false; };
    const busy = (btn, on, label) => { if (!on) return idle(btn, label); btn.disabled = true; btn.replaceChildren(el('span', { class: 'spinner' })); };
    const swap = (to, label) => el('button', { type: 'button', class: 'btn btn-outline btn-block', text: label, onclick: () => render(to) });

    if (m === 'signin') {
      dlgHead(dialog, { ic: 'plane', eyebrow: 'Your account', title: opts.reason === 'search' || !opts.reason ? 'Sign in to search flights' : 'Sign in to continue', desc: 'Searches, tracked fares, and alerts are securely tied to your account.' });
      const email = inp({ type: 'email', placeholder: 'you@example.com', autocomplete: 'email', required: true });
      const pw = inp({ type: 'password', placeholder: 'At least 8 characters', autocomplete: 'current-password', required: true });
      const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Sign in');
      if (note) email.setAttribute('aria-describedby', note.id); // read out when the field takes focus
      dialog.append(el('form', { class: 'dlg-form', novalidate: true, onsubmit: async e => {
        e.preventDefault(); msg.hidden = true;
        if (!email.value.trim() || !pw.value) return showErr('Enter your email and password.');
        busy(go, true);
        try { const d = await api('/api/login', { method: 'POST', body: { email: email.value.trim(), password: pw.value } }); authed(d.user); }
        catch (er) { busy(go, false, 'Sign in'); showErr(er.status === 401 ? 'Incorrect email or password.' : er.message); }
      } }, note, labeled('Email address', email), labeled('Password', pw), msg, go,
      el('div', { class: 'dlg-alt' }, el('button', { type: 'button', class: 'link-btn', text: 'Forgot password?', onclick: () => render('forgot') })),
      el('div', { class: 'dlg-or', text: 'or' }), swap('register', 'Create an account')));
    } else if (m === 'register') {
      dlgHead(dialog, { ic: 'plane', eyebrow: 'Create account', title: 'Create your account', desc: 'Free. Track fares and get one email when a price drops.' });
      const name = inp({ type: 'text', autocomplete: 'name', placeholder: 'Your name' });
      const phone = inp({ type: 'tel', autocomplete: 'tel', placeholder: '+1 555 0100' });
      const email = inp({ type: 'email', placeholder: 'you@example.com', autocomplete: 'email', required: true });
      const pw = inp({ type: 'password', placeholder: 'At least 8 characters', autocomplete: 'new-password', required: true, minlength: 8 });
      const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Create account');
      dialog.append(el('form', { class: 'dlg-form', novalidate: true, onsubmit: async e => {
        e.preventDefault(); msg.hidden = true;
        if (!/^\S+@\S+\.\S+$/.test(email.value.trim())) { email.setAttribute('aria-invalid', 'true'); return showErr('Enter a valid email address.'); }
        if (pw.value.length < 8) { pw.setAttribute('aria-invalid', 'true'); return showErr('Password must be at least 8 characters.'); }
        busy(go, true);
        const body = { email: email.value.trim(), password: pw.value };
        if (name.value.trim()) body.name = name.value.trim();
        if (phone.value.trim()) body.phone = phone.value.trim();
        try { const d = await api('/api/register', { method: 'POST', body }); authed(d.user, true); }
        catch (er) { busy(go, false, 'Create account'); showErr(er.message); }
      } }, el('div', { class: 'row-2' }, labeled('Name', name, true), labeled('Phone', phone, true)),
      labeled('Email address', email), labeled('Password', pw), msg, go,
      el('div', { class: 'dlg-or', text: 'already registered?' }), swap('signin', 'Sign in instead')));
    } else if (m === 'forgot') {
      dlgHead(dialog, { ic: 'plane', eyebrow: 'Account recovery', title: 'Reset your password', desc: "Enter your account email and we'll send you a reset link." });
      const email = inp({ type: 'email', placeholder: 'you@example.com', autocomplete: 'email', required: true });
      const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Send reset link');
      dialog.append(el('form', { class: 'dlg-form', novalidate: true, onsubmit: async e => {
        e.preventDefault(); msg.hidden = true;
        if (!/^\S+@\S+\.\S+$/.test(email.value.trim())) return showErr('Enter a valid email address.');
        busy(go, true);
        try {
          await api('/api/password-reset/request', { method: 'POST', body: { email: email.value.trim() } });
          render('signin', { notice: 'If that email has an account, a reset link is on its way. It expires in one hour.' });
        } catch (er) { busy(go, false, 'Send reset link'); showErr(er.message); }
      } }, labeled('Email address', email), msg, go, swap('signin', 'Back to sign in')));
    } else if (m === 'reset') {
      dlgHead(dialog, { ic: 'plane', eyebrow: 'Account recovery', title: 'Choose a new password', desc: 'Use at least 8 characters. The link works once.' });
      const pw = inp({ type: 'password', placeholder: 'At least 8 characters', autocomplete: 'new-password', required: true, minlength: 8 });
      const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Set new password');
      dialog.append(el('form', { class: 'dlg-form', novalidate: true, onsubmit: async e => {
        e.preventDefault(); msg.hidden = true;
        if (pw.value.length < 8) { pw.setAttribute('aria-invalid', 'true'); return showErr('Password must be at least 8 characters.'); }
        busy(go, true);
        try {
          await api('/api/password-reset/confirm', { method: 'POST', body: { token: opts.token, password: pw.value } });
          render('signin', { notice: 'Password updated. Sign in with your new password.' });
        } catch (er) { busy(go, false, 'Set new password'); showErr(er.message); }
      } }, labeled('New password', pw), msg, go));
    }
    $$('input', dialog).forEach(i => i.addEventListener('input', () => i.removeAttribute('aria-invalid')));
    focusFirst(dialog);
  };
  const authed = (user, fresh) => {
    const prev = modal && modal.prev;
    S.user = user; updateAuth(); closeModal(true);
    if (!S.base) renderEmpty(); // no results on screen: drop the "Sign in to search" panel
    toast(fresh ? `Welcome, ${user.name || user.email}. Your account is ready.` : `Signed in as ${user.email}`);
    // back to what opened the dialog, but never onto the header button: it now says "Log out"
    if (prev && prev !== $('#authBtn') && document.contains(prev)) prev.focus({ preventScroll: true });
    if (opts.onSuccess) opts.onSuccess(); else if (S.view === 'saved' || S.view === 'history') loadSaved();
    if (!modal && document.activeElement === document.body) $('#main').focus({ preventScroll: true });
  };
  render(mode);
}

async function logout() {
  try { await api('/api/logout', { method: 'POST', body: {} }); } catch (e) { /* ignore, clear locally anyway */ }
  abortSearch();
  S.user = null; S.q = null; S.data = null; S.base = null; S.req++;
  updateAuth();
  renderEmpty();
  if (S.view !== 'flights') navigate('flights');
  toast('You have been logged out.');
}

/* ============================== router ============================== */
const VIEWS = { flights: '#/', saved: '#/saved', history: '#/history', admin: '#/admin' };
function navigate(v) {
  const h = VIEWS[v] || '#/';
  if (location.hash === h) route(); else location.hash = h;
}
function route() {
  const hash = location.hash;
  const rm = hash.match(/^#reset=([^&]+)/);
  if (rm) {
    history.replaceState(null, '', location.pathname + '#/');
    openAuth('reset', { token: decodeURIComponent(rm[1]) });
  }
  let v = Object.keys(VIEWS).find(k => VIEWS[k] === hash) || 'flights';
  if (v === 'admin' && !(S.user && S.user.role === 'admin')) v = 'flights';
  if ($('#filters.open')) toggleFilters(false); // e.g. the phone's Back button: do not leave the page inert
  S.view = v;
  for (const id of ['flights', 'saved', 'admin']) $(`#view-${id}`).hidden = (id !== (v === 'history' ? 'saved' : v));
  $$('.nav-link').forEach(b => { if (b.dataset.view === v) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
  if (v === 'saved' || v === 'history') loadSaved();
  if (v === 'admin') loadAdmin();
  window.scrollTo(0, 0);
}

/* ============================== airport autocomplete ============================== */
// KNOWN: every airport object the API has returned (plus the small offline table), keyed by IATA code.
const KNOWN = new Map();
const noteAirport = a => { if (a && typeof a === 'object' && /^[A-Za-z]{3}$/.test(a.code || '')) KNOWN.set(a.code.toUpperCase(), a); };
const airportCity = c => { const k = KNOWN.get(c); return k ? (k.city || k.name || c) : cityOf(c); };
const airportLabel = c => { const k = KNOWN.get(c); return k && (k.city || k.name) ? `${k.city || k.name} (${c})` : apLabel(c); };

function highlight(text, q) {
  const frag = document.createDocumentFragment();
  const t = String(text || ''), needle = (q || '').trim().toLowerCase();
  const i = needle ? t.toLowerCase().indexOf(needle) : -1;
  if (i < 0) { frag.append(document.createTextNode(t)); return frag; }
  frag.append(document.createTextNode(t.slice(0, i)), el('mark', { text: t.slice(i, i + needle.length) }), document.createTextNode(t.slice(i + needle.length)));
  return frag;
}
// "Chicago, IL" for US/CA (state codes read well), "London, United Kingdom" elsewhere
const apPrimary = a => {
  const c = a.city || a.name || a.code;
  const r = ['US', 'CA'].includes(a.country_code) && a.region_code ? a.region_code : (a.country || a.region);
  return r && r !== c ? `${c}, ${r}` : c;
};

const AC_DEBOUNCE = 150, AC_RETRY_MS = 30000;
let acDownUntil = 0; // API unavailable: degrade to a plain text input until then
const acCache = new Map();

class AirportField {
  // `side` prefixes the input / Code / List / Err ids inside `root`: the search card by default, or a dialog.
  constructor(side, root = $('#ac' + (side === 'origin' ? 'Origin' : 'Dest')), status = $('#acStatus')) {
    this.side = side; this.root = root; this.status = status;
    this.input = $('#' + side, root); this.hidden = $('#' + side + 'Code', root);
    this.list = $('#' + side + 'List', root); this.err = $('#' + side + 'Err', root);
    this.field = $('.field', root) || this.input;
    this.next = null; // field to move on to after a pick
    this.rows = []; this.active = -1; this.open = false; this.ctl = null; this.seq = 0; this.shown = null; this.quiet = false;
    this.timer = 0;
    this.run = () => { clearTimeout(this.timer); this.timer = setTimeout(() => this.fetch(), AC_DEBOUNCE); };
    const i = this.input;
    this.field.addEventListener('click', e => { if (e.target !== i) i.focus(); });
    i.addEventListener('focus', () => { i.select(); if (this.quiet) { this.quiet = false; return; } if (Date.now() < acDownUntil || !this.err.hidden) return; this.fetch(true); }); // an error being shown: keep the list closed so it stays readable
    i.addEventListener('input', () => { this.hidden.value = ''; this.clearError(); if (Date.now() < acDownUntil) return; this.setActive(-1); this.stale = true; this.run(); this.show(); });
    i.addEventListener('keydown', e => this.key(e));
    this.root.addEventListener('focusout', e => { if (!this.root.contains(e.relatedTarget)) this.close(); });
    this.list.addEventListener('mousedown', e => e.preventDefault()); // keep focus in the input
    this.list.addEventListener('click', e => { const li = e.target.closest('[role="option"]'); if (li) this.pick(this.rows[Number(li.dataset.i)]); });
    this.list.addEventListener('mousemove', e => { const li = e.target.closest('[role="option"]'); if (li && Number(li.dataset.i) !== this.active) this.setActive(Number(li.dataset.i), false); });
  }
  get code() { return this.hidden.value; }
  set(code, text) { this.hidden.value = code || ''; this.input.value = text || ''; this.clearError(); this.close(); }
  setCode(code) { this.set(code, airportLabel(code)); if (!KNOWN.has(code) && !AP[code]) this.lookup(code); }
  async lookup(code) { // saved searches only store codes: fetch the friendly name once
    try {
      const d = await api('/api/airports?limit=1&q=' + encodeURIComponent(code));
      const a = (d.airports || []).find(x => (x.code || '').toUpperCase() === code); noteAirport(a);
      if (a && this.hidden.value === code) this.input.value = airportLabel(code);
    } catch (e) { /* keep the bare code */ }
  }
  showError(msg) { this.err.textContent = msg; this.err.hidden = false; this.field.classList.add('invalid'); this.input.setAttribute('aria-invalid', 'true'); this.input.setAttribute('aria-describedby', this.err.id); }
  clearError() { this.err.hidden = true; this.field.classList.remove('invalid'); this.input.removeAttribute('aria-invalid'); this.input.removeAttribute('aria-describedby'); }

  async fetch(now) {
    const q = this.code ? '' : this.input.value.trim(); const key = q.toLowerCase(); // a picked airport reopens on the popular list
    if (this.ctl) this.ctl.abort();
    const mine = ++this.seq;
    if (acCache.has(key)) { this.render(acCache.get(key), q); return; }
    if (this.shown === null) this.loading();
    this.ctl = new AbortController();
    try {
      const r = await fetch('/api/airports?limit=8&q=' + encodeURIComponent(q), { credentials: 'same-origin', signal: this.ctl.signal });
      if (!r.ok) throw new Error('status ' + r.status);
      const d = await r.json();
      if (!d || !Array.isArray(d.airports)) throw new Error('bad payload');
      d.airports.forEach(noteAirport);
      acCache.set(key, d);
      if (mine === this.seq) this.render(d, q);
    } catch (e) {
      if (e.name === 'AbortError' || mine !== this.seq) return;
      acDownUntil = Date.now() + AC_RETRY_MS; this.shown = null; this.close(); // plain text input from here on
    }
  }
  loading() {
    this.rows = []; this.active = -1;
    this.list.replaceChildren(el('li', { class: 'ac-msg', role: 'presentation' }, el('span', { class: 'ac-spin', 'aria-hidden': 'true' }), 'Searching airports...'));
    this.show();
  }
  render(d, q) {
    this.shown = q.toLowerCase(); this.stale = false;
    const items = []; this.rows = [];
    const row = a => {
      const i = this.rows.push(a) - 1;
      items.push(el('li', { class: 'ac-opt', role: 'option', id: `${this.side}-opt-${i}`, 'data-i': i, 'aria-selected': 'false' },
        el('span', { class: 'ac-txt' }, el('b', { class: 'ac-city' }, highlight(apPrimary(a), q)), el('span', { class: 'ac-name' }, highlight(a.name || '', q))),
        el('span', { class: 'ac-code', text: a.code })));
    };
    const head = text => items.push(el('li', { class: 'ac-head', role: 'presentation', text }));
    const list = d.airports.filter(a => a && a.code);
    const groups = Array.isArray(d.groups) ? d.groups.filter(g => g && g.name) : [];
    const used = new Set();
    if (groups.length) {
      for (const g of groups) {
        const byCode = Array.isArray(g.codes) && g.codes.length ? g.codes.map(c => list.find(a => a.code === c)) : list.filter(a => a.group === g.name);
        const members = byCode.filter(a => a && !used.has(a));
        if (!members.length) continue;
        head(`${g.name} - ${plural(g.count || members.length, 'airport')}`);
        members.forEach(a => { used.add(a); row(a); });
      }
      const rest = list.filter(a => !used.has(a));
      if (rest.length) { if (used.size) head('More matches'); rest.forEach(row); }
    } else {
      let prev = null;
      for (const a of list) {
        const g = a.match === 'region' ? `Airports in ${a.region || a.country}` : a.match === 'country' ? `Airports in ${a.country}` : (!q && prev === null && !items.length ? 'Popular airports' : null);
        if (g && g !== prev) head(g);
        prev = g;
        row(a);
      }
    }
    if (!this.rows.length) items.push(el('li', { class: 'ac-msg', role: 'presentation', text: 'No airports found - try a city or airport code' }));
    this.list.replaceChildren(...items);
    this.active = -1; this.input.removeAttribute('aria-activedescendant');
    this.list.scrollTop = 0;
    this.status.textContent = this.rows.length ? `${plural(this.rows.length, 'airport')} available. Use up and down arrows to review.` : 'No airports found.';
    this.show();
  }
  show() {
    if (this.input !== document.activeElement || !this.err.hidden) return;
    this.open = true; this.list.hidden = false; this.root.classList.add('open');
    this.input.setAttribute('aria-expanded', 'true');
  }
  close() {
    this.open = false; this.list.hidden = true; this.root.classList.remove('open');
    this.input.setAttribute('aria-expanded', 'false'); this.input.removeAttribute('aria-activedescendant'); this.active = -1;
    clearTimeout(this.timer);
    if (this.ctl) { this.ctl.abort(); this.seq++; }
  }
  setActive(i, scroll = true) {
    const prev = this.list.querySelector('[aria-selected="true"]'); if (prev) prev.setAttribute('aria-selected', 'false');
    this.active = i;
    if (i < 0) { this.input.removeAttribute('aria-activedescendant'); return; }
    const li = $(`[data-i="${i}"]`, this.list); if (!li) return;
    li.setAttribute('aria-selected', 'true'); this.input.setAttribute('aria-activedescendant', li.id);
    if (scroll) { // keep the row (and its group heading when first in the group) visible
      const pv = li.previousElementSibling;
      const top = pv && pv.classList.contains('ac-head') ? pv.offsetTop : li.offsetTop;
      if (top < this.list.scrollTop) this.list.scrollTop = top;
      else if (li.offsetTop + li.offsetHeight > this.list.scrollTop + this.list.clientHeight) this.list.scrollTop = li.offsetTop + li.offsetHeight - this.list.clientHeight;
    }
  }
  pick(a) {
    if (!a) return;
    noteAirport(a);
    const code = a.code.toUpperCase();
    this.set(code, airportLabel(code));
    if (this.next && !this.next.code && !this.next.input.value) this.next.input.focus();
  }
  key(e) {
    const n = this.rows.length;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (Date.now() < acDownUntil) return;
      e.preventDefault();
      if (!this.open) { this.show(); this.fetch(true); return; }
      if (!n || this.stale) return; // results for the old text are still on screen
      const d = e.key === 'ArrowDown' ? 1 : -1;
      this.setActive(this.active < 0 ? (d > 0 ? 0 : n - 1) : (this.active + d + n) % n);
    } else if (e.key === 'Enter') { if (this.open && this.active >= 0) { e.preventDefault(); this.pick(this.rows[this.active]); } }
    else if (e.key === 'Escape') { if (this.open) { e.preventDefault(); e.stopPropagation(); this.close(); } }
    else if (e.key === 'Tab') { if (this.open && this.active >= 0) this.pick(this.rows[this.active]); else this.close(); }
  }
}

/* ============================== search form ============================== */
const form = {};
let acFields = {};
function initForm() {
  for (const id of ['origin', 'dest', 'depart', 'ret', 'pax', 'tripType', 'cabin', 'flex', 'searchError', 'swap', 'returnField', 'searchBtn']) form[id] = $('#' + id);
  acFields = { origin: new AirportField('origin'), dest: new AirportField('dest') };
  acFields.origin.next = acFields.dest;
  form.pax.replaceChildren(...[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => el('option', { value: n, text: plural(n, 'traveler') })));
  $$('[data-ic]').forEach(n => n.append(icon(n.dataset.ic === 'plane-up' ? 'plane' : n.dataset.ic, n.dataset.ic === 'search' ? 16 : 17)));
  form.swap.append(icon('swap', 13, 2.4));
  $('#logoMark').append(icon('plane', 16, 2.2));
  $('#curIc').append(icon('globe', 15, 1.8));

  const today = new Date();
  acFields.origin.setCode('JFK'); acFields.dest.setCode('LHR');
  form.depart.min = isoDate(today); form.depart.value = isoDate(addDays(today, 14));
  form.ret.min = form.depart.value; form.ret.value = isoDate(addDays(today, 21));

  form.depart.addEventListener('change', () => {
    if (!form.depart.value) return;
    form.ret.min = form.depart.value;
    if (!form.ret.value || form.ret.value < form.depart.value) form.ret.value = isoDate(addDays(new Date(form.depart.value + 'T00:00'), 7));
  });
  form.tripType.addEventListener('change', syncTrip);
  form.swap.addEventListener('click', () => { // swap both the display text and the stored code
    const o = acFields.origin, d = acFields.dest;
    const a = [o.code, o.input.value], b = [d.code, d.input.value];
    o.set(b[0], b[1]); d.set(a[0], a[1]);
    form.swap.classList.toggle('spin');
  });
  $('#searchForm').addEventListener('submit', e => { e.preventDefault(); if (!searching) runSearch({ fresh: true }); }); // an explicit Search always refreshes
  for (const k of ['depart', 'ret']) form[k].addEventListener('input', () => { form[k].closest('.field').classList.remove('invalid'); form[k].removeAttribute('aria-invalid'); form.searchError.hidden = true; });
  for (const k of ['origin', 'dest']) form[k].addEventListener('input', () => { form.searchError.hidden = true; });
  syncTrip();
}
function syncTrip() {
  const one = form.tripType.value === 'oneway';
  form.returnField.hidden = one;
  $('.sc-grid').classList.toggle('oneway', one);
}
function formError(msg, ...fields) {
  form.searchError.textContent = msg; form.searchError.hidden = false;
  fields.forEach(f => { f.closest('.field').classList.add('invalid'); f.setAttribute('aria-invalid', 'true'); f.setAttribute('aria-describedby', 'searchError'); });
  if (fields[0]) fields[0].focus();
  return null;
}
// A picked airport sends its code; otherwise the typed text goes to the server, which resolves free text itself.
function airportValue(f) {
  if (f.code) return f.code;
  const t = f.input.value.trim();
  const m = t.match(/\(([A-Za-z]{3})\)\s*$/);
  if (m) return m[1].toUpperCase();
  return /^[A-Za-z]{3}$/.test(t) ? t.toUpperCase() : t;
}
function readForm() {
  form.searchError.hidden = true;
  $$('.field.invalid').forEach(n => n.classList.remove('invalid'));
  for (const n of [form.depart, form.ret]) { n.removeAttribute('aria-invalid'); n.removeAttribute('aria-describedby'); }
  const O = acFields.origin, D = acFields.dest;
  O.clearError(); D.clearError();
  const origin = airportValue(O), dest = airportValue(D);
  if (!origin) { O.showError('Choose where you are flying from.'); O.input.focus(); return null; }
  if (!dest) { D.showError('Choose where you are flying to.'); D.input.focus(); return null; }
  if (origin.toUpperCase() === dest.toUpperCase()) { D.showError('Origin and destination must be different airports.'); D.input.focus(); return null; }
  if (!form.depart.value) return formError('Choose a departure date.', form.depart);
  if (form.depart.value < isoDate(new Date())) return formError('The departure date cannot be in the past.', form.depart);
  const round = form.tripType.value === 'round';
  if (round && !form.ret.value) return formError('Choose a return date, or switch to one way.', form.ret);
  if (round && form.ret.value < form.depart.value) return formError('The return date must be on or after the departure date.', form.ret);
  const q = { origin, dest, date: form.depart.value, trip_type: round ? 'round' : 'oneway', passengers: Number(form.pax.value) || 1, flex_days: form.flex.checked ? 3 : 0, cabin: form.cabin.value };
  if (round) q.return_date = form.ret.value;
  // not sent to the API: what the user typed, kept so we can match a 400 message to the right field
  Object.defineProperty(q, 'typed', { value: { origin: O.input.value.trim(), dest: D.input.value.trim(), oRaw: !O.code, dRaw: !D.code }, enumerable: false, writable: true });
  return q;
}
// Server resolved the (possibly free-text) airports: adopt the canonical codes and city names.
function adoptResolved(d) {
  const q = S.q; if (!q) return;
  for (const [side, key] of [['origin', 'origin_airport'], ['dest', 'dest_airport']]) {
    let a = d[key]; if (typeof a === 'string') a = /^[A-Za-z]{3}$/.test(a) ? { code: a } : { name: a };
    if (!a || typeof a !== 'object') continue;
    noteAirport(a);
    const code = /^[A-Za-z]{3}$/.test(a.code || '') ? a.code.toUpperCase() : null;
    if (code) q[side] = code;
    q[side + 'Name'] = a.city || a.name || (code ? airportCity(code) : null);
    const f = acFields[side];
    if (code && !f.code && q.typed && f.input.value.trim() === q.typed[side]) f.set(code, airportLabel(code));
  }
}
// A 400 from /api/search: show the friendly message under the field it is about (never an alert).
function showSearchProblem(msg) {
  const q = S.q, t = (q && q.typed) || {};
  const O = acFields.origin, D = acFields.dest;
  const mentions = s => s && msg.toLowerCase().includes(s.toLowerCase());
  let f = null;
  if (t.oRaw && mentions(t.origin)) f = O; else if (t.dRaw && mentions(t.dest)) f = D;
  else if (/destination|arrival|\bto\b/i.test(msg) && t.dRaw) f = D;
  else if (t.oRaw) f = O; else if (t.dRaw) f = D;
  if (!f) return false;
  f.showError(msg); f.input.focus();
  return true;
}

function fillForm(q) {
  acFields.origin.setCode(q.origin); acFields.dest.setCode(q.dest);
  if (q.date && q.date >= isoDate(new Date())) form.depart.value = q.date;
  form.tripType.value = q.trip_type === 'round' ? 'round' : 'oneway';
  if (q.trip_type === 'round' && q.return_date) form.ret.value = q.return_date;
  if (q.cabin && CABINS[q.cabin]) form.cabin.value = q.cabin;
  if (q.passengers) form.pax.value = String(q.passengers);
  syncTrip();
}

/* ============================== results ============================== */
const results = () => $('#results');
const TABS = [['best', 'Best', 'best'], ['cheapest', 'Cheapest', 'price'], ['fastest', 'Fastest', 'duration']];
const POPULAR = [['JFK', 'LHR'], ['LAX', 'HND'], ['SFO', 'CDG'], ['ORD', 'MIA'], ['BOS', 'DUB']];

// A control that is about to be replaced by new results hands focus to the Search button.
const keepFocus = () => form.searchBtn.focus({ preventScroll: true });
function renderEmpty(message) {
  S.base = null;
  lockBehindFilters(false);
  const pop = el('div', { class: 'pop' }, POPULAR.map(([a, b]) => el('button', { type: 'button', text: `${a} to ${b}`, onclick: () => { acFields.origin.setCode(a); acFields.dest.setCode(b); keepFocus(); runSearch(); } })));
  results().replaceChildren(el('div', { class: 'empty' },
    el('div', { class: 'empty-ic' }, icon('plane', 22)),
    el('h2', { text: S.user ? 'Where to next?' : 'Sign in to search flights' }),
    el('p', { text: message || (S.user ? 'Choose your route and dates above, then compare fares from every source in one list.' : 'Searches, tracked fares and price alerts are tied to your account. Sign in or create a free account to get started.') }),
    S.user ? pop : el('button', { type: 'button', class: 'btn btn-coral', text: 'Sign in', onclick: () => openAuth('signin') })));
}
const sk = cls => el('i', { class: 'sk ' + cls });
function skeletonCard() {
  return el('div', { class: 'sk-card', 'aria-hidden': 'true' },
    el('div', { class: 'sk-main' },
      el('div', { class: 'sk-top' }, sk('sk-circle'), el('div', { class: 'sk-col' }, sk('w40'), sk('w25'))),
      el('div', { class: 'sk-leg' }, sk('h18'), sk('w100'), sk('h18')),
      el('div', { class: 'sk-chips' }, sk('w20'), sk('w25'), sk('w15'))),
    el('div', { class: 'sk-price' }, sk('w50 h22'), sk('w35'), sk('w100 h34')));
}
function renderLoading() {
  lockBehindFilters(false);
  announce('Searching all sources...');
  results().replaceChildren(
    el('div', { class: 'sk-head' }, el('p', { class: 'res-meta', text: 'Searching all sources...' }), el('button', { type: 'button', class: 'link-btn', text: 'Cancel', onclick: cancelSearch })),
    el('p', { class: 'slow-hint', id: 'slowHint', role: 'status' }),
    ...[1, 2, 3, 4].map(skeletonCard));
}
function cancelSearch() {
  abortSearch(); S.req++; S.q = null;
  renderEmpty('Search cancelled. Choose your route and dates above to try again.');
  form.searchBtn.focus();
  announce('Search cancelled.');
}
function renderError(msg) {
  lockBehindFilters(false);
  announce(`We could not complete that search. ${msg}`);
  results().replaceChildren(el('div', { class: 'empty' },
    el('h2', { text: 'We could not complete that search' }), el('p', { text: msg }),
    el('button', { type: 'button', class: 'btn btn-coral', text: 'Try again', onclick: () => { keepFocus(); runSearch({ reuseQuery: true, fresh: true }); } })));
}

function buildParams() {
  const q = S.q, f = S.f, p = new URLSearchParams();
  for (const k of ['origin', 'dest', 'date', 'trip_type', 'passengers', 'flex_days', 'cabin', 'return_date']) if (q[k] !== undefined) p.set(k, q[k]);
  p.set('currency', S.currency);
  p.set('sort', TABS.find(t => t[0] === S.tab)[2]);
  if (f.stops !== 'any') p.set('stops', f.stops);
  if (f.airlines) p.set('airlines', Array.from(f.airlines).join(','));
  if (f.maxPrice !== null) p.set('max_price', f.maxPrice);
  if (f.after > 0) p.set('dep_after', fmtHM(f.after));
  if (f.before < 1440) p.set('dep_before', fmtHM(f.before));
  return p;
}
const fmtHM = v => `${pad(Math.floor(v / 60))}:${pad(v % 60)}`;

/* ---- search lifecycle: one in-flight request at a time, aborted when superseded ---- */
const FILTER_DEBOUNCE = 250, SLOW_HINT_MS = 4000;
let filterTimer = 0, slowTimer = 0, searching = false;
const isPending = () => !!filterTimer || !!S.ctl;
function abortSearch() {
  if (S.ctl) { S.ctl.abort(); S.ctl = null; }
  clearTimeout(filterTimer); filterTimer = 0;
  clearSlowHint(); setSearching(false);
}
function scheduleRefilter() { // filter changes coalesce: many clicks, one request
  updateCount(); clearTimeout(filterTimer);
  filterTimer = setTimeout(() => { filterTimer = 0; runSearch({ keepFacets: true }); }, FILTER_DEBOUNCE);
  const m = $('.res-main'); if (m) m.classList.add('busy');
}
function setSearching(on) { // aria-disabled (not [disabled]) keeps keyboard focus on the button
  searching = on;
  const b = form.searchBtn; if (!b) return;
  b.classList.toggle('loading', on);
  b.setAttribute('aria-disabled', String(on)); b.setAttribute('aria-busy', String(on));
  b.lastElementChild.textContent = on ? 'Searching...' : 'Search flights';
}
function armSlowHint() {
  clearTimeout(slowTimer);
  slowTimer = setTimeout(() => { const n = $('#slowHint'); if (n) n.textContent = 'Checking airlines\u2026 this can take a few seconds'; }, SLOW_HINT_MS);
}
function clearSlowHint() { clearTimeout(slowTimer); const n = $('#slowHint'); if (n) n.textContent = ''; }

// Same ordering the server uses (query.py sort_flights): ties fall through to flight_id.
const usdOf = f => (f.price_cents !== undefined ? f.price_cents / 100 : f.price / (USD_PER[f.currency] || 1));
const SORT_KEYS = {
  price: f => [f.price],
  duration: f => [f.duration_min, f.price],
  best: f => [usdOf(f) + f.duration_min * 0.5 + f.stops * 40],
};
function sortFlights(arr, sortKey) {
  const key = SORT_KEYS[sortKey];
  return arr.map(f => [key(f), f]).sort(([ka, a], [kb, b]) => {
    for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
    return a.flight_id - b.flight_id;
  }).map(x => x[1]);
}
function withSort(d, tab) {
  const k = TABS.find(t => t[0] === tab)[2];
  const o = Object.assign({}, d, { flights: sortFlights(d.flights || [], k) });
  if (d.return_flights) o.return_flights = sortFlights(d.return_flights, k);
  return o;
}

async function runSearch(opts = {}) {
  const keep = !!opts.keepFacets;
  clearTimeout(filterTimer); filterTimer = 0;
  if (keep && S.q) { /* filters/sort change on the same query */ }
  else if (opts.reuseQuery && S.q) { S.f = freshFilters(); S.tab = 'best'; }
  else {
    const q = readForm();
    if (!q) return;
    q.note = opts.note;
    S.q = q; S.f = freshFilters(); S.tab = 'best';
  }
  S.page = { out: 20, ret: 20 };
  const key = buildParams().toString(), tab = S.tab;
  if (S.ctl) S.ctl.abort();
  S.ctl = null; clearSlowHint();
  const token = ++S.req;

  const finish = d => {
    if (tab !== S.tab) d = withSort(d, S.tab); // user switched tabs while this was in flight
    S.data = d;
    if (!keep) { adoptResolved(d); S.base = makeBase(d); renderShell(); }
    renderList();
    const n = (d.flights || []).length + (d.return_flights || []).length;
    announce(`${n ? `${plural(n, 'flight')} found` : 'No flights match'}.${!keep && S.q.note ? ` ${S.q.note}` : ''}`);
    if (!keep) results().scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  const hit = opts.fresh ? null : cacheGet(key);
  if (hit) { setSearching(false); finish(hit); return; }

  const ctl = S.ctl = new AbortController();
  if (keep) listLoading(); else { renderLoading(); setSearching(true); }
  armSlowHint();
  const t0 = performance.now();
  let d;
  try { d = await api('/api/search?' + key, { signal: ctl.signal }); }
  catch (e) {
    if ((e && e.name === 'AbortError') || token !== S.req) return; // superseded: the newer request owns the UI
    S.ctl = null; clearSlowHint(); setSearching(false);
    if (e.status === 401) {
      S.user = null; updateAuth(); renderEmpty();
      openAuth('signin', { reason: 'search', onSuccess: () => runSearch(opts) });
    } else if (e.status === 400 && !keep && showSearchProblem(e.message)) {
      S.q = null; renderEmpty('Check the airport above and try again.');
    } else renderError(e.message);
    return;
  }
  if (token !== S.req) return;
  S.ctl = null; clearSlowHint(); setSearching(false);
  cachePut(key, d);
  if (d && d.timing_ms !== undefined) console.debug(`[search] server ${d.timing_ms} ms, round trip ${Math.round(performance.now() - t0)} ms`);
  finish(d);
}

function makeBase(d) {
  const fl = [...(d.flights || []), ...(d.return_flights || [])]; // filters apply to both legs
  if (!fl.length) return { empty: true, airlines: [] };
  const minBy = (arr, k) => Math.min(...arr.map(f => f[k]));
  const m = { minPrice: minBy(fl, 'price'), maxPrice: Math.max(...fl.map(f => f.price)), airlines: Array.from(new Set(fl.map(f => f.airline))).sort(), stopsMin: {} };
  m.stopsMin.any = m.minPrice;
  for (const n of [0, 1]) { const g = fl.filter(f => f.stops <= n); m.stopsMin[n] = g.length ? minBy(g, 'price') : null; }
  return m;
}
function activeFilterCount() {
  const f = S.f; if (!f) return 0;
  return (f.stops !== 'any') + (f.airlines && S.base && f.airlines.size < S.base.airlines.length ? 1 : 0) + (f.maxPrice !== null) + (f.after > 0 || f.before < 1440 ? 1 : 0);
}

function renderShell() {
  const q = S.q;
  const meta = [q.return_date ? `${fmtShort(q.date)} – ${fmtShort(q.return_date)}` : fmtShort(q.date), plural(q.passengers, 'traveler'), CABINS[q.cabin] || q.cabin];
  if (q.flex_days) meta.push(`Flexible ±${q.flex_days} days`);
  const filtersBtn = el('button', { type: 'button', class: 'btn btn-outline btn-sm', id: 'filtersBtn', 'aria-expanded': 'false', 'aria-controls': 'filters', onclick: () => toggleFilters(true) }, icon('filter', 14), 'Filters', el('span', { id: 'filtersCount' }));
  results().replaceChildren(
    el('div', { class: 'res-eyebrow' }, q.origin.toUpperCase(), icon('arrow', 11, 2.6), el('span', { class: 'sr', text: ' to ' }), q.dest.toUpperCase()),
    el('h2', { class: 'res-title', text: `${q.originName || airportCity(q.origin)} to ${q.destName || airportCity(q.dest)}` }),
    el('p', { class: 'res-meta', text: meta.join(' · ') }),
    q.note ? el('div', { class: 'banner', style: 'margin-top:12px', text: q.note }) : '',
    el('div', { class: 'res-layout' },
      el('aside', { class: 'filters', id: 'filters', 'aria-label': 'Filters' }),
      el('div', { class: 'res-main' }, el('div', { class: 'mobile-bar' }, filtersBtn), el('p', { class: 'slow-hint', id: 'slowHint', role: 'status' }), el('div', { id: 'listWrap' }))),
  );
  renderFilters();
}

// On narrow screens the filters cover the whole page, so everything behind them is made inert.
const narrow = window.matchMedia('(max-width: 960px)');
function lockBehindFilters(on) {
  for (const s of ['.skip', '.topbar', '.hero', '.res-main', '.foot']) { const n = $(s); if (n) n.inert = on; }
}
function toggleFilters(open) {
  const a = $('#filters'); if (!a) return;
  a.classList.toggle('open', open);
  $('#filtersBtn').setAttribute('aria-expanded', String(open));
  if (open && narrow.matches) { a.setAttribute('role', 'dialog'); a.setAttribute('aria-modal', 'true'); }
  else { a.removeAttribute('role'); a.removeAttribute('aria-modal'); }
  lockBehindFilters(open && narrow.matches);
  if (open) $('.filters-close', a).focus(); else $('#filtersBtn').focus();
}
narrow.addEventListener('change', () => { if (!narrow.matches && $('#filters.open')) toggleFilters(false); });

function renderFilters() {
  const aside = $('#filters'), base = S.base, f = S.f, cur = S.currency;
  const refetch = scheduleRefilter;
  const group = (title, ...kids) => el('div', { class: 'f-group' }, el('h3', { text: title }), kids);

  const stopsOpts = [['any', 'Any stops'], ['0', 'Direct only'], ['1', 'Up to 1 stop']].map(([v, label]) => {
    const p = base && base.stopsMin ? base.stopsMin[v === 'any' ? 'any' : v] : null;
    return el('label', { class: 'opt' }, el('input', { type: 'radio', name: 'stops', value: v, checked: f.stops === v, onchange: () => { f.stops = v; refetch(); } }), label, p !== null && p !== undefined ? el('span', { class: 'opt-p', text: money(p, cur) }) : null);
  });

  const tA = el('b'), tB = el('b');
  const sa = el('input', { type: 'range', min: 0, max: 1440, step: 30, value: f.after, 'aria-label': 'Earliest departure' });
  const sb = el('input', { type: 'range', min: 0, max: 1440, step: 30, value: f.before, 'aria-label': 'Latest departure' });
  const paintT = () => { tA.textContent = fmtMin(Number(sa.value)); tB.textContent = Number(sb.value) >= 1440 ? '11:59 PM' : fmtMin(Number(sb.value)); };
  sa.addEventListener('input', () => { if (Number(sa.value) >= Number(sb.value)) sa.value = Number(sb.value) - 30; paintT(); });
  sb.addEventListener('input', () => { if (Number(sb.value) <= Number(sa.value)) sb.value = Number(sa.value) + 30; paintT(); });
  const commitT = () => { f.after = Number(sa.value); f.before = Number(sb.value); refetch(); };
  sa.addEventListener('change', commitT); sb.addEventListener('change', commitT);
  paintT();

  const airlines = (base && base.airlines || []).map(name => el('label', { class: 'opt' }, el('input', { type: 'checkbox', checked: !f.airlines || f.airlines.has(name), onchange: ev => {
    const set = f.airlines || new Set(base.airlines);
    if (ev.target.checked) set.add(name);
    else { if (set.size <= 1) { ev.target.checked = true; return; } set.delete(name); }
    f.airlines = set.size === base.airlines.length ? null : set; refetch();
  } }), name));

  let priceBlock = null;
  if (base && !base.empty && base.maxPrice > base.minPrice) {
    const lo = Math.floor(base.minPrice), hi = Math.ceil(base.maxPrice);
    const step = Math.max(1, Math.round((hi - lo) / 60));
    const top = lo + Math.ceil((hi - lo) / step) * step; // a range input only stops on whole steps from min
    const sp = el('input', { type: 'range', min: lo, max: top, step, value: f.maxPrice === null ? top : Math.min(f.maxPrice, top), 'aria-label': 'Maximum price' });
    const lab = el('b');
    const paint = () => { lab.textContent = Number(sp.value) >= hi ? 'No limit' : `Up to ${money(Number(sp.value), cur)}`; };
    sp.addEventListener('input', paint);
    sp.addEventListener('change', () => { f.maxPrice = Number(sp.value) >= hi ? null : Number(sp.value); refetch(); });
    paint();
    priceBlock = group('Max price', sp, el('div', { class: 'range-row' }, el('span', { text: money(lo, cur) }), lab, el('span', { text: money(hi, cur) })));
  }

  aside.replaceChildren(
    el('div', { class: 'filters-head' }, el('h2', { text: 'Filters' }),
      el('button', { type: 'button', class: 'link-btn', text: 'Reset', 'aria-label': 'Reset filters', onclick: () => { S.f = freshFilters(); renderFilters(); $('.filters-head .link-btn').focus(); updateCount(); runSearch({ keepFacets: true }); } }),
      el('button', { type: 'button', class: 'dlg-x filters-close', 'aria-label': 'Close filters', style: 'position:relative;top:0;right:0', onclick: () => toggleFilters(false) }, icon('x', 13, 2.6))),
    group('Stops', stopsOpts),
    group('Departure time', el('div', { class: 'range-row', style: 'margin:0 0 2px' }, el('span', { text: 'Earliest' }), tA), sa, el('div', { class: 'range-row' }, el('span', { text: 'Latest' }), tB), sb),
    group('Airlines', airlines),
    priceBlock,
    el('div', { class: 'filters-apply' }, el('button', { type: 'button', class: 'btn btn-coral btn-block', text: 'Show results', onclick: () => toggleFilters(false) })),
  );
  aside.onkeydown = e => { if (e.key === 'Escape' && aside.classList.contains('open')) toggleFilters(false); };
  updateCount();
}
function updateCount() {
  const n = activeFilterCount(), c = $('#filtersCount');
  if (c) c.textContent = n ? ` (${n})` : '';
}

function listLoading() { // previous results stay visible, dimmed, until the new ones land
  const w = $('#listWrap'); if (!w) return;
  w.setAttribute('aria-busy', 'true');
  w.parentNode.classList.add('busy');
}

function renderList() {
  const w = $('#listWrap'); if (!w) return;
  if (!isPending()) { w.removeAttribute('aria-busy'); w.parentNode.classList.remove('busy'); }
  const d = S.data;
  const fl = d.flights || [], rf = d.return_flights || [];
  const cur = S.currency;

  const shown = fl.length ? fl : rf; // the list on screen (filters applied), so the examples match the top card
  const total = fl.length + rf.length;
  const tabs = el('div', { class: 'tabs', role: 'group', 'aria-label': 'Sort flights' }, TABS.map(([key, label]) => {
    let small = null;
    if (key === 'cheapest' && shown.length) small = money(Math.min(...shown.map(x => x.price)), cur);
    if (key === 'fastest' && shown.length) small = fmtDur(Math.min(...shown.map(x => x.duration_min)));
    return el('button', { type: 'button', class: 'tab', 'aria-pressed': String(S.tab === key), onclick: () => { // data is already loaded: re-sort locally, no request
      if (S.tab === key) return;
      S.tab = key; S.page = { out: 20, ret: 20 }; S.data = withSort(S.data, key); renderList();
      const b = $$('.tab')[TABS.findIndex(t => t[0] === key)]; if (b) b.focus();
    } }, label, small ? el('small', { text: small }) : null);
  }));

  const ss = d.sourceStatus || [];
  const okN = ss.filter(s => s.ok).length, bad = ss.filter(s => !s.ok);
  const status = el('div', { class: 'status-row' });
  status.append(el('span', { class: 'status-ok' }, el('span', { class: 'dot' + (bad.length ? ' warn' : ''), 'aria-hidden': 'true' }), `Fares from ${okN} of ${plural(ss.length, 'source')} · recently fetched prices may be reused`));
  if (bad.length) {
    const list = el('ul', { class: 'src-list', id: 'srcList', hidden: true }, ss.map(s => el('li', null, el('span', { class: s.ok ? 's-ok' : 's-bad', text: s.ok ? 'OK' : 'Unavailable' }), el('span', { text: `${s.name}${s.ok ? ` (${plural(s.count || 0, 'flight')})` : ` - ${s.error || 'no response'}`}` }))));
    const warnBtn = el('button', { type: 'button', class: 'src-warn', 'aria-expanded': 'false', 'aria-controls': 'srcList', title: 'Unavailable: ' + bad.map(s => s.name).join(', '), onclick: () => { list.hidden = !list.hidden; warnBtn.setAttribute('aria-expanded', String(!list.hidden)); } },
      icon('info', 13), bad.length === 1 ? 'One source unavailable' : `${bad.length} sources unavailable`);
    status.append(warnBtn, list);
  }

  const parts = [
    el('div', { class: 'res-head' }, el('p', { class: 'count' }, el('b', { text: plural(total, 'flight') }), ' found'), tabs),
    status,
  ];
  if (ss.length && !okN) parts.push(el('div', { class: 'banner bad', role: 'alert', text: 'No source responded. Try again in a moment.' }));
  if (!total) {
    parts.push(el('div', { class: 'empty' }, el('h2', { text: 'No flights match' }),
      el('p', { text: activeFilterCount() ? 'Try loosening your filters, or choose different dates.' : 'No sources returned flights for this route and date. Try nearby dates or turn on flexible dates.' }),
      activeFilterCount() ? el('button', { type: 'button', class: 'btn btn-coral', text: 'Reset filters', onclick: () => { S.f = freshFilters(); renderFilters(); const h = $('.res-title'); h.tabIndex = -1; h.focus({ preventScroll: true }); runSearch({ keepFacets: true }); } }) : null));
  } else {
    const round = S.q.trip_type === 'round';
    const tags = computeTags(fl);
    if (round) parts.push(el('h3', { class: 'leg-head' }, 'Outbound', el('span', { text: `${S.q.origin} to ${S.q.dest} · ${fmtShort(S.q.date)}` })));
    if (!fl.length) parts.push(el('div', { class: 'empty' }, el('p', { text: activeFilterCount() ? 'No outbound flights match these filters.' : 'No outbound flights were found for this date.' })));
    parts.push(...fl.slice(0, S.page.out).map(f => flightCard(f, { tag: tags.get(f.flight_id), leg: round ? 'Outbound' : 'One way' })));
    if (fl.length > S.page.out) parts.push(moreBtn(fl.length - S.page.out, () => { S.page.out += 20; renderList(); }));
    if (round) {
      parts.push(el('h3', { class: 'leg-head' }, 'Return', el('span', { text: `${S.q.dest} to ${S.q.origin} · ${fmtShort(S.q.return_date)}` })));
      if (!rf.length) parts.push(el('div', { class: 'empty' }, el('p', { text: activeFilterCount() ? 'No return flights match these filters.' : 'No return flights were found for this date.' })));
      parts.push(...rf.slice(0, S.page.ret).map(f => flightCard(f, { leg: 'Return' })));
      if (rf.length > S.page.ret) parts.push(moreBtn(rf.length - S.page.ret, () => { S.page.ret += 20; renderList(); }));
    }
    parts.push(el('p', { class: 'fx-note', text: d.fx_disclaimer || '' }));
  }
  w.replaceChildren(...parts);
}
const moreBtn = (n, fn) => el('div', { style: 'text-align:center;margin:4px 0 14px' }, el('button', { type: 'button', class: 'btn btn-outline', text: `Show ${n} more`, onclick: e => {
  const row = e.currentTarget.parentNode, i = Array.from(row.parentNode.children).indexOf(row);
  fn(); // re-renders the list: move focus to the first newly shown flight
  const card = $('#listWrap').children[i], b = card && card.querySelector('button'); if (b) b.focus();
} }));

function computeTags(fl) {
  const tags = new Map();
  if (!fl.length) return tags;
  const minP = Math.min(...fl.map(f => f.price)), minD = Math.min(...fl.map(f => f.duration_min));
  const score = f => f.price / minP + f.duration_min / minD + 0.15 * f.stops;
  const ranked = fl.slice().sort((a, b) => score(a) - score(b));
  const best = S.tab === 'best' ? fl[0] : ranked[0];
  tags.set(best.flight_id, 'best');
  const cheap = fl.find(f => f.price === minP);
  if (cheap && !tags.has(cheap.flight_id)) tags.set(cheap.flight_id, 'cheap');
  const rec = ranked.find(f => !tags.has(f.flight_id));
  if (rec && fl.length > 2) tags.set(rec.flight_id, 'rec');
  return tags;
}

const badLogos = new Set(); // logo URLs that failed once: later cards go straight to initials (no flash, no repeat request)
const BADGE_COLORS = ['#1f4f95', '#2d5bb0', '#1d6f5d', '#8a3d73', '#b2562b', '#3b4a9c', '#17737f', '#6a4c93'];
function badge(name, small) {
  name = String(name || '?');
  let h = 0; for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const w = name.trim().split(/\s+/);
  const ini = (w.length > 1 ? w[0][0] + w[1][0] : name.slice(0, 2)).toUpperCase();
  return el('div', { class: 'badge' + (small ? ' sm' : ''), style: `background:${BADGE_COLORS[h % BADGE_COLORS.length]}`, 'aria-hidden': 'true', text: ini });
}
// Real airline logo on a white circle; same footprint as the initials badge, which it falls back to when the logo is missing or fails.
function airlineMark(name, logo, small) {
  const u = safeUrl(logo);
  if (!u || badLogos.has(u)) return badge(name, small);
  const px = small ? 14 : 20;
  const box = el('div', { class: 'badge logo' + (small ? ' sm' : '') },
    el('img', { onerror: () => { badLogos.add(u); box.replaceWith(badge(name, small)); }, src: u, alt: '', width: px, height: px, loading: 'lazy', decoding: 'async', referrerpolicy: 'no-referrer' }));
  return box;
}
const stopsText = n => (n === 0 ? 'Direct' : plural(n, 'stop'));

function flightCard(f, { tag, leg }) {
  const cur = f.currency || S.currency;
  const dayOff = Math.round((dateUTC(f.arrival) - dateUTC(f.departure)) / 864e5);
  const line = el('div', { class: 'leg-line' }, el('i'));
  for (let i = 1; i <= f.stops; i++) line.append(el('span', { class: 'stop-dot', style: `left:${Math.round(100 * i / (f.stops + 1))}%` }));
  const plane = icon('plane', 13, 2); plane.style.transform = 'rotate(45deg)';
  line.append(plane);

  const chips = [f.carry_on, f.cancellation, f.pets].filter(Boolean).map(t => el('span', { class: 'chip', text: t }));
  if (f.policy_unavailable || !chips.length) chips.splice(0, chips.length, el('span', { class: 'chip muted', text: 'Policy information unavailable' }));

  const detId = nid('hist');
  const hist = el('div', { id: detId, hidden: true });
  const who = `${f.airline} ${f.flight_num}`;
  const det = el('button', { type: 'button', class: 'det-btn', 'aria-expanded': 'false', 'aria-controls': detId, 'aria-label': `Details & price history, ${who}`, onclick: () => {
    const open = hist.hidden;
    hist.hidden = !open; det.setAttribute('aria-expanded', String(open)); label.textContent = open ? 'Hide details' : 'Details & price history'; det.setAttribute('aria-label', `${label.textContent}, ${who}`);
    if (open && !hist.dataset.loaded) { hist.dataset.loaded = '1'; loadHistory(f, hist); }
  } }, el('span', { text: 'Details & price history' }), icon('chev', 12, 2.6));
  const label = det.firstChild;

  const href = safeUrl(f.url);
  const provider = f.booking_available
    ? el('button', { type: 'button', class: 'btn btn-coral btn-provider', 'aria-haspopup': 'dialog', 'aria-label': `Go to provider for ${f.airline} ${f.flight_num}: choose where to book`, onclick: () => openBooking(f) }, 'Go to provider', icon('arrow', 13, 2.4))
    : href
    ? el('a', { class: 'btn btn-coral btn-provider', href, target: '_blank', rel: 'noopener noreferrer', 'aria-label': `Go to provider for ${f.airline} ${f.flight_num} (opens in a new tab)` }, 'Go to provider', icon('arrow', 13, 2.4))
    : el('span', { class: 'btn btn-outline btn-provider', 'aria-disabled': 'true', text: 'Link unavailable' });

  const fav = el('button', { type: 'button', class: 'heart', 'aria-pressed': String(S.favs.has(f.flight_id)), 'aria-label': `Save ${f.airline} ${f.flight_num}`, onclick: () => {
    if (S.favs.has(f.flight_id)) S.favs.delete(f.flight_id); else S.favs.add(f.flight_id);
    store.set('ff.favs', Array.from(S.favs)); fav.setAttribute('aria-pressed', String(S.favs.has(f.flight_id)));
  } }, icon('heart', 14));

  const tagText = { best: 'Best overall', cheap: 'Cheapest', rec: 'Recommended' };
  const priceLabel = leg === 'One way' ? 'One way from' : `${leg} fare from`;
  return el('article', { class: 'card', 'aria-label': `${f.airline} ${f.flight_num}, ${money(f.price, cur)}` },
    el('div', { class: 'card-main' },
      el('div', { class: 'card-top' }, airlineMark(f.airline, f.airline_logo),
        el('div', null, el('div', { class: 'al-name', text: f.airline }), el('div', { class: 'al-sub', text: `${leg} · ${CABINS[f.cabin] || f.cabin}` })), fav),
      el('div', { class: 'leg' },
        el('div', null, el('div', { class: 'leg-t', text: fmtTime(f.departure) }), el('div', { class: 'leg-ap', text: f.origin })),
        el('div', { class: 'leg-mid' }, el('div', { class: 'leg-dur', text: fmtDur(f.duration_min) }), line, el('div', { class: 'leg-stops', text: `${stopsText(f.stops)} · ${f.flight_num}` })),
        el('div', { class: 'leg-arr' }, el('div', { class: 'leg-t' }, fmtTime(f.arrival), dayOff > 0 ? el('sup', { text: `+${dayOff}` }) : null), el('div', { class: 'leg-ap', text: f.dest }))),
      el('div', { class: 'chips' }, chips),
      el('div', { class: 'card-foot' }, det, el('button', { type: 'button', class: 'rep-btn', 'aria-label': `Report ${who}`, onclick: () => openReport(f) }, icon('flag', 12), 'Report')),
      hist),
    el('div', { class: 'price-panel' },
      tag ? el('span', { class: `tag ${tag}`, text: tagText[tag] }) : null,
      el('div', { class: 'price-from', text: priceLabel }),
      el('div', { class: 'price', text: money(f.price, cur) }),
      el('div', { class: 'price-per', text: 'per traveler' }),
      S.q && S.q.passengers > 1 ? el('div', { class: 'price-total', text: `${money(f.total_price, cur, 0.005 * S.q.passengers + 1e-6)} total` }) : null,
      provider,
      el('button', { type: 'button', class: 'btn btn-outline btn-track', 'aria-label': `Track price, ${who}`, onclick: () => openTrack(f) }, icon('bell', 12), 'Track price'),
      f.website ? el('div', { class: 'via', text: `via ${f.website}` }) : null));
}

async function loadHistory(f, box) {
  box.replaceChildren(el('div', { class: 'hist' }, el('p', { class: 'hist-empty', role: 'status', text: 'Loading price history...' })));
  try {
    const d = await api(`/api/flights/${f.flight_id}/history?days=7`);
    const days = (d.daily || []).slice(-7);
    const cur = S.currency, rate = (USD_PER[cur] || 1) / USD_PER.USD;
    const air = el('div', { class: 'det-air' }, airlineMark(f.airline, f.airline_logo, true),
      el('span', { text: `${f.airline}${f.airline_iata ? ` (${f.airline_iata})` : ''} · flight ${f.flight_num}` }));
    const head = el('div', { class: 'hist-head' }, el('b', null, icon('history', 15, 1.8), '7-day price history'),
      d.points && d.points.length ? el('span', { text: `Updated ${ago(Math.max(...d.points.map(p => p.ts)))}` }) : null);
    const note = el('p', { class: 'hist-note', text: `Prices shown in ${cur}. Currency conversions are estimates and may vary at checkout.` });
    if (!days.length) { box.replaceChildren(el('div', { class: 'hist' }, air, head, el('p', { class: 'hist-empty', text: 'No price history has been recorded for this flight yet.' }))); return; }
    const vals = days.map(x => x.price * rate), lo = Math.min(...vals), hi = Math.max(...vals);
    const bars = el('div', { class: 'bars', role: 'list' }), lbls = el('div', { class: 'bar-lbls', 'aria-hidden': 'true' });
    const pickedDay = el('p', { class: 'hist-note picked', 'aria-hidden': 'true' }); // screen readers get the bar's own label
    days.forEach((x, i) => {
      const pct = hi === lo ? 70 : 38 + 62 * (vals[i] - lo) / (hi - lo);
      const last = i === days.length - 1;
      const wd = DAYS[new Date(dateUTC(x.date)).getUTCDay()];
      const text = `${fmtShort(x.date)}: ${money(vals[i], cur)}`, show = () => { pickedDay.textContent = text; };
      bars.append(el('div', { class: 'bar' + (last ? ' last' : ''), role: 'listitem', tabindex: '0', style: `height:${pct}%`, title: text, 'aria-label': `${text}${last ? ' (latest)' : ''}`, onclick: show, onfocus: show }));
      lbls.append(el('span', { class: last ? 'last' : '', text: last ? money(vals[i], cur) : wd }));
    });
    box.replaceChildren(el('div', { class: 'hist' }, air, head, bars, lbls, pickedDay, note));
  } catch (e) {
    if (e.status === 401) { S.user = null; updateAuth(); }
    box.replaceChildren(el('div', { class: 'hist' }, el('p', { class: 'hist-empty', role: 'alert', text: e.message })));
    delete box.dataset.loaded;
  }
}

/* ============================== booking options ============================== */
// "Go to provider" on flights with booking_available: the airline website is shown at once, exact options
// (GET /api/flights/<id>/booking) stream in above it. POST options open the server's auto-submit page.
const BOOKING_TTL = 60000;
function openBooking(f) {
  const airHref = safeUrl(f.url);
  const ctl = new AbortController();
  const dialog = openModal({ onClose: () => ctl.abort() });
  dialog.classList.add('book');
  const cur = f.currency || S.currency;
  const pax = (S.q && S.q.passengers) || 1;
  const priceNote = pax > 1 ? `total for ${pax} travelers` : 'per traveler';
  const base = `/api/flights/${encodeURIComponent(f.flight_id)}/booking`, cacheKey = `${f.flight_id}|${pax}|${cur}`;
  dlgHead(dialog, { ic: 'plane', eyebrow: `${f.airline} ${f.flight_num} \u00b7 ${f.origin} to ${f.dest}`, title: 'Book with', desc: 'Choose where to book this fare. Provider prices can differ slightly from what is shown here.' });

  const list = el('ul', { class: 'book-list' });
  const status = el('p', { class: 'book-note', role: 'status' });
  const link = (href, label, aria, primary) => el('a', { class: 'btn btn-sm ' + (primary ? 'btn-coral' : 'btn-outline'), href, target: '_blank', rel: 'noopener noreferrer', 'aria-label': aria }, label);
  const airRow = el('li', { class: 'book-row alt' },
    el('div', { class: 'bk-main' }, el('b', { text: 'Airline website' }), el('span', { class: 'bk-sub', text: airHref ? `${f.airline} \u00b7 ${new URL(airHref).hostname.replace(/^www\./, '')}` : 'Link unavailable' })),
    airHref ? link(airHref, 'Open', `Open the ${f.airline} website (opens in a new tab)`, false) : el('span', { class: 'bk-sub', text: 'Unavailable' }));
  const loadRow = el('li', { class: 'book-row sk-row', 'aria-hidden': 'true' }, el('div', { class: 'bk-main' }, sk('w50'), sk('w35')), sk('w20 h30'));
  list.append(loadRow, airRow);
  dialog.append(status, list);

  const render = options => {
    loadRow.remove();
    const prices = options.map(o => o.price).filter(v => typeof v === 'number');
    const low = options.length > 1 && prices.length ? Math.min(...prices) : null;
    options.forEach((o, i) => {
      const name = String(o.provider || 'Provider');
      const direct = o.method !== 'POST' && safeUrl(o.url);
      const href = direct || `${base}/go?option=${i}&passengers=${pax}`;
      const oc = o.currency || cur;
      list.insertBefore(el('li', { class: 'book-row' },
        el('div', { class: 'bk-main' }, el('b', { text: name }), low !== null && o.price === low ? el('span', { class: 'bk-tag', text: 'Lowest price' }) : null),
        typeof o.price === 'number' ? el('span', { class: 'bk-price' }, money(o.price, oc), el('small', { text: priceNote })) : null,
        link(href, 'Continue', `Continue to ${name} (opens in a new tab)`, true)), airRow);
    });
    status.textContent = options.length ? `${plural(options.length, 'booking option')} found.` : 'No exact booking options found. Use the airline website below.';
  };

  const cached = bookingCache.get(cacheKey);
  if (cached && Date.now() - cached.t < BOOKING_TTL) render(cached.options);
  else {
    status.textContent = 'Looking for exact booking options...';
    api(`${base}?passengers=${pax}&currency=${cur}`, { signal: ctl.signal }).then(d => {
      const options = (Array.isArray(d) ? d : (d && d.options) || []).filter(o => o && typeof o === 'object');
      bookingCache.set(cacheKey, { t: Date.now(), options });
      if (modal && modal.dialog === dialog) render(options);
    }).catch(e => {
      if (e && e.name === 'AbortError') return;
      if (e.status === 401) { closeModal(true); needLogin(() => openBooking(f)); return; }
      if (!(modal && modal.dialog === dialog)) return;
      loadRow.remove();
      status.textContent = 'Could not load booking options. You can still use the airline website below.';
    });
  }
  const first = $('a.btn', dialog);
  (first || $('.dlg-x', dialog)).focus();
}

/* ============================== track + report ============================== */
function needLogin(retry) { S.user = null; updateAuth(); openAuth('signin', { reason: 'action', onSuccess: retry }); }

const stopsLimit = n => (n === 0 ? 'direct only' : `up to ${plural(n, 'stop')}`);
const fmtDay = s => `${DAYS[new Date(dateUTC(s)).getUTCDay()]}, ${fmtShort(s)}`;

function openTrack(f) {
  if (!S.user) return needLogin(() => openTrack(f));
  const dialog = openModal();
  const usd = f.price / (USD_PER[f.currency || S.currency] || 1);
  const day = f.departure.slice(0, 10);
  const target = inp({ type: 'number', min: 1, step: 1, inputmode: 'numeric', required: true, value: Math.max(1, Math.floor(usd * 0.92 / 10) * 10 || Math.floor(usd)) });
  const radio = (value, checked) => el('input', { type: 'radio', name: 'trackScope', value, checked });
  const one = radio('flight', true), route = radio('route', false);
  const choice = (input, title, detail) => el('label', { class: 'choice' }, input, el('span', null, el('b', { text: title }), el('small', { text: detail })));
  const msg = el('div', { class: 'dlg-msg err', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Create price alert');
  dlgHead(dialog, { ic: 'bell', eyebrow: 'Price notification', title: 'Track this fare', desc: `We'll email you once when the price drops to or below your target.` });
  dialog.append(el('form', { class: 'dlg-form', novalidate: true, onsubmit: async e => {
    e.preventDefault(); msg.hidden = true;
    const v = Number(target.value);
    if (!(v > 0)) { target.setAttribute('aria-invalid', 'true'); msg.textContent = 'Enter a target price above 0.'; msg.hidden = false; return; }
    go.disabled = true; go.replaceChildren(el('span', { class: 'spinner' }));
    const q = S.q || {}, single = one.checked;
    const body = { max_price: v, passengers: q.passengers || 1 };
    if (single) body.flight_id = f.flight_id;
    else Object.assign(body, { origin: f.origin, dest: f.dest, date_from: day, date_to: day, max_stops: f.stops, cabin: f.cabin });
    try {
      await api('/api/saved-searches', { method: 'POST', body });
      closeModal();
      const what = single ? `${f.airline} ${f.flight_num} on ${fmtShort(day)}` : `${f.origin} to ${f.dest} on ${fmtShort(day)}`;
      toast(`Price alert created for ${what} at ${money(v, 'USD')} or less per traveler.`, { action: { label: 'View', fn: () => navigate('saved') } });
    } catch (er) {
      if (er.status === 401) { closeModal(true); return needLogin(() => openTrack(f)); }
      idle(go, 'Create price alert'); msg.textContent = er.message; msg.hidden = false;
    }
  } }, el('fieldset', { class: 'choices' }, el('legend', { class: 'lbl', text: 'What should we watch?' }),
    choice(one, 'This flight only', `${f.airline} ${f.flight_num} \u00b7 ${fmtDay(day)}, ${fmtTime(f.departure)}`),
    choice(route, 'Any flight on this route that day', `${f.origin} to ${f.dest} \u00b7 ${CABINS[f.cabin] || f.cabin}, ${stopsLimit(f.stops)}`)),
  labeled('Target price per traveler (USD)', target), msg, go));
  target.focus(); target.select();
}

// "Track a route": a price alert that does not start from a search result.
function airportInput(id, label, status) {
  const input = inp({ id, type: 'text', role: 'combobox', 'aria-autocomplete': 'list', 'aria-haspopup': 'listbox', 'aria-expanded': 'false', 'aria-controls': `${id}List`, autocomplete: 'off', autocapitalize: 'off', autocorrect: 'off', spellcheck: 'false', placeholder: 'City or code', required: true });
  const root = el('div', { class: 'ac' },
    el('label', { class: 'lbl', for: id, text: label }), input,
    el('input', { type: 'hidden', id: `${id}Code` }),
    el('ul', { class: 'ac-list', id: `${id}List`, role: 'listbox', 'aria-label': `${label} airport suggestions`, hidden: true }),
    el('p', { class: 'ac-err', id: `${id}Err`, role: 'alert', hidden: true }));
  return { root, field: new AirportField(id, root, status) };
}

function openTrackRoute() {
  if (!S.user) return needLogin(() => { loadSaved(); openTrackRoute(); });
  const dialog = openModal();
  dialog.classList.add('lg');
  const status = el('div', { class: 'sr', role: 'status', 'aria-live': 'polite' });
  const from = airportInput('trOrigin', 'From', status), to = airportInput('trDest', 'To', status);
  const O = from.field, D = to.field;
  O.next = D;
  const today = isoDate(new Date());
  const target = inp({ type: 'number', min: 1, step: 1, inputmode: 'numeric', required: true, placeholder: 'e.g. 450' });
  const dateFrom = inp({ type: 'date', min: today }), dateTo = inp({ type: 'date', min: today });
  dateFrom.addEventListener('change', () => { dateTo.min = dateFrom.value || today; });
  const airline = inp({ type: 'text', placeholder: 'Any airline (name as shown in results)', autocomplete: 'off', maxlength: 80 });
  const stops = el('select', { class: 'inp' }, el('option', { value: '', text: 'Any' }), [0, 1, 2].map(n => el('option', { value: n, text: n === 0 ? 'Direct only' : `Up to ${plural(n, 'stop')}` })));
  const cabin = el('select', { class: 'inp' }, Object.entries(CABINS).map(([v, t]) => el('option', { value: v, text: t })));
  const msg = el('div', { class: 'dlg-msg err', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Create price alert');
  const fail = (text, input) => { msg.textContent = text; msg.hidden = false; if (input) { input.setAttribute('aria-invalid', 'true'); input.focus(); } };
  dlgHead(dialog, { ic: 'bell', eyebrow: 'Price notification', title: 'Track a route', desc: `Any matching flight can trigger the alert. We'll email you once when a price drops to or below your target.` });
  dialog.append(el('form', { class: 'dlg-form', novalidate: true,
    oninput: e => { msg.hidden = true; if (e.target !== O.input && e.target !== D.input) e.target.removeAttribute('aria-invalid'); },
    onsubmit: async e => {
      e.preventDefault(); msg.hidden = true; O.clearError(); D.clearError();
      const origin = airportValue(O), dest = airportValue(D), v = Number(target.value);
      if (!origin) { O.showError('Choose where you are flying from.'); return O.input.focus(); }
      if (!dest) { D.showError('Choose where you are flying to.'); return D.input.focus(); }
      if (origin.toUpperCase() === dest.toUpperCase()) { D.showError('Origin and destination must be different airports.'); return D.input.focus(); }
      if (!(v > 0)) return fail('Enter a target price above 0.', target);
      if (dateFrom.value && dateTo.value && dateFrom.value > dateTo.value) return fail('The latest date must be on or after the earliest date.', dateTo);
      go.disabled = true; go.replaceChildren(el('span', { class: 'spinner' }));
      const body = { origin, dest, max_price: v, cabin: cabin.value };
      if (dateFrom.value) body.date_from = dateFrom.value;
      if (dateTo.value) body.date_to = dateTo.value;
      if (airline.value.trim()) body.airline = airline.value.trim();
      if (stops.value !== '') body.max_stops = Number(stops.value);
      try {
        const d = await api('/api/saved-searches', { method: 'POST', body });
        closeModal(true);
        const s = (d && d.search) || body;
        toast(`Price alert created for ${s.origin} to ${s.dest} at ${money(v, 'USD')} or less per traveler.`);
        await loadSaved();
        const again = $('#trackRouteBtn'); if (again) again.focus();
      } catch (er) {
        if (er.status === 401) { closeModal(true); return needLogin(() => { loadSaved(); openTrackRoute(); }); }
        idle(go, 'Create price alert');
        // a message quoting what was typed in an airport box belongs under that box
        const bad = [O, D].find(a => !a.code && er.message.includes(`'${a.input.value.trim().slice(0, 40)}'`));
        if (bad) { bad.showError(er.message); bad.input.focus(); } else fail(er.message, er.message.includes('an airline called') ? airline : null);
      }
    } },
  el('div', { class: 'row-2 pair' }, from.root, to.root),
  labeled('Target price per traveler (USD)', target),
  el('div', { class: 'dlg-or', text: 'optional filters' }),
  el('div', { class: 'row-2' }, labeled('Earliest date', dateFrom), labeled('Latest date', dateTo)),
  el('p', { class: 'book-note', text: 'With live flight data, automatic checks only look at the earliest date (today if blank).' }),
  labeled('Airline', airline),
  el('div', { class: 'row-2' }, labeled('Max stops', stops), labeled('Cabin', cabin)),
  msg, go, status));
  O.quiet = true; O.input.focus(); // do not open the suggestion list over the form before the user asks
}

const REASONS = ['Incorrect price', 'Flight no longer available', 'Wrong times or airline', 'Wrong baggage or policy info', 'Broken provider link', 'Other'];
function openReport(f) {
  if (!S.user) return needLogin(() => openReport(f));
  const dialog = openModal();
  const reason = el('select', { class: 'inp' }, el('option', { value: '', text: 'Select a reason' }), REASONS.map(r => el('option', { value: r, text: r })));
  const details = el('textarea', { class: 'inp', placeholder: 'Share anything that may help our review', maxlength: 400 });
  const msg = el('div', { class: 'dlg-msg err', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Submit report');
  dlgHead(dialog, { ic: 'flag', amber: true, eyebrow: 'Listing quality', title: 'Report invalid information', desc: 'Tell us what looks incorrect. An administrator will review this listing.' });
  dialog.append(el('form', { class: 'dlg-form', novalidate: true, onsubmit: async e => {
    e.preventDefault(); msg.hidden = true;
    go.disabled = true; go.replaceChildren(el('span', { class: 'spinner' }));
    const text = [reason.value, details.value.trim()].filter(Boolean).join(': ');
    try {
      const d = await api('/api/reports', { method: 'POST', body: { flight_id: f.flight_id, reason: text } });
      closeModal();
      toast(d && d.duplicate ? 'You already reported this listing. It is still under review.' : 'Thanks. An administrator will review this listing.');
    } catch (er) {
      if (er.status === 401) { closeModal(true); return needLogin(() => openReport(f)); }
      idle(go, 'Submit report'); msg.textContent = er.message; msg.hidden = false;
    }
  } }, labeled('Reason', reason), labeled('Additional details', details), msg, go));
  reason.focus();
}

/* ============================== saved searches ============================== */
function signInPanel(text, retry) {
  return el('div', { class: 'empty' }, el('div', { class: 'empty-ic' }, icon('bell', 22)), el('h2', { text: 'Sign in to continue' }), el('p', { text }),
    el('button', { type: 'button', class: 'btn btn-coral', text: 'Sign in', onclick: () => openAuth('signin', { reason: 'action', onSuccess: retry }) }));
}
async function loadSaved() {
  const body = $('#savedBody'), hist = S.view === 'history';
  $('#savedEyebrow').textContent = hist ? 'Tracked fares' : 'Price alerts';
  $('#savedTitle').textContent = hist ? 'Price history' : 'Saved searches';
  $('#savedSub').textContent = hist ? 'Routes you track. Open any route to see current fares and each flight’s 7-day price history.' : 'Fares you are tracking. We email you once when the price drops to or below your target.';
  if (!S.user) { body.replaceChildren(signInPanel('Your saved searches and price alerts live in your account.', loadSaved)); return; }
  body.replaceChildren(el('div', { class: 'skeleton', style: 'height:90px' }));
  let d;
  try { d = await api('/api/saved-searches'); }
  catch (e) {
    if (e.status === 401) { S.user = null; updateAuth(); body.replaceChildren(signInPanel('Your session expired. Sign in again to see your saved searches.', loadSaved)); }
    else body.replaceChildren(el('div', { class: 'banner bad', role: 'alert', text: e.message }));
    return;
  }
  const list = d.searches || [];
  const trackBtn = () => el('button', { type: 'button', class: 'btn btn-coral', id: 'trackRouteBtn', 'aria-haspopup': 'dialog', onclick: openTrackRoute }, icon('plus', 14, 2.6), 'Track a route');
  if (!list.length) {
    body.replaceChildren(el('div', { class: 'empty' }, el('div', { class: 'empty-ic' }, icon('bell', 22)), el('h2', { text: 'No saved searches yet' }),
      el('p', { text: 'Track a route here, or search for a flight and choose "Track price". We email you when the fare drops.' }),
      el('div', { class: 'empty-acts' }, trackBtn(), el('button', { type: 'button', class: 'btn btn-outline', text: 'Search flights', onclick: () => { navigate('flights'); $('#main').focus({ preventScroll: true }); } }))));
    return;
  }
  body.replaceChildren(el('div', { class: 'toolbar' }, el('span', { class: 'count', id: 'savedCount', text: savedCount(list.length) }), trackBtn()),
    ...list.map(s => savedCard(s, hist)));
}
const savedCount = n => `${n} saved ${n === 1 ? 'search' : 'searches'}`;
// What the alert watches: one stored flight, or whatever matches the route.
function savedWatch(s, single) {
  const f = s.flight;
  return el('div', { class: 's-watch' },
    el('span', { class: 'pill ' + (single ? 'one' : 'route'), text: single ? 'One flight' : 'Route' }),
    !single ? el('span', { text: 'Any matching flight on this route' })
      : !f ? el('span', { text: 'Flight details are no longer available' })
      : [airlineMark(f.airline, f.airline_logo || s.airline_logo, true), el('b', { text: `${f.airline} ${f.flight_num}` }),
        el('span', { text: `${fmtDay(f.departure)}, ${fmtTime(f.departure)}` }),
        f.available === false ? el('b', { class: 's-gone', text: 'No longer available: this listing was removed, so this alert cannot fire.' }) : null]);
}
// The day "Search route" looks at. When the saved one cannot be used, the note says what is searched instead.
function savedDate(s) {
  const today = isoDate(new Date()), usual = isoDate(addDays(new Date(), 14));
  if (s.date_from && s.date_from >= today) return { date: s.date_from };
  const open = !!s.date_to && s.date_to >= today; // the saved window has not closed yet
  const date = !open ? usual : s.date_from ? today : usual < s.date_to ? usual : s.date_to;
  const why = !open && (s.date_from || s.date_to) ? 'The saved date has passed' : s.date_from ? 'The saved start date has passed' : open ? 'No start date was saved' : 'No date was saved';
  return { date, note: `${why}, so these are fares for ${fmtDay(date)}. Change the date above to see another day.` };
}
function savedCard(s, hist) {
  const chips = [];
  const single = s.flight_id !== null && s.flight_id !== undefined;
  const subject = single && s.flight ? `${s.flight.airline} ${s.flight.flight_num}, ${s.origin} to ${s.dest}` : `${s.origin} to ${s.dest}`;
  if (!single) { // one tracked flight already fixes date, airline and stops
    const a = s.date_from, b = s.date_to;
    chips.push(a && b ? (a === b ? fmtShort(a) : `${fmtShort(a)} – ${fmtShort(b)}`) : a ? `From ${fmtShort(a)}` : b ? `Until ${fmtShort(b)}` : 'Any date');
    chips.push(s.airline ? { air: true } : 'Any airline');
    chips.push(s.max_stops === null || s.max_stops === undefined ? 'Any stops' : s.max_stops === 0 ? 'Direct only' : `Up to ${plural(s.max_stops, 'stop')}`);
  }
  if (s.cabin) chips.push(CABINS[s.cabin] || s.cabin);
  if (s.passengers) chips.push(plural(s.passengers, 'traveler'));
  chips.push('One way'); // an alert watches one direction
  const card = el('div', { class: 's-card' + (s.active ? '' : ' off') });
  const sw = el('button', { type: 'button', class: 'switch', role: 'switch', 'aria-checked': String(!!s.active), 'aria-label': `Alerts for ${subject}`, onclick: async () => {
    sw.disabled = true;
    try { const r = await api(`/api/saved-searches/${s.search_id}`, { method: 'PATCH', body: { active: !s.active } }); Object.assign(s, r.search || { active: !s.active }); const next = savedCard(s, hist); card.replaceWith(next); $('.switch', next).focus(); }
    catch (e) { sw.disabled = false; sw.focus(); toast(e.message, { kind: 'bad' }); }
  } }, el('span', { class: 'trk' }), el('span', { text: s.active ? 'Active' : 'Paused' }));
  let armed = false, timer;
  const armDel = on => { armed = on; del.textContent = on ? 'Confirm delete' : 'Delete'; del.setAttribute('aria-label', `${del.textContent} saved search ${subject}`); };
  const del = el('button', { type: 'button', class: 'btn btn-danger btn-sm', text: 'Delete', 'aria-label': `Delete saved search ${subject}`, onclick: async () => {
    if (!armed) { armDel(true); announce('Press again to confirm delete.'); timer = setTimeout(() => armDel(false), 4000); return; }
    clearTimeout(timer); del.disabled = true;
    try {
      await api(`/api/saved-searches/${s.search_id}`, { method: 'DELETE' });
      const near = card.nextElementSibling || card.previousElementSibling;
      card.remove(); toast('Saved search deleted.');
      const left = $$('.s-card', $('#savedBody')).length;
      if (!left) await loadSaved(); else $('#savedCount').textContent = savedCount(left);
      const next = left && near ? $('.switch', near) : $('#trackRouteBtn'); if (next) next.focus();
    } catch (e) { del.disabled = false; del.focus(); toast(e.message, { kind: 'bad' }); }
  } });
  const runIt = el('button', { type: 'button', class: 'btn btn-outline btn-sm', text: hist ? 'View fares & history' : 'Search route', 'aria-label': `${hist ? 'View fares & history' : 'Search route'}, ${subject}`, onclick: () => {
    const { date, note } = savedDate(s);
    fillForm({ origin: s.origin, dest: s.dest, date, trip_type: 'oneway', cabin: s.cabin, passengers: s.passengers });
    navigate('flights'); setTimeout(keepFocus); runSearch({ note }); // the view switches on hashchange, after this click
  } });
  card.append(
    el('div', null,
      el('h2', { class: 's-route' }, s.origin, icon('arrow', 15, 2.4), el('span', { class: 'sr', text: ' to ' }), s.dest, el('span', { class: 'res-meta', style: 'margin:0 0 0 4px;font-weight:600', text: `${airportCity(s.origin)} to ${airportCity(s.dest)}` })),
      savedWatch(s, single),
      el('div', { class: 's-meta' }, chips.map(c => (c.air ? el('span', { class: 'chip chip-air' }, airlineMark(s.airline, s.airline_logo, true), s.airline) : el('span', { class: 'chip', text: c })))),
      el('div', { class: 's-target' }, single ? 'Alert when this flight is ' : 'Alert when the price is ', el('b', { text: `${money(s.max_price, 'USD')} or less` }), ' per traveler (USD)')),
    el('div', { class: 's-actions' }, sw, runIt, del));
  return card;
}

/* ============================== admin ============================== */
function adminTabs() {
  const mk = (key, label) => el('button', { type: 'button', class: 'tab', 'aria-pressed': String(S.admin.tab === key), onclick: () => { S.admin.tab = key; loadAdmin(); $('.atabs [aria-pressed="true"]').focus(); } }, label);
  return el('div', { class: 'atabs', role: 'group', 'aria-label': 'Admin sections' }, mk('reports', 'Reports'), mk('flights', 'Flights & price records'));
}
async function loadAdmin() {
  const body = $('#adminBody');
  if (!(S.user && S.user.role === 'admin')) { body.replaceChildren(el('div', { class: 'banner bad', text: 'Administrator access required.' })); return; }
  body.replaceChildren(adminTabs(), el('div', { id: 'adminPane' }, el('div', { class: 'skeleton', style: 'height:120px' })));
  try { await (S.admin.tab === 'reports' ? adminReports() : adminFlights()); }
  catch (e) {
    if (e.status === 401 || e.status === 403) { S.user = e.status === 401 ? null : S.user; updateAuth(); }
    $('#adminPane').replaceChildren(el('div', { class: 'banner bad', role: 'alert', text: e.message }));
  }
}
const flightCell = r => el('td', null, el('div', { class: 'cell-air' }, airlineMark(r.airline, r.airline_logo, true),
  el('div', null, el('b', { text: `${r.airline} ${r.flight_num}` }), el('div', { class: 'sub-line', text: `${r.origin} to ${r.dest} · ${fmtTs(r.d_ts)}` }))));

async function adminReports() {
  const d = await api('/api/admin/reports' + (S.admin.status === 'all' ? '' : `?status=${S.admin.status}`));
  const rows = d.reports || [];
  const refocus = async () => { await loadAdmin(); const s = $('#adminPane select'); if (s) s.focus(); }; // the pane is rebuilt
  const sel = el('select', { class: 'sel', 'aria-label': 'Filter by status', onchange: () => { S.admin.status = sel.value; refocus(); } },
    ['open', 'dismissed', 'removed', 'all'].map(v => el('option', { value: v, text: v[0].toUpperCase() + v.slice(1), selected: S.admin.status === v })));
  const act = async (r, action, btn) => {
    btn.disabled = true;
    try { await api(`/api/admin/reports/${r.report_id}`, { method: 'POST', body: { action } }); toast(action === 'remove' ? 'Listing removed from search results.' : 'Report dismissed.'); refocus(); }
    catch (e) { btn.disabled = false; toast(e.message, { kind: 'bad' }); }
  };
  const table = rows.length ? el('div', { class: 'table-wrap' }, el('table', { class: 'tbl' },
    el('thead', null, el('tr', null, ['Report', 'Flight', 'Reporter', 'Reason', 'Reported', 'Status', 'Actions'].map(h => el('th', { scope: 'col', text: h })))),
    el('tbody', null, rows.map(r => {
      const dis = el('button', { type: 'button', class: 'btn btn-outline btn-sm', text: 'Dismiss', 'aria-label': `Dismiss report #${r.report_id}`, onclick: () => act(r, 'dismiss', dis) });
      const rem = el('button', { type: 'button', class: 'btn btn-danger btn-sm', text: 'Remove listing', 'aria-label': `Remove listing, report #${r.report_id}`, onclick: () => act(r, 'remove', rem) });
      return el('tr', null, el('td', { text: `#${r.report_id}` }), flightCell(r), el('td', { text: r.reporter || '-' }), el('td', { text: r.reason || 'No reason given' }),
        el('td', { text: fmtLocalTs(r.ts) }), el('td', null, el('span', { class: `pill ${r.status}`, text: r.status }), r.hidden ? el('div', { class: 'sub-line', text: 'Listing hidden' }) : null),
        el('td', null, r.status === 'open' ? el('div', { class: 'acts' }, dis, rem) : '-'));
    })))) : el('div', { class: 'empty' }, el('h2', { text: 'No reports here' }), el('p', { text: 'Nothing to review for this filter.' }));
  $('#adminPane').replaceChildren(el('div', { class: 'toolbar' }, sel, el('span', { class: 'count', text: plural(rows.length, 'report') })), table);
}

async function adminFlights() {
  const d = await api('/api/admin/flights');
  let rows = d.flights || [];
  const q = el('input', { class: 'inp', type: 'search', placeholder: 'Filter by airline, flight number or route', 'aria-label': 'Filter flights', style: 'max-width:340px' });
  const tbody = el('tbody');
  const paint = () => {
    const t = q.value.trim().toLowerCase();
    const vis = rows.filter(r => !t || `${r.airline} ${r.flight_num} ${r.origin} ${r.dest}`.toLowerCase().includes(t));
    tbody.replaceChildren(...vis.map(adminFlightRow));
    cnt.textContent = plural(vis.length, 'flight');
  };
  const adminFlightRow = r => {
    const tr = el('tr'), ex = el('tr', { class: 'expand', hidden: true });
    const rec = el('button', { type: 'button', class: 'btn btn-outline btn-sm', 'aria-expanded': 'false', text: 'Price records', 'aria-label': `Price records, ${r.airline} ${r.flight_num}`, onclick: () => {
      ex.hidden = !ex.hidden; rec.setAttribute('aria-expanded', String(!ex.hidden));
      if (!ex.hidden && !ex.dataset.l) { ex.dataset.l = '1'; loadRecords(r, ex.firstChild, () => { r.records = Math.max(0, r.records - 1); recN.textContent = r.records; }); }
    } });
    const hide = el('button', { type: 'button', class: 'btn ' + (r.hidden ? 'btn-outline' : 'btn-danger') + ' btn-sm', 'data-hide': r.flight_id, text: r.hidden ? 'Unhide' : 'Hide flight', 'aria-label': `${r.hidden ? 'Unhide' : 'Hide flight'}, ${r.airline} ${r.flight_num}`, onclick: async () => {
      hide.disabled = true;
      try {
        if (r.hidden) await api(`/api/admin/flights/${r.flight_id}`, { method: 'PATCH', body: { hidden: 0 } });
        else await api(`/api/admin/flights/${r.flight_id}`, { method: 'DELETE' });
        r.hidden = r.hidden ? 0 : 1; paint(); const again = $(`[data-hide="${r.flight_id}"]`, tbody); if (again) again.focus(); toast(r.hidden ? 'Flight hidden from search results.' : 'Flight is visible again.');
      } catch (e) { hide.disabled = false; hide.focus(); toast(e.message, { kind: 'bad' }); }
    } });
    const recN = el('span', { text: String(r.records) });
    tr.append(flightCell(r), el('td', { text: `${r.origin} to ${r.dest}` }), el('td', { text: stopsText(r.stops) }),
      el('td', { text: r.latest_price_cents === null || r.latest_price_cents === undefined ? '-' : money(r.latest_price_cents / 100, 'USD') }),
      el('td', null, recN), el('td', null, el('span', { class: 'pill ' + (r.hidden ? 'removed' : 'ok'), text: r.hidden ? 'Hidden' : 'Visible' })),
      el('td', null, el('div', { class: 'acts' }, rec,
        el('button', { type: 'button', class: 'btn btn-outline btn-sm', 'data-edit': r.flight_id, 'aria-haspopup': 'dialog', 'aria-label': `Edit ${r.airline} ${r.flight_num}`, onclick: () => openEditFlight(r, () => {
          paint();
          const again = $(`[data-edit="${r.flight_id}"]`, tbody) || q; again.focus();
        }) }, 'Edit'),
        hide)));
    ex.append(el('td', { colspan: 7 }));
    const frag = document.createDocumentFragment(); frag.append(tr, ex);
    return frag;
  };
  const cnt = el('span', { class: 'count' });
  $('#adminPane').replaceChildren(el('div', { class: 'toolbar' }, q, cnt),
    el('div', { class: 'table-wrap' }, el('table', { class: 'tbl' },
      el('thead', null, el('tr', null, ['Flight', 'Route', 'Stops', 'Latest price', 'Records', 'Status', 'Actions'].map(h => el('th', { scope: 'col', text: h })))), tbody)));
  q.addEventListener('input', paint);
  paint();
}
// Edit the fields PATCH /api/admin/flights/<id> accepts. Only changed fields are sent; validation errors come from the server.
function openEditFlight(r, onSaved) {
  const dialog = openModal();
  dialog.classList.add('lg');
  const text = (k, attrs) => inp({ type: 'text', value: r[k] === null || r[k] === undefined ? '' : r[k], ...attrs });
  const f = {
    airline: text('airline', { required: true }),
    stops: text('stops', { type: 'number', min: 0, step: 1, inputmode: 'numeric', required: true }),
    carry_on: text('carry_on'), cancellation: text('cancellation'), pets: text('pets'),
    url: text('url', { type: 'url', placeholder: 'https://' }),
    hidden: el('input', { type: 'checkbox', checked: !!r.hidden }),
  };
  const read = () => ({
    airline: f.airline.value.trim(),
    stops: f.stops.value.trim() === '' ? null : Number(f.stops.value),
    carry_on: f.carry_on.value.trim() || null, cancellation: f.cancellation.value.trim() || null, pets: f.pets.value.trim() || null,
    url: f.url.value.trim(), hidden: f.hidden.checked ? 1 : 0,
  });
  const before = read();
  const msg = el('div', { class: 'dlg-msg err', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'btn btn-coral btn-block' }, 'Save changes');
  dlgHead(dialog, { ic: 'edit', eyebrow: `Listing #${r.flight_id} \u00b7 ${r.origin} to ${r.dest}`, title: 'Edit listing', desc: `Departs ${fmtTs(r.d_ts)}. Route and times come from the source and cannot be edited.` });
  dialog.append(el('form', { class: 'dlg-form', novalidate: true, oninput: () => { msg.hidden = true; }, onsubmit: async e => {
    e.preventDefault(); msg.hidden = true;
    const body = Object.fromEntries(Object.entries(read()).filter(([k, v]) => v !== before[k]));
    if (!Object.keys(body).length) { closeModal(); toast('No changes to save.'); return; }
    go.disabled = true; go.replaceChildren(el('span', { class: 'spinner' }));
    try {
      const d = await api(`/api/admin/flights/${r.flight_id}`, { method: 'PATCH', body });
      Object.assign(r, (d && d.flight) || body);
      searchCache.clear();
      closeModal(true);
      toast('Listing updated.');
      onSaved();
    } catch (er) {
      if (er.status === 401) { closeModal(true); return needLogin(loadAdmin); }
      idle(go, 'Save changes'); msg.textContent = er.message; msg.hidden = false;
    }
  } },
  el('div', { class: 'row-2' }, labeled('Airline', f.airline), labeled('Stops', f.stops)),
  el('div', { class: 'row-2' }, labeled('Carry-on', f.carry_on, true), labeled('Pets', f.pets, true)),
  labeled('Cancellation', f.cancellation, true),
  labeled('Provider link', f.url),
  el('p', { class: 'book-note', text: 'Fields you change here are kept when prices refresh.' }),
  el('label', { class: 'check dlg-check' }, f.hidden, 'Hide from search results'),
  msg, go));
  f.airline.focus();
}

async function loadRecords(r, cell, onDeleted) {
  cell.replaceChildren(el('span', { class: 'sub-line', role: 'status', text: 'Loading price records...' }));
  try {
    const d = await api(`/api/flights/${r.flight_id}/history?days=30`);
    const pts = (d.points || []).slice().sort((a, b) => b.ts - a.ts);
    if (!pts.length) { cell.replaceChildren(el('span', { class: 'sub-line', text: 'No price records.' })); return; }
    const ul = el('ul', { class: 'rec-list' });
    pts.forEach(p => {
      const li = el('li');
      let armed = false, timer;
      const arm = on => { armed = on; b.textContent = on ? 'Confirm delete' : 'Delete'; b.setAttribute('aria-label', `${b.textContent} price record ${p.rec_id}`); };
      const b = el('button', { type: 'button', class: 'btn btn-danger btn-sm', text: 'Delete', 'aria-label': `Delete price record ${p.rec_id}`, onclick: async () => {
        if (!armed) { arm(true); announce('Press again to confirm delete.'); timer = setTimeout(() => arm(false), 4000); return; }
        clearTimeout(timer); b.disabled = true;
        try {
          await api(`/api/admin/price-records/${p.rec_id}`, { method: 'DELETE' });
          const near = li.nextElementSibling || li.previousElementSibling;
          li.remove(); onDeleted(); toast('Price record deleted.');
          const next = near ? $('button', near) : $('[aria-expanded]', cell.parentNode.previousElementSibling); if (next) next.focus();
        } catch (e) { b.disabled = false; b.focus(); arm(false); toast(e.message, { kind: 'bad' }); }
      } });
      li.append(el('span', { text: fmtLocalDateTime(p.ts) }), el('b', { text: money(p.price, 'USD') }), el('span', { text: p.website || '' }), b);
      ul.append(li);
    });
    cell.replaceChildren(ul);
  } catch (e) { cell.replaceChildren(el('span', { class: 'sub-line', role: 'alert', text: e.message })); delete cell.parentNode.dataset.l; }
}

/* ============================== init ============================== */
// Warm the "popular airports" list so the first focus on From/To opens instantly. Failure is silent.
function prefetchAirports() {
  if (acCache.has('')) return;
  fetch('/api/airports?limit=8&q=', { credentials: 'same-origin' })
    .then(r => (r.ok ? r.json() : Promise.reject(new Error('status ' + r.status))))
    .then(d => { if (d && Array.isArray(d.airports)) { d.airports.forEach(noteAirport); if (!acCache.has('')) acCache.set('', d); } })
    .catch(() => { /* fields fetch on demand */ });
}

async function init() {
  S.currency = store.get('ff.currency', 'USD');
  const cs = $('#currency');
  if (!Array.from(cs.options).some(o => o.value === S.currency)) S.currency = 'USD';
  cs.value = S.currency;
  cs.addEventListener('change', () => { S.currency = cs.value; store.set('ff.currency', S.currency); if (S.q && S.user) runSearch({ reuseQuery: true }); });

  initForm();
  prefetchAirports();
  $$('.nav-link').forEach(b => b.addEventListener('click', () => navigate(b.dataset.view)));
  $('#logo').addEventListener('click', e => { e.preventDefault(); navigate('flights'); });
  $('.skip').addEventListener('click', e => { e.preventDefault(); $('#main').focus(); }); // "#main" would route to Flights
  $('#authBtn').addEventListener('click', () => (S.user ? logout() : openAuth('signin', { reason: 'nav' })));
  window.addEventListener('hashchange', route);

  try { const me = await api('/api/me'); S.user = me && me.user ? me.user : null; } catch (e) { S.user = null; }
  updateAuth();
  renderEmpty();
  route();
}
init();
})();
