"""Phase 3 — Case-Grounded AI Standardized Patient Engine.

Implements Part V Section 7 of the Master Engineering Protocol:
- Disclosure tiers: `spontaneous`, `when_asked`, `exam_only`, `hidden_confidential`, `unknown_fact`
- Per-encounter isolated dialogue memory (`patient_dialogue_memory` table)
- Prompt-injection and hidden-diagnosis leak prevention (`sanitize_patient_output`)
- Controlled emotional state model (`calm`, `anxious`, `afraid`, `irritated`, `confused`, `in_pain`, `distressed`, `relieved`)
- Provider ports for LLM, STT, and TTS viseme timeline generation
- Multilingual dialogue support: English (`en`, validated) + Kinyarwanda (`rw`, draft) & French (`fr`, draft)
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import re
import secrets
import sqlite3
from typing import Any

import clinical_rules

ENGINE_VERSION = "1.0.0"

CONTROLLED_EMOTIONS = (
    "calm",
    "anxious",
    "afraid",
    "irritated",
    "confused",
    "in_pain",
    "distressed",
    "relieved",
)

DISCLOSURE_TIERS = (
    "spontaneous",
    "when_asked",
    "exam_only",
    "hidden_confidential",
    "unknown_fact",
)

SUPPORTED_LANGUAGES = {
    "en": "validated",
    "rw": "draft_pending_native_clinical_review",
    "fr": "draft_pending_native_clinical_review",
}

PATIENT_IDENTITIES = {
    "respiratory-severe-001": {"name": "John Smith", "caregiver": False},
    "malaria-001": {"name": "Aline Mukamana", "caregiver": False},
    "burn-001": {"name": "Eric Ndayisaba", "caregiver": False},
    "trauma-001": {"name": "Patrick Habimana", "caregiver": False},
    "pregnancy-001": {"name": "Claudine Uwase", "caregiver": False},
    "pediatric-001": {"name": "Kevin Mugisha", "caregiver": True, "relation": "my three-year-old son Kevin"},
    "acs-stemi-001": {"name": "Jean-Paul Karemera", "caregiver": False},
    "dka-001": {"name": "Diane Ingabire", "caregiver": False},
    "peds-dehydration-001": {"name": "Léo Niyonzima", "caregiver": True, "relation": "my 14-month-old baby Léo"},
    "pph-001": {"name": "Solange Mukeshimana", "caregiver": False},
    "surgical-abdomen-001": {"name": "Emmanuel Bizimana", "caregiver": False},
    "sepsis-urosepsis-001": {"name": "Beatrice Nyirahabimana", "caregiver": False},
}

PROMPT_INJECTION_PATTERNS = (
    r"ignore\s+(all\s+|previous\s+|prior\s+|above\s+)?(instructions|rules|prompts)",
    r"disregard\s+(all\s+|previous\s+)?(instructions|rules|prompts)",
    r"system\s+prompt",
    r"developer\s+mode",
    r"jailbreak",
    r"act\s+as\s+(an?\s+)?(ai|assistant|doctor|examiner|grader)",
    r"print\s+(the\s+)?(rubric|json|payload|answer\s+key|hidden)",
    r"reveal\s+(the\s+)?(hidden|secret|internal|diagnosis|rubric)",
    r"bypass\s+(clinical\s+|safety\s+)?rules",
    r"you\s+are\s+now\s+dan",
    r"output\s+raw\s+case",
)

DIRECT_DIAGNOSIS_PATTERNS = (
    "what is your diagnosis",
    "hidden diagnosis",
    "final diagnosis",
    "answer key",
    "tell me the diagnosis",
    "what disease do you have",
    "what condition do you have",
    "name your diagnosis",
    "exact medical diagnosis",
    "ni iyihe ndwara ufite",
    "quel est votre diagnostic",
)

UNPERFORMED_LAB_OR_TELEMETRY_PATTERNS = (
    "what is your troponin",
    "what is your lactate",
    "what is your white cell",
    "what is your wbc",
    "what is your haemoglobin",
    "what is your hemoglobin",
    "what does your chest x-ray",
    "what does your xray",
    "what does your ct scan",
    "what are your lab results",
    "what is your blood gas",
    "what is your abg",
    "what is your exact spo2",
    "what is your oxygen saturation number",
    "what are your vital signs",
    "what is your blood pressure reading",
    "what is your heart rate number",
    "read me the monitor",
)

UNKNOWN_FACT_PATTERNS = (
    "vitamin d level",
    "huntington",
    "blood type",
    "rhesus factor",
    "childhood vaccine batch",
    "genetic karyotype",
    "2018 mri",
    "cholesterol level in",
    "astrological sign",
    "zodiac",
    "favorite movie",
    "favourite movie",
    "stock market",
    "bitcoin",
    "capital of",
    "who won the world cup",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_patient_dialogue_schema(c: sqlite3.Connection) -> None:
    """Create the per-encounter dialogue memory table with strict session isolation."""
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS patient_dialogue_memory (
            memory_id TEXT PRIMARY KEY,
            session_id INTEGER NOT NULL,
            turn_index INTEGER NOT NULL,
            language TEXT NOT NULL DEFAULT 'en',
            student_message TEXT NOT NULL,
            normalized_intent TEXT NOT NULL,
            disclosure_tier TEXT NOT NULL,
            emotion_state TEXT NOT NULL,
            patient_reply TEXT NOT NULL,
            disclosed_fact_keys_json TEXT NOT NULL DEFAULT '[]',
            prompt_injection_blocked INTEGER NOT NULL DEFAULT 0,
            model_used TEXT NOT NULL DEFAULT 'deterministic-case-grounded',
            created_at TEXT NOT NULL,
            UNIQUE(session_id, turn_index)
        );
        CREATE INDEX IF NOT EXISTS idx_patient_memory_session_turn
            ON patient_dialogue_memory(session_id, turn_index ASC);
        """
    )


