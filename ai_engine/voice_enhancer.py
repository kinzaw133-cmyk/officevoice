"""AI Voice Enhancer: cleans noisy transcripts, handles bilingual English/Urdu input, and strips wake words."""
import logging
import re

from . import ai_service

log = logging.getLogger(__name__)

_LEAD_FILLER = re.compile(
    r"^(?:(?:hey|hi|hello|okay|ok)\s+(?:office\s*voice|assistant|computer)\s*[,:]?\s*|"
    r"(?:um+|uh+|erm+|er+|ah+|hmm+|well|so|actually|basically|you know|i mean|like)\s*[,:]?\s*)+",
    re.I,
)
_POLITE_LEAD = re.compile(
    r"^(?:could you|can you|would you|will you|please)\s+(?:please\s+)?"
    r"(?=(?:create|add|make|new|update|change|rename|reschedule|delete|remove|mark|complete|finish|"
    r"remind|schedule|book|set|save|take|write|find|search|show|read|list|give|summarize|explain|"
    r"tell|draft|plan|run|undo|remember|forget|open|go)\b)",
    re.I,
)
_MID_FILLER = re.compile(r"\b(?:um+|uh+|erm+|er+|ah+|hmm+|you know)\b[, ]*", re.I)
_STUTTER = re.compile(r"\b([a-zA-Z]{1,20})\s+\1\b", re.I)

_ASR_FIXES = (
    (re.compile(r"\bremained me\b", re.I), "remind me"),
    (re.compile(r"\bremind of me\b", re.I), "remind me"),
    (re.compile(r"\b(?:shedule|scedule|schedual)\b", re.I), "schedule"),
    (re.compile(r"\bmeating(s?)\b", re.I), r"meeting\1"),
    (re.compile(r"\bsummery\b", re.I), "summary"),
    (re.compile(r"\bsumari[sz]e\b", re.I), "summarize"),
    (re.compile(r"\bbrifing\b", re.I), "briefing"),
    (re.compile(r"\b(create|save|take|add|make|write|search|find|delete|show|read)\s+(a|my|the)\s+knot\b", re.I),
     r"\1 \2 note"),
    (re.compile(r"\b(\d{1,2}(?::\d{2})?)\s*([ap])\.?\s*m\.?(?!\w)", re.I),
     lambda m: f"{m.group(1)} {m.group(2).upper()}M"),
    (re.compile(r"\bo\s+clock\b", re.I), "o'clock"),
)

_COMMAND_HINT = re.compile(
    r"\b(?:task|tasks|note|notes|reminder|reminders|meeting|meetings|briefing|summarize|document|schedule|remind|draft|email|workflow|plan)\b",
    re.I,
)

_URDU_SCRIPT = re.compile(r"[\u0600-\u06FF]")
_URDU_TOKENS = {
    "کمپلیٹ": "complete", "مکمل": "complete", "پورا": "complete", "ختم": "complete",
    "فنش": "finish", "مارک": "mark", "ڈن": "done",
    "پینڈنگ": "pending", "باقی": "pending",
    "ٹاسک": "task", "ٹاسکس": "tasks", "کام": "tasks",
    "ال": "all", "آل": "all", "سارے": "all", "ساری": "all", "تمام": "all", "سب": "all",
    "دا": "the", "دی": "the", "آف": "of", "مائی": "my", "میرا": "my", "میرے": "my", "میری": "my",
    "نوٹ": "note", "نوٹس": "notes",
    "ریمائنڈر": "reminder", "ریمائنڈرز": "reminders", "یاد": "remind", "دلاؤ": "", "دلائیں": "",
    "میٹنگ": "meeting", "میٹنگز": "meetings",
    "بریفنگ": "briefing", "ڈیلی": "daily", "پلان": "plan",
    "سمری": "summary", "سمرائز": "summarize", "ڈاکومنٹ": "document",
    "آج": "today", "کل": "tomorrow", "ابھی": "now",
    "دکھاؤ": "show", "دکھائیں": "show", "بتاؤ": "tell", "بتائیں": "tell",
    "پڑھو": "read", "پڑھیں": "read", "بناؤ": "create", "بنائیں": "create", "لکھو": "write",
    "شیڈول": "schedule", "ڈیلیٹ": "delete", "حذف": "delete",
    "ای": "e", "میل": "mail", "ایمیل": "email", "ڈرافٹ": "draft",
    "اوپن": "open", "گو": "go", "ٹو": "to", "کھولو": "open", "کھولیں": "open",
    "سیٹنگز": "settings", "ڈیش": "dashboard", "بورڈ": "board", "ہوم": "home", "پیج": "page",
    "انڈو": "undo", "واپس": "undo", "رکو": "stop",
    "کرو": "", "کریں": "", "کر": "", "دو": "", "دیں": "", "کی": "", "کے": "", "کو": "", "اور": "and",
}

