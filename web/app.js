'use strict';

/* ==========================================================================
   TweetLab browser app — plain JS, no build step.
   ========================================================================== */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const TABS = ['planner', 'write', 'posts', 'experiences', 'setup'];
const X_MAX = 280;
const LONG_MAX = 25000;
const STATUSES = ['all', 'draft', 'scheduled', 'posted', 'failed'];
const PILLAR_KEYS = ['lab', 'build', 'life'];

const S = {
  tab: 'planner',
  overview: null,
  plan: null,
  days: 15,
  posts: [],
  allPosts: [],
  postsFilter: { status: 'all', pillar: 'all' },
  experiences: [],
  formulas: null,
  editor: null,
  analysis: null,
  generating: null,
  formulaKey: null,
  expForm: null,
  threadOpen: false,
  editorBaseline: null,
  expPromptKind: 'notes',
  expPromptKinds: null,
};

/* ---------- tiny utilities ---------- */

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function pad2(n) { return String(n).padStart(2, '0'); }

function todayIso() {
  const d = new Date();
  return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
}

function xLenLocal(text) {
  return (text || '').replace(/\r\n/g, '\n').trim().replace(/https?:\/\/\S+/g, m => 'x'.repeat(23)).length;
}

function parseAt(at) {
  const parts = String(at || '').split(' ');
  const d = (parts[0] || '').split('-').map(Number);
  const t = (parts[1] || '00:00').split(':').map(Number);
  return new Date(d[0], (d[1] || 1) - 1, d[2] || 1, t[0] || 0, t[1] || 0, 0, 0);
}

function dtLocalValue(at) { return at ? String(at).slice(0, 16).replace(' ', 'T') : ''; }

function fmtWhen(at) {
  const d = parseAt(at);
  const now = new Date();
  const time = String(at).slice(11, 16);
  if (d.toDateString() === now.toDateString()) return 'Today ' + time;
  const tm = new Date(now); tm.setDate(now.getDate() + 1);
  if (d.toDateString() === tm.toDateString()) return 'Tomorrow ' + time;
  return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' }) + ' ' + time;
}

function fmtXStamp(at) {
  const d = at ? parseAt(at) : new Date();
  const date = d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  return date + ', ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
}

function relTime(at) {
  const diff = parseAt(at) - new Date();
  if (diff <= 0) return 'due now';
  const mins = Math.round(diff / 60000);
  if (mins < 60) return 'in ' + mins + 'm';
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return 'in ' + hrs + 'h' + (mins % 60 ? ' ' + (mins % 60) + 'm' : '');
  return 'in ' + Math.floor(hrs / 24) + 'd ' + (hrs % 24) + 'h';
}

function shortDate(iso) {
  const d = new Date(iso + 'T00:00:00');
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

function postPreview(text, n = 140) {
  const s = String(text || '').replace(/\s+/g, ' ').trim();
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

function mediaUrl(name) { return '/media/' + encodeURIComponent(name); }

function linkifyText(text) {
  const parts = String(text || '').split(/(https?:\/\/[^\s]+)/g);
  return parts.map((p, i) => i % 2
    ? `<a class="xlink" href="${esc(p)}" target="_blank" rel="noopener">${esc(p)}</a>`
    : esc(p)).join('');
}

function firstUrl(text) {
  const m = String(text || '').match(/https?:\/\/[^\s]+/);
  return m ? m[0] : '';
}

function replyIdFromRef(ref) {
  const s = String(ref || '').trim();
  const m = s.match(/\/status(?:es)?\/(\d{5,25})/);
  if (m) return m[1];
  return /^\d{5,25}$/.test(s) ? s : '';
}

async function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { return fallbackCopy(text); }
  }
  return fallbackCopy(text);
}

function hardSplitText(s, limit) {
  const out = [];
  let cur = '';
  for (let w of String(s || '').split(/\s+/).filter(Boolean)) {
    while (xLenLocal(w) > limit) {
      if (cur) { out.push(cur); cur = ''; }
      let cut = 1;
      while (cut < w.length && xLenLocal(w.slice(0, cut + 1)) <= limit) cut++;
      out.push(w.slice(0, cut));
      w = w.slice(cut);
    }
    if (!w) continue;
    const cand = cur ? cur + ' ' + w : w;
    if (xLenLocal(cand) <= limit) cur = cand;
    else { if (cur) out.push(cur); cur = w; }
  }
  if (cur) out.push(cur);
  return out;
}

function splitLocalForThread(text) {
  const raw = String(text || '').replace(/\r\n/g, '\n').trim();
  if (!raw) return [''];
  const out = [];
  for (const blockRaw of raw.split(/\n\s*\n/)) {
    const block = blockRaw.trim();
    if (!block) continue;
    if (xLenLocal(block) <= X_MAX) { out.push(block); continue; }
    let cur = '';
    const flush = () => { if (cur.trim()) out.push(cur.trim()); cur = ''; };
    for (const line of block.split('\n')) {
      const cand = cur ? cur + '\n' + line : line;
      if (xLenLocal(cand) <= X_MAX) { cur = cand; continue; }
      if (cur) flush();
      if (xLenLocal(line) <= X_MAX) { cur = line; continue; }
      for (const sentence of line.split(/(?<=[.!?])\s+/)) {
        const c2 = cur ? cur + ' ' + sentence : sentence;
        if (xLenLocal(c2) <= X_MAX) { cur = c2; continue; }
        if (cur) flush();
        if (xLenLocal(sentence) <= X_MAX) cur = sentence;
        else for (const piece of hardSplitText(sentence, X_MAX)) out.push(piece);
      }
    }
    flush();
  }
  return out.length ? out : [raw];
}

async function api(path, opts = {}) {
  const init = { method: opts.method || 'GET', headers: {} };
  if (opts.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(opts.body);
  }
  let res;
  try { res = await fetch(path, init); }
  catch (e) { throw new Error('Cannot reach the TweetLab server. Is the launchd job running?'); }
  let data = {};
  try { data = await res.json(); } catch (e) { /* non-JSON */ }
  if (!res.ok) {
    const err = new Error(data.error || ('Request failed (' + res.status + ')'));
    err.payload = data;
    throw err;
  }
  return data;
}

let toastTimer = null;
function toast(msg, kind = 'ok') {
  const el = $('#toast');
  if (!el) return;
  el.textContent = msg;
  el.className = 'toast ' + kind;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = 'toast hidden'; }, kind === 'err' ? 6000 : 4200);
}

function pill(pillar, label) {
  const def = S.overview && S.overview.pillars ? S.overview.pillars[pillar] : null;
  const text = label || (def ? def.label : pillar);
  return `<span class="pill ${esc(pillar || '')}"><span class="dot"></span>${esc(text || '')}</span>`;
}

function statusBadge(status) {
  const label = status === 'posted' ? 'sent' : status;
  return `<span class="statusbadge ${esc(status)}">${esc(label)}</span>`;
}

/* ---------- tabs / overview ---------- */

function updateTabs() {
  $$('#tabs .tab').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === S.tab));
}

async function refreshOverview() {
  const ov = await api('/api/overview');
  S.overview = ov;
  const handleLine = $('#handleLine');
  if (handleLine) handleLine.textContent = ov.account.configured ? ov.account.handle + ' · ' + ov.tz : 'Set up your account';
  const auto = $('#badgeAuto');
  if (auto) {
    auto.textContent = ov.settings.autopost ? 'Autopost ON' : 'Autopost OFF';
    auto.className = 'badge ' + (ov.settings.autopost ? 'on' : 'off');
  }
  const next = $('#badgeNext');
  if (next) {
    if (ov.failed.length) {
      next.textContent = ov.failed.length + ' failed';
      next.className = 'badge danger';
    } else if (ov.due) {
      next.textContent = ov.due + ' due now';
      next.className = 'badge due';
    } else if (ov.next.length) {
      next.textContent = 'Next ' + fmtWhen(ov.next[0].scheduled_at) + ' · ' + relTime(ov.next[0].scheduled_at);
      next.className = 'badge ghost';
    } else {
      next.textContent = 'Nothing scheduled';
      next.className = 'badge ghost';
    }
  }
  return ov;
}

async function ensurePosts() {
  try { S.allPosts = (await api('/api/posts')).posts || []; } catch (e) { /* keep old */ }
}

async function ensureFormulas() {
  if (S.formulas) return;
  try { S.formulas = (await api('/api/formulas')).formulas || []; } catch (e) { S.formulas = []; }
}

async function go(tab) {
  if (!TABS.includes(tab)) tab = 'planner';
  S.tab = tab;
  if (location.hash !== '#' + tab) history.replaceState(null, '', '#' + tab);
  updateTabs();
  if (tab === 'write') {
    if (!S.editor) S.editor = blankEditor();
    try { await Promise.all([ensurePosts(), ensureFormulas(), refreshOverview()]); } catch (e) { toast(e.message, 'err'); }
    renderWrite();
    return;
  }
  await render();
}

async function render() {
  if (S.tab === 'planner') return renderPlanner();
  if (S.tab === 'write') { if (!S.editor) S.editor = blankEditor(); renderWrite(); return; }
  if (S.tab === 'posts') return renderPosts();
  if (S.tab === 'experiences') return renderExperiences();
  if (S.tab === 'setup') return renderSetup();
}

/* ==========================================================================
   PLANNER
   ========================================================================== */

async function renderPlanner() {
  const view = $('#view');
  view.innerHTML = '<div class="loading">Loading planner…</div>';
  let plan;
  try {
    [plan] = await Promise.all([api('/api/plan?days=' + S.days), refreshOverview()]);
  } catch (e) {
    view.innerHTML = `<div class="alert danger">${esc(e.message)}</div>`;
    return;
  }
  S.plan = plan;
  const ov = S.overview;
  const c = ov.counts;
  const slotNote = ov.slots.map(s => `${s.time} ${ov.pillars[s.pillar].label}`).join(' · ');
  const stats = [
    `<span class="stat"><strong>${c.draft || 0}</strong> drafts</span>`,
    `<span class="stat"><strong>${c.scheduled || 0}</strong> scheduled</span>`,
    `<span class="stat"><strong>${c.posted || 0}</strong> sent</span>`,
    c.failed ? `<span class="stat danger"><strong>${c.failed}</strong> failed</span>` : '',
    ov.due ? `<span class="stat due"><strong>${ov.due}</strong> due now</span>` : '',
    `<span class="stat"><strong>${ov.experiences}</strong> experiences</span>`,
  ].join('');
  const failedBanner = ov.failed.length
    ? `<div class="alert danger"><strong>Needs attention:</strong> ${ov.failed.map(p => `<a href="#" data-action="open-post" data-id="${p.id}" class="linkish">#${p.id}</a> — ${esc(p.error || 'failed')}`).join(' · ')}</div>`
    : '';
  view.innerHTML = `
    <div class="pagehead">
      <div>
        <h1>Next ${S.days} days</h1>
        <p class="sub">${esc(slotNote)} · Sun ${esc(ov.long_slot.time)} long post · all times ${esc(ov.tz)}. Autopost <strong>${ov.settings.autopost ? 'ON' : 'OFF'}</strong>, max ${ov.settings.max_per_day}/day.</p>
      </div>
      <div class="head-actions">
        <button class="btn" type="button" data-action="auto-plan">Auto-plan drafts</button>
        <button class="btn primary" type="button" data-action="new-post">+ New post</button>
      </div>
    </div>
    <div class="statrow">${stats}</div>
    ${failedBanner}
    <div class="daygrid">${plan.days.map(dayCardHtml).join('')}</div>
    <p class="hint">Click a filled slot to open it, or an empty slot to write for that time. Sent posts stay in their slot marked “sent ✓”. Long posts post as a thread and land on Sundays ${esc(ov.long_slot.time)}; quote posts can only be scheduled after the post they quote. Auto-plan only fills from drafts that already exist.</p>
  `;
}

