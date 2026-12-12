// Làm bài hát: ACE-Step 1.5 songs (queue in /api/music, files in data/songs).
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtT = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
let token = ''; try { token = JSON.parse(localStorage.getItem('vs-token') || '""'); } catch {}
const withToken = u => token ? u + (u.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(token) : u;
const LANGS = { vi: 'Tiếng Việt', en: 'Tiếng Anh', unknown: 'Khác' };

const STYLES = [
  ['Ballad piano buồn', 'emotional piano ballad, soft strings, slow tempo, heartfelt and nostalgic'],
  ['Pop sôi động', 'upbeat modern pop, punchy drums, bright synths, catchy chorus, energetic'],
  ['Acoustic nhẹ nhàng', 'warm acoustic guitar, light percussion, intimate and relaxed'],
  ['Lofi chill', 'lofi hip hop, mellow piano, soft drums, vinyl crackle, calm and cozy'],
  ['Rock mạnh', 'driving rock, distorted electric guitars, powerful drums, anthemic chorus'],
  ['Nhạc phim hùng tráng', 'epic cinematic orchestral, big drums, choir, heroic and dramatic'],
  ['EDM', 'energetic EDM, four-on-the-floor beat, big synth drop, festival vibe'],
  ['Bolero', 'Vietnamese bolero, slow rumba rhythm, nylon guitar, soulful and nostalgic'],
];
const VOICES = [['Giọng nữ', 'female vocal'], ['Giọng nam', 'male vocal'], ['Song ca nam nữ', 'male and female duet vocals']];
const TAGS = ['[Intro]', '[Verse]', '[Pre-Chorus]', '[Chorus]', '[Bridge]', '[Outro]'];

const st = { status: null, songs: [], jobs: [], singers: [], sgQuality: 'fast', lang: localStorage.getItem('vs-music-lang') || 'vi' };

async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (token) headers.Authorization = 'Bearer ' + token;
  if (opts.json !== undefined) { headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(path, Object.assign({}, opts, { headers }));
  if (r.status === 401) { $('login').hidden = false; throw new Error('Cần đăng nhập'); }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : (j.detail?.[0]?.msg || msg); } catch {}
    throw new Error(msg);
  }
  return r.json();
}
let toastT;
function toast(msg, ok = false) {
  const t = $('toast'); t.textContent = msg; t.className = 'toast' + (ok ? ' ok' : '');
  clearTimeout(toastT); toastT = setTimeout(() => t.textContent = '', 8000);
}

// ---------- form ----------
function addToCaption(text) {
  const c = $('caption');
  const cur = c.value.trim();
  if (cur.toLowerCase().includes(text.toLowerCase())) return;
  c.value = cur ? `${cur.replace(/[,\s]+$/, '')}, ${text}` : text;
  counts(); c.focus();
}
function insertTag(tag) {
  const t = $('lyrics');
  const a = t.selectionStart, before = t.value.slice(0, a), after = t.value.slice(t.selectionEnd);
  const pre = before && !before.endsWith('\n\n') ? (before.endsWith('\n') ? '\n' : '\n\n') : '';
  t.value = before + pre + tag + '\n' + after;
  const pos = (before + pre + tag + '\n').length;
  t.setSelectionRange(pos, pos); t.focus(); counts();
}
function lyricLines() {
  return $('lyrics').value.split('\n').filter(x => x.trim() && !/^\s*\[[^\]]*\]\s*$/.test(x)).length;
}
function autoDur() {
  if ($('instrumental').checked || !$('lyrics').value.trim()) return 90;
  return Math.round(Math.max(30, Math.min(240, 20 + 4.5 * lyricLines())));
}
function counts() {
  $('capCount').textContent = `${$('caption').value.length} / 500`;
  $('lyrCount').textContent = `${$('lyrics').value.length} / 4000`;
  const v = +$('dur').value;
  $('durText').textContent = v ? fmtT(v) : `Tự động · khoảng ${fmtT(autoDur())}`;
  $('lyrics').disabled = $('instrumental').checked;
  const p = +$('pitch').value;
  $('pitchText').textContent = p ? `${p > 0 ? '+' : '−'}${Math.abs(p)} nửa cung` : 'Giữ nguyên';
  $('pitchBox').hidden = !$('singer').value;
}
function setLang(v) {
  st.lang = v; localStorage.setItem('vs-music-lang', v);
  for (const b of $('lang').querySelectorAll('button')) b.setAttribute('aria-checked', String(b.dataset.v === v));
}
function fillFrom(s) {
  $('title').value = s.title || ''; $('caption').value = s.caption || ''; $('lyrics').value = s.lyrics || '';
  $('instrumental').checked = !!s.instrumental; setLang(s.language || 'vi');
  $('dur').value = s.duration || 0; $('bpm').value = s.bpm || ''; $('key').value = s.keyscale || '';
  $('seed').value = s.seed ?? ''; $('lm').checked = !!s.lm;
  if (s.singer && st.singers.some(g => g.id === s.singer && g.state === 'ready')) $('singer').value = s.singer;
  $('pitch').value = s.pitch || 0;
  counts(); window.scrollTo({ top: 0, behavior: 'smooth' });
  toast('Đã chép nội dung bài này vào ô bên trái. Đổi seed (hoặc để -1) để ra bản khác.', true);
}

