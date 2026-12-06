// Phòng thu giọng: build the training dataset (data/dataset) by recording sentences or importing files.
{
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const VI_RE = /[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]/i;
const fmtMin = m => (Math.round(m * 10) / 10).toLocaleString('vi-VN');
const fmtT = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
let token = ''; try { token = JSON.parse(localStorage.getItem('vs-token') || '""'); } catch {}

const st = { items: [], summary: null, jobs: [], asr: null, path: 'data\\dataset', mode: localStorage.getItem('vs-studio-mode') || 'rec',
  filter: 'all', cur: null, editing: null, recording: false, saving: false };

// ---------- api ----------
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
  return r;
}
const getJSON = async (p, o) => (await api(p, o)).json();
let toastT;
function toast(msg, ok = false) {
  const t = $('toast'); t.textContent = msg; t.className = 'toast' + (ok ? ' ok' : '');
  clearTimeout(toastT); toastT = setTimeout(() => t.textContent = '', 7000);
}

// ---------- data ----------
let pollT;
async function load() {
  try {
    const j = await getJSON('/api/dataset');
    Object.assign(st, { items: j.items, summary: j.summary, jobs: j.jobs, asr: j.asr, path: j.path });
    if (!st.items.find(i => i.id === st.cur)) st.cur = (st.items.find(i => !i.file) || st.items[0] || {}).id || null;
    render();
  } catch (err) { toast(err.message); }
  clearTimeout(pollT);
  if (st.jobs.some(j => j.state === 'queued' || j.state === 'running')) pollT = setTimeout(load, 2000);
}
const item = id => st.items.find(i => i.id === id);
function replaceItem(it) { const k = st.items.findIndex(i => i.id === it.id); if (k >= 0) st.items[k] = it; }

