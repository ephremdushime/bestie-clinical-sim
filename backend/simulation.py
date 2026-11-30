"""Deterministic patient-state & physiological simulation engine v2 (stdlib only).

Clinical content lives in backend/scenarios/*.json; this module holds rules only.
State is *replayed* from the session's append-only event log, so it is auditable,
reproducible and cannot drift between clients. Simulated time advances by fixed
minutes per student action (no wall-clock), so outcomes are explainable and testable.
Generative AI never touches vitals, findings or consequences.

Phase 4 capabilities (Part VI Section 8):
- Extended physiological parameters (MAP, GCS, AVPU, CRT, urine output, cardiac rhythm, FiO2)
- Intervention parameter/dose bounds validation & proportional titration (oxygen flow L/min, IV fluid volume mL)
- Adverse outcomes (fluid overload pulmonary oedema, severe hypoxaemic decompensation) & termination conditions
- Reproducible variation seeds (`apply_variation_seed`)
- Authoritative bedside equipment simulation: 12-lead ECG, Henderson-Hasselbalch ABG analyser, Biphasic Defibrillator
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

ENGINE_VERSION = "2.0.0"
SCENARIO_DIR = Path(__file__).resolve().parent / "scenarios"
SIM_EVENT_TYPES = (
    "sim_examine",
    "sim_intervene",
    "device_ecg_12_lead",
    "device_abg_panel",
    "device_defibrillator",
)
_SCENARIOS_CACHE: dict[str, dict] | None = None


class Unsupported(ValueError):
    pass


class InvalidInterventionParameters(ValueError):
    pass


def load_scenarios(directory: Path = SCENARIO_DIR) -> dict:
    global _SCENARIOS_CACHE
    if directory == SCENARIO_DIR and _SCENARIOS_CACHE is not None:
        return _SCENARIOS_CACHE
    out = {}
    for p in sorted(directory.glob("*.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        if s.get("case_id"):
            out[s["case_id"]] = s
    if directory == SCENARIO_DIR:
        _SCENARIOS_CACHE = out
    return out


def _minutes(scn: dict, event: dict) -> float:
    m = scn["action_minutes"]
    t = event.get("type")
    if t == "chat":
        return m["chat"]
    if t == "investigation":
        return m["investigation"]
    if t in ("sim_examine", "device_ecg_12_lead", "device_abg_panel"):
        return m["examine"]
    if t in ("sim_intervene", "device_defibrillator"):
        return m["intervene"]
    return 0.0


def validate_intervention_parameters(key: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate optional dose/device parameters for clinical interventions (Section 8.2)."""
    if not params:
        return {}
    if not isinstance(params, dict):
        raise InvalidInterventionParameters("Intervention parameters must be a JSON object.")

    cleaned: dict[str, Any] = {}
    if key == "oxygen":
        if "flow_l_min" in params and params["flow_l_min"] is not None:
            try:
                flow = float(params["flow_l_min"])
            except (TypeError, ValueError) as exc:
                raise InvalidInterventionParameters("Oxygen flow_l_min must be numeric.") from exc
            if flow < 1.0 or flow > 60.0:
                raise InvalidInterventionParameters("Oxygen flow_l_min must be between 1.0 and 60.0 L/min.")
            cleaned["flow_l_min"] = flow
        if "device" in params and params["device"] is not None:
            dev = str(params["device"]).strip().lower()
            allowed_devs = {"nasal_cannula", "simple_mask", "venturi_mask", "non_rebreather", "hfnc", "bvm"}
            if dev not in allowed_devs:
                raise InvalidInterventionParameters(f"Unsupported oxygen delivery device '{dev}'.")
            cleaned["device"] = dev

    elif key == "fluids":
        if "volume_ml" in params and params["volume_ml"] is not None:
            try:
                vol = int(params["volume_ml"])
            except (TypeError, ValueError) as exc:
                raise InvalidInterventionParameters("Fluid bolus volume_ml must be an integer.") from exc
            if vol < 50 or vol > 2000:
                raise InvalidInterventionParameters("Single IV fluid bolus volume_ml must be between 50 and 2000 mL.")
            cleaned["volume_ml"] = vol

    elif "dose_mg" in params and params["dose_mg"] is not None:
        try:
            dose = float(params["dose_mg"])
        except (TypeError, ValueError) as exc:
            raise InvalidInterventionParameters("Medication dose_mg must be numeric.") from exc
        if dose <= 0 or dose > 10000:
            raise InvalidInterventionParameters("Medication dose_mg must be between 0.01 and 10000 mg.")
        cleaned["dose_mg"] = dose

    return cleaned


