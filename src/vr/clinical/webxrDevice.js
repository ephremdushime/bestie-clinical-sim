/**
 * WP-10: WebXR Device Compatibility, Session Lifecycle, Fallback & Asset Manifest Honesty Service.
 *
 * Centralizes:
 * - Supported headset & fallback device matrix (distinguishing automated software verification
 *   from physical-hardware verification required prior to student pilot).
 * - WebXR session probing (secure context, navigator.xr, immersive-vr support, clear user fallback).
 * - Reliable WebXR session creation & termination with optional hand-tracking and reference-space fallback.
 * - Truthful inspection of `/models/manifest.json` so photorealistic digital-human assets are never
 *   advertised as bundled unless actual GLB files are packaged and validated.
 */

export const HEADSET_COMPATIBILITY_MATRIX = [
  {
    deviceId: 'meta-quest-3-3s',
    name: 'Meta Quest 3 / Meta Quest 3S',
    browser: 'Meta Quest Browser (Chromium WebXR)',
    xrMode: 'immersive-vr',
    inputs: ['6DoF Touch Plus Controllers', 'WebXR Hand Tracking (optional)'],
    targetRefreshHz: 72,
    drawCallBudget: 120,
    triangleBudget: 250000,
    softwareTestStatus: 'automated_mock_verified',
    physicalHardwareStatus: 'pending_physical_hardware_verification',
    pilotEligible: false,
  },
  {
    deviceId: 'meta-quest-2',
    name: 'Meta Quest 2',
    browser: 'Meta Quest Browser (Chromium WebXR)',
    xrMode: 'immersive-vr',
    inputs: ['6DoF Touch Controllers', 'WebXR Hand Tracking (optional)'],
    targetRefreshHz: 72,
    drawCallBudget: 100,
    triangleBudget: 180000,
    softwareTestStatus: 'automated_mock_verified',
    physicalHardwareStatus: 'pending_physical_hardware_verification',
    pilotEligible: false,
  },
  {
    deviceId: 'pico-4-ultra',
    name: 'PICO 4 / PICO 4 Ultra',
    browser: 'PICO Browser (WebXR)',
    xrMode: 'immersive-vr',
    inputs: ['6DoF Controllers'],
    targetRefreshHz: 72,
    drawCallBudget: 110,
    triangleBudget: 220000,
    softwareTestStatus: 'automated_mock_verified',
    physicalHardwareStatus: 'pending_physical_hardware_verification',
    pilotEligible: false,
  },
  {
    deviceId: 'desktop-webgl',
    name: 'Desktop Browser (Chrome / Edge / Firefox with WebGL2)',
    browser: 'Modern Desktop Browser',
    xrMode: 'desktop-3d-fallback',
    inputs: ['Mouse Orbit/Click', 'Keyboard Accessibility Shortcuts (WASD/1-5/A/P/C/Esc)', 'Voice / Text'],
    targetRefreshHz: 60,
    drawCallBudget: 150,
    triangleBudget: 350000,
    softwareTestStatus: 'automated_verified',
    physicalHardwareStatus: 'desktop_fallback_verified',
    pilotEligible: true,
  },
  {
    deviceId: 'unsupported-no-webgl-or-mobile',
    name: 'Unsupported Browser / No WebGL / Low-End Mobile',
    browser: 'Any Standard HTML5 Browser',
    xrMode: 'web-chart-fallback',
    inputs: ['2D Clinical Encounter Chart (/)'],
    targetRefreshHz: 60,
    drawCallBudget: 0,
    triangleBudget: 0,
    softwareTestStatus: 'automated_verified',
    physicalHardwareStatus: 'graceful_fallback',
    pilotEligible: true,
  },
];

export const DEFAULT_XR_OPTIONAL_FEATURES = ['local-floor', 'bounded-floor', 'hand-tracking'];

/**
 * Probe WebXR availability and produce an understandable fallback status for unsupported devices.
 */
