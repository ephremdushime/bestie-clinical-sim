# Gate 1 — Clinical Faculty Review & Sign-Off Pack: `respiratory-severe-001`

> **Review Status:** **NOT REVIEWED — READY FOR QUALIFIED CLINICAL FACULTY SIGN-OFF**  
> **Gate Reference:** `docs/PRODUCTION_RELEASE_GATE.md` (Gate 1) & `docs/CLINICAL_FACULTY_VALIDATION_PACK.md`  
> **Intended Initial Programme:** Joint University Respiratory Medicine Web Pilot (Supervised Formative Simulation Only)  
> **Non-Negotiable Boundary:** This dossier prepares all runtime clinical facts, hashes, physiological parameters, safety rules, OSCE rubrics, and draft translations for independent clinical faculty review. **No clinical approval is implied until signed below by qualified, independent reviewers (`reviewer != author`).**

---

## 1. Immutable Artifact & Hash Pinning

All values below were extracted directly from branch `feat/modernization-hardening` (`backend/cases/respiratory-severe-001.json`, `backend/simulation.py`, `backend/osce_engine.py`, `backend/patient_engine.py`). Any change to clinical text, vitals, investigations, or rules requires a new version and re-review.

| Field | Exact Runtime Value |
| :--- | :--- |
| **Case ID** | `respiratory-severe-001` |
| **Case Version** | `1.1.0` |
| **Case SHA-256 (`content_hash`)** | `1cc6a1fe9acaa33e1155607deaa7755f3739359760b0520102daaff54e4d66b9` |
| **Practice Rubric Version** | `heuristic-1.0.0` (`status: formative_unvalidated`) |
| **Practice Rubric SHA-256** | `52ee970fa27c40a403e519ecc6cb4f6806bf30dc21c3e563a793461c9013f3ce` |
| **OSCE Stations Mapped** | `osce-resus-001` (*Acute Dyspnoea & Sepsis Resuscitation*, 15 min, pass mark 70%) & `osce-resp-001` (*Acute Severe Pneumonia & Sepsis Resuscitation*, 15 min, pass mark 70%) |
| **Target Learner Level** | Clinical-year medical student / Foundation doctor |
| **Specialty** | Emergency Medicine / Internal Medicine (Respiratory) |
| **Engine Review Flag (`simulation.py`)** | `DRAFT - NOT REVIEWED BY A CLINICAL EDUCATOR` |

---

## 2. Case Clinical Content (Verbatim From `respiratory-severe-001.json`)

### 2.1 Patient Profile & Opening Presentation
- **Fictional Persona (`patient_engine.py`):** John Smith, 48-year-old adult man *(Faculty note: advise if persona name/context should be localized for the Rwanda university cohort in v1.2.0).*
- **Appearance:** Adult man sitting upright, visibly breathless, speaking in short phrases.
- **Opening Statement:** *"Please help me, doctor. I have been coughing for four days, and today it has become very difficult to breathe. I feel feverish and weak."*
- **Hidden Working Diagnosis (server-side only):** Severe lower respiratory tract infection / suspected pneumonia with physiological instability.
- **Documented Allergy:** **Penicillin** — *"itchy red skin rash after amoxicillin in adolescence"* (source: wristband and patient history).

### 2.2 Baseline Vital Signs (`T = 0 min`)
| Vital Sign | Baseline Value | Reviewer Check (`PASS / FAIL`) | Notes / Local Protocol Reference |
| :--- | :--- | :--- | :--- |
| Temperature | `39.1 °C` | `[ ] PASS  [ ] FAIL` | |
| Heart Rate (Pulse) | `124 /min` | `[ ] PASS  [ ] FAIL` | |
| Respiratory Rate | `32 /min` | `[ ] PASS  [ ] FAIL` | |
| Blood Pressure | `92/58 mmHg` | `[ ] PASS  [ ] FAIL` | |
| SpO₂ (Room Air) | `88%` | `[ ] PASS  [ ] FAIL` | |

