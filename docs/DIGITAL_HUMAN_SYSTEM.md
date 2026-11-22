# Digital Human Patient System (`docs/DIGITAL_HUMAN_SYSTEM.md`)

**Project:** Bestie Virtual Teaching Hospital  
**Phase:** Phase 2 — Digital Human Foundation (Part IV Section 6 & Part VI Section 8.6)  
**Branch:** `feature/virtual-teaching-hospital`  
**Status:** Implemented & Verified (`28/28` frontend unit tests passing)

---

## 1. Architectural Overview & Asset Truth Policy

In accordance with **Part IV Section 6.1** ("Do not describe primitive geometry as a photorealistic human model"), the Digital Human Patient System enforces strict separation between:

1. **Rigged GLB/GLTF Character Mode (`isRiggedGlbAsset: true`, `renderMode: 'rigged_glb_asset'`):**
   - Activated when a licensed, rigged `.glb` or `.gltf` asset is loaded via [`assetLoader.js`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/src/vr/scene/assetLoader.js) or injected into [`DigitalHumanController.loadPatientAppearance()`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/src/vr/digitalHuman/DigitalHumanController.js).
   - Automatically traverses the GLTF scene graph to bind meshes with `morphTargetDictionary` / `morphTargetInfluences` (ARKit / Oculus viseme blendshapes and facial expressions) and initializes a `THREE.AnimationMixer` for named skeletal clips (`cough`, `shiver_rigors`, `pain_wince`, `restlessness`, `weakness_slump`, `reduced_responsiveness`, `recovery_relief`).

2. **Procedural Anatomical Rig Mode (`isRiggedGlbAsset: false`, `renderMode: 'procedural_anatomical_rig'`):**
   - Used whenever no external `.glb` file is present in `public/models/patients/`.
   - Driven by [`patientModel.js`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/src/vr/scene/patientModel.js) (`buildRealisticPatient`), featuring a sculpted cephalometric head mesh, 3D orbital cavities with articulated eyeballs/irises/pupils/eyelids, articulated mandible (`jawGroup`), dynamic 1024×1024 canvas physiological facial shader textures (cyanosis, diaphoresis, malar flush, shock pallor, scleral icterus, inhalation soot), thoracic respiratory excursion, JVP and radial pulse oscillations, and anatomical auscultation/palpation landmarks.
   - Truthfully reports `isRiggedGlbAsset: false` in all telemetry snapshots.

---

## 2. `DigitalHumanController` Interface Contract (Section 6.3)

Implemented in [`src/vr/digitalHuman/DigitalHumanController.js`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/src/vr/digitalHuman/DigitalHumanController.js) and automatically attached as `patient.controller` on every instance returned by `buildRealisticPatient()`:

| Method | Signature | Behavior |
|---|---|---|
| `loadPatientAppearance` | `async loadPatientAppearance(appearanceId, options)` | Resolves profile from `PATIENT_APPEARANCE_LIBRARY`, applies demographic phenotype, age-appropriate body scale (`infant` 0.48×, `young_child` 0.60×, `adult` 1.0×, `frail_older_adult` 0.93×), pathology overlay, optional GLB asset binding, and baseline posture/emotion/breathing. |
| `setExpression` | `setExpression(expression)` | Supports `neutral`, `pain_grimace`, `dyspnoeic_gasp`, `anxious_frown`, `fatigued_droop`, `confused_gaze`, `relieved_calm`. Updates GLB morph targets (`expr_<name>`) and procedural lid squint, brow furrow, and jaw tension. |
| `setGaze` | `setGaze(target)` | Supports presets (`'student'`, `'monitor'`, `'away'`, `'down'`, `'closed'`) or custom `{ x, y, eyesClosed }` coordinates, rotating 3D eyeballs and subtle head yaw. |
| `setEmotion` | `setEmotion(emotion)` | Implements Section 7.5 controlled emotions (`calm`, `anxious`, `afraid`, `irritated`, `confused`, `in_pain`, `distressed`, `relieved`), coordinating expression, gaze target, and restlessness. |
| `setSpeechAnimation` | `setSpeechAnimation(isSpeaking, { viseme, amplitude })` | Synchronizes jaw drop and viseme blendshape weights (`sil`, `aa`, `E`, `I`, `O`, `U`, `PP`, `FF`, `TH`, `DD`, `kk`, `CH`, `SS`, `nn`, `RR`) with spoken dialogue. |
| `setBreathingPattern` | `setBreathingPattern(pattern, { respiratoryRate, distress })` | Supports `normal_vesicular`, `tachypnoeic_distress`, `kussmaul_deep`, `shallow_guarded`, `laboured_orthopnoeic`, `slow_depressed`. |
| `setPosture` | `setPosture(posture)` | Supports `sitting_upright`, `leaning_forward`, `semi_recumbent`, `supine_flat`, `guarded_flexed`. |
| `playClinicalReaction` | `playClinicalReaction(reaction)` | Triggers discrete clinical reactions and examination compliance manoeuvres: `cough`, `shiver_rigors`, `pain_wince`, `restlessness`, `weakness_slump`, `reduced_responsiveness`, `recovery_relief`, `deep_breath`, `open_mouth`, `pupillary_constriction`. |
| `syncFromPhysiologyState` | `syncFromPhysiologyState(simState, caseContext)` | Deterministically maps authoritative backend vital signs (`hr`, `rr`, `spo2`, `temp`, `sbp`) and `done_interventions` to visual signs and animations (Section 8.6). |

