# WebXR, Digital Human & Physical-Device Validation Matrix (WP-10)

**Protocol Reference:** Bestie Clinical Sim — Engineering Remediation Protocol (WP-10 · Issue `#60`)  
**Asset Truth Statement:** As of this build, `public/models/manifest.json` contains **zero packaged photorealistic `.glb` patient or staff models** (`patients: {}`, `staff: {}`). The application defaults truthfully to the built-in **procedural anatomical rig** (`procedural_anatomical_rig`). Users may optionally preview an external local `.glb` file via the UI, but **photorealistic digital-human assets are NOT bundled or certified for student pilot use**.

---

## 1. Supported Hardware & Browser Matrix

| Device / Target | Browser / Runtime | WebXR / Render Mode | Input Modes | Target Budgets | Automated Software Tests | Physical Hardware Status | Pilot Eligibility |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Meta Quest 3 / Quest 3S** | Meta Quest Browser (Chromium WebXR) | `immersive-vr` (`local-floor` / `bounded-floor` / optional `hand-tracking`) | 6DoF Touch Plus controllers, optional bare-hand tracking | ≥ 72 Hz (≤ 13.88 ms), ≤ 120 draw calls, ≤ 250k tris | Verified (mock WebXR + `VrProfiler` + `webxrDevice.test.js`) | **PENDING PHYSICAL HARDWARE VERIFICATION** | **Blocked until on-device test signed off** |
| **Meta Quest 2** | Meta Quest Browser (Chromium WebXR) | `immersive-vr` (`local-floor` / optional `hand-tracking`) | 6DoF Touch controllers, optional bare-hand tracking | ≥ 72 Hz, ≤ 100 draw calls, ≤ 180k tris | Verified (mock WebXR) | **PENDING PHYSICAL HARDWARE VERIFICATION** | **Blocked until on-device test signed off** |
| **PICO 4 / PICO 4 Ultra** | PICO Browser (WebXR) | `immersive-vr` (`local-floor` -> `local` fallback) | 6DoF controllers | ≥ 72 Hz, ≤ 110 draw calls, ≤ 220k tris | Verified (mock WebXR) | **PENDING PHYSICAL HARDWARE VERIFICATION** | **Blocked until on-device test signed off** |
| **Desktop WebGL2 Browser** | Chrome / Edge / Firefox (HTTPS or localhost) | Desktop 3D Clinical Bay fallback (`OrbitControls` + HUD) | Mouse orbit/raycast, keyboard (`WASD`, `1`–`5`, `Q`/`E`, `A`, `P`, `C`, `Esc`), voice/text | ≥ 60 Hz, ≤ 150 draw calls, ≤ 350k tris | Verified (`webxrDevice.test.js`, `accessibility.test.js`, `profiler.test.js`) | Desktop fallback verified | Eligible (pending Phase 5 clinical/security gates) |
| **Unsupported / No WebGL / Low-Bandwidth** | Any modern HTML5 browser | Automatic fallback notice + 2D Clinical Encounter Chart (`/`) | Standard keyboard/touch/screen-reader UI | N/A (2D DOM) | Verified (`webxrDevice.test.js`) | Graceful fallback | Eligible (pending Phase 5 clinical/security gates) |

---

## 2. Implemented Engineering Controls (`WP-10`)

1. **WebXR Session Lifecycle (`src/vr/clinical/webxrDevice.js`, `src/vr/VRApp.jsx`):**
   - Secure-context check (`window.isSecureContext`), `navigator.xr.isSessionSupported('immersive-vr')` probing, and descriptive fallback messaging when WebXR is unavailable or blocked.
   - `startWebXRSession()` includes `'hand-tracking'` alongside `'local-floor'` and `'bounded-floor'` in `optionalFeatures`, prevents duplicate concurrent session requests, and falls back cleanly from `'local-floor'` to `'local'` reference spaces.
   - `endWebXRSession()` cleanly terminates active sessions without throwing on double-exit races.
2. **Digital Human Rig & Asset Manifest Honesty:**
   - `inspectManifestAssets()` reports the exact packaged asset state (`hasPackagedPhotorealisticModels: false`, `activeAssetMode: 'procedural_anatomical_rig'`).
   - UI labels updated to `"Procedural Rig (No Bundled GLB)"` and `"Load External .glb"` so no photorealistic digital human is falsely advertised as included.
3. **Low-Bandwidth & Disconnected Operation (`src/vr/scene/assetLoader.js`, `src/vr/clinical/adapter.js`):**
   - `loadRawGlb()` enforces an explicit download timeout (`12000 ms` default) and immediate offline short-circuit (`navigator.onLine === false`) for remote URLs so slow or disconnected networks cleanly fall back to the procedural anatomical rig without hanging.
   - `ClinicalAdapter` preserves session state across transient network failures and marks network errors retryable without silently dropping clinical data.
4. **Comfort, Motion Sickness & Accessibility (`src/vr/clinical/accessibility.js`, `src/vr/VRApp.jsx`):**
   - Standing vs seated eye-height calculation (`1.65 m` / `1.25 m` + fine offset), `45°` snap-turn comfort defaults, `comfortVignette: true`, `reducedMotion` setting + `prefers-reduced-motion` hardware detection, WCAG high-contrast subtitles, and non-VR keyboard shortcuts.
5. **Performance Telemetry (`src/vr/scene/profiler.js`):**
   - Tracks instantaneous FPS, running average FPS, 1% low FPS, stale frames, draw calls, triangles, and WebGL geometry/texture VRAM counts via `window.getVrBenchmarkReport()`.

---

## 3. Mandatory Physical-Hardware Validation Checklist (Before VR Pilot)

Automated tests **cannot** substitute for testing on actual physical headsets. Before approving any VR headset for student pilot use, execute and sign off the following checklist on each target physical headset:

- [ ] Load the HTTPS pilot URL in the physical headset browser and verify `WebXR Ready` detection.
- [ ] Start an `immersive-vr` session, confirm stereoscopic rendering, comfortable IPD/scale, and clean `Exit VR` termination back to 2D view without freezing.
- [ ] Verify 6DoF controller trigger/squeeze/thumbstick snap-turn AND optional bare-hand tracking pinch/palpation interactions.
- [ ] Complete a full clinical encounter (`Start -> Talk -> Examine -> Intervene -> Order Investigation -> SBAR Handover -> Finish`) inside the headset.
- [ ] Record 5-minute continuous `window.getVrBenchmarkReport()` telemetry on the headset (confirm average FPS ≥ 72 Hz, stale frames ≤ 1%, draw calls ≤ 120, triangles ≤ 250k, and no thermal throttling / OOM crashes).
- [ ] Test Wi-Fi drop / reconnection and low-bandwidth throttling during an active encounter.
- [ ] Conduct comfort and motion-sickness evaluation with 3+ test users across seated and standing stances.