async function make() {
  const body = {
    title: $('title').value.trim(), caption: $('caption').value.trim(), lyrics: $('lyrics').value,
    instrumental: $('instrumental').checked, language: st.lang, duration: +$('dur').value || 0,
    bpm: +$('bpm').value || null, keyscale: $('key').value.trim(), lm: $('lm').checked,
    seed: $('seed').value === '' ? -1 : Math.trunc(+$('seed').value),
    singer: $('singer').value, pitch: $('singer').value ? +$('pitch').value : 0,
  };
  if (!body.caption && !body.lyrics.trim()) return toast('Hãy mô tả phong cách nhạc hoặc nhập lời bài hát.');
  $('make').disabled = true;
  try {
    await api('/api/music/songs', { method: 'POST', json: body });
    toast('Đã thêm vào hàng đợi. Bài hát sẽ hiện ở danh sách khi xong.', true);
    await refresh();
  } catch (e) { toast(e.message); }
  finally { $('make').disabled = false; }
}

// ---------- lists ----------
function renderStatus() {
  const s = st.status; if (!s) return;
  $('notInstalled').hidden = s.available; $('aceDir').textContent = s.dir;
  $('make').disabled = !s.available;
  $('lm').disabled = !s.lm_available;
  const chip = $('aceChip');
  const busy = st.jobs.some(j => j.state === 'running');
  chip.className = 'chip ' + (!s.available ? 'err' : s.worker === 'loading' || busy ? 'load' : s.worker === 'ready' ? 'ok' : '');
  $('aceText').textContent = !s.available ? 'Chưa cài ACE-Step' : busy ? 'Đang làm bài hát' : s.worker === 'ready'
    ? `ACE-Step sẵn sàng · ${s.device}` : s.worker === 'loading' ? 'Đang nạp ACE-Step' : 'ACE-Step tắt (nạp khi tạo bài)';
  $('freeGpu').hidden = !(s.worker === 'ready' && !busy);
}
function renderQueue() {
  const live = st.jobs.filter(j => j.state === 'queued' || j.state === 'running' || j.state === 'error');
  $('queueBox').hidden = !live.length;
  $('queue').innerHTML = live.map(j => {
    const pct = Math.round((j.progress || 0) * 100);
    const meta = j.state === 'error' ? esc(j.error || 'Lỗi') : j.state === 'queued' ? 'Đang chờ đến lượt'
      : `${esc(j.desc)} · ${fmtT(j.elapsed || 0)}`;
    return `<li class="job ${j.state}">
      <div class="row" style="justify-content:space-between"><b>${esc(j.title || 'Bài hát không tên')}</b>
        ${j.state === 'error' ? `<button type="button" class="icon" data-dismiss="${j.id}" title="Ẩn">✕</button>`
          : `<button type="button" class="ghost" data-cancel="${j.id}">Huỷ</button>`}</div>
      ${j.state === 'running' ? `<div class="meter" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>` : ''}
      <span class="meta">${meta}</span></li>`;
  }).join('');
}
function renderSongs() {
  $('songCount').textContent = st.songs.length ? `${st.songs.length} bài` : '';
  if (!st.songs.length) { $('songs').innerHTML = '<li class="none">Chưa có bài hát nào. Viết lời bên trái rồi bấm “Tạo bài hát”.</li>'; return; }
  $('songs').innerHTML = st.songs.map(s => {
    const when = new Date(s.created * 1000).toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' });
    const bits = [s.instrumental ? 'Không lời' : (LANGS[s.language] || s.language), s.duration ? fmtT(s.duration) : '',
      s.lm ? 'bám lời' : '', `tạo trong ${Math.round(s.took)} giây`, s.seed != null ? `seed ${s.seed}` : '', when].filter(Boolean);
    return `<li class="song">
      <div class="sh"><b class="t">${esc(s.title)}</b>
        <span class="vact">
          <button type="button" class="icon" data-reuse="${s.id}" title="Dùng lại nội dung bài này">↺</button>
          <a class="icon" href="${esc(withToken(`/api/music/songs/${s.id}/audio?download=1`))}" download title="Tải về" style="display:grid;place-items:center;text-decoration:none">⇩</a>
          <button type="button" class="icon" data-del="${s.id}" title="Xoá">✕</button>
        </span></div>
      <span class="s">${esc(bits.join(' · '))}${s.singer_name ? `<span class="badge">🎤 ${esc(s.singer_name)}${s.pitch ? ` ${s.pitch > 0 ? '+' : ''}${s.pitch}` : ''}</span>` : ''}</span>
      ${s.caption ? `<span class="s cap">${esc(s.caption)}</span>` : ''}
      <audio controls preload="none" src="${esc(withToken(`/api/music/songs/${s.id}/audio`))}"></audio>
      ${s.instrumental ? '' : `<div class="alt">
        ${s.orig ? `<button type="button" class="ghost" data-orig="${s.id}">Nghe bản giọng AI gốc</button>` : ''}
        ${st.singers.some(g => g.state === 'ready') ? `<button type="button" class="ghost" data-revoice="${s.id}" title="Dùng giọng và tông đang chọn ở ô Giọng hát bên trái">🎤 Hát lại bằng giọng đang chọn</button>` : ''}
      </div>`}
    </li>`;
  }).join('');
}