---

## 3. Configurable Patient Library (Section 6.4)

Defined in [`src/vr/digitalHuman/patientProfiles.js`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/src/vr/digitalHuman/patientProfiles.js) (`PATIENT_APPEARANCE_LIBRARY`) covering all 12 built-in clinical scenarios:

- **`malaria-001` (Aline Mukamana, 24y Female):** Fitzpatrick V (`black-female`), febrile rigors, scleral icterus, fatigued febrile voice profile, `['en', 'rw', 'fr']`.
- **`respiratory-severe-001` (John Smith, 58y Male):** Fitzpatrick V–VI (`black-male`), leaning-forward orthopnoeic posture, tachypnoeic distress, breathless hoarse voice profile.
- **`burn-001` (Eric Ndayisaba, 31y Male):** Fitzpatrick V–VI (`black-male`), inhalation soot and partial-thickness burn overlays, laboured breathing, hoarse stridor voice profile.
- **`trauma-001` (Patrick Habimana, 29y Male):** Fitzpatrick V–VI (`black-male`), supine flat spinal precautions, thoracic contusion/laceration/pelvic binder, shock pallor.
- **`pregnancy-001` (Claudine Uwase, 27y Female):** Fitzpatrick V (`black-female`), third-trimester gravid scale, anxious hypertensive presentation.
- **`pediatric-001` (Kevin Mugisha, 3y Male Child):** Pediatric toddler proportions (`0.60` scale), tachypnoeic respiratory distress, pediatric voice profile.
- **`acs-stemi-001` (Jean-Paul Karemera, 56y Male):** Fitzpatrick II–III (`white-male`), clenched diaphoretic pain grimace, shallow guarded breathing.
- **`dka-001` (Diane Ingabire, 22y Female):** Fitzpatrick V (`black-female`), dehydrated ectomorphic scale, deep acidotic `kussmaul_deep` breathing, confused emotion.
- **`peds-dehydration-001` (Léo Niyonzima, 14m Male Infant):** Pediatric infant proportions (`0.48` scale), supine lethargic posture, tachypnoeic distress.
- **`pph-001` (Solange Mukeshimana, 31y Female):** Fitzpatrick V (`black-female`), supine hypovolaemic shock pallor, tachypnoeic distress.
- **`surgical-abdomen-001` (Emmanuel Bizimana, 48y Male):** Fitzpatrick II–III (`white-male`), `guarded_flexed` peritonitic posture, `shallow_guarded` breathing.
- **`sepsis-urosepsis-001` (Beatrice Nyirahabimana, 68y Female):** Fitzpatrick II (`white-female`), frail older adult scale (`0.93`), delirious `confused_gaze`, febrile tachypnoea.

---

## 4. Deterministic Physiology-to-Animation Synchronization (Section 8.6)

`DigitalHumanController.syncFromPhysiologyState(simState)` guarantees that the 3D patient never contradicts the bedside vital-sign monitor:

1. **Hypoxaemia & Oxygen Therapy (`SpO2`):**
   - `SpO2 < 92%` induces progressive central/peripheral cyanosis (`(92 - SpO2) / 12`, clamped `[0, 1]`).
   - Applying `oxygen` intervention and restoring `SpO2 >= 92%` clears cyanosis to `0.0` and displays the 3D non-rebreather oxygen mask.
2. **Pyrexia & Rigors (`Temp`):**
   - `Temp >= 38.0 °C` drives forehead diaphoresis (`0.35 + (Temp - 38.0) * 0.45`) and malar flush.
   - `Temp >= 38.8 °C` activates 8–10 Hz high-frequency febrile rigors (`rigorsActive: true`) until antipyretic, antimalarial, or antibiotic therapy is administered.
3. **Haemodynamic Shock (`SBP` & `HR`):**
   - `SBP < 95 mmHg` drives progressive vasoconstrictive shock pallor (`(95 - SBP) / 30`).
   - `HR` directly sets the radial artery pulse wave frequency (`pulseBpm`).
4. **Respiratory Mechanics (`RR` & Acidosis):**
   - `caseId === 'dka-001'` with `RR >= 24` activates `kussmaul_deep` hyperpnoea (`deepBreathFactor: 1.45`).
   - `RR >= 28` or `SpO2 < 90%` activates `tachypnoeic_distress` with accessory muscle chest heave.
   - Stabilization (`SpO2 >= 95%`, `RR <= 22`, `SBP >= 100`) transitions the patient to `normal_vesicular` breathing and `relieved` emotion.
