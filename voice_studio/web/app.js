// Voice Studio web UI. Talks to the local server's /api endpoints.
{
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const PLAY = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M8 5v14l11-7z"/></svg>';
const PAUSE = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M7 6h4v12H7zm6 0h4v12h-4z"/></svg>';
const COLORS = ['#e8402a','#1f4fd1','#2a8a5a','#8a4fc4','#c47a12','#0f7d8c'];
const PRESET_TEXTS = [
  'Xin chào, mình là trợ lý giọng nói chạy hoàn toàn trên máy tính của bạn. Hôm nay trời Hà Nội se lạnh, nhớ mặc thêm áo ấm khi ra đường nhé!',
  'Hello and welcome. This voice was generated offline on my own computer, and no data ever left this machine.',
  'Chào mọi người, hôm nay mình sẽ hướng dẫn cách deploy một ứng dụng web lên server. Let’s get started!',
  'Ôi trời, nghe buồn cười quá [cười]. Thôi được rồi, để mình kể tiếp nhé [hắng giọng].'
];
const VI_RE = /[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]/i;

const store = {
  get(k, d) { try { const v = localStorage.getItem('vs-' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('vs-' + k, JSON.stringify(v)); } catch {} }
};
const st = {
  token: store.get('token', ''), status: null, presets: [], custom: [], trained: [], hist: [],
  voice: store.get('voice', null), tab: store.get('tab', 'custom'), busy: false,
  take: null, buffers: new Map(), refBlob: null
};
const audio = new Audio();
let playingId = null;

// ---------- api ----------
async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (st.token) headers.Authorization = 'Bearer ' + st.token;
  if (opts.json !== undefined) { headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(path, Object.assign({}, opts, { headers }));
  if (r.status === 401 && path !== '/api/login') { showLogin(); throw new Error('Cần đăng nhập'); }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : (j.detail?.[0]?.msg || msg); } catch {}
    throw new Error(msg);
  }
  return r;
}
const getJSON = async (p, o) => (await api(p, o)).json();
const withToken = url => st.token ? url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(st.token) : url;

let toastT;
function toast(msg, ok = false) {
  const t = $('toast'); t.textContent = msg; t.className = 'toast' + (ok ? ' ok' : '');
  clearTimeout(toastT); toastT = setTimeout(() => t.textContent = '', 6000);
}

// ---------- login ----------
function showLogin() { $('login').hidden = false; $('pw').focus(); }
$('loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    const j = await getJSON('/api/login', { method: 'POST', json: { password: $('pw').value } });
    st.token = j.token; store.set('token', j.token); $('login').hidden = true; $('pw').value = '';
    await loadAll();
  } catch (err) { $('loginErr').textContent = err.message; }
});

// ---------- status ----------
async function pollStatus() {
  try {
    const s = await getJSON('/api/status');
    const first = !st.status || st.status.state !== s.state;
    st.status = s;
    const chip = $('stState');
    chip.className = 'chip ' + (s.state === 'ready' ? 'ok' : s.state === 'error' ? 'err' : 'load');
    chip.lastElementChild.textContent = s.state === 'ready' ? (s.queue ? `Đang bận · ${s.queue} lượt` : 'Sẵn sàng · offline')
      : s.state === 'error' ? 'Model lỗi' : 'Đang nạp model…';
    chip.title = s.error || s.engine;
    $('stDevice').innerHTML = 'Thiết bị <b>' + esc(s.device) + '</b>';
    $('stHost').innerHTML = 'Máy <b>' + esc(s.host) + '</b>';
    if (s.state === 'error') toast('Không nạp được model: ' + s.error);
    if (first && s.state === 'ready') await loadVoices();
    updateGo();
    if (s.auth_required && !st.token) showLogin();
  } catch (e) {
    $('stState').className = 'chip err'; $('stState').lastElementChild.textContent = 'Mất kết nối';
  }
  setTimeout(pollStatus, st.status?.state === 'ready' && !st.busy ? 5000 : 1500);
}