function renderSingers() {
  const s = st.status;
  if (s) { $('rvcMissing').hidden = s.rvc_available; $('rvcDir').textContent = s.rvc_dir; $('newSinger').hidden = !s.rvc_available; }
  const gs = st.singers;
  $('singerCount').textContent = gs.length ? `${gs.length} giọng` : '';
  $('singers').innerHTML = gs.length ? gs.map(g => {
    const pct = Math.round((g.progress || 0) * 100);
    const meta = g.state === 'ready' ? `Sẵn sàng · học từ ${g.minutes} phút giọng${g.took ? ` trong ${Math.round(g.took / 60)} phút` : ''}`
      : g.state === 'error' ? esc(g.error || 'Lỗi') : `${esc(g.desc || 'Đang chờ')}${g.elapsed ? ` · đã ${Math.round(g.elapsed / 60)} phút` : ''}`;
    return `<li class="job singer ${g.state === 'ready' ? 'done' : g.state}">
      <div class="row"><b>🎤 ${esc(g.name)}</b><button type="button" class="icon" data-sgdel="${g.id}" title="${g.state === 'training' ? 'Dừng học và xoá' : 'Xoá giọng này'}">✕</button></div>
      ${g.state === 'training' || g.state === 'queued' ? `<div class="meter" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>` : ''}
      <span class="meta">${meta}</span></li>`;
  }).join('') : '<li class="none">Chưa có giọng hát riêng. Học từ file ghi âm giọng của bạn ở bên dưới.</li>';
  const sel = $('singer'), cur = sel.value;
  const ready = gs.filter(g => g.state === 'ready');
  const sig = ready.map(g => g.id + g.name).join();
  if (sig === st.selSig) return;  // rebuilding the options would close the list if it is open
  st.selSig = sig;
  sel.innerHTML = '<option value="">Giọng AI của ACE-Step (theo mô tả phong cách)</option>' +
    ready.map(g => `<option value="${g.id}">🎤 ${esc(g.name)}</option>`).join('');
  sel.value = ready.some(g => g.id === cur) ? cur : '';
  $('singerNote').textContent = ready.length ? '' : 'học giọng riêng ở cột bên phải';
  counts();
}

