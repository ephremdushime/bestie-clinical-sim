import React, { useState, useEffect, useRef } from 'react';
import { BEDSIDE_PROCEDURES } from '../clinical/procedures.js';
export { BEDSIDE_PROCEDURES };

export function BedsideProcedureModal({
  isOpen,
  onClose,
  initialProcedure = 'iv_cannulation',
  onProcedureComplete,
  stethAudio,
}) {
  const [activeProcKey, setActiveProcKey] = useState(initialProcedure);
  const [currentStepIdx, setCurrentStepIdx] = useState(0);
  const [completedSteps, setCompletedSteps] = useState({});
  const [isAnimating, setIsAnimating] = useState(false);
  const [flashbackVisible, setFlashbackVisible] = useState(false);
  const [chestRiseActive, setChestRiseActive] = useState(false);
  const [procedureStatus, setProcedureStatus] = useState('in_progress'); // in_progress | completed
  const [clinicalFeedback, setClinicalFeedback] = useState(null);

  const proc = BEDSIDE_PROCEDURES[activeProcKey] || BEDSIDE_PROCEDURES.iv_cannulation;
  const currentStep = proc.steps[currentStepIdx];

  useEffect(() => {
    if (initialProcedure && BEDSIDE_PROCEDURES[initialProcedure]) {
      setActiveProcKey(initialProcedure);
      setCurrentStepIdx(0);
      setCompletedSteps({});
      setProcedureStatus('in_progress');
      setClinicalFeedback(null);
      setFlashbackVisible(false);
      setChestRiseActive(false);
    }
  }, [initialProcedure, isOpen]);

  const handleExecuteStep = () => {
    if (isAnimating || procedureStatus === 'completed') return;
    setIsAnimating(true);

    const stepId = currentStep.id;

    // Trigger authentic Web Audio sound effects
    if (activeProcKey === 'iv_cannulation') {
      if (stepId === 'ppe_tourniquet') {
        stethAudio?.playTourniquetSnap?.();
      } else if (stepId === 'chlorhexidine_prep') {
        stethAudio?.playChlorhexidineSwab?.();
      } else if (stepId === 'venipuncture_flashback') {
        stethAudio?.playIvFlashback?.();
        setFlashbackVisible(true);
      } else if (stepId === 'advance_catheter') {
        stethAudio?.playPenlightClick?.();
      } else if (stepId === 'release_tourniquet_sharps') {
        stethAudio?.playTourniquetSnap?.();
      } else if (stepId === 'flush_and_dress') {
        stethAudio?.playIvFluidFlow?.();
      }
    } else if (activeProcKey === 'bvm_ventilation') {
      stethAudio?.playBvmSqueeze?.();
      setChestRiseActive(true);
      setTimeout(() => setChestRiseActive(false), 1400);
    } else if (activeProcKey === 'ecg_12_lead') {
      stethAudio?.playEcgElectrodeSnap?.();
    }

    setTimeout(() => {
      setIsAnimating(false);
      const nextCompleted = { ...completedSteps, [stepId]: true };
      setCompletedSteps(nextCompleted);

      setClinicalFeedback({
        type: 'success',
        title: `✓ ${currentStep.name} Executed`,
        rationale: currentStep.rationale,
      });

      if (currentStepIdx + 1 < proc.steps.length) {
        setCurrentStepIdx(currentStepIdx + 1);
      } else {
        // Procedure finished!
        setProcedureStatus('completed');
        stethAudio?.playAbcdeConsoleBeep?.(true);
        if (onProcedureComplete) {
          onProcedureComplete(activeProcKey, proc.title);
        }
      }
    }, 650);
  };

  const handleSelectProcedure = (key) => {
    setActiveProcKey(key);
    setCurrentStepIdx(0);
    setCompletedSteps({});
    setProcedureStatus('in_progress');
    setClinicalFeedback(null);
    setFlashbackVisible(false);
    setChestRiseActive(false);
  };

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 9999,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: 'rgba(2, 6, 23, 0.82)',
        backdropFilter: 'blur(8px)',
        padding: '16px',
        fontFamily: 'Inter, system-ui, -apple-system, sans-serif',
      }}
    >
      <div
        style={{
          width: '100%',
          maxWidth: '880px',
          maxHeight: '92vh',
          backgroundColor: '#0f172a',
          border: '1px solid #334155',
          borderRadius: '16px',
          boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.7), 0 0 40px rgba(56, 189, 248, 0.15)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          color: '#f8fafc',
        }}
      >
        {/* Header Bar */}
        <div
          style={{
            padding: '16px 24px',
            backgroundColor: '#1e293b',
            borderBottom: '1px solid #334155',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div
              style={{
                width: '40px',
                height: '40px',
                borderRadius: '10px',
                backgroundColor: '#0284c7',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: '20px',
                boxShadow: '0 0 15px rgba(2, 132, 199, 0.5)',
              }}
            >
              💉
            </div>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 700, letterSpacing: '-0.01em' }}>
                  Interactive Bedside Clinical Procedure Station
                </h2>
                <span
                  style={{
                    fontSize: '0.75rem',
                    padding: '2px 8px',
                    borderRadius: '9999px',
                    backgroundColor: procedureStatus === 'completed' ? '#059669' : '#0369a1',
                    color: '#ffffff',
                    fontWeight: 600,
                  }}
                >
                  {procedureStatus === 'completed' ? '✓ PROCEDURE COMPLETE' : 'IN PROGRESS'}
                </span>
              </div>
              <p style={{ margin: 0, fontSize: '0.8rem', color: '#94a3b8' }}>
                Tactile Step-by-Step Hands-On Resuscitation Skills · OSCE Gold Standard
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            aria-label="Close procedure modal"
            style={{
              background: 'transparent',
              border: 'none',
              color: '#94a3b8',
              fontSize: '24px',
              cursor: 'pointer',
              padding: '6px 10px',
              borderRadius: '8px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              transition: 'all 0.15s ease',
            }}
            onMouseEnter={(e) => { e.currentTarget.style.color = '#ffffff'; e.currentTarget.style.backgroundColor = '#334155'; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = '#94a3b8'; e.currentTarget.style.backgroundColor = 'transparent'; }}
          >
            ✕
          </button>
        </div>

        {/* Procedure Selector Tabs */}
        <div
          style={{
            display: 'flex',
            backgroundColor: '#090d16',
            borderBottom: '1px solid #1e293b',
            padding: '4px 16px',
            gap: '8px',
            overflowX: 'auto',
          }}
        >
          {Object.values(BEDSIDE_PROCEDURES).map((p) => {
            const isSel = p.id === activeProcKey;
            return (
              <button
                key={p.id}
                onClick={() => handleSelectProcedure(p.id)}
                style={{
                  padding: '10px 16px',
                  backgroundColor: isSel ? '#1e293b' : 'transparent',
                  border: 'none',
                  borderBottom: isSel ? '2px solid #38bdf8' : '2px solid transparent',
                  color: isSel ? '#38bdf8' : '#94a3b8',
                  fontSize: '0.85rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  whiteSpace: 'nowrap',
                  transition: 'all 0.15s ease',
                }}
              >
                <span>{p.id === 'iv_cannulation' ? '🩸' : p.id === 'bvm_ventilation' ? '🫁' : '⚡'}</span>
                <span>{p.title}</span>
              </button>
            );
          })}
        </div>

        {/* Content Body */}
        <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
          {/* Left Column: Equipment & Anatomical Preview */}
          <div
            style={{
              width: '320px',
              backgroundColor: '#0c1322',
              borderRight: '1px solid #1e293b',
              padding: '18px',
              display: 'flex',
              flexDirection: 'column',
              gap: '16px',
              overflowY: 'auto',
            }}
          >
            <div>
              <span style={{ fontSize: '0.7rem', color: '#38bdf8', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                Clinical Indication
              </span>
              <p style={{ margin: '4px 0 0 0', fontSize: '0.82rem', color: '#cbd5e1', lineHeight: '1.4' }}>
                {proc.indication}
              </p>
            </div>

            {/* Visual Interactive Graphic / Canvas Simulation */}
            <div
              style={{
                height: '140px',
                borderRadius: '12px',
                backgroundColor: '#020617',
                border: '1px solid #1e293b',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                position: 'relative',
                overflow: 'hidden',
              }}
            >
              {activeProcKey === 'iv_cannulation' && (
                <div style={{ textAlign: 'center', position: 'relative', width: '100%', height: '100%' }}>
                  {/* Vein representation */}
                  <div
                    style={{
                      position: 'absolute',
                      top: '50%',
                      left: '10%',
                      right: '10%',
                      height: '14px',
                      backgroundColor: '#1e3a5f',
                      borderRadius: '7px',
                      transform: 'translateY(-50%)',
                      boxShadow: 'inset 0 0 8px rgba(30, 58, 95, 0.9)',
                    }}
                  />
                  {/* Cannula needle */}
                  <div
                    style={{
                      position: 'absolute',
                      top: '42%',
                      left: '35%',
                      width: '75px',
                      height: '4px',
                      backgroundColor: '#e2e8f0',
                      transform: 'rotate(18deg)',
                      transformOrigin: 'left center',
                      borderRadius: '2px',
                    }}
                  />
                  {/* Pink Hub */}
                  <div
                    style={{
                      position: 'absolute',
                      top: '32%',
                      left: '60%',
                      width: '24px',
                      height: '14px',
                      backgroundColor: '#ec4899',
                      borderRadius: '4px',
                      transform: 'rotate(18deg)',
                      boxShadow: '0 0 10px rgba(236, 72, 153, 0.6)',
                    }}
                  />
                  {/* Flashback Chamber */}
                  <div
                    style={{
                      position: 'absolute',
                      top: '26%',
                      left: '74%',
                      width: '18px',
                      height: '10px',
                      backgroundColor: flashbackVisible ? '#b91c1c' : '#475569',
                      border: '1px solid #cbd5e1',
                      borderRadius: '3px',
                      transition: 'background-color 0.4s ease',
                      boxShadow: flashbackVisible ? '0 0 12px #dc2626' : 'none',
                    }}
                  />
                  <span
                    style={{
                      position: 'absolute',
                      bottom: '8px',
                      left: 0,
                      right: 0,
                      fontSize: '0.72rem',
                      color: flashbackVisible ? '#f87171' : '#94a3b8',
                      fontWeight: 600,
                    }}
                  >
                    {flashbackVisible ? '🩸 PRIMARY BLOOD FLASHBACK VERIFIED' : 'Cephalic Vein Alignment · 20G Needle'}
                  </span>
                </div>
              )}

              {activeProcKey === 'bvm_ventilation' && (
                <div style={{ textAlign: 'center', position: 'relative', width: '100%', height: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
                  {/* Silicone Bag Animation */}
                  <div
                    style={{
                      width: isAnimating ? '65px' : '90px',
                      height: isAnimating ? '42px' : '52px',
                      borderRadius: '50%',
                      backgroundColor: '#38bdf8',
                      opacity: 0.85,
                      transition: 'all 0.35s ease',
                      boxShadow: '0 0 20px rgba(56, 189, 248, 0.4)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <span style={{ fontSize: '0.65rem', color: '#030712', fontWeight: 800 }}>1500 mL</span>
                  </div>
                  <div
                    style={{
                      marginTop: '8px',
                      fontSize: '0.72rem',
                      color: chestRiseActive ? '#4ade80' : '#94a3b8',
                      fontWeight: 600,
                    }}
                  >
                    {chestRiseActive ? '🫁 Symmetrical Bilateral Chest Rise' : 'E-C Clamp Airtight Seal · 15 L/min O2'}
                  </div>
                </div>
              )}

              {activeProcKey === 'ecg_12_lead' && (
                <div style={{ textAlign: 'center', position: 'relative', width: '100%', height: '100%', padding: '12px' }}>
                  {/* Torso & Electrodes */}
                  <div style={{ display: 'flex', justifyContent: 'center', gap: '8px', marginTop: '14px' }}>
                    {['V1 (Red)', 'V2 (Yel)', 'V3 (Grn)', 'V4 (Brn)', 'V5 (Blk)', 'V6 (Vio)'].map((l, i) => {
                      const placed = completedSteps['v1_v2_placement'] && (i <= 1) ||
                                     completedSteps['v4_then_v3'] && (i <= 3) ||
                                     completedSteps['v5_v6_placement'];
                      return (
                        <div
                          key={l}
                          style={{
                            width: '18px',
                            height: '18px',
                            borderRadius: '50%',
                            backgroundColor: placed ? '#22c55e' : '#334155',
                            border: '2px solid #cbd5e1',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            fontSize: '0.6rem',
                            fontWeight: 700,
                            color: '#ffffff',
                            transition: 'all 0.3s ease',
                            boxShadow: placed ? '0 0 8px #22c55e' : 'none',
                          }}
                        >
                          {i + 1}
                        </div>
                      );
                    })}
                  </div>
                  <span
                    style={{
                      position: 'absolute',
                      bottom: '8px',
                      left: 0,
                      right: 0,
                      fontSize: '0.72rem',
                      color: completedSteps['v5_v6_placement'] ? '#4ade80' : '#94a3b8',
                      fontWeight: 600,
                    }}
                  >
                    {completedSteps['v5_v6_placement'] ? '⚡ All 6 Precordial Leads Attached' : 'Wilson Central Terminal · 4th/5th ICS'}
                  </span>
                </div>
              )}
            </div>

            {/* Sterile Equipment Checklist */}
            <div>
              <span style={{ fontSize: '0.7rem', color: '#94a3b8', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                Sterile Equipment Prepared
              </span>
              <ul style={{ margin: '6px 0 0 0', paddingLeft: '16px', fontSize: '0.76rem', color: '#94a3b8', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                {proc.equipment.map((item, idx) => (
                  <li key={idx} style={{ lineHeight: '1.3' }}>{item}</li>
                ))}
              </ul>
            </div>
          </div>

          {/* Right Column: Step-by-Step Interactive Workflow */}
          <div
            style={{
              flex: 1,
              padding: '24px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              overflowY: 'auto',
            }}
          >
            <div>
              {/* Stepper Progress Bar */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '20px' }}>
                {proc.steps.map((st, idx) => {
                  const isDone = completedSteps[st.id];
                  const isCurrent = idx === currentStepIdx && procedureStatus !== 'completed';
                  return (
                    <div
                      key={st.id}
                      style={{
                        flex: 1,
                        height: '6px',
                        borderRadius: '3px',
                        backgroundColor: isDone ? '#22c55e' : isCurrent ? '#38bdf8' : '#334155',
                        transition: 'background-color 0.3s ease',
                      }}
                    />
                  );
                })}
              </div>

              {/* Active Step Details */}
              {procedureStatus !== 'completed' && currentStep ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#38bdf8', fontWeight: 700, textTransform: 'uppercase' }}>
                      Step {currentStepIdx + 1} of {proc.steps.length}
                    </span>
                    <h3 style={{ margin: '4px 0 0 0', fontSize: '1.2rem', fontWeight: 700, color: '#ffffff' }}>
                      {currentStep.name}
                    </h3>
                  </div>

                  <div
                    style={{
                      padding: '16px',
                      borderRadius: '12px',
                      backgroundColor: '#1e293b',
                      border: '1px solid #334155',
                      lineHeight: '1.5',
                      fontSize: '0.92rem',
                      color: '#e2e8f0',
                    }}
                  >
                    {currentStep.instruction}
                  </div>

                  <div
                    style={{
                      padding: '12px 16px',
                      borderRadius: '10px',
                      backgroundColor: '#0c2438',
                      borderLeft: '4px solid #0284c7',
                      fontSize: '0.82rem',
                      color: '#bae6fd',
                      lineHeight: '1.4',
                    }}
                  >
                    <strong>Clinical Rationale:</strong> {currentStep.rationale}
                  </div>
                </div>
              ) : (
                /* Completed State */
                <div style={{ textAlign: 'center', padding: '32px 16px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '16px' }}>
                  <div
                    style={{
                      width: '64px',
                      height: '64px',
                      borderRadius: '50%',
                      backgroundColor: '#059669',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontSize: '32px',
                      boxShadow: '0 0 30px rgba(5, 150, 105, 0.6)',
                    }}
                  >
                    ✓
                  </div>
                  <div>
                    <h3 style={{ margin: 0, fontSize: '1.35rem', fontWeight: 800, color: '#34d399' }}>
                      {proc.title} Successfully Completed!
                    </h3>
                    <p style={{ margin: '6px 0 0 0', fontSize: '0.88rem', color: '#cbd5e1', maxWidth: '480px' }}>
                      All sterile procedural steps executed according to international resuscitation standards. Clinical chart, eMAR, and patient telemetry updated.
                    </p>
                  </div>
                </div>
              )}

              {/* Feedback Alert */}
              {clinicalFeedback && (
                <div
                  style={{
                    marginTop: '16px',
                    padding: '12px 16px',
                    borderRadius: '10px',
                    backgroundColor: '#064e3b',
                    border: '1px solid #059669',
                    fontSize: '0.84rem',
                    color: '#d1fae5',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '4px',
                  }}
                >
                  <strong style={{ color: '#6ee7b7' }}>{clinicalFeedback.title}</strong>
                  <span style={{ fontSize: '0.78rem', color: '#a7f3d0' }}>{clinicalFeedback.rationale}</span>
                </div>
              )}
            </div>

            {/* Action Bar */}
            <div
              style={{
                marginTop: '24px',
                paddingTop: '16px',
                borderTop: '1px solid #1e293b',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
              }}
            >
              <button
                onClick={onClose}
                style={{
                  padding: '10px 18px',
                  backgroundColor: 'transparent',
                  border: '1px solid #475569',
                  borderRadius: '10px',
                  color: '#cbd5e1',
                  fontSize: '0.88rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                }}
                onMouseEnter={(e) => { e.currentTarget.style.backgroundColor = '#1e293b'; }}
                onMouseLeave={(e) => { e.currentTarget.style.backgroundColor = 'transparent'; }}
              >
                Close Station
              </button>

              {procedureStatus !== 'completed' ? (
                <button
                  onClick={handleExecuteStep}
                  disabled={isAnimating}
                  style={{
                    padding: '12px 24px',
                    backgroundColor: isAnimating ? '#0284c7' : '#0284c7',
                    border: 'none',
                    borderRadius: '10px',
                    color: '#ffffff',
                    fontSize: '0.92rem',
                    fontWeight: 700,
                    cursor: isAnimating ? 'wait' : 'pointer',
                    boxShadow: '0 4px 14px rgba(2, 132, 199, 0.4)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '10px',
                    transition: 'all 0.15s ease',
                    opacity: isAnimating ? 0.75 : 1.0,
                  }}
                  onMouseEnter={(e) => { if (!isAnimating) e.currentTarget.style.backgroundColor = '#0369a1'; }}
                  onMouseLeave={(e) => { if (!isAnimating) e.currentTarget.style.backgroundColor = '#0284c7'; }}
                >
                  <span>{isAnimating ? 'Executing Action…' : currentStep.actionLabel}</span>
                  <span>➔</span>
                </button>
              ) : (
                <button
                  onClick={onClose}
                  style={{
                    padding: '12px 24px',
                    backgroundColor: '#059669',
                    border: 'none',
                    borderRadius: '10px',
                    color: '#ffffff',
                    fontSize: '0.92rem',
                    fontWeight: 700,
                    cursor: 'pointer',
                    boxShadow: '0 4px 14px rgba(5, 150, 105, 0.4)',
                  }}
                >
                  Return to Patient Bedside ✓
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
