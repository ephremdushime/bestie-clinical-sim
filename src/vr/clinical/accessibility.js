/**
 * Accessibility & Comfort Configuration Engine.
 * Part VIII Section 12 of the Bestie Engineering Protocol (Phase 8).
 *
 * Provides WCAG 2.1 AA compliant accessibility utilities, camera stances,
 * seated mode eye-height calculation, subtitle formatting, and keyboard shortcuts.
 */

export const DEFAULT_ACCESSIBILITY_SETTINGS = {
  seatedMode: false,
  heightOffset: 0.0,
  snapTurnAngle: 45,
  comfortVignette: true,
  reducedMotion: false,
  subtitlesEnabled: true,
  subtitleSize: 'medium', // 'standard' (14px), 'medium' (17px), 'large' (21px)
  subtitleContrast: 'high', // 'high' (solid black), 'standard' (dark slate)
  audioDescriptions: true,
  highContrastMode: false,
};

export const ACCESSIBILITY_STANCES = {
  'bedside-right': { label: 'Bedside (Right)', cam: [0.85, 1.45, -0.65], target: [0.0, 1.15, -1.45], shortcut: '1' },
  'bedside-left': { label: 'Bedside (Left)', cam: [-0.85, 1.45, -0.65], target: [0.0, 1.15, -1.45], shortcut: '2' },
  'head-of-bed': { label: 'Airway / Head', cam: [0.0, 1.55, -2.15], target: [0.0, 1.05, -1.35], shortcut: '3' },
  'foot-of-bed': { label: 'Foot of Bed', cam: [0.0, 1.45, 0.45], target: [0.0, 1.15, -1.45], shortcut: '4' },
  'back-exam': { label: 'Posterior Thorax', cam: [0.35, 1.45, -2.05], target: [0.0, 1.15, -1.45], shortcut: '5' },
};

/**
 * Calculate virtual eye level based on standing vs seated mode and fine user height offset.
 */
export function calculateEyeHeight(settings = {}) {
  const baseStandingHeight = 1.65;
  const baseSeatedHeight = 1.25;
  const isSeated = !!settings.seatedMode;
  const offset = parseFloat(settings.heightOffset || 0.0);
  const base = isSeated ? baseSeatedHeight : baseStandingHeight;
  return parseFloat((base + offset).toFixed(2));
}

/**
 * Resolve subtitle styling according to user text size and contrast preferences.
 */
export function resolveSubtitleStyle(settings = {}) {
  const sizeMap = {
    standard: { fontSize: '14px', padding: '6px 12px' },
    medium: { fontSize: '17px', padding: '8px 16px' },
    large: { fontSize: '21px', padding: '10px 20px' },
  };
  const contrastMap = {
    high: { background: 'rgba(0, 0, 0, 0.94)', color: '#ffffff', border: '1px solid #38bdf8' },
    standard: { background: 'rgba(15, 23, 42, 0.88)', color: '#f1f5f9', border: '1px solid #334155' },
  };

  const sz = sizeMap[settings.subtitleSize] || sizeMap.medium;
  const ct = contrastMap[settings.subtitleContrast] || contrastMap.high;

  return {
    ...sz,
    ...ct,
    borderRadius: '8px',
    lineHeight: 1.5,
    maxWidth: '85%',
  };
}

/**
 * Handle desktop non-VR accessibility keyboard navigation.
 */
export function handleKeyboardNavigation(event, handlers = {}) {
  if (!event || !event.code) return false;

  // If user is actively typing in a text field, do not hijack movement keys
  const activeEl = typeof document !== 'undefined' ? document.activeElement : null;
  if (activeEl && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA')) {
    if (event.code === 'Escape' && handlers.onEscape) {
      handlers.onEscape();
      return true;
    }
    return false;
  }

  switch (event.code) {
    case 'KeyW':
    case 'ArrowUp':
      if (handlers.onMoveForward) { handlers.onMoveForward(); return true; }
      break;
    case 'KeyS':
    case 'ArrowDown':
      if (handlers.onMoveBackward) { handlers.onMoveBackward(); return true; }
      break;
    case 'KeyA':
      if (handlers.onToggleAccessibility) { handlers.onToggleAccessibility(); return true; }
      if (handlers.onStrafeLeft) { handlers.onStrafeLeft(); return true; }
      break;
    case 'ArrowLeft':
      if (handlers.onStrafeLeft) { handlers.onStrafeLeft(); return true; }
      break;
    case 'KeyD':
    case 'ArrowRight':
      if (handlers.onStrafeRight) { handlers.onStrafeRight(); return true; }
      break;
    case 'KeyQ':
      if (handlers.onSnapTurnLeft) { handlers.onSnapTurnLeft(); return true; }
      break;
    case 'KeyE':
      if (handlers.onSnapTurnRight) { handlers.onSnapTurnRight(); return true; }
      break;
    case 'Digit1':
      if (handlers.onSetStance) { handlers.onSetStance('bedside-right'); return true; }
      break;
    case 'Digit2':
      if (handlers.onSetStance) { handlers.onSetStance('bedside-left'); return true; }
      break;
    case 'Digit3':
      if (handlers.onSetStance) { handlers.onSetStance('head-of-bed'); return true; }
      break;
    case 'Digit4':
      if (handlers.onSetStance) { handlers.onSetStance('foot-of-bed'); return true; }
      break;
    case 'Digit5':
      if (handlers.onSetStance) { handlers.onSetStance('back-exam'); return true; }
      break;
    case 'KeyP':
      if (handlers.onToggleProfiler) { handlers.onToggleProfiler(); return true; }
      break;
    case 'KeyC':
      if (handlers.onToggleSubtitles) { handlers.onToggleSubtitles(); return true; }
      break;
    case 'KeyM':
    case 'KeyA':
      if (handlers.onToggleAccessibility) { handlers.onToggleAccessibility(); return true; }
      break;
    case 'Escape':
      if (handlers.onEscape) { handlers.onEscape(); return true; }
      break;
  }
  return false;
}