// ---------- voices ----------
async function loadVoices() {
  const j = await getJSON('/api/voices');
  st.presets = j.presets; st.custom = j.custom; st.trained = j.trained || [];
  const all = [...st.trained.filter(v => v.usable), ...st.custom, ...st.presets];
  if (!all.find(v => v.id === st.voice)) st.voice = (all[0] || {}).id || null;
  if (!st.custom.length && st.tab === 'custom' && st.presets.length) st.tab = 'preset';
  renderVoices();
}
function renderVoices() {
  for (const b of $('tabs').children) b.setAttribute('aria-selected', b.dataset.t === st.tab);
  const q = $('vsearch').value.trim().toLowerCase();
  const list = (st.tab === 'custom' ? st.custom : st.tab === 'trained' ? st.trained : st.presets)
    .filter(v => !q || (v.name + ' ' + (v.desc || '')).toLowerCase().includes(q));
  $('vcount').textContent = `${st.custom.length} clone · ${st.trained.length} đã train · ${st.presets.length} có sẵn`;
  if (!list.length) {
    $('voices').innerHTML = `<p class="none">${st.tab === 'custom'
      ? (q ? 'Không có giọng nào khớp.' : 'Chưa có giọng clone nào. Mở mục “Clone giọng mới” bên dưới để thêm giọng của bạn.')
      : st.tab === 'trained' ? (q ? 'Không có giọng nào khớp.' : 'Chưa có giọng đã train. Thu 10–30 phút giọng rồi train trên máy có GPU NVIDIA (xem README, mục Train giọng).')
      : (st.status?.state === 'ready' ? 'Không có giọng nào khớp.' : 'Đang nạp danh sách giọng…')}</p>`;
    return;
  }
  $('voices').innerHTML = list.map((v, i) => {
    const sub = v.kind === 'custom' ? `Clone · mẫu ${v.duration} giây${v.source ? ' · từ ' + v.source : ''}`
      : v.kind === 'trained' && !v.usable ? 'Cần cài thêm: bash scripts/install.sh --trained' : (v.desc || '');
    const acts = v.kind === 'custom' ? `<span class="vact">
        <button type="button" class="icon" data-sample="${esc(v.id)}" title="Nghe giọng mẫu">▶</button>
        <a class="icon" href="${esc(withToken('/api/voices/' + v.id + '/export'))}" download title="Xuất file .zip để mang sang máy khác" style="display:grid;place-items:center;text-decoration:none">⇩</a>
        <button type="button" class="icon" data-delv="${esc(v.id)}" title="Xoá giọng">✕</button></span>`
      : (v.featured ? '<span class="vs">Nổi bật</span>' : '');
    const off = v.kind === 'trained' && !v.usable;
    return `<div class="voice${off ? ' off' : ''}" role="radio" tabindex="0" data-v="${esc(v.id)}" aria-checked="${v.id === st.voice}"${off ? ' aria-disabled="true"' : ''}>
      <span class="av" style="background:${COLORS[i % COLORS.length]}">${esc((v.name.trim()[0] || '?').toUpperCase())}</span>
      <span><span class="vn">${esc(v.name)}</span><br><span class="vs">${esc(sub)}</span></span>${acts}</div>`;
  }).join('');
}
$('tabs').addEventListener('click', e => { const b = e.target.closest('[data-t]'); if (!b) return; st.tab = b.dataset.t; store.set('tab', st.tab); renderVoices(); });
$('vsearch').addEventListener('input', renderVoices);
$('voices').addEventListener('click', async e => {
  const del = e.target.closest('[data-delv]'), smp = e.target.closest('[data-sample]');
  if (e.target.closest('a')) return;
  if (del) {
    const v = st.custom.find(x => x.id === del.dataset.delv);
    if (!v || del.dataset.confirm !== '1') { del.dataset.confirm = '1'; del.textContent = 'Xoá?'; setTimeout(() => { del.dataset.confirm = ''; del.textContent = '✕'; }, 3000); return; }
    try { await api('/api/voices/' + v.id, { method: 'DELETE' }); toast('Đã xoá giọng “' + v.name + '”.', true); await loadVoices(); } catch (err) { toast(err.message); }
    return;
  }
  if (smp) { playUrl('sample:' + smp.dataset.sample, '/api/voices/' + smp.dataset.sample + '/sample'); return; }
  const card = e.target.closest('[data-v]'); if (!card || card.getAttribute('aria-disabled') === 'true') return;
  st.voice = card.dataset.v; store.set('voice', st.voice); renderVoices(); updateGo();
});
$('voices').addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[data-v]')) { e.preventDefault(); e.target.click(); } });

