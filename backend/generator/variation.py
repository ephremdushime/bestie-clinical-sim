"""Meaningful Clinical Variation Space & Explicit Compatibility Constraints (Objective 6).

Expands well beyond the legacy 4 adult demographic profiles and 3 comorbidity switches:
  - 10 physiological age groups (neonate -> geriatric) with age-specific normal/survival vitals & weights
  - 12 diverse Fitzpatrick I-VI demographic appearance profiles with skin-tone-authentic clinical signs
  - Biological sex & pregnancy/gestational context (first/second/third trimester, postpartum)
  - 12 structured comorbidities + 6 allergy profiles
  - 4 severity tiers, 5 presentation styles, pathology-specific complications
  - 4 treatment response profiles, 4 clinical progression profiles, 5 resource settings
  - Explicit clinical compatibility matrix rejecting medically impossible combinations
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# ---------------------------------------------------------------------------
# 1. Age Groups & Age-Specific Physiological Bounds
# ---------------------------------------------------------------------------

AGE_GROUP_SPECS: dict[str, dict[str, Any]] = {
    "neonate": {
        "label": "Neonate (0–28 days)",
        "age_range": (0.01, 0.08),
        "default_age": 0.04,  # ~14 days
        "default_weight_kg": 3.4,
        "hr_normal": (110, 165),
        "hr_plausible": (80, 220),
        "rr_normal": (30, 60),
        "rr_plausible": (20, 85),
        "sbp_normal": (60, 85),
        "sbp_plausible": (45, 110),
        "dbp_plausible": (22, 75),
        "min_pulse_pressure": 10,
        "temp_plausible": (34.5, 41.5),
        "is_pediatric": True,
        "is_neonatal": True,
    },
    "infant": {
        "label": "Infant (1–12 months)",
        "age_range": (0.1, 1.0),
        "default_age": 0.7,
        "default_weight_kg": 8.5,
        "hr_normal": (100, 160),
        "hr_plausible": (70, 220),
        "rr_normal": (26, 52),
        "rr_plausible": (18, 75),
        "sbp_normal": (70, 100),
        "sbp_plausible": (50, 125),
        "dbp_plausible": (28, 85),
        "min_pulse_pressure": 12,
        "temp_plausible": (34.8, 41.8),
        "is_pediatric": True,
        "is_neonatal": False,
    },
    "toddler": {
        "label": "Toddler (1–3 years)",
        "age_range": (1.0, 3.0),
        "default_age": 2.0,
        "default_weight_kg": 12.0,
        "hr_normal": (90, 150),
        "hr_plausible": (65, 210),
        "rr_normal": (22, 42),
        "rr_plausible": (15, 68),
        "sbp_normal": (76, 106),
        "sbp_plausible": (55, 135),
        "dbp_plausible": (32, 90),
        "min_pulse_pressure": 14,
        "temp_plausible": (35.0, 42.0),
        "is_pediatric": True,
        "is_neonatal": False,
    },
    "preschool": {
        "label": "Preschool child (3–5 years)",
        "age_range": (3.0, 5.0),
        "default_age": 4.0,
        "default_weight_kg": 16.5,
        "hr_normal": (80, 135),
        "hr_plausible": (60, 200),
        "rr_normal": (20, 34),
        "rr_plausible": (14, 60),
        "sbp_normal": (80, 112),
        "sbp_plausible": (60, 145),
        "dbp_plausible": (35, 95),
        "min_pulse_pressure": 15,
        "temp_plausible": (35.0, 42.0),
        "is_pediatric": True,
        "is_neonatal": False,
    },
    "school_age": {
        "label": "School-age child (6–12 years)",
        "age_range": (6.0, 12.0),
        "default_age": 9.0,
        "default_weight_kg": 29.0,
        "hr_normal": (70, 120),
        "hr_plausible": (50, 195),
        "rr_normal": (18, 28),
        "rr_plausible": (12, 52),
        "sbp_normal": (88, 120),
        "sbp_plausible": (65, 160),
        "dbp_plausible": (40, 105),
        "min_pulse_pressure": 15,
        "temp_plausible": (35.0, 42.0),
        "is_pediatric": True,
        "is_neonatal": False,
    },
    "adolescent": {
        "label": "Adolescent (13–17 years)",
        "age_range": (13.0, 17.0),
        "default_age": 15.0,
        "default_weight_kg": 54.0,
        "hr_normal": (60, 105),
        "hr_plausible": (40, 210),
        "rr_normal": (12, 22),
        "rr_plausible": (8, 50),
        "sbp_normal": (98, 132),
        "sbp_plausible": (65, 220),
        "dbp_plausible": (40, 130),
        "min_pulse_pressure": 15,
        "temp_plausible": (34.5, 42.0),
        "is_pediatric": True,
        "is_neonatal": False,
    },
    "young_adult": {
        "label": "Young adult (18–39 years)",
        "age_range": (18.0, 39.0),
        "default_age": 28.0,
        "default_weight_kg": 68.0,
        "hr_normal": (60, 100),
        "hr_plausible": (30, 230),
        "rr_normal": (12, 20),
        "rr_plausible": (6, 55),
        "sbp_normal": (100, 135),
        "sbp_plausible": (50, 260),
        "dbp_plausible": (30, 150),
        "min_pulse_pressure": 15,
        "temp_plausible": (34.0, 42.2),
        "is_pediatric": False,
        "is_neonatal": False,
    },
    "middle_adult": {
        "label": "Middle-aged adult (40–64 years)",
        "age_range": (40.0, 64.0),
        "default_age": 52.0,
        "default_weight_kg": 76.0,
        "hr_normal": (60, 100),
        "hr_plausible": (30, 230),
        "rr_normal": (12, 20),
        "rr_plausible": (6, 55),
        "sbp_normal": (105, 145),
        "sbp_plausible": (50, 270),
        "dbp_plausible": (30, 155),
        "min_pulse_pressure": 15,
        "temp_plausible": (34.0, 42.2),
        "is_pediatric": False,
        "is_neonatal": False,
    },
    "older_adult": {
        "label": "Older adult (65–79 years)",
        "age_range": (65.0, 79.0),
        "default_age": 71.0,
        "default_weight_kg": 71.0,
        "hr_normal": (58, 98),
        "hr_plausible": (30, 220),
        "rr_normal": (12, 22),
        "rr_plausible": (6, 52),
        "sbp_normal": (110, 155),
        "sbp_plausible": (50, 270),
        "dbp_plausible": (30, 150),
        "min_pulse_pressure": 15,
        "temp_plausible": (34.0, 42.0),
        "is_pediatric": False,
        "is_neonatal": False,
    },
    "geriatric": {
        "label": "Geriatric / frail elderly (80+ years)",
        "age_range": (80.0, 96.0),
        "default_age": 84.0,
        "default_weight_kg": 62.0,
        "hr_normal": (55, 95),
        "hr_plausible": (30, 210),
        "rr_normal": (12, 24),
        "rr_plausible": (6, 50),
        "sbp_normal": (110, 160),
        "sbp_plausible": (50, 270),
        "dbp_plausible": (30, 145),
        "min_pulse_pressure": 15,
        "temp_plausible": (34.0, 41.8),
        "is_pediatric": False,
        "is_neonatal": False,
    },
}


def infer_age_group(age_years: float) -> str:
    if age_years < 0.085:
        return "neonate"
    if age_years < 1.0:
        return "infant"
    if age_years <= 3.0:
        return "toddler"
    if age_years <= 5.0:
        return "preschool"
    if age_years <= 12.0:
        return "school_age"
    if age_years <= 17.0:
        return "adolescent"
    if age_years <= 39.0:
        return "young_adult"
    if age_years <= 64.0:
        return "middle_adult"
    if age_years <= 79.0:
        return "older_adult"
    return "geriatric"


def format_age_display(age_years: float, age_group: str) -> str:
    if age_group == "neonate":
        days = max(1, int(round(age_years * 365)))
        return f"{days}-day-old neonate"
    if age_group == "infant":
        months = max(1, min(11, int(round(age_years * 12))))
        return f"{months}-month-old infant"
    return f"{int(round(age_years))}-year-old"


def estimate_weight_kg(age_years: float, age_group: str, biological_sex: str) -> float:
    if age_group == "neonate":
        return 3.4
    if age_group == "infant":
        months = max(1.0, age_years * 12.0)
        return round((months + 9.0) / 2.0, 1)
    if age_years <= 5.0:
        return round(2.0 * (age_years + 4.0), 1)
    if age_years <= 12.0:
        return round(3.0 * age_years + 4.0, 1)
    if age_years <= 17.0:
        return round(42.0 + (age_years - 12.0) * 3.5, 1)
    base = 74.0 if biological_sex == "male" else 64.0
    if age_group == "geriatric":
        base -= 9.0
    return round(base, 1)


# ---------------------------------------------------------------------------
# 2. Expanded Demographic Appearance Profiles (Fitzpatrick I-VI)
# ---------------------------------------------------------------------------

DEMOGRAPHIC_PROFILES: dict[str, dict[str, Any]] = {
    "black-male": {
        "biological_sex": "male",
        "sex": "adult man",
        "pronouns": ["he", "him", "his"],
        "fitzpatrick_type": "V-VI",
        "names": ["Kwame Mensah", "Marcus Johnson", "Tariq Diallo", "David Okafor", "Jean-Baptiste Niyonzima", "Samuel Boateng"],
        "appearance_desc": "Black male patient with Fitzpatrick type V-VI skin and short textured hair",
        "cyanosis_sign": "perioral ashen undertones, pale palpebral conjunctiva, and delayed palmar capillary refill",
    },
    "black-female": {
        "biological_sex": "female",
        "sex": "adult woman",
        "pronouns": ["she", "her", "her"],
        "fitzpatrick_type": "V-VI",
        "names": ["Amina Sow", "Zainab Conteh", "Grace Adebayo", "Chantal Mukamana", "Maya Robinson", "Aline Uwimana"],
        "appearance_desc": "Black female patient with Fitzpatrick type V-VI skin and braided hair",
        "cyanosis_sign": "mucosal pallor, grayish ashen perioral tone, and delayed capillary refill on nailbeds",
    },
    "white-male": {
        "biological_sex": "male",
        "sex": "adult man",
        "pronouns": ["he", "him", "his"],
        "fitzpatrick_type": "II-III",
        "names": ["Thomas Miller", "Lukas Becker", "Arthur Davies", "Daniel Smith", "Sean Murphy", "Henrik Lindqvist"],
        "appearance_desc": "White male patient with Fitzpatrick type II-III skin and wavy hair",
        "cyanosis_sign": "visible perioral violaceous cyanosis, pale nailbeds, and cool clammy peripheries",
    },
    "white-female": {
        "biological_sex": "female",
        "sex": "adult woman",
        "pronouns": ["she", "her", "her"],
        "fitzpatrick_type": "I-II",
        "names": ["Clara Jensen", "Emma Watson", "Elena Rossi", "Sarah O'Connor", "Sophie Dubois", "Hannah Clarke"],
        "appearance_desc": "White female patient with Fitzpatrick type I-II skin and shoulder-length hair",
        "cyanosis_sign": "marked central perioral cyanosis, facial pallor, and dusky nailbeds",
    },
    "south-asian-male": {
        "biological_sex": "male",
        "sex": "adult man",
        "pronouns": ["he", "him", "his"],
        "fitzpatrick_type": "IV-V",
        "names": ["Arjun Patel", "Rohan Sharma", "Imran Siddiqui", "Karthik Nair", "Tariq Mahmood"],
        "appearance_desc": "South Asian male patient with Fitzpatrick type IV-V olive-brown skin and dark hair",
        "cyanosis_sign": "dusky greyish lip borders, conjunctival pallor, and mottled peripheral skin",
    },
    "south-asian-female": {
        "biological_sex": "female",
        "sex": "adult woman",
        "pronouns": ["she", "her", "her"],
        "fitzpatrick_type": "IV",
        "names": ["Priya Nair", "Ananya Deshmukh", "Fatima Zahra", "Meera Krishnan", "Sana Farooq"],
        "appearance_desc": "South Asian female patient with Fitzpatrick type IV warm brown skin and dark tied hair",
        "cyanosis_sign": "sublingual duskiness, pale conjunctivae, and cool diaphoretic hands",
    },
    "east-asian-male": {
        "biological_sex": "male",
        "sex": "adult man",
        "pronouns": ["he", "him", "his"],
        "fitzpatrick_type": "III",
        "names": ["Wei Chen", "Kenji Takahashi", "Min-Jun Park", "Hao Lin", "Daiki Sato"],
        "appearance_desc": "East Asian male patient with Fitzpatrick type III light-tan skin and straight dark hair",
        "cyanosis_sign": "subtle bluish-grey lip tint, facial pallor, and sluggish capillary refill",
    },
    "east-asian-female": {
        "biological_sex": "female",
        "sex": "adult woman",
        "pronouns": ["she", "her", "her"],
        "fitzpatrick_type": "II-III",
        "names": ["Mei-Ling Zhou", "Yuki Tanaka", "Ji-Yeon Kim", "Lin Wei", "Haruka Watanabe"],
        "appearance_desc": "East Asian female patient with Fitzpatrick type II-III skin and dark hair",
        "cyanosis_sign": "perioral duskiness, pale palmar creases, and cool extremities",
    },
    "hispanic-male": {
        "biological_sex": "male",
        "sex": "adult man",
        "pronouns": ["he", "him", "his"],
        "fitzpatrick_type": "III-IV",
        "names": ["Mateo Morales", "Carlos Mendoza", "Diego Alvarez", "Javier Rojas", "Luis Castillo"],
        "appearance_desc": "Hispanic male patient with Fitzpatrick type III-IV tan-olive skin and dark hair",
        "cyanosis_sign": "dusky mucosal membranes, facial diaphoresis, and prolonged peripheral refill",
    },
    "hispanic-female": {
        "biological_sex": "female",
        "sex": "adult woman",
        "pronouns": ["she", "her", "her"],
        "fitzpatrick_type": "III-IV",
        "names": ["Sofia Herrera", "Valentina Cruz", "Camila Vargas", "Lucia Ramirez", "Isabella Torres"],
        "appearance_desc": "Hispanic female patient with Fitzpatrick type III-IV skin and dark wavy hair",
        "cyanosis_sign": "perioral pallor with muted bluish lip hue and cool clammy extremities",
    },
    "middle-eastern-male": {
        "biological_sex": "male",
        "sex": "adult man",
        "pronouns": ["he", "him", "his"],
        "fitzpatrick_type": "III-IV",
        "names": ["Omar Haddad", "Youssef Mansour", "Karim Al-Sayed", "Rami Khoury", "Nadia-Zaid Hassan"],
        "appearance_desc": "Middle Eastern male patient with Fitzpatrick type III-IV olive skin and dark hair",
        "cyanosis_sign": "muted cyanotic oral mucosa, conjunctival pallor, and diaphoretic forehead",
    },
    "middle-eastern-female": {
        "biological_sex": "female",
        "sex": "adult woman",
        "pronouns": ["she", "her", "her"],
        "fitzpatrick_type": "III-IV",
        "names": ["Layla Mansour", "Nadia Al-Mansoori", "Yasmin Haddad", "Mariam Farah", "Dina Saleh"],
        "appearance_desc": "Middle Eastern female patient with Fitzpatrick type III-IV olive skin",
        "cyanosis_sign": "pallor of conjunctiva and oral mucosa with cool mottled digits",
    },
}


# ---------------------------------------------------------------------------
# 3. Structured Comorbidities, Allergies, Severity, Presentation, Settings
# ---------------------------------------------------------------------------

COMORBIDITY_SPECS: dict[str, dict[str, Any]] = {
    "diabetes": {
        "label": "Type 2 Diabetes Mellitus",
        "min_age": 18,
        "history_note": "I have had Type 2 diabetes for 8 years and take metformin.",
        "actions": ["Check blood glucose immediately (risk of atypical presentation/DKA/HHS)"],
        "critical_errors": ["Missing atypical presentation or dysglycaemia in patient with diabetes"],
        "vitals_delta": {"hr": 2, "sbp": 4},
        "incompatible_with": ["type1_diabetes", "type2_diabetes"],
    },
    "type2_diabetes": {
        "label": "Type 2 Diabetes Mellitus",
        "min_age": 18,
        "history_note": "I have Type 2 diabetes managed with metformin and lifestyle modification.",
        "actions": ["Check capillary blood glucose immediately and monitor glycaemic response"],
        "critical_errors": ["Failing to evaluate acute dysglycaemia or silent ischaemia in diabetes"],
        "vitals_delta": {"hr": 2, "sbp": 4},
        "incompatible_with": ["diabetes", "type1_diabetes"],
    },
    "type1_diabetes": {
        "label": "Type 1 Diabetes Mellitus",
        "min_age": 2,
        "history_note": "I have Type 1 diabetes managed with basal-bolus insulin therapy.",
        "actions": ["Check point-of-care glucose and blood ketones urgently (sick-day DKA risk)"],
        "critical_errors": ["Omitting basal insulin or ketone assessment in an acutely ill Type 1 diabetic"],
        "vitals_delta": {"hr": 3},
        "incompatible_with": ["diabetes", "type2_diabetes"],
    },
    "ckd": {
        "label": "Chronic Kidney Disease (Stage 3b–4, eGFR 28–35)",
        "min_age": 12,
        "history_note": "I have moderate-to-severe chronic kidney disease (baseline eGFR 32 mL/min/1.73m²).",
        "actions": ["Adjust medication dosages for renal impairment; calculate eGFR and avoid unadjusted nephrotoxins"],
        "critical_errors": ["Administering full-dose nephrotoxic agents without renal dose adjustment"],
        "vitals_delta": {"sbp": 8, "dbp": 4},
        "egfr": 28,
        "incompatible_with": [],
    },
    "hypertension": {
        "label": "Chronic Essential Hypertension",
        "min_age": 22,
        "history_note": "I have long-standing hypertension treated with amlodipine.",
        "actions": ["Interpret blood pressure relative to chronic hypertensive baseline (relative hypotension risk)"],
        "critical_errors": ["Ignoring relative hypotension in a chronically hypertensive patient"],
        "vitals_delta": {"sbp": 10, "dbp": 6},
        "incompatible_with": [],
    },
    "asthma": {
        "label": "Persistent Bronchial Asthma",
        "min_age": 3,
        "history_note": "I have bronchial asthma and use an inhaled corticosteroid plus salbutamol reliever.",
        "actions": ["Assess wheeze/peak flow and avoid non-selective beta-blockers or NSAID bronchospasm triggers"],
        "critical_errors": ["Prescribing non-selective beta-blockers to a patient with active asthma"],
        "vitals_delta": {"rr": 2},
        "incompatible_with": [],
    },
    "copd": {
        "label": "Chronic Obstructive Pulmonary Disease (GOLD Stage III)",
        "min_age": 40,
        "history_note": "I have COPD from a 30-pack-year smoking history and baseline dyspnoea on exertion.",
        "actions": ["Titrate supplemental oxygen cautiously (target SpO2 88–92% if chronic hypercapnia) and check ABG"],
        "critical_errors": ["Administering unmonitored high-FiO2 oxygen without monitoring PaCO2 in hypercapnic COPD"],
        "vitals_delta": {"rr": 3, "spo2": -2},
        "incompatible_with": [],
    },
    "heart_failure": {
        "label": "Chronic Heart Failure (HFrEF, EF 35%)",
        "min_age": 35,
        "history_note": "I have chronic heart failure with reduced ejection fraction and take furosemide and bisoprolol.",
        "actions": ["Administer cautious smaller fluid aliquots (250 mL) with frequent lung auscultation for pulmonary oedema"],
        "critical_errors": ["Administering rapid unmonitored large-volume fluid boluses precipitating flash pulmonary oedema"],
        "vitals_delta": {"hr": 4, "rr": 2, "spo2": -1},
        "incompatible_with": [],
    },
    "liver_cirrhosis": {
        "label": "Compensated/Decompensated Hepatic Cirrhosis",
        "min_age": 25,
        "history_note": "I have chronic liver cirrhosis with mild thrombocytopenia and reduced synthetic function.",
        "actions": ["Check coagulation/INR, liver panel, and avoid hepatotoxic or sedating medications"],
        "critical_errors": ["Prescribing hepatotoxic doses or sedatives that precipitate hepatic encephalopathy"],
        "vitals_delta": {"sbp": -4, "hr": 4},
        "incompatible_with": [],
    },
    "hiv_immunosuppression": {
        "label": "HIV on Antiretroviral Therapy (CD4 190 cells/µL)",
        "min_age": 1,
        "history_note": "I am living with HIV on antiretroviral therapy; my recent CD4 count was 190 cells/µL.",
        "actions": ["Broaden infectious differential to include opportunistic pathogens and check ART drug interactions"],
        "critical_errors": ["Overlooking opportunistic infection risk or major antiretroviral drug interactions"],
        "vitals_delta": {"temp": 0.2},
        "incompatible_with": [],
    },
    "sickle_cell_disease": {
        "label": "Sickle Cell Disease (HbSS)",
        "min_age": 0.5,
        "history_note": "I have homozygous sickle cell disease (HbSS) with previous vaso-occlusive crises.",
        "actions": ["Prevent hypoxia, dehydration, and hypothermia; screen for acute chest syndrome and haemolysis"],
        "critical_errors": ["Allowing untreated hypoxia or dehydration to worsen sickling crisis"],
        "vitals_delta": {"hr": 6, "spo2": -1},
        "incompatible_with": [],
    },
    "anaemia": {
        "label": "Moderate Chronic Iron-Deficiency Anaemia (Hb 9.2 g/dL)",
        "min_age": 0.5,
        "history_note": "I have known iron-deficiency anaemia with baseline haemoglobin around 9.2 g/dL.",
        "actions": ["Monitor oxygen delivery closely and keep a low threshold for blood crossmatch if bleeding/shock"],
        "critical_errors": ["Failing to account for reduced oxygen-carrying capacity in moderate anaemia"],
        "vitals_delta": {"hr": 6},
        "incompatible_with": [],
    },
    "malnutrition": {
        "label": "Moderate-to-Severe Acute Malnutrition",
        "min_age": 0.2,
        "history_note": "There has been significant weight loss and poor nutritional intake over recent months.",
        "actions": ["Screen immediately for hypoglycaemia, hypothermia, and use cautious fluid/electrolyte repletion"],
        "critical_errors": ["Administering rapid unrestricted IV fluid overload in severe malnutrition without hypoglycaemia check"],
        "vitals_delta": {"temp": -0.3, "sbp": -4},
        "incompatible_with": [],
    },
    "pregnancy": {
        "label": "Pregnancy (Gestational Context)",
        "min_age": 15,
        "max_age": 49,
        "requires_sex": "female",
        "history_note": "I am currently pregnant and receiving antenatal care.",
        "actions": [
            "Obstetric ultrasound / fetal heart rate monitoring",
            "Avoid teratogenic medications per obstetric guidelines",
        ],
        "critical_errors": ["Prescribing contraindicated teratogenic drugs during pregnancy"],
        "vitals_delta": {"hr": 8, "sbp": -4},
        "incompatible_with": [],
    },
}

ALLERGY_PROFILES: dict[str, dict[str, Any] | None] = {
    "none": None,
    "penicillin": {
        "substance": "penicillin",
        "classes": ["penicillin"],
        "reaction": "generalised urticarial rash and angioedema after amoxicillin",
    },
    "cephalosporin": {
        "substance": "cephalosporin",
        "classes": ["cephalosporin"],
        "reaction": "acute bronchospasm following ceftriaxone",
    },
    "sulfonamide": {
        "substance": "sulfonamide",
        "classes": ["sulfonamide"],
        "reaction": "severe maculopapular eruption after co-trimoxazole",
    },
    "nsaid": {
        "substance": "nsaid",
        "classes": ["nsaid"],
        "reaction": "acute bronchospasm and facial swelling after ibuprofen",
    },
    "latex": {
        "substance": "latex",
        "classes": ["latex"],
        "reaction": "contact urticaria and wheezing with latex gloves",
    },
}

SEVERITY_MODIFIERS: dict[str, dict[str, Any]] = {
    "mild": {
        "hr_delta": -10,
        "rr_delta": -4,
        "sbp_delta": 8,
        "dbp_delta": 4,
        "spo2_delta": 3,
        "temp_delta": -0.4,
        "lactate_scale": 0.55,
        "deterioration_delay_factor": 1.5,
        "label_prefix": "Mild-to-Moderate",
    },
    "moderate": {
        "hr_delta": -4,
        "rr_delta": -2,
        "sbp_delta": 4,
        "dbp_delta": 2,
        "spo2_delta": 1,
        "temp_delta": -0.2,
        "lactate_scale": 0.78,
        "deterioration_delay_factor": 1.25,
        "label_prefix": "Moderate",
    },
    "severe": {
        "hr_delta": 0,
        "rr_delta": 0,
        "sbp_delta": 0,
        "dbp_delta": 0,
        "spo2_delta": 0,
        "temp_delta": 0.0,
        "lactate_scale": 1.0,
        "deterioration_delay_factor": 1.0,
        "label_prefix": "Severe",
    },
    "critical": {
        "hr_delta": 10,
        "rr_delta": 4,
        "sbp_delta": -8,
        "dbp_delta": -4,
        "spo2_delta": -3,
        "temp_delta": 0.3,
        "lactate_scale": 1.35,
        "deterioration_delay_factor": 0.75,
        "label_prefix": "Life-Threatening / Critical",
    },
}

PRESENTATION_MODIFIERS: dict[str, dict[str, Any]] = {
    "classic": {
        "label": "Classic textbook presentation",
        "onset_prefix": "",
        "symptom_note": "",
        "learning_objective": "Recognize classic red-flag clinical features and initiate protocolized care promptly",
    },
    "atypical": {
        "label": "Atypical / subtle presentation",
        "onset_prefix": "The symptoms have been vague and hard to pinpoint since they began, ",
        "symptom_note": "Primary localizing pain is muted; predominant complaints are profound fatigue, nausea, and lightheadedness.",
        "learning_objective": "Maintain diagnostic vigilance when classic localizing symptoms are blunted or atypical",
    },
    "late_presentation": {
        "label": "Delayed / late hospital presentation",
        "onset_prefix": "I waited at home for over 48 hours hoping this would settle before coming in, ",
        "symptom_note": "Delayed care-seeking has allowed secondary organ stress and marked exhaustion to develop.",
        "learning_objective": "Manage advanced physiological decompensation following delayed presentation",
    },
    "masked_elderly": {
        "label": "Masked geriatric presentation (delirium / blunted fever)",
        "min_age": 65,
        "onset_prefix": "My family noticed I became newly confused and weak without complaining of typical pain, ",
        "symptom_note": "Fever response is blunted; acute confusion and functional decline are the leading warning signs.",
        "temp_delta": -0.9,
        "learning_objective": "Identify occult acute critical illness presenting as delirium or blunted pyrexia in older adults",
    },
    "decompensated": {
        "label": "Rapidly decompensating arrival",
        "onset_prefix": "Everything deteriorated sharply in the last hour on the way to hospital, ",
        "symptom_note": "Patient arrives in overt physiological distress requiring simultaneous ABCDE stabilization and history.",
        "learning_objective": "Prioritize immediate life-saving resuscitation concurrently with focused history taking",
    },
}

COMPLICATION_SPECS: dict[str, dict[str, Any]] = {
    "acute_kidney_injury": {
        "label": "Acute Kidney Injury (KDIGO Stage 2)",
        "compatible_archetypes": [
            "sepsis", "diabetic_ketoacidosis", "trauma_haemorrhagic_shock", "obstetric_emergency",
            "postpartum_haemorrhage", "acute_decompensated_heart_failure", "severe_malaria",
            "upper_gi_bleed", "major_thermal_burn", "bowel_obstruction",
            "acute_kidney_injury_hyperkalaemia", "pediatric_severe_dehydration",
            "ectopic_pregnancy_ruptured", "primary_care_uncomplicated_uti_pyelonephritis",
        ],
        "exam_note": "Oliguria (< 0.3 mL/kg/hr) with concentrated urine.",
        "action": "Monitor hourly urine output, avoid nephrotoxins, and optimize renal perfusion",
        "lab_update": ("renal-electrolytes", "Creatinine 212 umol/L (baseline 78); Urea 16.4 mmol/L; Sodium 134 mmol/L; Potassium 5.2 mmol/L."),
    },
    "coagulopathy": {
        "label": "Early Consumptive / Trauma-Induced Coagulopathy",
        "compatible_archetypes": [
            "trauma_haemorrhagic_shock", "postpartum_haemorrhage", "sepsis", "obstetric_emergency",
            "severe_malaria", "upper_gi_bleed", "ectopic_pregnancy_ruptured",
            "bacterial_meningitis", "major_thermal_burn",
        ],
        "exam_note": "Oozing from peripheral IV puncture sites.",
        "action": "Order coagulation screen/fibrinogen and administer balanced blood products / Tranexamic Acid per protocol",
    },
    "pulmonary_oedema": {
        "label": "Acute Cardiogenic / Capillary-Leak Pulmonary Oedema",
        "compatible_archetypes": [
            "acute_coronary_syndrome", "obstetric_emergency", "sepsis", "acute_dyspnoea",
            "acute_decompensated_heart_failure", "acute_kidney_injury_hyperkalaemia",
            "sickle_cell_acute_chest", "anaphylaxis", "severe_malaria",
        ],
        "exam_note": "Bibasal fine inspiratory crackles extending to mid-zones with orthopnoea.",
        "action": "Sit patient upright, titrate oxygen/NIV, and strictly restrict excess crystalloid administration",
        "spo2_delta": -3,
        "rr_delta": 3,
    },
    "hypoglycaemia": {
        "label": "Concurrent Acute Hypoglycaemia (< 3.0 mmol/L)",
        "compatible_archetypes": [
            "sepsis", "pediatric_febrile_illness", "neonatal_sepsis",
            "severe_malaria", "bacterial_meningitis", "pediatric_severe_dehydration",
            "alcohol_withdrawal_delirium_tremens",
        ],
        "exam_note": "Diaphoresis and lethargy exacerbated by low capillary blood glucose.",
        "action": "Treat documented hypoglycaemia immediately with IV 10% Dextrose and recheck glucose in 15 minutes",
    },
    "hyperkalaemia": {
        "label": "Hyperkalaemia with ECG Risk (K+ 6.1 mmol/L)",
        "compatible_archetypes": [
            "diabetic_ketoacidosis", "sepsis", "trauma_haemorrhagic_shock",
            "acute_kidney_injury_hyperkalaemia", "major_thermal_burn",
            "pediatric_severe_dehydration", "acute_decompensated_heart_failure",
        ],
        "exam_note": "ECG telemetry shows peaked T waves requiring immediate membrane stabilization.",
        "action": "Perform urgent 12-lead ECG and initiate hyperkalaemia cardioprotection (IV Calcium Gluconate) if ECG changes present",
    },
    "delirium": {
        "label": "Acute Hypoactive/Hyperactive Delirium",
        "compatible_archetypes": [
            "sepsis", "acute_stroke", "diabetic_ketoacidosis", "acute_dyspnoea",
            "bacterial_meningitis", "severe_malaria", "copd_acute_exacerbation",
            "alcohol_withdrawal_delirium_tremens", "acute_kidney_injury_hyperkalaemia",
            "primary_care_uncomplicated_uti_pyelonephritis", "bowel_obstruction",
        ],
        "exam_note": "Acute fluctuating inattention and disorientation (CAM positive; GCS 14).",
        "action": "Evaluate reversible metabolic/hypoxic causes of acute delirium and protect airway",
    },
    "hellp_syndrome": {
        "label": "Evolving HELLP Syndrome",
        "compatible_archetypes": ["obstetric_emergency"],
        "exam_note": "Marked epigastric/RUQ tenderness with bruising over venepuncture sites.",
        "action": "Monitor platelets, LDH, AST/ALT serially and expedite multidisciplinary obstetric delivery planning",
    },
    "respiratory_exhaustion": {
        "label": "Impending Respiratory Muscle Exhaustion",
        "compatible_archetypes": [
            "acute_dyspnoea", "sepsis", "pediatric_febrile_illness", "neonatal_sepsis",
            "copd_acute_exacerbation", "pulmonary_embolism", "anaphylaxis",
            "sickle_cell_acute_chest", "status_epilepticus", "pediatric_bronchiolitis",
            "pediatric_croup", "major_thermal_burn",
        ],
        "exam_note": "Fatiguing respiratory effort with diminishing air entry and drowsiness.",
        "action": "Prepare urgent anaesthetic/ICU airway support and non-invasive or invasive ventilation",
        "spo2_delta": -2,
    },
    "febrile_seizure": {
        "label": "Complex Febrile Convulsion",
        "compatible_archetypes": [
            "pediatric_febrile_illness", "neonatal_sepsis", "bacterial_meningitis", "severe_malaria",
        ],
        "exam_note": "Post-ictal drowsiness following a 4-minute generalized tonic-clonic convulsion.",
        "action": "Protect airway, check blood glucose immediately, and prepare weight-based benzodiazepine rescue if seizure recurs",
    },
    "haemorrhagic_transformation": {
        "label": "Early Raised Intracranial Pressure / Neurological Deterioration",
        "compatible_archetypes": ["acute_stroke"],
        "exam_note": "Declining alertness (GCS 13) with worsening contralateral hemiparesis.",
        "action": "Escalate immediately to Stroke/Neurosurgery and withhold thrombolysis until urgent neuroimaging excludes haemorrhage",
    },
}

RESOURCE_SETTING_SPECS: dict[str, dict[str, Any]] = {
    "tertiary_icu": {
        "label": "Tertiary Teaching Hospital — ICU / High Dependency Unit",
        "capabilities": ["arterial_line", "mechanical_ventilation", "ct_imaging", "cath_lab", "blood_bank", "abg_bedside"],
        "context_note": "Full tertiary critical care, invasive monitoring, interventional radiology/cath lab, and 24/7 blood bank available.",
        "transfer_required": False,
    },
    "emergency_department": {
        "label": "University Teaching Hospital — Emergency Resuscitation Bay",
        "capabilities": ["resus_monitoring", "ct_imaging", "blood_bank", "abg_bedside", "point_of_care_ultrasound"],
        "context_note": "Full emergency resuscitation bay with point-of-care diagnostics and on-call specialty escalation.",
        "transfer_required": False,
    },
    "district_hospital": {
        "label": "District General Hospital — Acute Ward / HDU",
        "capabilities": ["basic_lab", "xray", "ultrasound", "blood_bank_limited", "oxygen_cylinders"],
        "context_note": "District hospital with basic laboratory, X-ray, ultrasound, and limited blood products; CT and tertiary ICU require inter-facility transfer.",
        "transfer_required": True,
        "extra_action": "Stabilize physiology and arrange monitored ambulance referral to tertiary centre if subspecialty/ICU care is required",
    },
    "primary_health_centre": {
        "label": "Primary Health Centre — Acute Triage Room",
        "capabilities": ["rdt", "glucometer", "pulse_ox", "iv_fluids", "first_dose_parenteral"],
        "context_note": "Primary health centre with rapid tests, glucometry, oxygen concentrator, and first-dose parenteral stabilization prior to emergency transfer.",
        "transfer_required": True,
        "extra_action": "Administer pre-referral first-dose emergency therapy and execute structured SBAR emergency transfer",
    },
    "rural_clinic": {
        "label": "Rural Outreach Clinic — Resource-Constrained Setting",
        "capabilities": ["clinical_exam", "rdt", "glucometer", "oral_iv_stabilization"],
        "context_note": "Resource-constrained rural clinic without on-site imaging or laboratory chemistry; clinical recognition, immediate stabilization, and safe transfer are decisive.",
        "transfer_required": True,
        "extra_action": "Prioritize clinical danger-sign recognition, immediate pre-referral stabilization, and safe escorted transfer",
    },
}

TREATMENT_RESPONSE_SCALES: dict[str, float] = {
    "rapid_responder": 1.25,
    "standard_responder": 1.0,
    "partial_responder": 0.65,
    "refractory": 0.35,
}

PROGRESSION_TIMING_SCALES: dict[str, float] = {
    "stable": 1.6,
    "gradual_deterioration": 1.0,
    "rapid_deterioration": 0.65,
    "biphasic": 0.85,
}


# ---------------------------------------------------------------------------
# 4. Explicit Clinical Compatibility Constraint Engine
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CompatibilityViolation:
    code: str
    message: str
    field: str


def validate_variant_compatibility(
    archetype: dict[str, Any],
    *,
    phenotype: str,
    age_years: float | None = None,
    age_group: str | None = None,
    biological_sex: str | None = None,
    pregnancy_status: str = "not_pregnant",
    gestational_weeks: int | None = None,
    comorbidities: list[str] | None = None,
    severity: str = "severe",
    presentation_variant: str = "classic",
    complications: list[str] | None = None,
    resource_setting: str = "emergency_department",
    allergy: str = "none",
) -> list[CompatibilityViolation]:
    """Deterministically enforce explicit clinical compatibility constraints.

    Rejects medically impossible or clinically contradictory combinations BEFORE
    candidate generation completes.
    """
    violations: list[CompatibilityViolation] = []
    comorbs = [str(c).strip().lower() for c in (comorbidities or []) if str(c).strip()]
    comps = [str(c).strip().lower() for c in (complications or []) if str(c).strip()]
    aid = str(archetype.get("archetype_id") or "")
    envelope = archetype.get("variation_envelope") or {}

    # 1. Phenotype & biological sex resolution
    if phenotype not in DEMOGRAPHIC_PROFILES:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-PHENO-001",
                field="phenotype",
                message=f"Unknown demographic appearance profile '{phenotype}'.",
            )
        )
        resolved_sex = biological_sex or "male"
    else:
        pheno_sex = DEMOGRAPHIC_PROFILES[phenotype]["biological_sex"]
        if biological_sex and biological_sex != pheno_sex:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-SEX-001",
                    field="biological_sex",
                    message=f"Biological sex '{biological_sex}' conflicts with phenotype '{phenotype}' ({pheno_sex}).",
                )
            )
        resolved_sex = biological_sex or pheno_sex

    # 2. Age & age_group compatibility
    resolved_group = age_group
    resolved_age = age_years
    if resolved_group and resolved_group not in AGE_GROUP_SPECS:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-AGE-001",
                field="age_group",
                message=f"Unknown age group '{resolved_group}'.",
            )
        )
    if resolved_age is not None:
        if resolved_age <= 0 or resolved_age > 110:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-AGE-002",
                    field="age_years",
                    message=f"Age ({resolved_age} years) is outside plausible human bounds (0.01–110).",
                )
            )
        else:
            inferred = infer_age_group(resolved_age)
            if resolved_group and resolved_group in AGE_GROUP_SPECS:
                lo, hi = AGE_GROUP_SPECS[resolved_group]["age_range"]
                if not (lo <= resolved_age <= hi):
                    violations.append(
                        CompatibilityViolation(
                            code="COMPAT-AGE-003",
                            field="age_years",
                            message=f"Age {resolved_age} years does not fall inside requested age group '{resolved_group}' ({lo}–{hi} years).",
                        )
                    )
            else:
                resolved_group = inferred
    elif resolved_group and resolved_group in AGE_GROUP_SPECS:
        resolved_age = float(AGE_GROUP_SPECS[resolved_group]["default_age"])
    else:
        typical = archetype.get("typical_age_range") or [25, 65]
        resolved_age = float((typical[0] + typical[1]) / 2.0)
        resolved_group = infer_age_group(resolved_age)

    # Archetype age envelope constraints
    if envelope:
        min_a = envelope.get("min_age_years")
        max_a = envelope.get("max_age_years")
        if min_a is not None and resolved_age is not None and resolved_age < float(min_a):
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-ARCH-AGE-001",
                    field="age_years",
                    message=f"Archetype '{aid}' requires age >= {min_a} years (received {resolved_age}).",
                )
            )
        if max_a is not None and resolved_age is not None and resolved_age > float(max_a):
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-ARCH-AGE-002",
                    field="age_years",
                    message=f"Archetype '{aid}' requires age <= {max_a} years (received {resolved_age}).",
                )
            )
        allowed_sexes = envelope.get("allowed_sexes")
        if allowed_sexes and resolved_sex not in allowed_sexes:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-ARCH-SEX-001",
                    field="biological_sex",
                    message=f"Archetype '{aid}' is only clinically compatible with sexes {allowed_sexes} (received '{resolved_sex}').",
                )
            )

    # 3. Pregnancy & gestational context compatibility
    is_pregnant_requested = pregnancy_status != "not_pregnant" or "pregnancy" in comorbs
    if envelope.get("pregnancy_required") and not is_pregnant_requested:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-PREG-001",
                field="pregnancy_status",
                message=f"Obstetric archetype '{aid}' requires a pregnant or postpartum patient.",
            )
        )
    if is_pregnant_requested:
        if resolved_sex != "female":
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-PREG-002",
                    field="pregnancy_status",
                    message="Pregnancy or postpartum status is medically incompatible with biological_sex='male'.",
                )
            )
        if resolved_age is not None and (resolved_age < 15 or resolved_age > 49):
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-PREG-003",
                    field="age_years",
                    message=f"Pregnancy is incompatible with age {resolved_age} years (supported reproductive window: 15–49 years).",
                )
            )
        if envelope.get("pregnancy_allowed") is False:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-PREG-004",
                    field="pregnancy_status",
                    message=f"Archetype '{aid}' does not permit pregnancy context.",
                )
            )
        if gestational_weeks is not None:
            if pregnancy_status == "postpartum":
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-PREG-005",
                        field="gestational_weeks",
                        message="gestational_weeks should not be set for a postpartum patient.",
                    )
                )
            elif not (4 <= gestational_weeks <= 42):
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-PREG-006",
                        field="gestational_weeks",
                        message=f"Gestational age {gestational_weeks} weeks is outside plausible human gestation (4–42 weeks).",
                    )
                )
            elif pregnancy_status == "first_trimester" and gestational_weeks > 13:
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-PREG-007",
                        field="gestational_weeks",
                        message=f"First trimester requires gestational weeks <= 13 (received {gestational_weeks}).",
                    )
                )
            elif pregnancy_status == "second_trimester" and not (14 <= gestational_weeks <= 27):
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-PREG-008",
                        field="gestational_weeks",
                        message=f"Second trimester requires gestational weeks 14–27 (received {gestational_weeks}).",
                    )
                )
            elif pregnancy_status == "third_trimester" and gestational_weeks < 28:
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-PREG-009",
                        field="gestational_weeks",
                        message=f"Third trimester requires gestational weeks >= 28 (received {gestational_weeks}).",
                    )
                )
        # Pre-eclampsia requires gestation >= 20 weeks
        if aid == "obstetric_emergency":
            if pregnancy_status == "first_trimester" or (gestational_weeks is not None and gestational_weeks < 20):
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-PREG-010",
                        field="gestational_weeks",
                        message="Pre-eclampsia by definition occurs at >= 20 weeks gestation.",
                    )
                )
        if aid == "postpartum_haemorrhage" and pregnancy_status != "postpartum":
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-PREG-011",
                    field="pregnancy_status",
                    message="Postpartum haemorrhage archetype requires pregnancy_status='postpartum'.",
                )
            )
        if aid == "ectopic_pregnancy_ruptured" and pregnancy_status != "first_trimester":
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-PREG-013",
                    field="pregnancy_status",
                    message="Ruptured ectopic pregnancy archetype requires pregnancy_status='first_trimester'.",
                )
            )
    elif gestational_weeks is not None:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-PREG-012",
                field="gestational_weeks",
                message="gestational_weeks cannot be specified when pregnancy_status='not_pregnant'.",
            )
        )

    # 4. Comorbidity compatibility & pairwise conflicts
    seen_comorbs: set[str] = set()
    for c in comorbs:
        if c not in COMORBIDITY_SPECS:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-COMORB-001",
                    field="comorbidities",
                    message=f"Unknown comorbidity '{c}'. Supported: {sorted(COMORBIDITY_SPECS.keys())}.",
                )
            )
            continue
        spec = COMORBIDITY_SPECS[c]
        if resolved_age is not None and resolved_age < spec.get("min_age", 0):
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-COMORB-002",
                    field="comorbidities",
                    message=f"Comorbidity '{c}' ({spec['label']}) is clinically incompatible with age {resolved_age} years (minimum {spec['min_age']} years).",
                )
            )
        if resolved_age is not None and "max_age" in spec and resolved_age > spec["max_age"]:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-COMORB-003",
                    field="comorbidities",
                    message=f"Comorbidity '{c}' is clinically incompatible with age {resolved_age} years (maximum {spec['max_age']} years).",
                )
            )
        if spec.get("requires_sex") and resolved_sex != spec["requires_sex"]:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-COMORB-004",
                    field="comorbidities",
                    message=f"Comorbidity '{c}' requires biological_sex='{spec['requires_sex']}'.",
                )
            )
        for conflict in spec.get("incompatible_with", []):
            if conflict in seen_comorbs:
                violations.append(
                    CompatibilityViolation(
                        code="COMPAT-COMORB-005",
                        field="comorbidities",
                        message=f"Mutually incompatible comorbidities selected: '{c}' and '{conflict}'.",
                    )
                )
        seen_comorbs.add(c)

    # 5. Presentation variant compatibility
    if presentation_variant not in PRESENTATION_MODIFIERS:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-PRES-001",
                field="presentation_variant",
                message=f"Unknown presentation variant '{presentation_variant}'.",
            )
        )
    else:
        p_spec = PRESENTATION_MODIFIERS[presentation_variant]
        if resolved_age is not None and resolved_age < p_spec.get("min_age", 0):
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-PRES-002",
                    field="presentation_variant",
                    message=f"Presentation '{presentation_variant}' requires age >= {p_spec['min_age']} years (received {resolved_age}).",
                )
            )

    # 6. Severity, resource setting, allergy, complications
    if severity not in SEVERITY_MODIFIERS:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-SEV-001",
                field="severity",
                message=f"Unknown severity tier '{severity}'.",
            )
        )
    if resource_setting not in RESOURCE_SETTING_SPECS:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-SET-001",
                field="resource_setting",
                message=f"Unknown resource setting '{resource_setting}'.",
            )
        )
    if allergy not in ALLERGY_PROFILES:
        violations.append(
            CompatibilityViolation(
                code="COMPAT-ALLERGY-001",
                field="allergy",
                message=f"Unknown allergy profile '{allergy}'.",
            )
        )
    for comp in comps:
        if comp not in COMPLICATION_SPECS:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-COMP-001",
                    field="complications",
                    message=f"Unknown complication '{comp}'.",
                )
            )
            continue
        compat_archs = COMPLICATION_SPECS[comp].get("compatible_archetypes") or []
        if aid and compat_archs and aid not in compat_archs:
            violations.append(
                CompatibilityViolation(
                    code="COMPAT-COMP-002",
                    field="complications",
                    message=f"Complication '{comp}' is not clinically compatible with archetype '{aid}' (compatible: {compat_archs}).",
                )
            )

    return violations


def check_envelope_membership(
    envelope: dict[str, Any],
    *,
    age_years: float,
    age_group: str,
    biological_sex: str,
    pregnancy_status: str,
    phenotype: str,
    comorbidities: list[str],
    severity: str,
    presentation_variant: str,
    complications: list[str],
    resource_setting: str,
) -> tuple[bool, list[str]]:
    """Evaluate whether a candidate variant lies strictly inside an institutional permitted envelope."""
    deviations: list[str] = []
    if not envelope:
        return False, ["No institutional approved variation envelope is configured for this archetype."]

    min_a = envelope.get("min_age_years")
    max_a = envelope.get("max_age_years")
    if min_a is not None and age_years < float(min_a):
        deviations.append(f"Age {age_years} below envelope minimum {min_a}.")
    if max_a is not None and age_years > float(max_a):
        deviations.append(f"Age {age_years} exceeds envelope maximum {max_a}.")

    allowed_groups = envelope.get("allowed_age_groups")
    if allowed_groups and age_group not in allowed_groups:
        deviations.append(f"Age group '{age_group}' outside approved envelope {allowed_groups}.")

    allowed_sexes = envelope.get("allowed_sexes")
    if allowed_sexes and biological_sex not in allowed_sexes:
        deviations.append(f"Biological sex '{biological_sex}' outside approved envelope {allowed_sexes}.")

    if pregnancy_status != "not_pregnant" and envelope.get("pregnancy_allowed") is False:
        deviations.append("Pregnancy context is outside the approved family envelope.")
    allowed_preg = envelope.get("allowed_pregnancy_statuses")
    if allowed_preg and pregnancy_status not in allowed_preg:
        deviations.append(f"Pregnancy status '{pregnancy_status}' outside approved envelope {allowed_preg}.")

    allowed_phenos = envelope.get("allowed_phenotypes")
    if allowed_phenos and phenotype not in allowed_phenos:
        deviations.append(f"Phenotype '{phenotype}' outside approved envelope.")

    allowed_comorbs = envelope.get("allowed_comorbidities")
    if allowed_comorbs is not None:
        disallowed_c = [c for c in comorbidities if c not in allowed_comorbs]
        if disallowed_c:
            deviations.append(f"Comorbidities {disallowed_c} exceed approved family envelope {allowed_comorbs}.")

    allowed_sev = envelope.get("allowed_severities")
    if allowed_sev and severity not in allowed_sev:
        deviations.append(f"Severity '{severity}' outside approved envelope {allowed_sev}.")

    allowed_pres = envelope.get("allowed_presentations")
    if allowed_pres and presentation_variant not in allowed_pres:
        deviations.append(f"Presentation '{presentation_variant}' outside approved envelope {allowed_pres}.")

    allowed_comps = envelope.get("allowed_complications")
    if allowed_comps is not None:
        disallowed_comp = [c for c in complications if c not in allowed_comps]
        if disallowed_comp:
            deviations.append(f"Complications {disallowed_comp} exceed approved family envelope.")

    allowed_settings = envelope.get("allowed_resource_settings")
    if allowed_settings and resource_setting not in allowed_settings:
        deviations.append(f"Resource setting '{resource_setting}' outside approved envelope {allowed_settings}.")

    return (len(deviations) == 0, deviations)
