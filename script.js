const API_BASE =
  window.API_BASE ||
  localStorage.getItem('api_base') ||
  'http://repport-by-xyz-dev.vercel.app';

function api(path) { return API_BASE + path; }

let lastFrameSeq = -1;
let hasRenderedFrame = false;
let lastAccountsJson = '';
let lastReportLogCount = -1;
let newAccountPlatform = 'tiktok';

const canvas = document.getElementById('canvas');
const ctx = canvas.getContext('2d');
const frameTag = document.getElementById('frame-tag');
const overlay = document.getElementById('overlay');
const overlayTitle = document.getElementById('overlay-title');
const overlayMsg = document.getElementById('overlay-msg');

async function pollFrame() {
  try {
    const r = await fetch(api('/api/frame?t=' + Date.now()));
    if (r.ok) {
      const data = await r.json();
      if (data.frame && data.seq !== lastFrameSeq) {
        lastFrameSeq = data.seq;
        const img = new Image();
        img.onload = () => {
          if (canvas.width !== img.width) canvas.width = img.width;
          if (canvas.height !== img.height) canvas.height = img.height;
          ctx.drawImage(img, 0, 0);
          frameTag.textContent = `frame #${data.seq} · ${img.width}×${img.height}`;
          hasRenderedFrame = true;
          overlay.classList.add('hidden');
        };
        img.src = 'data:image/jpeg;base64,' + data.frame;
      }
    }
  } catch (e) {}
  requestAnimationFrame(pollFrame);
}

async function pollStatus() {
  try {
    const r = await fetch(api('/api/status'));
    const d = await r.json();
    setPill('pill-chrome', 'val-chrome', d.chrome_attached ? 'ok' : (d.attach_status === 'healing' ? 'warn' : 'err'), d.chrome_attached ? 'attached' : d.attach_status);
    setPill('pill-login', 'val-login', d.logged_in ? 'ok' : 'err', d.logged_in ? 'in' : 'out');
    let platClass = 'err', platVal = '—';
    if (d.current_target && d.current_target.platform) {
      platClass = d.current_target.platform === 'youtube' ? 'warn' : 'ok';
      platVal = d.current_target.platform.toUpperCase();
    } else if (d.current_platform) {
      platClass = d.current_platform === 'youtube' ? 'warn' : 'ok';
      platVal = d.current_platform.toUpperCase();
    }
    setPill('pill-platform', 'val-platform', platClass, platVal);
    const stats = d.report_stats || { success: 0, failed: 0, total: 0 };
    document.getElementById('stat-success').textContent = stats.success;
    document.getElementById('stat-failed').textContent = stats.failed;
    document.getElementById('stat-total').textContent = stats.total;
    const badge = document.getElementById('report-badge');
    if (d.report_running) { badge.textContent = 'running'; badge.className = 'badge ok'; }
    else if (stats.total > 0) { badge.textContent = stats.failed === 0 ? 'done' : 'done*'; badge.className = 'badge ' + (stats.failed === 0 ? 'ok' : 'warn'); }
    else { badge.textContent = 'idle'; badge.className = 'badge'; }
    const accJson = JSON.stringify({ accounts: d.accounts, active: d.active_account_id, auto: d.auto_rotate, rpa: d.reports_per_account });
    if (accJson !== lastAccountsJson) {
      lastAccountsJson = accJson;
      renderAccounts(d.accounts || [], d.active_account_id);
      document.getElementById('acc-count').textContent = (d.accounts || []).length;
      document.getElementById('auto-rotate').checked = !!d.auto_rotate;
      document.getElementById('reports-per-account').value = d.reports_per_account || 3;
    }
    if (d.chrome_attached && hasRenderedFrame) { overlay.classList.add('hidden'); }
    else { overlay.classList.remove('hidden'); updateOverlay(d); }
  } catch (e) { setPill('pill-chrome', 'val-chrome', 'err', 'offline'); }
  setTimeout(pollStatus, 800);
}

