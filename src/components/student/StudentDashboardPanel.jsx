import React from 'react';
import { StatusBadge } from '../ui/WorkspacePrimitives';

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

    return (
        <section className="student-dashboard-strip" aria-label="Student learning progress and next activity">
            <div className="student-dash-card student-dash-card--primary">
                <div className="student-dash-head">
                    <div>
                        <small className="student-dash-kicker">
                            {session ? 'ACTIVE CLINICAL ENCOUNTER' : 'RECOMMENDED NEXT ACTIVITY · RESPIRATORY MEDICINE'}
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

            <div className="student-dash-card">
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
                        <b>{completedPracticeCount}</b>
                    </div>
                    <div>
                        <small>OSCE Stations</small>
                        <b>{osceAttempts}</b>
                    </div>
                    <div>
                        <small>Available Cases</small>
                        <b>{cases.length}</b>
                    </div>
                </div>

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
