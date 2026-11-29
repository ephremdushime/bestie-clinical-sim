#!/usr/bin/env python3
"""Repeatable Side-by-Side Voice Provider Benchmark (OpenAI vs ElevenLabs).

Runs the standardized clinical voice acceptance scripts from the Bestie Voice Audit
against OpenAI and ElevenLabs when API keys are configured in `.env` or the shell,
saving actual audio samples + latency/size telemetry so educators can compare
real recordings before selecting a production provider.

Usage:
    # Offline structural validation (no keys required):
    python scripts/benchmark_voice_providers.py --dry-run

    # Live side-by-side recording benchmark (requires OPENAI_API_KEY and/or ELEVENLABS_API_KEY):
    python scripts/benchmark_voice_providers.py --output-dir ./voice_benchmark_out
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from voice.config import get_voice_settings  # noqa: E402
from voice.profiles import VOICE_PROFILES  # noqa: E402
from voice.providers import VoiceService  # noqa: E402


def _load_dotenv(path: Path) -> None:
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key, val = key.strip(), val.strip()
            if val and val[0] in ("'", '"') and val[-1] == val[0]:
                val = val[1:-1]
            if key and key.replace("_", "").isalnum():
                os.environ.setdefault(key, val)
    except FileNotFoundError:
        pass

BENCHMARK_SCRIPTS: list[dict[str, str]] = [
    {
        "id": "01_female_patient_abdominal",
        "profile_id": "patient_female_adult",
        "emotion": "in_pain",
        "criterion": "Natural female patient voice",
        "text": "Good morning, doctor. I have had fever and chills since yesterday evening, with a pounding headache and nausea.",
    },
    {
        "id": "02_male_patient_respiratory",
        "profile_id": "patient_male_adult",
        "emotion": "distressed",
        "criterion": "Natural male patient voice (respiratory flagship)",
        "text": "Please help me, doctor. I have been coughing yellow sputum for four days, and breathing feels sharp and painful on my right side.",
    },
    {
        "id": "03_consultant_handover",
        "profile_id": "staff_consultant",
        "emotion": "calm",
        "criterion": "Calm consultant voice",
        "text": "Thank you for the structured SBAR handover. Continue high-flow oxygen targeting SpO2 above 94 percent and arrange urgent high-dependency transfer.",
    },
    {
        "id": "04_nurse_bedside",
        "profile_id": "staff_nurse",
        "emotion": "calm",
        "criterion": "Supportive female nurse voice",
        "text": "Doctor, I have fitted the non-rebreather mask at 15 litres per minute. Repeat SpO2 is now 94 percent, respiratory rate 26, and pulse 114.",
    },
    {
        "id": "05_pediatric_caregiver",
        "profile_id": "patient_pediatric",
        "emotion": "anxious",
        "criterion": "Pediatric patient / caregiver voice",
        "text": "Doctor, my three-year-old son has had a high fever since yesterday and he is breathing very fast and refusing to drink fluids.",
    },
    {
        "id": "06_medical_terminology",
        "profile_id": "staff_resident",
        "emotion": "calm",
        "criterion": "Accurate pronunciation of medical terminology",
        "text": "Auscultation reveals right basal crepitations with dullness to percussion, tachypnoea, pleuritic pain, and suspected community-acquired pneumonia with sepsis.",
    },
    {
        "id": "07_drugs_doses_vitals",
        "profile_id": "staff_pharmacist",
        "emotion": "calm",
        "criterion": "Drug names, doses, measurements, and vital signs",
        "text": "Patient has a documented penicillin allergy to amoxicillin. Hold co-amoxiclav. Recommend levofloxacin 500 mg IV every 12 hours, sodium chloride 0.9 percent 500 mL bolus, and monitor lactate 2.4 mmol per litre and BP 92 over 58 mmHg.",
    },
    {
        "id": "08_consistency_turn_b",
        "profile_id": "patient_male_adult",
        "emotion": "anxious",
        "criterion": "Consistent character identity across turns",
        "text": "My wristband shows penicillin allergy. I got an itchy red skin rash after taking amoxicillin when I was a teenager.",
    },
]


async def run_benchmark(output_dir: Path, dry_run: bool, providers_arg: list[str] | None) -> dict[str, Any]:
    _load_dotenv(ROOT / ".env")
    settings = get_voice_settings()
    service = VoiceService(settings=settings)

    target_providers = providers_arg or ["openai", "elevenlabs"]
    output_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dry_run": dry_run,
        "configured_tts_providers": settings.available_tts_providers(),
        "configured_stt_providers": settings.available_stt_providers(),
        "scripts_count": len(BENCHMARK_SCRIPTS),
        "results": [],
    }

    for prov in target_providers:
        configured = prov in settings.available_tts_providers()
        for item in BENCHMARK_SCRIPTS:
            profile = VOICE_PROFILES[item["profile_id"]]
            entry: dict[str, Any] = {
                "provider": prov,
                "script_id": item["id"],
                "criterion": item["criterion"],
                "profile_id": item["profile_id"],
                "voice_id": profile.openai_voice if prov == "openai" else profile.elevenlabs_voice_id,
                "char_count": len(item["text"]),
            }
            if dry_run:
                entry["status"] = "dry_run_ready" if configured else "dry_run_unconfigured"
                report["results"].append(entry)
                continue
            if not configured:
                entry["status"] = "skipped_missing_api_key"
                report["results"].append(entry)
                continue

            t0 = time.perf_counter()
            try:
                res = await service.synthesize(
                    text=item["text"],
                    profile_id=item["profile_id"],
                    emotion=item["emotion"],
                    provider=prov,
                    include_alignment=(prov == "elevenlabs"),
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                out_file = output_dir / f"{prov}_{item['id']}.mp3"
                out_file.write_bytes(res.audio_bytes)
                entry.update(
                    {
                        "status": "ok",
                        "model": res.model,
                        "latency_ms": elapsed_ms,
                        "audio_bytes": len(res.audio_bytes),
                        "has_character_alignment": bool(res.character_alignment),
                        "output_file": str(out_file),
                    }
                )
            except Exception as exc:
                entry.update({"status": "error", "error": f"{type(exc).__name__}: {exc}"})
            report["results"].append(entry)

    report_path = output_dir / "voice_benchmark_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def build_dry_run_report(output_dir: Path, providers_arg: list[str] | None) -> dict[str, Any]:
    _load_dotenv(ROOT / ".env")
    settings = get_voice_settings()
    target_providers = providers_arg or ["openai", "elevenlabs"]
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for prov in target_providers:
        configured = prov in settings.available_tts_providers()
        for item in BENCHMARK_SCRIPTS:
            profile = VOICE_PROFILES[item["profile_id"]]
            results.append({
                "provider": prov,
                "script_id": item["id"],
                "criterion": item["criterion"],
                "profile_id": item["profile_id"],
                "voice_id": profile.openai_voice if prov == "openai" else profile.elevenlabs_voice_id,
                "char_count": len(item["text"]),
                "status": "dry_run_ready" if configured else "dry_run_unconfigured",
            })
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dry_run": True,
        "configured_tts_providers": settings.available_tts_providers(),
        "configured_stt_providers": settings.available_stt_providers(),
        "scripts_count": len(BENCHMARK_SCRIPTS),
        "results": results,
    }
    (output_dir / "voice_benchmark_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark OpenAI vs ElevenLabs neural voices on clinical scripts.")
    parser.add_argument("--output-dir", default="voice_benchmark_out", help="Directory for audio recordings & JSON report.")
    parser.add_argument("--dry-run", action="store_true", help="Validate scripts & provider config without network calls.")
    parser.add_argument("--providers", nargs="*", choices=["openai", "elevenlabs"], help="Subset of providers to test.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    report = (
        build_dry_run_report(out_dir, args.providers)
        if args.dry_run
        else asyncio.run(run_benchmark(out_dir, False, args.providers))
    )
    print(json.dumps({
        "dry_run": report["dry_run"],
        "configured_tts_providers": report["configured_tts_providers"],
        "scripts_evaluated": len(report["results"]),
        "output_report": str(out_dir / "voice_benchmark_report.json"),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