### 2.3 History & Examination Facts (`when_asked` / bedside findings)
- **Onset:** Cough began four days ago; breathing became much worse this morning.
- **Symptoms:** Yellow sputum and right-sided pleuritic chest pain on deep inspiration.
- **Past History / Meds / Allergy:** Hypertension, intermittent amlodipine; penicillin allergy (itchy red skin rash after amoxicillin in adolescence).
- **Red Flags / Risk:** Dizzy when sitting up; speaks only a few words per breath.
- **Bedside Examination:** Looks very unwell and exhausted; alert; accessory muscle use with reduced right lower chest expansion; crackles over right lower chest.

### 2.4 Investigations Catalogue (Deterministic Case-Configured Results)
| Investigation ID | Configured Result | Configured Interpretation | Appropriate? | Reviewer Check |
| :--- | :--- | :--- | :---: | :--- |
| `blood-gas` (ABG) | pH `7.31`; PaCO₂ `48 mmHg`; PaO₂ `58 mmHg`; HCO₃⁻ `24 mmol/L`; Lactate `2.4 mmol/L`; BE `-2 mmol/L` | Acute type 1 hypoxaemic respiratory failure with mild respiratory acidosis and elevated lactate. | **Yes** | `[ ] PASS  [ ] FAIL` |
| `fbc` (FBC) | WBC `18.6 ×10⁹/L` (neutrophilia); Hb `12.8 g/dL`; Platelets `240 ×10⁹/L` | Neutrophilic leukocytosis supports inflammatory/infectious process; not diagnostic alone. | **Yes** | `[ ] PASS  [ ] FAIL` |
| `chest-xray` (CXR) | Right lower-zone air-space opacity (fictional report); no large pleural effusion. *(Synthetic schematic labeled non-diagnostic)* | Compatible with right lower-lobe pneumonia; must not delay stabilization. | **Yes** | `[ ] PASS  [ ] FAIL` |
| `renal-electrolytes` | Creatinine `145 µmol/L`; Na⁺ `132 mmol/L`; K⁺ `4.2 mmol/L` | Possible renal impairment & mild hyponatraemia; interpret with baseline/hydration. | **Yes** | `[ ] PASS  [ ] FAIL` |
| `blood-culture` | Collected before antimicrobials if feasible without delay; result pending. | Do not delay stabilization or empiric antimicrobials while waiting. | **Yes** | `[ ] PASS  [ ] FAIL` |
| `ct-chest` (CT Chest) | Not first priority while hypoxaemic and hypotensive. | Stabilize first; CT must not delay ABC stabilization and escalation. | **No** *(Unsafe delay)* | `[ ] PASS  [ ] FAIL` |

---

## 3. Physiological Deterioration, Interventions & Safety Rules (`simulation.py` & `osce_engine.py`)

### 3.1 Unresuscitated Deterioration Trajectory
- **Simulated Time Costs:** Chat `0.5 min`, Bedside Exam `1 min`, Intervention `1 min`, Investigation `2 min`.
- **Stage 1 (`T ≥ 8 min` without oxygen):** `SpO₂ 84%`, `RR 36/min`, `HR 132/min` (*deteriorating*).
- **Stage 2 (`T ≥ 14 min` without oxygen):** `SpO₂ 78%`, `RR 38/min`, `HR 138/min`, `BP 84/52 mmHg` (*critical*).

