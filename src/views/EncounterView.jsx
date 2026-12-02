import React, { useEffect, useRef, useState } from 'react';
import { hasPermission } from '../config/roles';
import ClinicalDictationControl from '../components/voice/ClinicalDictationControl';
import { RealtimeVoiceClient } from '../services/realtimeVoiceClient';
import { useLiquidPill } from '../components/ui/MotionPrimitives';

function formatStageLabel(stageId) {
    return String(stageId || '')
        .split('_')
        .filter(Boolean)
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' ');
}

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
    const pageTopRef = useRef(null);
    const chartStepperPill = useLiquidPill(chartTab, { radius: 10 });
    const voiceModePill = useLiquidPill(inputMode, { radius: 7 });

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

    const doneInterventions = Array.isArray(simState?.interventions)
        ? simState.interventions
        : Array.isArray(simState?.done)
            ? simState.done
            : Object.keys(simState?.done || {});
    const studentMessageCount = messages.filter((m) => m.role === 'student').length;
    const hasStudentHistory = studentMessageCount > 0;
    const hasExamOrStabilization = examFindings.length > 0 || doneInterventions.length > 0;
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

    const hasPlanDraft = Boolean(differential.trim() || diagnosis.trim() || reflection.trim());

    const chartPages = [
        {
            id: 'interview',
            shortTitle: 'History & Exam',
            label: '🩺 History & Bedside Exam',
            kicker: 'CLINICAL ASSESSMENT',
            objective: 'Take a focused history via text, dictation, or live voice, perform bedside examinations, and initiate urgent stabilization.',
            completed: hasStudentHistory && hasExamOrStabilization,
            inProgress: hasStudentHistory || hasExamOrStabilization,
            statusSummary: hasStudentHistory || examFindings.length > 0
                ? `${studentMessageCount} Q${studentMessageCount === 1 ? '' : 's'} · ${examFindings.length} exam${examFindings.length === 1 ? '' : 's'}`
                : 'Start assessment',
            countLabel: `${studentMessageCount + examFindings.length}`,
        },
        ...(canOrderTests ? [{
            id: 'diagnostics',
            shortTitle: 'Diagnostics',
            label: '🔬 Diagnostics & Labs',
            kicker: 'DIAGNOSTIC WORKUP',
            objective: 'Request clinically indicated laboratory and imaging studies, inspect returned findings, and acknowledge critical alerts.',
            completed: results.length > 0,
            inProgress: Boolean(indication.trim()),
            statusSummary: results.length > 0
                ? `${results.length} result${results.length === 1 ? '' : 's'} returned`
                : 'No orders yet',
            countLabel: `${results.length}`,
        }] : []),
        {
            id: 'medications',
            shortTitle: canPrescribe ? 'Pharmacy & eMAR' : 'eMAR',
            label: canPrescribe ? '💊 Pharmacy & eMAR' : '💉 eMAR Administration',
            kicker: 'THERAPEUTICS & SAFETY',
            objective: canPrescribe
                ? 'Prescribe evidence-based medications with automated pharmacist allergy/safety screening and administer on bedside eMAR.'
                : 'Review pharmacist-verified orders and document safe bedside medication administration on eMAR.',
            completed: prescriptions.length > 0 || doneInterventions.length > 0,
            inProgress: Boolean(medIndication.trim()),
            statusSummary: prescriptions.length > 0
                ? `${prescriptions.length} order${prescriptions.length === 1 ? '' : 's'} on eMAR`
                : doneInterventions.length > 0
                    ? `${doneInterventions.length} bedside action${doneInterventions.length === 1 ? '' : 's'}`
                    : 'No Rx yet',
            countLabel: `${prescriptions.length}`,
        },
        {
            id: 'team_notes',
            shortTitle: 'Team & SOAP',
            label: '📝 Clinical Team & Notes',
            kicker: 'INTERPROFESSIONAL CARE & CHARTING',
            objective: 'Consult nursing, resident, or senior colleagues and document a structured SOAP progress note in the patient record.',
            completed: clinicalNotes.length > 0,
            inProgress: agentLogs.length > 0 || Boolean(noteSubj.trim() || noteObj.trim() || noteAss.trim() || notePlan.trim()),
            statusSummary: clinicalNotes.length > 0 || agentLogs.length > 0
                ? `${clinicalNotes.length} note${clinicalNotes.length === 1 ? '' : 's'} · ${agentLogs.length} consult${agentLogs.length === 1 ? '' : 's'}`
                : 'Team & SOAP note',
            countLabel: `${clinicalNotes.length + agentLogs.length}`,
        },
        {
            id: 'handover_submit',
            shortTitle: 'SBAR & Submit',
            label: '📋 SBAR & Plan Submission',
            kicker: 'HANDOVER & FINAL CLINICAL PLAN',
            objective: 'Record SBAR handover/disposition, synthesize differentials and working diagnosis, and submit the encounter for review.',
            completed: Boolean(diagnosis.trim() && reflection.trim() && (!isHighAcuity || handoverHistory.length > 0)),
            inProgress: handoverHistory.length > 0 || hasPlanDraft,
            statusSummary: handoverHistory.length > 0
                ? `SBAR logged · ${diagnosis.trim() ? 'Dx ready' : 'Add Dx'}`
                : diagnosis.trim()
                    ? 'Ready to submit'
                    : 'Final synthesis',
            countLabel: `${handoverHistory.length + (diagnosis.trim() ? 1 : 0)}`,
        },
    ];

    const currentPageIndex = Math.max(0, chartPages.findIndex((p) => p.id === chartTab));
    const currentPage = chartPages[currentPageIndex] || chartPages[0];
    const prevPage = currentPageIndex > 0 ? chartPages[currentPageIndex - 1] : null;
    const nextPage = currentPageIndex < chartPages.length - 1 ? chartPages[currentPageIndex + 1] : null;

    const completedPagesCount = chartPages.filter((p) => p.completed).length;
    const progressPercent = Math.round((completedPagesCount / Math.max(1, chartPages.length)) * 100);

    const navigateToPage = (targetId) => {
        setChartTab(targetId);
        if (pageTopRef.current && typeof pageTopRef.current.scrollIntoView === 'function') {
            pageTopRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    };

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

    const readinessChecklist = [
        { label: 'History', done: hasStudentHistory, pageId: 'interview' },
        { label: 'Bedside Exam', done: examFindings.length > 0, pageId: 'interview' },
        ...(canOrderTests ? [{ label: 'Diagnostics', done: results.length > 0, pageId: 'diagnostics' }] : []),
        { label: 'Management / Rx', done: hasInterventions, pageId: 'medications' },
        { label: 'SOAP Note', done: clinicalNotes.length > 0, pageId: 'team_notes' },
        ...(isHighAcuity ? [{ label: 'SBAR Handover', done: handoverHistory.length > 0, pageId: 'handover_submit' }] : []),
        { label: 'Diagnosis & Summary', done: Boolean(diagnosis.trim() && reflection.trim()), pageId: 'handover_submit' },
    ];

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

            <div className="encounter-header encounter-header--chart">
                <div>
                    <div className="eyebrow">{session.mode === 'exam' ? (activeOsceStation ? 'OSCE CLINICAL ASSESSMENT' : 'CONTROLLED EXAMINATION') : 'CLINICAL ENCOUNTER CHART'}</div>
                    <h1>{activeOsceStation ? activeOsceStation.title : currentCase.title}</h1>
                    <p>{currentCase.specialty} · Session #{session.session_id} · {session.mode === 'exam' ? 'Diagnosis locked' : 'Active patient chart'}</p>
                </div>
                <div className="header-status" style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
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

            <section className="chart-stepper-shell" aria-label="Clinical encounter chart pages">
                <div className="chart-stepper-top">
                    <div className="chart-stepper-summary">
                        <small className="student-dash-kicker">GUIDED PATIENT CHART</small>
                        <b>
                            Step {currentPageIndex + 1} of {chartPages.length} · {currentPage.shortTitle}
                        </b>
                    </div>
                    <div className="chart-stepper-progress-wrap">
                        <span className="chart-stepper-progress-label">
                            {completedPagesCount}/{chartPages.length} sections completed
                        </span>
                        <div className="chart-progress-track" aria-hidden="true">
                            <div className="chart-progress-fill" style={{ width: `${Math.max(8, progressPercent)}%` }} />
                        </div>
                    </div>
                </div>

                <div
                    className="chart-stepper-tabs liquid-pill-track"
                    role="tablist"
                    aria-label="Clinical chart pages"
                    ref={chartStepperPill.containerRef}
                >
                    <span className="liquid-pill-indicator liquid-pill-indicator--chart" ref={chartStepperPill.pillRef} aria-hidden="true" />
                    {chartPages.map((page, index) => {
                        const isActive = chartTab === page.id;
                        return (
                            <button
                                key={page.id}
                                ref={chartStepperPill.registerItem(page.id)}
                                type="button"
                                role="tab"
                                aria-selected={isActive}
                                className={`chart-step-tab liquid-pill-item ${isActive ? 'active' : ''} ${page.completed ? 'completed' : page.inProgress ? 'in-progress' : ''}`}
                                onClick={() => navigateToPage(page.id)}
                            >
                                <span className="chart-step-index" aria-hidden="true">
                                    {page.completed ? '✓' : index + 1}
                                </span>
                                <span className="chart-step-copy">
                                    <span className="chart-step-title">{page.label}</span>
                                    <span className="chart-step-sub">{page.statusSummary}</span>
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

            <div className="encounter-layout encounter-layout--dashboard" ref={pageTopRef}>
                <section className="panel patient-panel chart-workspace-panel" role="tabpanel" aria-label={currentPage.label}>
                    <header className="chart-page-banner">
                        <div className="chart-page-banner-copy">
                            <div className="chart-page-kicker-row">
                                <small className="chart-page-kicker">PAGE {currentPageIndex + 1} OF {chartPages.length} · {currentPage.kicker}</small>
                                <span className={`chart-page-state-pill ${currentPage.completed ? 'done' : currentPage.inProgress ? 'active' : ''}`}>
                                    {currentPage.completed ? '✓ Completed' : currentPage.inProgress ? 'In Progress' : 'Not Started'}
                                </span>
                            </div>
                            <h2>{currentPage.label}</h2>
                            <p>{currentPage.objective}</p>
                        </div>
                        <div className="chart-page-quick-nav" aria-label="Quick page navigation">
                            <button
                                type="button"
                                className="secondary small-btn"
                                disabled={!prevPage}
                                onClick={() => prevPage && navigateToPage(prevPage.id)}
                            >
                                ← Back
                            </button>
                            {nextPage && (
                                <button
                                    type="button"
                                    className="primary small-btn"
                                    onClick={() => navigateToPage(nextPage.id)}
                                >
                                    Next →
                                </button>
                            )}
                        </div>
                    </header>

                    {chartTab === 'interview' && (
                        <div className="chart-page-stack motion-page-enter" key="page-interview">
                            <div className="patient-stage chart-patient-banner">
                                <div className="patient-body">{session.case_id === 'pregnancy-001' ? '🤰🏽' : session.case_id === 'pediatric-001' ? '🧒🏽' : session.case_id === 'burn-001' ? '🩹' : session.case_id === 'trauma-001' ? '🚑' : session.case_id === 'respiratory-severe-001' ? '🫁' : '🧑🏽'}</div>
                                <div className="chart-patient-banner-body">
                                    <b>{session.patient?.age ? `${session.patient.age}-year-old ` : ''}{session.patient?.sex || currentCase.patient || 'Simulated patient'}</b>
                                    <p>{appearance || 'Ask focused history questions and inspect beside the patient.'}</p>
                                </div>
                            </div>

                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>CLINICAL INTERVIEW</small>
                                        <h3>Patient Dialogue</h3>
                                    </div>
                                    <span className="chart-count-pill">{messages.length} message{messages.length === 1 ? '' : 's'}</span>
                                </div>
                                <div className="chat-window">
                                    {messages.map((m, i) => (
                                        <div className={`chat-message ${m.role === 'student' ? 'from-student' : ''}`} key={i}>
                                            <small>{m.role === 'student' ? 'YOU · CLINICIAN' : 'PATIENT'}</small>
                                            <p>{m.content}</p>
                                            {m.role === 'patient' && <button className="listen" onClick={() => speak(m.content)}>▶ Listen</button>}
                                        </div>
                                    ))}
                                </div>
                                <div className="composer">
                                    <div
                                        className="bvie-mode-switcher liquid-pill-track"
                                        role="group"
                                        aria-label="Student input mode"
                                        ref={voiceModePill.containerRef}
                                    >
                                        <span className="liquid-pill-indicator liquid-pill-indicator--solid" ref={voiceModePill.pillRef} aria-hidden="true" />
                                        {[
                                            ['text', '⌨ Text'],
                                            ['dictation', '🎙️ Dictation (Review)'],
                                            ['live_voice', '🔊 Live Voice'],
                                        ].map(([mId, mLabel]) => (
                                            <button
                                                key={mId}
                                                ref={voiceModePill.registerItem(mId)}
                                                type="button"
                                                className={`bvie-mode-btn liquid-pill-item ${inputMode === mId ? 'active' : ''}`}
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
                            </div>

                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>BEDSIDE ACTIONS</small>
                                        <h3>Physical Examination & Immediate Stabilization</h3>
                                    </div>
                                    <span className="chart-count-pill">{examFindings.length} finding{examFindings.length === 1 ? '' : 's'}</span>
                                </div>

                                <div className="chart-split-grid">
                                    <div className="chart-action-group">
                                        <div className="subhead" style={{ marginTop: 0 }}>Bedside Physical Examination</div>
                                        <div className="chart-action-chips">
                                            {examManoeuvres.map(([k, label]) => (
                                                <button key={k} type="button" className="secondary small-btn" disabled={busy} onClick={() => performExam(k)}>🩺 {label}</button>
                                            ))}
                                        </div>
                                    </div>

                                    {canIntervene && (
                                        <div className="chart-action-group">
                                            <div className="subhead" style={{ marginTop: 0 }}>Immediate Stabilization</div>
                                            <div className="chart-action-chips">
                                                {bedsideInterventions.map(([k, label]) => (
                                                    <button key={k} type="button" className="secondary small-btn" disabled={busy} onClick={() => performIntervention(k)}>⚡ {label}</button>
                                                ))}
                                            </div>
                                        </div>
                                    )}
                                </div>

                                {examFindings.length > 0 ? (
                                    <div className="result-list" style={{ marginTop: '14px' }}>
                                        <div className="subhead">Recorded Bedside Findings</div>
                                        {examFindings.map((f, i) => <article className="result-card" key={i}><b>{f.action}</b><p>{f.finding}</p></article>)}
                                    </div>
                                ) : (
                                    <div className="empty-state" style={{ marginTop: '12px' }}>Select a physical examination manoeuvre or bedside stabilization action above to document findings.</div>
                                )}
                            </div>
                        </div>
                    )}

                    {chartTab === 'diagnostics' && canOrderTests && (
                        <div className="chart-page-stack motion-page-enter" key="page-diagnostics">
                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>DIAGNOSTIC WORKUP</small>
                                        <h3>Order Investigation</h3>
                                    </div>
                                    <span className="chart-count-pill">🔬 Lab & Imaging</span>
                                </div>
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
                            </div>

                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>DIAGNOSTIC RESULTS BOARD</small>
                                        <h3>Returned Results</h3>
                                    </div>
                                    <span className="chart-count-pill">{results.length} returned</span>
                                </div>
                                {results.length > 0 ? (
                                    <div className="result-list">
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
                                ) : (
                                    <div className="empty-state">No diagnostic results on this patient chart yet. Submit an indicated investigation above.</div>
                                )}
                            </div>
                        </div>
                    )}

                    {chartTab === 'medications' && (
                        <div className="chart-page-stack motion-page-enter" key="page-medications">
                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>PHARMACY & eMAR</small>
                                        <h3>{canPrescribe ? 'Prescribe & Administer Medications' : 'Bedside Medication Administration (eMAR)'}</h3>
                                    </div>
                                    <span className="chart-count-pill">💊 Safety Screened</span>
                                </div>
                                {canPrescribe ? (
                                    <>
                                        <p className="helper">Orders undergo clinical pharmacist screening for allergies, pregnancy, and renal contraindications before bedside eMAR release.</p>
                                        <div className="two-fields">
                                            <div>
                                                <label className="field-label">Medication</label>
                                                <select value={medId} onChange={e => setMedId(e.target.value)}>
                                                    {defaultMedications.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                                                </select>
                                            </div>
                                            <div>
                                                <label className="field-label">Clinical indication</label>
                                                <input value={medIndication} onChange={e => setMedIndication(e.target.value)} placeholder="e.g. Severe community-acquired pneumonia / sepsis" />
                                            </div>
                                        </div>
                                        <div style={{ display: 'flex', gap: '8px', marginTop: '12px', flexWrap: 'wrap' }}>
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
                                    <div className="notice">
                                        <b>Role Scope:</b> Medication ordering is reserved for prescribers. Review verified pharmacist orders below to document bedside eMAR administration.
                                    </div>
                                )}
                            </div>

                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>MEDICATION ADMINISTRATION RECORD</small>
                                        <h3>Active eMAR Orders</h3>
                                    </div>
                                    <span className="chart-count-pill">{prescriptions.length} order{prescriptions.length === 1 ? '' : 's'}</span>
                                </div>
                                {prescriptions.length > 0 ? (
                                    <div className="result-list">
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
                                    <div className="empty-state">No medications prescribed or dispensed on this chart yet.</div>
                                )}
                            </div>
                        </div>
                    )}

                    {chartTab === 'team_notes' && (
                        <div className="chart-page-stack motion-page-enter" key="page-team_notes">
                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>INTERPROFESSIONAL COLLABORATION</small>
                                        <h3>Consult Interprofessional Hospital Team</h3>
                                    </div>
                                    <span className="chart-count-pill">{agentLogs.length} consult{agentLogs.length === 1 ? '' : 's'}</span>
                                </div>
                                <div className="chart-team-box">
                                    <select value={selectedAgent} onChange={e => setSelectedAgent(e.target.value)}>
                                        {aiTeamMembers.map(a => <option key={a.id} value={a.id}>{a.name} — {a.role}</option>)}
                                    </select>
                                    <div className="chart-action-chips">
                                        <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('What are the current vital signs and NEWS2 score?', 'ai_nurse')}>Nurse: Vitals & NEWS2</button>
                                        <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('Please start high-flow oxygen at 15L/min now.', 'ai_nurse')}>Nurse: Start O₂</button>
                                        <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('What differential diagnoses and workup should we prioritize?', 'ai_doctor')}>Resident Consult</button>
                                        <button type="button" className="secondary small-btn" disabled={busy} onClick={() => consultTeamAgent('I am escalating this unstable patient for senior review.', 'ai_senior_doctor')}>Senior Escalation</button>
                                    </div>
                                    <div style={{ display: 'flex', gap: '8px' }}>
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
                            </div>

                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>ELECTRONIC CLINICAL DOCUMENTATION</small>
                                        <h3>Structured SOAP Clinical Note</h3>
                                    </div>
                                    <span className="chart-count-pill">{clinicalNotes.length} saved</span>
                                </div>
                                <label className="field-label">Note type</label>
                                <select value={noteType} onChange={e => setNoteType(e.target.value)}>
                                    <option value="doctor_soap_note">Clinician SOAP Note</option>
                                    <option value="nursing_assessment">Nursing Assessment Note</option>
                                    <option value="triage_note">Emergency Triage Note</option>
                                    <option value="senior_review_note">Senior Review Note</option>
                                </select>
                                <div className="chart-structured-grid">
                                    <div className="chart-structured-field">
                                        <label className="field-label">S — Subjective</label>
                                        <input value={noteSubj} onChange={e => setNoteSubj(e.target.value)} placeholder="Presenting symptoms, onset, allergies" />
                                        <ClinicalDictationControl compact clinicalContext="clinical_note_subjective" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate S" onApprove={(t) => setNoteSubj((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">O — Objective</label>
                                        <input value={noteObj} onChange={e => setNoteObj(e.target.value)} placeholder="Vitals, NEWS2, physical exam & lab findings" />
                                        <ClinicalDictationControl compact clinicalContext="clinical_note_objective" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate O" onApprove={(t) => setNoteObj((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">A — Assessment</label>
                                        <input value={noteAss} onChange={e => setNoteAss(e.target.value)} placeholder="Working diagnosis & severity assessment" />
                                        <ClinicalDictationControl compact clinicalContext="clinical_note_assessment" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate A" onApprove={(t) => setNoteAss((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">P — Plan</label>
                                        <input value={notePlan} onChange={e => setNotePlan(e.target.value)} placeholder="Stabilization, medications, escalation & monitoring" />
                                        <ClinicalDictationControl compact clinicalContext="clinical_note_plan" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate P" onApprove={(t) => setNotePlan((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                </div>
                                <button type="button" className="primary full" style={{ marginTop: '8px' }} disabled={busy} onClick={submitClinicalNote}>Save Clinical Note →</button>
                                {clinicalNotes.length > 0 && (
                                    <div className="result-list" style={{ marginTop: '12px' }}>
                                        {clinicalNotes.map((cn, i) => (
                                            <article className="result-card" key={cn.note_id || i}>
                                                <b>{cn.note_type} · {cn.author_name}</b>
                                                <p><b>S:</b> {cn.subjective} | <b>O:</b> {cn.objective} | <b>A:</b> {cn.assessment} | <b>P:</b> {cn.plan}</p>
                                            </article>
                                        ))}
                                    </div>
                                )}
                            </div>
                        </div>
                    )}

                    {chartTab === 'handover_submit' && (
                        <div className="chart-page-stack motion-page-enter" key="page-handover_submit">
                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>ESCALATION & DISPOSITION</small>
                                        <h3>SBAR Handover & Disposition</h3>
                                    </div>
                                    <span className="chart-count-pill">{handoverHistory.length} logged</span>
                                </div>
                                <div className="two-fields">
                                    <div>
                                        <label className="field-label">Disposition action</label>
                                        <select value={sbarAction} onChange={e => setSbarAction(e.target.value)}>
                                            <option value="transfer">Transfer department</option>
                                            <option value="admit">Admit to ward bed</option>
                                            <option value="discharge">Discharge with safety-net</option>
                                        </select>
                                    </div>
                                    <div>
                                        <label className="field-label">Target department</label>
                                        <select value={sbarTargetDept} onChange={e => setSbarTargetDept(e.target.value)}>
                                            <option value="icu">Intensive Care (ICU)</option>
                                            <option value="medical">Acute Medical Ward</option>
                                            <option value="obs">Maternity & Obstetrics</option>
                                            <option value="peds">Pediatric Unit</option>
                                            <option value="resus">Emergency Resus</option>
                                        </select>
                                    </div>
                                </div>
                                <div className="chart-structured-grid">
                                    <div className="chart-structured-field">
                                        <label className="field-label">S — Situation</label>
                                        <input value={sbarSit} onChange={e => setSbarSit(e.target.value)} placeholder="Patient identity, NEWS2 & escalation reason" />
                                        <ClinicalDictationControl compact clinicalContext="sbar_situation" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate S" onApprove={(t) => setSbarSit((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">B — Background</label>
                                        <input value={sbarBg} onChange={e => setSbarBg(e.target.value)} placeholder="Presenting history & allergies" />
                                        <ClinicalDictationControl compact clinicalContext="sbar_background" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate B" onApprove={(t) => setSbarBg((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">A — Assessment</label>
                                        <input value={sbarAss || noteAss} onChange={e => setSbarAss(e.target.value)} placeholder="ABCDE, vitals & diagnostic findings" />
                                        <ClinicalDictationControl compact clinicalContext="sbar_assessment" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate A" onApprove={(t) => setSbarAss((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">R — Recommendation</label>
                                        <input value={sbarRec} onChange={e => setSbarRec(e.target.value)} placeholder="Urgent senior review & bed request" />
                                        <ClinicalDictationControl compact clinicalContext="sbar_recommendation" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate R" onApprove={(t) => setSbarRec((p) => (p ? `${p.trim()} ${t}` : t))} />
                                    </div>
                                </div>
                                <button type="button" className="secondary full" style={{ marginTop: '8px' }} disabled={busy} onClick={submitHandover}>Record SBAR Handover →</button>
                                {handoverHistory.length > 0 && (
                                    <div className="result-list" style={{ marginTop: '12px' }}>
                                        {handoverHistory.map((h, i) => <article className="result-card" key={i}><b>{h.disposition_action.toUpperCase()} → {h.to_department.toUpperCase()} {h.allocated_bed ? `(Bed ${h.allocated_bed})` : ''}</b><p>{h.senior_response}</p></article>)}
                                    </div>
                                )}
                            </div>

                            <div className="chart-section-card">
                                <div className="chart-section-head">
                                    <div>
                                        <small>FINAL SYNTHESIS</small>
                                        <h3>Final Clinical Plan & Encounter Submission</h3>
                                    </div>
                                    <span className="chart-count-pill">
                                        {readinessChecklist.filter((item) => item.done).length}/{readinessChecklist.length} checked
                                    </span>
                                </div>

                                <div className="chart-readiness-strip" aria-label="Pre-submission clinical checklist">
                                    {readinessChecklist.map((item) => (
                                        <button
                                            key={item.label}
                                            type="button"
                                            className={`chart-readiness-pill ${item.done ? 'done' : ''}`}
                                            onClick={() => item.pageId !== chartTab && navigateToPage(item.pageId)}
                                        >
                                            <span>{item.done ? '✓' : '○'}</span> {item.label}
                                        </button>
                                    ))}
                                </div>

                                <div className="chart-structured-grid">
                                    <div className="chart-structured-field">
                                        <label className="field-label">Differential diagnoses <small>(comma-separated)</small></label>
                                        <textarea value={differential} onChange={e => setDifferential(e.target.value)} rows={2} placeholder="Diagnosis A, diagnosis B, diagnosis C" />
                                        <ClinicalDictationControl compact clinicalContext="differential" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate differentials" onApprove={(t) => setDifferential((p) => (p ? `${p.trim()}, ${t}` : t))} />
                                    </div>
                                    <div className="chart-structured-field">
                                        <label className="field-label">Final diagnosis</label>
                                        <input value={diagnosis} onChange={e => setDiagnosis(e.target.value)} placeholder="Your best-supported working diagnosis" />
                                        <ClinicalDictationControl compact clinicalContext="final_diagnosis" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate diagnosis" onApprove={(t) => setDiagnosis(t)} />
                                    </div>
                                </div>

                                <label className="field-label">Management plan checklist</label>
                                <div className="checklist">{managementOptions.map(m => <label key={m}><input type="checkbox" checked={management.includes(m)} onChange={() => toggleManagement(m)} /><span>{m}</span></label>)}</div>

                                <label className="field-label">Clinical reasoning summary</label>
                                <textarea value={reflection} onChange={e => setReflection(e.target.value)} rows={3} placeholder="Summarize how history, bedside findings, and investigations support your plan…" />
                                <ClinicalDictationControl clinicalContext="clinical_report" sessionId={session.session_id} mode={session.mode} disabled={busy} label="Dictate clinical summary" onApprove={(t) => setReflection((p) => (p ? `${p.trim()} ${t}` : t))} />

                                <button className="primary full" style={{ marginTop: '12px' }} disabled={busy} onClick={finish}>
                                    {busy ? 'Submitting…' : session.mode === 'exam' ? 'Submit Controlled Examination →' : 'Complete Encounter & View Feedback →'}
                                </button>
                            </div>
                        </div>
                    )}

                    <footer className="chart-page-footer" aria-label="Encounter chart pagination">
                        <button
                            type="button"
                            className="secondary chart-nav-btn"
                            disabled={!prevPage}
                            onClick={() => prevPage && navigateToPage(prevPage.id)}
                        >
                            {prevPage ? `← Back: ${prevPage.shortTitle}` : '← Start of Chart'}
                        </button>

                        <div className="chart-page-dots" aria-label={`Page ${currentPageIndex + 1} of ${chartPages.length}`}>
                            {chartPages.map((p, idx) => (
                                <button
                                    key={p.id}
                                    type="button"
                                    className={`chart-dot ${idx === currentPageIndex ? 'active' : ''} ${p.completed ? 'completed' : ''}`}
                                    aria-label={`Go to step ${idx + 1}: ${p.shortTitle}`}
                                    title={`${idx + 1}. ${p.shortTitle}`}
                                    onClick={() => navigateToPage(p.id)}
                                />
                            ))}
                            <span className="chart-page-counter">{currentPageIndex + 1} / {chartPages.length}</span>
                        </div>

                        {nextPage ? (
                            <button
                                type="button"
                                className="primary chart-nav-btn"
                                onClick={() => navigateToPage(nextPage.id)}
                            >
                                {`Next: ${nextPage.shortTitle} →`}
                            </button>
                        ) : (
                            <button
                                type="button"
                                className="primary chart-nav-btn"
                                disabled={busy}
                                onClick={finish}
                            >
                                {busy ? 'Submitting…' : session.mode === 'exam' ? 'Submit Exam →' : 'Finish Chart →'}
                            </button>
                        )}
                    </footer>
                </section>

                <aside className="workbench workbench--sticky">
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
                            <div className="chart-telemetry-meta">
                                <span>Clock: <b>T+{simState.clock}m</b></span>
                                {simState.news2 && <span>NEWS2: <b>{simState.news2.total}</b> ({simState.news2.risk_level})</span>}
                            </div>
                        )}
                    </section>

                    <section className="panel chart-overview-rail">
                        <div className="panel-heading compact">
                            <div><small>CHART SECTIONS</small><h3>Quick Jump</h3></div>
                            <span className="chart-count-pill">{completedPagesCount}/{chartPages.length}</span>
                        </div>
                        <div className="chart-rail-list">
                            {chartPages.map((page, idx) => (
                                <button
                                    key={page.id}
                                    type="button"
                                    className={`chart-rail-item ${chartTab === page.id ? 'active' : ''} ${page.completed ? 'completed' : ''}`}
                                    onClick={() => navigateToPage(page.id)}
                                >
                                    <span className="chart-rail-badge">{page.completed ? '✓' : idx + 1}</span>
                                    <span className="chart-rail-text">
                                        <b>{page.shortTitle}</b>
                                        <small>{page.statusSummary}</small>
                                    </span>
                                    <span className="chart-rail-arrow" aria-hidden="true">›</span>
                                </button>
                            ))}
                        </div>
                    </section>

                    {workflowState && (
                        <section className="panel chart-journey-rail">
                            <div className="panel-heading compact">
                                <div><small>CLINICAL JOURNEY</small><h3>Stage {workflowState.completed_stages_count}/{workflowState.total_stages_count}</h3></div>
                                <span className="good-tag">{formatStageLabel(workflowState.current_stage_id)}</span>
                            </div>
                            <div className="chart-progress-track" style={{ marginBottom: '10px' }} aria-hidden="true">
                                <div
                                    className="chart-progress-fill"
                                    style={{
                                        width: `${Math.min(100, Math.round(((workflowState.completed_stages_count || 0) / Math.max(1, workflowState.total_stages_count || 1)) * 100))}%`,
                                    }}
                                />
                            </div>
                            {workflowState.safety_gates?.discharge_block_reason && (
                                <small className="result-feedback" style={{ display: 'block', color: '#b91c1c', marginBottom: '8px' }}>
                                    ⚠️ Safety Gate: {workflowState.safety_gates.discharge_block_reason}
                                </small>
                            )}
                            {(workflowState.stages || []).length > 0 && (
                                <details className="chart-stages-details">
                                    <summary>View all {workflowState.stages.length} hospital workflow stages</summary>
                                    <div className="chart-stages-grid">
                                        {workflowState.stages.map(st => (
                                            <span key={st.stage_id} className={st.status === 'completed' ? 'good-tag' : st.status === 'in_progress' ? 'warn-tag' : 'case-status'} style={{ fontSize: '10.5px' }}>
                                                {st.stage_number}. {formatStageLabel(st.stage_id)}
                                            </span>
                                        ))}
                                    </div>
                                </details>
                            )}
                        </section>
                    )}
                </aside>
            </div>
        </>
    );
}
