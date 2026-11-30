"""Bestie Voice Intelligence Engine (BVIE) — Clinical Transcription Correction Service (WP3).

Strict clinical safety & exam-integrity rules:
1. Repairs speech-recognition spelling, medical terminology splits, grammar, and punctuation ONLY.
2. NEVER invents clinical findings, diagnoses, exam results, or treatment advice.
3. Strictly preserves ALL negations ("no chest pain", "denies allergy", "without fever").
4. Strictly preserves ALL numbers, dosages, vital signs, dates, and units — NEVER silently normalizes
   e.g. `0.5 g` to `500 mg` or changes numeric magnitudes.
5. Explicitly highlights medications, dosages/vitals, negations, and uncertain ASR phrases so the
   student must inspect and explicitly APPROVE before any text reaches clinical endpoints.
6. In `exam` mode, runs strictly deterministic cleanup only (never generative LLM paraphrasing).
"""
from __future__ import annotations

import re
from typing import Any

import clinical_rules

# Curated clinical ASR misrecognition repairs (regex pattern -> (replacement, reason))
_CLINICAL_ASR_REPAIRS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\bdis\s*nea\b|\bdispnea\b|\bdyspnea\b", re.IGNORECASE), "dyspnoea", "Standardized clinical respiratory term"),
    (re.compile(r"\btac\s*kip\s*nea\b|\btacky\s*pnea\b|\btachypnea\b", re.IGNORECASE), "tachypnoea", "Standardized clinical respiratory term"),
    (re.compile(r"\bhypo\s*xemia\b|\bhypoxemia\b", re.IGNORECASE), "hypoxaemia", "Standardized clinical respiratory term"),
    (re.compile(r"\bsp\s*o\s*2\b|\bs\s*p\s*o\s*2\b|\bspo\s+2\b", re.IGNORECASE), "SpO2", "Standardized pulse oximetry notation"),
    (re.compile(r"\bpneumo\s+thorax\b|\bnew\s*mo\s*thorax\b", re.IGNORECASE), "pneumothorax", "Repaired split clinical term"),
    (re.compile(r"\bhemo\s*ptysis\b|\bhaemo\s+ptysis\b", re.IGNORECASE), "haemoptysis", "Standardized clinical symptom term"),
    (re.compile(r"\bpleur\s+itic\b|\bpluritic\b", re.IGNORECASE), "pleuritic", "Repaired ASR spelling of clinical term"),
    (re.compile(r"\bcrepi\s+tations\b", re.IGNORECASE), "crepitations", "Repaired split auscultation term"),
    (re.compile(r"\bausculta\s+tion\b", re.IGNORECASE), "auscultation", "Repaired split examination term"),
    (re.compile(r"\bs\s+bar\b|\besbar\b", re.IGNORECASE), "SBAR", "Standardized handover acronym"),
    (re.compile(r"\bnews\s+2\b|\bnews\s+two\b", re.IGNORECASE), "NEWS2", "Standardized early warning score acronym"),
    (re.compile(r"\ba\s*b\s*c\s*d\s*e\b", re.IGNORECASE), "ABCDE", "Standardized emergency assessment acronym"),
    (re.compile(r"\be\s*c\s*g\b", re.IGNORECASE), "ECG", "Standardized diagnostic acronym"),
    (re.compile(r"\ba\s*b\s*g\b", re.IGNORECASE), "ABG", "Standardized diagnostic acronym"),
    (re.compile(r"\bf\s*b\s*c\b", re.IGNORECASE), "FBC", "Standardized diagnostic acronym"),
    (re.compile(r"\bc\s*x\s*r\b", re.IGNORECASE), "CXR", "Standardized diagnostic acronym"),
    (re.compile(r"\bamoxycillin\b|\bamoxi\s+cillin\b", re.IGNORECASE), "amoxicillin", "Repaired medication ASR spelling"),
    (re.compile(r"\bcef\s+triaxone\b|\bceftrixone\b", re.IGNORECASE), "ceftriaxone", "Repaired medication ASR spelling"),
    (re.compile(r"\blevo\s+floxacin\b", re.IGNORECASE), "levofloxacin", "Repaired medication ASR spelling"),
    (re.compile(r"\bco\s+amoxiclav\b|\bcoamoxiclav\b", re.IGNORECASE), "co-amoxiclav", "Repaired medication ASR spelling"),
    (re.compile(r"\bpara\s+cetamol\b", re.IGNORECASE), "paracetamol", "Repaired medication ASR spelling"),
    (re.compile(r"\bazithro\s+mycin\b", re.IGNORECASE), "azithromycin", "Repaired medication ASR spelling"),
    (re.compile(r"\bartesu\s+nate\b", re.IGNORECASE), "artesunate", "Repaired medication ASR spelling"),
    (re.compile(r"\bpeni\s+cillin\b", re.IGNORECASE), "penicillin", "Repaired medication ASR spelling"),
    (re.compile(r"\btranex\s+amic\b", re.IGNORECASE), "tranexamic", "Repaired medication ASR spelling"),
    (re.compile(r"\bmagnesium\s+sulphate\b|\bmagnesium\s+sulfate\b", re.IGNORECASE), "magnesium sulphate", "Standardized formulary spelling"),
    (re.compile(r"\bliter\s*s?\s+per\s+minute\b|\blitre\s*s?\s+per\s+minute\b", re.IGNORECASE), "L/min", "Standardized oxygen flow unit"),
    (re.compile(r"\bmillimeters?\s+of\s+mercury\b|\bmillimetres?\s+of\s+mercury\b", re.IGNORECASE), "mmHg", "Standardized blood pressure unit"),
    (re.compile(r"\bmillimoles?\s+per\s+lit(?:er|re)\b", re.IGNORECASE), "mmol/L", "Standardized laboratory unit"),
]