def apply_variation_seed(vitals: dict[str, Any], case_id: str, variation_seed: str | None) -> dict[str, Any]:
    """Deterministically apply bounded physiological variation for repeat practice sessions (Section 8.4)."""
    if not variation_seed or not str(variation_seed).strip():
        return dict(vitals)
    digest = hashlib.sha256(f"{case_id}:{str(variation_seed).strip()}".encode("utf-8")).digest()
    hr_jitter = (digest[0] % 5) - 2       # -2..+2 bpm
    rr_jitter = (digest[1] % 3) - 1       # -1..+1 /min
    sbp_jitter = (digest[2] % 5) - 2      # -2..+2 mmHg
    dbp_jitter = (digest[3] % 3) - 1      # -1..+1 mmHg
    temp_jitter = ((digest[4] % 5) - 2) * 0.1  # -0.2..+0.2 C

    out = dict(vitals)
    if "hr" in out:
        out["hr"] = max(40, min(210, int(out["hr"]) + hr_jitter))
    if "rr" in out:
        out["rr"] = max(8, min(65, int(out["rr"]) + rr_jitter))
    if "sbp" in out:
        out["sbp"] = max(55, min(230, int(out["sbp"]) + sbp_jitter))
    if "dbp" in out:
        out["dbp"] = max(35, min(145, int(out["dbp"]) + dbp_jitter))
    if "temp" in out:
        out["temp"] = round(max(35.0, min(42.0, float(out["temp"]) + temp_jitter)), 1)
    return out


def replay(scn: dict, events: list, variation_seed: str | None = None) -> dict:
    """Walk the event log and return the clock, completed interventions, parameters, and safety counts."""
    clock = 0.0
    done: dict[str, float] = {}
    stage_at: dict[str, int] = {}
    params_by_key: dict[str, dict[str, Any]] = {}
    cumulative_fluid_ml = 0
    rejected_count = 0
    equipment_events: list[dict[str, Any]] = []
    seed = variation_seed

    for e in events or []:
        t = e.get("type")
        if t == "session_started" and not seed and e.get("variation_seed"):
            seed = str(e["variation_seed"])
        elif t == "sim_intervene" and e.get("key") in scn["interventions"]:
            k = e["key"]
            ev_params = e.get("params") if isinstance(e.get("params"), dict) else {}
            if k not in done:
                done[k] = clock
                stage_at[k] = _stage(scn, clock, done.get("oxygen") if k != "oxygen" else None)
                params_by_key[k] = ev_params
            else:
                # Update latest titrated parameters (e.g. oxygen flow titration or repeat fluid bolus)
                params_by_key[k] = {**params_by_key.get(k, {}), **ev_params}
            if k == "fluids":
                cumulative_fluid_ml += int(ev_params.get("volume_ml", 500))
        elif t == "sim_intervene_rejected":
            rejected_count += 1
        elif t in ("device_ecg_12_lead", "device_abg_panel", "device_defibrillator"):
            equipment_events.append({"sim_minute": round(clock, 2), **e})
        clock += _minutes(scn, e)

    return {
        "clock": round(clock, 2),
        "done": done,
        "stage_at": stage_at,
        "params": params_by_key,
        "cumulative_fluid_ml": cumulative_fluid_ml,
        "rejected_count": rejected_count,
        "equipment_events": equipment_events,
        "variation_seed": seed,
    }


def _stage(scn: dict, t: float, oxygen_at: float | None) -> int:
    limit = t if oxygen_at is None else min(t, oxygen_at)
    stage = 0
    for d in scn["deterioration"]:
        if limit >= d["at_minute"]:
            stage = d["stage"]
    return stage


