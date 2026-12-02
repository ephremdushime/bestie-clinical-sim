import React from 'react';
import { StatusBadge } from '../ui/WorkspacePrimitives';
import { AnimatedNumber, SegmentedPaceGauge } from '../ui/MotionPrimitives';
import { getTimeOfDayGreeting } from '../../utils/motion';

export default function StudentDashboardPanel({
    account,
    cases,
    session,
    currentCase,
    studentPortfolioData,
    portfolioData,
    onResumeEncounter,
    onStartRecommended,
    onOpenOsce,
    onOpenPortfolio,
    onJoinExam,
}) {
    const respiratoryCase = cases.find((c) => c.id === 'respiratory-severe-001') || cases[0] || null;
    const practiceList = portfolioData?.encounters || portfolioData?.recent_sessions || [];
    const completedPracticeCount = portfolioData?.completed_encounters ?? practiceList.length;
    const osceAttempts = studentPortfolioData?.total_osce_encounters || 0;
    const totalCompleted = completedPracticeCount + osceAttempts;
    const avgScore = osceAttempts > 0 ? (studentPortfolioData?.average_score_percentage ?? null) : null;
    const latestFeedback = studentPortfolioData?.recent_evaluations?.[0] || practiceList[0] || null;
    const remediation = osceAttempts > 0 ? (studentPortfolioData?.remediation_topics?.[0] || null) : null;

    const uniqueCompletedCases = new Set([
        ...practiceList.filter((item) => item.status === 'completed').map((item) => item.case_id),
        ...(studentPortfolioData?.recent_evaluations || []).map((ev) => ev.case_id).filter(Boolean),
    ]);
    const totalCatalogCount = Math.max(1, cases.length);
    const curriculumPacePct = Math.min(100, Math.round((uniqueCompletedCases.size / totalCatalogCount) * 100));
    const firstName = String(account?.display_name || 'Clinician').trim().split(/\s+/)[0];
    const greeting = getTimeOfDayGreeting();

    return (
        <section className="student-dashboard-strip" aria-label="Student learning progress and next activity">
            <div className="student-dash-card student-dash-card--primary motion-stagger-item" style={{ '--stagger-i': 0 }}>
                <div className="student-dash-head">
                    <div>
                        <small className="student-dash-kicker">
                            {session ? 'ACTIVE CLINICAL ENCOUNTER' : `${greeting.toUpperCase()}, ${firstName.toUpperCase()} · RESPIRATORY MEDICINE`}
                        </small>
                        <h3>
                            {session
                                ? `Resume: ${currentCase?.title || session.case_id}`
                                : (respiratoryCase?.title || 'Severe respiratory presentation')}
                        </h3>
                    </div>
                    <StatusBadge variant={session ? 'warning' : 'info'}>
                        {session ? `Session #${session.session_id}` : 'Priority Module'}
                    </StatusBadge>
                </div>
                <p className="student-dash-copy">
                    {session
                        ? 'Your bedside observations, dialogue transcript, and clinical orders are preserved. Continue your structured assessment and handover.'
                        : 'Core respiratory medicine scenario: evaluate acute breathlessness, hypoxaemia, sepsis resuscitation, allergy-safe prescribing, and SBAR escalation.'}
                </p>
                <div className="student-dash-actions">
                    {session ? (
                        <button type="button" className="primary small-btn" onClick={onResumeEncounter}>
                            Resume Active Encounter →
                        </button>
                    ) : respiratoryCase ? (
                        <button
                            type="button"
                            className="primary small-btn"
                            onClick={() => onStartRecommended(respiratoryCase.id)}
                        >
                            Start Respiratory Scenario →
                        </button>
                    ) : null}
                    <button type="button" className="secondary small-btn" onClick={onOpenOsce}>
                        View OSCE Stations
                    </button>
                    <button type="button" className="secondary small-btn" onClick={onJoinExam}>
                        Join Exam Code
                    </button>
                </div>
            </div>

            <div className="student-dash-card motion-stagger-item" style={{ '--stagger-i': 1 }}>
                <div className="student-dash-head">
                    <div>
                        <small className="student-dash-kicker">LEARNING PROGRESS · {account.display_name.toUpperCase()}</small>
                        <h3>{totalCompleted > 0 ? `${totalCompleted} Completed Encounter${totalCompleted === 1 ? '' : 's'}` : 'Ready to Begin Training'}</h3>
                    </div>
                    {avgScore !== null && (
                        <StatusBadge variant={avgScore >= 70 ? 'success' : 'warning'}>
                            Avg {avgScore}%
                        </StatusBadge>
                    )}
                </div>

                <div className="student-progress-meta">
                    <div>
                        <small>Practice Sessions</small>
                        <b><AnimatedNumber value={completedPracticeCount} /></b>
                    </div>
                    <div>
                        <small>OSCE Stations</small>
                        <b><AnimatedNumber value={osceAttempts} /></b>
                    </div>
                    <div>
                        <small>Available Cases</small>
                        <b><AnimatedNumber value={cases.length} /></b>
                    </div>
                </div>

                <SegmentedPaceGauge
                    kicker="CURRICULUM COVERAGE"
                    title="Scenario Completion Pace"
                    percent={curriculumPacePct}
                    caption={`${uniqueCompletedCases.size} of ${cases.length} unique clinical scenarios completed`}
                    segments={20}
                />

                {remediation ? (
                    <p className="student-dash-feedback">
                        <b>Focus area:</b> {remediation.title} — {remediation.recommendation}
                    </p>
                ) : latestFeedback ? (
                    <p className="student-dash-feedback">
                        <b>Recent feedback:</b> {latestFeedback.station_title || latestFeedback.case_id} ({latestFeedback.percentage ?? latestFeedback.score ?? '—'}%)
                    </p>
                ) : (
                    <p className="student-dash-feedback">
                        Complete your first respiratory encounter or timed OSCE station to build your longitudinal competency portfolio.
                    </p>
                )}

                <div className="student-dash-actions">
                    <button type="button" className="text-action" onClick={onOpenPortfolio}>
                        Open Full Learning Portfolio →
                    </button>
                </div>
            </div>
        </section>
    );
}