// ---------- clone: record or pick a file, convert to WAV in the browser ----------
function encodeWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ');
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, 'data'); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); }
  return new Blob([buf], { type: 'audio/wav' });
}
async function toWav(blob) {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  try {
    const ab = await ctx.decodeAudioData(await blob.arrayBuffer());
    const n = Math.min(ab.length, Math.round(ab.sampleRate * 15)), mono = new Float32Array(n);
    for (let c = 0; c < ab.numberOfChannels; c++) { const d = ab.getChannelData(c); for (let i = 0; i < n; i++) mono[i] += d[i] / ab.numberOfChannels; }
    return { wav: encodeWav(mono, ab.sampleRate), dur: ab.duration };
  } finally { ctx.close(); }
}
async function setRef(blob, label) {
  try {
    const { wav, dur } = await toWav(blob);
    st.refBlob = wav;
    const p = $('refPreview'); if (p.src) URL.revokeObjectURL(p.src); p.src = URL.createObjectURL(wav); p.hidden = false;
    const warn = dur < 3 ? ' · Hơi ngắn, nên 3–8 giây' : dur > 15 ? ' · Chỉ dùng 15 giây đầu' : '';
    $('recInfo').textContent = `${label}: ${dur.toFixed(1)} giây${warn}`;
    $('vadd').disabled = false;
  } catch { st.refBlob = null; $('vadd').disabled = true; $('recInfo').textContent = 'Không đọc được file âm thanh này. Hãy thử WAV hoặc MP3.'; }
}
$('vfile').addEventListener('change', () => { const f = $('vfile').files[0]; if (f) { if (!$('vname').value) $('vname').value = f.name.replace(/\.[^.]+$/, ''); setRef(f, f.name); } });
let rec = null, recChunks = [], recTimer;
$('rec').addEventListener('click', async () => {
  if (rec) { rec.stop(); return; }
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    $('recInfo').textContent = 'Trình duyệt chỉ cho thu âm khi mở qua http://127.0.0.1 hoặc https. Hãy dùng nút Chọn file.'; return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } });
    rec = new MediaRecorder(stream); recChunks = [];
    rec.ondataavailable = e => recChunks.push(e.data);
    rec.onstop = () => {
      stream.getTracks().forEach(t => t.stop()); clearInterval(recTimer);
      $('rec').textContent = '● Thu âm'; $('rec').classList.remove('rec');
      setRef(new Blob(recChunks, { type: rec.mimeType }), 'Bản thu'); rec = null;
    };
    rec.start(); const t0 = Date.now();
    $('rec').classList.add('rec');
    recTimer = setInterval(() => {
      const s = (Date.now() - t0) / 1000; $('rec').textContent = `■ Dừng (${s.toFixed(0)}s)`;
      if (s >= 12) rec?.stop();
    }, 200);
    $('recInfo').textContent = 'Đang thu… đọc tự nhiên 5–8 giây rồi bấm Dừng.';
  } catch { $('recInfo').textContent = 'Không mở được micro. Hãy cho phép trình duyệt dùng micro.'; }
});
$('vadd').addEventListener('click', async () => {
  const name = $('vname').value.trim();
  if (!name) { $('vname').focus(); $('recInfo').textContent = 'Hãy đặt tên cho giọng.'; return; }
  if (!st.refBlob) return;
  const fd = new FormData(); fd.append('name', name); fd.append('file', st.refBlob, 'ref.wav');
  $('vadd').disabled = true; $('vadd').textContent = 'Đang phân tích…';
  try {
    const v = await getJSON('/api/voices', { method: 'POST', body: fd });
    st.voice = v.id; store.set('voice', v.id); st.tab = 'custom'; store.set('tab', 'custom');
    $('vname').value = ''; $('vfile').value = ''; st.refBlob = null; $('refPreview').hidden = true; $('recInfo').textContent = '';
    $('addBox').open = false; await loadVoices(); updateGo();
    toast('Đã lưu giọng “' + v.name + '”. Giờ bạn có thể tạo giọng với nó.', true);
  } catch (err) { $('recInfo').textContent = err.message; $('vadd').disabled = false; }
  $('vadd').textContent = 'Phân tích và lưu giọng';
});
$('vimport').addEventListener('change', async () => {
  const f = $('vimport').files[0]; if (!f) return;
  const fd = new FormData(); fd.append('file', f);
  try {
    const v = await getJSON('/api/voices/import', { method: 'POST', body: fd });
    toast(v.imported ? 'Đã nhập giọng “' + v.name + '”.' : 'Giọng “' + v.name + '” đã có sẵn trên máy này.', true);
    st.voice = v.id; st.tab = 'custom'; await loadVoices();
  } catch (err) { toast(err.message); }
  $('vimport').value = '';
});