def _derive_extended_physiology(
    scn: dict,
    vitals: dict[str, Any],
    st: dict[str, Any],
    status_label: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any] | None]:
    """Compute extended physiological parameters, adverse events, and termination conditions."""
    case_id = str(scn.get("case_id") or "")
    sbp = int(vitals.get("sbp", 110))
    dbp = int(vitals.get("dbp", 70))
    hr = int(vitals.get("hr", 90))
    rr = int(vitals.get("rr", 18))
    spo2 = int(vitals.get("spo2", 96))

    map_mmhg = round(dbp + (sbp - dbp) / 3)

    # Oxygen FiO2 calculation
    oxy_params = (st.get("params") or {}).get("oxygen") or {}
    if "oxygen" in st.get("done", {}):
        flow = float(oxy_params.get("flow_l_min", 15.0))
        fio2 = min(0.85, round(0.21 + flow * 0.04, 2))
    else:
        fio2 = 0.21

    # GCS (3..15) and AVPU derivation
    gcs = 15
    if case_id in ("dka-001", "sepsis-urosepsis-001", "malaria-001") and status_label not in ("improving", "stabilizing"):
        gcs = 14
    if spo2 < 85 or sbp < 80:
        gcs = min(gcs, 12)
    if spo2 <= 75 or sbp <= 60:
        gcs = 6

    if gcs >= 14:
        avpu = "Alert"
    elif gcs >= 11:
        avpu = "Voice"
    elif gcs >= 7:
        avpu = "Pain"
    else:
        avpu = "Unresponsive"

    crt_seconds = round(max(1.2, 1.5 + max(0, (100 - sbp) * 0.05) + max(0, (hr - 100) * 0.015)), 1)
    urine_output_ml_hr = max(5, round((map_mmhg - 45) * 1.1))

    if spo2 <= 72 or sbp <= 55:
        rhythm = "pulseless_electrical_activity"
    elif case_id == "acs-stemi-001":
        rhythm = "st_elevation_anterior"
    elif hr > 100:
        rhythm = "sinus_tachycardia"
    elif hr < 60:
        rhythm = "sinus_bradycardia"
    else:
        rhythm = "normal_sinus_rhythm"

    adverse_events: list[dict[str, Any]] = []
    cumulative_fluid = int(st.get("cumulative_fluid_ml", 0))
    if cumulative_fluid > 2000 and case_id in ("respiratory-severe-001", "acs-stemi-001", "pregnancy-001"):
        adverse_events.append(
            {
                "code": "fluid_overload_pulmonary_oedema",
                "severity": "critical",
                "message": f"Excessive crystalloid volume ({cumulative_fluid} mL) precipitated pulmonary venous congestion and worsening oxygenation.",
            }
        )
    if spo2 <= 80:
        adverse_events.append(
            {
                "code": "severe_hypoxaemic_decompensation",
                "severity": "critical",
                "message": f"Profound hypoxaemia (SpO₂ {spo2}%) causing tissue hypoxia and cerebral obtundation.",
            }
        )
    if int(st.get("rejected_count", 0)) >= 3:
        adverse_events.append(
            {
                "code": "repeated_unsafe_interventions",
                "severity": "high",
                "message": "Multiple contraindicated or out-of-sequence interventions attempted during encounter.",
            }
        )

    termination_condition: dict[str, Any] | None = None
    if spo2 <= 72 or sbp <= 55:
        termination_condition = {
            "terminated": True,
            "outcome": "cardiopulmonary_arrest_code_blue",
            "reason": "Uncompensated severe hypoxia/shock progressed to cardiopulmonary arrest.",
        }
    elif st.get("clock", 0.0) >= 14.0 and not st.get("done") and status_label in ("critical", "deteriorating"):
        termination_condition = {
            "terminated": False,
            "outcome": "critical_decompensation_requiring_icu",
            "reason": "Prolonged unresuscitated deterioration beyond 14 simulated minutes.",
        }
    elif status_label in ("improving", "stabilizing") and "escalate" in st.get("done", {}):
        termination_condition = {
            "terminated": False,
            "outcome": "stabilized_ready_for_disposition",
            "reason": "Primary stabilization and senior escalation achieved.",
        }

    extended = {
        "map_mmhg": map_mmhg,
        "gcs": gcs,
        "avpu": avpu,
        "crt_seconds": crt_seconds,
        "urine_output_ml_hr": urine_output_ml_hr,
        "rhythm": rhythm,
        "fio2": fio2,
        "cumulative_fluid_ml": cumulative_fluid,
        "engine_version": ENGINE_VERSION,
    }
    return extended, adverse_events, termination_condition


