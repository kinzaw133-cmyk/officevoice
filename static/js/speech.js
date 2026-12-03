/* Text-to-speech: wraps SpeechSynthesis with AI Voice Enhancer presets, natural phrasing, and voice ranking. */
(function (g) {
  'use strict';
  const PRESETS = {
    balanced: { pitch: 1.02, rateMul: 1.0 },
    warm: { pitch: 0.94, rateMul: 0.96 },
    crisp: { pitch: 1.07, rateMul: 1.05 },
    calm: { pitch: 0.9, rateMul: 0.9 }
  };
  const QUALITY_VOICE = /natural|neural|online|aria|jenny|guy|sonia|libby|google/i;
  const SAMPLES = {
    'en': 'AI Voice Enhancer is active. Your voice assistant sounds clear and ready.',
    'es': 'El mejorador de voz con inteligencia artificial está activo y listo.',
    'fr': "L'amélioration vocale par IA est active et prête à vous aider.",
    'ur': 'AI voice enhancer is active and ready for Urdu and English commands.'
  };

  class SpeechOutput {
    constructor() {
      this.supported = 'speechSynthesis' in g;
      this.voices = []; this.muted = false; this.rate = 1; this.voiceURI = ''; this.lang = 'en-US';
      this.enhancer = true; this.preset = 'balanced';
      this.onVoices = null; this.onStart = null; this.onEnd = null; this._token = 0;
      if (this.supported) {
        const load = () => { this.voices = g.speechSynthesis.getVoices(); if (this.onVoices) this.onVoices(); };
        load(); g.speechSynthesis.addEventListener('voiceschanged', load);
      }
    }
    voicesForLang(lang) {
      const base = lang.split('-')[0].toLowerCase();
      return this.voices.filter((v) => v.lang.toLowerCase().startsWith(base));
    }
    pick(lang) {
      const list = this.voicesForLang(lang);
      const exact = (v) => v.lang.toLowerCase() === lang.toLowerCase();
      return list.find((v) => v.voiceURI === this.voiceURI) ||
        (this.enhancer ? list.find((v) => exact(v) && QUALITY_VOICE.test(v.name)) || list.find((v) => QUALITY_VOICE.test(v.name)) : null) ||
        list.find(exact) || list[0] || null;
    }
    _prepare(text) {
      if (!this.enhancer) return text;
      return String(text || '')
        .replace(/[*_`#]+/g, '')
        .replace(/\s*[·•—]\s*/g, ', ')
        .replace(/\bvs\.?\b/gi, 'versus')
        .replace(/\s+/g, ' ')
        .trim();
    }
    stop() { this._token++; if (this.supported) g.speechSynthesis.cancel(); }
    speak(text, lang) {
      lang = lang || this.lang;
      const prepared = this._prepare(text);
      return new Promise((resolve) => {
        if (!this.supported || this.muted || !prepared) return resolve({ skipped: true });
        this.stop();
        const token = this._token;
        const chunks = prepared.match(/[^.!?;\n]+[.!?;]*\s*/g) || [prepared]; // short chunks avoid Chrome cut-off
        const cfg = this.enhancer ? (PRESETS[this.preset] || PRESETS.balanced) : { pitch: 1, rateMul: 1 };
        const effectiveRate = Math.min(1.5, Math.max(0.65, this.rate * cfg.rateMul));
        let i = 0;
        const next = () => {
          if (token !== this._token) return resolve({ cancelled: true });
          if (i >= chunks.length) { if (this.onEnd) this.onEnd(); return resolve({ done: true }); }
          const u = new SpeechSynthesisUtterance(chunks[i++]);
          const v = this.pick(lang);
          if (v) { u.voice = v; u.lang = v.lang; } else { u.lang = lang; }
          u.rate = effectiveRate;
          u.pitch = cfg.pitch;
          u.onend = next;
          u.onerror = (e) => resolve(e.error === 'interrupted' || e.error === 'canceled' ? { cancelled: true } : { error: e.error });
          if (i === 1 && this.onStart) this.onStart();
          g.speechSynthesis.speak(u);
        };
        next();
      });
    }
    preview(lang) {
      lang = lang || this.lang;
      const base = lang.split('-')[0].toLowerCase();
      return this.speak(SAMPLES[base] || SAMPLES.en, lang);
    }
  }
  g.SpeechOutput = SpeechOutput;
})(window);
