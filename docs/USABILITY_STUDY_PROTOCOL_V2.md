# Bestie Virtual Teaching Hospital — Usability Study Protocol & Evaluation Framework (v2.0)
## Part VIII Section 13: Mixed-Methods Usability, Cognitive Load, and Ergonomic Study Protocol

**Document Date:** 2026-11-22  
**Branch:** `feature/virtual-teaching-hospital`  
**Protocol Section:** Part VIII Section 13 (Phase 9)  
**Study Scope:** Pre-Pilot & Multi-Center Formative Educational Usability Evaluation  

---

## 1. Study Purpose & Primary Research Objectives

The Bestie Virtual Teaching Hospital Usability Study Protocol evaluates the usability, cognitive ergonomics, spatial immersion, and educational efficacy of the virtual simulation platform across three primary target user personas:
1. **Clinical Usability:** Quantify user interface satisfaction using the standardized 10-item **System Usability Scale (SUS)**, with an institutional acceptance target of $\text{SUS} \ge 80.0$ (corresponding to Grade A "Excellent" usability).
2. **Cognitive Load & Mental Ergonomics:** Assess cognitive workload during high-acuity emergency simulations using the **NASA Task Load Index (NASA-TLX)** to ensure technical complexity does not distract from clinical decision-making.
3. **Presence & Simulation Realism:** Measure immersive engagement and ecological validity using an adapted **Witmer-Singer Presence Questionnaire (PQ)** evaluating anatomical rig responsiveness, Philips telemetry tone modulation, and spatialized HRTF stethoscope auscultation.
4. **Physical Ergonomics & Hardware Comfort:** Evaluate motion tolerance, snap-turn efficacy, and seated/wheelchair height calibration on the Meta Quest 3 standalone HMD using the **Simulator Sickness Questionnaire (SSQ)**.

---

## 2. Tri-Persona Cohort Sampling & User Journeys

The evaluation cohort consists of $N = 36$ participants stratified equally across three clinical personas at participating university teaching hospitals:

| Persona Cohort | Sample Size | Academic / Clinical Background | Primary Simulated Evaluation Journey |
| :--- | :--- | :--- | :--- |
| **Cohort A: Medical Students** | $N = 18$ | Clinical-year medical students (Years 4–5) | **10-Minute Formative OSCE Station:** History disclosure across 5 tiers, ABCDE examination, diagnostic order submission, and feedback review. |
| **Cohort B: Resident Doctors** | $N = 12$ | Junior doctors / Emergency medicine residents (PGY 1–3) | **High-Acuity Resuscitation Scenario:** Parameterized oxygen titration, IV fluid resuscitation, eMAR prescribing, and SBAR inter-department transfer. |
| **Cohort C: Faculty Educators** | $N = 6$ | Senior clinical professors & OSCE examiners | **Educator Platform Journey:** Live observer telemetry inspection, evidence rubric moderation, critical safety error override, and certified portfolio export. |

---

## 3. Standardized Measurement Instruments

### 1. System Usability Scale (SUS)
Administered immediately following completion of the simulation journey. Consists of 10 alternating positive and negative statements evaluated on a 5-point Likert scale (1 = Strongly Disagree to 5 = Strongly Agree):
1. *I think that I would like to use Bestie Virtual Teaching Hospital frequently.*
2. *I found the virtual simulation unnecessarily complex.*
3. *I thought the interface was easy to use.*
4. *I think that I would need the support of a technical person to be able to use this system.*
5. *I found the various functions in this simulation were well integrated.*
6. *I thought there was too much inconsistency in this system.*
7. *I would imagine that most clinical learners would learn to use this system very quickly.*
8. *I found the system very cumbersome to use.*
9. *I felt very confident using the virtual clinical bay.*
10. *I needed to learn a lot of things before I could get going with this simulation.*

$$\text{SUS Score} = 2.5 \times \left( \sum_{i \in \text{odd}} (R_i - 1) + \sum_{j \in \text{even}} (5 - R_j) \right)$$
- **Target Acceptance Benchmark:** $\text{SUS} \ge 80.0$ ($95\%\text{ CI } [76.5, 84.5]$).