def current_state(scn: dict, st: dict) -> dict:
    """Vitals, status, extended physiology, adverse events, and termination condition at current simulated clock."""
    base_vitals = apply_variation_seed(scn["baseline"], str(scn.get("case_id", "")), st.get("variation_seed"))
    vitals = dict(base_vitals)
    label = "unstable"
    oxy = st["done"].get("oxygen")
    stage = _stage(scn, st["clock"], oxy)
    for d in scn["deterioration"]:
        if d["stage"] <= stage:
            vitals.update(d["vitals"])
            label = d["label"]

    if oxy is not None and "oxygen" in scn["interventions"] and scn["interventions"]["oxygen"].get("response_by_stage"):
        resp = scn["interventions"]["oxygen"]["response_by_stage"][str(st["stage_at"]["oxygen"])]
        oxy_params = (st.get("params") or {}).get("oxygen") or {}
        if "flow_l_min" in oxy_params:
            flow = float(oxy_params["flow_l_min"])
            # Proportional FiO2 scaling when custom flow_l_min is provided
            scale = min(1.0, max(0.35, flow / 15.0))
            cur_spo2 = int(vitals.get("spo2", 88))
            target_spo2 = int(resp["vitals"].get("spo2", cur_spo2))
            vitals["spo2"] = min(100, round(cur_spo2 + (target_spo2 - cur_spo2) * scale))
            if "rr" in resp["vitals"]:
                cur_rr = int(vitals.get("rr", 24))
                vitals["rr"] = round(cur_rr + (int(resp["vitals"]["rr"]) - cur_rr) * scale)
            if "hr" in resp["vitals"]:
                cur_hr = int(vitals.get("hr", 110))
                vitals["hr"] = round(cur_hr + (int(resp["vitals"]["hr"]) - cur_hr) * scale)
            label = resp["label"] if scale >= 0.6 else "partial response"
        else:
            vitals.update(resp["vitals"])
            label = resp["label"]

    # Apply physiological effects of additional completed treatments (fluids, antibiotics, antihypertensives, etc.)
    for key in st["done"]:
        if key == "oxygen":
            continue
        intv = scn["interventions"].get(key) or {}
        eff = intv.get("effects")
        if eff:
            scale = 1.0
            if key == "fluids":
                f_params = (st.get("params") or {}).get("fluids") or {}
                if "volume_ml" in f_params:
                    scale = float(f_params["volume_ml"]) / 500.0
            if "sbp_delta" in eff:
                vitals["sbp"] = max(60, min(220, int(round(vitals.get("sbp", 110) + eff["sbp_delta"] * scale))))
            if "dbp_delta" in eff:
                vitals["dbp"] = max(40, min(140, int(round(vitals.get("dbp", 70) + eff["dbp_delta"] * scale))))
            if "hr_delta" in eff:
                vitals["hr"] = max(50, min(200, int(round(vitals.get("hr", 90) + eff["hr_delta"] * scale))))
            if "rr_delta" in eff:
                vitals["rr"] = max(10, min(60, int(round(vitals.get("rr", 20) + eff["rr_delta"] * scale))))
            if "spo2_delta" in eff:
                vitals["spo2"] = max(70, min(100, int(round(vitals.get("spo2", 95) + eff["spo2_delta"] * scale))))
            if "temp_delta" in eff:
                vitals["temp"] = round(max(35.0, min(42.0, float(vitals.get("temp", 37.0)) + eff["temp_delta"])), 1)
            if label in ("unstable", "deteriorating", "febrile rigor", "worsening hypertensive crisis"):
                label = "improving"

    # Adverse effect of iatrogenic fluid overload (> 2000 mL in respiratory/cardiac/preeclampsia cases)
    cumulative_fluid = int(st.get("cumulative_fluid_ml", 0))
    case_id = str(scn.get("case_id") or "")
    if cumulative_fluid > 2000 and case_id in ("respiratory-severe-001", "acs-stemi-001", "pregnancy-001"):
        vitals["spo2"] = max(70, int(vitals.get("spo2", 92)) - 5)
        vitals["rr"] = min(55, int(vitals.get("rr", 24)) + 6)
        label = "deteriorating"

    extended, adverse_events, termination = _derive_extended_physiology(scn, vitals, st, label)
    return {
        "vitals": vitals,
        "status": label,
        "clock": st["clock"],
        "stage": stage,
        "extended_physiology": extended,
        "adverse_events": adverse_events,
        "termination_condition": termination,
    }


def format_measure(key: str, vitals: dict) -> str:
    if key == "all":
        return (
            f"HR {vitals['hr']}/min · SpO₂ {vitals['spo2']}% · RR {vitals['rr']}/min · "
            f"BP {vitals['sbp']}/{vitals['dbp']} mmHg · Temp {vitals['temp']} °C"
        )
    return {
        "spo2": f"SpO₂ {vitals['spo2']}%",
        "rr": f"Respiratory rate {vitals['rr']}/min",
        "hr": f"Pulse {vitals['hr']}/min",
        "bp": f"Blood pressure {vitals['sbp']}/{vitals['dbp']} mmHg",
        "temp": f"Temperature {vitals['temp']} °C",
    }[key]