function updateOverlay(d) {
  const s = d.attach_status;
  if (s === 'launching') { overlayTitle.textContent = 'Launching Chrome…'; overlayMsg.textContent = 'Menjalankan Chrome dengan profil automation.'; }
  else if (s === 'attaching') { overlayTitle.textContent = 'Attaching…'; overlayMsg.textContent = 'Terhubung ke Chrome.'; }
  else if (s === 'healing') { overlayTitle.textContent = 'Healing Chrome…'; overlayMsg.textContent = 'Chrome perlu relaunch.'; }
  else if (s === 'switching') { overlayTitle.textContent = 'Switching akun…'; overlayMsg.textContent = 'Restart Chrome dengan profil baru.'; }
  else if (d.chrome_attached && !hasRenderedFrame) { overlayTitle.textContent = 'Menunggu frame…'; overlayMsg.textContent = 'Chrome attached. Tunggu screencast.'; }
  else if (s === 'need_restart') { overlayTitle.textContent = 'Perlu Restart'; overlayMsg.textContent = 'Klik "Restart" di sidebar.'; }
  else { overlayTitle.textContent = 'Menunggu Chrome…'; overlayMsg.textContent = 'Tool sedang menyiapkan browser.'; }
}

function setPill(pillId, valId, cls, text) {
  document.getElementById(pillId).className = 'pill ' + cls;
  document.getElementById(valId).textContent = text;
}

function renderAccounts(accounts, activeId) {
  const el = document.getElementById('account-list');
  if (!accounts.length) { el.innerHTML = '<div class="empty">Belum ada akun.</div>'; return; }
  el.innerHTML = accounts.map(a => {
    const isActive = a.id === activeId;
    const plat = a.platform || 'tiktok';
    const platLabel = plat === 'youtube' ? 'YT' : 'TT';
    const statusCls = a.logged_in ? 'ok' : 'err';
    const statusText = a.logged_in ? '✓' : '✗';
    const switchBtn = isActive ? '<span class="active-tag">AKTIF</span>' : `<button onclick="switchAccount('${a.id}')">Switch</button>`;
    const delBtn = accounts.length > 1 && !isActive ? `<button class="danger" onclick="removeAccount('${a.id}')">×</button>` : '';
    return `<div class="account-row ${isActive ? 'active' : ''}">
      <div class="acc-info">
        <span class="plat-tag ${plat === 'youtube' ? 'yt' : 'tt'}">${platLabel}</span>
        <span class="acc-name">${escapeHtml(a.name)}</span>
        <span class="acc-status ${statusCls}">${statusText}</span>
      </div>
      <div class="acc-actions">${switchBtn}${delBtn}</div>
    </div>`;
  }).join('');
}

function setNewPlatform(p) {
  newAccountPlatform = p;
  document.getElementById('plat-tt').className = p === 'tiktok' ? 'active' : '';
  document.getElementById('plat-yt').className = p === 'youtube' ? 'active' : '';
}

async function addAccount() {
  const inp = document.getElementById('new-account-name');
  const name = inp.value.trim();
  if (!name) { alert('Isi nama akun'); return; }
  const r = await fetch(api('/api/accounts/add'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, platform: newAccountPlatform }) });
  const d = await r.json();
  if (d.ok) inp.value = '';
}

async function switchAccount(id) {
  if (!confirm('Switch ke akun ini?\nChrome akan restart, session tetap tersimpan.')) return;
  const r = await fetch(api('/api/accounts/switch'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) });
  const d = await r.json();
  if (!d.ok) alert('Switch gagal: ' + (d.err || 'unknown'));
}

async function removeAccount(id) {
  if (!confirm('Hapus akun ini?')) return;
  const r = await fetch(api('/api/accounts/remove'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) });
  const d = await r.json();
  if (!d.ok) alert('Gagal: ' + (d.err || 'unknown'));
}

async function toggleAutoRotate() { await fetch(api('/api/accounts/rotate-toggle'), { method: 'POST' }); }

