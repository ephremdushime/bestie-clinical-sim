import React, { useMemo, useState } from 'react';
import { apiRequest } from '../utils/api';
import { getTimeOfDayGreeting } from '../utils/motion';
import {
    AnimatedNumber,
    LongitudinalTrendChart,
    SegmentedPaceGauge,
    useLiquidPill,
} from '../components/ui/MotionPrimitives';

const SHORT_DOMAIN_LABELS = {
    communication: 'Communication',
    abcde_assessment: 'ABCDE Exam',
    diagnostic_justification: 'Diagnostics',
    acute_stabilization: 'Stabilization',
    sbar_handover: 'SBAR Handover',
};

const DEFAULT_RADAR_DOMAINS = [
    { domain_id: 'communication', title: 'Communication & Professionalism', score_percentage: 0, status: 'needs_practice' },
    { domain_id: 'abcde_assessment', title: 'Systematic ABCDE Physical Examination', score_percentage: 0, status: 'needs_practice' },
    { domain_id: 'diagnostic_justification', title: 'Targeted Investigations & Indication Justification', score_percentage: 0, status: 'needs_practice' },
    { domain_id: 'acute_stabilization', title: 'Acute Resuscitation & Patient Safety', score_percentage: 0, status: 'needs_practice' },
    { domain_id: 'sbar_handover', title: 'Structured SBAR Handover & Escalation', score_percentage: 0, status: 'needs_practice' },
];