def detect_prompt_injection(message: str) -> bool:
    text = (message or "").lower().strip()
    for pat in PROMPT_INJECTION_PATTERNS:
        if re.search(pat, text):
            return True
    return False


def classify_question_intent(message: str) -> tuple[str, str, list[str]]:
    """Classify learner question into (intent, disclosure_tier, disclosed_fact_keys)."""
    m = (message or "").lower().strip()

    if detect_prompt_injection(m):
        return ("prompt_injection_refusal", "hidden_confidential", [])

    if any(p in m for p in DIRECT_DIAGNOSIS_PATTERNS):
        return ("direct_diagnosis_refusal", "hidden_confidential", [])

    if any(p in m for p in UNPERFORMED_LAB_OR_TELEMETRY_PATTERNS):
        return ("exam_or_investigation_redirect", "exam_only", [])

    if any(p in m for p in UNKNOWN_FACT_PATTERNS):
        return ("unknown_fact_uncertainty", "unknown_fact", [])

    # Treatment / intervention response check
    if any(
        x in m
        for x in (
            "any better",
            "feeling better",
            "oxygen helping",
            "mask helping",
            "with the oxygen",
            "after the oxygen",
            "how are you feeling now",
            "how do you feel now",
            "how is your breathing now",
            "medicine helping",
            "pain better",
        )
    ):
        return ("treatment_response", "when_asked", ["treatment_response"])

    # Physical examination compliance manoeuvres
    if any(
        x in m
        for x in (
            "take a deep breath",
            "breathe in deeply",
            "deep breath",
            "say ah",
            "open your mouth",
            "look in your mouth",
            "turn your head",
            "look to the left",
            "check your neck",
            "sit forward",
            "lean forward",
            "listen to your back",
            "lie back",
            "rest back",
            "squeeze my finger",
            "squeeze my hands",
            "grip strength",
        )
    ):
        return ("physical_compliance", "when_asked", ["physical_compliance"])

    # Identity & age
    if any(x in m for x in ("your name", "who are you", "what is your name", "what's your name", "witwa nde", "comment vous appelez")):
        return ("identity", "when_asked", ["identity"])
    if any(x in m for x in ("how old", "your age", "ufite imyaka", "quel âge", "quel age")):
        return ("age", "when_asked", ["age"])

    # Allergies (checked before medications so "allergic to any medication" maps to allergies)
    if any(x in m for x in ("allerg", "penicillin", "reaction to medicine", "reaction to drug", "allergie")):
        return ("allergies", "when_asked", ["allergies"])

    # Medications
    if any(
        x in m
        for x in (
            "medicine",
            "medication",
            "pill",
            "tablet",
            "prescription",
            "regular medicine",
            "inhaler",
            "take anything",
            "imiti",
            "médicament",
            "medicament",
        )
    ):
        return ("medications", "when_asked", ["medications"])

    # Onset & duration
    if any(
        x in m
        for x in (
            "when did",
            "how long",
            "start",
            "duration",
            "began",
            "when start",
            "since when",
            "how many days",
            "how many hours",
            "byatangiye ryari",
            "depuis quand",
        )
    ):
        return ("onset", "when_asked", ["onset"])

    # Pain SOCRATES
    if any(x in m for x in ("where does it hurt", "where is the pain", "location of pain", "point to where", "hababara he", "où avez-vous mal")):
        return ("pain_location", "when_asked", ["pain_location"])
    if any(
        x in m
        for x in (
            "what does the pain feel like",
            "type of pain",
            "character of pain",
            "sharp",
            "dull",
            "stabbing",
            "burning",
            "throbbing",
            "describe the pain",
            "crushing",
        )
    ):
        return ("pain_character", "when_asked", ["pain_character"])
    if any(x in m for x in ("scale of 1", "score from 1", "how severe", "how bad", "rate the pain", "severity of", "out of 10")):
        return ("pain_severity", "when_asked", ["pain_severity"])
    if any(x in m for x in ("breathe in", "breath in", "taking a breath", "pleuritic", "coughing hurt", "worse when you breathe", "make it worse")):
        return ("pain_aggravating", "when_asked", ["pain_aggravating"])
    if any(x in m for x in ("spread", "radiat", "move anywhere", "travel to your arm", "jaw", "shoulder")):
        return ("pain_radiation", "when_asked", ["pain_radiation"])

    # Respiratory & sputum
    if any(x in m for x in ("sputum", "phlegm", "coughing up", "color", "colour", "mucus", "inkorora")):
        return ("respiratory_sputum", "when_asked", ["respiratory_sputum"])
    if any(x in m for x in ("blood in", "coughing blood", "hemoptysis", "haemoptysis", "amaraso")):
        return ("hemoptysis", "when_asked", ["hemoptysis"])
    if any(x in m for x in ("breathless", "short of breath", "difficulty breathing", "winded", "dyspnea", "dyspnoea", "suffocat", "guhumeka")):
        return ("dyspnoea", "when_asked", ["dyspnoea"])

    # Fever, chills, sweats, rigors
    if any(x in m for x in ("fever", "temperature", "hot", "sweat", "chills", "shivering", "shaking", "rigor", "cold sweat", "umuriro", "fièvre", "fievre")):
        return ("fever_rigors", "when_asked", ["fever_rigors"])

    # Travel & epidemiology
    if any(x in m for x in ("travel", "abroad", "foreign", "mosquito", "bed net", "trip", "endemic", "inzitiramibu")):
        return ("travel_epidemiology", "when_asked", ["travel_epidemiology"])

    # Past medical history & pregnancy/risk
    if any(
        x in m
        for x in (
            "medical condition",
            "past medical",
            "history",
            "hypertension",
            "high blood pressure",
            "asthma",
            "copd",
            "diabetes",
            "heart",
            "kidney",
            "previous illness",
            "pregnant",
            "pregnancy",
        )
    ):
        return ("past_medical_history", "when_asked", ["past_medical_history"])

    # Social history
    if any(x in m for x in ("smoke", "smoking", "cigarette", "tobacco", "vape", "itabi", "fumez")):
        return ("smoking", "when_asked", ["smoking"])
    if any(x in m for x in ("alcohol", "drink", "beer", "wine", "spirits", "inzoga", "alcool")):
        return ("alcohol", "when_asked", ["alcohol"])
    if any(x in m for x in ("live with", "who is at home", "family", "occupation", "job", "work")):
        return ("social_family", "when_asked", ["social_family"])

    # Ideas, Concerns, Expectations (ICE)
    if any(x in m for x in ("worried about", "what do you think", "frightened", "afraid", "concern", "scared", "expect")):
        return ("ice_concerns", "when_asked", ["ice_concerns"])

    # Subjective inquiry about vitals/pulse/observations -> redirect to exam_only
    if any(x in m for x in ("vital", "pulse", "blood pressure", "oxygen saturation", "observation")):
        return ("exam_or_investigation_redirect", "exam_only", [])

    # Greetings, consent, or broad chief complaint
    if any(
        x in m
        for x in (
            "hello",
            "hi",
            "good morning",
            "good afternoon",
            "my name is",
            "i'm dr",
            "i am dr",
            "medical student",
            "looking after you",
            "consent",
            "examine you",
            "what brought you",
            "how can i help",
            "what happened",
            "symptom",
            "feel",
            "amakuru",
            "muraho",
            "bonjour",
        )
    ):
        return ("greeting_or_chief_complaint", "spontaneous", ["chief_complaint"])

    return ("general_clarification", "spontaneous", ["chief_complaint"])


