/* Speech-to-text: Web Speech API + Web Audio DSP + custom wake word + smart barge-in interruption. */
(function (g) {
  'use strict';
  const SR = g.SpeechRecognition || g.webkitSpeechRecognition;
  const MESSAGES = {
    'not-allowed': 'Microphone access was blocked. Allow the microphone in your browser settings and try again.',
    'service-not-allowed': 'Speech recognition is not allowed in this browser or context.',
    'audio-capture': 'I could not find a working microphone.',
    'no-speech': "I didn't hear anything. Tap the microphone and try again.",
    'network': 'Speech recognition needs an internet connection.',
    'insecure': 'Voice input needs a secure connection (HTTPS) or localhost.',
    'unsupported': 'Speech recognition is not supported in this browser. Please use Chrome, Edge or Safari.',
    'default': 'Speech recognition failed. Please try again.'
  };

  function isEcho(heard, spoken) {
    const hw = heard.toLowerCase().replace(/[^a-z0-9\s]/g, '').split(/\s+/).filter((w) => w.length > 2);
    const sw = new Set((spoken || '').toLowerCase().replace(/[^a-z0-9\s]/g, '').split(/\s+/));
    if (!hw.length || !sw.size) return false;
    const overlap = hw.filter((w) => sw.has(w)).length;
    return overlap / hw.length >= 0.6;
  }

  class VoiceRecognizer {
    constructor(h) {
      this.h = Object.assign({ onStart() {}, onInterim() {}, onFinal() {}, onSilence() {}, onError() {}, onEnd() {} }, h);
      this.supported = !!SR; this.lang = 'en-US'; this.listening = false;
      this.enhancer = true; this.noiseFilter = true; this.continuousHandsFree = true;
      this.rec = null; this.wakeRec = null; this.bargeRec = null;
      this.stream = null; this.ctx = null; this.analyser = null; this.data = null;
      this._noiseFloor = 14;
      this._wakeActive = false;
    }
    level() {
      if (!this.analyser) return 0;
      this.analyser.getByteFrequencyData(this.data);
      const start = this.noiseFilter ? 2 : 0;
      const end = this.noiseFilter ? Math.min(this.data.length, 32) : this.data.length;
      let s = 0;
      for (let i = start; i < end; i++) s += this.data[i];
      const avg = s / Math.max(1, end - start);
      if (avg < 35) this._noiseFloor = this._noiseFloor * 0.94 + avg * 0.06;
      const cleaned = Math.max(0, avg - (this.noiseFilter ? this._noiseFloor * 0.65 : 0));
      return Math.min(1, cleaned / 78);
    }
    clarity() {
      if (!this.listening || !this.analyser) return this.noiseFilter ? 'DSP ready' : 'Standard';
      if (!this.noiseFilter) return 'Raw mic';
      return this._noiseFloor > 26 ? 'Noisy room' : this._noiseFloor > 14 ? 'Balanced' : 'Crystal clear';
    }
    async _mic() {
      if (!g.isSecureContext) throw { code: 'insecure' };
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
      const constraints = this.noiseFilter
        ? { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }
        : { audio: true };
      try { this.stream = await navigator.mediaDevices.getUserMedia(constraints); }
      catch (e) {
        if (e.name === 'OverconstrainedError') {
          try { this.stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
          catch (err) { throw { code: err.name === 'NotFoundError' ? 'audio-capture' : 'not-allowed' }; }
        } else {
          throw { code: e.name === 'NotFoundError' ? 'audio-capture' : 'not-allowed' };
        }
      }
      try {
        this.ctx = new (g.AudioContext || g.webkitAudioContext)();
        const src = this.ctx.createMediaStreamSource(this.stream);
        this.analyser = this.ctx.createAnalyser();
        this.analyser.fftSize = 256;
        this.analyser.smoothingTimeConstant = 0.72;
        this.data = new Uint8Array(this.analyser.frequencyBinCount);
        if (this.noiseFilter) {
          const hp = this.ctx.createBiquadFilter();
          hp.type = 'highpass'; hp.frequency.value = 85; hp.Q.value = 0.7;
          const presence = this.ctx.createBiquadFilter();
          presence.type = 'peaking'; presence.frequency.value = 2800; presence.Q.value = 1.1; presence.gain.value = 4.5;
          const lp = this.ctx.createBiquadFilter();
          lp.type = 'lowpass'; lp.frequency.value = 7800; lp.Q.value = 0.7;
          const comp = this.ctx.createDynamicsCompressor();
          comp.threshold.value = -28; comp.knee.value = 24; comp.ratio.value = 4;
          comp.attack.value = 0.005; comp.release.value = 0.18;
          const sink = this.ctx.createGain(); sink.gain.value = 0;
          src.connect(hp); hp.connect(presence); presence.connect(lp); lp.connect(comp);
          comp.connect(this.analyser); this.analyser.connect(sink); sink.connect(this.ctx.destination);
        } else {
          src.connect(this.analyser);
        }
        this._noiseFloor = 12;
      } catch (e) { this.analyser = null; }
    }
    _release() {
      if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
      if (this.ctx) this.ctx.close().catch(() => {});
      this.stream = this.ctx = this.analyser = null;
    }
    fail(code) { this.h.onError({ code, needsGesture: code === 'not-allowed' || code === 'service-not-allowed', message: MESSAGES[code] || MESSAGES.default }); }
    async start() {
      if (!SR) return this.fail('unsupported');
      if (this.listening) return;
      this.stopWake();
      this.stopBargeIn();
      this.listening = true;
      try { await this._mic(); } catch (e) { this.listening = false; return this.fail(e.code); }
      const rec = this.rec = new SR();
      let finalText = '', lastInterim = '', errored = false, silentRetry = false, confidence = 1;
      const altSet = new Set();
      rec.lang = this.lang; rec.interimResults = true; rec.continuous = false;
      rec.maxAlternatives = this.enhancer ? 3 : 1;
      rec.onstart = () => this.h.onStart();
      rec.onresult = (e) => {
        let interim = '';
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const res = e.results[i];
          if (res.isFinal) {
            finalText += res[0].transcript;
            if (typeof res[0].confidence === 'number' && res[0].confidence > 0) confidence = res[0].confidence;
            for (let j = 1; j < res.length; j++) {
              const alt = (res[j].transcript || '').trim();
              if (alt) altSet.add(alt);
            }
          } else {
            interim += res[0].transcript;
          }
        }
        lastInterim = (finalText + ' ' + interim).trim();
        this.h.onInterim(lastInterim);
      };
      rec.onerror = (e) => {
        if (e.error === 'aborted') return;
        if (e.error === 'no-speech' && this.continuousHandsFree) { silentRetry = true; return; }
        errored = true; this.fail(e.error);
      };
      rec.onend = () => {
        this.listening = false; this._release();
        const text = (finalText || (this.enhancer ? lastInterim : '')).trim();
        if (this.cancelled) { /* stopped */ }
        else if (text) this.h.onFinal(text, { alternatives: Array.from(altSet).slice(0, 4), confidence });
        else if (silentRetry || (!errored && this.continuousHandsFree)) this.h.onSilence();
        else if (!errored) this.fail('no-speech');
        this.h.onEnd();
      };
      this.cancelled = false;
      try { rec.start(); } catch (e) { this.listening = false; this._release(); this.fail(e && e.name === 'NotAllowedError' ? 'not-allowed' : 'default'); }
    }
    finish() { if (this.rec && this.listening) this.rec.stop(); }
    cancel() { this.cancelled = true; this.stopBargeIn(); if (this.rec && this.listening) this.rec.abort(); else this._release(); }

    /* ---------- Custom Wake Word listener ---------- */
    startWake(wakeWord, onTrigger) {
      if (!SR || !g.isSecureContext || this.listening || !wakeWord) return;
      this.stopWake();
      this._wakeActive = true;
      const phrase = wakeWord.trim().toLowerCase();
      const rec = this.wakeRec = new SR();
      rec.lang = this.lang; rec.interimResults = true; rec.continuous = true;
      rec.onresult = (e) => {
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const t = (e.results[i][0].transcript || '').trim();
          const low = t.toLowerCase();
          const idx = low.indexOf(phrase);
          if (idx !== -1) {
            const after = t.slice(idx + phrase.length).replace(/^[\s,.:;-]+/, '').trim();
            if (e.results[i].isFinal || !after) {
              this.stopWake();
              onTrigger(after);
              return;
            }
          }
        }
      };
      rec.onerror = () => { this._wakeActive = false; };
      rec.onend = () => {
        if (this._wakeActive && !this.listening) {
          setTimeout(() => { if (this._wakeActive && !this.listening) this.startWake(wakeWord, onTrigger); }, 350);
        }
      };
      try { rec.start(); } catch (e) { this._wakeActive = false; }
    }
    stopWake() {
      this._wakeActive = false;
      if (this.wakeRec) { try { this.wakeRec.abort(); } catch (e) {} this.wakeRec = null; }
    }

    /* ---------- Smart Interruption (Barge-In) while speaking ---------- */
    startBargeIn(spokenText, onInterrupt) {
      if (!SR || !g.isSecureContext || this.listening) return;
      this.stopBargeIn();
      const rec = this.bargeRec = new SR();
      rec.lang = this.lang; rec.interimResults = true; rec.continuous = false;
      rec.onresult = (e) => {
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const t = (e.results[i][0].transcript || '').trim();
          if (!t || isEcho(t, spokenText)) continue;
          if (/^\W*(stop|wait|quiet|silence|cancel|ruko)\W*$/i.test(t) || (e.results[i].isFinal && t.length > 3)) {
            this.stopBargeIn();
            onInterrupt(t, e.results[i].isFinal);
            return;
          }
        }
      };
      rec.onerror = () => { this.bargeRec = null; };
      rec.onend = () => { this.bargeRec = null; };
      try { rec.start(); } catch (e) { this.bargeRec = null; }
    }
    stopBargeIn() {
      if (this.bargeRec) { try { this.bargeRec.abort(); } catch (e) {} this.bargeRec = null; }
    }
  }
  g.VoiceRecognizer = VoiceRecognizer;
})(window);