function dayCardHtml(day) {
  const slots = day.slots.map(slotHtml).join('');
  const extras = day.extras.length
    ? `<div class="extra-label">Also this day</div>${day.extras.map(e => filledSlotHtml(e.time, e.post)).join('')}`
    : '';
  return `<section class="daycard ${day.is_today ? 'today' : ''}">
    <header class="dayhead"><span class="dayname">${day.is_today ? 'Today' : esc(day.weekday)}</span><span class="daydate">${esc(shortDate(day.date))}</span></header>
    <div class="dayslots">${slots}${extras}</div>
  </section>`;
}

function slotHtml(s) {
  if (s.post) return filledSlotHtml(s.time, s.post);
  return `<button class="slot empty ${s.past ? 'past' : ''} ${s.long ? 'longslot' : ''}" type="button" data-action="new-post" data-at="${esc(s.at)}" data-pillar="${esc(s.long ? 'lab' : s.pillar)}" data-format="${s.long ? 'long' : 'tweet'}" ${s.past ? 'disabled' : ''}>
    <span class="slot-time">${esc(s.time)}</span>
    <span class="slot-label">${s.long ? 'Long post' : esc(s.label)}</span>
  </button>`;
}

function filledSlotHtml(time, p) {
  const flags = [];
  if (p.format !== 'tweet') flags.push(`<span class="chip fmt-${esc(p.format)}">${esc(p.format_label || p.format)}</span>`);
  if (p.status === 'posted') flags.push('<span class="chip sent">sent ✓</span>');
  if (p.status === 'failed') flags.push('<span class="chip danger">failed</span>');
  if (p.over_limit) flags.push('<span class="chip danger">over limit</span>');
  const tip = String(p.text || '').slice(0, 380);
  return `<button class="slot filled status-${esc(p.status)}" type="button" data-action="open-post" data-id="${p.id}" title="${esc(tip)}">
    <span class="slot-time">${esc(time)}</span>
    <span class="slot-main">${pill(p.pillar)}${flags.join('')}<span class="slot-text">${esc(postPreview(p.text, 130))}</span></span>
  </button>`;
}

async function doAutoPlan() {
  if (!S.overview) return;
  const drafts = S.overview.counts.draft || 0;
  if (!drafts) { toast('No drafts waiting. Generate some from an experience first.', 'warn'); return; }
  const on = S.overview.settings.autopost;
  const msg = `Auto-plan will fill empty slots in the next ${S.days} days with matching drafts (Lab→15:30, Build→19:30, Life→21:30, long→Sunday ${S.overview.long_slot.time}).`
    + (on ? '\n\nAutopost is ON, so anything scheduled will be posted automatically at its time.' : '\n\nAutopost is OFF, so nothing posts until you click Post now.')
    + '\n\nContinue?';
  if (!confirm(msg)) return;
  try {
    const res = await api('/api/plan/auto', { method: 'POST', body: { days: S.days } });
    toast(res.assigned.length ? `Scheduled ${res.assigned.length} draft(s).` : 'No draft matched an empty slot.', res.assigned.length ? 'ok' : 'warn');
    await renderPlanner();
  } catch (e) { toast(e.message, 'err'); }
}

/* ==========================================================================
   WRITE
   ========================================================================== */

function blankEditor() {
  return {
    id: null, text: '', pillar: 'lab', format: 'tweet', quote_of: null, scheduled_at: null,
    status: 'draft', error: null, url: null, experience_id: null, experience_title: null,
    origin: 'manual', x_chars: 0, limit: X_MAX, posted_at: null, posted_via: null,
    images: [], reply_to: '', parts: null,
  };
}

function editorFingerprint(ed) {
  return JSON.stringify({
    text: ed.text || '',
    pillar: ed.pillar || '',
    format: ed.format || '',
    quote_of: ed.quote_of ? Number(ed.quote_of) : null,
    scheduled_at: ed.scheduled_at || null,
    images: Array.isArray(ed.images) ? ed.images : [],
    reply_to: String(ed.reply_to || '').trim(),
  });
}

function editorFromPost(p) {
  const ed = {
    id: p.id, text: p.text, pillar: p.pillar, format: p.format, quote_of: p.quote_of || null,
    scheduled_at: p.scheduled_at || null, status: p.status, error: p.error || null, url: p.url || null,
    experience_id: p.experience_id || null, experience_title: p.experience_title || null,
    origin: p.origin || 'manual', x_chars: p.x_chars, limit: p.limit,
    posted_at: p.posted_at || null, posted_via: p.posted_via || null,
    images: Array.isArray(p.images) ? p.images.slice() : [],
    reply_to: p.reply_to_url || p.reply_to_id || '',
    parts: null,
  };
  S.editorBaseline = editorFingerprint(ed);
  return ed;
}

function syncFromDom() {
  if (!S.editor) return;
  const ta = $('#fText'); if (ta) S.editor.text = ta.value;
  if (S.editor.format === 'long' && Array.isArray(S.editor.parts)) {
    S.editor.text = S.editor.parts.filter(p => String(p || '').trim()).join('\n\n');
  }
  const at = $('#fAt'); if (at) S.editor.scheduled_at = at.value ? at.value.slice(0, 16).replace('T', ' ') : null;
  const fmt = $('#fFormat'); if (fmt) S.editor.format = fmt.value;
  const q = $('#fQuote'); if (q) S.editor.quote_of = q.value ? Number(q.value) : null;
  const rt = $('#fReplyTo'); if (rt) S.editor.reply_to = rt.value;
}

function focusEditor() {
  const ta = $('#fText') || $$('.tpart').slice(-1)[0];
  if (ta && !ta.readOnly) { ta.focus(); try { ta.setSelectionRange(ta.value.length, ta.value.length); } catch (e) { /* noop */ } }
}

function formatChip(fmt, label) {
  if (!fmt || fmt === 'tweet') return '';
  return `<span class="chip fmt-${esc(fmt)}">${esc(label || fmt)}</span>`;
}

/* ---------- X-style preview helpers ---------- */

const X_ICON = {
  reply: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M1.75 10c0-4.42 3.58-8 8-8h4.37c4.49 0 8.13 3.64 8.13 8.13 0 2.96-1.61 5.68-4.2 7.11l-8.05 4.46v-3.69h-.07c-4.49.1-8.18-3.51-8.18-8.01zm8-6c-3.32 0-6 2.69-6 6 0 3.37 2.77 6.08 6.14 6.01l.35-.01h1.76v2.3l5.09-2.81c1.95-1.08 3.16-3.13 3.16-5.36 0-3.39-2.74-6.13-6.13-6.13H9.75z"/></svg>',
  repost: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 3.88l4.43 4.75-1.34 1.25L5.75 7.9v7.35c0 1.52 1.23 2.75 2.75 2.75h4v1.5h-4c-2.35 0-4.25-1.9-4.25-4.25V7.9L2.41 9.88 1.07 8.63 4.5 3.88zm15 16.24l-4.43-4.75 1.34-1.25 1.84 1.98V8.5c0-1.52-1.23-2.75-2.75-2.75h-4v-1.5h4c2.35 0 4.25 1.9 4.25 4.25v7.35l1.84-1.98 1.34 1.25-4.43 4.75z"/></svg>',
  like: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16.7 3c2.8 0 5.05 2.26 5.05 5.05 0 5.9-9.6 12.45-9.75 12.55L12 20.7l-.02-.02C11.83 20.57 2.25 14.03 2.25 8.05 2.25 5.25 4.5 3 7.3 3c1.9 0 3.62.98 4.7 2.5C13.08 3.98 14.8 3 16.7 3zm0 1.5c-1.73 0-3.3.97-4.05 2.5h-1.3C10.6 5.47 9.03 4.5 7.3 4.5 5.32 4.5 3.75 6.07 3.75 8.05c0 4.66 7.3 10.02 8.25 10.74.95-.72 8.25-6.08 8.25-10.74 0-1.98-1.57-3.55-3.55-3.55z"/></svg>',
  views: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8.75 21V3h2v18h-2zM18 21V8.5h2V21h-2zM4 21l.004-10h2L6 21H4zm9.995 0l.002-12h2l-.002 12h-2z"/></svg>',
  bookmark: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4.5C4 3.12 5.12 2 6.5 2h11C18.88 2 20 3.12 20 4.5v18l-8-4.5-8 4.5v-18zm1.5 0v14.86l6.5-3.66 6.5 3.66V4.5c0-.28-.22-.5-.5-.5h-11c-.28 0-.5.22-.5.5z"/></svg>',
  share: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.59l5.7 5.7-1.41 1.42L13 6.41V16h-2V6.41l-3.3 3.3-1.41-1.42L12 2.59zM21 15l-.02 3.51c0 1.38-1.12 2.49-2.5 2.49H5.5C4.11 21 3 19.88 3 18.5V15h2v3.5c0 .28.22.5.5.5h12.98c.28 0 .5-.22.5-.5L19 15h2z"/></svg>',
};

function xActionsHtml() {
  return `<div class="xactions">${['reply', 'repost', 'like', 'views', 'bookmark', 'share'].map(k => `<span class="xact xact-${k}">${X_ICON[k]}</span>`).join('')}</div>`;
}

function xMediaHtml(images) {
  const imgs = (images || []).filter(Boolean).slice(0, 4);
  if (!imgs.length) return '';
  return `<div class="xm-grid xm-${imgs.length}">${imgs.map(n => `<img src="${mediaUrl(n)}" alt="" loading="lazy">`).join('')}</div>`;
}

function xLinkCardHtml(text) {
  const u = firstUrl(text);
  if (!u) return '';
  let host = u;
  try { host = new URL(u).hostname.replace(/^www\./, ''); } catch (e) { /* keep raw */ }
  return `<a class="xlinkcard" href="${esc(u)}" target="_blank" rel="noopener"><div class="xlinkcard-body"><div class="xlinkcard-domain">${esc(host)}</div><div class="xlinkcard-url">${esc(u.length > 64 ? u.slice(0, 61) + '…' : u)}</div></div><div class="xlinkcard-thumb" aria-hidden="true"></div></a>`;
}

function xQuoteHtml(parent, acct) {
  if (!parent) return '<div class="xquote"><div class="placeholder">Quoted post. Pick a target in “Quote of” above.</div></div>';
  return `<div class="xquote">
    <div class="xquote-head"><span class="xavatar sm">${esc(String(acct.name || 'Y').slice(0, 1).toUpperCase())}</span><span class="xname">${esc(acct.name)}</span><span class="xhandle">${esc(acct.handle)}</span></div>
    <div class="xtext">${linkifyText(parent.text)}</div>
    ${(parent.images && parent.images.length) ? xMediaHtml(parent.images) : ''}
  </div>`;
}

function xTweetCardHtml(o) {
  const acct = o.acct || { name: 'You', handle: '@you' };
  const replyId = o.replyToId || '';
  return `<div class="xtweet ${o.extraClass || ''}">
    <div class="xavatar">${esc(String(acct.name || 'Y').slice(0, 1).toUpperCase())}<span class="xthreadline" aria-hidden="true"></span></div>
    <div class="xbody">
      ${replyId ? `<div class="xreplyline">Replying to <a href="https://x.com/i/status/${esc(replyId)}" target="_blank" rel="noopener">this post</a></div>` : ''}
      <div class="xhead"><span class="xname">${esc(acct.name)}</span>${o.partBadge ? `<span class="xpart">${esc(o.partBadge)}</span>` : ''}<span class="xhandle">${esc(acct.handle)}</span><span class="xdot">·</span><span class="xtime">${esc(o.when || fmtXStamp(null))}</span></div>
      <div class="xtext">${o.text ? linkifyText(o.text) : '<span class="placeholder">Your post will appear here…</span>'}</div>
      ${xMediaHtml(o.images)}
      ${xLinkCardHtml(o.text)}
      ${o.quoteHtml || ''}
      ${o.below || ''}
      ${xActionsHtml()}
    </div>
  </div>`;
}