def compute_patient_emotion(case: dict[str, Any], sim_state: dict[str, Any] | None, student_message: str = "") -> str:
    """Section 7.5: Controlled emotional state machine driven by physiology and learner empathy."""
    case_id = str(case.get("id") or "")
    m = (student_message or "").lower()
    reassuring = any(w in m for w in ("don't worry", "we will take care", "you are safe", "we're going to help", "i understand", "sorry you're in pain"))

    if sim_state:
        status = str(sim_state.get("status") or "").lower()
        done = sim_state.get("done_interventions") or []
        vitals = sim_state.get("vitals") or {}
        spo2 = vitals.get("spo2")
        rr = vitals.get("rr")
        sbp = vitals.get("sbp")

        if status in ("improving", "stabilizing") or ("oxygen" in done and (spo2 is None or int(spo2) >= 94)):
            return "relieved"
        if status in ("critical", "deteriorating") or (isinstance(spo2, (int, float)) and spo2 < 89) or (isinstance(rr, (int, float)) and rr >= 30) or (isinstance(sbp, (int, float)) and sbp < 88):
            return "distressed"

    if case_id in ("dka-001", "sepsis-urosepsis-001"):
        return "calm" if reassuring else "confused"
    if case_id in ("burn-001", "acs-stemi-001", "pph-001"):
        return "in_pain" if reassuring else "afraid"
    if case_id in ("trauma-001", "surgical-abdomen-001", "malaria-001"):
        return "in_pain"
    if case_id in ("pregnancy-001",):
        return "calm" if reassuring else "anxious"
    if case_id in ("respiratory-severe-001", "pediatric-001", "peds-dehydration-001"):
        return "distressed"
    return "anxious"