def resolve_scenario(case_id: str, case_def: dict | None = None) -> dict | None:
    """Load a scenario from disk, use an embedded Case Factory 2.0 scenario, or synthesize a deterministic fallback."""
    scns = load_scenarios()
    if case_id in scns:
        return scns[case_id]
    if isinstance(case_def, dict) and isinstance(case_def.get("simulation_scenario"), dict):
        embedded = case_def["simulation_scenario"]
        if embedded.get("baseline") and embedded.get("interventions"):
            return embedded
    if not case_def:
        return None
    import re
    v = case_def.get("vitals") or {}
    bp_m = re.search(r"(\d{2,3})\s*/\s*(\d{2,3})", str(v.get("Blood pressure", "110/70")))
    hr_m = re.search(r"(\d{2,3})", str(v.get("Pulse", "96")))
    rr_m = re.search(r"(\d{1,2})", str(v.get("Respiratory rate", "22")))
    spo2_m = re.search(r"(\d{2,3})", str(v.get("SpO₂", "94")))
    temp_m = re.search(r"(\d{2}(?:\.\d)?)", str(v.get("Temperature", "37.8")))
    sbp = int(bp_m.group(1)) if bp_m else 110
    dbp = int(bp_m.group(2)) if bp_m else 70
    hr = int(hr_m.group(1)) if hr_m else 96
    rr = int(rr_m.group(1)) if rr_m else 22
    spo2 = int(spo2_m.group(1)) if spo2_m else 94
    temp = float(temp_m.group(1)) if temp_m else 37.8
    exam_text = (case_def.get("facts") or {}).get("exam") or case_def.get("appearance") or "Simulated patient."
    return {
        "scenario_id": f"{case_id}-sim",
        "case_id": case_id,
        "review_status": "PROCEDURAL DETERMINISTIC SCENARIO — Derived from case parameters.",
        "action_minutes": {"chat": 0.5, "investigation": 2, "examine": 1, "intervene": 1},
        "baseline": {"spo2": spo2, "rr": rr, "hr": hr, "sbp": sbp, "dbp": dbp, "temp": temp},
        "deterioration": [
            {"stage": 1, "at_minute": 8, "label": "deteriorating", "vitals": {"spo2": max(78, spo2 - 3), "rr": rr + 4, "hr": hr + 8}},
            {"stage": 2, "at_minute": 14, "label": "critical", "vitals": {"spo2": max(74, spo2 - 6), "rr": rr + 6, "hr": hr + 14, "sbp": max(70, sbp - 10), "dbp": max(45, dbp - 6)}},
        ],
        "interventions": {
            "oxygen": {
                "label": "Start supplemental oxygen",
                "response_by_stage": {
                    "0": {"label": "improving", "vitals": {"spo2": min(99, spo2 + 5), "rr": max(16, rr - 4), "hr": max(70, hr - 8)}},
                    "1": {"label": "improving", "vitals": {"spo2": min(98, spo2 + 4), "rr": max(18, rr - 2), "hr": max(75, hr - 6)}},
                    "2": {"label": "partial response", "vitals": {"spo2": min(95, spo2 + 2), "rr": rr, "hr": hr}},
                },
            },
            "fluids": {"label": "Administer IV 0.9% Sodium Chloride 500 mL bolus", "response_by_stage": None, "effects": {"sbp_delta": 10, "dbp_delta": 6, "hr_delta": -8}},
            "antibiotics": {"label": "Administer guideline-directed antimicrobials", "response_by_stage": None, "effects": {"temp_delta": -0.6, "hr_delta": -6}},
            "escalate": {"label": "Call senior help / escalate", "response_by_stage": None},
            "monitoring": {"label": "Apply continuous monitoring", "response_by_stage": None},
        },
        "measures": {"spo2": "Oxygen saturation", "rr": "Respiratory rate", "hr": "Pulse", "bp": "Blood pressure", "temp": "Temperature", "all": "Complete bedside vital signs"},
        "findings": {
            "inspect:general": case_def.get("appearance") or exam_text,
            "inspect:respiratory_effort": f"Respiratory rate {rr}/min. {exam_text}",
            "auscultate:right_lower": exam_text,
            "auscultate:left_lower": exam_text,
            "auscultate:mitral": f"Heart rate {hr}/min; regular S1 and S2.",
            "palpate:radial": f"Radial pulse {hr}/min; BP {sbp}/{dbp} mmHg.",
            "palpate:temperature": f"Core temperature {temp} °C.",
            "palpate:pupils": "Pupils 4 mm equal and reactive to light.",
            "test:crt": "Capillary refill time ~2.0 seconds.",
        },
        "rules": [
            {"id": "no-escalation", "type": "action_missing", "action": "escalate", "text": "Senior review was not requested during the encounter."}
        ],
    }