async function learnSinger() {
  const files = $('sgFiles').files;
  if (!$('sgName').value.trim()) return toast('Hãy đặt tên cho giọng.');
  if (!files.length) return toast('Hãy chọn file ghi âm giọng của bạn.');
  if (!$('sgConsent').checked) return toast('Hãy đánh dấu ô xác nhận đây là giọng của bạn hoặc người đã đồng ý.');
  const fd = new FormData();
  fd.append('name', $('sgName').value.trim()); fd.append('quality', st.sgQuality); fd.append('consent', 'true');
  for (const f of files) fd.append('files', f, f.name);
  $('sgGo').disabled = true; $('sgGo').textContent = 'Đang tải file lên…';
  try {
    const g = await api('/api/music/singers', { method: 'POST', body: fd });
    toast(`Đã bắt đầu học giọng “${g.name}” từ ${g.minutes} phút ghi âm.` + (g.skipped?.length ? ` Bỏ qua: ${g.skipped.join(', ')}` : ''), true);
    $('newSinger').open = false; $('sgFiles').value = ''; $('sgPicked').textContent = 'Chưa chọn file';
    await refresh();
  } catch (e) { toast(e.message); }
  finally { $('sgGo').disabled = false; $('sgGo').textContent = 'Bắt đầu học giọng'; }
}

const hidden = new Set();
let pollT, lastDone = new Set();
async function refresh() {
  clearTimeout(pollT);
  try {
    const [status, jobs, singers] = await Promise.all([api('/api/music/status'), api('/api/music/jobs'), api('/api/music/singers')]);
    st.status = status;
    const sgSig = JSON.stringify(singers.map(g => [g.id, g.state]));
    st.singers = singers;
    st.jobs = jobs.filter(j => !hidden.has(j.id));
    const done = new Set(jobs.filter(j => j.state === 'done').map(j => j.id));
    if ([...done].some(id => !lastDone.has(id)) || !st.songsLoaded) {
      st.songs = await api('/api/music/songs'); st.songsLoaded = true;
      if (lastDone.size && [...done].some(id => !lastDone.has(id))) toast('Xong một bài hát mới!', true);
    }
    lastDone = done;
    renderStatus(); renderQueue(); renderSingers();
    // Redraw the song list only when it changed: redrawing replaces the <audio> players and stops playback.
    const sig = st.songs.map(x => x.id).join() + sgSig;
    if (sig !== st.songsSig) { st.songsSig = sig; renderSongs(); }
  } catch (e) { if (!$('login').hidden) return; toast(e.message); }
  const active = st.jobs.some(j => j.state === 'queued' || j.state === 'running') || st.singers.some(g => g.state === 'training' || g.state === 'queued');
  pollT = setTimeout(refresh, active ? 1500 : 8000);
}