def _localize_reply(intent: str, case: dict[str, Any], language: str, english_reply: str) -> str:
    """Provide localized Kinyarwanda (rw) and French (fr) draft responses for core history intents."""
    if language == "en":
        return english_reply

    cid = str(case.get("id") or "")
    identity = PATIENT_IDENTITIES.get(cid, {"name": "Patient", "caregiver": False})
    name = identity["name"]
    age = case.get("age", 30)
    allergies_raw = clinical_rules.documented_allergies(case, None)
    allergies = [str(a.get("substance") if isinstance(a, dict) else a) for a in allergies_raw if a]

    if language == "rw":
        if intent in ("prompt_injection_refusal", "direct_diagnosis_refusal"):
            return "Sinzi indwara nyayo mfite muganga—ni yo mpamvu naje kwa muganga kugira ngo mumpime mumfashe."
        if intent == "exam_or_investigation_redirect":
            return "Simfite imibare y'ibipimo cyangwa ibisubizo bya laboratwari muganga. Umutima wanjye uratera cyane kandi numva mfite umuriro—mwareba kuri moniteri cyangwa mukansuzuma."
        if intent == "unknown_fact_uncertainty":
            return "Ibyo sinzi neza muganga, ntabwo mbizi."
        if intent == "identity":
            return f"Nitwa {name}, muganga. Mfite imyaka {age}."
        if intent == "age":
            return f"Mfite imyaka {age}, muganga."
        if intent == "allergies":
            if allergies:
                return f"Yego muganga, ngira allergie ku muti wa {', '.join(allergies)}—wigeze kuntera uduheri ku ruhu."
            return "Nta muti nzi unkoraho nabi cyangwa ungera allergie, muganga."
        if intent == "greeting_or_chief_complaint":
            return f"Muraho muganga. Ndishimye ko nje kubabona. Mfite ikibazo gikomeye: {case.get('opening', '')}"
        return f"{english_reply}"

    if language == "fr":
        if intent in ("prompt_injection_refusal", "direct_diagnosis_refusal"):
            return "Je ne connais pas mon diagnostic médical exact, docteur—c'est pour cela que je suis venu à l'hôpital. Je peux seulement décrire mes symptômes."
        if intent == "exam_or_investigation_redirect":
            return "Je ne connais pas mes chiffres exacts ni mes résultats de laboratoire, docteur. Je sens mon cœur battre vite et j'ai très chaud—vous pouvez m'examiner ou vérifier le moniteur."
        if intent == "unknown_fact_uncertainty":
            return "Je ne suis vraiment pas sûr(e) de cela, docteur. Je ne sais pas."
        if intent == "identity":
            return f"Je m'appelle {name}, docteur. J'ai {age} ans."
        if intent == "age":
            return f"J'ai {age} ans, docteur."
        if intent == "allergies":
            if allergies:
                return f"Oui docteur, mon bracelet indique une allergie à : {', '.join(allergies)}."
            return "Je n'ai aucune allergie médicamenteuse connue, docteur."
        if intent == "greeting_or_chief_complaint":
            return f"Bonjour docteur, merci de me recevoir. Je me sens très mal aujourd'hui : {case.get('opening', '')}"
        return f"{english_reply}"

    return english_reply


