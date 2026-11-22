# Physiological Simulation Engine v2 (Part VI Section 8)

## 1. Overview and Core Philosophy
The **Physiological Simulation Engine v2** (`ENGINE_VERSION = "2.0.0"`) delivers deterministic, medically sound patient state transitions across desktop web and Meta Quest VR. In strict compliance with the **Master Engineering Protocol**, patient physiology is grounded in verifiable clinical truth and deterministic rules—**Generative AI never generates or alters patient vitals, telemetry, or clinical outcomes**.

State is **replayed** from the append-only encounter ledger (`encounter_events`). Simulated time advances deterministically per clinical action (chat turn: 0.5 min; physical exam or device acquisition: 1.0 min; investigation: 2.0 min; intervention: 1.0 min). Outcomes are fully reproducible and auditable.

---

## 2. Extended Physiological State Schema
The simulation engine tracks core vital signs alongside continuous extended hemodynamic, neurological, and metabolic parameters:

| Parameter | Unit / Type | Clinical Derivation & Range |
| :--- | :--- | :--- |
| `sbp`, `dbp` | mmHg | Systolic / Diastolic arterial pressure |
| `map_mmhg` | mmHg | Mean Arterial Pressure: $DBP + \frac{SBP - DBP}{3}$ |
| `hr` | beats/min | Heart rate (40–210 bpm) |
| `rr` | breaths/min | Respiratory rate (8–65 /min) |
| `spo2` | % | Arterial oxygen saturation (60–100%) |
| `temp` | °C | Core body temperature (35.0–42.0 °C) |
| `fio2` | decimal | Fraction of inspired oxygen ($0.21$ room air up to $0.85$ on high flow) |
| `gcs` | integer (3–15) | Glasgow Coma Scale (derived from hypoxia, perfusion, shock, metabolic status) |
| `avpu` | enum | Alert ($\ge 14$), Voice ($11–13$), Pain ($7–10$), Unresponsive ($< 7$) |
| `crt_seconds`| seconds | Capillary Refill Time (hemodynamic perfusion proxy, 1.2–6.0s) |
| `urine_output_ml_hr` | mL/hr | Renal perfusion index: $\max(5, \text{round}((MAP - 45) \times 1.1))$ |
| `rhythm` | string | Cardiac rhythm (e.g., `normal_sinus_rhythm`, `sinus_tachycardia`, `st_elevation_anterior`, `pulseless_electrical_activity`) |
| `cumulative_fluid_ml` | mL | Sum of crystalloid boluses administered during encounter |

---

## 3. Intervention Parameter Validation & Proportional Titration
Interventions accept validated quantitative clinical parameters rather than generic binary flags:
- **Supplemental Oxygen (`oxygen`)**:
  - `flow_l_min`: Validated float between `1.0` and `60.0` L/min (rejects out-of-range values with HTTP 422).
  - `device`: Validated delivery interface (`nasal_cannula`, `simple_mask`, `venturi_mask`, `non_rebreather`, `hfnc`, `bvm`).
  - Proportional titration: FiO2 scales dynamically ($0.21 + \text{flow} \times 0.04$). Low-flow delivery (e.g. 2 L/min nasal cannula) yields partial saturation improvement; target saturation requires guideline-directed flow (e.g., 15 L/min NRB).
- **Intravenous Fluid Resuscitation (`fluids`)**:
  - `volume_ml`: Validated integer between `50` and `2000` mL per bolus.
  - Cumulative tracking: Successive fluid boluses increment `cumulative_fluid_ml`.
- **Medications (`dose_mg`)**:
  - Validated numeric dose between `0.01` and `10000` mg.

---

## 4. Adverse Outcomes & Termination Conditions
The engine enforces physiological accountability for omitted or inappropriate management:
- **Iatrogenic Fluid Overload**:
  - When `cumulative_fluid_ml > 2000` mL in patients with impaired cardiopulmonary reserve (`respiratory-severe-001`, `acs-stemi-001`, `pregnancy-001`), the engine triggers `fluid_overload_pulmonary_oedema`. Vitals show worsening tachypnoea (+6 /min) and desaturation (-5%), and status transitions to `deteriorating`.
- **Severe Hypoxaemic Decompensation**:
  - Unresuscitated hypoxia ($\text{SpO}_2 \le 80\%$) generates `severe_hypoxaemic_decompensation`, lowering GCS and transitioning AVPU from Alert to Voice/Pain.
