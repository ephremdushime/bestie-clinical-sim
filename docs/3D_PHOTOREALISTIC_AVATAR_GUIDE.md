# Photorealistic Rigged Human `.glb` Avatar Guide (3D / VR Clinical Bay)

Bestie Clinical Sim's 3D / VR Clinical Bay renders an upgraded **anatomical procedural rig** by default (zero external dependencies, instant offline loading) AND includes a built-in **Photorealistic Rigged Human `.glb` Engine** (`src/vr/digitalHuman/humanRetargeter.js` + `DigitalHumanController.js`) that automatically:

- Detects standard humanoid skeletons (**Avaturn**, **MetaPerson / Avatar SDK**, **Blender MPFB2 / Rigify**, **Mixamo**, **VRM**).
- Normalizes height and retargets standing T-pose / A-pose humans cleanly into **hospital bed posture** (`semi_recumbent`, `leaning_forward`, `supine_flat`, `guarded_flexed`) or **standing ward staff posture**.
- Drives live **ElevenLabs audio-synchronized lip-sync**, facial pain/distress expressions, spontaneous eye blinking, gaze tracking, and respiratory chest heave across both **Apple ARKit 52** (`jawOpen`, `mouthFunnel`, `mouthPucker`, `eyeBlinkLeft`, `browDownLeft`, etc.) and **Oculus 15** (`viseme_aa`–`viseme_RR`) blendshapes.

---

## 1. Where to Generate Free Photorealistic Human `.glb` Avatars (2026)

> Note: Ready Player Me discontinued its public developer platform after acquisition. The recommended active pipelines below export standard rigged `.glb` humans with ARKit facial blendshapes directly:

| Source | Best For | License / Cost | Export Settings |
| --- | --- | --- | --- |
| **Avaturn** (https://avaturn.me) | Fastest photorealistic selfie-to-3D human with realistic skin, hair, and ARKit blendshapes | Free tier + Pro | Export **GLB**, enable **ARKit blendshapes**, Standard T-pose / A-pose |
| **MetaPerson / Avatar SDK** (https://avatarsdk.com) | Lifelike adult/elderly faces across diverse skin tones & ages | Free developer tier | Export **GLB**, include **ARKit 52 blendshapes** |
| **Blender + MPFB2** (MakeHuman Plugin for Blender, https://static.makehumancommunity.org/mpfb.html) | 100% free **CC0 public domain** clinical patients (including pediatric, elderly, pregnant, and diverse East African phenotypes) | **CC0 (Free, commercial-safe)** | Rig: **Default / Game Engine**, add ARKit/Viseme morphs, export **glTF Binary (.glb)** with **+Y Up** |

---

## 2. Instant Live Preview (Zero Config)

1. Open the 3D Clinical Bay (`http://127.0.0.1:5173/?vr=1` or click **Launch 3D / VR Bay**).
2. Click **`🧍 Load Human .glb`** in the top toolbar and select any `.glb` file from your computer.
3. The avatar loads immediately onto the hospital bed, hides the procedural body, preserves all clinical exam zones (oxygen mask, pulse ox, auscultation, IV, vitals monitor), and syncs its lips live with ElevenLabs voice replies!
4. Click **`↺ Reset Rig`** anytime to return to the built-in procedural anatomical rig.

---

## 3. Permanent Installation for Institutional Deployments

1. Copy your exported `.glb` files into:
   - `public/models/patients/` (e.g., `respiratory-patient.glb`, `malaria-patient.glb`)
   - `public/models/staff/` (e.g., `nurse-amina.glb`, `consultant-vance.glb`)
2. Register them in `public/models/manifest.json`:

```json
{
  "schemaVersion": "1.0",
  "patients": {
    "default": "/models/patients/respiratory-patient.glb",
    "respiratory-severe-001": "/models/patients/respiratory-patient.glb",
    "malaria-001": "/models/patients/malaria-patient.glb"
  },
  "staff": {
    "nurse": "/models/staff/nurse-amina.glb",
    "consultant": "/models/staff/consultant-vance.glb"
  }
}
```

3. Refresh `/?vr=1`. The badge in the top bar will truthfully update from **`Procedural Rig`** to **`Rigged GLB Human`**.

---

## 4. Recommended Mesh Budgets (Desktop + Meta Quest WebXR)

- **Triangles:** 15,000 – 45,000 per character (keep `< 60k` for smooth 72 Hz Meta Quest WebXR)
- **Textures:** 1024×1024 or 2048×2048 PBR (Albedo + Normal + Roughness)
- **Morph Targets:** Apple ARKit 52 and/or Oculus 15 (`viseme_aa`, `viseme_O`, `jawOpen`, `eyeBlinkLeft`, `eyeBlinkRight`, `browDownLeft`, `browDownRight`, `browInnerUp`)
- **Compression:** Uncompressed `.glb` loads 100% offline with zero decoder files. If you use Draco compression, place Three.js Draco decoder files in `public/draco/`.