// ---------- text ----------
const txt = $('txt');
function updCount() {
  const t = txt.value; $('count').textContent = `${t.length} / ${st.status?.max_text || 3000}`;
  $('detected').textContent = t.trim() ? 'Ngôn ngữ chính: ' + (VI_RE.test(t) ? 'Tiếng Việt' : 'English') : '';
  store.set('draft', t); updateGo();
}
txt.addEventListener('input', updCount);
document.querySelector('.presets').addEventListener('click', e => { const b = e.target.closest('[data-p]'); if (!b) return; txt.value = PRESET_TEXTS[+b.dataset.p]; updCount(); txt.focus(); });
$('temp').value = store.get('temp', 0.8);
const tempLabel = () => { const v = +$('temp').value; $('tempv').textContent = v <= 0.6 ? 'Ổn định' : v >= 1.0 ? 'Nhiều ngữ điệu' : 'Vừa'; };
$('temp').addEventListener('input', () => { tempLabel(); store.set('temp', +$('temp').value); });

function updateGo() {
  const ready = st.status?.state === 'ready';
  $('go').disabled = st.busy || !ready || !txt.value.trim() || !st.voice;
  $('goLabel').textContent = st.busy ? 'Đang tạo…' : ready ? 'Tạo giọng' : 'Đang nạp model…';
}

// ---------- generate ----------
async function generate() {
  if ($('go').disabled) return;
  st.busy = true; updateGo(); stopAudio();
  $('busy').hidden = false; $('empty').hidden = true;
  const t0 = Date.now();
  const tick = setInterval(() => {
    const q = st.status?.queue > 1 ? ` · đang chờ ${st.status.queue - 1} lượt trước` : '';
    $('busyText').textContent = `Đang tạo giọng… ${((Date.now() - t0) / 1000).toFixed(0)} giây${q}`;
  }, 250);
  try {
    const entry = await getJSON('/api/tts', { method: 'POST', json: { text: txt.value, voice_id: st.voice, temperature: +$('temp').value } });
    st.hist.unshift(entry); renderHist();
    await setTake(entry); playEntry(entry);
    toast(`Xong: ${entry.duration.toFixed(1)} giây âm thanh trong ${entry.took.toFixed(1)} giây.`, true);
  } catch (err) { toast(err.message); }
  finally { clearInterval(tick); st.busy = false; $('busy').hidden = true; if (!st.take) $('empty').hidden = false; updateGo(); }
}
$('go').addEventListener('click', generate);
txt.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); generate(); } });

// ---------- audio + waveform ----------
async function blobUrl(key, path) {
  if (st.buffers.has(key)) return st.buffers.get(key);
  const b = await (await api(path)).blob();
  const u = URL.createObjectURL(b); st.buffers.set(key, u); return u;
}
async function peaksFor(entry) {
  if (entry.peaks) return entry.peaks;
  const url = await blobUrl(entry.id, `/api/history/${entry.id}/audio`);
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  try {
    const ab = await ctx.decodeAudioData(await (await fetch(url)).arrayBuffer());
    const d = ab.getChannelData(0), n = 400, step = Math.max(1, Math.floor(d.length / n)), p = [];
    for (let i = 0; i < n; i++) { let m = 0; for (let j = i * step; j < Math.min(d.length, (i + 1) * step); j++) m = Math.max(m, Math.abs(d[j])); p.push(m); }
    const mx = Math.max(...p, 0.01); entry.peaks = p.map(x => x / mx); return entry.peaks;
  } finally { ctx.close(); }
}
async function setTake(entry) {
  st.take = entry; $('empty').hidden = !!entry;
  $('takeTitle').textContent = entry ? 'Bản thu mới nhất' : 'Bản thu';
  $('takeMeta').textContent = entry ? `${entry.voice} · ${entry.lang === 'vi' ? 'Tiếng Việt' : 'English'} · ${entry.text.length} ký tự` : 'Chưa có bản thu nào';
  $('play').disabled = !entry;
  const dl = $('dl');
  if (entry) { dl.href = withToken(`/api/history/${entry.id}/audio?download=1`); dl.setAttribute('aria-disabled', 'false'); }
  else { dl.removeAttribute('href'); dl.setAttribute('aria-disabled', 'true'); }
  $('time').textContent = '0:00 / ' + fmt(entry ? entry.duration : 0);
  if (entry) { try { await peaksFor(entry); } catch {} }
  draw(); updPlayBtn();
}
const fmt = s => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
const cv = $('wave');
const probe = document.createElement('span'); probe.hidden = true; document.body.appendChild(probe);
const cssColor = v => { probe.style.color = `var(${v})`; return getComputedStyle(probe).color; };
function draw() {
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!W) return;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext('2d'); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
  if (!st.take?.peaks) return;
  const red = cssColor('--red'), base = cssColor('--wave');
  const bw = W < 520 ? 2 : 3, gap = W < 520 ? 2 : 3, n = Math.floor((W - 32) / (bw + gap));
  const p = st.take.peaks, prog = playingId === st.take.id && audio.duration ? audio.currentTime / audio.duration : 0;
  const mid = H / 2, amp = H / 2 - 18;
  for (let i = 0; i < n; i++) {
    const v = p[Math.floor(i / n * p.length)] || 0, h = Math.max(2, v * amp * 2);
    g.fillStyle = i / n < prog ? red : base;
    g.fillRect(16 + i * (bw + gap), mid - h / 2, bw, h);
  }
}
new ResizeObserver(draw).observe(cv);
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', draw);

