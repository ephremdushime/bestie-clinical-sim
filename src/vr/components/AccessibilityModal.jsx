import React from 'react';

/**
 * Accessibility & Comfort Settings Modal for Bestie Virtual Teaching Hospital.
 * Part VIII Section 12 of the Bestie Engineering Protocol (Phase 8).
 *
 * Implements WCAG 2.1 AA compliant controls for:
 *   - Seated mode / Wheelchair height calibration.
 *   - Motion sickness mitigation (Snap turn angles & comfort vignette).
 *   - Subtitles, closed captions, and audio descriptions.
 *   - Desktop keyboard navigation hotkeys reference.
 */
export function AccessibilityModal({
  isOpen,
  onClose,
  settings = {},
  onUpdateSettings = () => {},
  onSetCameraStance = () => {},
  currentStance = 'bedside-right',
}) {
  if (!isOpen) return null;

  const {
    seatedMode = false,
    heightOffset = 0.0,
    snapTurnAngle = 45,
    comfortVignette = true,
    subtitlesEnabled = true,
    subtitleSize = 'medium',
    subtitleContrast = 'high',
    audioDescriptions = true,
    highContrastMode = false,
  } = settings;

  const update = (key, value) => {
    onUpdateSettings({ ...settings, [key]: value });
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="accessibility-modal-title"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 9999,
        background: 'rgba(2, 6, 23, 0.78)',
        backdropFilter: 'blur(8px)',
        display: 'grid',
        placeItems: 'center',
        padding: 16,
        overflowY: 'auto',
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        style={{
          background: highContrastMode ? '#000000' : '#0f172a',
          border: highContrastMode ? '2px solid #38bdf8' : '1px solid #334155',
          borderRadius: 16,
          width: '100%',
          maxWidth: 640,
          color: '#f8fafc',
          boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.65)',
          overflow: 'hidden',
          display: 'flex',
          flexDirection: 'column',
          maxHeight: '90vh',
        }}
      >
        {/* Header */}
        <div
          style={{
            padding: '16px 20px',
            borderBottom: '1px solid #1e293b',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            background: '#1e293b',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span style={{ fontSize: 22 }}>♿</span>
            <div>
              <h2 id="accessibility-modal-title" style={{ margin: 0, fontSize: 18, fontWeight: 700, color: '#f1f5f9' }}>
                Accessibility & Comfort Settings
              </h2>
              <p style={{ margin: '2px 0 0', fontSize: 12, color: '#94a3b8' }}>
                Phase 8 (Part VIII Section 12) Meta Quest & Desktop Controls
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close accessibility settings"
            style={{
              background: '#334155',
              border: 'none',
              color: '#cbd5e1',
              borderRadius: 8,
              width: 32,
              height: 32,
              cursor: 'pointer',
              fontWeight: 700,
              fontSize: 16,
            }}
          >
            ✕
          </button>
        </div>

        {/* Body content */}
        <div style={{ padding: '20px', overflowY: 'auto', display: 'grid', gap: 24, fontSize: 14 }}>
          {/* Section 1: Seated Mode & Height Offset */}
          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700, color: '#38bdf8' }}>
              1. Ergonomics & Seated Mode
            </h3>
            <p style={{ margin: 0, color: '#94a3b8', fontSize: 13, lineHeight: 1.5 }}>
              Calibrate virtual eye level so you can interact with the patient and bedside monitor comfortably whether standing, seated at a desk, or in a wheelchair.
            </p>

            <div style={{ display: 'flex', gap: 12, marginTop: 4 }}>
              <button
                type="button"
                data-testid="stance-standing-btn"
                onClick={() => {
                  update('seatedMode', false);
                  update('heightOffset', 0.0);
                }}
                style={{
                  flex: 1,
                  padding: '10px 14px',
                  borderRadius: 8,
                  border: !seatedMode ? '2px solid #38bdf8' : '1px solid #334155',
                  background: !seatedMode ? '#0369a1' : '#1e293b',
                  color: '#fff',
                  cursor: 'pointer',
                  fontWeight: 600,
                  fontSize: 13,
                }}
              >
                🚶 Standing (1.65 m)
              </button>
              <button
                type="button"
                data-testid="stance-seated-btn"
                onClick={() => {
                  update('seatedMode', true);
                  update('heightOffset', -0.35);
                }}
                style={{
                  flex: 1,
                  padding: '10px 14px',
                  borderRadius: 8,
                  border: seatedMode ? '2px solid #38bdf8' : '1px solid #334155',
                  background: seatedMode ? '#0369a1' : '#1e293b',
                  color: '#fff',
                  cursor: 'pointer',
                  fontWeight: 600,
                  fontSize: 13,
                }}
              >
                🪑 Seated / Wheelchair (1.25 m)
              </button>
            </div>

            <div style={{ marginTop: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: '#cbd5e1', marginBottom: 4 }}>
                <span>Fine Height Calibration:</span>
                <b>{heightOffset >= 0 ? `+${heightOffset.toFixed(2)}` : heightOffset.toFixed(2)} m</b>
              </div>
              <input
                type="range"
                min="-0.50"
                max="0.50"
                step="0.05"
                value={heightOffset}
                aria-label="Virtual eye height offset in meters"
                onChange={(e) => update('heightOffset', parseFloat(e.target.value))}
                style={{ width: '100%', accentColor: '#38bdf8' }}
              />
            </div>
          </section>

          {/* Section 2: Motion Sickness Mitigation & Turning */}
          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700, color: '#38bdf8' }}>
              2. Motion Comfort & Locomotion
            </h3>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontWeight: 600, color: '#f1f5f9' }}>Comfort Vignette (FOV Tunneling)</div>
                <div style={{ fontSize: 12, color: '#94a3b8' }}>Darkens peripheral vision during locomotion to prevent motion sickness.</div>
              </div>
              <input
                type="checkbox"
                checked={comfortVignette}
                aria-label="Toggle comfort vignette"
                onChange={(e) => update('comfortVignette', e.target.checked)}
                style={{ width: 20, height: 20, accentColor: '#38bdf8', cursor: 'pointer' }}
              />
            </div>

            <div style={{ marginTop: 6 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: '#f1f5f9', marginBottom: 6 }}>
                Thumbstick Snap Turn Angle:
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                {[30, 45, 90, 0].map((deg) => (
                  <button
                    key={deg}
                    type="button"
                    onClick={() => update('snapTurnAngle', deg)}
                    style={{
                      flex: 1,
                      padding: '8px 10px',
                      borderRadius: 6,
                      border: snapTurnAngle === deg ? '2px solid #38bdf8' : '1px solid #334155',
                      background: snapTurnAngle === deg ? '#0369a1' : '#1e293b',
                      color: '#fff',
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: 'pointer',
                    }}
                  >
                    {deg === 0 ? 'Smooth' : `${deg}°`}
                  </button>
                ))}
              </div>
            </div>

            <div style={{ marginTop: 6 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: '#f1f5f9', marginBottom: 6 }}>
                Instant Clinical Stance Teleport:
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {[
                  ['bedside-right', 'Bedside (R)'],
                  ['bedside-left', 'Bedside (L)'],
                  ['head-of-bed', 'Airway / Head'],
                  ['foot-of-bed', 'Foot of Bed'],
                  ['back-exam', 'Back Exam'],
                ].map(([sKey, label]) => (
                  <button
                    key={sKey}
                    type="button"
                    onClick={() => onSetCameraStance(sKey)}
                    style={{
                      padding: '6px 10px',
                      borderRadius: 6,
                      border: currentStance === sKey ? '2px solid #06b6d4' : '1px solid #334155',
                      background: currentStance === sKey ? '#0e7490' : '#1e293b',
                      color: '#fff',
                      fontSize: 12,
                      cursor: 'pointer',
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </section>

          {/* Section 3: Subtitles & Closed Captions */}
          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700, color: '#38bdf8' }}>
              3. Subtitles & Closed Captions
            </h3>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontWeight: 600, color: '#f1f5f9' }}>Display Closed Captions</div>
                <div style={{ fontSize: 12, color: '#94a3b8' }}>Shows spoken patient and staff dialogue in real time.</div>
              </div>
              <input
                type="checkbox"
                checked={subtitlesEnabled}
                aria-label="Toggle subtitles enabled"
                onChange={(e) => update('subtitlesEnabled', e.target.checked)}
                style={{ width: 20, height: 20, accentColor: '#38bdf8', cursor: 'pointer' }}
              />
            </div>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontWeight: 600, color: '#f1f5f9' }}>Non-Speech Audio Descriptions</div>
                <div style={{ fontSize: 12, color: '#94a3b8' }}>Transcribes auscultation findings, monitor alarms, and ambient clinical events.</div>
              </div>
              <input
                type="checkbox"
                checked={audioDescriptions}
                aria-label="Toggle non-speech audio descriptions"
                onChange={(e) => update('audioDescriptions', e.target.checked)}
                style={{ width: 20, height: 20, accentColor: '#38bdf8', cursor: 'pointer' }}
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginTop: 4 }}>
              <div>
                <label style={{ fontSize: 12, color: '#cbd5e1', display: 'block', marginBottom: 4 }}>Subtitle Text Size</label>
                <select
                  value={subtitleSize}
                  onChange={(e) => update('subtitleSize', e.target.value)}
                  style={{
                    width: '100%',
                    padding: '8px 10px',
                    borderRadius: 6,
                    border: '1px solid #334155',
                    background: '#1e293b',
                    color: '#fff',
                    fontSize: 13,
                  }}
                >
                  <option value="standard">Standard (14px)</option>
                  <option value="medium">Medium (17px)</option>
                  <option value="large">Large (21px)</option>
                </select>
              </div>

              <div>
                <label style={{ fontSize: 12, color: '#cbd5e1', display: 'block', marginBottom: 4 }}>Contrast & Background</label>
                <select
                  value={subtitleContrast}
                  onChange={(e) => update('subtitleContrast', e.target.value)}
                  style={{
                    width: '100%',
                    padding: '8px 10px',
                    borderRadius: 6,
                    border: '1px solid #334155',
                    background: '#1e293b',
                    color: '#fff',
                    fontSize: 13,
                  }}
                >
                  <option value="high">High Contrast (Solid Black)</option>
                  <option value="standard">Standard (Dark Slate)</option>
                </select>
              </div>
            </div>
          </section>

          {/* Section 4: Desktop Keyboard Controls Reference */}
          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700, color: '#38bdf8' }}>
              4. Desktop Keyboard Navigation Guide
            </h3>
            <div
              style={{
                background: '#090d16',
                border: '1px solid #1e293b',
                borderRadius: 8,
                padding: '10px 14px',
                display: 'grid',
                gridTemplateColumns: '1fr 1fr',
                gap: 8,
                fontSize: 12,
                color: '#cbd5e1',
              }}
            >
              <div><kbd style={kbdStyle}>W</kbd> <kbd style={kbdStyle}>A</kbd> <kbd style={kbdStyle}>S</kbd> <kbd style={kbdStyle}>D</kbd> / Arrows : Walk / Strafe</div>
              <div><kbd style={kbdStyle}>Q</kbd> / <kbd style={kbdStyle}>E</kbd> : Snap Turn (45°)</div>
              <div><kbd style={kbdStyle}>1</kbd> - <kbd style={kbdStyle}>5</kbd> : Teleport Stances</div>
              <div><kbd style={kbdStyle}>T</kbd> : Push-To-Talk / Ask</div>
              <div><kbd style={kbdStyle}>C</kbd> : Toggle Subtitles</div>
              <div><kbd style={kbdStyle}>P</kbd> : Toggle VR Profiler</div>
              <div><kbd style={kbdStyle}>A</kbd> : Open Settings</div>
              <div><kbd style={kbdStyle}>Esc</kbd> : Close Active Modal</div>
            </div>
          </section>
        </div>

        {/* Footer */}
        <div
          style={{
            padding: '12px 20px',
            borderTop: '1px solid #1e293b',
            display: 'flex',
            justifyContent: 'flex-end',
            background: '#1e293b',
          }}
        >
          <button
            type="button"
            onClick={onClose}
            style={{
              padding: '8px 18px',
              borderRadius: 8,
              border: 'none',
              background: '#0284c7',
              color: '#fff',
              fontWeight: 600,
              fontSize: 13,
              cursor: 'pointer',
            }}
          >
            Apply & Close
          </button>
        </div>
      </div>
    </div>
  );
}

const kbdStyle = {
  background: '#334155',
  color: '#f8fafc',
  padding: '2px 6px',
  borderRadius: 4,
  fontWeight: 700,
  fontSize: 11,
  fontFamily: 'monospace',
};