function threadComposerHtml(ed, readOnly) {
  if (!Array.isArray(ed.parts) || !ed.parts.length) ed.parts = splitLocalForThread(ed.text || '');
  const parts = ed.parts;
  const rows = parts.map((part, i) => {
    const n = xLenLocal(part);
    return `<div class="tweetedit" data-part="${i}">
      <div class="tweetedit-head"><span>Tweet ${i + 1} of ${parts.length}</span><span class="tcount ${n > X_MAX ? 'over' : (n ? 'good' : '')}" data-tcount="${i}">${n} / ${X_MAX}${n > X_MAX ? ' · will auto-split' : ''}</span></div>
      <textarea class="tpart" data-part="${i}" rows="3" spellcheck="true" ${readOnly ? 'readonly' : ''} placeholder="${i === 0 ? 'First tweet. This is the hook.' : 'Next tweet in the thread.'}">${esc(part)}</textarea>
      ${(!readOnly && parts.length > 1) ? `<div class="tweetedit-foot"><button type="button" class="btn small danger-ghost" data-action="remove-thread-part" data-part="${i}">Remove tweet</button></div>` : ''}
    </div>`;
  }).join('<div class="threadconnector" aria-hidden="true"></div>');
  return `<div class="threadcomposer" id="threadComposer">
    ${rows}
    ${readOnly ? '' : `<div class="threadaddrow"><button type="button" class="btn" data-action="add-thread-part">+ New tweet</button><span class="muted small">Each box posts as one tweet (280 max), in order as a reply chain.</span></div>`}
  </div>`;
}