# Build comprehensive formulary medication set from authoritative clinical_rules.py + essentials
def _build_medication_vocab() -> set[str]:
    meds: set[str] = {
        "paracetamol", "acetaminophen", "amoxicillin", "penicillin", "ampicillin",
        "co-amoxiclav", "augmentin", "ceftriaxone", "cefuroxime", "cefotaxime",
        "levofloxacin", "ciprofloxacin", "moxifloxacin", "azithromycin", "clarithromycin",
        "doxycycline", "metronidazole", "gentamicin", "vancomycin", "amikacin",
        "artesunate", "artemether", "lumefantrine", "quinine",
        "oxygen", "salbutamol", "ipratropium", "hydrocortisone", "prednisolone", "dexamethasone",
        "adrenaline", "epinephrine", "noradrenaline", "morphine", "tramadol", "pethidine",
        "aspirin", "clopidogrel", "ticagrelor", "heparin", "enoxaparin", "warfarin",
        "tranexamic", "oxytocin", "misoprostol", "magnesium", "labetalol", "nifedipine",
        "hydralazine", "amlodipine", "enalapril", "lisinopril", "losartan", "furosemide",
        "insulin", "metformin", "dextrose", "saline", "crystalloid", "ringer",
        "diazepam", "midazolam", "phenobarbital", "phenytoin", "ibuprofen", "diclofenac",
        "naproxen", "ketorolac", "omeprazole", "ondansetron",
    }
    for group in clinical_rules.ALLERGY_CROSS_REACTIONS.values():
        meds.update(x.lower() for x in group)
    for group in clinical_rules.CONTRAINDICATED_IN_PREGNANCY.values():
        meds.update(x.lower() for x in group)
    meds.update(x.lower() for x in clinical_rules.NEPHROTOXIC_DRUGS)
    return meds


MEDICATION_VOCAB = _build_medication_vocab()

_NEGATION_RE = re.compile(
    r"\b(no|not|denies|denied|without|never|negative|absent|nil|none|cannot|can't|haven't|hasn't|didn't|doesn't|don't|won't|ntabwo|nta|sinzi|aucun|aucune|sans)\b",
    re.IGNORECASE,
)

_NEGATION_PHRASE_RE = re.compile(
    r"\b(?:no|not|denies|denied|without|never|negative\s+for|absent)\s+[a-z0-9-]+(?:\s+[a-z0-9-]+){0,2}",
    re.IGNORECASE,
)

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?\b")

_DOSE_OR_VITAL_RE = re.compile(
    r"\b\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?\s*(?:mg/kg|mL/kg|ml/kg|mcg/kg|µg/kg|mg|mcg|µg|g|kg|mL|ml|L/min|L|mmHg|mmol/L|µmol/L|bpm|/min|%|°C|units?|IU)\b",
    re.IGNORECASE,
)

_QUESTION_STARTERS = (
    "what", "when", "where", "who", "why", "how", "do you", "did you", "have you",
    "has ", "are you", "is there", "can you", "could you", "would you", "will you",
    "any ", "does ", "were you", "witwa", "ufite", "quel", "quelle", "avez-vous", "est-ce",
)

_AMBIGUOUS_ASR_MARKERS = re.compile(
    r"\b(um+|uh+|er+|hmm+|\[inaudible\]|\[unclear\]|\?\?\?)\b",
    re.IGNORECASE,
)


def extract_negations(text: str) -> list[str]:
    return [m.group(0).lower() for m in _NEGATION_RE.finditer(text or "")]


def extract_numbers(text: str) -> list[str]:
    return [m.group(0) for m in _NUMBER_RE.finditer(text or "")]