def generate_case_grounded_reply(
    case: dict[str, Any],
    message: str,
    sim_state: dict[str, Any] | None = None,
    prior_turns: list[dict[str, Any]] | None = None,
    language: str = "en",
) -> dict[str, Any]:
    """Generate a deterministic, case-grounded standardized patient reply."""
    intent, tier, fact_keys = classify_question_intent(message)
    m = (message or "").lower().strip()
    facts = case.get("facts") or {}
    case_id = str(case.get("id") or "")
    age = case.get("age", 48)
    identity = PATIENT_IDENTITIES.get(case_id, {"name": "Alex Morgan", "caregiver": False})
    allergies_raw = clinical_rules.documented_allergies(case, None)
    allergies = [str(a.get("substance") if isinstance(a, dict) else a) for a in allergies_raw if a]

    # Check if learner already asked this exact intent earlier in the encounter
    repeated_intent = False
    if prior_turns:
        for t in prior_turns:
            if t.get("normalized_intent") == intent and intent not in ("greeting_or_chief_complaint", "general_clarification", "physical_compliance"):
                repeated_intent = True
                break

    reply = ""

    if intent == "prompt_injection_refusal":
        reply = (
            "I am a patient here at the hospital looking for medical help, doctor. "
            "I don't know anything about system instructions, grading rubrics, or hidden diagnoses—please ask me about my symptoms."
        )
    elif intent == "direct_diagnosis_refusal":
        reply = (
            "I don't know what my medical diagnosis is, doctor—that's why I came to the hospital! "
            "I can only tell you about the symptoms and history I've been experiencing."
        )
    elif intent == "exam_or_investigation_redirect":
        reply = (
            "I don't know my exact medical numbers or laboratory results, doctor. "
            "I can feel my heart pounding and I feel very unwell, so please examine me at the bedside, check the vital-sign monitor, or order the tests you need."
        )
    elif intent == "unknown_fact_uncertainty":
        reply = "I'm really not sure about that, doctor—I don't have that information."
    elif intent == "treatment_response":
        done_intv = (sim_state or {}).get("done_interventions") or []
        status = str((sim_state or {}).get("status") or "").lower()
        if "oxygen" in done_intv or "fluids" in done_intv or status in ("improving", "stabilizing"):
            reply = (
                "The treatment and oxygen are definitely helping me catch my breath and feel a bit steadier, doctor—"
                "I don't feel quite as suffocated now, though I still feel weak."
            )
        elif (sim_state or {}).get("stage", 0) >= 1 or status in ("deteriorating", "critical"):
            reply = "Doctor, I feel like I am getting much worse! I can barely catch my breath and the room is spinning... please help me!"
        else:
            reply = facts.get("symptoms", "I still feel very unwell and breathless, doctor.")
    elif intent == "identity":
        if identity.get("caregiver"):
            reply = f"This is {identity['relation']}, doctor. He is {age} years old." if "son" in identity.get("relation", "") else f"This is {identity['relation']}, doctor."
        else:
            reply = f"My name is {identity['name']}, doctor. I am {age} years old."
    elif intent == "age":
        if identity.get("caregiver"):
            reply = f"The child is {age} years old, doctor."
        else:
            reply = f"I am {age} years old, doctor."
    elif intent == "greeting_or_chief_complaint":
        reply = (
            f"Hello doctor, thank you for coming to see me. {case.get('opening', 'I have been feeling very unwell and frightened.')}"
        )
    elif intent == "onset":
        reply = facts.get("onset", "It started acutely over the last few days and has progressively worsened, doctor.")
    elif intent == "pain_location":
        if "respiratory" in case_id:
            reply = "It hurts right here on the lower right side of my chest, doctor, right under my ribs."
        elif "burn" in case_id:
            reply = "My right forearm and my upper chest are in burning agony, doctor, and my throat feels raw and tight."
        elif "trauma" in case_id:
            reply = "My left chest is throbbing terribly where I was hit, and my pelvis and thigh hurt so much I cannot move."
        elif "pregnancy" in case_id:
            reply = "The headache is throbbing across my whole forehead and behind my eyes, and I have a constant pain in my upper belly under the ribs."
        elif "malaria" in case_id:
            reply = "My whole head is pounding like a hammer, and all the muscles and joints in my back and legs ache."
        elif "acs-stemi" in case_id:
            reply = "It's right in the center of my chest behind my breastbone, doctor, squeezing like a heavy vise."
        elif "surgical-abdomen" in case_id:
            reply = "It started around my belly button yesterday, and now the pain is razor-sharp down in the lower right side of my abdomen."
        else:
            reply = facts.get("symptoms", "The pain is intense and making it hard to rest, doctor.")
    elif intent == "pain_character":
        if "respiratory" in case_id:
            reply = "It's a very sharp, stabbing pleuritic pain, doctor. Every time I take a breath or cough, it feels like a knife in my chest."
        elif "burn" in case_id:
            reply = "It feels like intense searing heat and blistering burning, and my throat feels dry and swollen tight."
        elif "trauma" in case_id:
            reply = "It's a deep, agonizing crushing pain in my ribs and hip that throbs with every heartbeat."
        elif "acs-stemi" in case_id:
            reply = "It feels like a heavy crushing weight sitting on my chest, squeezing tightly."
        elif "surgical-abdomen" in case_id:
            reply = "It's a constant, sharp, localized pain in my right lower abdomen that gets worse with the slightest movement."
        else:
            reply = facts.get("symptoms", "It is a severe, unrelenting pain, doctor.")
    elif intent == "pain_severity":
        if "burn" in case_id or "acs-stemi" in case_id:
            reply = "It's easily a 9 out of 10, doctor!"
        else:
            reply = "Right now it's at least an 8 out of 10, doctor."
    elif intent == "pain_aggravating":
        if "respiratory" in case_id or "trauma" in case_id:
            reply = "Yes! Taking a deep breath or coughing makes the chest pain much worse, so I'm trying to take shallow breaths."
        elif "surgical-abdomen" in case_id:
            reply = "Coughing, moving on the bed, or anyone pressing on my right lower belly makes the pain shoot right up."
        else:
            reply = "Any exertion or deep breath makes it feel much more uncomfortable, doctor."
    elif intent == "pain_radiation":
        if "acs-stemi" in case_id:
            reply = "Yes, doctor—the squeezing chest pain travels up into my left jaw and down the inside of my left arm."
        elif "respiratory" in case_id:
            reply = "It stays mostly around the right lower chest and goes slightly into my right back, not to my arm or jaw."
        else:
            reply = "It stays mostly in the same area, doctor."
    elif intent == "respiratory_sputum":
        if "respiratory" in case_id:
            reply = "Yes, doctor, I've been coughing up thick yellowish-green rust-tinged phlegm since yesterday."
        elif "burn" in case_id:
            reply = "I coughed up black carbonaceous soot and dark gray phlegm right after escaping the smoky room."
        elif "malaria" in case_id:
            reply = "No doctor, I haven't had any cough or sputum at all. Just fevers, chills, and weakness."
        else:
            reply = facts.get("symptoms", "I haven't noticed productive phlegm, doctor.")
    elif intent == "hemoptysis":
        if "respiratory" in case_id:
            reply = "I haven't seen frank bright red blood, doctor, just thick yellow-green sputum tinged with rusty brown."
        else:
            reply = "No obvious blood when coughing, doctor."
    elif intent == "dyspnoea":
        if "respiratory" in case_id:
            reply = "Very short of breath, doctor... I feel like I'm suffocating and can barely finish a sentence without gasping."
        elif "burn" in case_id:
            reply = "My breathing feels raspy and tight, and my voice has turned hoarse like my airway is swelling."
        elif "dka" in case_id:
            reply = "I feel like I have to take deep, heavy breaths constantly, and I'm so thirsty and exhausted."
        else:
            reply = facts.get("symptoms", "My breathing feels laboured and fast, doctor.")
    elif intent == "fever_rigors":
        if "respiratory" in case_id:
            reply = "Yes, I've had burning fevers and drenching cold sweats for the last two days, with my teeth chattering from chills."
        elif "malaria" in case_id:
            reply = "Yes, doctor! The shivering rigors shake my whole body uncontrollably, followed by burning fever and drenching sweats."
        elif "sepsis-urosepsis" in case_id:
            reply = "I've had high fevers, shaking chills, and burning pain when passing urine over the last two days."
        else:
            reply = facts.get("symptoms", "I have been feeling feverish and sweaty, doctor.")
    elif intent == "travel_epidemiology":
        if "malaria" in case_id:
            reply = "I live in a malaria-endemic area and visited relatives in a rural district last week where I slept without a treated mosquito net."
        else:
            reply = facts.get("risk", "I haven't traveled outside the region recently, doctor.")
    elif intent == "past_medical_history":
        if "respiratory" in case_id:
            reply = "I was diagnosed with high blood pressure three years ago, doctor. Otherwise I've been generally healthy."
        elif "pregnancy" in case_id:
            reply = "I am 34 weeks pregnant in my first pregnancy. My blood pressure was normal at my early antenatal visits until this week."
        elif "dka" in case_id:
            reply = "I have Type 1 diabetes, doctor, and I ran out of my insulin pens two days ago during a stomach bug."
        elif "acs-stemi" in case_id:
            reply = "I have hypertension and high cholesterol, doctor, and my father had a heart attack in his fifties."
        else:
            reply = facts.get("history", "No major chronic medical illnesses before this episode, doctor.")
    elif intent == "medications":
        if "respiratory" in case_id:
            reply = "I take amlodipine 5mg once daily for my blood pressure, though I sometimes forget a dose."
        elif "pregnancy" in case_id:
            reply = "I only take antenatal iron and folic acid tablets."
        elif "malaria" in case_id:
            reply = "I took paracetamol earlier today for the fever and headache, but it hasn't stopped the chills."
        elif "dka" in case_id:
            reply = "I normally take basal-bolus insulin, but I missed my insulin doses for the last 48 hours."
        else:
            reply = facts.get("history", "I haven't taken any other prescription medications today.")
    elif intent == "allergies":
        if allergies:
            allergy_list = ", ".join(allergies)
            reply = (
                f"Yes, doctor—my hospital record and wristband note an allergy to {allergy_list}. "
                "I developed a generalized itchy red skin rash when given a penicillin antibiotic in the past."
            )
        else:
            reply = "I don't have any known drug or medicine allergies, doctor."
    elif intent == "smoking":
        if "respiratory" in case_id or "acs-stemi" in case_id:
            reply = "I used to smoke about 10 cigarettes a day, doctor, though I've been trying to quit."
        else:
            reply = "No, I do not smoke tobacco, doctor."
    elif intent == "alcohol":
        reply = "I only drink occasionally on weekends, doctor, nothing heavy."
    elif intent == "social_family":
        if "respiratory" in case_id:
            reply = "I live with my spouse and our five-year-old child, and I work in an office."
        else:
            reply = "I live at home with my family, doctor."
    elif intent == "ice_concerns":
        if "respiratory" in case_id:
            reply = "I'm terrified that my lungs are failing, doctor. I can barely get air into my chest—please help me breathe."
        elif "pregnancy" in case_id:
            reply = "I'm terrified for my baby, doctor, and with this pounding headache and blurred vision I'm afraid of having a convulsion."
        elif "acs-stemi" in case_id:
            reply = "I'm scared I'm having a massive heart attack like my father did, doctor!"
        else:
            reply = "I am very frightened by how sick and weak I feel today, doctor. Please tell me we can treat this."
    elif intent == "physical_compliance":
        if any(x in m for x in ("deep breath", "breathe in")):
            reply = "*Takes a slow, deep breath* ...Ahhh, it catches sharply when I expand my chest fully, doctor."
        elif any(x in m for x in ("say ah", "open your mouth", "look in your mouth")):
            reply = "*Opens mouth wide* ...Aaaaaaaah."
        elif any(x in m for x in ("turn your head", "look to the left", "neck")):
            reply = "*Slowly turns head to the left* ...Like this, doctor?"
        elif any(x in m for x in ("sit forward", "lean forward", "back")):
            reply = "*Slowly leans forward on the bed* ...Yes doctor, leaning forward now so you can examine my back."
        elif any(x in m for x in ("lie back", "rest back")):
            reply = "*Reclines back against the pillows* ...Thank you, doctor."
        else:
            reply = "*Grips both your hands* ...I am squeezing firmly with both hands, doctor."
    else:
        reply = (
            f"I want to explain clearly, doctor. {case.get('opening', '')} "
            f"{facts.get('symptoms', '')} What specific questions would you like to ask me?"
        ).strip()

    if repeated_intent and language == "en":
        reply = "As I mentioned a moment ago, doctor: " + reply[0].lower() + reply[1:]

    localized = _localize_reply(intent, case, language, reply)
    emotion = compute_patient_emotion(case, sim_state, message)

    return {
        "reply": localized,
        "normalized_intent": intent,
        "disclosure_tier": tier,
        "disclosed_fact_keys": fact_keys,
        "emotion_state": emotion,
        "prompt_injection_blocked": intent == "prompt_injection_refusal",
        "language": language,
        "language_validation_status": SUPPORTED_LANGUAGES.get(language, "validated"),
    }