function renderWrite() {
  const view = $('#view');
  if (!S.editor) S.editor = blankEditor();
  const ed = S.editor;
  const ov = S.overview || { tz: 'local', pillars: { lab: { label: 'Lab', hint: '' }, build: { label: 'Build', hint: '' }, life: { label: 'Life', hint: '' } }, slots: [] };
  const pillars = ov.pillars || {};
  const readOnly = ed.status === 'posted';
  if (ed.format === 'long' && !Array.isArray(ed.parts)) ed.parts = splitLocalForThread(ed.text || '');
  const pillarBtns = PILLAR_KEYS.map(k => `<button type="button" class="segbtn ${ed.pillar === k ? 'active' : ''}" data-action="set-pillar" data-pillar="${k}" title="${esc((pillars[k] || {}).hint || '')}">${esc((pillars[k] || {}).label || k)}</button>`).join('');
  const allPosts = (S.allPosts || []).slice().sort((a, b) => b.id - a.id);
  const postOptions = allPosts.map(p =>
    `<option value="${p.id}" ${ed.id === p.id ? 'selected' : ''}>#${p.id} · ${esc(p.status === 'posted' ? 'sent' : p.status)} · ${esc(p.pillar_label || p.pillar)} · ${esc(p.format_label || p.format)} · ${esc(postPreview(p.text, 52))}</option>`
  ).join('');
  const quoteOptions = allPosts.filter(p => p.id !== ed.id).map(p =>
    `<option value="${p.id}" ${Number(ed.quote_of) === p.id ? 'selected' : ''}>#${p.id} · ${esc(p.format_label || p.format)} · ${esc(p.pillar_label || p.pillar)} · ${esc(p.status)} · ${esc(postPreview(p.text, 46))}</option>`
  ).join('');
  const quoteField = ed.format === 'quote'
    ? `<label class="field grow"><span>Quote of (the long post)</span><select id="fQuote" ${readOnly ? 'disabled' : ''}><option value="">— pick a post —</option>${quoteOptions}</select></label>`
    : '';
  const atVal = ed.scheduled_at ? dtLocalValue(ed.scheduled_at) : '';
  const primaryLabel = atVal ? ((ed.id && ed.status === 'scheduled') ? 'Save' : 'Schedule') : 'Save draft';
  const actions = [];
  if (!readOnly) {
    actions.push(`<button type="button" class="btn primary" id="btnPrimarySave" data-action="save-editor">${primaryLabel}</button>`);
    if (ed.status === 'failed' && ed.id) actions.push('<button type="button" class="btn" data-action="editor-retry">Retry post</button>');
    actions.push('<button type="button" class="btn" data-action="editor-post-now">Post now</button>');
    actions.push('<button type="button" class="btn" data-action="editor-open-x">Open on X</button>');
    if (ed.id) actions.push('<button type="button" class="btn" data-action="editor-mark-posted">Mark posted</button>');
    if (ed.id) actions.push('<button type="button" class="btn danger-ghost" data-action="editor-delete">Delete</button>');
  } else {
    actions.push('<button type="button" class="btn" data-action="editor-open-x">Copy text</button>');
    actions.push('<button type="button" class="btn" data-action="editor-new">New post</button>');
  }
  const imageNames = Array.isArray(ed.images) ? ed.images : [];
  const imgThumbs = imageNames.map((n, i) => `<div class="imgthumb"><img src="${mediaUrl(n)}" alt=""><button type="button" class="imgremove" data-action="remove-image" data-index="${i}" ${readOnly ? 'disabled' : ''} aria-label="Remove image">×</button></div>`).join('');
  const imagesBlock = `<div class="imagerow">
      ${readOnly ? '' : `<label class="btn small uploadbtn ${imageNames.length >= 4 ? 'disabled' : ''}">+ Add images (${imageNames.length}/4)<input type="file" id="fImages" accept="image/png,image/jpeg,image/gif,image/webp" multiple ${imageNames.length >= 4 ? 'disabled' : ''}></label>`}
      <div class="imgthumbs">${imgThumbs}</div>
    </div>`;
  const replyField = `<label class="field grow"><span>Reply to (optional tweet link or id)</span><input type="text" id="fReplyTo" value="${esc(ed.reply_to || '')}" placeholder="https://x.com/user/status/123... or tweet id" ${readOnly ? 'disabled' : ''}></label>`;
  let textBlock;
  if (ed.format === 'long') {
    textBlock = threadComposerHtml(ed, readOnly);
  } else {
    const overTweet = xLenLocal(ed.text) > X_MAX;
    textBlock = `<textarea id="fText" ${readOnly ? 'readonly' : ''} spellcheck="true" placeholder="First line is the hook (3–12 words). Blank line. Then the payoff, bullets, the verdict.">${esc(ed.text)}</textarea>
      ${readOnly ? '' : `<div class="threadconvertrow">
        <button type="button" class="btn small" data-action="convert-to-thread">+ New tweet as thread</button>
        <span class="small ${overTweet ? 'danger' : 'muted'}">${overTweet ? 'Over 280 chars. Turn it into a thread to add more tweets.' : 'Over 280? Add another tweet and post them as a thread.'}</span>
      </div>`}`;
  }
  const slots = (ov.slots && ov.slots.length) ? ov.slots : [{ pillar: 'lab', time: '15:30' }, { pillar: 'build', time: '19:30' }, { pillar: 'life', time: '21:30' }];
  const slotDate = ed.scheduled_at ? String(ed.scheduled_at).slice(0, 10) : '';
  const slotBtns = slots.map(s => {
    const active = ed.scheduled_at && slotDate && String(ed.scheduled_at).slice(11, 16) === s.time && ed.pillar === s.pillar;
    const lbl = (pillars[s.pillar] || {}).label || s.pillar;
    return `<button type="button" class="btn small slotbtn ${active ? 'active' : ''}" data-action="quick-slot" data-pillar="${esc(s.pillar)}" data-time="${esc(s.time)}">${esc(lbl)} ${esc(s.time)}</button>`;
  }).join('');
  view.innerHTML = `
    <div class="writebar panel">
      <label class="field grow"><span>Open a post</span>
        <select id="fPostSelect"><option value="">+ New post</option>${postOptions}</select>
      </label>
      <span class="muted small">Pick any existing post here, or hit Edit in Posts.</span>
    </div>
    <div class="writegrid">
      <section class="editorcard">
        <div class="editorhead">
          <div class="editor-title">
            <h1>${ed.id ? `Post #${ed.id}` : 'New post'}</h1>
            ${statusBadge(ed.status)}
            ${ed.url ? `<a class="linkish" href="${esc(ed.url)}" target="_blank" rel="noopener">View on X</a>` : ''}
          </div>
          <div class="pill-seg" role="group" aria-label="Pillar">${pillarBtns}</div>
        </div>
        ${ed.status === 'failed' && ed.error ? `<div class="alert danger"><strong>Last attempt failed:</strong> ${esc(ed.error)}</div>` : ''}
        ${readOnly ? `<div class="alert ok">Sent ${esc(ed.posted_at || '')}${ed.posted_via === 'manual' ? ' (marked manually)' : ed.posted_via === 'auto' ? ' via tweetkit' : ''}. Sent posts are read-only.</div>` : ''}
        <div class="row">
          <label class="field"><span>Format</span>
            <select id="fFormat" ${readOnly ? 'disabled' : ''}>
              <option value="tweet" ${ed.format === 'tweet' ? 'selected' : ''}>Tweet (≤ 280)</option>
              <option value="long" ${ed.format === 'long' ? 'selected' : ''}>Thread (multiple tweets)</option>
              <option value="quote" ${ed.format === 'quote' ? 'selected' : ''}>Quote tweet</option>
            </select>
          </label>
          ${quoteField}
          ${replyField}
          ${ed.experience_title ? `<span class="fromexp">From experience: ${esc(ed.experience_title)}</span>` : ''}
        </div>
        ${textBlock}
        ${imagesBlock}
        <div id="editorError" class="inline-error hidden"></div>
        ${readOnly ? '' : `<div class="slotpicker">
          <span class="slotpicker-title">Quick schedule</span>
          <input type="date" id="fSlotDate" value="${esc(slotDate || todayIso())}">
          <div class="slotbtns">${slotBtns}</div>
          <span class="muted small">Pick a date, then Lab/Build/Life to set the time and pillar. Hit Schedule below.</span>
        </div>`}
        <div class="row schedrow">
          <label class="field"><span>Schedule (${esc(ov.tz)})</span>
            <input type="datetime-local" id="fAt" value="${esc(atVal)}" ${readOnly ? 'disabled' : ''}>
          </label>
          <div class="editor-actions">${actions.join('')}</div>
        </div>
        <p class="hint">Set a time and hit Schedule. The runner posts it within a minute when autopost is on. Clear the time and save to unschedule. “Open on X” copies the text (and opens the composer) for manual posting; then use “Mark posted”. The preview on the right shows exactly how the post will look on X. Paste an image or a link in the text, or attach images above. Reply to a posted tweet with its link or id.</p>
      </section>
      <aside id="writeRight">${rightPanelHtml()}</aside>
    </div>
    <section class="formulas" id="formulaGallery">${formulaGalleryHtml()}</section>
  `;
  if (!readOnly) runAnalyzeNow();
}

function rightPanelHtml() {
  const ed = S.editor;
  if (!ed) return '';
  const a = S.analysis;
  const ov = S.overview || { account: { name: 'You', handle: '@you' } };
  const acct = ov.account || { name: 'You', handle: '@you' };
  const chars = a ? a.x_chars : xLenLocal(ed.text);
  const parts = (ed.format === 'long')
    ? ((Array.isArray(ed.parts) && ed.parts.some(p => String(p || '').trim()))
      ? ed.parts.filter(p => String(p || '').trim())
      : ((a && a.thread_parts && a.thread_parts.length) ? a.thread_parts : splitLocalForThread(ed.text)))
    : null;
  const isThread = !!(parts && parts.length > 1);
  const parent = ed.format === 'quote' ? (S.allPosts || []).find(p => p.id === Number(ed.quote_of)) : null;
  const replyId = replyIdFromRef(ed.reply_to);
  const quoteHtml = ed.format === 'quote' ? xQuoteHtml(parent, acct) : '';
  const chev = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const whenAt = ed.status === 'posted' && ed.posted_at ? ed.posted_at : ed.scheduled_at;
  const when = fmtXStamp(whenAt);
  let cardsHtml;
  if (isThread) {
    const firstBelow = S.threadOpen
      ? '<button class="xshowthread" type="button" data-action="toggle-thread"><span>Show less</span>' + chev + '</button>'
      : `<button class="xshowthread" type="button" data-action="toggle-thread"><span>Show all ${parts.length} posts</span>${chev}</button>`;
    const firstCard = xTweetCardHtml({ acct, text: parts[0], images: ed.images, partBadge: `1/${parts.length}`, replyToId: replyId, when, below: firstBelow, extraClass: S.threadOpen ? 'xthreaditem' : '' });
    if (!S.threadOpen) {
      cardsHtml = `<div class="xthread collapsed">${firstCard}</div>`;
    } else {
      const rest = parts.slice(1).map((p, idx) => xTweetCardHtml({
        acct, text: p, partBadge: `${idx + 2}/${parts.length}`, extraClass: 'xthreaditem',
        when, images: null,
      })).join('');
      cardsHtml = `<div class="xthread open">${firstCard}${rest}</div>`;
    }
  } else {
    const singleText = ed.format === 'long' ? (parts && parts[0]) || ed.text : ed.text;
    cardsHtml = xTweetCardHtml({ acct, text: singleText, images: ed.images, replyToId: replyId, when, quoteHtml });
  }
  const limit = ed.format === 'long' ? LONG_MAX : X_MAX;
  const over = chars > limit;
  let meterPct, meterText;
  if (ed.format === 'long') {
    const nParts = parts ? parts.length : ((a && a.parts) || 1);
    meterPct = Math.min(100, nParts * 10);
    meterText = `${nParts} tweet${nParts === 1 ? '' : 's'} · ${chars.toLocaleString()} / ${LONG_MAX.toLocaleString()} chars`;
  } else {
    meterPct = Math.min(100, Math.round(chars / limit * 100));
    meterText = `${chars} / ${limit}`;
  }
  let checks = '<div class="muted small">Checking…</div>';
  if (a) {
    checks = `<ul class="checks">${a.checks.map(c => {
      const mark = c.level === 'pass' ? '✓' : (c.level === 'warn' ? '!' : '✕');
      return `<li class="${esc(c.level)}"><span class="mark">${mark}</span><div><strong>${esc(c.label)}</strong> <span>${esc(c.detail)}</span></div></li>`;
    }).join('')}</ul>`;
  }
  return `
    <div class="panelhead"><span>Preview on X${isThread ? ' · thread of ' + parts.length : ''}</span><span>${esc(acct.name)} · ${esc(acct.handle)}</span></div>
    ${cardsHtml}
    <div class="meterline">
      <div class="meterbar"><div class="meterfill ${over ? 'over' : ''}" style="width:${meterPct}%"></div></div>
      <span class="${over ? 'danger' : 'muted'}">${esc(meterText)}</span>
    </div>
    ${checks}
  `;
}

function updateRightPanel() {
  const host = $('#writeRight');
  if (host && S.editor) host.innerHTML = rightPanelHtml();
}

let analyzeSeq = 0;
let analyzeTimer = null;

async function runAnalyzeNow() {
  const ed = S.editor;
  if (!ed) return;
  const seq = ++analyzeSeq;
  try {
    const a = await api('/api/analyze', { method: 'POST', body: { text: ed.text, format: ed.format } });
    if (seq !== analyzeSeq || S.tab !== 'write' || S.editor !== ed) return;
    S.analysis = a;
    updateRightPanel();
  } catch (e) { /* keep the "Checking…" state */ }
}

function queueAnalyze() {
  S.analysis = null;
  updateRightPanel();
  clearTimeout(analyzeTimer);
  analyzeTimer = setTimeout(runAnalyzeNow, 180);
}

async function persistEditor(opts = {}) {
  const ed = S.editor;
  if (!ed) return null;
  const fmtEl = $('#fFormat');
  const atEl = $('#fAt');
  const fmt = fmtEl ? fmtEl.value : ed.format;
  const at = atEl ? atEl.value : '';
  let text = ed.text;
  if (fmt === 'long' && Array.isArray(ed.parts)) {
    text = ed.parts.filter(p => String(p || '').trim()).join('\n\n');
  } else {
    const ta = $('#fText');
    if (ta) text = ta.value;
  }
  const payload = {
    text: text, pillar: ed.pillar, format: fmt,
    quote_of: fmt === 'quote' ? (ed.quote_of || null) : null,
    scheduled_at: at ? at.slice(0, 16).replace('T', ' ') : null,
    images: Array.isArray(ed.images) ? ed.images : [],
    reply_to: (ed.reply_to || '').trim() || null,
  };
  if (ed.experience_id) payload.experience_id = ed.experience_id;
  try {
    const res = ed.id
      ? await api('/api/posts/' + ed.id, { method: 'PUT', body: payload })
      : await api('/api/posts', { method: 'POST', body: Object.assign({ origin: 'manual' }, payload) });
    S.editor = editorFromPost(res.post);
    S.analysis = null;
    await refreshOverview();
    await ensurePosts();
    if (opts.rerender !== false) renderWrite();
    if (opts.toast) {
      const p = res.post;
      if (p.status === 'scheduled') {
        const due = parseAt(p.scheduled_at) <= new Date();
        toast(due ? 'Scheduled — time already passed, so it is due now. Runner posts within 5 min (or clear the time and save as draft).' : `Scheduled for ${fmtWhen(p.scheduled_at)}.`, 'ok');
      } else if (p.status === 'draft') {
        toast('Saved as draft.', 'ok');
      } else {
        toast('Saved.', 'ok');
      }
    }
    return res.post;
  } catch (e) {
    toast(e.message, 'err');
    const box = $('#editorError');
    if (box) { box.textContent = e.message; box.classList.remove('hidden'); }
    return null;
  }
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => {
      const s = String(r.result || '');
      resolve(s.includes(',') ? s.slice(s.indexOf(',') + 1) : s);
    };
    r.onerror = () => reject(new Error('Could not read ' + file.name));
    r.readAsDataURL(file);
  });
}

async function uploadEditorImages(files) {
  if (!S.editor || S.editor.status === 'posted' || !files.length) return;
  const cur = Array.isArray(S.editor.images) ? S.editor.images.slice() : [];
  let added = 0;
  for (const file of files) {
    if (cur.length >= 4) { toast('X allows at most 4 images per post.', 'warn'); break; }
    if (file.size > 5 * 1024 * 1024) { toast(`${file.name} is over 5 MB.`, 'err'); continue; }
    try {
      toast('Uploading ' + file.name + '...', 'warn');
      const data = await fileToBase64(file);
      const res = await api('/api/media', { method: 'POST', body: { filename: file.name, data_base64: data } });
      if (res.media && res.media.name && !cur.includes(res.media.name)) cur.push(res.media.name);
      added++;
    } catch (e) { toast(e.message, 'err'); }
  }
  if (added) {
    S.editor.images = cur;
    renderWrite();
    toast(`Attached ${added} image${added === 1 ? '' : 's'}.`, 'ok');
  } else {
    const inp = $('#fImages'); if (inp) inp.value = '';
  }
}

async function quickSlot(pillar, time) {
  if (!S.editor || S.editor.status === 'posted') return;
  syncFromDom();
  const dateEl = $('#fSlotDate');
  const date = dateEl && dateEl.value ? dateEl.value : todayIso();
  S.editor.pillar = pillar;
  S.editor.scheduled_at = date + ' ' + time;
  S.analysis = null;
  renderWrite();
  const btnLbl = (S.editor.id && S.editor.status === 'scheduled') ? 'Save' : 'Schedule';
  toast(`Slot picked: ${date} ${time} (${pillar}). Hit ${btnLbl} to confirm.`, 'ok');
}

async function editorPostNow() {
  if (!S.editor) return;
  if (S.editor.status === 'posted') { toast('Already posted.', 'warn'); return; }
  syncFromDom();
  const baseline = S.editorBaseline;
  const wasScheduled = S.editor.status === 'scheduled';
  // A saved scheduled post with no edits was already approved when scheduled.
  // Drafts, new posts, and any edits ask for confirmation before going to X.
  const cleanScheduled = !!(S.editor.id && wasScheduled && baseline && editorFingerprint(S.editor) === baseline);
  const p = await persistEditor({ rerender: false });
  if (!p) return;
  if (p.status === 'posted') return;
  if (!cleanScheduled) {
    const preview = p.text.length > 180 ? p.text.slice(0, 177) + '…' : p.text;
    const question = (S.editor && S.editor.id && baseline && wasScheduled)
      ? 'You edited this scheduled post. Post the edited version now to X?'
      : 'Post this now to X?';
    if (!confirm(question + '\n\n' + preview)) { renderWrite(); return; }
  }
  try {
    const res = await api('/api/posts/' + p.id + '/post-now', { method: 'POST', body: {} });
    S.editor = editorFromPost(res.post);
    toast('Posted' + (res.post.url ? ': ' + res.post.url : '.'), 'ok');
  } catch (e) {
    toast(e.message, 'err');
    try {
      const r = await api('/api/posts/' + p.id);
      S.editor = editorFromPost(r.post);
    } catch (_) { /* ignore */ }
  }
  await refreshOverview();
  renderWrite();
}

function fallbackCopy(text) {
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch (e) { return false; }
}

async function editorOpenX() {
  const ed = S.editor;
  if (!ed) return;
  if (ed.status !== 'posted') syncFromDom();
  const text = S.editor.text;
  const isLong = S.editor.format === 'long' && xLenLocal(text) > X_MAX;
  const url = isLong ? 'https://x.com/compose/post' : 'https://x.com/intent/post?text=' + encodeURIComponent(text);
  // Open synchronously inside the click so popup blockers allow it.
  window.open(url, '_blank', 'noopener');
  let copied = false;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try { await navigator.clipboard.writeText(text); copied = true; } catch (e) { copied = fallbackCopy(text); }
  } else {
    copied = fallbackCopy(text);
  }
  if (S.editor.status !== 'posted') {
    const p = await persistEditor({ rerender: false });
    if (!p) return;
  }
  renderWrite();
  if (isLong) {
    toast(copied ? 'Text copied. X can’t prefill a long post — paste it into the composer, post, then click “Mark posted”.' : 'Opened X composer. Paste your long post, then click “Mark posted”.', 'ok');
  } else {
    toast(copied ? 'Opened X composer with the text copied. After you post, click “Mark posted”.' : 'Opened X composer. After you post, click “Mark posted”.', 'ok');
  }
}

async function editorMarkPosted() {
  if (!S.editor) return;
  let p = S.editor;
  if (p.status !== 'posted') {
    p = await persistEditor({ rerender: false });
    if (!p) return;
  }
  if (p.status === 'posted') { toast('Already marked as posted.', 'warn'); renderWrite(); return; }
  const ref = prompt('Paste the tweet URL or id after posting it on X (leave blank if you don’t have it):', '');
  if (ref === null) { renderWrite(); return; }
  try {
    const res = await api('/api/posts/' + p.id + '/mark-posted', { method: 'POST', body: { ref: ref } });
    S.editor = editorFromPost(res.post);
    toast('Marked as posted.', 'ok');
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  await ensurePosts();
  renderWrite();
}

async function editorRetry() {
  if (!S.editor) return;
  const p = await persistEditor({ rerender: false });
  if (!p) return;
  if (p.status === 'posted') { toast('Already posted.', 'warn'); renderWrite(); return; }
  try {
    await api('/api/posts/' + p.id + '/retry', { method: 'POST', body: {} });
    const r = await api('/api/posts/' + p.id);
    S.editor = editorFromPost(r.post);
    toast('Requeued. It will post on the next runner tick, or click “Post now”.', 'ok');
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  renderWrite();
}

function formulaGalleryHtml() {
  if (!S.formulas) return '<div class="loading">Loading formulas…</div>';
  const cards = S.formulas.map(f => `
    <div class="fcard">
      <div class="fcardhead">${pill(f.pillar)}<span class="chip">${esc(f.source)}</span>${formatChip(f.format, f.format)}</div>
      <h3>${esc(f.label)}</h3>
      <p>${esc(f.description)}</p>
      <details><summary>Example</summary><pre>${esc(f.example)}</pre></details>
      <button class="btn small" type="button" data-action="use-formula" data-key="${esc(f.key)}">Use formula</button>
    </div>`).join('');
  return `<div class="formulahead"><h2>Formulas</h2><p class="sub">Fill-in-the-blank patterns adapted from the accounts we studied. Use one, fill the fields, then edit the result until it sounds like you.</p></div><div class="formulagrid">${cards}</div>`;
}

/* ---------- modal ---------- */

function showModal(title, bodyHtml) {
  $('#modalRoot').innerHTML = `<div class="modal-backdrop"><div class="modal" role="dialog" aria-modal="true"><div class="modal-head"><h2>${esc(title)}</h2><button class="iconbtn" type="button" data-action="close-modal" aria-label="Close">×</button></div><div class="modal-body">${bodyHtml}</div></div></div>`;
}

function closeModal() {
  $('#modalRoot').innerHTML = '';
  S.formulaKey = null;
  S.generating = null;
}

/* ---------- formulas ---------- */

function formulaByKey(key) { return (S.formulas || []).find(f => f.key === key); }

function formulaValues() {
  const vals = {};
  $$('#modalRoot [data-formula-field]').forEach(el => { vals[el.dataset.formulaField] = el.value; });
  return vals;
}

function renderFormula(f, vals) {
  let out = f.template;
  for (const fl of f.fields) {
    const v = (vals[fl.key] || '').trim();
    out = out.split('{' + fl.key + '}').join(v);
  }
  const lines = out.split('\n')
    .map(l => l.replace(/\s+$/, ''))
    .filter(l => l.trim() !== '-' && l.trim() !== '•');
  return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

function openFormula(key) {
  const f = formulaByKey(key);
  if (!f) return;
  S.formulaKey = key;
  const fieldsHtml = f.fields.map(fl => `
    <label class="field block"><span>${esc(fl.label)}${fl.required ? ' *' : ''}</span>
      ${fl.multiline
        ? `<textarea rows="2" data-formula-field="${esc(fl.key)}" placeholder="${esc(fl.placeholder || '')}"></textarea>`
        : `<input type="text" data-formula-field="${esc(fl.key)}" placeholder="${esc(fl.placeholder || '')}">`}
    </label>`).join('');
  showModal('Formula — ' + f.label, `
    <p class="sub">${esc(f.description)} <span class="chip">${esc(f.source)}</span> ${pill(f.pillar)}</p>
    <div class="formgrid">${fieldsHtml}</div>
    <div class="fmp">
      <div class="fmphead"><span>Result</span><span class="muted" id="fmCount"></span></div>
      <pre class="fpreview" id="fmPreview"></pre>
    </div>
    <div class="modal-actions">
      <button class="btn" type="button" data-action="close-modal">Cancel</button>
      <button class="btn primary" type="button" data-action="formula-to-editor">Use in editor</button>
    </div>
  `);
  updateFormulaPreview();
  const first = $('#modalRoot [data-formula-field]');
  if (first) first.focus();
}

function updateFormulaPreview() {
  const f = formulaByKey(S.formulaKey);
  if (!f) return;
  const text = renderFormula(f, formulaValues());
  const prev = $('#fmPreview');
  if (prev) prev.textContent = text || '(fill the fields to see the tweet)';
  const cnt = $('#fmCount');
  if (cnt) {
    const n = xLenLocal(text);
    const lim = f.format === 'long' ? LONG_MAX : X_MAX;
    cnt.textContent = text ? (n + ' / ' + lim) : '';
    cnt.className = n > lim ? 'danger' : 'muted';
  }
}

async function formulaToEditor() {
  const f = formulaByKey(S.formulaKey);
  if (!f) return;
  const text = renderFormula(f, formulaValues());
  if (!text) { toast('Fill at least one field first.', 'warn'); return; }
  if (!S.editor) S.editor = blankEditor();
  S.editor.text = text;
  S.editor.pillar = f.pillar;
  S.editor.format = (f.format === 'quote') ? 'tweet' : f.format;
  if (S.editor.format !== 'quote') S.editor.quote_of = null;
  closeModal();
  if (S.tab !== 'write') { S.tab = 'write'; history.replaceState(null, '', '#write'); updateTabs(); await Promise.all([ensurePosts(), refreshOverview()]); }
  S.analysis = null;
  renderWrite();
  focusEditor();
  toast('Formula inserted — edit it until it sounds like you.', 'ok');
}

/* ==========================================================================
   POSTS
   ========================================================================== */

async function renderPosts() {
  const view = $('#view');
  view.innerHTML = '<div class="loading">Loading posts…</div>';
  const f = S.postsFilter;
  let res;
  try {
    [res] = await Promise.all([
      api(`/api/posts?status=${encodeURIComponent(f.status)}&pillar=${encodeURIComponent(f.pillar)}`),
      refreshOverview(),
    ]);
  } catch (e) {
    view.innerHTML = `<div class="alert danger">${esc(e.message)}</div>`;
    return;
  }
  S.posts = res.posts || [];
  const counts = S.overview.counts || {};
  const statusChips = STATUSES.map(st => {
    const lbl = st === 'all' ? 'All' : st === 'posted' ? 'Sent' : st[0].toUpperCase() + st.slice(1);
    return `<button class="filterchip ${f.status === st ? 'active' : ''}" type="button" data-action="filter-posts" data-status="${st}">${lbl}${st !== 'all' ? ` <span class="n">${counts[st] || 0}</span>` : ''}</button>`;
  }).join('');
  const pillarChips = ['all'].concat(PILLAR_KEYS).map(pl => `<button class="filterchip ${f.pillar === pl ? 'active' : ''}" type="button" data-action="filter-posts" data-pillar="${pl}">${pl === 'all' ? 'All pillars' : esc(S.overview.pillars[pl].label)}</button>`).join('');
  const cards = S.posts.length
    ? S.posts.map(postCardHtml).join('')
    : '<div class="empty-state">No posts here yet. <button class="btn small primary" type="button" data-action="new-post">+ Write one</button></div>';
  view.innerHTML = `
    <div class="pagehead">
      <div><h1>Posts</h1><p class="sub">${S.posts.length} shown · drafts, scheduled, posted and failed in one place.</p></div>
      <div class="head-actions"><button class="btn primary" type="button" data-action="new-post">+ New post</button></div>
    </div>
    <div class="filterbar">
      <div class="filtergroup">${statusChips}</div>
      <div class="filtergroup">${pillarChips}</div>
    </div>
    <div class="postlist">${cards}</div>
  `;
}

function postCardHtml(p) {
  const acts = [];
  const id = p.id;
  if (p.status !== 'posted') acts.push(`<button class="btn small primary" type="button" data-action="post-now" data-id="${id}">Post now</button>`);
  if (p.status === 'scheduled') acts.push(`<button class="btn small" type="button" data-action="unschedule" data-id="${id}">Unschedule</button>`);
  if (p.status === 'failed') acts.push(`<button class="btn small" type="button" data-action="retry" data-id="${id}">Retry</button>`);
  if (p.status !== 'posted') acts.push(`<button class="btn small" type="button" data-action="open-x" data-id="${id}">Open on X</button>`);
  if (p.status !== 'posted') acts.push(`<button class="btn small" type="button" data-action="mark-posted" data-id="${id}">Mark posted</button>`);
  acts.push(`<button class="btn small" type="button" data-action="open-post" data-id="${id}">${p.status === 'posted' ? 'View' : 'Edit'}</button>`);
  if (p.status !== 'posted') acts.push(`<button class="btn small danger-ghost" type="button" data-action="delete-post" data-id="${id}">Delete</button>`);
  let when;
  if (p.status === 'posted') {
    const via = p.posted_via === 'manual' ? ' · marked manually' : p.posted_via === 'auto' ? ' · via tweetkit' : '';
    when = `sent ${esc(p.posted_at || '')}${via}`;
  } else if (p.scheduled_at) when = `${esc(fmtWhen(p.scheduled_at))} · ${esc(relTime(p.scheduled_at))}`;
  else when = p.status === 'failed' ? 'failed · no time' : 'draft — not scheduled';
  const extra = [];
  if (p.experience_title) extra.push(`from “${esc(p.experience_title)}”`);
  if (p.quote_of) extra.push(`quotes #${p.quote_of}`);
  if (p.reply_to_id) extra.push(`reply to tweet ${esc(p.reply_to_id)}`);
  if (p.images && p.images.length) extra.push(`${p.images.length} image${p.images.length === 1 ? '' : 's'}`);
  extra.push(p.over_limit ? `<span class="danger">${p.x_chars}/${p.limit} chars</span>` : `${p.x_chars}/${p.limit} chars`);
  if (p.origin && String(p.origin).indexOf('generated') === 0) extra.push('generated');
  const thumbs = (p.images && p.images.length)
    ? `<div class="postthumbs">${p.images.map(n => `<img src="${mediaUrl(n)}" alt="" loading="lazy">`).join('')}</div>` : '';
  return `<article class="postcard status-${esc(p.status)}">
    <div class="posttop">
      ${pill(p.pillar)}${formatChip(p.format, p.format_label)}${statusBadge(p.status)}
      <span class="postwhen">${when}</span>
    </div>
    <div class="posttext">${esc(p.text)}</div>
    ${thumbs}
    ${p.status === 'failed' && p.error ? `<div class="psterror">${esc(p.error)}</div>` : ''}
    <div class="postmeta">
      <span class="muted">#${p.id} · ${extra.join(' · ')}</span>
      ${p.url ? `<a class="linkish" href="${esc(p.url)}" target="_blank" rel="noopener">View on X</a>` : ''}
    </div>
    <div class="postactions">${acts.join('')}</div>
  </article>`;
}