function stopAudio() { audio.pause(); playingId = null; updPlayBtn(); renderHist(); draw(); }
async function playUrl(id, path) {
  if (playingId === id && !audio.paused) { stopAudio(); return; }
  try { audio.src = await blobUrl(id, path); await audio.play(); playingId = id; }
  catch (err) { toast('Không phát được: ' + err.message); playingId = null; }
  updPlayBtn(); renderHist();
}
function playEntry(e) { return playUrl(e.id, `/api/history/${e.id}/audio`); }
function updPlayBtn() {
  const on = st.take && playingId === st.take.id && !audio.paused;
  $('play').innerHTML = on ? PAUSE : PLAY; $('play').setAttribute('aria-label', on ? 'Tạm dừng' : 'Phát');
}
audio.addEventListener('timeupdate', () => {
  if (st.take && playingId === st.take.id) { $('time').textContent = fmt(audio.currentTime) + ' / ' + fmt(st.take.duration); draw(); }
});
audio.addEventListener('ended', () => { playingId = null; updPlayBtn(); renderHist(); draw(); if (st.take) $('time').textContent = '0:00 / ' + fmt(st.take.duration); });
$('play').addEventListener('click', () => st.take && playEntry(st.take));
$('fig').addEventListener('click', e => {
  if (!st.take || playingId !== st.take.id || !audio.duration) return;
  const r = cv.getBoundingClientRect(); audio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left - 16) / (r.width - 32))) * audio.duration;
});

// ---------- history ----------
async function loadHistory() { st.hist = await getJSON('/api/history'); renderHist(); if (st.hist[0] && !st.take) setTake(st.hist[0]); }
function renderHist() {
  $('histMeta').textContent = st.hist.length ? `${st.hist.length} bản thu` : '';
  $('hist').innerHTML = st.hist.length ? st.hist.map(h => {
    const on = playingId === h.id && !audio.paused, when = new Date(h.created * 1000);
    return `<li>
      <button class="mini" type="button" data-play="${esc(h.id)}" aria-label="${on ? 'Tạm dừng' : 'Phát'}">${on ? PAUSE : PLAY}</button>
      <span><span class="t" title="${esc(h.text)}">${esc(h.text)}</span>
        <span class="s">${esc(h.voice)} · ${h.lang === 'vi' ? 'Tiếng Việt' : 'English'} · ${when.toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' })} · tạo trong ${h.took.toFixed(1)}s</span></span>
      <span class="dur">${fmt(h.duration)}</span>
      <a class="icon dlh" href="${esc(withToken(`/api/history/${h.id}/audio?download=1`))}" title="Tải WAV" style="display:grid;place-items:center;text-decoration:none">⇩</a>
      <button class="icon" type="button" data-del="${esc(h.id)}" title="Xoá">✕</button></li>`;
  }).join('') : '<li class="empty-row">Chưa có bản thu nào.</li>';
}
$('hist').addEventListener('click', async e => {
  const p = e.target.closest('[data-play]'), d = e.target.closest('[data-del]');
  if (p) { const h = st.hist.find(x => x.id === p.dataset.play); if (h) { if (st.take?.id !== h.id) await setTake(h); playEntry(h); } }
  if (d) {
    const id = d.dataset.del;
    try {
      await api('/api/history/' + id, { method: 'DELETE' });
      if (playingId === id) stopAudio();
      st.hist = st.hist.filter(x => x.id !== id);
      if (st.take?.id === id) setTake(st.hist[0] || null);
      renderHist();
    } catch (err) { toast(err.message); }
  }
});

// ---------- boot ----------
async function loadAll() {
  try { await Promise.all([loadVoices(), loadHistory()]); } catch (err) { if (err.message !== 'Cần đăng nhập') toast(err.message); }
}
txt.value = store.get('draft', '') || PRESET_TEXTS[0];
tempLabel(); updCount(); renderVoices(); renderHist(); updPlayBtn();
pollStatus().then(loadAll);
}