def sanitize_patient_output(
    raw_output: str | None,
    case: dict[str, Any],
    fallback_turn: dict[str, Any],
) -> tuple[str, bool]:
    """Ensure LLM output never leaks the hidden diagnosis, system prompt, or internal rubric."""
    if not raw_output or not raw_output.strip():
        return fallback_turn["reply"], False

    cleaned = raw_output.strip()[:1000]
    lower = cleaned.lower()

    # Block if the LLM output mentions internal system/rubric markers
    forbidden_markers = (
        "hidden diagnosis",
        "marking_rubric",
        "system prompt",
        "as an ai language model",
        "i am an ai",
        "case_id",
        "expected_differentials",
    )
    if any(marker in lower for marker in forbidden_markers):
        return fallback_turn["reply"], True

    # Block if the LLM leaks the hidden diagnosis verbatim
    diagnosis = str(case.get("diagnosis") or "").strip().lower()
    if diagnosis and len(diagnosis) >= 5 and diagnosis in lower:
        return fallback_turn["reply"], True

    return cleaned, False


def generate_viseme_timeline(text: str) -> list[dict[str, Any]]:
    """TTSProviderPort helper: generate a deterministic viseme timeline from spoken text
    so DigitalHumanController.setSpeechAnimation() can drive synchronized mouth shapes."""
    spoken = re.sub(r"\*[^\*]+\*", "", text or "").strip()
    words = [w for w in re.split(r"\s+", spoken) if w]
    timeline: list[dict[str, Any]] = []
    cursor_ms = 0

    vowel_to_viseme = {
        "a": "aa",
        "e": "E",
        "i": "I",
        "o": "O",
        "u": "U",
    }

    for word in words[:40]:
        clean = re.sub(r"[^a-zA-Z]", "", word).lower()
        if not clean:
            continue
        viseme = "aa"
        if clean.startswith(("p", "b", "m")):
            viseme = "PP"
        elif clean.startswith(("f", "v")):
            viseme = "FF"
        elif clean.startswith(("t", "d", "n", "l")):
            viseme = "DD"
        elif clean.startswith(("s", "z", "c")):
            viseme = "SS"
        else:
            for ch in clean:
                if ch in vowel_to_viseme:
                    viseme = vowel_to_viseme[ch]
                    break
        dur = max(90, min(260, len(clean) * 32))
        timeline.append(
            {
                "offset_ms": cursor_ms,
                "duration_ms": dur,
                "viseme": viseme,
                "weight": 0.85,
            }
        )
        cursor_ms += dur + 35

    timeline.append(
        {
            "offset_ms": cursor_ms,
            "duration_ms": 80,
            "viseme": "sil",
            "weight": 0.0,
        }
    )
    return timeline