_ROMAN_URDU_MAP = {
    "mera": "my", "meri": "my", "mere": "my", "mujhe": "me", "aaj": "today", "kal": "tomorrow",
    "saare": "all", "saari": "all", "sab": "all", "tamam": "all", "kaam": "tasks",
    "mukammal": "complete", "banao": "create", "likho": "write", "dikhao": "show",
    "batao": "tell", "parho": "read", "yaad": "remind", "dilao": "me", "karo": "",
    "karen": "", "ki": "", "ke": "", "ko": "", "aur": "and", "naya": "new", "nayi": "new",
    "ruko": "stop", "kholo": "open", "jao": "go",
}
_ROMAN_URDU_STRONG = {
    "mera", "meri", "mere", "mujhe", "aaj", "kal", "saare", "saari", "tamam",
    "kaam", "mukammal", "banao", "likho", "dikhao", "batao", "parho", "yaad", "dilao", "ruko", "kholo",
}

ENHANCE_PROMPT = """You are the AI Voice Enhancer for OfficeVoice, a bilingual English/Urdu office assistant.
Clean up raw speech-to-text transcripts in {language}: remove filler words and stutters, fix speech-recognition
mishearings or homophones (e.g. office terms like task, note, reminder, meeting, schedule, briefing, summarize, email, workflow),
and pick the cleanest phrasing across any speech alternatives while preserving the speaker's exact intent, language, and names.
Do not invent details or answer the command. Reply with ONE JSON object only:
{{"enhanced": "<cleaned command>", "reason": "<short 2-5 word note or empty string>"}}"""


def _norm(text):
    return " ".join((text or "").split())


def _cap_sentence(text):
    return text[:1].upper() + text[1:] if text else text


def detect_spoken_language(text, fallback="en-US", auto_language=True):
    """Detect whether text is Urdu (script or Roman Urdu) or English."""
    if not auto_language:
        return fallback
    raw = _norm(text)
    if not raw:
        return fallback
    if _URDU_SCRIPT.search(raw):
        return "ur-PK"
    words = [w.lower().strip(".,!?") for w in raw.split()]
    hits = sum(1 for w in words if w in _ROMAN_URDU_STRONG)
    if hits >= 2 or (hits == 1 and any(w in {"kaam", "mukammal", "dikhao", "banao", "batao", "ruko"} for w in words)):
        return "ur-PK"
    if fallback.startswith("ur") and any(w in {"create", "show", "complete", "schedule", "remind", "draft", "plan", "open"} for w in words):
        return "en-US"
    return "en-US" if fallback == "ur-PK" and re.search(r"[a-zA-Z]{3,}", raw) else fallback


def strip_wake_word(text, wake_word):
    """Strip a custom wake word prefix if present; returns (remaining_text, matched)."""
    clean = _norm(text)
    wake = _norm(wake_word).lower()
    if not clean or not wake:
        return clean, False
    pat = re.compile(rf"^(?:{re.escape(wake)})[\s,:;.-]*(.*)$", re.I)
    m = pat.match(clean)
    if not m:
        return clean, False
    return _norm(m.group(1)), True


def _normalize_bilingual_command(text):
    """Map Urdu-script or Roman-Urdu office commands into clean English for deterministic rules."""
    tokens = text.split()
    if _URDU_SCRIPT.search(text):
        mapped, hits = [], 0
        for tok in tokens:
            clean = tok.strip("،.؟!,:;")
            if clean in _URDU_TOKENS:
                hits += 1
                rep = _URDU_TOKENS[clean]
                if rep:
                    mapped.append(rep)
            elif not _URDU_SCRIPT.search(clean):
                mapped.append(tok)
            else:
                mapped.append(clean)
        if hits >= 2 and mapped:
            joined = re.sub(r"\bdashboard\s+board\b", "dashboard", " ".join(mapped), flags=re.I)
            joined = re.sub(r"\be\s+mail\b", "email", joined, flags=re.I)
            return joined, True
        return text, False

    low_words = [t.lower().strip(".,!?;:") for t in tokens]
    roman_hits = sum(1 for w in low_words if w in _ROMAN_URDU_STRONG)
    if roman_hits >= 2 or (roman_hits == 1 and any(w in {"kaam", "mukammal", "dikhao", "banao", "batao", "ruko"} for w in low_words)):
        out = []
        for tok in tokens:
            w = tok.lower().strip(".,!?;:")
            if w in _ROMAN_URDU_MAP:
                rep = _ROMAN_URDU_MAP[w]
                if rep:
                    out.append(rep)
            else:
                out.append(tok)
        if out:
            return " ".join(out), True
    return text, False


