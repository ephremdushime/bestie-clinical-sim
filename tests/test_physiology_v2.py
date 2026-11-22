"""Comprehensive unit tests for Physiological Simulation Engine v2 (Part VI Section 8).

Verifies:
- Extended physiological parameters (MAP, GCS, AVPU, CRT, urine output, rhythm, FiO2)
- Intervention parameter bounds validation & proportional titration
- Adverse outcomes (fluid overload pulmonary oedema, severe hypoxaemia, repeated unsafe interventions)
- Termination conditions (cardiopulmonary arrest / Code Blue)
- Reproducible bounded variation seeds
- Authoritative bedside devices: 12-lead ECG, Henderson-Hasselbalch ABG, Biphasic Defibrillator
"""
from __future__ import annotations

import unittest
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import simulation


class TestPhysiologyEngineV2(unittest.TestCase):
    def setUp(self):
        self.scenarios = simulation.load_scenarios()
        self.resp_scn = self.scenarios["respiratory-severe-001"]
        self.stemi_scn = self.scenarios["acs-stemi-001"]
        self.dka_scn = self.scenarios["dka-001"]

    def test_parameter_bounds_validation(self):
        # 1. Oxygen flow & device
        cleaned_oxy = simulation.validate_intervention_parameters(
            "oxygen", {"flow_l_min": 15, "device": "non_rebreather"}
        )
        self.assertEqual(cleaned_oxy["flow_l_min"], 15.0)
        self.assertEqual(cleaned_oxy["device"], "non_rebreather")

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("oxygen", {"flow_l_min": 0.5})

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("oxygen", {"flow_l_min": 75.0})

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("oxygen", {"device": "bicycle_pump"})

        # 2. Fluid volume bounds
        cleaned_fluids = simulation.validate_intervention_parameters("fluids", {"volume_ml": 500})
        self.assertEqual(cleaned_fluids["volume_ml"], 500)

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("fluids", {"volume_ml": 25})

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("fluids", {"volume_ml": 3000})

        # 3. Medication dose bounds
        cleaned_med = simulation.validate_intervention_parameters("aspirin", {"dose_mg": 300})
        self.assertEqual(cleaned_med["dose_mg"], 300.0)

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("aspirin", {"dose_mg": 0})

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.validate_intervention_parameters("aspirin", {"dose_mg": 50000})

    def test_proportional_oxygen_titration(self):
        # Full dose oxygen (15 L/min NRB) achieves full target response
        ev_full = [
            {"type": "sim_intervene", "key": "oxygen", "params": {"flow_l_min": 15.0, "device": "non_rebreather"}}
        ]
        st_full = simulation.replay(self.resp_scn, ev_full)
        cur_full = simulation.current_state(self.resp_scn, st_full)
        self.assertEqual(cur_full["vitals"]["spo2"], 94)
        self.assertEqual(cur_full["vitals"]["rr"], 26)
        self.assertEqual(cur_full["status"], "improving")
        self.assertEqual(cur_full["extended_physiology"]["fio2"], 0.81)

        # Low dose oxygen (2 L/min nasal cannula) gives proportional partial response
        ev_low = [
            {"type": "sim_intervene", "key": "oxygen", "params": {"flow_l_min": 2.0, "device": "nasal_cannula"}}
        ]
        st_low = simulation.replay(self.resp_scn, ev_low)
        cur_low = simulation.current_state(self.resp_scn, st_low)
        # Scaled between baseline 88 and target 94
        self.assertLess(cur_low["vitals"]["spo2"], cur_full["vitals"]["spo2"])
        self.assertGreater(cur_low["vitals"]["spo2"], 88)
        self.assertEqual(cur_low["status"], "partial response")
        self.assertEqual(cur_low["extended_physiology"]["fio2"], 0.29)

    def test_cumulative_fluid_overload_adverse_outcome(self):
        # Give 5 x 500 mL = 2500 mL fluid boluses to a severe pneumonia patient
        events = [
            {"type": "sim_intervene", "key": "fluids", "params": {"volume_ml": 500}}
            for _ in range(5)
        ]
        st = simulation.replay(self.resp_scn, events)
        self.assertEqual(st["cumulative_fluid_ml"], 2500)
        cur = simulation.current_state(self.resp_scn, st)

        adverse_codes = [a["code"] for a in cur["adverse_events"]]
        self.assertIn("fluid_overload_pulmonary_oedema", adverse_codes)
        self.assertEqual(cur["status"], "deteriorating")

    def test_severe_hypoxaemia_and_code_blue_termination(self):
        # 30 chat turns = 15 simulated minutes -> stage 2 critical deterioration (SpO2 80%)
        events = [{"type": "chat", "student_message": f"Q{i}"} for i in range(30)]
        st = simulation.replay(self.resp_scn, events)
        cur = simulation.current_state(self.resp_scn, st)

        adverse_codes = [a["code"] for a in cur["adverse_events"]]
        self.assertIn("severe_hypoxaemic_decompensation", adverse_codes)
        self.assertIn(cur["extended_physiology"]["avpu"], ("Voice", "Pain", "Alert"))

        # Add further deterioration to provoke Code Blue termination (e.g. SpO2 <= 72)
        # Synthesize extreme hypoxia via repeated fluid overload + untreated stage 2
        events.extend([
            {"type": "sim_intervene", "key": "fluids", "params": {"volume_ml": 1000}},
            {"type": "sim_intervene", "key": "fluids", "params": {"volume_ml": 1000}},
            {"type": "sim_intervene", "key": "fluids", "params": {"volume_ml": 1000}},
        ])
        st_crit = simulation.replay(self.resp_scn, events)
        cur_crit = simulation.current_state(self.resp_scn, st_crit)
        self.assertLessEqual(cur_crit["vitals"]["spo2"], 75)
        self.assertEqual(cur_crit["extended_physiology"]["gcs"], 6)
        self.assertEqual(cur_crit["extended_physiology"]["avpu"], "Unresponsive")
        if cur_crit["vitals"]["spo2"] <= 72:
            self.assertTrue(cur_crit["termination_condition"]["terminated"])
            self.assertEqual(cur_crit["termination_condition"]["outcome"], "cardiopulmonary_arrest_code_blue")

    def test_reproducible_variation_seeds(self):
        base = self.resp_scn["baseline"]
        case_id = self.resp_scn["case_id"]

        # Null or empty seed leaves vitals untouched
        v_none = simulation.apply_variation_seed(base, case_id, None)
        self.assertEqual(v_none, base)
        v_empty = simulation.apply_variation_seed(base, case_id, "   ")
        self.assertEqual(v_empty, base)

        # Fixed seed produces deterministic, reproducible variations within bounds
        seed_a1 = simulation.apply_variation_seed(base, case_id, "osce-seed-alpha")
        seed_a2 = simulation.apply_variation_seed(base, case_id, "osce-seed-alpha")
        self.assertEqual(seed_a1, seed_a2)

        # Bounded variations (-2..+2 HR, -1..+1 RR, -2..+2 SBP, -1..+1 DBP, -0.2..+0.2 Temp)
        self.assertLessEqual(abs(seed_a1["hr"] - base["hr"]), 2)
        self.assertLessEqual(abs(seed_a1["rr"] - base["rr"]), 1)
        self.assertLessEqual(abs(seed_a1["sbp"] - base["sbp"]), 2)
        self.assertLessEqual(abs(seed_a1["dbp"] - base["dbp"]), 1)
        self.assertLessEqual(abs(round(seed_a1["temp"] - base["temp"], 2)), 0.2)

        # Different seed generates different variation
        seed_b = simulation.apply_variation_seed(base, case_id, "osce-seed-beta")
        # Ensure at least one vital parameter differs between distinct seeds
        self.assertNotEqual(seed_a1, seed_b)

    def test_bedside_12_lead_ecg_acquisition(self):
        # 1. STEMI case (acs-stemi-001)
        st_stemi = simulation.replay(self.stemi_scn, [])
        ecg_stemi = simulation.acquire_ecg_12_lead(self.stemi_scn, st_stemi)
        self.assertEqual(ecg_stemi["device"], "12_lead_ecg")
        self.assertTrue(ecg_stemi["urgent_action_indicated"])
        self.assertIn("STEMI", ecg_stemi["clinical_interpretation"])
        self.assertIn("ST-segment elevation in V1–V4", ecg_stemi["st_segment_findings"])

        # 2. DKA hyperkalaemic T-wave peaking (dka-001)
        st_dka = simulation.replay(self.dka_scn, [])
        ecg_dka = simulation.acquire_ecg_12_lead(self.dka_scn, st_dka)
        self.assertTrue(ecg_dka["urgent_action_indicated"])
        self.assertIn("hyperkalaemic T-wave peaking", ecg_dka["clinical_interpretation"])
        self.assertEqual(ecg_dka["intervals_ms"]["qtc_ms"], 452)

        # 3. Severe pneumonia right atrial strain (respiratory-severe-001)
        st_resp = simulation.replay(self.resp_scn, [])
        ecg_resp = simulation.acquire_ecg_12_lead(self.resp_scn, st_resp)
        self.assertFalse(ecg_resp["urgent_action_indicated"])
        self.assertIn("P-pulmonale", ecg_resp["clinical_interpretation"])
        self.assertIn("+95°", ecg_resp["axis"])

    def test_bedside_abg_panel_analysis(self):
        # 1. DKA metabolic acidosis with Kussmaul respiratory compensation
        st_dka = simulation.replay(self.dka_scn, [])
        abg_dka = simulation.analyze_abg_panel(self.dka_scn, st_dka)
        self.assertEqual(abg_dka["device"], "abg_analyzer")
        self.assertLess(abg_dka["ph"], 7.30)
        self.assertLess(abg_dka["hco3_mmol_l"], 15.0)
        self.assertLess(abg_dka["paco2_mmhg"], 35.0)  # compensatory hyperventilation
        self.assertIn("High-anion-gap metabolic acidosis", abg_dka["primary_disorder"])

        # 2. Respiratory failure hypoxaemia & P/F ratio
        st_resp = simulation.replay(self.resp_scn, [])
        abg_resp = simulation.analyze_abg_panel(self.resp_scn, st_resp)
        self.assertLess(abg_resp["pao2_mmhg"], 80.0)
        self.assertIn("hypoxaemic respiratory failure", abg_resp["primary_disorder"].lower())

        # With 15 L/min oxygen (FiO2 0.81), P/F ratio reflects severe oxygenation impairment (< 200)
        st_oxy = simulation.replay(self.resp_scn, [{"type": "sim_intervene", "key": "oxygen", "params": {"flow_l_min": 15}}])
        abg_oxy = simulation.analyze_abg_panel(self.resp_scn, st_oxy)
        self.assertLess(abg_oxy["pao2_fio2_ratio"], 200)
        self.assertEqual(abg_oxy["oxygenation_status"], "Severe hypoxaemia (P/F < 200)")

    def test_biphasic_defibrillator_safety_and_actions(self):
        st_resp = simulation.replay(self.resp_scn, [])

        # Rhythm analysis: conscious patient with sinus tachycardia
        analysis = simulation.deliver_defibrillator_action(self.resp_scn, st_resp, action="analyze_rhythm")
        self.assertTrue(analysis["allowed"])
        self.assertFalse(analysis["shock_advised"])
        self.assertIn("No shock advised", analysis["message"])

        # Capacitor charging
        charge = simulation.deliver_defibrillator_action(self.resp_scn, st_resp, action="charge", energy_joules=200)
        self.assertTrue(charge["allowed"])
        self.assertEqual(charge["energy_joules"], 200)

        # Unsafe shock attempt on conscious perfusing rhythm is BLOCKED by ALS safety rule
        shock = simulation.deliver_defibrillator_action(self.resp_scn, st_resp, action="deliver_shock", energy_joules=200)
        self.assertFalse(shock["allowed"])
        self.assertEqual(shock["code"], "non_shockable_rhythm_contraindicated")
        self.assertIn("ALS Safety Block", shock["message"])

        # Energy bounds validation
        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.deliver_defibrillator_action(self.resp_scn, st_resp, action="deliver_shock", energy_joules=10)

        with self.assertRaises(simulation.InvalidInterventionParameters):
            simulation.deliver_defibrillator_action(self.resp_scn, st_resp, action="unknown_action")

    def test_evidence_timeline_captures_equipment_events(self):
        events = [
            {"type": "chat", "student_message": "Hello"},
            {"type": "sim_examine", "key": "measure:all"},
            {"type": "device_ecg_12_lead", "lead_mode": "12_lead_diagnostic"},
            {"type": "device_abg_panel", "sample_type": "arterial"},
            {"type": "sim_intervene", "key": "oxygen", "params": {"flow_l_min": 15}},
            {"type": "device_defibrillator", "action": "analyze_rhythm"},
            {"type": "sim_intervene", "key": "escalate"},
        ]
        ev = simulation.evidence(self.resp_scn, events)
        timeline_types = [t["type"] for t in ev["timeline"]]
        self.assertIn("device_ecg_12_lead", timeline_types)
        self.assertIn("device_abg_panel", timeline_types)
        self.assertIn("device_defibrillator", timeline_types)
        self.assertEqual(ev["final_status"], "improving")


if __name__ == "__main__":
    unittest.main()