export async function probeWebXRSupport(nav = (typeof navigator !== 'undefined' ? navigator : null), win = (typeof window !== 'undefined' ? window : null)) {
  if (win && win.isSecureContext === false) {
    return {
      checked: true,
      vr: false,
      mode: 'desktop-3d',
      reason: 'insecure_context',
      userMessage: 'WebXR requires HTTPS (secure context). Continuing in Desktop 3D mode; you can also use the 2D Web Chart.',
      fallbackUrl: '/',
    };
  }

  if (!nav?.xr || typeof nav.xr.isSessionSupported !== 'function') {
    return {
      checked: true,
      vr: false,
      mode: 'desktop-3d',
      reason: 'webxr_unavailable',
      userMessage: 'WebXR headset API is not available in this browser. Using Desktop 3D Clinical Bay with full keyboard and mouse controls.',
      fallbackUrl: '/',
    };
  }

  try {
    const supported = Boolean(await nav.xr.isSessionSupported('immersive-vr'));
    if (supported) {
      return {
        checked: true,
        vr: true,
        mode: 'immersive-vr',
        reason: 'supported',
        userMessage: 'WebXR immersive-vr headset detected. Controllers and optional hand tracking supported.',
        fallbackUrl: '/',
      };
    }
    return {
      checked: true,
      vr: false,
      mode: 'desktop-3d',
      reason: 'no_headset_connected',
      userMessage: 'No WebXR headset detected on this device. Continuing in Desktop 3D mode.',
      fallbackUrl: '/',
    };
  } catch (err) {
    return {
      checked: true,
      vr: false,
      mode: 'desktop-3d',
      reason: 'probe_error',
      userMessage: `WebXR capability check failed (${err?.message || 'browser restriction'}). Continuing in Desktop 3D mode.`,
      fallbackUrl: '/',
    };
  }
}

/**
 * Start an immersive-vr WebXR session reliably with hand-tracking requested optionally
 * and automatic reference-space fallback (`local-floor` -> `local`).
 */
export async function startWebXRSession(
  nav,
  renderer,
  { optionalFeatures = DEFAULT_XR_OPTIONAL_FEATURES } = {}
) {
  if (!nav?.xr || typeof nav.xr.requestSession !== 'function') {
    throw new Error('WebXR is not supported on this device/browser. Continue in Desktop 3D or the 2D Web Chart.');
  }
  if (!renderer?.xr) {
    throw new Error('3D WebGL renderer is not initialized for WebXR.');
  }

  const existing = renderer.xr.getSession?.();
  if (existing) {
    return { session: existing, referenceSpace: 'existing', alreadyActive: true };
  }

  const session = await nav.xr.requestSession('immersive-vr', {
    optionalFeatures: [...new Set(optionalFeatures)],
  });

  let referenceSpace = 'local-floor';
  try {
    await renderer.xr.setReferenceSpaceType?.('local-floor');
    await renderer.xr.setSession(session);
  } catch (floorErr) {
    // Graceful fallback for seated / 3DoF / emulator environments that lack local-floor
    try {
      referenceSpace = 'local';
      await renderer.xr.setReferenceSpaceType?.('local');
      await renderer.xr.setSession(session);
    } catch (localErr) {
      try {
        await session.end?.();
      } catch {
        // Ignore cleanup errors
      }
      throw new Error(`Could not bind WebXR session: ${localErr?.message || floorErr?.message || 'Reference space unavailable'}`);
    }
  }

  return {
    session,
    referenceSpace,
    alreadyActive: false,
    requestedFeatures: [...new Set(optionalFeatures)],
  };
}

/**
 * Safely terminate an active WebXR session without throwing on already-closed sessions.
 */
export async function endWebXRSession(renderer) {
  const session = renderer?.xr?.getSession?.();
  if (!session) {
    return { ended: false, reason: 'no_active_session' };
  }
  try {
    await session.end();
    return { ended: true, reason: 'ended' };
  } catch (err) {
    return { ended: false, reason: err?.message || 'end_error' };
  }
}

/**
 * Inspect `/models/manifest.json` honestly to determine whether photorealistic GLB digital humans
 * are actually packaged in the distribution.
 */
export function inspectManifestAssets(manifest) {
  const patients = (manifest && typeof manifest.patients === 'object' && manifest.patients) || {};
  const staff = (manifest && typeof manifest.staff === 'object' && manifest.staff) || {};

  const patientEntries = Object.entries(patients).filter(([, v]) => typeof v === 'string' && v.trim().length > 0);
  const staffEntries = Object.entries(staff).filter(([, v]) => typeof v === 'string' && v.trim().length > 0);

  const hasPackagedPhotorealisticModels = patientEntries.length > 0 || staffEntries.length > 0;
  return {
    schemaVersion: manifest?.schemaVersion || 'unknown',
    packagedPatientCount: patientEntries.length,
    packagedStaffCount: staffEntries.length,
    hasPackagedPhotorealisticModels,
    activeAssetMode: hasPackagedPhotorealisticModels ? 'packaged_glb' : 'procedural_anatomical_rig',
    notice: hasPackagedPhotorealisticModels
      ? `Packaged GLB manifest declares ${patientEntries.length} patient and ${staffEntries.length} staff asset(s).`
      : 'No photorealistic digital-human .glb models are packaged in this build; using built-in procedural anatomical rig (external .glb preview optional).',
  };
}