def clean_transcript_rules(text):
    """Apply deterministic speech-to-text cleanup rules; returns (cleaned, notes)."""
    cur = _norm(text)
    if not cur:
        return "", []
    notes = []

    if not ai_service.is_configured():
        bi_mapped, bi_changed = _normalize_bilingual_command(cur)
        if bi_changed:
            cur = _norm(bi_mapped)
            notes.append("Normalized bilingual voice command")

    after_lead = _LEAD_FILLER.sub("", cur).strip()
    if after_lead and after_lead != cur:
        cur = after_lead
        notes.append("Removed speech fillers")

    after_mid = _norm(_MID_FILLER.sub(" ", cur))
    if after_mid and after_mid != cur:
        cur = after_mid
        if "Removed speech fillers" not in notes:
            notes.append("Removed speech fillers")

    after_polite = _POLITE_LEAD.sub("", cur).strip()
    if after_polite and after_polite != cur:
        cur = after_polite
        notes.append("Tightened voice phrasing")

    after_stutter = _norm(_STUTTER.sub(r"\1", cur))
    if after_stutter != cur:
        cur = after_stutter
        notes.append("Removed word repetition")

    fixed = cur
    for pat, repl in _ASR_FIXES:
        fixed = pat.sub(repl, fixed)
    fixed = _norm(fixed)
    if fixed != cur:
        cur = fixed
        notes.append("Fixed voice recognition terms")

    if notes or cur[:1].islower():
        cur = _cap_sentence(cur)
    return cur, notes


def _pick_best_candidate(primary, alternatives):
    """Pick the cleanest speech recognition alternative when multiple are supplied."""
    candidates = [_norm(primary)] + [_norm(a) for a in (alternatives or []) if _norm(a)]
    best_raw = candidates[0]
    best_clean, best_notes = clean_transcript_rules(best_raw)
    if len(candidates) == 1:
        return best_raw, best_clean, best_notes

    def score(raw, cleaned):
        s = 20 if _COMMAND_HINT.search(cleaned) else 0
        if raw != cleaned:
            s += 2
        return s + min(len(cleaned), 80) * 0.01

    best_score = score(best_raw, best_clean)
    for cand in candidates[1:]:
        cleaned, notes = clean_transcript_rules(cand)
        sc = score(cand, cleaned)
        if sc > best_score + 5:
            best_raw, best_clean, best_notes, best_score = cand, cleaned, notes, sc
            if "Selected clearest speech alternative" not in best_notes:
                best_notes = best_notes + ["Selected clearest speech alternative"]
    return best_raw, best_clean, best_notes


def enhance_transcript(text, language="en-US", alternatives=None, use_enhancer=True):
    """Clean and refine a spoken transcript; returns metadata alongside the enhanced text."""
    original = _norm(text)
    if not original or not use_enhancer:
        return {
            "original": original,
            "enhanced": original,
            "changed": False,
            "notes": [],
            "mode": "off",
        }

    _, cleaned, notes = _pick_best_candidate(original, alternatives)
    mode = "rules"

    if ai_service.is_configured():
        try:
            alts = [a for a in (_norm(x) for x in (alternatives or [])) if a and a != cleaned][:3]
            prompt = f"Primary transcript: {cleaned}"
            if alts:
                prompt += "\nAlternatives: " + " | ".join(alts)
            data = ai_service.complete_json(
                ENHANCE_PROMPT.format(language=language),
                [{"role": "user", "content": prompt}],
            )
            ai_text = _norm(data.get("enhanced")) if isinstance(data, dict) else ""
            if ai_text and len(ai_text) <= 500:
                reason = _norm(data.get("reason"))[:60] if isinstance(data.get("reason"), str) else ""
                if ai_text != cleaned and reason:
                    notes.append(reason)
                elif ai_text != original and not notes:
                    notes.append("AI refined transcript")
                cleaned = ai_text
                mode = "ai"
        except ai_service.AIServiceError as exc:
            log.warning("AI voice enhancer fell back to rules: %s", exc)

    return {
        "original": original,
        "enhanced": cleaned,
        "changed": cleaned != original,
        "notes": notes,
        "mode": mode,
    }