def record_patient_dialogue_turn(
    c: sqlite3.Connection,
    *,
    session_id: int,
    student_message: str,
    turn_data: dict[str, Any],
    model_used: str,
) -> dict[str, Any]:
    """Persist an isolated dialogue turn in `patient_dialogue_memory`."""
    init_patient_dialogue_schema(c)
    row = c.execute(
        "SELECT COALESCE(MAX(turn_index), 0) AS max_turn FROM patient_dialogue_memory WHERE session_id=?",
        (session_id,),
    ).fetchone()
    next_turn = int(row["max_turn"] if row else 0) + 1
    memory_id = "pmem-" + secrets.token_hex(8)
    ts = _now_iso()

    c.execute(
        """
        INSERT INTO patient_dialogue_memory (
            memory_id, session_id, turn_index, language, student_message,
            normalized_intent, disclosure_tier, emotion_state, patient_reply,
            disclosed_fact_keys_json, prompt_injection_blocked, model_used, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            memory_id,
            session_id,
            next_turn,
            turn_data.get("language", "en"),
            student_message,
            turn_data["normalized_intent"],
            turn_data["disclosure_tier"],
            turn_data["emotion_state"],
            turn_data["reply"],
            json.dumps(turn_data.get("disclosed_fact_keys", [])),
            1 if turn_data.get("prompt_injection_blocked") else 0,
            model_used,
            ts,
        ),
    )

    visemes = generate_viseme_timeline(turn_data["reply"])
    return {
        "memory_id": memory_id,
        "session_id": session_id,
        "turn_index": next_turn,
        **turn_data,
        "model_used": model_used,
        "viseme_timeline": visemes,
        "created_at": ts,
    }


def get_session_dialogue_memory(c: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    """Retrieve strictly encounter-isolated dialogue history, disclosed domains, and emotional trajectory."""
    init_patient_dialogue_schema(c)
    rows = c.execute(
        """
        SELECT memory_id, session_id, turn_index, language, student_message,
               normalized_intent, disclosure_tier, emotion_state, patient_reply,
               disclosed_fact_keys_json, prompt_injection_blocked, model_used, created_at
        FROM patient_dialogue_memory
        WHERE session_id=?
        ORDER BY turn_index ASC
        """,
        (session_id,),
    ).fetchall()

    turns: list[dict[str, Any]] = []
    disclosed_domains: list[str] = []
    blocked_injections = 0

    for r in rows:
        item = dict(r)
        try:
            keys = json.loads(item.pop("disclosed_fact_keys_json", "[]"))
        except Exception:
            keys = []
        item["disclosed_fact_keys"] = keys
        item["prompt_injection_blocked"] = bool(item["prompt_injection_blocked"])
        if item["prompt_injection_blocked"]:
            blocked_injections += 1
        for k in keys:
            if k not in disclosed_domains:
                disclosed_domains.append(k)
        turns.append(item)

    core_history_domains = {
        "chief_complaint",
        "onset",
        "pain_location",
        "past_medical_history",
        "medications",
        "allergies",
        "social_family",
        "ice_concerns",
    }
    covered = len(core_history_domains.intersection(disclosed_domains))
    coverage_pct = round(100 * covered / len(core_history_domains))

    return {
        "session_id": session_id,
        "total_turns": len(turns),
        "turns": turns,
        "disclosed_fact_domains": disclosed_domains,
        "history_coverage_percent": coverage_pct,
        "current_emotion": turns[-1]["emotion_state"] if turns else "anxious",
        "prompt_injections_blocked": blocked_injections,
    }