// ---------- render ----------
function render() { renderSummary(); renderMode(); renderCur(); renderJobs(); if (!st.editing) renderList(); }
function renderSummary() {
  const s = st.summary; if (!s) return;
  $('sMin').textContent = fmtMin(s.minutes);
  $('sBar').setAttribute('aria-valuenow', s.minutes);
  $('sBar').firstElementChild.style.width = Math.min(100, s.minutes / 30 * 100) + '%';
  $('sBar').className = 'meter' + (s.minutes >= 20 ? ' full' : s.minutes >= 10 ? ' mid' : '');
  $('sLine').textContent = s.total ? [`${s.used} câu dùng để train`, s.pending && `${s.pending} câu chưa thu`, s.review && `${s.review} câu cần xem lại`]
    .filter(Boolean).join(' · ') : 'Chưa có câu nào';
  $('sLang').textContent = s.minutes ? `Tiếng Việt ${fmtMin(s.vi_minutes)} phút · Tiếng Anh ${fmtMin(s.en_minutes)} phút` : '';
  $('trainCmd').textContent = `scripts\\train_voice.bat --name "Giọng của tôi" --dataset ${st.path}`;
  $('dsPath').textContent = st.path;
  $('lcount').textContent = s.total ? `${s.clips} đã có âm thanh / ${s.total}` : '';
}
function renderMode() {
  for (const b of $('modeTabs').children) b.setAttribute('aria-selected', b.dataset.m === st.mode);
  $('pRec').hidden = st.mode !== 'rec'; $('pImp').hidden = st.mode !== 'imp';
  const a = st.asr;
  $('asrNote').textContent = !a ? '' : a.available ? `Nhận dạng chữ: Whisper ${a.model}. Lần đầu nạp model mất khoảng 10–30 giây.`
    : 'Máy này chưa cài Whisper. Chạy lại script cài đặt khi có mạng.';
  $('impFile').disabled = !a?.available;
}
function renderCur() {
  const it = item(st.cur), n = st.items.indexOf(it);
  $('addTexts').open = $('addTexts').open || !st.items.length;
  $('curN').textContent = it ? `Câu ${n + 1} / ${st.items.length} · ` + (it.file ? `đã thu ${it.duration.toLocaleString('vi-VN')} giây` : 'chưa thu')
    + (it.review ? ' · ⚠ ' + it.review : '') : 'Chưa có câu nào để thu';
  $('curT').textContent = it ? it.text : 'Bấm “+ Thêm câu cần đọc” để dán danh sách câu của bạn.';
  $('curT').lang = it && !VI_RE.test(it.text) ? 'en' : 'vi';
  $('recBtn').disabled = !it || st.saving;
  $('recBtn').textContent = st.recording ? '■ Dừng và lưu' : st.saving ? 'Đang lưu…' : it?.file ? '● Thu lại câu này' : '● Thu câu này';
  $('recBtn').classList.toggle('live', st.recording);
  $('playCur').disabled = !it?.file || st.recording;
  $('prev').disabled = n <= 0 || st.recording; $('next').disabled = !it || n >= st.items.length - 1 || st.recording;
}
function renderJobs() {
  $('jobs').innerHTML = st.jobs.map(j => {
    const pct = Math.round((j.progress || 0) * 100);
    const line = j.state === 'queued' ? 'Đang chờ…' : j.state === 'running'
      ? (j.total_sec ? `Đang nhận dạng ${fmtT(j.done_sec)} / ${fmtT(j.total_sec)}${j.device ? ' · ' + j.device : ''}` : 'Đang nạp Whisper và đọc file…')
      : j.state === 'done' ? `Xong: thêm ${j.added} câu, ${fmtMin(j.minutes)} phút` : 'Lỗi: ' + j.error;
    return `<li class="job ${j.state}"><b>${esc(j.origin)}</b><span class="meta">${esc(line)}</span>
      ${j.state === 'running' || j.state === 'queued' ? `<div class="meter" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100" aria-label="Tiến độ ${esc(j.origin)}"><i style="width:${pct}%"></i></div>` : ''}</li>`;
  }).join('') + st.uploads.map(u => `<li class="job running"><b>${esc(u.name)}</b><span class="meta">Đang tải lên ${u.pct}%</span>
      <div class="meter"><i style="width:${u.pct}%"></i></div></li>`).join('');
}
st.uploads = [];
function visible() {
  const q = $('lsearch').value.trim().toLowerCase();
  return st.items.filter(i => (st.filter === 'all' || (st.filter === 'review' ? i.review && i.use : !i.file))
    && (!q || i.text.toLowerCase().includes(q)));
}
function renderList() {
  for (const b of $('filt').children) b.setAttribute('aria-selected', b.dataset.f === st.filter);
  const list = visible();
  if (!list.length) {
    $('clips').innerHTML = `<li class="none">${!st.items.length ? 'Danh sách đang trống. Thêm câu để thu, hoặc nhập file ghi âm.'
      : st.filter === 'review' ? 'Không có câu nào cần xem lại.' : st.filter === 'todo' ? 'Đã thu hết các câu.' : 'Không có câu nào khớp.'}</li>`;
    return;
  }
  $('clips').innerHTML = list.map(i => {
    const src = i.source === 'import' ? 'Nhập từ ' + i.origin : i.source === 'rec' ? 'Thu tại đây' : i.source === 'csv' ? 'Có sẵn' : '';
    const meta = [i.file ? i.duration.toLocaleString('vi-VN') + ' giây' : 'Chưa thu', i.lang === 'vi' ? 'Tiếng Việt' : 'Tiếng Anh', src].filter(Boolean).join(' · ');
    return `<li class="clip${i.id === st.cur ? ' cur' : ''}${i.use ? '' : ' unused'}" data-id="${esc(i.id)}">
      <button type="button" class="mini" data-act="play" ${i.file ? '' : 'disabled'} aria-label="Nghe câu này">▶</button>
      <div class="ct">${st.editing === i.id
        ? `<textarea class="edit" rows="3" aria-label="Sửa câu">${esc(i.text)}</textarea>
           <div class="row"><button type="button" class="ghost" data-act="save">Lưu</button><button type="button" class="ghost" data-act="cancel">Huỷ</button></div>`
        : `<span class="t" lang="${i.lang}">${esc(i.text)}</span>`}
        <span class="s">${esc(meta)}</span>${i.review ? `<span class="s warn">⚠ ${esc(i.review)}</span>` : ''}</div>
      <div class="cact">
        <label class="use" title="Dùng câu này để train"><input type="checkbox" data-act="use" ${i.use ? 'checked' : ''} ${i.file ? '' : 'disabled'}> Dùng</label>
        <button type="button" class="icon" data-act="edit" title="Sửa chữ">Sửa</button>
        <button type="button" class="icon" data-act="rec" title="Thu câu này">●</button>
        <button type="button" class="icon" data-act="del" title="Xoá câu">✕</button>
      </div></li>`;
  }).join('');
}