---

### 2. NASA Task Load Index (NASA-TLX)
Evaluates workload distribution across 6 weighted sub-scales ($0 - 100$ point visual analogue scale):
- **Mental Demand:** How much mental and perceptual activity was required (e.g., clinical reasoning, differential formulation)?
- **Physical Demand:** How much physical activity was required (e.g., reaching for equipment, controller manipulation)?
- **Temporal Demand:** Did you feel hurried or rushed by the patient’s clinical deterioration?
- **Performance:** How successful do you think you were in stabilizing the patient?
- **Effort:** How hard did you have to work to achieve your level of performance?
- **Frustration:** How insecure, discouraged, irritated, or stressed did you feel versus content and relaxed?
- **Ergonomic Target:** Low-to-moderate physical demand ($< 30$), low frustration ($< 25$), and moderate-to-high mental demand ($55 - 75$, representing appropriate clinical challenge without interface-induced extraneous load).

---

### 3. Simulation Realism & Presence Assessment
Evaluates immersive Fidelity across four clinical pillars on a 7-point Likert scale:
1. **Physiological Responsiveness:** Did the patient’s vitals and appearance (cyanosis, work of breathing, sweating) react realistically to clinical interventions?
2. **Acoustic Verisimilitude:** Was the spatial HRTF stethoscope auscultation (crackles, heart murmurs) and pitch-modulated telemetry tone clinically authentic?
3. **Diagnostic Validity:** Were the 12-lead ECG, ABG analyzer, and PACS radiological findings realistic and interpretable?
4. **Dialogue Coherence:** Was the standardized patient’s voice response natural and grounded in the clinical scenario?

---

### 4. Hardware Comfort & Simulator Sickness Questionnaire (SSQ)
Evaluates virtual reality ergonomics pre- and post-session (20 minutes exposure on Meta Quest 3):
- **Nausea Subscale:** General discomfort, increased salivation, sweating, nausea, stomach awareness.
- **Oculomotor Subscale:** Eyestrain, difficulty focusing, blurred vision, headache.
- **Disorientation Subscale:** Dizziness with eyes open/closed, vertigo.
- **Comfort Intervention Efficacy:** Comparison between snap turning ($45^\circ$) versus smooth turning, comfort vignette enabled versus disabled, and standing mode versus seated wheelchair mode with height calibration ($1.25\text{ m}$).
- **Acceptance Criterion:** Total SSQ score $< 15.0$ (minimal to negligible symptoms).

---

## 4. Evaluation Procedure & Session Runbook

1. **Pre-Session Briefing (5 minutes):**
   - Learner informed consent, study confidentiality, and voluntary participation agreement.
   - Familiarization with the hardware (Meta Quest 3 or desktop browser) and accessibility controls (`WASD`, `1-5`, `T`, `C`, `P`, `A`).
2. **Clinical Simulation Encounter (15 minutes):**
   - Learner launched into designated clinical scenario (e.g. `respiratory-severe-001` or `trauma-001`).
   - Learner performs history taking, bedside examination, diagnostic ordering, therapeutic intervention, and SBAR handover.
   - Real-time in-app profiler logs rendering frame stability ($\ge 72\text{ FPS}$) and latency.
3. **Post-Session Psychometric Surveys (10 minutes):**
   - Immediate digital administration of SUS, NASA-TLX, PQ, and SSQ instruments.
4. **Debriefing & Semi-Structured Qualitative Interview (10 minutes):**
   - Exploration of friction points, navigation confusion, or communication barriers.

---

## 5. Statistical Analysis & Reporting Standards

- Quantitative questionnaire scores analyzed using descriptive statistics (Mean, Median, Standard Deviation, Interquartile Range).
- Subgroup comparisons (e.g. desktop vs standalone VR; medical students vs residents) conducted using two-tailed Mann-Whitney $U$ tests or Wilcoxon signed-rank tests ($\alpha = 0.05$).
- Qualitative interview audio transcribed and analyzed via inductive thematic analysis.
- Final study results compiled into formal Institutional Review Board (IRB) and educational committee reports.
