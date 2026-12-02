"""Character-specific neural voice profiles for virtual patients and hospital staff.

Guarantees consistent vocal identity across Android, desktop browsers, and Meta Quest
regardless of operating-system speech synthesis engines.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class VoiceProfile:
    profile_id: str
    display_name: str
    character_group: str  # patient | staff
    gender_hint: str  # female | male | pediatric
    tone_description: str
    openai_voice: str
    openai_instructions: str
    elevenlabs_voice_id: str
    elevenlabs_stability: float
    elevenlabs_similarity_boost: float
    default_speed: float
    browser_fallback_pitch: float
    browser_fallback_rate: float

    def to_public_dict(self) -> dict[str, Any]:
        return asdict(self)


# Canonical voice profiles mapped across OpenAI and ElevenLabs standard studio voices.
# ElevenLabs voice IDs can be overridden per profile via env vars if an institution
# licenses custom voices; defaults point to standard multilingual ElevenLabs voices.
VOICE_PROFILES: dict[str, VoiceProfile] = {
    "patient_male_adult": VoiceProfile(
        profile_id="patient_male_adult",
        display_name="Adult Male Patient",
        character_group="patient",
        gender_hint="male",
        tone_description="Natural adult male speaking with realistic clinical effort and clear articulation",
        openai_voice="ash",
        openai_instructions="Speak naturally as a 48-year-old adult patient in a teaching hospital clinic. Maintain clear pronunciation while conveying realistic mild physical fatigue.",
        elevenlabs_voice_id="pNInz6obpgDQGcFmaJgB",  # Adam
        elevenlabs_stability=0.52,
        elevenlabs_similarity_boost=0.78,
        default_speed=0.94,
        browser_fallback_pitch=1.0,
        browser_fallback_rate=0.92,
    ),
    "patient_female_adult": VoiceProfile(
        profile_id="patient_female_adult",
        display_name="Adult Female Patient",
        character_group="patient",
        gender_hint="female",
        tone_description="Warm, natural adult female patient voice with clear emotional responsiveness",
        openai_voice="coral",
        openai_instructions="Speak naturally as an adult female patient describing symptoms clearly to a clinician. Avoid robotic cadence.",
        elevenlabs_voice_id="Xb7hH8MSUJpSbSDYk0k2",  # Alice – Clear, Engaging Educator (free tier)
        elevenlabs_stability=0.50,
        elevenlabs_similarity_boost=0.78,
        default_speed=0.95,
        browser_fallback_pitch=1.10,
        browser_fallback_rate=0.94,
    ),
    "patient_older_female": VoiceProfile(
        profile_id="patient_older_female",
        display_name="Older Adult Female Patient",
        character_group="patient",
        gender_hint="female",
        tone_description="Measured, gentle older female patient voice",
        openai_voice="sage",
        openai_instructions="Speak with a measured, warm, slightly weary tone as an older adult female patient speaking to her doctor.",
        elevenlabs_voice_id="EXAVITQu4vr4xnSDxMaL",  # Sarah – Mature, Reassuring, Confident (free tier)
        elevenlabs_stability=0.58,
        elevenlabs_similarity_boost=0.75,
        default_speed=0.90,
        browser_fallback_pitch=0.98,
        browser_fallback_rate=0.88,
    ),
    "patient_older_male": VoiceProfile(
        profile_id="patient_older_male",
        display_name="Older Adult Male Patient",
        character_group="patient",
        gender_hint="male",
        tone_description="Steady, slightly slower older adult male voice",
        openai_voice="onyx",
        openai_instructions="Speak calmly and clearly as an older adult male patient in a hospital setting.",
        elevenlabs_voice_id="VR6AewLTigWG4xSOukaG",  # Arnold
        elevenlabs_stability=0.60,
        elevenlabs_similarity_boost=0.75,
        default_speed=0.90,
        browser_fallback_pitch=0.92,
        browser_fallback_rate=0.88,
    ),
    "patient_pediatric": VoiceProfile(
        profile_id="patient_pediatric",
        display_name="Pediatric Patient / Caregiver",
        character_group="patient",
        gender_hint="pediatric",
        tone_description="Concerned parent/caregiver or child voice for pediatric encounters",
        openai_voice="shimmer",
        openai_instructions="Speak with clear, authentic concern as a parent/caregiver accompanying a young febrile child to a clinic.",
        elevenlabs_voice_id="FGY2WhTYpPnrIDTdsKH5",  # Laura – Enthusiast, Quirky (free tier; warm caregiver tone)
        elevenlabs_stability=0.48,
        elevenlabs_similarity_boost=0.76,
        default_speed=0.97,
        browser_fallback_pitch=1.16,
        browser_fallback_rate=0.96,
    ),
    "staff_nurse": VoiceProfile(
        profile_id="staff_nurse",
        display_name="Staff Nurse Amina",
        character_group="staff",
        gender_hint="female",
        tone_description="Supportive, crisp, professional registered nurse voice",
        openai_voice="nova",
        openai_instructions="Speak as a supportive, attentive, crisp hospital registered nurse reporting vitals and confirming bedside interventions accurately.",
        elevenlabs_voice_id="hpp4J3VqNfWAUOO0d1Us",  # Bella – Professional, Bright, Warm (free tier)
        elevenlabs_stability=0.62,
        elevenlabs_similarity_boost=0.80,
        default_speed=0.98,
        browser_fallback_pitch=1.12,
        browser_fallback_rate=0.98,
    ),
    "staff_consultant": VoiceProfile(
        profile_id="staff_consultant",
        display_name="Senior Consultant (Dr. Eleanor Vance)",
        character_group="staff",
        gender_hint="female",
        tone_description="Calm, authoritative senior clinical consultant voice",
        openai_voice="sage",
        openai_instructions="Speak calmly, clearly, and authoritatively as a senior hospital consultant receiving an SBAR handover and giving precise clinical guidance.",
        elevenlabs_voice_id="XrExE9yKIg1WjnnlVkGX",  # Matilda – Knowledgeable, Professional (free tier)
        elevenlabs_stability=0.68,
        elevenlabs_similarity_boost=0.80,
        default_speed=0.94,
        browser_fallback_pitch=0.96,
        browser_fallback_rate=0.92,
    ),
    "staff_resident": VoiceProfile(
        profile_id="staff_resident",
        display_name="Resident Doctor (Dr. David)",
        character_group="staff",
        gender_hint="male",
        tone_description="Focused, collaborative clinical resident voice",
        openai_voice="echo",
        openai_instructions="Speak clearly and professionally as a medical resident discussing differential diagnoses, labs, and management plans.",
        elevenlabs_voice_id="ErXwobaYiN019PkySvjV",  # Antoni
        elevenlabs_stability=0.62,
        elevenlabs_similarity_boost=0.78,
        default_speed=0.97,
        browser_fallback_pitch=1.03,
        browser_fallback_rate=0.95,
    ),
    "staff_pharmacist": VoiceProfile(
        profile_id="staff_pharmacist",
        display_name="Clinical Pharmacist",
        character_group="staff",
        gender_hint="male",
        tone_description="Precise, careful clinical pharmacist voice emphasizing drug doses and safety",
        openai_voice="alloy",
        openai_instructions="Speak with careful precision as a clinical pharmacist verifying drug names, exact doses, units, and allergy contraindications.",
        elevenlabs_voice_id="JBFqnCBsd6RMkjVDRZzb",  # George – Warm, Captivating Storyteller (free tier; precise, calm)
        elevenlabs_stability=0.68,
        elevenlabs_similarity_boost=0.80,
        default_speed=0.95,
        browser_fallback_pitch=1.0,
        browser_fallback_rate=0.94,
    ),
}

CASE_TO_VOICE_PROFILE: dict[str, str] = {
    "respiratory-severe-001": "patient_male_adult",
    "malaria-001": "patient_female_adult",
    "burn-001": "patient_male_adult",
    "trauma-001": "patient_female_adult",
    "pregnancy-001": "patient_female_adult",
    "pediatric-001": "patient_pediatric",
    "acs-stemi-001": "patient_older_male",
    "dka-001": "patient_female_adult",
    "peds-dehydration-001": "patient_pediatric",
    "pph-001": "patient_female_adult",
    "surgical-abdomen-001": "patient_male_adult",
    "sepsis-urosepsis-001": "patient_older_female",
}

ROLE_TO_VOICE_PROFILE: dict[str, str] = {
    "nurse": "staff_nurse",
    "ai_nurse": "staff_nurse",
    "consultant": "staff_consultant",
    "senior_doctor": "staff_consultant",
    "ai_senior_doctor": "staff_consultant",
    "doctor": "staff_resident",
    "resident": "staff_resident",
    "ai_doctor": "staff_resident",
    "pharmacist": "staff_pharmacist",
    "ai_pharmacist": "staff_pharmacist",
    "lab": "staff_resident",
    "lab_scientist": "staff_resident",
    "radiologist": "staff_consultant",
}

EMOTION_SPEED_MODIFIER: dict[str, float] = {
    "calm": 1.0,
    "relieved": 0.98,
    "anxious": 1.04,
    "afraid": 1.05,
    "in_pain": 0.92,
    "distressed": 0.95,
    "confused": 0.90,
    "irritated": 1.03,
}


def resolve_voice_profile(
    *,
    profile_id: str | None = None,
    case_id: str | None = None,
    phenotype: str | None = None,
    role: str | None = None,
) -> VoiceProfile:
    """Resolve a deterministic, cross-device character voice profile."""
    if profile_id and profile_id in VOICE_PROFILES:
        return VOICE_PROFILES[profile_id]

    if role:
        role_key = str(role).strip().lower()
        mapped = ROLE_TO_VOICE_PROFILE.get(role_key)
        if mapped and mapped in VOICE_PROFILES:
            return VOICE_PROFILES[mapped]

    if case_id:
        case_key = str(case_id).strip().lower()
        mapped = CASE_TO_VOICE_PROFILE.get(case_key)
        if mapped and mapped in VOICE_PROFILES:
            return VOICE_PROFILES[mapped]

    if phenotype:
        pheno = str(phenotype).strip().lower()
        if "peds" in pheno or "child" in pheno or "infant" in pheno:
            return VOICE_PROFILES["patient_pediatric"]
        if "female" in pheno:
            return VOICE_PROFILES["patient_female_adult"]
        return VOICE_PROFILES["patient_male_adult"]

    return VOICE_PROFILES["patient_male_adult"]
