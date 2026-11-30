import React, { Suspense, lazy, useMemo, useState } from 'react';
import { apiRequest } from '../utils/api';
import { AlertBanner, EmptyState, LoadingSkeleton, PageHeader, StatusBadge } from '../components/ui/WorkspacePrimitives';

const CaseFactoryWorkspace = lazy(() => import('../components/CaseFactoryWorkspace'));

export default function EducatorConsoleView({
    account,
    educatorTab,
    setEducatorTab,
    educatorAnalytics,
    educatorOsceEvaluations,
    setCertifyModalEvaluation,
    setCertifyReviewer,
    setCertifyNotes,
    setCertifyIsApproved,
    setCertifyScores,
    openSessionReplay,
    examTitle,
    setExamTitle,
    selectedCaseForExam,
    setSelectedCaseForExam,
    cases,
    examDuration,
    setExamDuration,
    passMark,
    setPassMark,
    createExam,
    createdExam,
    examList,
    closeExam,
    caseLibraryData,
    draftTopic,
    setDraftTopic,
    draftSpecialty,
    setDraftSpecialty,
    draftLevel,
    setDraftLevel,
    draftObjectives,
    setDraftObjectives,
    sourceRefs,
    setSourceRefs,
    sourceNotes,
    setSourceNotes,
    generateCaseDraft,
    draftBusy,
    generatedCase,
    caseReviewer,
    setCaseReviewer,
    reviewNotes,
    setReviewNotes,
    publishGeneratedCase,
    publishedCase,
    sessions,
    onError,
}) {
    const [inspectedPortfolio, setInspectedPortfolio] = useState(null);
    const [portfolioBusy, setPortfolioBusy] = useState(false);
    const [evalFilter, setEvalFilter] = useState('all'); // all | pending | certified | critical
    const [caseQuery, setCaseQuery] = useState('');
    const [sessionQuery, setSessionQuery] = useState('');

    const reviewerName = account?.display_name || caseReviewer || '';

    const filteredEvaluations = useMemo(() => {
        return (educatorOsceEvaluations || []).filter((ev) => {
            if (evalFilter === 'pending') return !ev.is_certified;
            if (evalFilter === 'certified') return Boolean(ev.is_certified);
            if (evalFilter === 'critical') return Boolean(ev.critical_fail);
            return true;
        });
    }, [educatorOsceEvaluations, evalFilter]);

    const filteredLibraryCases = useMemo(() => {
        const q = caseQuery.trim().toLowerCase();
        const items = caseLibraryData?.cases || [];
        if (!q) return items;
        return items.filter((c) =>
            String(c.id || '').toLowerCase().includes(q)
            || String(c.title || '').toLowerCase().includes(q)
            || String(c.specialty || '').toLowerCase().includes(q)
        );
    }, [caseLibraryData, caseQuery]);

    const filteredSessions = useMemo(() => {
        const q = sessionQuery.trim().toLowerCase();
        if (!q) return sessions || [];
        return (sessions || []).filter((s) =>
            String(s.learner || '').toLowerCase().includes(q)
            || String(s.case_id || '').toLowerCase().includes(q)
            || String(s.mode || '').toLowerCase().includes(q)
        );
    }, [sessions, sessionQuery]);

    const inspectStudentPortfolio = async (learnerName, userId = null) => {
        if (!learnerName && !userId) return;
        setPortfolioBusy(true);
        try {
            const params = new URLSearchParams();
            if (userId) params.set('user_id', userId);
            if (learnerName) params.set('learner', learnerName);
            const data = await apiRequest(`/student/portfolio?${params.toString()}`);
            setInspectedPortfolio(data);
        } catch (e) {
            onError?.(e.message);
        } finally {
            setPortfolioBusy(false);
        }
    };

    const tabs = [
        ['analytics', '📊 Cohort Analytics'],
        ['evaluations', '⏱ OSCE Evaluations'],
        ['exams', '▣ Exam Codes'],
        ['cases', '📚 Case Library'],
        ['case_factory', '🏭 Case Factory 2.0'],
        ['authoring', '✍️ Case Authoring'],
        ['sessions', '📋 Session Audits'],
    ];

    return (
        <div className="educator-page">
            <PageHeader
                eyebrow="FACULTY WORKSPACE & CLINICAL SUPERVISION"
                title="Clinical Educator Console"
                description="Oversee cohort OSCE competency mastery, audit institutional sessions, certify assessments, and author curriculum cases."
                actions={(
                    <StatusBadge variant="info">
                        Institution Scope: {account?.institution_name || account?.institution_id || 'Authorized Tenant'}
                    </StatusBadge>
                )}
            />

            <div className="sub-nav-tabs">
                {tabs.map(([t, label]) => (
                    <button
                        key={t}
                        className={`sub-tab-btn ${educatorTab === t ? 'active' : ''}`}
                        onClick={() => setEducatorTab(t)}
                    >
                        {label}
                    </button>
                ))}
            </div>

            {/* TAB 1: COHORT ANALYTICS & STUDENT PORTFOLIO INSPECTOR */}
            {educatorTab === 'analytics' && (
                <>
                    {educatorAnalytics ? (
                        <>
                            <div className="analytics-metric-grid">
                                <div className="metric-card">
                                    <small style={{ color: 'var(--color-text-subtle)', fontWeight: 600 }}>Total Students Assessed</small>
                                    <div className="metric-value">{educatorAnalytics.total_learners}</div>
                                </div>
                                <div className="metric-card">
                                    <small style={{ color: 'var(--color-text-subtle)', fontWeight: 600 }}>Total OSCE Evaluations</small>
                                    <div className="metric-value">{educatorAnalytics.total_evaluations}</div>
                                </div>
                                <div className="metric-card">
                                    <small style={{ color: 'var(--color-text-subtle)', fontWeight: 600 }}>Cohort Pass Rate</small>
                                    <div className="metric-value" style={{ color: educatorAnalytics.pass_rate_percentage >= 70 ? '#059669' : '#dc2626' }}>
                                        {educatorAnalytics.pass_rate_percentage}%
                                    </div>
                                </div>
                                <div className="metric-card">
                                    <small style={{ color: 'var(--color-text-subtle)', fontWeight: 600 }}>Critical Safety Violations</small>
                                    <div className="metric-value" style={{ color: educatorAnalytics.critical_fails_count > 0 ? '#dc2626' : '#059669' }}>
                                        {educatorAnalytics.critical_fails_count}
                                    </div>
                                </div>
                            </div>

                            {educatorAnalytics.top_critical_errors?.length > 0 && (
                                <div className="alert critical-alert" style={{ marginBottom: '16px' }}>
                                    <b>🚨 TOP COHORT CRITICAL SAFETY ERRORS</b>
                                    <ul style={{ margin: '6px 0 0', paddingLeft: '20px' }}>
                                        {educatorAnalytics.top_critical_errors.map((errItem, idx) => (
                                            <li key={idx}>
                                                <b>{errItem.occurrences}x:</b> {errItem.reason}
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}

                            <section className="panel" style={{ marginBottom: '16px' }}>
                                <div className="panel-heading">
                                    <div><small>5-DOMAIN COMPETENCY MASTERY</small><h2>Cohort Competency Performance</h2></div>
                                </div>
                                <div className="table-wrap">
                                    <table>
                                        <thead>
                                            <tr>
                                                <th>Competency Domain</th>
                                                <th>Max Points</th>
                                                <th>Cohort Mean (%)</th>
                                                <th>Mastery Rate (≥70%)</th>
                                                <th>Status</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {(educatorAnalytics.domain_competencies || []).map(dc => (
                                                <tr key={dc.domain_id}>
                                                    <td><b>{dc.title}</b></td>
                                                    <td>{dc.max_score} pts</td>
                                                    <td><b>{dc.average_percentage}%</b></td>
                                                    <td>{dc.mastery_rate_percentage}% of attempts</td>
                                                    <td>
                                                        <span className={dc.status === 'proficient' ? 'good-tag' : (dc.status === 'developing' ? 'warn-tag' : 'case-status')}>
                                                            {dc.status.toUpperCase()}
                                                        </span>
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            </section>

                            <div className="educator-grid">
                                <section className="panel">
                                    <div className="panel-heading">
                                        <div><small>CROSS-SPECIALTY BREAKDOWN</small><h2>Departmental Station Performance</h2></div>
                                    </div>
                                    <div className="table-wrap">
                                        <table>
                                            <thead>
                                                <tr>
                                                    <th>Specialty</th>
                                                    <th>Attempts</th>
                                                    <th>Pass Rate</th>
                                                    <th>Average Score</th>
                                                </tr>
                                            </thead>
                                            <tbody>
                                                {(educatorAnalytics.specialty_breakdown || []).map((sp, idx) => (
                                                    <tr key={idx}>
                                                        <td><b>{sp.specialty}</b></td>
                                                        <td>{sp.evaluations_count}</td>
                                                        <td><b>{sp.pass_rate_percentage}%</b></td>
                                                        <td>{sp.average_score}%</td>
                                                    </tr>
                                                ))}
                                            </tbody>
                                        </table>
                                    </div>
                                </section>

                                <section className="panel">
                                    <div className="panel-heading">
                                        <div><small>STUDENT RISK ROSTER</small><h2>Learner Progress & Portfolio Inspector</h2></div>
                                    </div>
                                    <div className="table-wrap">
                                        <table>
                                            <thead>
                                                <tr>
                                                    <th>Learner</th>
                                                    <th>Stations</th>
                                                    <th>Avg Score</th>
                                                    <th>Critical Fails</th>
                                                    <th>Status</th>
                                                    <th>Portfolio</th>
                                                </tr>
                                            </thead>
                                            <tbody>
                                                {(educatorAnalytics.student_roster || []).map((st, idx) => (
                                                    <tr key={idx}>
                                                        <td><b>{st.learner_name}</b></td>
                                                        <td>{st.passes} / {st.total_attempts}</td>
                                                        <td><b>{st.average_score}%</b></td>
                                                        <td style={{ color: st.critical_fails > 0 ? '#dc2626' : 'inherit', fontWeight: st.critical_fails > 0 ? 700 : 400 }}>
                                                            {st.critical_fails}
                                                        </td>
                                                        <td>
                                                            <span className={st.status === 'proficient' ? 'good-tag' : (st.status === 'at_risk' ? 'warn-tag' : 'case-status')}>
                                                                {st.status.toUpperCase()}
                                                            </span>
                                                        </td>
                                                        <td>
                                                            <button
                                                                type="button"
                                                                className="text-action"
                                                                disabled={portfolioBusy}
                                                                onClick={() => inspectStudentPortfolio(st.learner_name, st.owner_user_id || st.user_id || null)}
                                                            >
                                                                Inspect →
                                                            </button>
                                                        </td>
                                                    </tr>
                                                ))}
                                            </tbody>
                                        </table>
                                    </div>
                                </section>
                            </div>

                            {inspectedPortfolio && (
                                <section className="panel" style={{ marginTop: '16px', borderColor: '#6366f1' }}>
                                    <div className="panel-heading">
                                        <div>
                                            <small>INSTITUTIONAL STUDENT PORTFOLIO INSPECTOR</small>
                                            <h2>{inspectedPortfolio.learner_name} · Competency Summary</h2>
                                        </div>
                                        <button type="button" className="secondary small-btn" onClick={() => setInspectedPortfolio(null)}>Close ✕</button>
                                    </div>
                                    <div className="analytics-metric-grid" style={{ marginBottom: '12px' }}>
                                        <div className="metric-card">
                                            <small>OSCE Encounters</small>
                                            <div className="metric-value">{inspectedPortfolio.total_osce_encounters}</div>
                                        </div>
                                        <div className="metric-card">
                                            <small>Passes</small>
                                            <div className="metric-value">{inspectedPortfolio.passes}</div>
                                        </div>
                                        <div className="metric-card">
                                            <small>Pass Rate</small>
                                            <div className="metric-value">{inspectedPortfolio.pass_rate_percentage}%</div>
                                        </div>
                                        <div className="metric-card">
                                            <small>Average Score</small>
                                            <div className="metric-value">{inspectedPortfolio.average_score_percentage}%</div>
                                        </div>
                                    </div>
                                    {(inspectedPortfolio.radar_profile || []).length > 0 && (
                                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '10px', marginBottom: '12px' }}>
                                            {inspectedPortfolio.radar_profile.map(r => (
                                                <div key={r.domain_id} style={{ padding: '10px', background: '#f8fafc', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                                                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', marginBottom: '4px' }}>
                                                        <b>{r.title}</b>
                                                        <span>{r.score_percentage}%</span>
                                                    </div>
                                                    <div className="domain-bar-bg">
                                                        <div
                                                            className={`domain-bar-fill ${r.score_percentage >= 75 ? 'bar-pass' : r.score_percentage >= 60 ? 'bar-warn' : 'bar-fail'}`}
                                                            style={{ width: `${Math.min(100, r.score_percentage)}%` }}
                                                        />
                                                    </div>
                                                </div>
                                            ))}
                                        </div>
                                    )}
                                    {(inspectedPortfolio.remediation_topics || []).length > 0 && (
                                        <div className="alert" style={{ background: '#fffbeb', border: '1px solid #f59e0b', color: '#92400e' }}>
                                            <b>Targeted Remediation Flags:</b>
                                            <ul style={{ margin: '4px 0 0', paddingLeft: '18px' }}>
                                                {inspectedPortfolio.remediation_topics.map((t, i) => (
                                                    <li key={i}><b>{t.title}:</b> {t.recommendation}</li>
                                                ))}
                                            </ul>
                                        </div>
                                    )}
                                </section>
                            )}
                        </>
                    ) : (
                        <div className="empty-state">Loading cohort competency analytics…</div>
                    )}
                </>
            )}

            {/* TAB 2: OSCE EVALUATIONS & FACULTY CERTIFICATION */}
            {educatorTab === 'evaluations' && (
                <section className="panel">
                    <div className="panel-heading">
                        <div><small>OSCE SUBMISSIONS</small><h2>Student Station Evaluations</h2></div>
                        <span className="count-chip">{filteredEvaluations.length} / {educatorOsceEvaluations.length} records</span>
                    </div>
                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '12px' }}>
                        {[
                            ['all', 'All Records'],
                            ['pending', 'Pending Review'],
                            ['certified', 'Certified'],
                            ['critical', 'Critical Safety Flag'],
                        ].map(([k, lbl]) => (
                            <button
                                key={k}
                                type="button"
                                className={evalFilter === k ? 'primary small-btn' : 'secondary small-btn'}
                                onClick={() => setEvalFilter(k)}
                            >
                                {lbl}
                            </button>
                        ))}
                    </div>
                    {filteredEvaluations.length ? (
                        <div className="table-wrap">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Candidate</th>
                                        <th>Station</th>
                                        <th>Date</th>
                                        <th>Final Score</th>
                                        <th>Status</th>
                                        <th>Critical Fail</th>
                                        <th>Faculty Certification</th>
                                        <th>Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {filteredEvaluations.map(ev => (
                                        <tr key={ev.evaluation_id}>
                                            <td><b>{ev.learner_name}</b></td>
                                            <td>{ev.station_title || ev.station_id}</td>
                                            <td>{ev.created_at?.slice(0, 16)}</td>
                                            <td><b>{ev.percentage}%</b></td>
                                            <td>
                                                <span className={ev.pass_status === 'pass' ? 'good-tag' : 'warn-tag'}>
                                                    {ev.pass_status.toUpperCase()}
                                                </span>
                                            </td>
                                            <td>
                                                {ev.critical_fail ? (
                                                    <span className="warn-tag" title={(ev.critical_reasons || []).join('; ')}>⚠️ CRITICAL FAIL</span>
                                                ) : (
                                                    <span className="good-tag">None</span>
                                                )}
                                            </td>
                                            <td>
                                                {ev.is_certified ? (
                                                    <span className="good-tag">✓ Certified ({ev.faculty_reviewer_name})</span>
                                                ) : (
                                                    <span className="case-status">Pending Review</span>
                                                )}
                                            </td>
                                            <td style={{ display: 'flex', gap: '8px' }}>
                                                <button
                                                    type="button"
                                                    className="text-action"
                                                    onClick={() => {
                                                        setCertifyModalEvaluation(ev);
                                                        setCertifyReviewer(account?.display_name || '');
                                                        setCertifyNotes(ev.faculty_notes || '');
                                                        setCertifyIsApproved(true);
                                                        const initScores = {};
                                                        (ev.domain_scores || []).forEach(d => { initScores[d.domain_id] = d.score; });
                                                        setCertifyScores(initScores);
                                                    }}
                                                >
                                                    Review & Certify ✍️
                                                </button>
                                                <button type="button" className="text-action" onClick={() => openSessionReplay(ev.session_id)}>
                                                    Replay ⎘
                                                </button>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    ) : (
                        <div className="empty-state">No OSCE evaluations recorded yet for your institution.</div>
                    )}
                </section>
            )}

            {/* TAB 3: EXAM CODES */}
            {educatorTab === 'exams' && (
                <div className="educator-grid">
                    <section className="panel create-exam">
                        <div className="panel-heading"><div><small>EXAM BUILDER</small><h2>Create an examination</h2></div><span className="exam-symbol small-symbol">▣</span></div>
                        <label className="field-label">Examination title</label><input value={examTitle} onChange={e => setExamTitle(e.target.value)} />
                        <label className="field-label">Hidden case</label><select value={selectedCaseForExam} onChange={e => setSelectedCaseForExam(e.target.value)}>{cases.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}</select>
                        <div className="two-fields"><div><label className="field-label">Duration (minutes)</label><input type="number" min="5" max="180" value={examDuration} onChange={e => setExamDuration(e.target.value)} /></div><div><label className="field-label">Pass mark (%)</label><input type="number" min="1" max="100" value={passMark} onChange={e => setPassMark(e.target.value)} /></div></div>
                        <button type="button" className="primary full" onClick={createExam}>Create exam and generate code →</button>
                        {createdExam && <div className="created-code"><small>SHARE THIS CODE WITH STUDENTS</small><strong>{createdExam.code}</strong><p>{createdExam.title} · {createdExam.duration} minutes · case hidden from student</p><button type="button" className="secondary" onClick={() => navigator.clipboard?.writeText(createdExam.code)}>Copy code</button></div>}
                    </section>
                    <section className="panel">
                        <div className="panel-heading"><div><small>ACTIVE EXAMINATIONS</small><h2>Created examinations</h2></div><span className="count-chip">{examList.length}</span></div>
                        {examList.length ? <div className="table-wrap"><table><thead><tr><th>Title</th><th>Code</th><th>Case</th><th>Duration</th><th>Status</th><th>Action</th></tr></thead><tbody>{examList.map(e => <tr key={e.id}><td>{e.title}</td><td><b>{e.code}</b></td><td>{cases.find(c => c.id === e.case_id)?.title || e.case_id}</td><td>{e.duration} min</td><td>{e.status}</td><td>{e.status === 'open' && <button type="button" className="text-action" onClick={() => closeExam(e.id)}>Close exam</button>}</td></tr>)}</tbody></table></div> : <div className="empty-state">No exams created yet.</div>}
                    </section>
                </div>
            )}

            {/* TAB 4: CASE LIBRARY */}
            {educatorTab === 'cases' && (
                <section className="panel" style={{ marginBottom: '16px' }}>
                    {caseLibraryData ? (
                        <>
                            <div className="panel-heading">
                                <div><small>CURRICULUM & CLINICAL GOVERNANCE</small><h2>Structured educator case library ({caseLibraryData.total_cases} cases across {caseLibraryData.specialties_covered?.length || 6} specialties)</h2></div>
                                <span className="count-chip">{filteredLibraryCases.length} / {caseLibraryData.total_cases} shown</span>
                            </div>
                            <div style={{ marginBottom: '12px' }}>
                                <input
                                    aria-label="Filter educator case library"
                                    value={caseQuery}
                                    onChange={(e) => setCaseQuery(e.target.value)}
                                    placeholder="Filter by case ID, title, or specialty…"
                                />
                            </div>
                            <div className="table-wrap">
                                <table>
                                    <thead><tr><th>Case ID</th><th>Title & Specialty</th><th>Patient</th><th>Hidden Diagnosis</th><th>Tests</th><th>Sim Engine</th><th>Medical Linter</th></tr></thead>
                                    <tbody>{filteredLibraryCases.map(c => <tr key={c.id}><td><b>{c.id}</b> <small>v{c.version}</small></td><td><b>{c.title}</b><br /><small>{c.specialty}</small></td><td>{c.age} · {c.sex}</td><td>{c.diagnosis}</td><td>{c.investigations_count}</td><td><span className={c.has_physiological_scenario ? 'good-tag' : 'warn-tag'}>{c.has_physiological_scenario ? 'Active' : 'Missing'}</span></td><td><span className={c.linter_valid ? 'good-tag' : 'warn-tag'}>{c.linter_valid ? 'Verified' : 'Issues'}</span></td></tr>)}</tbody>
                                </table>
                            </div>
                        </>
                    ) : (
                        <div className="empty-state">Loading structured case library…</div>
                    )}
                </section>
            )}

            {/* TAB 4B: CASE FACTORY 2.0 WORKSPACE */}
            {educatorTab === 'case_factory' && (
                <Suspense fallback={<div className="panel" style={{ padding: '24px' }}><LoadingSkeleton rows={5} /></div>}>
                    <CaseFactoryWorkspace account={account} onError={onError} />
                </Suspense>
            )}

            {/* TAB 5: CASE AUTHORING */}
            {educatorTab === 'authoring' && (
                <section className="panel case-authoring">
                    <div className="panel-heading"><div><small>AI-ASSISTED AUTHORING</small><h2>Draft a new clinical scenario</h2></div><span className="case-status">REQUIRES CLINICAL REVIEW</span></div>
                    <p className="helper">Searches PubMed and Europe PMC for evidence leads and drafts a structured scenario. Every generated case remains a draft until reviewed and published by faculty.</p>
                    <div className="two-fields"><div><label className="field-label">Case topic</label><input value={draftTopic} onChange={e => setDraftTopic(e.target.value)} /></div><div><label className="field-label">Specialty</label><input value={draftSpecialty} onChange={e => setDraftSpecialty(e.target.value)} /></div></div>
                    <label className="field-label">Learner level</label><input value={draftLevel} onChange={e => setDraftLevel(e.target.value)} />
                    <label className="field-label">Learning objectives <small>(one per line)</small></label><textarea rows={3} value={draftObjectives} onChange={e => setDraftObjectives(e.target.value)} />
                    <label className="field-label">Source references <small>(one URL/title per line)</small></label><textarea rows={2} value={sourceRefs} onChange={e => setSourceRefs(e.target.value)} placeholder="Official guideline URL, paper DOI/title…" />
                    <label className="field-label">Relevant source notes or excerpts</label><textarea rows={4} value={sourceNotes} onChange={e => setSourceNotes(e.target.value)} placeholder="Paste relevant, permitted excerpts…" />
                    <button type="button" className="primary" disabled={draftBusy || !draftTopic.trim()} onClick={generateCaseDraft}>{draftBusy ? 'Preparing draft…' : 'Generate educator-review draft →'}</button>
                    {generatedCase && <div className="generated-draft">
                        <div className="generated-header"><b>Draft generated · {generatedCase.generation_mode || 'template'}</b><button type="button" className="secondary" onClick={() => navigator.clipboard?.writeText(JSON.stringify(generatedCase, null, 2))}>Copy JSON</button></div>
                        <div className="source-note"><b>Evidence retrieval: {generatedCase.evidence_search?.count || 0} results</b><p>{generatedCase.evidence_search?.notice || 'Check source records manually.'}</p>{(generatedCase.evidence_search?.results || []).slice(0, 5).map((r, i) => <p key={i}><a href={r.url} target="_blank" rel="noreferrer">{r.title || r.identifier}</a> · {r.source} · {r.year}</p>)}</div>
                        <div className="source-note">
                            <b>Clinical review required before publishing</b>
                            <p>Publishing records an institutional educator attestation attributed to your verified faculty account.</p>
                            <label className="field-label">Attesting Faculty Reviewer</label>
                            <input value={reviewerName} onChange={e => setCaseReviewer(e.target.value)} readOnly={Boolean(account?.display_name)} />
                            <label className="field-label">Review note</label><textarea rows={2} value={reviewNotes} onChange={e => setReviewNotes(e.target.value)} />
                            <button type="button" className="primary" onClick={publishGeneratedCase} disabled={!reviewerName.trim() || !reviewNotes.trim()}>Publish after completing clinical review →</button>
                            {publishedCase && <p><b>Published:</b> {publishedCase.case_id} · {publishedCase.version}. Available immediately for institutional learners.</p>}
                        </div>
                    </div>}
                </section>
            )}

            {/* TAB 6: SESSION AUDITS */}
            {educatorTab === 'sessions' && (
                <section className="panel">
                    <div className="panel-heading"><div><small>INSTITUTIONAL SESSION AUDIT</small><h2>Student clinical sessions</h2></div><span className="count-chip">{filteredSessions.length} / {sessions.length}</span></div>
                    <div style={{ marginBottom: '12px' }}>
                        <input
                            aria-label="Filter student clinical sessions"
                            value={sessionQuery}
                            onChange={(e) => setSessionQuery(e.target.value)}
                            placeholder="Filter by learner name, case ID, or mode (practice / exam)…"
                        />
                    </div>
                    {filteredSessions.length ? <div className="table-wrap"><table><thead><tr><th>Session</th><th>Learner</th><th>Mode</th><th>Case</th><th>Status</th><th>Score</th><th>Replay</th><th>Decision log</th></tr></thead><tbody>{filteredSessions.map(s => <tr key={s.id}><td>#{s.id}</td><td>{s.learner}</td><td>{s.mode}</td><td>{cases.find(c => c.id === s.case_id)?.title || s.case_id}</td><td>{s.status}</td><td>{s.report?.score ?? '—'}</td><td><button type="button" className="text-action" onClick={() => openSessionReplay(s.id)}>Replay ⎘</button></td><td><details><summary>View</summary><pre className="audit-pre">{JSON.stringify(s.events || [], null, 2)}</pre></details></td></tr>)}</tbody></table></div> : <EmptyState title="No matching clinical sessions" description="Sessions completed within your institution will appear here for faculty audit." />}
                </section>
            )}
        </div>
    );
}
