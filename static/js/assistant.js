/* Persistent AI Voice Agent controller: smaller waveform, live DSP, dashboard cards, multi-page auto-navigation. */
(function () {
  'use strict';
  const shell = document.getElementById('agent-shell') || document.getElementById('app');
  if (!shell) return;
  const $ = (id) => document.getElementById(id);
  const cfg = shell.dataset;
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const store = {
    get(k, d) { try { const v = localStorage.getItem('ov_' + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('ov_' + k, JSON.stringify(v)); } catch (e) { /* ignore */ } }
  };
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };

  const speech = new SpeechOutput();
  let lang = store.get('lang', 'en-US'), state = 'idle', errorTimer = null, activeReq = null;
  let theme = store.get('theme', 'lavender') === 'midnight' ? 'midnight' : 'lavender';
  let enhMaster = store.get('enh_master', true), enhAudio = store.get('enh_audio', true),
      enhText = store.get('enh_text', true), enhPreset = store.get('enh_preset', 'balanced');
  let lastClarityAt = 0, navToken = 0, lastReply = '';
  let canvas = null, ctx = null, W = 0, H = 0, level = 0;
  const dueQueue = [];
  const transcriptHistory = [];
  const HINTS = {
    idle: 'Tap the microphone and speak, e.g. “Show my meetings” or “Complete all pending tasks.”',
    listening: 'Listening… tap the microphone again when you finish. “Stop” cancels.',
    processing: 'Working on it…', speaking: 'Speaking… tap the microphone to interrupt.', error: ''
  };
  const LABEL = { idle: 'Idle', listening: 'Listening…', processing: 'Thinking…', speaking: 'Speaking…', error: 'Error' };
  const isDashboard = () => Boolean($('stage') && $('wave'));

  /* ---------- state ---------- */
  function setState(next, hint) {
    state = next;
    if ($('mini-pill')) $('mini-pill').dataset.state = next;
    if ($('mini-status')) $('mini-status').textContent = LABEL[next];
    if ($('mini-orb')) {
      $('mini-orb').dataset.state = next;
      $('mini-orb').setAttribute('aria-pressed', String(next === 'listening'));
      $('mini-orb').setAttribute('aria-label', next === 'listening' ? 'Finish speaking and send' : 'Start listening');
    }
    if ($('mini-stop')) $('mini-stop').disabled = next === 'idle';
    if ($('mini-start')) $('mini-start').disabled = !(next === 'idle' || next === 'error');
    if ($('mini-live')) {
      if (next === 'processing') $('mini-live').textContent = 'Working on it…';
      else if (next === 'error' && hint) $('mini-live').textContent = hint;
      else if (next === 'idle' && lastReply) $('mini-live').textContent = lastReply;
    }

    if (isDashboard()) {
      $('stage').dataset.state = next; $('pill').dataset.state = next;
      $('status').textContent = LABEL[next];
      $('hint').textContent = hint || HINTS[next];
      $('orb').setAttribute('aria-pressed', String(next === 'listening'));
      $('orb').setAttribute('aria-label', next === 'listening' ? 'Finish speaking and send' : 'Start listening');
      $('stop').disabled = next === 'idle';
      $('start').disabled = !(next === 'idle' || next === 'error');
      if (next !== 'listening') $('interim').textContent = '';
    }
    if (next === 'idle') flushDue();
  }

  function appendTranscriptItem(role, text) {
    const ol = $('transcript');
    if (!ol) return;
    ol.appendChild(el('li', role, text));
    while (ol.children.length > 40) ol.removeChild(ol.firstChild);
    ol.scrollTop = ol.scrollHeight;
  }

  function log(role, text) {
    transcriptHistory.push({ role, text });
    while (transcriptHistory.length > 40) transcriptHistory.shift();
    if (role === 'assistant' || role === 'error') {
      lastReply = text;
      if ($('mini-live')) $('mini-live').textContent = text;
    }
    appendTranscriptItem(role, text);
  }

  function fail(msg) {
    setState('error', msg); log('error', msg);
    speech.speak(msg, lang);
    clearTimeout(errorTimer); errorTimer = setTimeout(() => { if (state === 'error') setState('idle'); }, 6000);
  }

  /* ---------- voice in ---------- */
  const voice = new VoiceRecognizer({
    onStart() { setState('listening'); if ($('clarity-chip')) $('clarity-chip').textContent = voice.clarity(); },
    onInterim(t) {
      if ($('interim')) $('interim').textContent = t;
      if ($('mini-live') && t) $('mini-live').textContent = t;
    },
    onFinal(t, meta) { handleCommand(t, meta); },
    onError(e) { fail(e.message); },
    onEnd() {
      if (state === 'listening') setState('idle');
      if ($('clarity-chip')) $('clarity-chip').textContent = enhMaster ? voice.clarity() : 'Off';
    }
  });

  function startListening() {
    clearTimeout(errorTimer); speech.stop();
    if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission();
    voice.lang = lang; voice.start();
  }

  function stopAll() {
    const r = activeReq; activeReq = null; if (r) r.abort();
    voice.cancel(); speech.stop(); dueQueue.length = 0; setState('idle');
  }

  function handleOrbClick() {
    if (state === 'listening') voice.finish();
    else if (state === 'idle' || state === 'error') startListening();
    else if (state === 'speaking') { speech.stop(); startListening(); }
  }

  /* ---------- SPA page navigation ---------- */
  async function navigateTo(url, opts) {
    opts = opts || {};
    const targetUrl = new URL(url, window.location.origin);
    const targetPath = targetUrl.pathname;
    const token = ++navToken;
    try {
      const res = await fetch(targetUrl.href, {
        credentials: 'same-origin',
        headers: { 'X-Requested-With': 'OfficeVoice-SPA' }
      });
      if (token !== navToken) return false;
      const finalPath = new URL(res.url, window.location.origin).pathname;
      if (!res.ok || finalPath === cfg.loginUrl) { window.location.assign(targetUrl.href); return false; }
      const html = await res.text();
      const doc = new DOMParser().parseFromString(html, 'text/html');
      const newMain = doc.getElementById('page-main');
      const curMain = $('page-main');
      if (!newMain || !curMain) { window.location.assign(targetUrl.href); return false; }
      const prevPath = window.location.pathname;
      curMain.innerHTML = newMain.innerHTML;
      document.title = doc.title;
      if (!opts.fromPop) {
        if (opts.replace || finalPath === prevPath) history.replaceState({ url: finalPath }, '', finalPath);
        else history.pushState({ url: finalPath }, '', finalPath);
      }
      mountPage();
      if (!opts.replace && finalPath !== prevPath) window.scrollTo({ top: 0, behavior: 'auto' });
      return true;
    } catch (e) {
      window.location.assign(targetUrl.href);
      return false;
    }
  }

  /* ---------- talk to Django ---------- */
  function handleCommand(text, meta) {
    log('user', text);
    if (/^\W*(stop|stop talking|be quiet|quiet|silence|cancel)\W*$/i.test(text)) return stopAll();
    send(text, meta || {});
  }

  async function send(text, meta) {
    setState('processing');
    const ctrl = new AbortController(); activeReq = ctrl;
    const timer = setTimeout(() => ctrl.abort(), 30000);
    try {
      const res = await fetch(cfg.voiceUrl, {
        method: 'POST', credentials: 'same-origin', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({
          command: text,
          language: lang,
          enhance: enhMaster && enhText,
          alternatives: meta.alternatives || [],
          confidence: typeof meta.confidence === 'number' ? meta.confidence : 1
        })
      });
      if (res.status === 401 || res.status === 403) { fail('Your session has expired. Please log in again.'); setTimeout(() => { location.href = cfg.loginUrl; }, 2500); return; }
      if (res.status === 429) return fail('You are sending commands too quickly. Please wait a moment.');
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) return fail('The server had a problem. Please try again.');
      await respond(data);
    } catch (err) {
      if (err.name === 'AbortError' && activeReq !== ctrl) return;
      fail(err.name === 'AbortError' ? 'That took too long. Please try again.' : 'I could not reach the server. Check your connection and try again.');
    } finally { clearTimeout(timer); if (activeReq === ctrl) activeReq = null; }
  }

  async function respond(data) {
    if (data.enhancement_applied && data.enhanced_command) {
      const note = data.enhancement_notes && data.enhancement_notes.length ? ' (' + data.enhancement_notes[0] + ')' : '';
      log('enhanced-note', 'AI enhanced → “' + data.enhanced_command + '”' + note);
    }
    log(data.success ? 'assistant' : 'error', data.response);
    if (data.navigate_to) {
      const samePath = data.navigate_to === window.location.pathname;
      if (!samePath || data.refresh) {
        await navigateTo(data.navigate_to, { replace: samePath });
      }
    } else if (data.refresh) {
      if (isDashboard()) refresh();
      else await navigateTo(window.location.pathname, { replace: true });
    }
    setState('speaking');
    await speech.speak(data.response, lang);
    if (state !== 'speaking') return;
    if (data.awaiting_reply) startListening(); else setState('idle');
  }

  /* ---------- dashboard cards ---------- */
  function fill(id, items, empty, build) {
    const ul = $(id); if (!ul) return;
    ul.replaceChildren();
    if (!items.length) { const li = el('li'); li.appendChild(el('span', 'empty', empty)); ul.appendChild(li); return; }
    items.forEach((i) => { const li = el('li'); const d = el('div'); build(d, i); li.appendChild(d); ul.appendChild(li); });
  }
  function render(s) {
    if (!isDashboard()) return;
    $('s-pending').textContent = s.counts.pending; $('s-today').textContent = s.counts.due_today;
    $('s-done').textContent = s.counts.completed; $('s-meet').textContent = s.counts.meetings_today;
    fill('l-meet', (s.meetings || []).slice(0, 3), 'No upcoming meetings.', (d, m) => { d.append(el('b', '', m.title), el('small', '', m.when + (m.location ? ' · ' + m.location : ''))); });
    fill('l-rem', (s.reminders || []).slice(0, 3), 'No upcoming reminders.', (d, r) => { d.append(el('b', '', r.title), el('small', '', r.when)); });
    fill('l-act', s.activity || [], 'No voice commands yet.', (d, a) => { d.append(el('b', '', '“' + a.command + '”'), el('small', '', a.intent + ' · ' + a.when)); });
    fill('l-doc', (s.documents || []).slice(0, 3), 'No documents uploaded.', (d, x) => { d.append(el('b', '', x.title), el('small', '', x.when + (x.summarized ? ' · summarized' : ''))); });
  }
  async function refresh() {
    if (!isDashboard()) return;
    try { const r = await fetch(cfg.summaryUrl, { credentials: 'same-origin' }); if (r.ok) render(await r.json()); } catch (e) { /* keep old data */ }
  }

  /* ---------- reminders (polled; spoken + browser notification) ---------- */
  async function checkDue() {
    try {
      const r = await fetch(cfg.dueUrl, { credentials: 'same-origin' });
      if (r.ok) { (await r.json()).forEach((x) => dueQueue.push(x)); flushDue(); }
    } catch (e) { /* offline: try again later */ }
  }
  function flushDue() {
    if (state !== 'idle' || !dueQueue.length) return;
    const r = dueQueue.shift(), msg = 'Reminder: ' + r.title;
    log('assistant', msg); refresh();
    try { if ('Notification' in window && Notification.permission === 'granted') new Notification('OfficeVoice reminder', { body: r.title }); } catch (e) { /* ignore */ }
    setState('speaking');
    speech.speak(msg, lang).then(() => { if (state === 'speaking') setState('idle'); });
  }

  /* ---------- settings & enhancer ---------- */
  function fillVoices() {
    const sel = $('voice-select'); if (!sel) return;
    sel.replaceChildren(new Option('Automatic (best match)', ''));
    speech.voicesForLang(lang).forEach((v) => sel.appendChild(new Option(v.name + ' (' + v.lang + ')', v.voiceURI)));
    sel.value = speech.voiceURI;
    if (sel.value !== speech.voiceURI) sel.value = '';
  }

  function paintMute() {
    if ($('mini-mute')) {
      $('mini-mute').setAttribute('aria-pressed', String(speech.muted));
      $('mini-mute-text').textContent = speech.muted ? 'Unmute' : 'Mute';
      $('mini-mute-icon').firstElementChild.setAttribute('href', cfg.icons + (speech.muted ? '#i-volume-off' : '#i-volume'));
    }
    if ($('mute')) {
      $('mute').setAttribute('aria-pressed', String(speech.muted));
      $('mute-text').textContent = speech.muted ? 'Unmute voice' : 'Mute voice';
      $('mute-icon').firstElementChild.setAttribute('href', cfg.icons + (speech.muted ? '#i-volume-off' : '#i-volume'));
    }
    if ($('test-voice')) $('test-voice').disabled = !speech.supported || speech.muted;
  }

  function toggleMute() {
    speech.muted = !speech.muted; store.set('muted', speech.muted);
    if (speech.muted) speech.stop();
    paintMute();
  }

  function syncEnhancer() {
    voice.enhancer = enhMaster && enhText;
    voice.noiseFilter = enhMaster && enhAudio;
    speech.enhancer = enhMaster;
    speech.preset = enhPreset;
    if ($('mini-enh')) {
      $('mini-enh').dataset.on = String(enhMaster);
      $('mini-enh-text').textContent = enhMaster ? 'AI Enhancer' : 'Enhancer Off';
    }
    if (!isDashboard()) return;
    $('enh-master').checked = enhMaster;
    $('enh-master-label').textContent = enhMaster ? 'On' : 'Off';
    $('enh-audio').checked = enhAudio;
    $('enh-text').checked = enhText;
    $('voice-preset').value = enhPreset;
    $('enh-audio').disabled = !enhMaster;
    $('enh-text').disabled = !enhMaster;
    $('voice-preset').disabled = !enhMaster;
    $('test-voice').disabled = !speech.supported || speech.muted;
    $('enhancer-badge').dataset.on = String(enhMaster);
    $('enhancer-badge-text').textContent = enhMaster ? 'AI Enhancer On' : 'AI Enhancer Off';
    $('enh-status').textContent = enhMaster
      ? 'Mic noise filter, smart cleanup & enhanced voice output.'
      : 'Enhancer paused — using raw microphone and standard voice.';
    $('clarity-chip').textContent = enhMaster ? voice.clarity() : 'Off';
  }

  /* ---------- waveform (compact, hugs the orb) ---------- */
  function resizeWave() {
    if (!canvas) return;
    const r = canvas.getBoundingClientRect(), d = window.devicePixelRatio || 1;
    W = canvas.width = r.width * d; H = canvas.height = r.height * d;
  }
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  function frame(t) {
    if (canvas && ctx && document.body.contains(canvas)) {
      ctx.clearRect(0, 0, W, H);
      const dpr = window.devicePixelRatio || 1;
      const n = 56, step = W / n, mid = H / 2, gap = 64 * dpr, maxSpan = Math.min(W * 0.36, 175 * dpr);
      if (state === 'listening') {
        level += (voice.level() - level) * 0.3;
        if (t - lastClarityAt > 300) {
          lastClarityAt = t;
          if ($('clarity-chip')) $('clarity-chip').textContent = enhMaster ? voice.clarity() : 'Off';
        }
      } else level *= 0.8;
      const grad = ctx.createLinearGradient(0, 0, W, 0);
      grad.addColorStop(0, '#a99bff'); grad.addColorStop(1, '#8ec5ff');
      ctx.fillStyle = state === 'error' ? '#e5566d' : grad;
      for (let i = 0; i < n; i++) {
        const x = (i + 0.5) * step, p = i / n, dist = Math.abs(x - W / 2);
        if (dist < gap || dist > maxSpan) continue;
        const env = Math.max(0, 1 - (dist - gap) / Math.max(1, maxSpan - gap));
        let a = 0.03 + 0.02 * Math.sin(t / 650 + i * 0.45);
        if (state === 'listening') a = 0.05 + level * env * (0.28 + 0.22 * Math.abs(Math.sin(t / 130 + i * 1.6)));
        else if (state === 'speaking') a = 0.06 + 0.28 * env * Math.abs(Math.sin(t / 170 + i * 0.5) * Math.sin(t / 290 + i * 0.23));
        else if (state === 'processing') a = 0.04 + 0.20 * env * Math.exp(-Math.pow((p - ((t / 900) % 1.3 - 0.15)) * 6, 2));
        else if (state === 'error') a = 0.03;
        if (reduce) a *= 0.4;
        const h = Math.max(3 * dpr, a * H * 0.48);
        const bw = Math.max(2 * dpr, step * 0.38);
        ctx.beginPath();
        ctx.roundRect ? ctx.roundRect(x - bw / 2, mid - h / 2, bw, h, bw / 2) : ctx.rect(x - bw / 2, mid - h / 2, bw, h);
        ctx.fill();
      }
    }
    requestAnimationFrame(frame);
  }

  function tick() {
    if (!$('clock-date') || !$('clock-time')) return;
    const d = new Date();
    $('clock-date').textContent = d.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' });
    $('clock-time').textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  function applyTheme(next) {
    theme = next === 'midnight' ? 'midnight' : 'lavender';
    document.documentElement.dataset.theme = theme;
    store.set('theme', theme);
    if ($('theme-label')) $('theme-label').textContent = theme === 'midnight' ? 'Lavender theme' : 'Midnight theme';
    document.querySelectorAll('[data-theme-pick]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.themePick === theme);
      btn.setAttribute('aria-pressed', String(btn.dataset.themePick === theme));
    });
  }

  /* ---------- page mount (dashboard & section pages) ---------- */
  function updateSidebarActive() {
    const path = window.location.pathname;
    document.querySelectorAll('.sidebar nav a.nav').forEach((a) => {
      const linkPath = new URL(a.href, window.location.origin).pathname;
      a.classList.toggle('on', linkPath === path);
    });
  }

  function mountPage() {
    const dash = isDashboard();
    shell.dataset.onDashboard = String(dash);
    updateSidebarActive();
    applyTheme(theme);
    document.querySelectorAll('[data-theme-pick]').forEach((btn) => {
      btn.addEventListener('click', () => applyTheme(btn.dataset.themePick));
    });
    if (!dash) {
      canvas = ctx = null;
      setState(state);
      syncEnhancer();
      paintMute();
      return;
    }

    canvas = $('wave'); ctx = canvas.getContext('2d');
    resizeWave();
    tick();
    const summaryEl = $('summary-data');
    if (summaryEl) {
      try { render(JSON.parse(summaryEl.textContent)); } catch (e) { /* ignore */ }
    }

    const ol = $('transcript');
    if (ol) {
      ol.replaceChildren();
      transcriptHistory.forEach((entry) => appendTranscriptItem(entry.role, entry.text));
    }

    $('doc-file').addEventListener('change', async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const msg = $('doc-msg'); msg.textContent = 'Uploading…';
      const fd = new FormData(); fd.append('file', f);
      try {
        const res = await fetch(cfg.documentsUrl, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrf }, body: fd });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) msg.textContent = (d.file && d.file[0]) || d.detail || 'Upload failed.';
        else { msg.textContent = 'Uploaded “' + d.title + '”. Say “Summarize my uploaded document.”'; refresh(); }
      } catch (err) { msg.textContent = 'Upload failed. Check your connection.'; }
      e.target.value = '';
    });

    fillVoices();
    if ($('lang-select')) {
      $('lang-select').value = lang;
      $('lang-select').addEventListener('change', (e) => { lang = e.target.value; speech.lang = lang; store.set('lang', lang); fillVoices(); });
    }
    document.querySelectorAll('input[name=lang]').forEach((r) => {
      r.checked = r.value === lang;
      r.addEventListener('change', () => { lang = r.value; speech.lang = lang; store.set('lang', lang); fillVoices(); });
    });
    $('voice-select').addEventListener('change', (e) => { speech.voiceURI = e.target.value; store.set('voice', e.target.value); });
    $('rate').value = speech.rate;
    $('rate').addEventListener('input', (e) => { speech.rate = parseFloat(e.target.value); store.set('rate', speech.rate); });
    $('mute').addEventListener('click', toggleMute);
    if (!speech.supported) { $('mute').disabled = true; $('voice-select').disabled = true; $('rate').disabled = true; }

    $('show-tr').checked = store.get('tr', true);
    const paintTr = () => { $('transcript').hidden = !$('show-tr').checked; store.set('tr', $('show-tr').checked); };
    $('show-tr').addEventListener('change', paintTr); paintTr();

    $('enh-master').addEventListener('change', (e) => { enhMaster = e.target.checked; store.set('enh_master', enhMaster); syncEnhancer(); });
    $('enh-audio').addEventListener('change', (e) => { enhAudio = e.target.checked; store.set('enh_audio', enhAudio); syncEnhancer(); });
    $('enh-text').addEventListener('change', (e) => { enhText = e.target.checked; store.set('enh_text', enhText); syncEnhancer(); });
    $('voice-preset').addEventListener('change', (e) => { enhPreset = e.target.value; store.set('enh_preset', enhPreset); syncEnhancer(); });
    $('test-voice').addEventListener('click', async () => {
      if (!speech.supported) return;
      clearTimeout(errorTimer); speech.stop();
      setState('speaking', 'Previewing enhanced assistant voice…');
      await speech.preview(lang);
      if (state === 'speaking') setState('idle');
    });

    $('orb').addEventListener('click', handleOrbClick);
    $('start').addEventListener('click', startListening);
    $('stop').addEventListener('click', stopAll);

    paintMute();
    syncEnhancer();
    setState(state);
    if (!voice.supported) setState('idle', 'This browser has no speech recognition. Please use Chrome, Edge or Safari.');
  }

  /* ---------- global boot ---------- */
  speech.lang = lang; speech.voiceURI = store.get('voice', ''); speech.rate = store.get('rate', 1); speech.muted = store.get('muted', false);
  speech.onVoices = fillVoices;
  if ($('mini-orb')) $('mini-orb').addEventListener('click', handleOrbClick);
  if ($('mini-start')) $('mini-start').addEventListener('click', startListening);
  if ($('mini-stop')) $('mini-stop').addEventListener('click', stopAll);
  if ($('mini-mute')) { $('mini-mute').addEventListener('click', toggleMute); if (!speech.supported) $('mini-mute').disabled = true; }
  if ($('theme-toggle')) $('theme-toggle').addEventListener('click', () => applyTheme(theme === 'midnight' ? 'lavender' : 'midnight'));

  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state !== 'idle') stopAll(); });
  document.addEventListener('click', (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const link = e.target.closest('a[data-spa], #page-main a[href]');
    if (!link || link.target === '_blank' || link.hasAttribute('download')) return;
    const url = new URL(link.href, window.location.origin);
    if (url.origin !== window.location.origin) return;
    e.preventDefault();
    navigateTo(url.href);
  });
  window.addEventListener('popstate', () => navigateTo(window.location.href, { fromPop: true }));
  window.addEventListener('resize', resizeWave);

  mountPage();
  requestAnimationFrame(frame);
  setInterval(tick, 20000);
  setInterval(checkDue, 30000); checkDue();
})();