def examine(scn: dict, st: dict, key: str) -> dict:
    """Return the configured finding for a supported action; never invent one."""
    kind, _, name = key.partition(":")
    if kind == "measure" and name in scn["measures"]:
        cur = current_state(scn, st)
        return {"key": key, "finding": format_measure(name, cur["vitals"]), "measured": True, "status": cur["status"]}
    if key in scn["findings"]:
        return {"key": key, "finding": scn["findings"][key], "measured": False}
    alias_map = {
        "inspect:pupils": "palpate:pupils",
        "palpate:pupils": "inspect:pupils",
        "inspect:crt": "test:crt",
        "palpate:temp": "palpate:temperature",
        "measure:temperature": "measure:temp",
    }
    target_alias = alias_map.get(key)
    if target_alias and target_alias in scn["findings"]:
        return {"key": key, "finding": scn["findings"][target_alias], "measured": False}
    raise Unsupported(f"'{key}' is not a supported examination action in this scenario.")


def intervene(scn: dict, st: dict, key: str, params: dict[str, Any] | None = None) -> dict:
    if key not in scn["interventions"]:
        raise Unsupported(f"'{key}' is not a supported intervention in this scenario.")
    validated_params = validate_intervention_parameters(key, params)
    return {
        "key": key,
        "label": scn["interventions"][key]["label"],
        "already": key in st["done"],
        "params": validated_params,
    }


def acquire_ecg_12_lead(scn: dict, st: dict, lead_mode: str = "12_lead_diagnostic") -> dict[str, Any]:
    """Authoritative backend 12-lead ECG acquisition and clinical waveform interpretation (Section 8.5)."""
    cur = current_state(scn, st)
    vitals = cur["vitals"]
    hr = int(vitals.get("hr", 96))
    case_id = str(scn.get("case_id") or "")

    if case_id == "acs-stemi-001":
        rhythm = "Sinus tachycardia with acute anterior ST-segment elevation"
        axis = "Normal axis (+45°)"
        st_findings = "Marked 3.5 mm convex ST-segment elevation in V1–V4 with reciprocal ST depression in II, III, aVF."
        t_wave = "Hyperacute broad-based T waves across anterior precordial leads."
        interpretation = "ACUTE ANTERIOR STEMI (LAD territory occlusion). Immediate cath-lab PCI activation and dual antiplatelet therapy indicated."
        urgent = True
    elif case_id == "dka-001":
        rhythm = "Sinus tachycardia"
        axis = "Normal axis (+60°)"
        st_findings = "Isoelectric ST segments; no acute territorial ischaemia."
        t_wave = "Tall, narrow, symmetrically peaked T waves in V2–V5 consistent with extracellular hyperkalaemia prior to insulin shift."
        interpretation = "Sinus tachycardia (HR " + str(hr) + " bpm) with hyperkalaemic T-wave peaking. Monitor serum potassium closely during fluid and insulin therapy."
        urgent = True
    elif case_id == "respiratory-severe-001":
        rhythm = "Sinus tachycardia"
        axis = "Rightward axis (+95°)"
        st_findings = "Isoelectric ST segments throughout all 12 leads; no acute ST-elevation."
        t_wave = "Prominent peaked P waves in lead II (P-pulmonale) reflecting acute right atrial strain from hypoxic pulmonary vasoconstriction."
        interpretation = f"Sinus tachycardia ({hr} bpm) with P-pulmonale secondary to severe hypoxic pneumonia/sepsis; no acute coronary occlusion."
        urgent = False
    else:
        rhythm = "Sinus tachycardia" if hr > 100 else "Normal sinus rhythm"
        axis = "Normal axis (+50°)"
        st_findings = "Isoelectric ST segments; no acute ST-elevation or depression."
        t_wave = "Normal T-wave morphology."
        interpretation = f"{rhythm} at {hr} bpm; normal conduction intervals without acute ischaemic changes."
        urgent = False

    return {
        "device": "12_lead_ecg",
        "lead_mode": lead_mode,
        "rate_bpm": hr,
        "rhythm": rhythm,
        "axis": axis,
        "intervals_ms": {
            "pr_ms": 156,
            "qrs_ms": 88,
            "qtc_ms": 428 if case_id != "dka-001" else 452,
        },
        "st_segment_findings": st_findings,
        "t_wave_findings": t_wave,
        "clinical_interpretation": interpretation,
        "urgent_action_indicated": urgent,
        "sim_minute": cur["clock"],
    }


