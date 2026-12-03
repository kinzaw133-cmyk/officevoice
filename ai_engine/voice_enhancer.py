"""AI Voice Enhancer: cleans noisy speech-to-text transcripts before intent detection.

Works both with a configured AI model (refining ASR mishearings and selecting among
speech alternatives) and offline using deterministic speech cleanup rules.
"""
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
    r"remind|schedule|book|set|save|take|write|find|search|show|read|list|give|summarize|explain|tell)\b)",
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
    r"\b(?:task|tasks|note|notes|reminder|reminders|meeting|meetings|briefing|summarize|document|schedule|remind)\b",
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
    "ریمائنڈر": "reminder", "ریمائنڈرز": "reminders", "یاد": "remind",
    "میٹنگ": "meeting", "میٹنگز": "meetings",
    "بریفنگ": "briefing", "ڈیلی": "daily",
    "سمری": "summary", "سمرائز": "summarize", "ڈاکومنٹ": "document",
    "آج": "today", "کل": "tomorrow",
    "دکھاؤ": "show", "دکھائیں": "show", "بتاؤ": "tell", "بتائیں": "tell",
    "پڑھو": "read", "پڑھیں": "read", "بناؤ": "create", "بنائیں": "create", "لکھو": "write",
    "شیڈول": "schedule", "ڈیلیٹ": "delete", "حذف": "delete",
    "اوپن": "open", "گو": "go", "ٹو": "to", "کھولو": "open", "کھولیں": "open",
    "سیٹنگز": "settings", "ڈیش": "dashboard", "بورڈ": "board", "ہوم": "home", "پیج": "page",
    "کرو": "", "کریں": "", "کر": "", "دو": "", "دیں": "", "کی": "", "کے": "", "کو": "", "اور": "and",
}

ENHANCE_PROMPT = """You are the AI Voice Enhancer for OfficeVoice, a voice-controlled office assistant.
Clean up raw speech-to-text transcripts in {language}: remove filler words and stutters, fix speech-recognition
mishearings or homophones (e.g. office terms like task, note, reminder, meeting, schedule, briefing, summarize),
and pick the cleanest phrasing across any speech alternatives while preserving the speaker's exact intent and names.
Do not invent details or answer the command. Reply with ONE JSON object only:
{{"enhanced": "<cleaned command>", "reason": "<short 2-5 word note or empty string>"}}"""


def _norm(text):
    return " ".join((text or "").split())


def _cap_sentence(text):
    return text[:1].upper() + text[1:] if text else text


def _normalize_urdu_command(text):
    """Map Urdu-script or phonetically transliterated office commands to English for rule parsing."""
    if not _URDU_SCRIPT.search(text):
        return text, False
    tokens = text.split()
    mapped = []
    hits = 0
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
        joined = " ".join(mapped)
        return re.sub(r"\bdashboard\s+board\b", "dashboard", joined, flags=re.I), True
    return text, False


def clean_transcript_rules(text):
    """Apply deterministic speech-to-text cleanup rules; returns (cleaned, notes)."""
    cur = _norm(text)
    if not cur:
        return "", []
    notes = []

    if not ai_service.is_configured():
        urdu_mapped, urdu_changed = _normalize_urdu_command(cur)
        if urdu_changed:
            cur = _norm(urdu_mapped)
            notes.append("Normalized Urdu voice command")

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
        s = 0
        if _COMMAND_HINT.search(cleaned):
            s += 20
        if raw != cleaned:
            s += 2
        s += min(len(cleaned), 80) * 0.01
        return s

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