async function setReportsPerAccount() {
  const val = parseInt(document.getElementById('reports-per-account').value) || 3;
  await fetch(api('/api/accounts/reports-per-account'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ value: val }) });
}

async function pollReportLogs() {
  try {
    const r = await fetch(api('/api/report-logs?t=' + Date.now()));
    if (!r.ok) return;
    const d = await r.json();
    const list = d.logs || [];
    if (list.length === lastReportLogCount) { setTimeout(pollReportLogs, 500); return; }
    lastReportLogCount = list.length;
    const el = document.getElementById('report-log');
    if (list.length === 0) { el.innerHTML = '<div class="empty">Belum ada report.</div>'; return; }
    const reversed = list.slice().reverse();
    el.innerHTML = reversed.map(e => {
      const okCls = e.ok ? 'ok' : 'err';
      const plat = e.platform || 'tiktok';
      const platLabel = plat === 'youtube' ? 'YT' : 'TT';
      const statusText = e.ok ? '✓' : '✗';
      return `<div class="report-entry ${okCls}">
        <span class="n">#${e.n}</span>
        <span class="plat-tag ${plat === 'youtube' ? 'yt' : 'tt'}">${platLabel}</span>
        <span class="acc">${escapeHtml(e.account || '?')}</span>
        <span class="status">${statusText}</span>
        <span class="info">${escapeHtml(e.info || '')}</span>
        <span class="time">${e.time}</span>
      </div>`;
    }).join('');
  } catch (e) {}
  setTimeout(pollReportLogs, 500);
}

async function apiAction(name, extra = {}) {
  try {
    const r = await fetch(api('/api/action'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: name, ...extra }) });
    const d = await r.json();
    if (!d.ok && d.err) alert('Error: ' + d.err);
    return d;
  } catch (e) { alert('Error: ' + e); return { ok: false }; }
}

async function detect() {
  const link = document.getElementById('link-input').value.trim();
  if (!link) { alert('Isi link dulu'); return; }
  const d = await apiAction('detect', { link });
  if (d.ok && d.need_capture) alert(`Target LIVE (${d.platform.toUpperCase()})!\n\n1. Report manual SEKALI di canvas\n2. Klik "Capture"\n3. Klik "Start"`);
}

async function capture() {
  const d = await apiAction('capture');
  if (d.ok) alert(`Captured [${d.platform.toUpperCase()}]!`);
}

async function startReport() {
  const d = await apiAction('report-start');
  if (d.need_capture) alert('Capture dulu — report manual sekali di canvas.');
}

function stopReport() { apiAction('report-stop'); }
function goLogin() { apiAction('go-login'); }
function goHome() { apiAction('go-home'); }
function reloadPage() { apiAction('reload'); }
function focusChrome() { apiAction('focus-chrome'); }
function restartChrome() { if (confirm('Restart Chrome? Session tetap aman.')) apiAction('restart-chrome'); }

async function sessionInfo() {
  const r = await fetch(api('/api/action'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'session-info' }) });
  const d = await r.json();
  if (!d.ok) { alert('Error: ' + (d.err || 'unknown')); return; }
  alert(`Platform: ${d.platform}\nAkun: ${d.account_name || '?'}\nProfile: ${d.profile_dir}\nLogged in: ${d.logged_in}\nCookies: ${d.cookies.length ? d.cookies.join(', ') : '(kosong)'}`);
}

canvas.addEventListener('click', async (e) => {
  const rect = canvas.getBoundingClientRect();
  const x = Math.round((e.clientX - rect.left) * (canvas.width / rect.width));
  const y = Math.round((e.clientY - rect.top) * (canvas.height / rect.height));
  await fetch(api('/api/mouse'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ type: 'click', x, y }) });
});

async function sendText() {
  const inp = document.getElementById('type-input');
  const text = inp.value;
  if (!text) return;
  await fetch(api('/api/type'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
  inp.value = '';
  await fetch(api('/api/key'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key: 'Enter' }) });
}

function escapeHtml(s) {
  if (!s) return '';
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

pollFrame();
pollStatus();
pollReportLogs();