// ---------- list actions ----------
$('filt').addEventListener('click', e => { const b = e.target.closest('[data-f]'); if (b) { st.filter = b.dataset.f; renderList(); } });
$('lsearch').addEventListener('input', renderList);
$('clips').addEventListener('click', async e => {
  const li = e.target.closest('[data-id]'), btn = e.target.closest('[data-act]');
  if (!li || !btn) return;
  const it = item(li.dataset.id), act = btn.dataset.act;
  try {
    if (act === 'play') play(it.id);
    else if (act === 'edit') { st.editing = it.id; renderList(); li.parentElement.querySelector(`[data-id="${it.id}"] textarea`)?.focus(); }
    else if (act === 'cancel') { st.editing = null; renderList(); }
    else if (act === 'save') {
      const text = li.querySelector('textarea').value.trim(); if (!text) return;
      replaceItem(await getJSON('/api/dataset/items/' + it.id, { method: 'PATCH', json: { text } }));
      st.editing = null; await load(); toast('Đã lưu câu.', true);
    } else if (act === 'rec') { st.cur = it.id; setMode('rec'); render(); $('recBtn').focus(); }
    else if (act === 'del') {
      if (btn.dataset.confirm !== '1') { btn.dataset.confirm = '1'; btn.textContent = 'Xoá?'; setTimeout(() => { btn.dataset.confirm = ''; btn.textContent = '✕'; }, 3000); return; }
      await api('/api/dataset/items/' + it.id, { method: 'DELETE' }); await load();
    }
  } catch (err) { toast(err.message); }
});
$('clips').addEventListener('change', async e => {
  if (e.target.dataset.act !== 'use') return;
  const id = e.target.closest('[data-id]').dataset.id;
  try { await api('/api/dataset/items/' + id, { method: 'PATCH', json: { use: e.target.checked } }); await load(); } catch (err) { toast(err.message); }
});
$('clips').addEventListener('keydown', e => {
  if (e.target.matches('textarea.edit') && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.target.closest('li').querySelector('[data-act=save]').click(); }
  if (e.target.matches('textarea.edit') && e.key === 'Escape') { st.editing = null; renderList(); }
});

// ---------- playback ----------
const audio = new Audio(); let audioUrl = null;
async function play(id) {
  try {
    const b = await (await api(`/api/dataset/items/${id}/audio`)).blob();
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    audioUrl = URL.createObjectURL(b); audio.src = audioUrl; await audio.play();
  } catch (err) { toast(err.message); }
}

// ---------- sentences ----------
$('addBtn').addEventListener('click', async () => {
  const texts = $('newTexts').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (!texts.length) { $('newTexts').focus(); return; }
  try {
    const j = await getJSON('/api/dataset/texts', { method: 'POST', json: { texts } });
    $('newTexts').value = ''; $('addTexts').open = false;
    if (!item(st.cur)?.text || item(st.cur)?.file) st.cur = j.added[0]?.id || st.cur;
    await load(); toast(`Đã thêm ${j.added.length} câu.`, true);
  } catch (err) { toast(err.message); }
});