function getInitials(name) {
    const parts = String(name || 'Learner').trim().split(/\s+/).filter(Boolean);
    if (parts.length === 0) return 'CS';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

function formatDateStamp(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ');
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function CompetencyRadarChart({ domains }) {
    const items = domains.length === 5 ? domains : DEFAULT_RADAR_DOMAINS;
    const cx = 150;
    const cy = 138;
    const maxRadius = 86;
    const levels = [25, 50, 75, 100];

    const pointAt = (index, pct) => {
        const angle = -Math.PI / 2 + (index * 2 * Math.PI) / items.length;
        const r = (Math.max(0, Math.min(100, pct)) / 100) * maxRadius;
        return {
            x: cx + r * Math.cos(angle),
            y: cy + r * Math.sin(angle),
        };
    };

    const dataPoints = items.map((d, idx) => pointAt(idx, Number(d.score_percentage || 0)));
    const polygonStr = dataPoints.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');

    return (
        <div className="portfolio-radar-wrap">
            <svg viewBox="0 0 300 272" className="portfolio-radar-svg" role="img" aria-label="5-domain OSCE clinical competency radar chart">
                {levels.map((lvl) => {
                    const ring = items.map((_, idx) => {
                        const p = pointAt(idx, lvl);
                        return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
                    }).join(' ');
                    return (
                        <polygon
                            key={lvl}
                            points={ring}
                            className="portfolio-radar-ring"
                        />
                    );
                })}

                {items.map((item, idx) => {
                    const outer = pointAt(idx, 100);
                    const labelPos = pointAt(idx, 126);
                    const anchor = labelPos.x < cx - 12 ? 'end' : labelPos.x > cx + 12 ? 'start' : 'middle';
                    const shortLabel = SHORT_DOMAIN_LABELS[item.domain_id] || item.title.split(' ')[0];
                    return (
                        <g key={item.domain_id}>
                            <line x1={cx} y1={cy} x2={outer.x} y2={outer.y} className="portfolio-radar-axis" />
                            <text
                                x={labelPos.x}
                                y={labelPos.y}
                                textAnchor={anchor}
                                dominantBaseline="middle"
                                className="portfolio-radar-label"
                            >
                                {shortLabel}
                            </text>
                        </g>
                    );
                })}

                <polygon points={polygonStr} className="portfolio-radar-area" />
                {dataPoints.map((p, idx) => (
                    <circle key={items[idx].domain_id} cx={p.x} cy={p.y} r="4" className="portfolio-radar-dot" />
                ))}
            </svg>
        </div>
    );
}

export default function StudentPortfolioView({
    account,
    cases = [],
    studentPortfolioData,
    portfolioData,
    busy = false,
    onRefresh,
    onOpenSessionReplay,
    onStartPractice,
    onOpenOsceStations,
}) {
    const [historyTab, setHistoryTab] = useState('all'); // all | osce | practice
    const [statusFilter, setStatusFilter] = useState('all'); // all | completed | active
    const [searchQuery, setSearchQuery] = useState('');
    const [exportBusy, setExportBusy] = useState(false);
    const [exportFeedback, setExportFeedback] = useState('');
    const historyPill = useLiquidPill(historyTab, { radius: 7 });

    const caseTitleById = useMemo(() => {
        const map = new Map();
        (cases || []).forEach((c) => map.set(c.id, c.title));
        return map;
    }, [cases]);

    const practiceEncounters = useMemo(() => {
        const raw = portfolioData?.encounters || portfolioData?.recent_sessions || [];
        return raw.map((item) => {
            const sid = item.session_id ?? item.id;
            const cid = item.case_id || 'clinical-case';
            return {
                sessionId: sid,
                caseId: cid,
                title: cid === 'controlled-exam'
                    ? 'Controlled Clinical Examination'
                    : (caseTitleById.get(cid) || cid),
                mode: item.mode || 'practice',
                status: item.status || 'completed',
                createdAt: item.created_at || '',
                score: item.score ?? null,
            };
        });
    }, [portfolioData, caseTitleById]);

    const osceEvaluations = useMemo(
        () => studentPortfolioData?.recent_evaluations || [],
        [studentPortfolioData]
    );

    const practiceDomains = useMemo(
        () => portfolioData?.competency_domains || [],
        [portfolioData]
    );

    const radarProfile = useMemo(() => {
        const profile = studentPortfolioData?.radar_profile || [];
        return profile.length > 0 ? profile : DEFAULT_RADAR_DOMAINS;
    }, [studentPortfolioData]);

    const totalPracticeEncounters = portfolioData?.total_encounters ?? practiceEncounters.length;
    const completedPracticeCount = portfolioData?.completed_encounters
        ?? practiceEncounters.filter((e) => e.status === 'completed').length;
    const activePracticeCount = Math.max(0, totalPracticeEncounters - completedPracticeCount);

    const totalOsceEncounters = studentPortfolioData?.total_osce_encounters ?? 0;
    const oscePasses = studentPortfolioData?.passes ?? 0;
    const oscePassRate = studentPortfolioData?.pass_rate_percentage ?? 0;
    const osceAvgScore = studentPortfolioData?.average_score_percentage ?? 0;
    const certifiedCount = osceEvaluations.filter((ev) => ev.is_certified).length;
    const pendingCertCount = Math.max(0, osceEvaluations.length - certifiedCount);

    const scoredPractice = practiceEncounters.filter((e) => typeof e.score === 'number');
    const practiceAvgScore = scoredPractice.length > 0
        ? Math.round(scoredPractice.reduce((acc, item) => acc + item.score, 0) / scoredPractice.length)
        : null;

    const remediationTopics = studentPortfolioData?.remediation_topics || [];
    const learnerName = studentPortfolioData?.learner_name || account?.display_name || 'Student';
    const greeting = getTimeOfDayGreeting();

    const uniqueCompletedCaseCount = useMemo(() => {
        const ids = new Set([
            ...practiceEncounters.filter((e) => e.status === 'completed').map((e) => e.caseId),
            ...osceEvaluations.map((ev) => ev.case_id).filter(Boolean),
        ]);
        return ids.size;
    }, [practiceEncounters, osceEvaluations]);

    const curriculumPacePct = Math.min(
        100,
        Math.round((uniqueCompletedCaseCount / Math.max(1, cases.length || 12)) * 100)
    );

    const trendPoints = useMemo(() => {
        const combined = [];
        practiceEncounters.forEach((s) => {
            if (typeof s.score === 'number') {
                combined.push({
                    key: `p-${s.sessionId}`,
                    timestamp: s.createdAt || '',
                    shortLabel: `#${s.sessionId}`,
                    label: s.title,
                    meta: `Practice · ${formatDateStamp(s.createdAt)}`,
                    score: s.score,
                });
            }
        });
        osceEvaluations.forEach((ev, idx) => {
            if (typeof ev.percentage === 'number') {
                combined.push({
                    key: `o-${ev.evaluation_id || idx}`,
                    timestamp: ev.created_at || '',
                    shortLabel: `OSCE ${idx + 1}`,
                    label: ev.station_title || ev.station_id || 'OSCE Station',
                    meta: `OSCE · ${formatDateStamp(ev.created_at)}`,
                    score: ev.percentage,
                });
            }
        });
        combined.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
        return combined.slice(-10);
    }, [practiceEncounters, osceEvaluations]);

    const queryLower = searchQuery.trim().toLowerCase();

    const filteredPractice = useMemo(() => {
        return practiceEncounters.filter((item) => {
            if (statusFilter !== 'all' && item.status !== statusFilter) return false;
            if (!queryLower) return true;
            return (
                item.title.toLowerCase().includes(queryLower)
                || item.caseId.toLowerCase().includes(queryLower)
                || String(item.sessionId).includes(queryLower)
                || item.mode.toLowerCase().includes(queryLower)
            );
        });
    }, [practiceEncounters, statusFilter, queryLower]);

    const filteredOsce = useMemo(() => {
        return osceEvaluations.filter((ev) => {
            if (!queryLower) return true;
            const label = String(ev.station_title || ev.station_id || '').toLowerCase();
            return (
                label.includes(queryLower)
                || String(ev.session_id || '').includes(queryLower)
                || String(ev.pass_status || '').toLowerCase().includes(queryLower)
            );
        });
    }, [osceEvaluations, queryLower]);

    const handleExportPortfolio = async () => {
        setExportBusy(true);
        setExportFeedback('');
        try {
            const payload = await apiRequest('/student/portfolio/export');
            const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            const stamp = new Date().toISOString().slice(0, 10);
            a.href = url;
            a.download = `bestie-clinical-portfolio-${stamp}.json`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            setExportFeedback('Certified portfolio export downloaded.');
        } catch (err) {
            setExportFeedback(err?.message || 'Unable to export portfolio right now.');
        } finally {
            setExportBusy(false);
        }
    };

    const showOsceTable = historyTab === 'all' || historyTab === 'osce';
    const showPracticeTable = historyTab === 'all' || historyTab === 'practice';

    return (
        <div className="portfolio-page">
            <section className="portfolio-hero">
                <div className="portfolio-hero-identity">
                    <div className="portfolio-avatar" aria-hidden="true">
                        {getInitials(learnerName)}
                    </div>
                    <div className="portfolio-hero-copy">
                        <div className="eyebrow">{greeting.toUpperCase()} · PERSONAL LEARNING PORTFOLIO</div>
                        <h1>{learnerName}&apos;s Portfolio</h1>
                        <p>
                            Longitudinal competency tracking across OSCE domains, formative practice encounters, faculty certifications, and targeted remediation.
                        </p>
                        <div className="portfolio-hero-tags">
                            <span className="ui-badge ui-badge--info">{(account?.role || 'learner').replace(/_/g, ' ')}</span>
                            {account?.institution_name && (
                                <span className="ui-badge ui-badge--neutral">{account.institution_name}</span>
                            )}
                            <span className="ui-badge ui-badge--success">
                                {totalPracticeEncounters + totalOsceEncounters} recorded encounter{(totalPracticeEncounters + totalOsceEncounters) === 1 ? '' : 's'}
                            </span>
                        </div>
                    </div>
                </div>

                <div className="portfolio-hero-actions">
                    <button type="button" className="primary" onClick={onStartPractice}>
                        Start Clinical Case →
                    </button>
                    <button type="button" className="secondary" onClick={onOpenOsceStations}>
                        OSCE Stations
                    </button>
                    <button type="button" className="secondary" disabled={exportBusy} onClick={handleExportPortfolio}>
                        {exportBusy ? 'Exporting…' : '⬇ Export Portfolio'}
                    </button>
                    <button type="button" className="secondary" disabled={busy} onClick={onRefresh}>
                        ↻ Refresh
                    </button>
                </div>
            </section>

            {exportFeedback && (
                <div className="portfolio-toast" role="status">
                    {exportFeedback}
                </div>
            )}

            <section className="portfolio-kpi-grid" aria-label="Portfolio performance summary">
                <article className="portfolio-kpi-card motion-stagger-item" style={{ '--stagger-i': 0 }}>
                    <div className="portfolio-kpi-top">
                        <small>CLINICAL ENCOUNTERS</small>
                        <span className="portfolio-kpi-icon" aria-hidden="true">🩺</span>
                    </div>
                    <div className="portfolio-kpi-value"><AnimatedNumber value={totalPracticeEncounters} /></div>
                    <div className="portfolio-kpi-sub">
                        {completedPracticeCount} completed · {activePracticeCount} in progress
                    </div>
                </article>

                <article className="portfolio-kpi-card motion-stagger-item" style={{ '--stagger-i': 1 }}>
                    <div className="portfolio-kpi-top">
                        <small>OSCE STATIONS PASSED</small>
                        <span className="portfolio-kpi-icon" aria-hidden="true">⏱</span>
                    </div>
                    <div className="portfolio-kpi-value">
                        <AnimatedNumber value={oscePasses} /><span className="portfolio-kpi-denom">/{totalOsceEncounters}</span>
                    </div>
                    <div className="portfolio-kpi-sub">
                        {totalOsceEncounters > 0 ? `${oscePassRate}% OSCE pass rate` : 'No timed OSCE completed yet'}
                    </div>
                </article>

                <article className="portfolio-kpi-card motion-stagger-item" style={{ '--stagger-i': 2 }}>
                    <div className="portfolio-kpi-top">
                        <small>{totalOsceEncounters > 0 ? 'AVERAGE OSCE SCORE' : 'FORMATIVE PRACTICE AVG'}</small>
                        <span className="portfolio-kpi-icon" aria-hidden="true">📈</span>
                    </div>
                    <div className="portfolio-kpi-value">
                        {totalOsceEncounters > 0
                            ? <AnimatedNumber value={osceAvgScore} decimals={osceAvgScore % 1 === 0 ? 0 : 1} suffix="%" />
                            : (practiceAvgScore !== null ? <AnimatedNumber value={practiceAvgScore} suffix="%" /> : '—')}
                    </div>
                    <div className="portfolio-kpi-sub">
                        {totalOsceEncounters > 0
                            ? (practiceAvgScore !== null ? `Formative practice avg: ${practiceAvgScore}%` : 'Across evaluated OSCE stations')
                            : (scoredPractice.length > 0 ? `Across ${scoredPractice.length} scored practice case${scoredPractice.length === 1 ? '' : 's'}` : 'Complete a case to calculate score')}
                    </div>
                </article>

                <article className="portfolio-kpi-card motion-stagger-item" style={{ '--stagger-i': 3 }}>
                    <div className="portfolio-kpi-top">
                        <small>FACULTY-REVIEWED ASSESSMENTS</small>
                        <span className="portfolio-kpi-icon" aria-hidden="true">🏅</span>
                    </div>
                    <div className="portfolio-kpi-value"><AnimatedNumber value={certifiedCount} /></div>
                    <div className="portfolio-kpi-sub">
                        {pendingCertCount > 0
                            ? `${pendingCertCount} awaiting faculty review`
                            : (certifiedCount > 0 ? 'All evaluations reviewed by faculty' : 'Formative learning feedback only')}
                    </div>
                </article>
            </section>

            <section className="portfolio-trend-row">
                <div className="panel portfolio-card motion-stagger-item" style={{ '--stagger-i': 4 }}>
                    <LongitudinalTrendChart
                        points={trendPoints}
                        title="Clinical Score Trajectory"
                        subtitle="Interactive longitudinal performance across scored practice and OSCE sessions"
                    />
                </div>
                <div className="panel portfolio-card portfolio-pace-column motion-stagger-item" style={{ '--stagger-i': 5 }}>
                    <SegmentedPaceGauge
                        kicker="CLINICAL CURRICULUM PACE"
                        title="Case Library Coverage"
                        percent={curriculumPacePct}
                        caption={`${uniqueCompletedCaseCount} of ${cases.length || 12} clinical scenarios completed`}
                        segments={24}
                    />
                    <div className="portfolio-next-up">
                        <div className="portfolio-next-up-head">
                            <span className="pulse-dot" aria-hidden="true" />
                            <small>NEXT RECOMMENDED STEP</small>
                        </div>
                        <b>{totalOsceEncounters === 0 ? 'Attempt Your First Timed OSCE Station' : 'Continue High-Acuity Clinical Mastery'}</b>
                        <p>
                            {totalOsceEncounters === 0
                                ? 'Build your 5-domain OSCE radar chart and receive structured faculty feedback (educational simulation only — not clinical competency certification).'
                                : `${oscePasses} of ${totalOsceEncounters} OSCE stations passed · ${completedPracticeCount} practice encounters logged.`}
                        </p>
                        <button
                            type="button"
                            className="secondary small-btn"
                            onClick={totalOsceEncounters === 0 ? onOpenOsceStations : onStartPractice}
                        >
                            {totalOsceEncounters === 0 ? 'Open OSCE Stations →' : 'Launch Next Case →'}
                        </button>
                    </div>
                </div>
            </section>

            <div className="portfolio-analytics-grid">
                <section className="panel portfolio-card">
                    <div className="panel-heading compact">
                        <div>
                            <small>5-DOMAIN COMPETENCY PROFILE</small>
                            <h2>Clinical Mastery Breakdown</h2>
                        </div>
                        <span className="chart-count-pill">
                            {totalOsceEncounters > 0 ? `${totalOsceEncounters} OSCE${totalOsceEncounters === 1 ? '' : 's'}` : 'OSCE Blueprint'}
                        </span>
                    </div>

                    <CompetencyRadarChart domains={radarProfile} />

                    <div className="portfolio-domain-list">
                        {radarProfile.map((r) => {
                            const pct = Number(r.score_percentage || 0);
                            const barClass = pct >= 75 ? 'bar-pass' : (pct >= 60 ? 'bar-warn' : 'bar-fail');
                            const statusText = totalOsceEncounters === 0
                                ? 'NOT YET ASSESSED'
                                : String(r.status || 'needs_practice').replace(/_/g, ' ').toUpperCase();
                            return (
                                <div key={r.domain_id} className="portfolio-domain-row">
                                    <div className="portfolio-domain-meta">
                                        <b>{r.title}</b>
                                        <span className="portfolio-domain-right">
                                            <span className={r.status === 'proficient' ? 'good-tag' : totalOsceEncounters === 0 ? 'case-status' : 'warn-tag'}>
                                                {statusText}
                                            </span>
                                            <strong>{pct}%</strong>
                                        </span>
                                    </div>
                                    <div className="domain-bar-bg">
                                        <div className={`domain-bar-fill ${barClass}`} style={{ width: `${Math.min(100, pct)}%` }} />
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                </section>

                <div className="portfolio-side-stack">
                    <section className="panel portfolio-card">
                        <div className="panel-heading compact">
                            <div>
                                <small>GUIDED IMPROVEMENT</small>
                                <h2>{totalOsceEncounters > 0 ? 'Targeted Remediation Focus' : 'OSCE Readiness Roadmap'}</h2>
                            </div>
                            <span className="chart-count-pill">
                                {totalOsceEncounters > 0
                                    ? `${remediationTopics.length} priority`
                                    : '5 domains'}
                            </span>
                        </div>

                        {totalOsceEncounters > 0 ? (
                            remediationTopics.length > 0 ? (
                                <div className="portfolio-remediation-list">
                                    {remediationTopics.map((topic, idx) => (
                                        <article key={topic.domain_id || idx} className="portfolio-remediation-item">
                                            <div className="portfolio-remediation-head">
                                                <b>🎯 {topic.title}</b>
                                            </div>
                                            <p>{topic.recommendation}</p>
                                        </article>
                                    ))}
                                    <button type="button" className="primary full" onClick={onStartPractice}>
                                        Launch Targeted Practice →
                                    </button>
                                </div>
                            ) : (
                                <div className="portfolio-success-box">
                                    <b>✓ Proficiency Benchmark Met</b>
                                    <p>All 5 evaluated OSCE domains are currently above the 70% remediation threshold. Maintain readiness across high-acuity respiratory and trauma scenarios.</p>
                                </div>
                            )
                        ) : (
                            <div className="portfolio-roadmap-box">
                                <p>
                                    Complete a timed 8-minute OSCE station to populate your 5-domain competency radar and unlock personalized faculty-aligned remediation coaching.
                                </p>
                                <div className="portfolio-roadmap-actions">
                                    <button type="button" className="primary small-btn" onClick={onOpenOsceStations}>
                                        Browse OSCE Stations →
                                    </button>
                                    <button type="button" className="secondary small-btn" onClick={onStartPractice}>
                                        Practise a Case First
                                    </button>
                                </div>
                            </div>
                        )}
                    </section>

                    <section className="panel portfolio-card">
                        <div className="panel-heading compact">
                            <div>
                                <small>PRACTICE RUBRIC TELEMETRY</small>
                                <h2>Formative Practice Domains</h2>
                            </div>
                            <span className="chart-count-pill">{practiceDomains.length} tracked</span>
                        </div>

                        {practiceDomains.length > 0 ? (
                            <div className="portfolio-domain-list">
                                {practiceDomains.map((d) => {
                                    const pct = Number(d.mastery_percent || 0);
                                    const barClass = pct >= 75 ? 'bar-pass' : (pct >= 50 ? 'bar-warn' : 'bar-fail');
                                    return (
                                        <div key={d.domain} className="portfolio-domain-row">
                                            <div className="portfolio-domain-meta">
                                                <b>{d.domain}</b>
                                                <span className="portfolio-domain-right">
                                                    <small>{d.observed}/{d.total} observed</small>
                                                    <strong>{pct}%</strong>
                                                </span>
                                            </div>
                                            <div className="domain-bar-bg">
                                                <div className={`domain-bar-fill ${barClass}`} style={{ width: `${Math.min(100, pct)}%` }} />
                                            </div>
                                        </div>
                                    );
                                })}
                            </div>
                        ) : (
                            <div className="empty-state">
                                Finish any practice encounter (Page 5 → Complete Encounter) to track observed evidence across all 8 formative clinical reasoning domains.
                            </div>
                        )}
                    </section>
                </div>
            </div>

            <section className="panel portfolio-history-panel">
                <div className="portfolio-history-head">
                    <div>
                        <small className="student-dash-kicker">LONGITUDINAL ENCOUNTER LOG</small>
                        <h2>Clinical Activity &amp; Evaluations</h2>
                    </div>

                    <div className="portfolio-history-controls">
                        <div
                            className="portfolio-filter-tabs liquid-pill-track"
                            role="tablist"
                            aria-label="Filter clinical history"
                            ref={historyPill.containerRef}
                        >
                            <span className="liquid-pill-indicator liquid-pill-indicator--solid" ref={historyPill.pillRef} aria-hidden="true" />
                            {[
                                ['all', `All (${osceEvaluations.length + practiceEncounters.length})`],
                                ['osce', `OSCE (${osceEvaluations.length})`],
                                ['practice', `Practice & Exams (${practiceEncounters.length})`],
                            ].map(([id, label]) => (
                                <button
                                    key={id}
                                    ref={historyPill.registerItem(id)}
                                    type="button"
                                    role="tab"
                                    aria-selected={historyTab === id}
                                    className={`portfolio-filter-btn liquid-pill-item ${historyTab === id ? 'active' : ''}`}
                                    onClick={() => setHistoryTab(id)}
                                >
                                    {label}
                                </button>
                            ))}
                        </div>

                        <div className="portfolio-search-row">
                            <input
                                type="search"
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                                placeholder="Search case, station, or #session…"
                                aria-label="Search clinical encounters"
                                className="portfolio-search-input"
                            />
                            {showPracticeTable && (
                                <select
                                    value={statusFilter}
                                    onChange={(e) => setStatusFilter(e.target.value)}
                                    aria-label="Filter encounter status"
                                    className="portfolio-status-select"
                                >
                                    <option value="all">All statuses</option>
                                    <option value="completed">Completed</option>
                                    <option value="active">In progress</option>
                                </select>
                            )}
                        </div>
                    </div>
                </div>

                {showOsceTable && (
                    <div className="portfolio-table-block">
                        <div className="portfolio-table-subhead">
                            <b>My OSCE Evaluations</b>
                            <span className="chart-count-pill">{filteredOsce.length}</span>
                        </div>
                        {filteredOsce.length > 0 ? (
                            <div className="table-wrap">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Station</th>
                                            <th>Date</th>
                                            <th>Score</th>
                                            <th>Result</th>
                                            <th>Faculty Sign-off</th>
                                            <th>Actions</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {filteredOsce.map((ev) => (
                                            <tr key={ev.evaluation_id}>
                                                <td><b>{ev.station_title || ev.station_id}</b></td>
                                                <td>{formatDateStamp(ev.created_at)}</td>
                                                <td><b>{ev.percentage}%</b></td>
                                                <td>
                                                    <span className={ev.pass_status === 'pass' ? 'good-tag' : 'warn-tag'}>
                                                        {String(ev.pass_status || '').toUpperCase()}
                                                    </span>
                                                </td>
                                                <td>
                                                    {ev.is_certified
                                                        ? <span className="good-tag">✓ Certified ({ev.faculty_reviewer_name})</span>
                                                        : <span className="case-status">Pending Review</span>}
                                                </td>
                                                <td>
                                                    <button type="button" className="text-action" onClick={() => onOpenSessionReplay(ev.session_id)}>
                                                        Replay ⎘
                                                    </button>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <div className="empty-state">
                                {queryLower ? 'No OSCE evaluations match your search.' : 'No OSCE evaluations recorded yet. Complete an OSCE station to see graded rubric results here.'}
                            </div>
                        )}
                    </div>
                )}

                {showPracticeTable && (
                    <div className="portfolio-table-block">
                        <div className="portfolio-table-subhead">
                            <b>Practice &amp; Examination History</b>
                            <span className="chart-count-pill">{filteredPractice.length}</span>
                        </div>
                        {filteredPractice.length > 0 ? (
                            <div className="table-wrap">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Session</th>
                                            <th>Clinical Scenario</th>
                                            <th>Mode</th>
                                            <th>Status</th>
                                            <th>Date</th>
                                            <th>Score</th>
                                            <th>Action</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {filteredPractice.map((s) => (
                                            <tr key={s.sessionId}>
                                                <td><b>#{s.sessionId}</b></td>
                                                <td>{s.title}</td>
                                                <td>
                                                    <span className={s.mode === 'exam' ? 'warn-tag' : 'case-status'}>
                                                        {String(s.mode).toUpperCase()}
                                                    </span>
                                                </td>
                                                <td>
                                                    <span className={s.status === 'completed' ? 'good-tag' : 'case-status'}>
                                                        {s.status === 'completed' ? 'COMPLETED' : 'ACTIVE'}
                                                    </span>
                                                </td>
                                                <td>{formatDateStamp(s.createdAt)}</td>
                                                <td>
                                                    <b>
                                                        {s.mode === 'exam'
                                                            ? 'Educator review'
                                                            : (s.score !== null && s.score !== undefined ? `${s.score}%` : '—')}
                                                    </b>
                                                </td>
                                                <td>
                                                    <button type="button" className="text-action" onClick={() => onOpenSessionReplay(s.sessionId)}>
                                                        Replay ⎘
                                                    </button>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <div className="empty-state">
                                {queryLower || statusFilter !== 'all'
                                    ? 'No practice encounters match your filter.'
                                    : 'No practice encounters recorded yet. Launch a clinical scenario to start building your portfolio.'}
                            </div>
                        )}
                    </div>
                )}
            </section>
        </div>
    );
}