def analyze_abg_panel(scn: dict, st: dict, sample_type: str = "arterial") -> dict[str, Any]:
    """Authoritative Henderson-Hasselbalch Arterial Blood Gas (ABG) analyzer (Section 8.5)."""
    cur = current_state(scn, st)
    vitals = cur["vitals"]
    ext = cur["extended_physiology"]
    spo2 = int(vitals.get("spo2", 95))
    rr = int(vitals.get("rr", 18))
    sbp = int(vitals.get("sbp", 115))
    fio2 = float(ext.get("fio2", 0.21))
    case_id = str(scn.get("case_id") or "")
    done = st.get("done") or {}

    if case_id == "dka-001":
        # High-anion-gap metabolic acidosis with Kussmaul respiratory compensation
        hco3 = 13.5 if ("fluids" in done and "insulin_infusion" in done) else (10.5 if "fluids" in done else 8.2)
        paco2 = 26.0 if hco3 < 12 else 30.0
        lactate = 2.4 if "fluids" in done else 3.2
        disorder = "High-anion-gap metabolic acidosis (ketonaemia) with partial respiratory compensation (Kussmaul breathing)"
    elif case_id in ("respiratory-severe-001", "burn-001", "pediatric-001"):
        # Type 1 hypoxic respiratory failure + lactic acidosis from sepsis
        hco3 = 21.0 if "fluids" in done else 18.5
        paco2 = 33.0 if rr >= 26 else 38.0
        lactate = 2.1 if ("fluids" in done and "oxygen" in done) else 4.2
        disorder = "Type 1 hypoxaemic respiratory failure with mild lactic acidosis and respiratory alkalosis"
    elif case_id in ("trauma-001", "pph-001", "sepsis-urosepsis-001"):
        hco3 = 20.5 if "fluids" in done else 16.8
        paco2 = 32.0
        lactate = 2.2 if "fluids" in done else 4.8
        disorder = "Metabolic lactic acidosis secondary to tissue hypoperfusion / shock"
    else:
        hco3 = 23.5
        paco2 = 38.0
        lactate = 1.4
        disorder = "compensated acid-base status"

    # Henderson-Hasselbalch: pH = 6.1 + log10(HCO3 / (0.03 * PaCO2))
    ph = round(6.1 + math.log10(max(2.0, hco3) / (0.03 * max(15.0, paco2))), 2)
    base_excess = round((hco3 - 24.0) + 14.83 * (ph - 7.40), 1)
    pao2 = round(max(42.0, (spo2 - 35.0) * 1.35 + (fio2 - 0.21) * 45.0), 1)
    pf_ratio = round(pao2 / max(0.21, fio2))

    return {
        "device": "abg_analyzer",
        "sample_type": sample_type,
        "fio2": fio2,
        "ph": ph,
        "paco2_mmhg": round(paco2, 1),
        "pao2_mmhg": pao2,
        "hco3_mmol_l": round(hco3, 1),
        "base_excess_mmol_l": base_excess,
        "sao2_percent": spo2,
        "lactate_mmol_l": round(lactate, 1),
        "pao2_fio2_ratio": pf_ratio,
        "primary_disorder": disorder,
        "oxygenation_status": "Severe hypoxaemia (P/F < 200)" if pf_ratio < 200 else ("Moderate hypoxaemia" if pf_ratio < 300 else "Adequate oxygenation"),
        "sim_minute": cur["clock"],
    }