def verify_semantic_safety(original: str, candidate: str) -> dict[str, Any]:
    """Verify that a candidate transcript preserves every negation and numeric measurement."""
    orig_negs = extract_negations(original)
    cand_negs = extract_negations(candidate)
    orig_nums = extract_numbers(original)
    cand_nums = extract_numbers(candidate)

    negations_preserved = len(cand_negs) == len(orig_negs) and orig_negs == cand_negs
    numbers_preserved = orig_nums == cand_nums

    orig_words = len(re.findall(r"\w+", original or ""))
    cand_words = len(re.findall(r"\w+", candidate or ""))
    bounded_expansion = cand_words <= max(orig_words + 3, int(round(orig_words * 1.15)) + 1)

    return {
        "negations_preserved": negations_preserved,
        "numbers_and_units_preserved": numbers_preserved,
        "bounded_expansion": bounded_expansion,
        "safe": bool(negations_preserved and numbers_preserved and bounded_expansion),
    }


def _collect_clinical_highlights(text: str) -> list[dict[str, Any]]:
    highlights: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(term: str, category: str, reason: str) -> None:
        key = (term.lower(), category)
        if key in seen:
            return
        seen.add(key)
        highlights.append({
            "term": term,
            "category": category,
            "reason": reason,
            "requires_confirmation": True,
        })

    # 1. Medications
    for m in re.finditer(r"\b[a-zA-Z][a-zA-Z-]{2,}\b", text):
        word = m.group(0)
        if word.lower() in MEDICATION_VOCAB:
            add(word, "medication", "Confirm exact drug name, spelling, and allergy safety.")

    # 2. Dosages, units & vitals
    for m in _DOSE_OR_VITAL_RE.finditer(text):
        add(m.group(0).strip(), "dosage_or_vital", "Verify exact numeric value and unit (never silently normalized).")

    # 3. Negations (critical for clinical safety: e.g. 'no chest pain', 'denies allergy')
    for m in _NEGATION_PHRASE_RE.finditer(text):
        add(m.group(0).strip(), "negation", "Confirm negation meaning is accurately preserved.")

    # 4. Hesitation / uncertain ASR markers
    for m in _AMBIGUOUS_ASR_MARKERS.finditer(text):
        add(m.group(0).strip(), "uncertain_asr", "Possible hesitation or unclear audio segment — review before approving.")

    return highlights


def correct_clinical_transcript(
    *,
    raw_transcript: str,
    language: str = "en",
    clinical_context: str = "patient_question",
    mode: str = "practice",
) -> dict[str, Any]:
    """Deterministically clean clinical ASR text while enforcing strict semantic safety invariants."""
    original = (raw_transcript or "").strip()
    if not original:
        raise ValueError("Transcript must not be empty.")

    working = re.sub(r"\s+", " ", original)
    material_changes: list[dict[str, Any]] = []

    # 1. Apply conservative clinical ASR spelling/acronym repairs
    for pattern, replacement, reason in _CLINICAL_ASR_REPAIRS:
        matches = list(pattern.finditer(working))
        if not matches:
            continue
        for match in matches:
            matched_text = match.group(0)
            if matched_text != replacement:
                material_changes.append({
                    "original": matched_text,
                    "corrected": replacement,
                    "reason": reason,
                    "clinical_significance": "terminology",
                })
        working = pattern.sub(replacement, working)

    # 2. Clean redundant spacing before punctuation & capitalize first letter
    working = re.sub(r"\s+([,.;:?!])", r"\1", working).strip()
    if working and working[0].islower():
        working = working[0].upper() + working[1:]

    # 3. Add gentle terminal punctuation when missing
    if working and working[-1] not in ".?!":
        low = working.lower()
        is_question_ctx = clinical_context in ("patient_question", "ask")
        starts_as_question = any(low.startswith(prefix) for prefix in _QUESTION_STARTERS)
        if is_question_ctx and starts_as_question:
            working = working + "?"
        elif clinical_context not in ("differential", "final_diagnosis"):
            working = working + "."

    # 4. Enforce hard semantic safety gate before returning candidate!
    safety = verify_semantic_safety(original, working)
    reverted_for_safety = False
    if not safety["safe"]:
        working = original
        material_changes = []
        reverted_for_safety = True
        safety = verify_semantic_safety(original, working)

    uncertain_terms = _collect_clinical_highlights(working)
    if reverted_for_safety:
        uncertain_terms.insert(
            0,
            {
                "term": "auto-correction reverted",
                "category": "safety_guard",
                "reason": "Automatic cleanup was reverted to preserve exact negations or numeric values. Edit manually if needed.",
                "requires_confirmation": True,
            },
        )

    return {
        "original_transcript": original,
        "corrected_transcript": working,
        "language": (language or "en").strip().lower(),
        "clinical_context": clinical_context,
        "mode": mode,
        "material_changes": material_changes,
        "uncertain_terms": uncertain_terms,
        "safety_checks": {
            "negations_preserved": safety["negations_preserved"],
            "numbers_and_units_preserved": safety["numbers_and_units_preserved"],
            "medication_terms_flagged": any(u["category"] == "medication" for u in uncertain_terms),
            "no_clinical_advice_generated": True,
            "exam_safe": True,
            "reverted_for_safety": reverted_for_safety,
        },
        "approval_required": True,
    }
