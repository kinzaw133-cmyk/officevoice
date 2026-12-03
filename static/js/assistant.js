/* Strict voice-only AI agent controller: blocks all mouse/keyboard commands, runs continuous hands-free loop. */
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

  const LANG_LABELS = { 'en-US': 'English (US)', 'en-GB': 'English (UK)', 'es-ES': 'Español', 'fr-FR': 'Français', 'ur-PK': 'اردو' };
  const PRESET_LABELS = { balanced: 'Balanced AI', warm: 'Warm Studio', crisp: 'Crisp Clarity', calm: 'Calm Briefing' };

  const speech = new SpeechOutput();
  let lang = store.get('lang', 'en-US'), state = 'idle', errorTimer = null, activeReq = null, rearmTimer = null;
  let theme = store.get('theme', 'lavender') === 'midnight' ? 'midnight' : 'lavender';
  let enhMaster = store.get('enh_master', true), enhAudio = store.get('enh_audio', true),
      enhText = store.get('enh_text', true), enhPreset = store.get('enh_preset', 'balanced'),
      bargeEnabled = store.get('barge', true), showTranscript = store.get('tr', true),
      wakeEnabled = false, wakeWord = 'hey office';
  let lastClarityAt = 0, navToken = 0, lastReply = '', voiceGateShown = false;
  let canvas = null, ctx = null, W = 0, H = 0, level = 0;
  const dueQueue = [];
  const transcriptHistory = [];
  const HINTS = {
    idle: 'Voice-only mode ready — speak any command.',
    listening: 'Listening hands-free… speak your command naturally.',
    processing: 'Working on it…',
    speaking: 'Speaking… say “Stop” or speak a new command to interrupt.',
    error: ''
  };
  const LABEL = { idle: 'Standby', listening: 'Listening…', processing: 'Thinking…', speaking: 'Speaking…', error: 'Error' };
  const isDashboard = () => Boolean($('stage') && $('wave'));

  /* ---------- Strict Mouse & Keyboard Input Blocker ---------- */
  function blockManualInput(e) {
    const gate = $('voice-gate');
    if (gate && !gate.hidden && e.target && gate.contains(e.target) &&
        (e.type === 'click' || e.type === 'mousedown' || e.type === 'mouseup')) {
      return; // allow only the one-time browser mic permission gate if required by browser policy
    }
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
  }
  ['click', 'dblclick', 'mousedown', 'mouseup', 'contextmenu', 'keydown', 'keypress', 'keyup', 'submit', 'change', 'input'].forEach((evt) => {
    document.addEventListener(evt, blockManualInput, true);
  });

  /* ---------- wake word / hands-free monitor ---------- */
  function scheduleRearm(delay) {
    clearTimeout(rearmTimer);
    rearmTimer = setTimeout(() => {
      if (state === 'idle' && !voiceGateShown && !wakeEnabled && voice.supported) startListening();
    }, delay || 250);
  }

  function syncWakeMonitor() {
    if (wakeEnabled && state === 'idle' && voice.supported && !voiceGateShown) {
      voice.lang = lang;
      voice.startWake(wakeWord, (after) => {
        if (after) handleCommand(after, {});
        else startListening();
      });
    } else {
      voice.stopWake();
    }
  }

  /* ---------- state ---------- */
  function setState(next, hint) {
    state = next;
    if (next !== 'speaking') voice.stopBargeIn();
    if ($('mini-pill')) $('mini-pill').dataset.state = next;
    if ($('mini-status')) $('mini-status').textContent = LABEL[next];
    if ($('mini-orb')) $('mini-orb').dataset.state = next;
    if ($('mini-live')) {
      if (next === 'processing') $('mini-live').textContent = 'Working on it…';
      else if (next === 'error' && hint) $('mini-live').textContent = hint;
      else if (next === 'idle' && lastReply) $('mini-live').textContent = lastReply;
    }

    if (isDashboard()) {
      $('stage').dataset.state = next; $('pill').dataset.state = next;
      $('status').textContent = LABEL[next];
      $('hint').textContent = hint || HINTS[next];
      if (next !== 'listening') $('interim').textContent = '';
    }
    if (next === 'idle') {
      flushDue();
      syncWakeMonitor();
    } else {
      voice.stopWake();
    }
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

  function fail(msg, needsGesture) {
    if (needsGesture) {
      voiceGateShown = true;
      if ($('voice-gate')) $('voice-gate').hidden = false;
      setState('error', 'Browser requires one tap to unlock microphone access.');
      return;
    }
    setState('error', msg); log('error', msg);
    speakWithBargeIn(msg, lang);
    clearTimeout(errorTimer);
    errorTimer = setTimeout(() => {
      if (state === 'error') {
        setState('idle');
        if (!wakeEnabled) scheduleRearm(250);
      }
    }, 3500);
  }

  /* ---------- voice in & smart interruption ---------- */
  const voice = new VoiceRecognizer({
    onStart() {
      voiceGateShown = false;
      if ($('voice-gate')) $('voice-gate').hidden = true;
      setState('listening');
      if ($('clarity-chip')) $('clarity-chip').textContent = voice.clarity();
    },
    onInterim(t) {
      if ($('interim')) $('interim').textContent = t;
      if ($('mini-live') && t) $('mini-live').textContent = t;
    },
    onFinal(t, meta) { handleCommand(t, meta); },
    onSilence() {
      setState('idle');
      if (!wakeEnabled) scheduleRearm(250);
    },
    onError(e) { fail(e.message, e.needsGesture); },
    onEnd() {
      if (state === 'listening') {
        setState('idle');
        if (!wakeEnabled && !voiceGateShown) scheduleRearm(250);
      }
      if ($('clarity-chip')) $('clarity-chip').textContent = enhMaster ? voice.clarity() : 'Off';
    }
  });

  function startListening() {
    clearTimeout(errorTimer); clearTimeout(rearmTimer);
    speech.stop(); voice.stopBargeIn(); voice.stopWake();
    voice.lang = lang; voice.start();
  }

  function stopAll() {
    const r = activeReq; activeReq = null; if (r) r.abort();
    voice.cancel(); speech.stop(); dueQueue.length = 0; setState('idle');
    if (!wakeEnabled && !voiceGateShown) scheduleRearm(250);
  }

  async function speakWithBargeIn(text, speakLang) {
    if (bargeEnabled && enhMaster && !speech.muted && text) {
      voice.lang = speakLang || lang;
      voice.startBargeIn(text, (heard, isFinal) => {
        speech.stop();
        if (/^\W*(stop|wait|quiet|silence|cancel|ruko)\W*$/i.test(heard)) {
          setState('idle');
          if (!wakeEnabled) scheduleRearm(250);
        } else if (isFinal) {
          handleCommand(heard, {});
        } else {
          startListening();
        }
      });
    }
    const res = await speech.speak(text, speakLang);
    voice.stopBargeIn();
    return res;
  }

  /* ---------- SPA navigation (voice-driven) ---------- */
  async function navigateTo(url, opts) {
    opts = opts || {};
    const targetUrl = new URL(url, window.location.origin);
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

  /* ---------- voice UI command execution ---------- */
  function applyUiCommand(ui) {
    if (!ui) return;
    if (ui.theme) applyTheme(ui.theme === 'toggle' ? (theme === 'midnight' ? 'lavender' : 'midnight') : ui.theme);
    if (ui.voice_preset) { enhPreset = ui.voice_preset; store.set('enh_preset', enhPreset); syncEnhancer(); }
    if (ui.copy_text && navigator.clipboard) navigator.clipboard.writeText(ui.copy_text).catch(() => {});
    const act = ui.action;
    if (act === 'mute') { speech.muted = true; store.set('muted', true); speech.stop(); paintMute(); }
    else if (act === 'unmute') { speech.muted = false; store.set('muted', false); paintMute(); }
    else if (act === 'faster') { speech.rate = Math.min(1.3, +(speech.rate + 0.1).toFixed(2)); store.set('rate', speech.rate); paintMute(); }
    else if (act === 'slower') { speech.rate = Math.max(0.7, +(speech.rate - 0.1).toFixed(2)); store.set('rate', speech.rate); paintMute(); }
    else if (act === 'normal_speed') { speech.rate = 1; store.set('rate', 1); paintMute(); }
    else if (act === 'enhancer_on') { enhMaster = true; store.set('enh_master', true); syncEnhancer(); }
    else if (act === 'enhancer_off') { enhMaster = false; store.set('enh_master', false); syncEnhancer(); }
    else if (act === 'noise_on') { enhAudio = true; store.set('enh_audio', true); syncEnhancer(); }
    else if (act === 'noise_off') { enhAudio = false; store.set('enh_audio', false); syncEnhancer(); }
    else if (act === 'cleanup_on') { enhText = true; store.set('enh_text', true); syncEnhancer(); }
    else if (act === 'cleanup_off') { enhText = false; store.set('enh_text', false); syncEnhancer(); }
    else if (act === 'barge_on') { bargeEnabled = true; store.set('barge', true); syncEnhancer(); }
    else if (act === 'barge_off') { bargeEnabled = false; store.set('barge', false); syncEnhancer(); }
    else if (act === 'transcript_show') { showTranscript = true; store.set('tr', true); syncTranscriptVisibility(); }
    else if (act === 'transcript_hide') { showTranscript = false; store.set('tr', false); syncTranscriptVisibility(); }
    else if (act === 'transcript_clear') { transcriptHistory.length = 0; if ($('transcript')) $('transcript').replaceChildren(); }
    else if (act === 'scroll_down') { window.scrollBy({ top: 380, behavior: 'smooth' }); }
    else if (act === 'scroll_up') { window.scrollBy({ top: -380, behavior: 'smooth' }); }
    else if (act === 'scroll_top') { window.scrollTo({ top: 0, behavior: 'smooth' }); }
    else if (act === 'scroll_bottom') { window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' }); }
    else if (act === 'logout' && $('logout-form')) {
      setTimeout(() => HTMLFormElement.prototype.submit.call($('logout-form')), 900);
    }
  }

  /* ---------- talk to Django ---------- */
  function handleCommand(text, meta) {
    log('user', text);
    if (/^\W*(stop|stop talking|be quiet|quiet|silence|cancel|ruko)\W*$/i.test(text)) return stopAll();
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
      if (res.status === 401 || res.status === 403) { fail('Your session has expired.'); setTimeout(() => { location.href = cfg.loginUrl; }, 2500); return; }
      if (res.status === 429) return fail('You are sending commands too quickly. Please wait a moment.');
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) return fail('The server had a problem. Please try again.');
      await respond(data);
    } catch (err) {
      if (err.name === 'AbortError' && activeReq !== ctrl) return;
      fail(err.name === 'AbortError' ? 'That took too long. Please try again.' : 'I could not reach the server.');
    } finally { clearTimeout(timer); if (activeReq === ctrl) activeReq = null; }
  }

  async function respond(data) {
    if (data.enhancement_applied && data.enhanced_command) {
      const note = data.enhancement_notes && data.enhancement_notes.length ? ' (' + data.enhancement_notes[0] + ')' : '';
      log('enhanced-note', 'AI enhanced → “' + data.enhanced_command + '”' + note);
    }
    if (data.switch_language) {
      lang = data.switch_language;
      speech.lang = lang;
      store.set('lang', lang);
    }
    if (data.preferences) {
      wakeEnabled = Boolean(data.preferences.wake_enabled);
      wakeWord = data.preferences.wake_word || wakeWord;
    }
    if (data.ui_command) applyUiCommand(data.ui_command);
    log(data.success ? 'assistant' : 'error', data.response);

    if (data.navigate_to) {
      const samePath = data.navigate_to === window.location.pathname;
      if (!samePath || data.refresh) await navigateTo(data.navigate_to, { replace: samePath });
    } else if (data.refresh) {
      if (isDashboard()) refresh();
      else await navigateTo(window.location.pathname, { replace: true });
    }
    syncEnhancer();

    const speakLang = data.response_language || data.detected_language || lang;
    setState('speaking');
    await speakWithBargeIn(data.response, speakLang);
    if (state !== 'speaking') return;
    if (data.ui_command && data.ui_command.action === 'logout') return;
    if (data.awaiting_reply || !wakeEnabled) {
      startListening();
    } else {
      setState('idle');
    }
  }

  /* ---------- dashboard cards & proactive AI ---------- */
  function fill(id, items, empty, build) {
    const ul = $(id); if (!ul) return;
    ul.replaceChildren();
    if (!items.length) { const li = el('li'); li.appendChild(el('span', 'empty', empty)); ul.appendChild(li); return; }
    items.forEach((i) => { const li = el('li'); const d = el('div'); build(d, i); li.appendChild(d); ul.appendChild(li); });
  }
  function render(s) {
    if (s.preferences) {
      wakeEnabled = Boolean(s.preferences.wake_enabled);
      wakeWord = s.preferences.wake_word || wakeWord;
    }
    if (!isDashboard()) return;
    $('s-pending').textContent = s.counts.pending; $('s-today').textContent = s.counts.due_today;
    $('s-done').textContent = s.counts.completed; $('s-meet').textContent = s.counts.meetings_today;
    fill('l-meet', (s.meetings || []).slice(0, 3), 'No upcoming meetings.', (d, m) => { d.append(el('b', '', m.title), el('small', '', m.when + (m.location ? ' · ' + m.location : ''))); });
    fill('l-rem', (s.reminders || []).slice(0, 3), 'No upcoming reminders.', (d, r) => { d.append(el('b', '', r.title), el('small', '', r.when)); });
    fill('l-doc', (s.documents || []).slice(0, 3), 'No documents uploaded.', (d, x) => { d.append(el('b', '', x.title), el('small', '', x.when + (x.summarized ? ' · summarized' : ''))); });

    const sugs = s.suggestions || [];
    const bar = $('proactive-bar');
    if (bar) {
      if (sugs.length) {
        bar.hidden = false;
        $('proactive-msg').textContent = sugs[0].message;
        $('proactive-btn').textContent = 'Say: “' + sugs[0].action_command + '”';
      } else {
        bar.hidden = true;
      }
    }
  }
  async function refresh() {
    if (!isDashboard()) return;
    try { const r = await fetch(cfg.summaryUrl, { credentials: 'same-origin' }); if (r.ok) render(await r.json()); } catch (e) { /* keep old data */ }
  }

  /* ---------- reminders ---------- */
  async function checkDue() {
    try {
      const r = await fetch(cfg.dueUrl, { credentials: 'same-origin' });
      if (r.ok) { (await r.json()).forEach((x) => dueQueue.push(x)); flushDue(); }
    } catch (e) { /* offline */ }
  }
  function flushDue() {
    if ((state !== 'idle' && state !== 'listening') || !dueQueue.length) return;
    const r = dueQueue.shift(), msg = 'Reminder: ' + r.title;
    log('assistant', msg); refresh();
    voice.cancel();
    setState('speaking');
    speakWithBargeIn(msg, lang).then(() => {
      if (state === 'speaking') {
        if (!wakeEnabled) startListening();
        else setState('idle');
      }
    });
  }

  /* ---------- status indicators ---------- */
  function paintMute() {
    if ($('mini-mute-badge')) $('mini-mute-badge').textContent = speech.muted ? 'Muted' : 'Voice On';
    if ($('mute-pill')) $('mute-pill').textContent = speech.muted ? 'Voice: Muted' : 'Voice: Active';
    if ($('speed-pill')) $('speed-pill').textContent = 'Speed: ' + speech.rate.toFixed(1) + 'x';
  }

  function syncTranscriptVisibility() {
    if ($('transcript')) $('transcript').hidden = !showTranscript;
    if ($('show-tr')) $('show-tr').textContent = showTranscript ? 'Showing' : 'Hidden';
  }

  function syncEnhancer() {
    voice.enhancer = enhMaster && enhText;
    voice.noiseFilter = enhMaster && enhAudio;
    speech.enhancer = enhMaster;
    speech.preset = enhPreset;
    if ($('mini-enh')) {
      $('mini-enh').dataset.on = String(enhMaster);
      $('mini-enh-text').textContent = wakeEnabled ? ('Wake: ' + wakeWord) : (enhMaster ? 'AI Enhancer' : 'Enhancer Off');
    }
    if ($('set-wake-word')) $('set-wake-word').textContent = wakeWord;
    if ($('set-wake-enabled')) $('set-wake-enabled').textContent = wakeEnabled ? 'Enabled' : 'Off';
    if (!isDashboard()) return;
    if ($('enh-master')) $('enh-master').textContent = enhMaster ? 'On' : 'Off';
    if ($('lang-select')) $('lang-select').textContent = LANG_LABELS[lang] || lang;
    if ($('voice-preset')) $('voice-preset').textContent = PRESET_LABELS[enhPreset] || enhPreset;
    if ($('enhancer-badge')) $('enhancer-badge').dataset.on = String(enhMaster);
    if ($('enhancer-badge-text')) $('enhancer-badge-text').textContent = wakeEnabled ? ('Wake: ' + wakeWord) : (enhMaster ? 'AI Enhancer On' : 'AI Enhancer Off');
    if ($('enh-status')) $('enh-status').textContent = enhMaster ? (enhAudio ? 'Active' : 'Text only') : 'Off';
    if ($('clarity-chip')) $('clarity-chip').textContent = enhMaster ? voice.clarity() : 'Off';
  }

  function applyTheme(next) {
    theme = next === 'midnight' ? 'midnight' : 'lavender';
    document.documentElement.dataset.theme = theme;
    store.set('theme', theme);
    if ($('theme-label')) $('theme-label').textContent = theme === 'midnight' ? 'Theme: Midnight' : 'Theme: Lavender';
    document.querySelectorAll('[data-theme-pick]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.themePick === theme);
    });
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

  /* ---------- page mount ---------- */
  function updateSidebarActive() {
    const path = window.location.pathname;
    document.querySelectorAll('.sidebar nav .nav').forEach((item) => {
      item.classList.toggle('on', item.dataset.navPath === path);
    });
  }

  function mountPage() {
    const dash = isDashboard();
    shell.dataset.onDashboard = String(dash);
    updateSidebarActive();
    applyTheme(theme);
    paintMute();
    syncEnhancer();
    if (!dash) {
      canvas = ctx = null;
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
    syncTranscriptVisibility();
    syncEnhancer();
    paintMute();
    if (!voice.supported) setState('error', 'Speech recognition requires Chrome, Edge, or Safari.');
  }

  /* ---------- global boot ---------- */
  speech.lang = lang; speech.voiceURI = store.get('voice', ''); speech.rate = store.get('rate', 1); speech.muted = store.get('muted', false);

  if ($('unlock-voice-btn')) {
    $('unlock-voice-btn').addEventListener('click', () => {
      voiceGateShown = false;
      if ($('voice-gate')) $('voice-gate').hidden = true;
      if (wakeEnabled) syncWakeMonitor();
      else startListening();
    });
  }

  window.addEventListener('popstate', () => navigateTo(window.location.href, { fromPop: true }));
  window.addEventListener('resize', resizeWave);

  mountPage();
  requestAnimationFrame(frame);
  setInterval(tick, 20000);
  setInterval(checkDue, 30000);

  if (voice.supported) {
    if (wakeEnabled) syncWakeMonitor();
    else startListening();
  }
})();