def deliver_defibrillator_action(
    scn: dict,
    st: dict,
    *,
    action: str,
    energy_joules: int = 150,
    synchronized: bool = False,
) -> dict[str, Any]:
    """Authoritative biphasic defibrillator validation & action execution (Section 8.5)."""
    allowed_actions = {"analyze_rhythm", "charge", "deliver_shock", "synchronized_cardioversion", "transcutaneous_pacing"}
    if action not in allowed_actions:
        raise InvalidInterventionParameters(f"Unsupported defibrillator action '{action}'.")
    if energy_joules < 50 or energy_joules > 360:
        raise InvalidInterventionParameters("Defibrillator energy_joules must be between 50 and 360 Joules.")

    cur = current_state(scn, st)
    rhythm = cur["extended_physiology"]["rhythm"]
    shockable_rhythms = {"ventricular_fibrillation", "pulseless_ventricular_tachycardia"}

    if action == "analyze_rhythm":
        is_shockable = rhythm in shockable_rhythms
        return {
            "allowed": True,
            "device": "biphasic_defibrillator",
            "action": action,
            "detected_rhythm": rhythm,
            "shock_advised": is_shockable,
            "message": "Shock advised — charge defibrillator." if is_shockable else f"No shock advised — patient is in {rhythm} with palpable pulse.",
        }

    if action == "charge":
        return {
            "allowed": True,
            "device": "biphasic_defibrillator",
            "action": action,
            "energy_joules": energy_joules,
            "synchronized": synchronized,
            "message": f"Biphasic capacitor charged to {energy_joules} J ({'SYNC' if synchronized else 'ASYNC'}).",
        }

    if action in ("deliver_shock", "synchronized_cardioversion"):
        if rhythm not in shockable_rhythms:
            return {
                "allowed": False,
                "code": "non_shockable_rhythm_contraindicated",
                "rule_id": "als-non-shockable-rhythm-safety",
                "device": "biphasic_defibrillator",
                "action": action,
                "detected_rhythm": rhythm,
                "energy_joules": energy_joules,
                "message": (
                    f"ALS Safety Block: Delivering a {energy_joules} J shock is contraindicated because the patient "
                    f"is conscious with a perfusing non-shockable rhythm ({rhythm})."
                ),
            }
        return {
            "allowed": True,
            "device": "biphasic_defibrillator",
            "action": action,
            "detected_rhythm": rhythm,
            "energy_joules": energy_joules,
            "synchronized": synchronized,
            "message": f"Delivered {energy_joules} J biphasic shock; resume 2 minutes of CPR and reassess rhythm.",
        }

    return {
        "allowed": True,
        "device": "biphasic_defibrillator",
        "action": action,
        "energy_joules": energy_joules,
        "message": "Transcutaneous demand pacing standby active at 70 bpm.",
    }


def evidence(scn: dict, events: list) -> dict:
    """Process evidence for the debrief: timeline, timings and educator-defined rule flags."""
    clock = 0.0
    timeline = []
    safety_events = []
    for e in events or []:
        t = e.get("type")
        if t in ("chat", "investigation", "sim_examine", "sim_intervene"):
            label = {
                "chat": "Asked: " + str(e.get("student_message", ""))[:80],
                "investigation": "Requested " + str(e.get("test_name", "")),
                "sim_examine": "Examined: " + str(e.get("key", "")),
                "sim_intervene": "Intervened: " + str(e.get("key", "")),
            }[t]
            timeline.append({"sim_minute": round(clock, 2), "type": t, "detail": label})
        elif t in ("device_ecg_12_lead", "device_abg_panel", "device_defibrillator"):
            timeline.append(
                {
                    "sim_minute": round(clock, 2),
                    "type": t,
                    "detail": f"Equipment ({t}): {e.get('summary', e.get('action', 'executed'))}",
                }
            )
        elif t == "sim_intervene_rejected":
            safety_events.append(
                {
                    "sim_minute": round(clock, 2),
                    "key": e.get("key"),
                    "code": e.get("code"),
                    "rule_id": e.get("rule_id"),
                    "message": e.get("message"),
                    "allergies": e.get("allergies", []),
                }
            )
            timeline.append(
                {
                    "sim_minute": round(clock, 2),
                    "type": t,
                    "detail": f"Held intervention ({e.get('key', '')}): {e.get('message', '')}",
                }
            )
        clock += _minutes(scn, e)
    st = replay(scn, events)
    cur = current_state(scn, st)
    flags = []
    for r in scn["rules"]:
        at = st["done"].get(r["action"])
        if r["type"] == "action_missing" and at is None:
            flags.append({"id": r["id"], "text": r["text"]})
        if r["type"] == "action_after_minutes" and at is not None and at > r["minutes"]:
            flags.append({"id": r["id"], "text": r["text"], "at_minute": at})
    for se in safety_events:
        flags.append(
            {
                "id": se.get("rule_id") or f"rejected-{se.get('key')}",
                "text": se.get("message") or f"Safety rule held intervention '{se.get('key')}'.",
                "at_minute": se["sim_minute"],
            }
        )
    for adv in cur.get("adverse_events", []):
        flags.append(
            {
                "id": adv["code"],
                "text": adv["message"],
                "at_minute": st["clock"],
            }
        )
    return {
        "review_status": scn["review_status"],
        "timeline": timeline,
        "final_status": cur["status"],
        "extended_physiology": cur["extended_physiology"],
        "adverse_events": cur["adverse_events"],
        "termination_condition": cur["termination_condition"],
        "minutes_to": {k: v for k, v in st["done"].items()},
        "scenario_flags": flags,
        "safety_events": safety_events,
        "scored": False,
    }