function findPost(id) {
  return (S.posts || []).find(p => p.id === id) || (S.allPosts || []).find(p => p.id === id) || null;
}

async function openPost(id) {
  try {
    const res = await api('/api/posts/' + id);
    await Promise.all([ensurePosts(), ensureFormulas(), refreshOverview()]);
    S.editor = editorFromPost(res.post);
    S.analysis = null;
    S.threadOpen = false;
    S.tab = 'write';
    history.replaceState(null, '', '#write');
    updateTabs();
    renderWrite();
  } catch (e) { toast(e.message, 'err'); }
}

async function newPost(opts = {}) {
  try { await Promise.all([ensurePosts(), ensureFormulas(), refreshOverview()]); } catch (e) { toast(e.message, 'err'); return; }
  const ed = blankEditor();
  ed.pillar = PILLAR_KEYS.includes(opts.pillar) ? opts.pillar : 'lab';
  ed.format = ['tweet', 'long', 'quote'].includes(opts.format) ? opts.format : 'tweet';
  ed.scheduled_at = opts.at || null;
  S.editor = ed;
  S.analysis = null;
  S.threadOpen = false;
  S.tab = 'write';
  history.replaceState(null, '', '#write');
  updateTabs();
  renderWrite();
  focusEditor();
}

async function postNow(id) {
  const p = findPost(id);
  if (!p) { toast('Post not found — refresh the list.', 'err'); return; }
  // Scheduled posts were approved when they were scheduled; drafts and failed posts ask first.
  if (p.status !== 'scheduled') {
    const preview = p.text.length > 180 ? p.text.slice(0, 177) + '…' : p.text;
    if (!confirm('Post this now to X?\n\n' + preview)) return;
  }
  try {
    const res = await api('/api/posts/' + id + '/post-now', { method: 'POST', body: {} });
    toast('Posted' + (res.post.url ? ': ' + res.post.url : '.'), 'ok');
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  await ensurePosts();
  await render();
}

async function unschedulePost(id) {
  try {
    await api('/api/posts/' + id + '/unschedule', { method: 'POST', body: {} });
    toast('Moved back to drafts.', 'ok');
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  await ensurePosts();
  await render();
}

async function retryPost(id) {
  try {
    await api('/api/posts/' + id + '/retry', { method: 'POST', body: {} });
    toast('Requeued. Due posts go out on the next runner tick.', 'ok');
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  await ensurePosts();
  await render();
}

async function markPostedFromList(id) {
  const ref = prompt('Paste the tweet URL or id after posting it on X (leave blank if you don’t have it):', '');
  if (ref === null) return;
  try {
    await api('/api/posts/' + id + '/mark-posted', { method: 'POST', body: { ref: ref } });
    toast('Marked as posted.', 'ok');
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  await ensurePosts();
  await render();
}

async function openXPost(id) {
  const p = findPost(id);
  if (!p) { toast('Post not found — refresh the list.', 'err'); return; }
  const isLong = p.format === 'long' && xLenChars(p.text) > X_MAX;
  const url = isLong ? 'https://x.com/compose/post' : 'https://x.com/intent/post?text=' + encodeURIComponent(p.text);
  // Open synchronously inside the click so popup blockers allow it.
  window.open(url, '_blank', 'noopener');
  let copied = false;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try { await navigator.clipboard.writeText(p.text); copied = true; } catch (e) { copied = fallbackCopy(p.text); }
  } else {
    copied = fallbackCopy(p.text);
  }
  if (isLong) {
    toast(copied ? 'Text copied. X can’t prefill a long post — paste it into the composer, post, then click “Mark posted”.' : 'Opened X composer. Paste your long post, then click “Mark posted”.', 'ok');
  } else {
    toast(copied ? 'Opened X composer with the text copied. After you post, click “Mark posted”.' : 'Opened X composer. After you post, click “Mark posted”.', 'ok');
  }
}

function xLenChars(text) { return xLenLocal(text); }

async function deletePost(id) {
  if (!confirm('Delete post #' + id + '? This cannot be undone.')) return;
  try {
    await api('/api/posts/' + id, { method: 'DELETE' });
    toast('Deleted #' + id + '.', 'ok');
    if (S.editor && S.editor.id === id) { S.editor = blankEditor(); S.analysis = null; }
  } catch (e) { toast(e.message, 'err'); return; }
  await refreshOverview();
  await ensurePosts();
  if (S.tab === 'write') renderWrite();
  else await render();
}

/* ==========================================================================
   EXPERIENCES
   ========================================================================== */

function blankExperience() {
  return { id: null, title: '', pillar: 'lab', body: '', numbers: '', details: '', lesson: '', old_belief: '', link: '', images: [], happened_on: todayIso() };
}

function expFormHtml(e) {
  const pillars = (S.overview && S.overview.pillars) || {};
  const opts = PILLAR_KEYS.map(k => `<option value="${k}" ${e.pillar === k ? 'selected' : ''}>${esc((pillars[k] || {}).label || k)} — ${esc((pillars[k] || {}).hint || '')}</option>`).join('');
  return `<form id="expForm" class="expform panel" data-id="${e.id || ''}">
    <h2>${e.id ? 'Edit experience' : 'New experience'}</h2>
    <p class="sub muted">Raw notes first. One experience can become several tweets, a long post, and quote tweets.</p>
    <div class="formgrid two">
      <label class="field block"><span>Title *</span><input type="text" data-exp-field="title" value="${esc(e.title || '')}" placeholder="e.g. ngram-mod on a 16 GB Mac mini" required></label>
      <label class="field block"><span>Pillar</span><select data-exp-field="pillar">${opts}</select></label>
    </div>
    <div class="formgrid two">
      <label class="field block"><span>Happened on</span><input type="date" data-exp-field="happened_on" value="${esc(e.happened_on || todayIso())}"></label>
      <label class="field block"><span>Numbers / result (headline)</span><input type="text" data-exp-field="numbers" value="${esc(e.numbers || '')}" placeholder="e.g. +31% decode on copy-heavy text, no prefill cost"></label>
    </div>
    <label class="field block"><span>What happened</span><textarea rows="3" data-exp-field="body" placeholder="What you did and what happened, in plain words. 1–3 sentences.">${esc(e.body || '')}</textarea></label>
    <label class="field block"><span>Details (one bullet per line)</span><textarea rows="4" data-exp-field="details" placeholder="ngram-mod is draftless: zero extra weights&#10;MTP acceptance 0.81–0.93, but prefill dropped 178 → 102 tok/s">${esc(e.details || '')}</textarea></label>
    <div class="formgrid two">
      <label class="field block"><span>Lesson / verdict</span><textarea rows="2" data-exp-field="lesson" placeholder="Kept ngram-mod as default. Left MTP off until the prefill hit is fixed.">${esc(e.lesson || '')}</textarea></label>
      <label class="field block"><span>What most people think (optional, for contrast posts)</span><textarea rows="2" data-exp-field="old_belief" placeholder="You need a draft model to get speculative speedups.">${esc(e.old_belief || '')}</textarea></label>
    </div>
    <label class="field block"><span>Link (optional, real URL to include in generated posts)</span><input type="text" data-exp-field="link" value="${esc(e.link || '')}" placeholder="https://..."></label>
    <div class="formactions">
      <button type="submit" class="btn primary">${e.id ? 'Save changes' : 'Save experience'}</button>
      <button type="button" class="btn" data-action="cancel-exp">Cancel</button>
    </div>
  </form>`;
}

function expCardHtml(e) {
  const details = (e.details_list && e.details_list.length)
    ? `<ul class="expbullets">${e.details_list.map(d => `<li>${esc(d)}</li>`).join('')}</ul>` : '';
  const nums = e.numbers ? `<div class="expnums">${esc(e.numbers)}</div>` : '';
  const lesson = e.lesson ? `<div class="explesson"><strong>Lesson:</strong> ${esc(e.lesson)}</div>` : '';
  const link = e.link ? `<div class="explink"><a class="linkish" href="${esc(e.link)}" target="_blank" rel="noopener">${esc(e.link)}</a></div>` : '';
  const imgs = (e.images && e.images.length) ? `<div class="postthumbs">${e.images.map(n => `<img src="${mediaUrl(n)}" alt="" loading="lazy">`).join('')}</div>` : '';
  return `<article class="expcard">
    <div class="posttop">${pill(e.pillar)}<span class="muted">${esc(e.happened_on || '')}</span>${e.derived_count ? `<span class="chip">${e.derived_count} post${e.derived_count === 1 ? '' : 's'}</span>` : ''}</div>
    <h3>${esc(e.title)}</h3>
    ${nums}
    ${e.body ? `<p class="expbody">${esc(e.body)}</p>` : ''}
    ${details}
    ${lesson}
    ${link}
    ${imgs}
    <div class="postactions">
      <button class="btn small primary" type="button" data-action="generate" data-id="${e.id}">Generate posts</button>
      <button class="btn small" type="button" data-action="edit-experience" data-id="${e.id}">Edit</button>
      <button class="btn small" type="button" data-action="copy-update-prompt" data-id="${e.id}">Update prompt</button>
      <button class="btn small danger-ghost" type="button" data-action="delete-experience" data-id="${e.id}">Delete</button>
    </div>
  </article>`;
}

async function renderExperiences() {
  const view = $('#view');
  view.innerHTML = '<div class="loading">Loading experiences…</div>';
  try {
    const [res] = await Promise.all([api('/api/experiences'), refreshOverview()]);
    S.experiences = res.experiences || [];
  } catch (e) {
    view.innerHTML = `<div class="alert danger">${esc(e.message)}</div>`;
    return;
  }
  const cards = S.experiences.length
    ? S.experiences.map(expCardHtml).join('')
    : '<div class="empty-state">No experiences yet. Add the first thing you did, played, fixed or learned.</div>';
  view.innerHTML = `
    <div class="pagehead">
      <div><h1>Experiences</h1><p class="sub">One raw note can become several posts. Lab, build, or life — all of it belongs here. Let any chat create the experience for you with <strong>Prompt</strong>, or paste its JSON with <strong>Import JSON</strong>.</p></div>
      <div class="head-actions">
        <button class="btn" type="button" data-action="exp-prompt">Prompt</button>
        <button class="btn" type="button" data-action="exp-import">Import JSON</button>
        <button class="btn primary" type="button" data-action="new-experience">+ New experience</button>
      </div>
    </div>
    ${S.expForm ? expFormHtml(S.expForm) : ''}
    <div class="explist">${cards}</div>
  `;
  if (S.expForm && !S.expForm.id) {
    const el = $('#expForm [data-exp-field="title"]');
    if (el) el.focus();
  }
}

function startEditExperience(id) {
  const e = (S.experiences || []).find(x => x.id === id);
  if (!e) return;
  S.expForm = {
    id: e.id, title: e.title, pillar: e.pillar, body: e.body || '', numbers: e.numbers || '',
    details: e.details || '', lesson: e.lesson || '', old_belief: e.old_belief || '', happened_on: e.happened_on || '',
    link: e.link || '', images: e.images || [],
  };
  renderExperiences();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function deleteExperience(id) {
  if (!confirm('Delete this experience? Its derived posts stay, but become unlinked.')) return;
  try {
    await api('/api/experiences/' + id, { method: 'DELETE' });
    if (S.expForm && S.expForm.id === id) S.expForm = null;
    toast('Experience deleted.', 'ok');
  } catch (e) { toast(e.message, 'err'); return; }
  await ensurePosts();
  await renderExperiences();
}

function promptModalHtml(title, p, sub) {
  return `
    <p class="sub muted">${esc(sub)}</p>
    <pre class="fpreview promptbox" id="expPromptText">${esc(p)}</pre>
    <div class="modal-actions">
      <button class="btn" type="button" data-action="close-modal">Close</button>
      <button class="btn primary" type="button" data-action="copy-exp-prompt">Copy prompt</button>
    </div>
  `;
}

async function fetchExperiencePrompt(kind) {
  const res = await api('/api/experience-prompt?kind=' + encodeURIComponent(kind || 'notes'));
  S.expPromptKinds = res.kinds || S.expPromptKinds || [];
  S.expPromptKind = res.kind || kind || 'notes';
  S.expPrompt = res.prompt || '';
  return res;
}

function expPromptModalHtml() {
  const kinds = S.expPromptKinds || [];
  const chips = kinds.map(k => `<button type="button" class="btn small ${k.key === S.expPromptKind ? 'active' : ''}" data-action="pick-exp-prompt" data-kind="${esc(k.key)}">${esc(k.label)}</button>`).join('');
  const cur = kinds.find(k => k.key === S.expPromptKind) || {};
  return `
    <div class="expkinds" role="group" aria-label="Experience kind">${chips}</div>
    <p class="sub muted" id="expPromptHint">${esc(cur.hint || '')}</p>
    <p class="sub muted">Copy this into any chat, then paste your notes (or for a link kind, the URL and your take) after it. If the chat can reach TweetLab, it POSTs the experience itself with every field filled. Otherwise it returns JSON for “Import JSON”. It never posts to X.</p>
    <pre class="fpreview promptbox" id="expPromptText">${esc(S.expPrompt || '')}</pre>
    <div class="modal-actions">
      <button class="btn" type="button" data-action="close-modal">Close</button>
      <button class="btn primary" type="button" data-action="copy-exp-prompt">Copy prompt</button>
    </div>
  `;
}

async function openExperiencePrompt() {
  try {
    await fetchExperiencePrompt(S.expPromptKind || 'notes');
  } catch (e) { toast(e.message, 'err'); return; }
  showModal('Experience prompt — works in any chat', expPromptModalHtml());
}

async function pickExpPromptKind(kind) {
  try {
    await fetchExperiencePrompt(kind);
  } catch (e) { toast(e.message, 'err'); return; }
  $$('#modalRoot [data-action="pick-exp-prompt"]').forEach(b => b.classList.toggle('active', b.dataset.kind === S.expPromptKind));
  const pre = $('#expPromptText'); if (pre) pre.textContent = S.expPrompt || '';
  const cur = (S.expPromptKinds || []).find(k => k.key === S.expPromptKind);
  const hint = $('#expPromptHint'); if (hint && cur) hint.textContent = cur.hint || '';
  pre && (pre.scrollTop = 0);
}

async function copyUpdatePrompt(id) {
  try {
    const res = await api('/api/experiences/' + id + '/update-prompt');
    const text = res.prompt || '';
    const ok = await copyText(text);
    if (ok) {
      toast('Update prompt copied. Paste it into any chat with what changed.', 'ok');
    } else {
      S.expPrompt = text;
      showModal('Update experience prompt', promptModalHtml('Update experience prompt', text,
        'Copy this into any chat with what changed. It will update the experience via PUT and never posts to X.'));
    }
  } catch (e) { toast(e.message, 'err'); }
}

async function copyExpPrompt() {
  let text = S.expPrompt;
  if (!text) {
    try { await fetchExperiencePrompt(S.expPromptKind || 'notes'); text = S.expPrompt; } catch (e) { toast(e.message, 'err'); return; }
  }
  const ok = await copyText(text);
  toast(ok ? 'Prompt copied. Paste it into any chat.' : 'Copy failed. Select the prompt text and copy it manually.', ok ? 'ok' : 'err');
}

function fallbackCopy(text) {
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch (e) { return false; }
}

function openExperienceImport() {
  showModal('Import experience JSON', `
    <p class="sub muted">Paste the JSON block a chat returned (code fences are fine). This always creates a new experience; then pick which tweet variants to turn into drafts.</p>
    <textarea id="expImportText" rows="12" spellcheck="false" placeholder='{"title": "…", "pillar": "lab", "numbers": "…", "body": "…", "details": ["…"], "lesson": "…"}'></textarea>
    <div class="modal-actions">
      <button class="btn" type="button" data-action="close-modal">Cancel</button>
      <button class="btn primary" type="button" data-action="import-exp-save">Import experience</button>
    </div>
  `);
  const ta = $('#expImportText');
  if (ta) ta.focus();
}

async function importExperience() {
  const ta = $('#expImportText');
  const text = ta ? ta.value.trim() : '';
  if (!text) { toast('Paste the experience JSON first.', 'warn'); return; }
  try {
    const res = await api('/api/experiences/import', { method: 'POST', body: { text: text } });
    const exp = res.experience;
    closeModal();
    S.experiences = (await api('/api/experiences')).experiences || [];
    await refreshOverview();
    await renderExperiences();
    toast(`Imported experience #${exp.id} — ${exp.title}.`, 'ok');
    await openGenerate(exp.id);
  } catch (e) { toast(e.message, 'err'); }
}

async function openGenerate(expId) {
  try {
    const [res] = await Promise.all([api('/api/experiences/' + expId + '/generate', { method: 'POST', body: {} })]);
    const exp = (S.experiences || []).find(e => e.id === expId);
    const variants = (res.variants || []).map(v => Object.assign({}, v, { checked: !v.over_limit }));
    if (!variants.length) { toast('Add a body, numbers, details or lesson first — then generate.', 'warn'); return; }
    S.generating = { expId: expId, expTitle: exp ? exp.title : ('#' + expId), variants: variants };
    renderGenerateModal();
  } catch (e) { toast(e.message, 'err'); }
}

function renderGenerateModal() {
  const g = S.generating;
  if (!g) return;
  const cards = g.variants.map((v, i) => `
    <div class="gencard ${v.over_limit ? 'over' : ''}">
      <div class="genhead">
        <label class="genpick"><input type="checkbox" data-gen-check="${i}" ${v.checked ? 'checked' : ''}><strong>${esc(v.label)}</strong></label>
        ${formatChip(v.format, v.format_label)}
        <span class="gencount ${v.over_limit ? 'danger' : 'muted'}" id="genCnt-${i}">${v.x_chars} / ${v.limit}${v.over_limit ? ' · over limit' : ''}</span>
      </div>
      <textarea rows="5" data-gen-idx="${i}">${esc(v.text)}</textarea>
      <p class="hint">${esc(v.desc || '')}</p>
    </div>`).join('');
  showModal('Generate posts — ' + g.expTitle, `
    <p class="sub muted">Pick the variants you want and edit them here first. Quote variants attach to the long post once it has been posted.</p>
    <div class="genlist">${cards}</div>
    <div class="modal-actions">
      <button class="btn" type="button" data-action="close-modal">Cancel</button>
      <button class="btn primary" type="button" data-action="gen-save">Create drafts</button>
    </div>
  `);
}

async function saveGeneratedDrafts() {
  const g = S.generating;
  if (!g) return;
  const expId = g.expId;
  const picked = g.variants.filter(v => v.checked);
  if (!picked.length) { toast('Select at least one variant first.', 'warn'); return; }
  if (picked.some(v => v.x_chars > v.limit)) { toast('A selected variant is over the character limit. Shorten it or uncheck it.', 'err'); return; }
  const drafts = picked.map(v => ({ template: v.template, format: v.format, text: v.text }));
  try {
    const res = await api('/api/experiences/' + expId + '/drafts', { method: 'POST', body: { drafts: drafts } });
    closeModal();
    toast(`Created ${res.posts.length} draft(s). Review them in Posts, then schedule or auto-plan.`, 'ok');
    S.postsFilter = { status: 'draft', pillar: 'all' };
    await go('posts');
  } catch (e) { toast(e.message, 'err'); }
}

/* ==========================================================================
   SETUP
   ========================================================================== */

async function renderSetup() {
  const view = $('#view');
  view.innerHTML = '<div class="loading">Loading setup…</div>';
  await refreshOverview();
  const ov = S.overview;
  const st = ov.settings;
  const a = ov.account;
  const slotRows = ov.slots.map(s =>
    `<li><span class="slot-time">${esc(s.time)}</span>${pill(s.pillar)}<span class="muted">${esc(ov.pillars[s.pillar].hint)}</span></li>`
  ).join('') + `<li><span class="slot-time">${esc(ov.long_slot.time)}</span><span class="chip fmt-long">Long post</span><span class="muted">Sundays — weekly write-up that quote posts can reference.</span></li>`;
  view.innerHTML = `
    ${a.configured ? '' : '<div class="alert warn"><strong>Welcome to TweetLab.</strong> First, tell TweetLab which X account this is. Your name and handle are stored only in your local database.</div>'}
    <div class="pagehead"><div><h1>Setup</h1><p class="sub">Account identity, automation, and how the server runs.</p></div></div>
    <div class="setupgrid">
      <section class="panel">
        <h2>Your account</h2>
        <label class="field"><span>Display name</span><input type="text" id="setName" maxlength="60" value="${esc(st.account_name || '')}" placeholder="e.g. Your Name"></label>
        <label class="field"><span>X handle</span><input type="text" id="setHandle" maxlength="16" value="${esc(st.account_handle || '')}" placeholder="@yourhandle"></label>
        <p class="hint">Used on the X preview card and in the header. Nothing is sent anywhere.</p>
        <button class="btn primary" type="button" data-action="save-account">Save account</button>
      </section>
      <section class="panel">
        <h2>Session</h2>
        <p>${a.ready ? '<span class="statusbadge posted">ready</span> X session cookie loaded via tweetkit-x.' : `<span class="statusbadge failed">not ready</span> ${esc(a.error || 'Session cookie missing.')}`}</p>
        <p class="muted">${a.configured ? esc(a.handle) : '@you'} · ${esc(a.name)} · user id ${esc(a.user_id || '—')}</p>
        <p class="hint">Posting uses <code>tweetkit-x</code> with your logged-in browser session (free, unofficial). Export your X session cookie to <code>~/.config/tweetkit/cookie.txt</code> (or set <code>TWEETLAB_COOKIE</code>). No API key, no per-post billing. Low volume, own account only.</p>
      </section>
      <section class="panel">
        <h2>Automation</h2>
        <label class="toggle"><input type="checkbox" id="setAutopost" ${st.autopost ? 'checked' : ''}><span><strong>Autopost scheduled posts</strong><br><span class="muted">When off, due posts wait for the “Post now” button.</span></span></label>
        <label class="field"><span>Max posts per day (safety cap)</span><input type="number" id="setMax" min="1" max="10" value="${st.max_per_day}"></label>
        <p class="hint" style="margin-bottom:10px">Both autopost and manual “Post now” count toward the daily cap.</p>
        <button class="btn primary" type="button" data-action="save-settings">Save settings</button>
      </section>
      <section class="panel">
        <h2>Daily slots (${esc(ov.tz)})</h2>
        <ul class="slotlist">${slotRows}</ul>
        <p class="hint">Three posts/day max; fewer is fine. Edit the slot times and pillar hints in <code>core.py</code>.</p>
      </section>
      <section class="panel">
        <h2>Scheduler</h2>
        <p class="muted">Run the server wherever it should live. <code>tweetlab-web.service</code>-style systemd unit serves <code>http://127.0.0.1:8787</code> (localhost only) and a timer calls <code>tweetlab publish-due</code> every minute. The UI has no login: never expose port 8787 publicly; use SSH, a private tunnel, or a VPN for remote access.</p>
        <div class="row actions"><button class="btn" type="button" data-action="run-due">Run due now</button><button class="btn" type="button" data-action="reload-overview">Refresh</button></div>
        <h3>Recent activity</h3>
        <pre class="activity">${esc((ov.activity || []).join('\n') || 'No activity yet.')}</pre>
      </section>
      <section class="panel wide">
        <h2>Terminal &amp; SSH</h2>
        <pre class="codeblock"># Basic commands (from the project folder)
python3 app.py serve          # web UI on http://127.0.0.1:8787
python3 app.py status         # account, autopost, counts, next posts
python3 app.py exp prompt     # copy-paste prompt for any chat → new experience
python3 app.py exp add -f exp.json # import a fenced/raw JSON experience
python3 app.py publish-due --dry-run

# Always-on host with systemd
sudo systemctl status tweetlab-web tweetlab-runner.timer
tail -n 50 ~/.local/state/tweetlab-runner.log ~/.local/state/tweetlab-web.err.log

# From another computer (SSH tunnel, then open http://127.0.0.1:8787)
ssh -N -L 8787:127.0.0.1:8787 &lt;user&gt;@&lt;host&gt;</pre>
        <p class="hint">The app has no login, so keep it on localhost or behind a private tunnel/VPN. See README.md for install, systemd/launchd units, and environment variables.</p>
      </section>
      <section class="panel wide">
        <h2>Data</h2>
                  <p class="muted">SQLite database: <code>${esc(ov.db_path)}</code> (mode 600). Backup = copy this file. Long posts post as threads (≤280 per tweet) — free X accounts can’t use long-form notes. Any chat can create an experience with the prompt in Experiences → Prompt, or via <code>POST /api/experiences</code>.</p>
      </section>
    </div>
  `;
}

async function saveAccount() {
  const name = $('#setName').value.trim();
  const handle = $('#setHandle').value.trim();
  try {
    await api('/api/settings', { method: 'PUT', body: { account_name: name, account_handle: handle } });
    toast('Account saved.', 'ok');
    await renderSetup();
  } catch (e) { toast(e.message, 'err'); }
}

async function saveSettings() {
  const autopost = $('#setAutopost').checked;
  const max = Number($('#setMax').value);
  try {
    await api('/api/settings', { method: 'PUT', body: { autopost: autopost, max_per_day: max } });
    toast('Settings saved.', 'ok');
    await renderSetup();
  } catch (e) { toast(e.message, 'err'); }
}

async function runDueNow() {
  try {
    const res = await api('/api/run-due', { method: 'POST', body: {} });
    const results = res.results || [];
    const bad = results.filter(r => !r.ok);
    const okN = results.filter(r => r.ok).length;
    if (res.busy) toast((res.messages || []).join(' ') || 'Another run is in progress.', 'warn');
    else if (res.skipped) toast('Skipped: ' + res.skipped, 'warn');
    else if (!results.length) toast((res.messages || []).join(' ') || 'Nothing is due.', res.messages && res.messages.length ? 'warn' : 'ok');
    else {
      let msg = `Posted ${okN}` + (bad.length ? `, failed ${bad.length}: ${bad[0].message}` : '.');
      if (res.messages && res.messages.length) msg += ' ' + res.messages[0];
      toast(msg, bad.length ? 'err' : 'ok');
    }
  } catch (e) { toast(e.message, 'err'); }
  await refreshOverview();
  await ensurePosts();
  if (S.tab === 'setup') await renderSetup();
  else await render();
}

/* ==========================================================================
   EVENTS
   ========================================================================== */

document.addEventListener('click', async (ev) => {
  const tabBtn = ev.target.closest('#tabs [data-tab]');
  if (tabBtn) { ev.preventDefault(); await go(tabBtn.dataset.tab); return; }

  // Click on the dimmed backdrop (not inside the dialog) closes the dialog.
  if (ev.target.classList && ev.target.classList.contains('modal-backdrop')) { closeModal(); return; }

  const el = ev.target.closest('[data-action]');
  if (!el) return;
  const action = el.dataset.action;
  const id = el.dataset.id ? Number(el.dataset.id) : null;

  if (action === 'close-modal') { closeModal(); return; }

  if (el.tagName === 'A') ev.preventDefault();
  try {
    switch (action) {
      case 'auto-plan': await doAutoPlan(); break;
      case 'new-post': await newPost({ pillar: el.dataset.pillar || 'lab', at: el.dataset.at || null, format: el.dataset.format || 'tweet' }); break;
      case 'open-post': await openPost(id); break;
      case 'post-now': await postNow(id); break;
      case 'unschedule': await unschedulePost(id); break;
      case 'retry': await retryPost(id); break;
      case 'open-x': await openXPost(id); break;
      case 'mark-posted': await markPostedFromList(id); break;
      case 'delete-post': await deletePost(id); break;
      case 'filter-posts':
        if (el.dataset.status) S.postsFilter.status = el.dataset.status;
        if (el.dataset.pillar) S.postsFilter.pillar = el.dataset.pillar;
        await renderPosts();
        break;
      case 'set-pillar':
        syncFromDom();
        if (S.editor && S.editor.status !== 'posted') { S.editor.pillar = el.dataset.pillar; renderWrite(); }
        break;
      case 'save-editor': await persistEditor({ toast: true }); break;
      case 'editor-post-now': await editorPostNow(); break;
      case 'editor-open-x': await editorOpenX(); break;
      case 'editor-mark-posted': await editorMarkPosted(); break;
      case 'editor-retry': await editorRetry(); break;
      case 'editor-delete': if (S.editor && S.editor.id) await deletePost(S.editor.id); break;
      case 'editor-new': S.editor = blankEditor(); S.analysis = null; S.threadOpen = false; renderWrite(); focusEditor(); break;
      case 'toggle-thread': S.threadOpen = !S.threadOpen; updateRightPanel(); break;
      case 'add-thread-part': {
        if (!S.editor || S.editor.status === 'posted' || S.editor.format !== 'long') break;
        if (!Array.isArray(S.editor.parts)) S.editor.parts = splitLocalForThread(S.editor.text || '');
        S.editor.parts.push('');
        renderWrite();
        focusEditor();
        break;
      }
      case 'remove-thread-part': {
        if (!S.editor || S.editor.status === 'posted') break;
        const idx = Number(el.dataset.part);
        if (Array.isArray(S.editor.parts) && S.editor.parts.length > 1 && idx >= 0 && idx < S.editor.parts.length) {
          S.editor.parts.splice(idx, 1);
          S.editor.text = S.editor.parts.filter(p => String(p || '').trim()).join('\n\n');
          S.analysis = null;
          renderWrite();
        }
        break;
      }
      case 'convert-to-thread': {
        if (!S.editor || S.editor.status === 'posted') break;
        syncFromDom();
        let parts = splitLocalForThread(S.editor.text || '');
        parts = parts.concat(['']);
        S.editor.format = 'long';
        S.editor.parts = parts;
        S.editor.text = parts.filter(p => String(p || '').trim()).join('\n\n');
        S.editor.quote_of = null;
        S.threadOpen = false;
        S.analysis = null;
        renderWrite();
        focusEditor();
        toast('Thread mode. Add the next tweet in the new box and post as a thread.', 'ok');
        break;
      }
      case 'remove-image': {
        if (!S.editor || S.editor.status === 'posted') break;
        const idx = Number(el.dataset.index);
        if (Array.isArray(S.editor.images) && idx >= 0 && idx < S.editor.images.length) {
          S.editor.images.splice(idx, 1);
          renderWrite();
        }
        break;
      }
      case 'quick-slot': await quickSlot(el.dataset.pillar, el.dataset.time); break;
      case 'copy-update-prompt': await copyUpdatePrompt(id); break;
      case 'use-formula': openFormula(el.dataset.key); break;
      case 'formula-to-editor': await formulaToEditor(); break;
      case 'new-experience': S.expForm = blankExperience(); await renderExperiences(); break;
      case 'exp-prompt': await openExperiencePrompt(); break;
      case 'pick-exp-prompt': await pickExpPromptKind(el.dataset.kind || 'notes'); break;
      case 'copy-exp-prompt': await copyExpPrompt(); break;
      case 'exp-import': openExperienceImport(); break;
      case 'import-exp-save': await importExperience(); break;
      case 'cancel-exp': S.expForm = null; await renderExperiences(); break;
      case 'edit-experience': startEditExperience(id); break;
      case 'generate': await openGenerate(id); break;
      case 'delete-experience': await deleteExperience(id); break;
      case 'gen-save': await saveGeneratedDrafts(); break;
      case 'save-settings': await saveSettings(); break;
      case 'save-account': await saveAccount(); break;
      case 'run-due': await runDueNow(); break;
      case 'reload-overview': await renderSetup(); break;
      default: break;
    }
  } catch (e) {
    toast(e.message || String(e), 'err');
  }
});

document.addEventListener('input', (ev) => {
  const t = ev.target;
  if (t.classList && t.classList.contains('tpart') && S.editor) {
    const i = Number(t.dataset.part);
    if (!Array.isArray(S.editor.parts)) S.editor.parts = [];
    S.editor.parts[i] = t.value;
    S.editor.text = S.editor.parts.filter(p => String(p || '').trim()).join('\n\n');
    const c = $(`[data-tcount="${i}"]`);
    if (c) {
      const n = xLenLocal(t.value);
      c.textContent = `${n} / ${X_MAX}` + (n > X_MAX ? ' · will auto-split' : '');
      c.className = 'tcount ' + (n > X_MAX ? 'over' : (n ? 'good' : ''));
    }
    const box = $('#editorError');
    if (box) box.classList.add('hidden');
    queueAnalyze();
  } else if (t.id === 'fText' && S.editor) {
    S.editor.text = t.value;
    const box = $('#editorError');
    if (box) box.classList.add('hidden');
    queueAnalyze();
  } else if (t.id === 'fReplyTo' && S.editor) {
    S.editor.reply_to = t.value;
    updateRightPanel();
  } else if (t.id === 'fAt') {
    const btn = $('#btnPrimarySave');
    if (S.editor) {
      S.editor.scheduled_at = t.value ? t.value.slice(0, 16).replace('T', ' ') : null;
      if (btn) {
        const has = !!t.value;
        btn.textContent = has ? ((S.editor.id && S.editor.status === 'scheduled') ? 'Save' : 'Schedule') : 'Save draft';
      }
      updateRightPanel();
    }
  } else if (t.dataset && t.dataset.formulaField !== undefined) {
    updateFormulaPreview();
  } else if (t.dataset && t.dataset.genIdx !== undefined && S.generating) {
    const i = Number(t.dataset.genIdx);
    const v = S.generating.variants[i];
    if (!v) return;
    v.text = t.value;
    v.x_chars = xLenLocal(t.value);
    v.over_limit = v.x_chars > v.limit;
    const c = $('#genCnt-' + i);
    if (c) {
      c.textContent = v.x_chars + ' / ' + v.limit + (v.over_limit ? ' · over limit' : '');
      c.className = 'gencount ' + (v.over_limit ? 'danger' : 'muted');
    }
    const card = t.closest('.gencard');
    if (card) card.classList.toggle('over', v.over_limit);
  }
});

document.addEventListener('change', async (ev) => {
  const t = ev.target;
  if (t.id === 'fPostSelect' && S.editor) {
    if (!t.value) {
      S.editor = blankEditor();
      S.analysis = null;
      S.threadOpen = false;
      renderWrite();
      focusEditor();
    } else {
      await openPost(Number(t.value));
    }
    return;
  }
  if (t.id === 'fImages') {
    await uploadEditorImages(Array.from(t.files || []));
    return;
  }
  if (t.id === 'fFormat' && S.editor) {
    syncFromDom();
    const prev = S.editor.format;
    S.editor.format = t.value;
    if (t.value === 'long' && prev !== 'long') {
      S.editor.parts = splitLocalForThread(S.editor.text || '');
    } else if (t.value !== 'long' && prev === 'long') {
      S.editor.text = (S.editor.parts || []).filter(p => String(p || '').trim()).join('\n\n');
      S.editor.parts = null;
    }
    if (t.value !== 'quote') S.editor.quote_of = null;
    S.threadOpen = false;
    S.analysis = null;
    renderWrite();
  } else if (t.id === 'fQuote' && S.editor) {
    S.editor.quote_of = t.value ? Number(t.value) : null;
    S.analysis = null;
    updateRightPanel();
  } else if (t.dataset && t.dataset.genCheck !== undefined && S.generating) {
    const i = Number(t.dataset.genCheck);
    if (S.generating.variants[i]) S.generating.variants[i].checked = t.checked;
  }
});

document.addEventListener('submit', async (ev) => {
  if (ev.target.id !== 'expForm') return;
  ev.preventDefault();
  const form = ev.target;
  const data = {};
  $$('[data-exp-field]', form).forEach(el => { data[el.dataset.expField] = el.value; });
  const editingId = form.dataset.id ? Number(form.dataset.id) : null;
  try {
    if (editingId) await api('/api/experiences/' + editingId, { method: 'PUT', body: data });
    else await api('/api/experiences', { method: 'POST', body: data });
    S.expForm = null;
    toast(editingId ? 'Experience updated.' : 'Experience saved. Hit “Generate posts” to turn it into tweets.', 'ok');
    await renderExperiences();
  } catch (e) { toast(e.message, 'err'); }
});

document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape') {
    const root = $('#modalRoot');
    if (root && root.innerHTML) closeModal();
  }
});

window.addEventListener('hashchange', async () => {
  const h = (location.hash || '').replace('#', '');
  if (TABS.includes(h) && h !== S.tab) await go(h);
});

/* ---------- boot ---------- */

async function init() {
  try {
    const [ov] = await Promise.all([refreshOverview(), ensureFormulas()]);
    S.overview = ov;
  } catch (e) {
    $('#view').innerHTML = `<div class="alert danger">${esc(e.message)}</div>`;
    return;
  }
  const h = (location.hash || '').replace('#', '');
  // First run: nothing configured yet — take the user straight to Setup.
  S.tab = TABS.includes(h) ? h : (ov.account.configured ? 'planner' : 'setup');
  updateTabs();
  await go(S.tab);
}

init();