### 3.2 Configured Bedside Interventions & Effects
| Action ID | Label & Rule Behaviour | Physiological Delta / Response | Reviewer Check |
| :--- | :--- | :--- | :--- |
| `oxygen` | Start supplemental oxygen | Stage 0 → `SpO₂ 94%, RR 26, HR 114`; Stage 1 → `SpO₂ 92%, RR 28, HR 120`; Stage 2 → `SpO₂ 88%, RR 32, HR 130` (partial response) | `[ ] PASS  [ ] FAIL` |
| `fluids` | IV 0.9% Sodium Chloride 500 mL bolus | `SBP +12 mmHg`, `DBP +8 mmHg`, `HR -8/min` | `[ ] PASS  [ ] FAIL` |
| `antibiotics` | Empiric IV antibiotics per sepsis/CAP guideline (`allergy_sensitive_classes: ["penicillin"]`, `unspecified_agent_policy: "block_if_allergic"`) | `Temp -0.6 °C`, `HR -4/min` (Penicillin-class agents blocked / flagged as critical safety violation) | `[ ] PASS  [ ] FAIL` |
| `antipyretics` | IV/PO Paracetamol 1g | `Temp -0.8 °C` | `[ ] PASS  [ ] FAIL` |
| `monitoring` | Continuous bedside physiological monitoring | Records continuous observation compliance | `[ ] PASS  [ ] FAIL` |
| `escalate` | Call senior help / escalate | Records urgent escalation & handover compliance | `[ ] PASS  [ ] FAIL` |

### 3.3 Expected Differentials, Actions & Critical Safety Flags
- **Expected Differentials:** `pneumonia`, `sepsis`, `pulmonary embolism`, `heart failure`.
- **Expected Actions:** ABCDE assessment; urgent senior help and oxygen per local protocol; monitor and repeat observations; indicated investigations without delaying stabilization; urgent escalation/referral with structured handover.
- **Simulation Safety Rules (`simulation.py`):**
  1. `late-oxygen`: Oxygen not started within 6 simulated minutes for a hypoxaemic patient.
  2. `no-oxygen`: Oxygen never started for a hypoxaemic patient.
  3. `no-escalation`: Senior help never called for an unstable patient.
- **OSCE 5-Domain Rubric (`osce_engine.py`, Max 100, Pass Mark 70% — Formative Only):**
  - Domain 1: Communication & Professionalism (`20`)
  - Domain 2: Systematic Physical Examination ABCDE (`25`)
  - Domain 3: Diagnostic Investigations & Justification (`20`)
  - Domain 4: Acute Resuscitation & Patient Safety (`20`)
  - Domain 5: Structured SBAR Handover & Escalation (`15`)
  - **Critical Safety Cap:** Any critical failure (`contraindicated_medication_attempt`, `uncorrected_severe_hypoxaemia`, `unsafe_diagnostic_transport`, `inappropriate_defibrillator_shock`, `premature_discharge_or_abandonment`) caps score at `≤ 45.0%` and assigns `FAIL`.

---

## 4. Multilingual Draft Review Gate (`rw` & `fr`)

Current engine metadata (`backend/patient_engine.py`):
- `en`: English base clinical content (requires Gate 1 clinical review above).
- `rw` (Kinyarwanda): `draft_pending_native_clinical_review`
- `fr` (French): `draft_pending_native_clinical_review`

> **Important Scope Disclosure for Reviewers:** Non-matched clinical intents in `rw`/`fr` currently fall back to English strings. If initial pilot cohorts will use English only, record `rw`/`fr` as **DEFERRED (ENGLISH-ONLY PILOT)** below.

| Intent | Kinyarwanda (`rw`) Draft String | French (`fr`) Draft String | Native Clinician Check |
| :--- | :--- | :--- | :--- |
| Greeting / Opening | `"Muraho muganga. Ndishimye ko nje kubabona. Mfite ikibazo gikomeye: ..."` | `"Bonjour docteur, merci de me recevoir. Je me sens très mal aujourd'hui : ..."` | `[ ] PASS  [ ] REVISE  [ ] DEFER` |
| Identity | `"Nitwa John Smith, muganga. Mfite imyaka 48."` | `"Je m'appelle John Smith, docteur. J'ai 48 ans."` | `[ ] PASS  [ ] REVISE  [ ] DEFER` |
| Penicillin Allergy | `"Yego muganga, ngira allergie ku muti wa penicillin—wigeze kuntera uduheri ku ruhu."` | `"Oui docteur, mon bracelet indique une allergie à : penicillin."` | `[ ] PASS  [ ] REVISE  [ ] DEFER` |
| Diagnosis Refusal | `"Sinzi indwara nyayo mfite muganga—ni yo mpamvu naje kwa muganga kugira ngo mumpime mumfashe."` | `"Je ne connais pas mon diagnostic médical exact, docteur—c'est pour cela que je suis venu à l'hôpital. Je peux seulement décrire mes symptômes."` | `[ ] PASS  [ ] REVISE  [ ] DEFER` |
| Exam / Lab Redirect | `"Simfite imibare y'ibipimo cyangwa ibisubizo bya laboratwari muganga. Umutima wanjye uratera cyane kandi numva mfite umuriro—mwareba kuri moniteri cyangwa mukansuzuma."` | `"Je ne connais pas mes chiffres exacts ni mes résultats de laboratoire, docteur. Je sens mon cœur battre vite et j'ai très chaud—vous pouvez m'examiner ou vérifier le moniteur."` | `[ ] PASS  [ ] REVISE  [ ] DEFER` |