// ---------- recording ----------
let stream = null, rec = null, chunks = [], recTimer = null, ctx = null, analyser = null, raf = null;
async function openMic() {
  if (stream) return;
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia)
    throw new Error('Trình duyệt chỉ cho thu âm khi mở qua http://127.0.0.1 hoặc https. Hãy dùng mục “Nhập file giọng”.');
  // Raw microphone: echo cancellation, noise suppression and auto gain change the voice the model learns.
  stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 } });
  ctx = new (window.AudioContext || window.webkitAudioContext)();
  analyser = ctx.createAnalyser(); analyser.fftSize = 1024;
  ctx.createMediaStreamSource(stream).connect(analyser);
  $('micChip').hidden = false; $('micChip').className = 'chip ok';
  const buf = new Float32Array(analyser.fftSize);
  const tick = () => {
    analyser.getFloatTimeDomainData(buf);
    let peak = 0; for (const v of buf) peak = Math.max(peak, Math.abs(v));
    $('lvl').style.width = Math.min(100, peak * 110) + '%';
    $('lvl').className = peak > 0.97 ? 'hot' : '';
    raf = requestAnimationFrame(tick);
  };
  tick();
}
function closeMic() {
  if (!stream) return;
  stream.getTracks().forEach(t => t.stop()); stream = null;
  cancelAnimationFrame(raf); ctx?.close(); ctx = analyser = null;
  $('micChip').hidden = true; $('lvl').style.width = '0';
}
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
  const c = new (window.AudioContext || window.webkitAudioContext)();
  try {
    const ab = await c.decodeAudioData(await blob.arrayBuffer()), mono = new Float32Array(ab.length);
    for (let ch = 0; ch < ab.numberOfChannels; ch++) { const d = ab.getChannelData(ch); for (let i = 0; i < ab.length; i++) mono[i] += d[i] / ab.numberOfChannels; }
    return encodeWav(mono, ab.sampleRate);
  } finally { c.close(); }
}
async function startRec() {
  const it = item(st.cur); if (!it || st.saving) return;
  try { await openMic(); } catch (err) { $('recMsg').textContent = err.name === 'NotAllowedError' ? 'Trình duyệt chưa được phép dùng micro.' : err.message; return; }
  audio.pause();
  rec = new MediaRecorder(stream); chunks = []; const id = it.id;
  rec.ondataavailable = e => chunks.push(e.data);
  rec.onstop = () => saveTake(id, new Blob(chunks, { type: rec.mimeType }));
  rec.start(); st.recording = true; const t0 = Date.now();
  recTimer = setInterval(() => {
    const s = (Date.now() - t0) / 1000;
    $('recMsg').textContent = `Đang thu… ${s.toFixed(0)} giây. Đọc xong thì bấm Dừng (hoặc Space).`;
    if (s >= 20) stopRec();
  }, 200);
  renderCur();
}
function stopRec() { if (!rec || rec.state === 'inactive') return; clearInterval(recTimer); st.recording = false; st.saving = true; rec.stop(); renderCur(); }
async function saveTake(id, blob) {
  try {
    const fd = new FormData(); fd.append('file', await toWav(blob), 'take.wav');
    const it = await getJSON(`/api/dataset/items/${id}/audio`, { method: 'PUT', body: fd });
    replaceItem(it);
    $('recMsg').textContent = `Đã lưu ${it.duration.toLocaleString('vi-VN')} giây.` + (it.review ? ' ⚠ ' + it.review + '. Nên thu lại.' : '');
    st.saving = false;
    if ($('autoNext').checked && !it.review) {
      const n = st.items.findIndex(i => i.id === id);
      const nxt = st.items.slice(n + 1).find(i => !i.file) || st.items.find(i => !i.file);
      if (nxt) st.cur = nxt.id;
    }
    await load();
  } catch (err) { st.saving = false; $('recMsg').textContent = err.message; renderCur(); }
}
$('recBtn').addEventListener('click', () => st.recording ? stopRec() : startRec());
$('playCur').addEventListener('click', () => st.cur && play(st.cur));
function move(d) { const n = st.items.findIndex(i => i.id === st.cur) + d; if (st.items[n] && !st.recording) { st.cur = st.items[n].id; renderCur(); renderList(); } }
$('prev').addEventListener('click', () => move(-1));
$('next').addEventListener('click', () => move(1));
document.addEventListener('keydown', e => {
  // Buttons, links and fields keep their own keys (Space on the record button clicks it once).
  if (st.mode !== 'rec' || e.target.closest('input,textarea,select,summary,button,a')) return;
  if (e.key === ' ') { e.preventDefault(); st.recording ? stopRec() : startRec(); }
  else if (e.key === 'ArrowRight') move(1);
  else if (e.key === 'ArrowLeft') move(-1);
});

// ---------- modes ----------
function setMode(m) { st.mode = m; localStorage.setItem('vs-studio-mode', m); if (m !== 'rec' && !st.recording) closeMic(); renderMode(); }
$('modeTabs').addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b && !st.recording) setMode(b.dataset.m); });

// ---------- import ----------
function upload(file) {
  return new Promise((resolve, reject) => {
    const u = { name: file.name, pct: 0 }; st.uploads.push(u); renderJobs();
    const x = new XMLHttpRequest(); x.open('POST', '/api/dataset/import');
    if (token) x.setRequestHeader('Authorization', 'Bearer ' + token);
    x.upload.onprogress = e => { if (e.lengthComputable) { u.pct = Math.round(e.loaded / e.total * 100); renderJobs(); } };
    x.onload = () => {
      st.uploads = st.uploads.filter(v => v !== u);
      if (x.status === 200) resolve(); else { let m = x.statusText; try { m = JSON.parse(x.responseText).detail || m; } catch {} reject(new Error(m)); }
    };
    x.onerror = () => { st.uploads = st.uploads.filter(v => v !== u); reject(new Error('Tải lên thất bại')); };
    const fd = new FormData(); fd.append('file', file); x.send(fd);
  });
}
$('impFile').addEventListener('change', async () => {
  const files = [...$('impFile').files]; $('impFile').value = '';
  for (const f of files) {
    try { await upload(f); await load(); } catch (err) { toast(`${f.name}: ${err.message}`); renderJobs(); }
  }
});

$('copyCmd').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('trainCmd').textContent); toast('Đã chép lệnh.', true); }
  catch { toast('Không chép được, hãy bôi đen rồi chép bằng tay.'); }
});
window.addEventListener('beforeunload', e => { if (st.recording || st.uploads.length) e.preventDefault(); });

render(); load();
}
