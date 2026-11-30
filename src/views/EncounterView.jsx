import React, { useEffect, useRef, useState } from 'react';
import { hasPermission } from '../config/roles';
import ClinicalDictationControl from '../components/voice/ClinicalDictationControl';
import { RealtimeVoiceClient } from '../services/realtimeVoiceClient';

export default function EncounterView({
    account,
    session,
    currentCase,
    vitals,
    appearance,
    simState,
    timeLeft,
    osceTimeLeft,
    osceWarningBell,
    activeOsceStation,
    concludeAndEvaluateOsce,
    workflowState,
    examManoeuvres,
    bedsideInterventions,
    examFindings,
    performExam,
    performIntervention,
    messages,
    draft,
    setDraft,
    send,
    onRealtimeTurn = null,
    voice,
    speak,
    hintVisible,
    setHintVisible,
    tests,
    investigation,
    setInvestigation,
    indication,
    setIndication,
    orderTest,
    results,
    acknowledgeResult,
    ImagingPreview,
    defaultMedications,
    medId,
    setMedId,
    medIndication,
    setMedIndication,
    prescribeMedication,
    prescriptions,
    administerRxOnEmar,
    aiTeamMembers,
    selectedAgent,
    setSelectedAgent,
    agentInput,
    setAgentInput,
    consultTeamAgent,
    agentLogs,
    noteType,
    setNoteType,
    noteSubj,
    setNoteSubj,
    noteObj,
    setNoteObj,
    noteAss,
    setNoteAss,
    notePlan,
    setNotePlan,
    submitClinicalNote,
    clinicalNotes,
    sbarAction,
    setSbarAction,
    sbarTargetDept,
    setSbarTargetDept,
    sbarSit,
    setSbarSit,
    sbarBg,
    setSbarBg,
    sbarAss,
    setSbarAss,
    sbarRec,
    setSbarRec,
    submitHandover,
    handoverHistory,
    differential,
    setDifferential,
    diagnosis,
    setDiagnosis,
    managementOptions,
    management,
    toggleManagement,
    reflection,
    setReflection,
    finish,
    busy,
}) {
    const [chartTab, setChartTab] = useState('interview');
    const [inputMode, setInputMode] = useState('text'); // text | dictation | live_voice
    const [liveState, setLiveState] = useState('idle');
    const [liveCaption, setLiveCaption] = useState('');
    const [liveError, setLiveError] = useState('');
    const [liveTransport, setLiveTransport] = useState('');
    const liveClientRef = useRef(null);

    useEffect(() => {
        return () => {
            liveClientRef.current?.disconnect?.();
            liveClientRef.current = null;
        };
    }, [session?.session_id]);

    const ensureLiveClient = () => {
        if (!liveClientRef.current || liveClientRef.current.sessionId !== session.session_id) {
            liveClientRef.current?.disconnect?.();
            liveClientRef.current = new RealtimeVoiceClient({
                sessionId: session.session_id,
                caseId: session.case_id,
                language: 'en',
                onState: (st, detail = {}) => {
                    setLiveState(st);
                    if (detail.transport) setLiveTransport(detail.transport);
                },
                onCaption: (cap) => {
                    if (cap?.text) setLiveCaption(`${cap.speaker === 'patient' ? 'Patient' : cap.speaker === 'student' ? 'You' : 'System'}: ${cap.text}`);
                },
                onTurnComplete: (turnData) => onRealtimeTurn?.(turnData),
                onError: (msg) => setLiveError(msg || 'Live voice unavailable; switch to text fallback.'),
            });
        }
        return liveClientRef.current;
    };

    const canOrderTests = hasPermission(account, 'investigation:order');
    const canPrescribe = hasPermission(account, 'prescription:draft') || hasPermission(account, 'prescription:create') || hasPermission(account, 'prescription:approve');
    const canAdminister = hasPermission(account, 'medication:administer') || ['medical_student', 'nursing_student', 'learner'].includes(account?.role);
    const canIntervene = hasPermission(account, 'patient:assess') || hasPermission(account, 'patient:triage');
    const examExpired = session.mode === 'exam' && (timeLeft === 0 || osceTimeLeft === 0);

    const tabs = [
        ['interview', '🩺 History & Bedside Exam'],
        ...(canOrderTests ? [['diagnostics', '🔬 Diagnostics & Labs']] : []),
        ['medications', canPrescribe ? '💊 Pharmacy & eMAR' : '💉 eMAR Administration'],
        ['team_notes', '📝 Clinical Team & Notes'],
        ['handover_submit', '📋 SBAR & Plan Submission'],
    ];

    const doneInterventions = Array.isArray(simState?.interventions)
        ? simState.interventions
        : Array.isArray(simState?.done)
            ? simState.done
            : Object.keys(simState?.done || {});
    const hasStudentHistory = messages.some((m) => m.role === 'student');
    const hasInterventions = Boolean(
        doneInterventions.length > 0
        || String(simState?.status || '').includes('improv')
        || prescriptions.length > 0
        || management.length > 0
    );
    const isHighAcuity = Boolean(
        (simState?.news2?.total ?? 0) >= 5
        || session.case_id === 'respiratory-severe-001'
        || String(simState?.status || '').includes('critical')
        || String(simState?.status || '').includes('deteriorat')
    );

    const encounterSteps = [
        { id: 'overview', num: 1, label: 'Overview & Vitals', tab: 'interview', required: true, completed: Boolean(vitals || examFindings.length > 0) },
        { id: 'history', num: 2, label: 'History', tab: 'interview', required: true, completed: hasStudentHistory },
        { id: 'exam', num: 3, label: 'Physical Exam', tab: 'interview', required: true, completed: examFindings.length > 0 },
        { id: 'reasoning', num: 4, label: 'Differential', tab: 'handover_submit', required: true, completed: Boolean(differential.trim() || diagnosis.trim()) },
        { id: 'investigations', num: 5, label: 'Investigations', tab: canOrderTests ? 'diagnostics' : 'interview', required: canOrderTests, completed: results.length > 0 },
        { id: 'management', num: 6, label: 'Management', tab: 'medications', required: true, completed: hasInterventions },
        { id: 'handover', num: 7, label: 'Referral & SBAR', tab: 'handover_submit', required: isHighAcuity, completed: handoverHistory.length > 0 },
        { id: 'reflection', num: 8, label: 'Reflection', tab: 'handover_submit', required: true, completed: Boolean(reflection.trim()) },
    ];
    const completedRequiredCount = encounterSteps.filter((s) => s.required && s.completed).length;
    const totalRequiredCount = encounterSteps.filter((s) => s.required).length;

    const safetyAlerts = [];
    if (simState?.vitals?.spo2 !== undefined && Number(simState.vitals.spo2) < 90 && !doneInterventions.includes('oxygen')) {
        safetyAlerts.push(`Uncorrected hypoxaemia (SpO₂ ${simState.vitals.spo2}%) — initiate supplemental oxygen immediately.`);
    }
    if (
        (simState?.news2?.total ?? 0) >= 7
        && !doneInterventions.includes('escalate')
        && simState?.termination_condition?.outcome !== 'stabilized_ready_for_disposition'
    ) {
        safetyAlerts.push(`High NEWS2 acuity (${simState.news2.total}) — urgent senior clinician escalation indicated.`);
    }
    (simState?.adverse_events || []).forEach((ev) => {
        if (ev?.message) safetyAlerts.push(ev.message);
    });
    const blockedRx = prescriptions.filter((rx) => rx.status === 'blocked_contraindicated');
    if (blockedRx.length > 0) {
        safetyAlerts.push(`Medication safety alert: ${blockedRx.map((r) => r.medication_name).join(', ')} blocked due to clinical contraindication / allergy.`);
    }
    if (workflowState?.safety_gates?.discharge_block_reason) {
        safetyAlerts.push(workflowState.safety_gates.discharge_block_reason);
    }

    return (
        <>
            {osceTimeLeft !== null && (
                <div className={`osce-timer-bar ${osceTimeLeft <= 30 ? 'critical' : (osceTimeLeft <= 120 ? 'warning' : '')}`}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
                        <span style={{ fontSize: '20px' }}>⏱</span>
                        <div>
                            <b style={{ fontSize: '13px', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                                {activeOsceStation?.title || 'TIMED OSCE CLINICAL STATION'}
                            </b>
                            <small style={{ display: 'block', opacity: 0.85 }}>Standardized 8-minute station assessment</small>
                        </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
                        <div className="osce-timer-display">
                            {String(Math.floor(osceTimeLeft / 60)).padStart(2, '0')}:{String(osceTimeLeft % 60).padStart(2, '0')}
                        </div>
                        <button className="primary small-btn" disabled={busy} onClick={concludeAndEvaluateOsce} style={{ background: '#ffffff', color: '#1e293b' }}>
                            Conclude Station & Evaluate →
                        </button>
                    </div>
                </div>
            )}

            {osceWarningBell && (
                <div className="alert" style={{ background: '#fffbeb', border: '1px solid #f59e0b', color: '#92400e', margin: '8px 0' }}>
                    <b>🔔 2-MINUTE WARNING:</b> Conclude focused exam, confirm immediate stabilization, and record SBAR handover.
                </div>
            )}

            <div className="encounter-header">
                <div>
                    <div className="eyebrow">{session.mode === 'exam' ? (activeOsceStation ? 'OSCE CLINICAL ASSESSMENT' : 'CONTROLLED EXAMINATION') : 'CLINICAL ENCOUNTER CHART'}</div>
                    <h1>{activeOsceStation ? activeOsceStation.title : currentCase.title}</h1>
                    <p>{currentCase.specialty} · Session #{session.session_id} · {session.mode === 'exam' ? 'Diagnosis locked' : 'Active patient chart'}</p>
                </div>
                <div className="header-status" style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                    <span className={`mode-chip ${session.mode === 'exam' ? 'exam-chip' : ''}`}>
                        {session.mode === 'exam' ? 'EXAMINATION' : 'CLINICAL CHART'}
                    </span>
                    {session.mode === 'exam' && timeLeft !== null && osceTimeLeft === null && (
                        <span className={`timer-chip ${timeLeft === 0 ? 'expired' : ''}`}>
                            ◷ {`${String(Math.floor(timeLeft / 60)).padStart(2, '0')}:${String(timeLeft % 60).padStart(2, '0')}`}
                        </span>
                    )}
                    <button
                        type="button"
                        className="vr-launch-btn"
                        onClick={() => {
                            sessionStorage.setItem('bcsSessionId', String(session.session_id));
                            window.location.href = `/?vr=1&case=${encodeURIComponent(session.case_id || '')}&session_id=${session.session_id}`;
                        }}
                    >
                        🥽 Enter 3D / VR Bedside
                    </button>
                </div>
            </div>

            {activeOsceStation && (
                <details style={{ background: '#f8fafc', padding: '10px 14px', borderRadius: '8px', border: '1px solid #cbd5e1', marginBottom: '12px' }}>
                    <summary style={{ fontWeight: 600, color: '#1e40af', cursor: 'pointer' }}>
                        📖 Candidate Door Instructions ({activeOsceStation.station_id})
                    </summary>
                    <p style={{ margin: '8px 0 0', fontSize: '13px', lineHeight: 1.5 }}>{activeOsceStation.candidate_instructions}</p>
                </details>
            )}

            <section className="encounter-journey-panel" aria-label="Structured 8-stage clinical encounter progression">
                <div className="encounter-journey-head">
                    <div>
                        <small className="student-dash-kicker">STRUCTURED ENCOUNTER PROGRESSION</small>
                        <b>{completedRequiredCount} of {totalRequiredCount} required clinical steps completed</b>
                    </div>
                    <div className="encounter-journey-legend">
                        <span className="ui-badge ui-badge--success">✓ Completed</span>
                        <span className="ui-badge ui-badge--info">Required</span>
                        <span className="ui-badge ui-badge--neutral">Optional</span>
                    </div>
                </div>
                <div className="encounter-journey-steps">
                    {encounterSteps.map((step) => {
                        const isTabActive = chartTab === step.tab && !step.completed;
                        return (
                            <button
                                key={step.id}
                                type="button"
                                className={`journey-step-btn ${step.completed ? 'completed' : isTabActive ? 'active' : ''}`}
                                onClick={() => setChartTab(step.tab)}
                            >
                                <span className="journey-step-num" aria-hidden="true">
                                    {step.completed ? '✓' : step.num}
                                </span>
                                <span className="journey-step-meta">
                                    <span className="journey-step-label">{step.label}</span>
                                    <span className="journey-step-req">{step.required ? 'Required' : 'Optional'}</span>
                                </span>
                            </button>
                        );
                    })}
                </div>
                {safetyAlerts.length > 0 && (
                    <div className="journey-safety-banner" role="alert">
                        <b>Critical Safety Attention Required:</b>
                        <ul>
                            {safetyAlerts.map((msg, idx) => <li key={idx}>{msg}</li>)}
                        </ul>
                    </div>
                )}
            </section>

            <div className="sub-nav-tabs" role="tablist">
                {tabs.map(([id, label]) => (
                    <button
                        key={id}
                        role="tab"
                        aria-selected={chartTab === id}
                        className={`sub-tab-btn ${chartTab === id ? 'active' : ''}`}
                        onClick={() => setChartTab(id)}
                    >
                        {label}
                    </button>
                ))}
            </div>

            <div className="encounter-layout">
                <section className="panel patient-panel">
                    {chartTab === 'interview' && (
                        <>
                            <div className="patient-stage" style={{ marginBottom: '14px' }}>
                                <div className="patient-body">{session.case_id === 'pregnancy-001' ? '🤰🏽' : session.case_id === 'pediatric-001' ? '🧒🏽' : session.case_id === 'burn-001' ? '🩹' : session.case_id === 'trauma-001' ? '🚑' : session.case_id === 'respiratory-severe-001' ? '🫁' : '🧑🏽'}</div>
                                <div>
                                    <b>{session.patient?.age ? `${session.patient.age}-year-old ` : ''}{session.patient?.sex || currentCase.patient || 'Simulated patient'}</b>
                                    <p>{appearance || 'Ask focused history questions and inspect beside the patient.'}</p>
                                </div>
                            </div>

                            <div className="subhead">Patient Dialogue</div>
                            <div className="chat-window">
                                {messages.map((m, i) => (
                                    <div className={`chat-message ${m.role === 'student' ? 'from-student' : ''}`} key={i}>
                                        <small>{m.role === 'student' ? 'YOU · CLINICIAN' : 'PATIENT'}</small>
                                        <p>{m.content}</p>
                                        {m.role === 'patient' && <button className="listen" onClick={() => speak(m.content)}>▶ Listen</button>}
                                    </div>
                                ))}
                            </div>
                            <div className="composer" style={{ marginBottom: '16px' }}>
                                <div className="bvie-mode-switcher" role="group" aria-label="Student input mode">
                                    {[
                                        ['text', '⌨ Text'],
                                        ['dictation', '🎙️ Dictation (Review)'],
                                        ['live_voice', '🔊 Live Voice'],
                                    ].map(([mId, mLabel]) => (
                                        <button
                                            key={mId}
                                            type="button"
                                            className={`bvie-mode-btn ${inputMode === mId ? 'active' : ''}`}
                                            aria-pressed={inputMode === mId}
                                            onClick={() => {
                                                if (inputMode === 'live_voice' && mId !== 'live_voice') {
                                                    liveClientRef.current?.disconnect?.();
                                                    setLiveState('idle');
                                                }
                                                setInputMode(mId);
                                            }}
                                        >
                                            {mLabel}
                                        </button>
                                    ))}
                                </div>

                                {inputMode === 'live_voice' ? (
                                    <div className="bvie-live-panel" data-testid="live-voice-panel" aria-live="polite">
                                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                                            <div>
                                                <small className="bvie-approval-kicker">LIVE TWO-WAY VOICE · CASE-GROUNDED PATIENT</small>
                                                <b>
                                                    {liveState === 'listening'
                                                        ? 'Listening to your question…'
                                                        : liveState === 'thinking'
                                                            ? 'Patient processing response…'
                                                            : liveState === 'speaking'
                                                                ? 'Patient speaking… (interrupt anytime)'
                                                                : 'Ready for live spoken conversation'}
                                                </b>
                                            </div>
                                            {liveTransport && <span className="case-status">{liveTransport}</span>}
                                        </div>
                                        {liveCaption && (
                                            <div className="bvie-original-box" data-testid="live-voice-caption">
                                                <small>LIVE CAPTIONS</small>
                                                <p>{liveCaption}</p>
                                            </div>
                                        )}
                                        {liveError && (
                                            <div className="bvie-dictation-error" role="alert">
                                                <span>{liveError}</span>
                                                <button type="button" className="text-action" onClick={() => setInputMode('text')}>Switch to Text Fallback</button>
                                            </div>
                                        )}
                                        <div className="bvie-approval-actions">
                                            {liveState !== 'listening' ? (
                                                <button
                                                    type="button"
                                                    className="primary small-btn"
                                                    disabled={busy || examExpired || liveState === 'connecting' || liveState === 'thinking'}
                                                    onClick={async () => {
                                                        setLiveError('');
                                                        await ensureLiveClient().startTurnListening();
                                                    }}
                                                >
                                                    🎙️ {liveState === 'speaking' ? 'Interrupt & Speak' : 'Start Speaking Turn'}
                                                </button>
                                            ) : (
                                                <button
                                                    type="button"
                                                    className="primary small-btn"
                                                    onClick={() => ensureLiveClient().finishTurnAndRespond()}
                                                >
                                                    ⏹ Finish Turn & Hear Patient
                                                </button>
                                            )}
                                            {(liveState === 'speaking' || liveState === 'thinking') && (
                                                <button
                                                    type="button"
                                                    className="secondary small-btn"
                                                    onClick={() => ensureLiveClient().interrupt()}
                                                >
                                                    ✋ Interrupt Patient
                                                </button>
                                            )}
                                            <button
                                                type="button"
                                                className="secondary small-btn"
                                                onClick={() => {
                                                    liveClientRef.current?.disconnect?.();
                                                    setLiveState('idle');
                                                    setInputMode('text');
                                                }}
                                            >
                                                ⌨ Text Fallback
                                            </button>
                                        </div>
                                    </div>
                                ) : (
                                    <>
                                        <textarea
                                            value={draft}
                                            onChange={e => setDraft(e.target.value)}
                                            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }}
                                            placeholder="Ask a history question, explain an examination, or address symptoms…"
                                            rows={3}
                                        />
                                        <ClinicalDictationControl
                                            clinicalContext="patient_question"
                                            sessionId={session.session_id}
                                            mode={session.mode}
                                            disabled={busy || examExpired}
                                            label="Dictate question"
                                            onApprove={(approvedText) => setDraft((prev) => (prev ? `${prev.trim()} ${approvedText}` : approvedText))}
                                        />
                                    </>
                                )}
                                <div className="composer-bottom">
                                    <span>{voice ? 'Neural voice playback active (with fallback)' : 'Text mode'}</span>
                                    <div className="composer-buttons">
                                        {session.mode === 'practice' && (
                                            <button className="secondary" onClick={() => setHintVisible(v => !v)}>{hintVisible ? 'Hide hint' : 'Clinical guide'}</button>
                                        )}
                                        {inputMode !== 'live_voice' && (
                                            <button className="primary" disabled={busy || !draft.trim() || examExpired} onClick={send}>
                                                {busy ? 'Sending…' : 'Send ↗'}
                                            </button>
                                        )}
                                    </div>
                                </div>
                                {hintVisible && session.mode === 'practice' && (
                                    <div className="hint-box">
                                        <b>Focused Assessment Guide</b>
                                        <p>Establish onset, severity, red flags, medical history, and allergies; verify observations before requesting diagnostics or escalation.</p>
                                    </div>
                                )}
                            </div>

                            <div className="subhead">Bedside Physical Examination</div>
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '10px' }}>
                                {examManoeuvres.map(([k, label]) => (
                                    <button key={k} type="button" className="secondary small-btn" disabled={busy} onClick={() => performExam(k)}>🩺 {label}</button>
                                ))}
                            </div>
                            {canIntervene && (
                                <>
                                    <div className="subhead">Immediate Stabilization</div>
                                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '10px' }}>
                                        {bedsideInterventions.map(([k, label]) => (
                                            <button key={k} type="button" className="secondary small-btn" disabled={busy} onClick={() => performIntervention(k)}>⚡ {label}</button>
                                        ))}
                                    </div>
                                </>
                            )}
                            {examFindings.length > 0 && (
                                <div className="result-list">
                                    {examFindings.map((f, i) => <article className="result-card" key={i}><b>{f.action}</b><p>{f.finding}</p></article>)}
                                </div>
                            )}
                        </>
                    )}

                    {chartTab === 'diagnostics' && canOrderTests && (
                        <>
                            <div className="panel-heading compact"><div><small>DIAGNOSTIC WORKUP</small><h3>Order Investigation</h3></div><span>🔬</span></div>
                            <p className="helper">Every investigation order requires a clinical indication answering a diagnostic question. All returned lab and imaging findings are simulated educational data.</p>
                            <label className="field-label">Investigation</label>
                            <select value={investigation} onChange={e => setInvestigation(e.target.value)}>
                                {tests.map(([id, t]) => <option value={id} key={id}>{t}</option>)}
                            </select>
                            <label className="field-label">Clinical indication <span className="required">Required</span></label>
                            <textarea value={indication} onChange={e => setIndication(e.target.value)} placeholder="State why this investigation is clinically indicated…" rows={3} />
                            <ClinicalDictationControl
                                compact
                                clinicalContext="investigation_indication"
                                sessionId={session.session_id}
                                mode={session.mode}
                                disabled={busy || examExpired}
                                label="Dictate indication"
                                onApprove={(approvedText) => setIndication((prev) => (prev ? `${prev.trim()} ${approvedText}` : approvedText))}
                            />
                            <button className="primary full" style={{ marginTop: '8px' }} disabled={busy || examExpired} onClick={orderTest}>Request Investigation →</button>
                            {results.length > 0 && (
                                <div className="result-list" style={{ marginTop: '14px' }}>
                                    <div className="subhead">Returned Results</div>
                                    {results.map((r, i) => (
                                        <article className="result-card" key={i}>
                                            <div className="result-title">
                                                <b>{r.name}</b>
                                                <span className={r.appropriate ? 'good-tag' : 'warn-tag'}>{r.appropriate ? 'Indicated' : 'Review indication'}</span>
                                            </div>
                                            <small>Indication: {r.indication}{r.specimen ? ` · Specimen: ${r.specimen}` : ''}</small>
                                            {r.critical_alert && <p style={{ color: '#b91c1c', fontWeight: 600 }}>{r.critical_alert}</p>}
                                            <p>{r.result}</p>
                                            {r.image_available && <ImagingPreview testId={r.test_id} />}
                                            <div className="interpretation"><b>Clinical Context</b><p>{r.interpretation}</p></div>
                                            {r.order_id && r.status !== 'clinically_reviewed' && (
                                                <button type="button" className="secondary small-btn" style={{ marginTop: '6px' }} disabled={busy} onClick={() => acknowledgeResult(r.order_id)}>✓ Acknowledge & Review</button>
                                            )}
                                            {r.status === 'clinically_reviewed' && <small className="good-tag" style={{ display: 'inline-block', marginTop: '6px' }}>Reviewed by {r.acknowledged_by}</small>}
                                        </article>
                                    ))}
                                </div>
                            )}
                        </>
                    )}

                    {chartTab === 'medications' && (
                        <>
                            <div className="panel-heading compact"><div><small>PHARMACY & eMAR</small><h3>{canPrescribe ? 'Prescribe & Administer Medications' : 'Bedside Medication Administration (eMAR)'}</h3></div><span>💊</span></div>
                            {canPrescribe ? (
                                <>
                                    <p className="helper">Orders undergo clinical pharmacist screening for allergies, pregnancy, and renal contraindications before bedside eMAR release.</p>
                                    <label className="field-label">Medication</label>
                                    <select value={medId} onChange={e => setMedId(e.target.value)}>
                                        {defaultMedications.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                                    </select>
                                    <label className="field-label">Clinical indication</label>
                                    <input value={medIndication} onChange={e => setMedIndication(e.target.value)} placeholder="e.g. Severe community-acquired pneumonia / sepsis" />
                                    <div style={{ display: 'flex', gap: '8px', marginTop: '8px', flexWrap: 'wrap' }}>
                                        {canAdminister && (
                                            <button type="button" className="primary" disabled={busy || !medIndication.trim()} onClick={() => prescribeMedication(true)}>
                                                Prescribe & administer via eMAR STAT →
                                            </button>
                                        )}
                                        <button type="button" className="secondary" disabled={busy || !medIndication.trim()} onClick={() => prescribeMedication(false)}>
                                            Submit for Pharmacist Verification →
                                        </button>
                                    </div>
                                </>
                            ) : (
                                <div className="notice" style={{ marginBottom: '12px' }}>
                                    <b>Role Scope:</b> Medication ordering is reserved for prescribers. Review verified pharmacist orders below to document bedside eMAR administration.
                                </div>
                            )}
                            {prescriptions.length > 0 ? (
                                <div className="result-list" style={{ marginTop: '14px' }}>
                                    <div className="subhead">Active eMAR Orders</div>
                                    {prescriptions.map((rx, i) => (
                                        <article className="result-card" key={rx.prescription_id || i}>
                                            <div className="result-title">
                                                <b>{rx.medication_name} ({rx.dose})</b>
                                                <span className={rx.status === 'blocked_contraindicated' ? 'warn-tag' : 'good-tag'}>{rx.status}</span>
                                            </div>
                                            <p>{rx.pharmacist_note}</p>
                                            {rx.status === 'verified_and_dispensed' && canAdminister && (
                                                <button type="button" className="primary small-btn" disabled={busy} onClick={() => administerRxOnEmar(rx.prescription_id)}>
                                                    💉 Administer Now on eMAR
                                                </button>
                                            )}
                                        </article>
                                    ))}
                                </div>
                            ) : (
                                <div className="empty-state" style={{ marginTop: '12px' }}>No medications prescribed or dispensed on this chart yet.</div>
                            )}
                        </>
                    )}

                    {chartTab === 'team_notes' && (
                        <>
                            <div className="subhead">Consult Interprofessional Hospital Team</div>
                            <div style={{ display: 'grid', gap: '8px', background: '#f8fafc', padding: '12px', borderRadius: '10px', border: '1px solid #e2e8f0', marginBottom: '18px' }}>
                                <select value={selectedAgent} onChange={e => setSelectedAgent(e.target.value)}>
                                    {aiTeamMembers.map(a => <option key={a.id} value={a.id}>{a.name} — {a.role}</option>)}
                                </select>
                                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                                    <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('What are the current vital signs and NEWS2 score?', 'ai_nurse')}>Nurse: Vitals & NEWS2</button>
                                    <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('Please start high-flow oxygen at 15L/min now.', 'ai_nurse')}>Nurse: Start O₂</button>
                                    <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('What differential diagnoses and workup should we prioritize?', 'ai_doctor')}>Resident Consult</button>
                                    <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('I am escalating this unstable patient for senior review.', 'ai_senior_doctor')}>Senior Escalation</button>
                                </div>
                                <div style={{ display: 'flex', gap: '6px' }}>
                                    <input value={agentInput} onChange={e => setAgentInput(e.target.value)} placeholder="Message selected clinician…" style={{ flex: 1 }} />
                                    <button type="button" className="primary small-btn" disabled={busy || !agentInput.trim()} onClick={() => consultTeamAgent()}>Send</button>
                                </div>
                                {agentLogs.length > 0 && (
                                    <div className="result-list">
                                        {agentLogs.map((al, i) => (
                                            <article className="result-card" key={i}>
                                                <div className="result-title"><b>{al.agent?.name} ({al.agent?.title})</b>{al.tool_called && <span className="good-tag">Tool: {al.tool_called}</span>}</div>
                                                <p>{al.reply}</p>
                                            </article>
                                        ))}
                                    </div>
                                )}
                            </div>

                            <div className="subhead">Structured SOAP Clinical Note</div>
                            <label className="field-label">Note type</label>
                            <select value={noteType} onChange={e => setNoteType(e.target.value)}>
                                <option value="doctor_soap_note">Clinician SOAP Note</option>
                                <option value="nursing_assessment">Nursing Assessment Note</option>
                                <option value="triage_note">Emergency Triage Note</option>
                                <option value="senior_review_note">Senior Review Note</option>
                            </select>
                            <label className="field-label">S — Subjective</label><input value={noteSubj} onChange={e => setNoteSubj(e.target.value)} placeholder="Presenting symptoms, onset, allergies" />
                            <ClinicalDictationControl compact clinicalContext="clinical_note_subjective" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate S" onApprove={(t) => setNoteSubj((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <label className="field-label">O — Objective</label><input value={noteObj} onChange={e => setNoteObj(e.target.value)} placeholder="Vitals, NEWS2, physical exam & lab findings" />
                            <ClinicalDictationControl compact clinicalContext="clinical_note_objective" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate O" onApprove={(t) => setNoteObj((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <label className="field-label">A — Assessment</label><input value={noteAss} onChange={e => setNoteAss(e.target.value)} placeholder="Working diagnosis & severity assessment" />
                            <ClinicalDictationControl compact clinicalContext="clinical_note_assessment" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate A" onApprove={(t) => setNoteAss((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <label className="field-label">P — Plan</label><input value={notePlan} onChange={e => setNotePlan(e.target.value)} placeholder="Stabilization, medications, escalation & monitoring" />
                            <ClinicalDictationControl compact clinicalContext="clinical_note_plan" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate P" onApprove={(t) => setNotePlan((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <button type="button" className="primary full" style={{ marginTop: '8px' }} disabled={busy} onClick={submitClinicalNote}>Save Clinical Note →</button>
                            {clinicalNotes.length > 0 && (
                                <div className="result-list" style={{ marginTop: '10px' }}>
                                    {clinicalNotes.map((cn, i) => (
                                        <article className="result-card" key={cn.note_id || i}>
                                            <b>{cn.note_type} · {cn.author_name}</b>
                                            <p><b>S:</b> {cn.subjective} | <b>O:</b> {cn.objective} | <b>A:</b> {cn.assessment} | <b>P:</b> {cn.plan}</p>
                                        </article>
                                    ))}
                                </div>
                            )}
                        </>
                    )}

                    {chartTab === 'handover_submit' && (
                        <>
                            <div className="subhead">SBAR Handover & Disposition</div>
                            <div className="two-fields">
                                <div><label className="field-label">Disposition action</label><select value={sbarAction} onChange={e => setSbarAction(e.target.value)}><option value="transfer">Transfer department</option><option value="admit">Admit to ward bed</option><option value="discharge">Discharge with safety-net</option></select></div>
                                <div><label className="field-label">Target department</label><select value={sbarTargetDept} onChange={e => setSbarTargetDept(e.target.value)}><option value="icu">Intensive Care (ICU)</option><option value="medical">Acute Medical Ward</option><option value="obs">Maternity & Obstetrics</option><option value="peds">Pediatric Unit</option><option value="resus">Emergency Resus</option></select></div>
                            </div>
                            <label className="field-label">S — Situation</label><input value={sbarSit} onChange={e => setSbarSit(e.target.value)} placeholder="Patient identity, NEWS2 & escalation reason" />
                            <ClinicalDictationControl compact clinicalContext="sbar_situation" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate S" onApprove={(t) => setSbarSit((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <label className="field-label">B — Background</label><input value={sbarBg} onChange={e => setSbarBg(e.target.value)} placeholder="Presenting history & allergies" />
                            <ClinicalDictationControl compact clinicalContext="sbar_background" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate B" onApprove={(t) => setSbarBg((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <label className="field-label">A — Assessment</label><input value={noteAss || sbarAss} onChange={e => setSbarAss(e.target.value)} placeholder="ABCDE, vitals & diagnostic findings" />
                            <ClinicalDictationControl compact clinicalContext="sbar_assessment" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate A" onApprove={(t) => setSbarAss((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <label className="field-label">R — Recommendation</label><input value={sbarRec} onChange={e => setSbarRec(e.target.value)} placeholder="Urgent senior review & bed request" />
                            <ClinicalDictationControl compact clinicalContext="sbar_recommendation" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate R" onApprove={(t) => setSbarRec((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <button type="button" className="secondary full" style={{ marginTop: '8px', marginBottom: '16px' }} disabled={busy} onClick={submitHandover}>Record SBAR Handover →</button>
                            {handoverHistory.length > 0 && (
                                <div className="result-list" style={{ marginBottom: '16px' }}>
                                    {handoverHistory.map((h, i) => <article className="result-card" key={i}><b>{h.disposition_action.toUpperCase()} → {h.to_department.toUpperCase()} {h.allocated_bed ? `(Bed ${h.allocated_bed})` : ''}</b><p>{h.senior_response}</p></article>)}
                                </div>
                            )}

                            <div className="subhead">Final Clinical Plan & Encounter Submission</div>
                            <label className="field-label">Differential diagnoses <small>(comma-separated)</small></label>
                            <textarea value={differential} onChange={e => setDifferential(e.target.value)} rows={2} placeholder="Diagnosis A, diagnosis B, diagnosis C" />
                            <ClinicalDictationControl compact clinicalContext="differential" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate differentials" onApprove={(t) => setDifferential((p) => (p ? `${p.trim()}, ${t}` : t))} />
                            <label className="field-label">Final diagnosis</label>
                            <input value={diagnosis} onChange={e => setDiagnosis(e.target.value)} placeholder="Your best-supported working diagnosis" />
                            <ClinicalDictationControl compact clinicalContext="final_diagnosis" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate diagnosis" onApprove={(t) => setDiagnosis(t)} />
                            <label className="field-label">Management plan checklist</label>
                            <div className="checklist">{managementOptions.map(m => <label key={m}><input type="checkbox" checked={management.includes(m)} onChange={() => toggleManagement(m)} /><span>{m}</span></label>)}</div>
                            <label className="field-label">Clinical reasoning summary</label>
                            <textarea value={reflection} onChange={e => setReflection(e.target.value)} rows={3} placeholder="Summarize how history, bedside findings, and investigations support your plan…" />
                            <ClinicalDictationControl clinicalContext="clinical_report" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate clinical summary" onApprove={(t) => setReflection((p) => (p ? `${p.trim()} ${t}` : t))} />
                            <button className="primary full" style={{ marginTop: '10px' }} disabled={busy} onClick={finish}>
                                {busy ? 'Submitting…' : session.mode === 'exam' ? 'Submit Controlled Examination →' : 'Complete Encounter & View Feedback →'}
                            </button>
                        </>
                    )}
                </section>

                <aside className="workbench">
                    <section className="panel">
                        <div className="panel-heading compact">
                            <div><small>LIVE TELEMETRY</small><h3>Bedside Observations</h3></div>
                            {simState && (
                                <span className={String(simState.status).includes('improv') || String(simState.status).includes('stable') ? 'good-tag' : 'warn-tag'}>
                                    {String(simState.status).toUpperCase()}
                                </span>
                            )}
                        </div>
                        {vitals ? (
                            <div className="vitals-grid">
                                {Object.entries(vitals).map(([k, v]) => <div key={k}><small>{k}</small><b>{v}</b></div>)}
                            </div>
                        ) : (
                            <div className="locked-box">🔒 Exam rule: request bedside vitals from examination or Nurse Amina.</div>
                        )}
                        {simState && (
                            <div style={{ marginTop: '10px', fontSize: '13px', color: 'var(--color-text-muted)', display: 'flex', justifyContent: 'space-between' }}>
                                <span>Clock: <b>T+{simState.clock}m</b></span>
                                {simState.news2 && <span>NEWS2: <b>{simState.news2.total}</b> ({simState.news2.risk_level})</span>}
                            </div>
                        )}
                    </section>

                    {workflowState && (
                        <section className="panel" style={{ marginTop: '12px' }}>
                            <div className="panel-heading compact">
                                <div><small>CLINICAL JOURNEY</small><h3>Stage {workflowState.completed_stages_count}/{workflowState.total_stages_count}</h3></div>
                                <span className="good-tag">{workflowState.current_stage_id}</span>
                            </div>
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                                {(workflowState.stages || []).map(st => (
                                    <span key={st.stage_id} className={st.status === 'completed' ? 'good-tag' : st.status === 'in_progress' ? 'warn-tag' : 'case-status'} style={{ fontSize: '10px' }}>
                                        {st.stage_number}. {st.stage_id}
                                    </span>
                                ))}
                            </div>
                            {workflowState.safety_gates?.discharge_block_reason && (
                                <small className="result-feedback" style={{ display: 'block', color: '#b91c1c', marginTop: '8px' }}>
                                    ⚠️ Safety Gate: {workflowState.safety_gates.discharge_block_reason}
                                </small>
                            )}
                        </section>
                    )}
                </aside>
            </div>
        </>
    );
}