// ---------- wire up ----------
$('styles').insertAdjacentHTML('beforeend', STYLES.map(([n, c], i) => `<button type="button" data-style="${i}" title="${esc(c)}">${esc(n)}</button>`).join(''));
$('voicesChips').insertAdjacentHTML('beforeend', VOICES.map(([n, c], i) => `<button type="button" data-voice="${i}" title="${esc(c)}">${esc(n)}</button>`).join(''));
$('tags').innerHTML = TAGS.map(t => `<button type="button" class="ghost tag" data-tag="${t}">${t}</button>`).join('');
$('styles').addEventListener('click', e => { const b = e.target.closest('[data-style]'); if (b) addToCaption(STYLES[b.dataset.style][1]); });
$('voicesChips').addEventListener('click', e => { const b = e.target.closest('[data-voice]'); if (b) addToCaption(VOICES[b.dataset.voice][1]); });
$('tags').addEventListener('click', e => { const b = e.target.closest('[data-tag]'); if (b) insertTag(b.dataset.tag); });
$('lang').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) setLang(b.dataset.v); });
for (const id of ['caption', 'lyrics', 'dur', 'instrumental']) $(id).addEventListener('input', counts);
$('make').addEventListener('click', make);
document.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') make(); });
$('queue').addEventListener('click', async e => {
  const c = e.target.closest('[data-cancel]'), d = e.target.closest('[data-dismiss]');
  if (d) { hidden.add(d.dataset.dismiss); st.jobs = st.jobs.filter(j => j.id !== d.dataset.dismiss); renderQueue(); }
  if (c) { try { await api(`/api/music/jobs/${c.dataset.cancel}/cancel`, { method: 'POST' }); hidden.add(c.dataset.cancel); refresh(); } catch (err) { toast(err.message); } }
});
$('songs').addEventListener('click', async e => {
  const r = e.target.closest('[data-reuse]'), d = e.target.closest('[data-del]');
  if (r) fillFrom(st.songs.find(s => s.id === r.dataset.reuse));
  const o = e.target.closest('[data-orig]');
  if (o) {
    const a = o.closest('.song').querySelector('audio'), orig = o.dataset.on !== '1';
    a.src = withToken(`/api/music/songs/${o.dataset.orig}/audio${orig ? '?orig=1' : ''}`); a.play();
    o.dataset.on = orig ? '1' : ''; o.textContent = orig ? 'Nghe bản giọng của bạn' : 'Nghe bản giọng AI gốc';
  }
  const v = e.target.closest('[data-revoice]');
  if (v) {
    if (!$('singer').value) { $('singer').focus(); return toast('Chọn một giọng hát riêng ở ô “Giọng hát” bên trái trước.'); }
    try {
      await api(`/api/music/songs/${v.dataset.revoice}/revoice`, { method: 'POST', json: { singer: $('singer').value, pitch: +$('pitch').value } });
      toast('Đã thêm vào hàng đợi: hát lại bằng giọng của bạn.', true); refresh();
    } catch (err) { toast(err.message); }
  }
  if (d) {
    const s = st.songs.find(x => x.id === d.dataset.del);
    if (!confirm(`Xoá bài “${s?.title}”? Không khôi phục được.`)) return;
    try { await api(`/api/music/songs/${d.dataset.del}`, { method: 'DELETE' }); st.songs = st.songs.filter(x => x.id !== d.dataset.del); renderSongs(); }
    catch (err) { toast(err.message); }
  }
});
$('songs').addEventListener('play', e => {  // one song at a time
  for (const a of $('songs').querySelectorAll('audio')) if (a !== e.target) a.pause();
}, true);
$('freeGpu').addEventListener('click', async () => {
  try { st.status = await api('/api/music/stop', { method: 'POST' }); renderStatus(); toast('Đã tắt ACE-Step, card đồ hoạ đã trống.', true); }
  catch (e) { toast(e.message); }
});
$('singers').addEventListener('click', async e => {
  const d = e.target.closest('[data-sgdel]'); if (!d) return;
  const g = st.singers.find(x => x.id === d.dataset.sgdel);
  if (!confirm(`Xoá giọng hát “${g?.name}”? Bài hát đã làm vẫn giữ nguyên.`)) return;
  try { await api(`/api/music/singers/${d.dataset.sgdel}`, { method: 'DELETE' }); refresh(); } catch (err) { toast(err.message); }
});
$('sgFiles').addEventListener('change', () => {
  const f = [...$('sgFiles').files], mb = f.reduce((a, x) => a + x.size, 0) / 1e6;
  $('sgPicked').textContent = f.length ? `${f.length} file · ${mb.toFixed(1)} MB` : 'Chưa chọn file';
});
$('sgQuality').addEventListener('click', e => {
  const b = e.target.closest('[data-v]'); if (!b) return;
  st.sgQuality = b.dataset.v;
  for (const x of $('sgQuality').querySelectorAll('button')) x.setAttribute('aria-checked', String(x === b));
});
$('sgGo').addEventListener('click', learnSinger);
$('singer').addEventListener('change', counts);
$('pitch').addEventListener('input', counts);
setLang(st.lang); counts(); refresh();
}