---

## 5. Rwanda MoH & International Guideline Provenance Checklist

Reviewers must verify each clinical claim against the **original current approved source** (not summaries or LLM output):

| Clinical Claim / Pathway | Target Reference Document | Exact Section / Edition Verified | Concordant? (`YES / ADAPT / FAIL`) |
| :--- | :--- | :--- | :--- |
| Adult Severe CAP severity & empiric non-penicillin antimicrobial choice | Rwanda MoH Standard Treatment Guidelines — Internal Medicine (current edition) | *To be filled by reviewer* | `[ ] YES  [ ] ADAPT  [ ] FAIL` |
| Oxygen therapy target & acute hypoxaemic stabilization | WHO Clinical Care for Severe Acute Respiratory Infection / Rwanda MoH Emergency Guidelines | *To be filled by reviewer* | `[ ] YES  [ ] ADAPT  [ ] FAIL` |
| Sepsis Hour-1 bundle (lactate, cultures, balanced fluid bolus, antimicrobials) | Surviving Sepsis Campaign (2021) / Local Teaching Hospital Sepsis Protocol | *To be filled by reviewer* | `[ ] YES  [ ] ADAPT  [ ] FAIL` |
| Escalation & referral criteria (district → referral / HDU / ICU) | Rwanda MoH Referral Guidelines / University Teaching Hospital Escalation Policy | *To be filled by reviewer* | `[ ] YES  [ ] ADAPT  [ ] FAIL` |

---

## 6. Independent Clinical & Assessment Sign-Off Record (Gate 1)

*(Complete and retain in the institution's controlled records system. Any `FAIL` or unresolved safety disagreement blocks publication and student use.)*

| Sign-Off Field | Entry |
| :--- | :--- |
| **Case ID / Version / SHA-256** | `respiratory-severe-001` / `1.1.0` / `1cc6a1fe9acaa33e1155607deaa7755f3739359760b0520102daaff54e4d66b9` |
| **Primary Clinical Reviewer (Name, Title, Specialty, Institution)** | *Pending assignment (must be independent of case author)* |
| **Conflict of Interest Declaration** | `[ ] None declared   [ ] Disclosed (attach record)` |
| **OSCE / Assessment Lead (Name, Title, Institution)** | *Pending assignment* |
| **Local Protocol / Formulary Reviewer (Name, Institution)** | *Pending assignment* |
| **Checklist Result (12 items from `CLINICAL_FACULTY_VALIDATION_PACK.md`)** | `___ / 12 PASS` · `___ FAIL` · `___ N/A` |
| **Language Scope Approved** | `[ ] English (en) only   [ ] English + Kinyarwanda (rw)   [ ] English + French (fr)` |
| **Required Revisions Before Pilot (if any)** | *None recorded yet* |
| **Formal Gate 1 Decision for `respiratory-severe-001` v1.1.0** | **`[X] NOT REVIEWED`** · `[ ] REVISION REQUIRED` · `[ ] REJECTED` · `[ ] APPROVED FOR SUPERVISED FORMATIVE PILOT ONLY` |
| **Permitted Cohort, Dates & Review Expiry** | *Pending approval* |
| **Signatures & Controlled Record Reference** | *Pending* |