- **Repeated Unsafe Interventions**:
  - Attempting $\ge 3$ contraindicated or rejected interventions flags `repeated_unsafe_interventions` in the debrief ledger.
- **Cardiopulmonary Arrest (Code Blue Termination)**:
  - Extreme hypoxia ($\text{SpO}_2 \le 72\%$) or profound refractory hypotension ($\text{SBP} \le 55$ mmHg) triggers clinical termination with `outcome: "cardiopulmonary_arrest_code_blue"`. Rhythm shifts to `pulseless_electrical_activity`.

---

## 5. Bounded Reproducible Variation Seeds
For repeat OSCE practice and high-stakes examination security, the engine provides `apply_variation_seed(vitals, case_id, seed)`:
- Computes SHA-256 digest of `f"{case_id}:{seed}"`.
- Extracts deterministic, bounded offsets:
  - Heart rate: $-2 \dots +2$ bpm
  - Respiratory rate: $-1 \dots +1$ /min
  - Systolic blood pressure: $-2 \dots +2$ mmHg
  - Diastolic blood pressure: $-1 \dots +1$ mmHg
  - Temperature: $-0.2 \dots +0.2$ °C
- Guarantees identical baseline state across identical seeds, distinct subtle variations across different seeds, and zero deviation when seed is unset.

---

## 6. Authoritative Bedside Equipment Simulation

### A. 12-Lead Diagnostic ECG (`POST /api/sessions/{sid}/devices/ecg`)
Generates clinical electrocardiographic intervals and morphological waveforms grounded in scenario pathology:
- **`acs-stemi-001`**: Acute anterior STEMI (LAD occlusion) with marked 3.5 mm convex ST-elevation in V1–V4, reciprocal ST depression in II/III/aVF, hyperacute T waves. Flagged `urgent_action_indicated: true`.
- **`dka-001`**: Sinus tachycardia with tall, narrow, symmetrically peaked T waves in V2–V5 reflecting extracellular hyperkalaemia prior to insulin shift; QTc 452 ms.
- **`respiratory-severe-001`**: Rightward axis (+95°) and peaked P waves in lead II (P-pulmonale) reflecting acute right atrial strain from hypoxic pulmonary vasoconstriction; isoelectric ST segments.

### B. Henderson-Hasselbalch ABG Analyzer (`POST /api/sessions/{sid}/devices/abg`)
Computes authentic acid-base equilibria:
$$\text{pH} = 6.1 + \log_{10}\left(\frac{[\text{HCO}_3^-]}{0.03 \times \text{PaCO}_2}\right)$$
$$\text{Base Excess} = (\text{HCO}_3^- - 24.0) + 14.83 \times (\text{pH} - 7.40)$$
$$\text{P/F Ratio} = \frac{\text{PaO}_2}{\text{FiO}_2}$$
- **`dka-001`**: High-anion-gap metabolic acidosis ($\text{pH} < 7.25, [\text{HCO}_3^-] < 12$) with compensatory hyperventilation ($\text{PaCO}_2 < 28$ mmHg, Kussmaul breathing).
- **`respiratory-severe-001`**: Type 1 hypoxaemic respiratory failure ($\text{P/F} < 200$, $\text{PaO}_2 < 75$ mmHg) with mild lactic acidosis.

### C. Biphasic Defibrillator Safety Engine (`POST /api/sessions/{sid}/devices/defibrillator`)
- **`analyze_rhythm`**: Authoritatively detects current cardiac rhythm; returns `shock_advised: false` for perfusing rhythms (sinus rhythm, sinus tachycardia, atrial strain).
- **`charge`**: Arms capacitor to specified energy level ($50–360$ Joules) in synchronous or asynchronous mode.
- **`deliver_shock`**: Enforces strict ALS safety guidelines. Shocks attempted on non-shockable perfusing rhythms are **hard blocked** (HTTP 409), rejected with `rule_id: "als-non-shockable-rhythm-safety"`, and logged as unsafe events on the append-only ledger.

---

## 7. Verification Summary
- **Backend Unit Tests**: `tests/test_simulation.py` (7/7 passed), `tests/test_simulation_integration.py` (1/1 passed), `tests/test_physiology_v2.py` (9/9 passed), `tests/test_physiology_endpoints.py` (3/3 passed). Total: 20/20 passed.
- **Frontend VR Adapter Tests**: `src/vr/clinical/adapter.test.js` (Phase 4 bedside equipment test passed; 30/30 total frontend unit tests passed).
- **Production Build**: `npm run build` completed cleanly in 16.65s.
