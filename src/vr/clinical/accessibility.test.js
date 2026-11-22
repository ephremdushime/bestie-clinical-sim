import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_ACCESSIBILITY_SETTINGS,
  ACCESSIBILITY_STANCES,
  calculateEyeHeight,
  resolveSubtitleStyle,
  handleKeyboardNavigation,
} from './accessibility.js';

test('calculateEyeHeight computes standing, seated, and offset eye levels', () => {
  // Standing default (1.65m)
  assert.equal(calculateEyeHeight({ seatedMode: false, heightOffset: 0.0 }), 1.65);

  // Seated / Wheelchair default (1.25m)
  assert.equal(calculateEyeHeight({ seatedMode: true, heightOffset: 0.0 }), 1.25);

  // Seated with custom offset (-0.10m -> 1.15m)
  assert.equal(calculateEyeHeight({ seatedMode: true, heightOffset: -0.10 }), 1.15);

  // Standing with tall offset (+0.20m -> 1.85m)
  assert.equal(calculateEyeHeight({ seatedMode: false, heightOffset: 0.20 }), 1.85);
});

test('resolveSubtitleStyle applies size and contrast presets according to WCAG requirements', () => {
  // Standard size, high contrast
  const st1 = resolveSubtitleStyle({ subtitleSize: 'standard', subtitleContrast: 'high' });
  assert.equal(st1.fontSize, '14px');
  assert.equal(st1.background, 'rgba(0, 0, 0, 0.94)');
  assert.equal(st1.color, '#ffffff');

  // Large size, standard contrast
  const st2 = resolveSubtitleStyle({ subtitleSize: 'large', subtitleContrast: 'standard' });
  assert.equal(st2.fontSize, '21px');
  assert.equal(st2.color, '#f1f5f9');

  // Default fallback
  const stDef = resolveSubtitleStyle();
  assert.equal(stDef.fontSize, '17px');
});

test('ACCESSIBILITY_STANCES defines all 5 required clinical views with shortcuts', () => {
  const keys = Object.keys(ACCESSIBILITY_STANCES);
  assert.deepEqual(keys, ['bedside-right', 'bedside-left', 'head-of-bed', 'foot-of-bed', 'back-exam']);

  assert.equal(ACCESSIBILITY_STANCES['bedside-right'].shortcut, '1');
  assert.equal(ACCESSIBILITY_STANCES['head-of-bed'].shortcut, '3');
  assert.equal(ACCESSIBILITY_STANCES['back-exam'].shortcut, '5');
});

test('handleKeyboardNavigation dispatches correct actions for movement, stances, and modals', () => {
  let stanceCalled = null;
  let profilerToggled = false;
  let subtitlesToggled = false;
  let accessToggled = false;
  let forwardCalled = false;
  let snapLeftCalled = false;

  const handlers = {
    onSetStance: (s) => { stanceCalled = s; },
    onToggleProfiler: () => { profilerToggled = true; },
    onToggleSubtitles: () => { subtitlesToggled = true; },
    onToggleAccessibility: () => { accessToggled = true; },
    onMoveForward: () => { forwardCalled = true; },
    onSnapTurnLeft: () => { snapLeftCalled = true; },
  };

  // Hotkey 1 -> Bedside Right
  assert.equal(handleKeyboardNavigation({ code: 'Digit1' }, handlers), true);
  assert.equal(stanceCalled, 'bedside-right');

  // Hotkey 4 -> Foot of Bed
  assert.equal(handleKeyboardNavigation({ code: 'Digit4' }, handlers), true);
  assert.equal(stanceCalled, 'foot-of-bed');

  // KeyP -> Toggle Profiler
  assert.equal(handleKeyboardNavigation({ code: 'KeyP' }, handlers), true);
  assert.equal(profilerToggled, true);

  // KeyC -> Toggle Subtitles
  assert.equal(handleKeyboardNavigation({ code: 'KeyC' }, handlers), true);
  assert.equal(subtitlesToggled, true);

  // KeyA -> Toggle Accessibility modal
  assert.equal(handleKeyboardNavigation({ code: 'KeyA' }, handlers), true);
  assert.equal(accessToggled, true);

  // KeyW -> Move forward
  assert.equal(handleKeyboardNavigation({ code: 'KeyW' }, handlers), true);
  assert.equal(forwardCalled, true);

  // KeyQ -> Snap turn left
  assert.equal(handleKeyboardNavigation({ code: 'KeyQ' }, handlers), true);
  assert.equal(snapLeftCalled, true);

  // Unhandled key returns false
  assert.equal(handleKeyboardNavigation({ code: 'KeyZ' }, handlers), false);
});
