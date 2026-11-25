import React, { useEffect, useState, useCallback } from 'react';
import { apiRequest } from '../utils/api';

/**
 * Faculty-Facing Case Factory 2.0 Workspace (Objective 8).
 *
 * Supports:
 *  - Versioned archetype selection & custom ClinicalCaseBlueprint authoring
 *  - Clinical variant configuration (age group, sex, pregnancy, Fitzpatrick profile, comorbidities,
 *    severity, presentation, complications, response/progression, resource setting, explicit seed)
 *  - Single & Batch Draft candidate generation (NEVER auto-publishes)
 *  - 17-dimension Medical Linter v2.0.0 validation reports & failed-case review queue
 *  - Cryptographic generation replay verification
 *  - Side-by-side case comparison & duplicate / near-duplicate detection
 *  - Source provenance management, reviewer assignment, family-envelope & individual approvals, publication
 *  - Truthful case coverage analytics separating candidates, validated, family-approved, reviewed, published
 */
export default function CaseFactoryWorkspace({ account, onError }) {
    const [subTab, setSubTab] = useState('generate'); // generate | batch | queue | compare | families | blueprint | analytics
    const [catalog, setCatalog] = useState(null);
    const [managedCases, setManagedCases] = useState([]);
    const [operations, setOperations] = useState([]);
    const [analytics, setAnalytics] = useState(null);
    const [duplicates, setDuplicates] = useState(null);
    const [busy, setBusy] = useState(false);
    const [statusBanner, setStatusBanner] = useState('');

    // Single Variant Configuration State
    const [archetypeId, setArchetypeId] = useState('sepsis');
    const [phenotype, setPhenotype] = useState('black-male');
    const [ageGroup, setAgeGroup] = useState('');
    const [ageVal, setAgeVal] = useState('');
    const [pregnancyStatus, setPregnancyStatus] = useState('not_pregnant');
    const [gestationalWeeks, setGestationalWeeks] = useState('');
    const [selectedComorbs, setSelectedComorbs] = useState([]);
    const [allergy, setAllergy] = useState('none');
    const [severity, setSeverity] = useState('severe');
    const [presentation, setPresentation] = useState('classic');
    const [selectedComps, setSelectedComps] = useState([]);
    const [treatmentResponse, setTreatmentResponse] = useState('standard_responder');
    const [progressionProfile, setProgressionProfile] = useState('gradual_deterioration');
    const [resourceSetting, setResourceSetting] = useState('emergency_department');
    const [learnerLevel, setLearnerLevel] = useState('Clinical-year student');
    const [explicitSeed, setExplicitSeed] = useState('');
    const [lastGenerated, setLastGenerated] = useState(null);
    const [replayResult, setReplayResult] = useState(null);

    // Batch Generation State
    const [batchArchetypes, setBatchArchetypes] = useState(['sepsis', 'acute_coronary_syndrome', 'acute_stroke']);
    const [batchCount, setBatchCount] = useState(8);
    const [batchSeed, setBatchSeed] = useState('');
    const [batchResult, setBatchResult] = useState(null);

    // Governance / Review / Source State
    const [selectedManagedCase, setSelectedManagedCase] = useState(null);
    const [reviewerUid, setReviewerUid] = useState('');
    const [reviewerName, setReviewerName] = useState('');
    const [reviewQual, setReviewQual] = useState('MD / Specialist Educator');
    const [reviewNote, setReviewNote] = useState('');
    const [sourcesText, setSourcesText] = useState('');
    const [showFailedOnly, setShowFailedOnly] = useState(false);

    // Comparison State
    const [leftCaseId, setLeftCaseId] = useState('');
    const [rightCaseId, setRightCaseId] = useState('');
    const [compareResult, setCompareResult] = useState(null);

    // Family Approval Envelope State
    const [famArchetypeId, setFamArchetypeId] = useState('sepsis');
    const [famQual, setFamQual] = useState('FRCP / Clinical Governance Lead');
    const [famNotes, setFamNotes] = useState('Approved institutional teaching envelope for verified archetype.');
    const [famExpiry, setFamExpiry] = useState('2027-12-31');

    // Custom Blueprint Authoring State
    const [bpArchetypeId, setBpArchetypeId] = useState('acute_meningitis');
    const [bpTitle, setBpTitle] = useState('Acute Bacterial Meningitis in Young Adult');
    const [bpSpecialty, setBpSpecialty] = useState('Infectious Diseases / Emergency Medicine');
    const [bpPatho, setBpPatho] = useState('Acute purulent leptomeningeal inflammation causing raised intracranial pressure and septic shock.');
    const [bpGuidelines, setBpGuidelines] = useState('WHO Meningitis Guidelines\nNICE NG240 Bacterial Meningitis');
    const [bpObjectives, setBpObjectives] = useState('Recognize meningeal red flags\nAdminister immediate empiric IV ceftriaxone and dexamethasone');

    const loadAll = useCallback(async () => {
        try {
            const [cat, managed, ops, an] = await Promise.all([
                apiRequest('/case-factory/catalog'),
                apiRequest('/educator/lifecycle/cases').catch(() => ({ cases: [] })),
                apiRequest('/case-factory/operations?limit=100').catch(() => ({ operations: [] })),
                apiRequest('/case-factory/analytics').catch(() => null),
            ]);
            setCatalog(cat);
            setManagedCases(managed.cases || []);
            setOperations(ops.operations || []);
            setAnalytics(an);
            if ((managed.cases || []).length >= 2 && !leftCaseId) {
                setLeftCaseId(managed.cases[0].case_id);
                setRightCaseId(managed.cases[1].case_id);
            }
        } catch (e) {
            onError?.(e.message);
        }
    }, [leftCaseId, onError]);

    useEffect(() => {
        loadAll();
    }, [loadAll]);

    const toggleListItem = (list, setList, value) => {
        setList(list.includes(value) ? list.filter(x => x !== value) : [...list, value]);
    };

    const handleGenerateSingle = async () => {
        setBusy(true);
        setStatusBanner('');
        setReplayResult(null);
        try {
            const payload = {
                archetype_id: archetypeId,
                phenotype,
                age: ageVal ? Number(ageVal) : null,
                age_group: ageGroup || null,
                pregnancy_status: pregnancyStatus,
                gestational_weeks: gestationalWeeks ? Number(gestationalWeeks) : null,
                comorbidities: selectedComorbs,
                allergy,
                severity,
                presentation_variant: presentation,
                complications: selectedComps,
                treatment_response: treatmentResponse,
                progression_profile: progressionProfile,
                resource_setting: resourceSetting,
                learner_level: learnerLevel,
                seed: explicitSeed.trim() || null,
                save_as_draft: true,
            };
            const data = await apiRequest('/case-factory/generate', {
                method: 'POST',
                body: JSON.stringify(payload),
            });
            setLastGenerated(data);
            setStatusBanner(`Draft candidate ${data.instance.case_id} created (seed: ${data.instance.generation_metadata.seed}). Remains in Draft until faculty review/approval.`);
            await loadAll();
        } catch (e) {
            onError?.(e.message);
            await loadAll();
        } finally {
            setBusy(false);
        }
    };

    const handleReplay = async (genId) => {
        setBusy(true);
        try {
            const res = await apiRequest(`/case-factory/operations/${genId}/replay`, { method: 'POST' });
            setReplayResult(res);
            setStatusBanner(res.verified_identical
                ? `Cryptographic replay verified identical (SHA-256: ${res.replayed_package_hash.slice(0, 16)}…).`
                : 'Replay hash differed from stored record.');
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const handleBatchGenerate = async () => {
        if (!batchArchetypes.length) return;
        setBusy(true);
        setStatusBanner('');
        try {
            const res = await apiRequest('/case-factory/generate-batch', {
                method: 'POST',
                body: JSON.stringify({
                    archetype_ids: batchArchetypes,
                    count: Number(batchCount) || 5,
                    base_seed: batchSeed.trim() || null,
                    save_as_drafts: true,
                }),
            });
            setBatchResult(res);
            setStatusBanner(`Batch ${res.batch_id}: generated ${res.generated_count} Draft candidates (${res.validated_count} passed automated linter; 0 auto-published).`);
            await loadAll();
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const handleCompare = async () => {
        if (!leftCaseId || !rightCaseId) return;
        setBusy(true);
        try {
            const res = await apiRequest('/case-factory/compare', {
                method: 'POST',
                body: JSON.stringify({ left_case_id: leftCaseId, right_case_id: rightCaseId }),
            });
            setCompareResult(res);
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const handleScanDuplicates = async () => {
        setBusy(true);
        try {
            const res = await apiRequest('/case-factory/duplicates');
            setDuplicates(res);
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const handleLifecycleAction = async (caseId, path, body = {}) => {
        setBusy(true);
        setStatusBanner('');
        try {
            const updated = await apiRequest(path, { method: 'POST', body: JSON.stringify(body) });
            setSelectedManagedCase(updated);
            setStatusBanner(`Case ${caseId} updated -> status: ${(updated.lifecycle_status || 'updated').toUpperCase()}.`);
            await loadAll();
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const handleApproveFamily = async () => {
        const arch = (catalog?.archetypes || []).find(a => a.archetype_id === famArchetypeId);
        if (!arch) return;
        setBusy(true);
        try {
            const res = await apiRequest('/case-factory/families/approve', {
                method: 'POST',
                body: JSON.stringify({
                    archetype_id: arch.archetype_id,
                    archetype_version: arch.archetype_version,
                    permitted_envelope: arch.variation_envelope,
                    approver_qualification: famQual,
                    approval_notes: famNotes,
                    review_expiry_date: famExpiry,
                }),
            });
            setStatusBanner(`Approved family envelope ${res.family_id} for ${arch.archetype_id} v${arch.archetype_version}.`);
            await loadAll();
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const handleSaveBlueprint = async () => {
        setBusy(true);
        try {
            const res = await apiRequest('/case-factory/blueprints', {
                method: 'POST',
                body: JSON.stringify({
                    archetype_id: bpArchetypeId.trim().toLowerCase(),
                    archetype_version: '2.0.0',
                    title: bpTitle.trim(),
                    specialty: bpSpecialty.trim(),
                    pathophysiology: bpPatho.trim(),
                    guidelines: bpGuidelines.split('\n').map(x => x.trim()).filter(Boolean),
                    learning_objectives: bpObjectives.split('\n').map(x => x.trim()).filter(Boolean),
                    baseline_vitals_rules: { temp: 39.3, hr: 118, rr: 24, sbp: 102, dbp: 64, spo2: 96 },
                    facts: {
                        onset: 'Sudden severe headache, neck stiffness, and high fever started 10 hours ago.',
                        symptoms: 'Photophobia, vomiting, and non-blanching petechial rash on lower limbs.',
                        history: 'Previously healthy university student. No known drug allergies.',
                        risk: 'Rapidly progressive sepsis and meningeal irritation.',
                        exam: 'Febrile (39.3 °C), neck stiffness, positive Kernig sign, non-blanching petechiae.',
                    },
                    investigations_template: {
                        'blood-culture': { name: 'Blood cultures (2 sets)', result: 'Collected prior to IV antibiotics; pending.', interpretation: 'Essential microbiological sampling without delaying ceftriaxone.', appropriate: true, why: 'Identify causative organism.' },
                        'fbc': { name: 'Full Blood Count & CRP', result: 'WBC 22.1 x 10^9/L (90% neutrophils); CRP 245 mg/L; Platelets 132 x 10^9/L.', interpretation: 'Marked acute bacterial inflammatory response.', appropriate: true, why: 'Assess systemic inflammation and coagulopathy.' },
                    },
                    expected_differentials: ['acute bacterial meningitis', 'viral meningitis', 'subarachnoid haemorrhage'],
                    expected_actions: ['Immediate IV Ceftriaxone 2 g and IV Dexamethasone without delaying for LP or CT', 'Blood cultures and ABCDE stabilization', 'Urgent Infectious Diseases / ICU escalation'],
                    critical_errors: ['Delaying empiric IV antibiotics to wait for lumbar puncture or CT head'],
                }),
            });
            setStatusBanner(`Saved institutional blueprint ${res.blueprint.archetype_id} v${res.blueprint.archetype_version} (hash ${res.content_hash.slice(0, 12)}…).`);
            await loadAll();
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const dims = catalog?.variation_dimensions || {};
    const archetypes = catalog?.archetypes || [];
    const selectedArch = archetypes.find(a => a.archetype_id === archetypeId);
    const failedOps = operations.filter(o => !o.linter_passed || o.status === 'rejected_incompatible');

    return (
        <div className="case-factory-workspace" data-testid="case-factory-workspace">
            <div className="panel" style={{ marginBottom: '16px', background: '#f8fafc', borderColor: '#cbd5e1' }}>
                <div className="panel-heading">
                    <div>
                        <small>CASE FACTORY 2.0 · GENERATOR v{catalog?.generator_version || '2.0.0'} · LINTER v{catalog?.linter_version || '2.0.0'} · RULESET v{catalog?.ruleset_version || '0.2.0'}</small>
                        <h2>Scalable Clinical Case Production & Governance Workspace</h2>
                    </div>
                    <span className="case-status">ALL GENERATED CASES ENTER DRAFT</span>
                </div>
                <p style={{ margin: '4px 0 12px', fontSize: '13px', color: '#475569' }}>
                    Generates complete, deterministic case packages paired 1:1 with authoritative <b>SimulationScenario</b>, <b>AssessmentBlueprint</b>, and <b>EvidenceBundle</b> records. Automated medical linting checks structural and physiological plausibility only and is <b>never</b> proof of clinical validity.
                </p>

                <div className="sub-nav-tabs" style={{ marginBottom: 0 }}>
                    {[
                        ['generate', '⚙️ Variant Generator'],
                        ['batch', '📦 Batch Candidates'],
                        ['queue', `🛡️ Governance & Failed Review (${managedCases.length})`],
                        ['compare', '⚖️ Compare & Duplicates'],
                        ['families', `🏛️ Family Envelopes (${(catalog?.approved_families || []).filter(f => f.status === 'active').length})`],
                        ['blueprint', '📐 Blueprint Author'],
                        ['analytics', '📈 Coverage Analytics'],
                    ].map(([k, lbl]) => (
                        <button
                            key={k}
                            type="button"
                            className={`sub-tab-btn ${subTab === k ? 'active' : ''}`}
                            onClick={() => setSubTab(k)}
                        >
                            {lbl}
                        </button>
                    ))}
                </div>
            </div>

            {statusBanner && (
                <div className="alert" style={{ background: '#ecfdf5', border: '1px solid #10b981', color: '#065f46', marginBottom: '14px' }}>
                    <b>✓ Case Factory 2.0:</b> {statusBanner}
                </div>
            )}

            {/* SUB-TAB 1: SINGLE DETERMINISTIC VARIANT GENERATOR */}
            {subTab === 'generate' && (
                <div className="educator-grid">
                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>BLUEPRINT & VARIANT CONFIGURATION</small><h2>Configure Reproducible Draft Candidate</h2></div>
                        </div>

                        <label className="field-label">Clinical Archetype ({archetypes.length} versioned blueprints)</label>
                        <select value={archetypeId} onChange={e => setArchetypeId(e.target.value)}>
                            {archetypes.map(a => (
                                <option key={a.archetype_id} value={a.archetype_id}>
                                    {a.title} ({a.specialty}) · v{a.archetype_version} {a.family_approval ? '✓ Family Envelope' : ''}
                                </option>
                            ))}
                        </select>
                        {selectedArch && (
                            <p style={{ fontSize: '12px', color: '#475569', marginTop: '4px' }}>
                                <b>Pathophysiology:</b> {selectedArch.pathophysiology}
                            </p>
                        )}

                        <div className="two-fields">
                            <div>
                                <label className="field-label">Demographic Appearance (Fitzpatrick I–VI)</label>
                                <select value={phenotype} onChange={e => setPhenotype(e.target.value)}>
                                    {Object.entries(dims.phenotypes || {}).map(([k, v]) => (
                                        <option key={k} value={k}>{k} (Fitzpatrick {v.fitzpatrick_type})</option>
                                    ))}
                                </select>
                            </div>
                            <div>
                                <label className="field-label">Age Group (optional override)</label>
                                <select value={ageGroup} onChange={e => setAgeGroup(e.target.value)}>
                                    <option value="">Auto from archetype / exact age</option>
                                    {Object.entries(dims.age_groups || {}).map(([k, v]) => (
                                        <option key={k} value={k}>{v.label}</option>
                                    ))}
                                </select>
                            </div>
                        </div>

                        <div className="two-fields">
                            <div>
                                <label className="field-label">Exact Age (years, e.g. 0.04 for neonate)</label>
                                <input type="number" step="0.01" placeholder="Auto" value={ageVal} onChange={e => setAgeVal(e.target.value)} />
                            </div>
                            <div>
                                <label className="field-label">Pregnancy / Gestational Context</label>
                                <select value={pregnancyStatus} onChange={e => setPregnancyStatus(e.target.value)}>
                                    {(dims.pregnancy_statuses || ['not_pregnant']).map(p => (
                                        <option key={p} value={p}>{p}</option>
                                    ))}
                                </select>
                            </div>
                        </div>

                        {pregnancyStatus !== 'not_pregnant' && pregnancyStatus !== 'postpartum' && (
                            <div>
                                <label className="field-label">Gestational Weeks (4–42)</label>
                                <input type="number" min="4" max="42" placeholder="Default for trimester" value={gestationalWeeks} onChange={e => setGestationalWeeks(e.target.value)} />
                            </div>
                        )}

                        <div className="two-fields">
                            <div>
                                <label className="field-label">Disease Severity</label>
                                <select value={severity} onChange={e => setSeverity(e.target.value)}>
                                    {(dims.severities || ['mild', 'moderate', 'severe', 'critical']).map(s => <option key={s} value={s}>{s}</option>)}
                                </select>
                            </div>
                            <div>
                                <label className="field-label">Presentation Style</label>
                                <select value={presentation} onChange={e => setPresentation(e.target.value)}>
                                    {Object.entries(dims.presentations || {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                                </select>
                            </div>
                        </div>

                        <div className="two-fields">
                            <div>
                                <label className="field-label">Resource Setting</label>
                                <select value={resourceSetting} onChange={e => setResourceSetting(e.target.value)}>
                                    {Object.entries(dims.resource_settings || {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                                </select>
                            </div>
                            <div>
                                <label className="field-label">Documented Allergy</label>
                                <select value={allergy} onChange={e => setAllergy(e.target.value)}>
                                    {(dims.allergies || ['none']).map(a => <option key={a} value={a}>{a}</option>)}
                                </select>
                            </div>
                        </div>

                        <div className="two-fields">
                            <div>
                                <label className="field-label">Treatment Response Profile</label>
                                <select value={treatmentResponse} onChange={e => setTreatmentResponse(e.target.value)}>
                                    {(dims.treatment_responses || ['standard_responder']).map(r => <option key={r} value={r}>{r}</option>)}
                                </select>
                            </div>
                            <div>
                                <label className="field-label">Clinical Progression</label>
                                <select value={progressionProfile} onChange={e => setProgressionProfile(e.target.value)}>
                                    {(dims.progression_profiles || ['gradual_deterioration']).map(p => <option key={p} value={p}>{p}</option>)}
                                </select>
                            </div>
                        </div>

                        <label className="field-label">Comorbidities (explicit compatibility rules enforced)</label>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '10px' }}>
                            {Object.entries(dims.comorbidities || {}).filter(([k]) => k !== 'pregnancy').map(([k, v]) => (
                                <button
                                    key={k}
                                    type="button"
                                    className={selectedComorbs.includes(k) ? 'good-tag' : 'case-status'}
                                    style={{ cursor: 'pointer', border: 'none' }}
                                    onClick={() => toggleListItem(selectedComorbs, setSelectedComorbs, k)}
                                >
                                    {selectedComorbs.includes(k) ? '✓ ' : '+ '}{k}
                                </button>
                            ))}
                        </div>

                        <label className="field-label">Complications</label>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '10px' }}>
                            {Object.entries(dims.complications || {})
                                .filter(([, v]) => !selectedArch || (v.compatible_archetypes || []).includes(archetypeId))
                                .map(([k]) => (
                                    <button
                                        key={k}
                                        type="button"
                                        className={selectedComps.includes(k) ? 'warn-tag' : 'case-status'}
                                        style={{ cursor: 'pointer', border: 'none' }}
                                        onClick={() => toggleListItem(selectedComps, setSelectedComps, k)}
                                    >
                                        {selectedComps.includes(k) ? '✓ ' : '+ '}{k}
                                    </button>
                                ))}
                        </div>

                        <div className="two-fields">
                            <div>
                                <label className="field-label">Learner Level</label>
                                <input value={learnerLevel} onChange={e => setLearnerLevel(e.target.value)} />
                            </div>
                            <div>
                                <label className="field-label">Explicit Seed (blank = auto-generated & logged)</label>
                                <input placeholder="e.g. cohort-2026-sepsis-01" value={explicitSeed} onChange={e => setExplicitSeed(e.target.value)} />
                            </div>
                        </div>

                        <button type="button" className="primary full" disabled={busy} onClick={handleGenerateSingle}>
                            {busy ? 'Generating & Linting Package…' : 'Generate Reproducible Draft Candidate →'}
                        </button>
                    </section>

                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>GENERATED PACKAGE & 17-DIMENSION LINTER REPORT</small><h2>Candidate Inspection & Replay</h2></div>
                        </div>
                        {lastGenerated ? (
                            <div>
                                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '10px' }}>
                                    <span className="case-status">STATUS: DRAFT</span>
                                    <span className={lastGenerated.instance.validation_report.passed ? 'good-tag' : 'warn-tag'}>
                                        LINTER: {lastGenerated.instance.validation_report.passed ? '0 ERRORS' : `${lastGenerated.instance.validation_report.summary.error} ERRORS`}
                                    </span>
                                    <span className={lastGenerated.instance.generation_metadata.within_approved_envelope ? 'good-tag' : 'warn-tag'}>
                                        {lastGenerated.instance.generation_metadata.within_approved_envelope ? 'Within Approved Family Envelope' : 'Requires Individual Review'}
                                    </span>
                                </div>
                                <p><b>Case ID:</b> <code>{lastGenerated.instance.case_id}</code></p>
                                <p><b>Seed:</b> <code>{lastGenerated.instance.generation_metadata.seed}</code> · <b>Package SHA-256:</b> <code>{lastGenerated.instance.generation_metadata.package_content_hash.slice(0, 20)}…</code></p>
                                <p><b>Paired SimulationScenario:</b> <code>{lastGenerated.instance.simulation_scenario.scenario_id}</code> ({Object.keys(lastGenerated.instance.simulation_scenario.interventions || {}).length} interventions, {(lastGenerated.instance.simulation_scenario.branches || []).length} reachable branches)</p>

                                <div style={{ display: 'flex', gap: '8px', marginBottom: '12px' }}>
                                    <button type="button" className="secondary" disabled={busy} onClick={() => handleReplay(lastGenerated.generation_id)}>
                                        🔁 Verify Deterministic Replay
                                    </button>
                                </div>
                                {replayResult && (
                                    <div className="alert" style={{ background: replayResult.verified_identical ? '#ecfdf5' : '#fef2f2', border: '1px solid #cbd5e1', marginBottom: '10px', fontSize: '12px' }}>
                                        <b>Replay Verification:</b> {replayResult.verified_identical ? 'IDENTICAL SHA-256 HASH CONFIRMED' : 'HASH MISMATCH'} (<code>{replayResult.replayed_package_hash?.slice(0, 24)}…</code>)
                                    </div>
                                )}

                                <div style={{ background: '#fffbeb', border: '1px solid #f59e0b', padding: '8px 10px', borderRadius: '6px', fontSize: '12px', marginBottom: '10px' }}>
                                    <b>Disclaimer:</b> {lastGenerated.instance.validation_report.clinical_validity_disclaimer}
                                </div>

                                {(lastGenerated.instance.validation_report.findings || []).length > 0 ? (
                                    <div className="table-wrap">
                                        <table>
                                            <thead><tr><th>Rule ID</th><th>Severity</th><th>Category</th><th>Finding</th></tr></thead>
                                            <tbody>
                                                {lastGenerated.instance.validation_report.findings.map((f, idx) => (
                                                    <tr key={idx}>
                                                        <td><code>{f.rule_id}</code></td>
                                                        <td><span className={f.severity === 'error' ? 'warn-tag' : 'case-status'}>{f.severity.toUpperCase()}</span></td>
                                                        <td>{f.category}</td>
                                                        <td>{f.message}</td>
                                                    </tr>
                                                ))}
                                            </tbody>
                                        </table>
                                    </div>
                                ) : (
                                    <p style={{ color: '#059669', fontSize: '13px' }}>No linter errors or warnings across all 17 validation dimensions (clinical review still required before publication).</p>
                                )}
                            </div>
                        ) : (
                            <div className="empty-state">Configure a variant and generate a Draft candidate to inspect its paired SimulationScenario, SHA-256 hashes, and 17-dimension validation report.</div>
                        )}
                    </section>
                </div>
            )}

            {/* SUB-TAB 2: BATCH CANDIDATE GENERATION */}
            {subTab === 'batch' && (
                <section className="panel">
                    <div className="panel-heading">
                        <div><small>SCALABLE CANDIDATE GENERATION</small><h2>Batch Draft Candidate Generator</h2></div>
                        <span className="case-status">CANDIDATES ONLY · NEVER AUTO-PUBLISHED</span>
                    </div>
                    <label className="field-label">Select Archetypes for Variation Matrix</label>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginBottom: '12px' }}>
                        {archetypes.map(a => (
                            <button
                                key={a.archetype_id}
                                type="button"
                                className={batchArchetypes.includes(a.archetype_id) ? 'good-tag' : 'case-status'}
                                style={{ cursor: 'pointer', border: 'none' }}
                                onClick={() => toggleListItem(batchArchetypes, setBatchArchetypes, a.archetype_id)}
                            >
                                {batchArchetypes.includes(a.archetype_id) ? '✓ ' : '+ '}{a.archetype_id}
                            </button>
                        ))}
                    </div>
                    <div className="two-fields">
                        <div>
                            <label className="field-label">Candidate Count (1–100 per batch)</label>
                            <input type="number" min="1" max="100" value={batchCount} onChange={e => setBatchCount(e.target.value)} />
                        </div>
                        <div>
                            <label className="field-label">Batch Base Seed (reproducible)</label>
                            <input placeholder="e.g. curriculum-q1-2026" value={batchSeed} onChange={e => setBatchSeed(e.target.value)} />
                        </div>
                    </div>
                    <button type="button" className="primary" disabled={busy || !batchArchetypes.length} onClick={handleBatchGenerate}>
                        {busy ? 'Generating Batch Candidates…' : 'Generate Deduplicated Draft Batch →'}
                    </button>

                    {batchResult && (
                        <div style={{ marginTop: '14px' }}>
                            <p>
                                <b>Batch ID:</b> <code>{batchResult.batch_id}</code> · <b>Generated Drafts:</b> {batchResult.generated_count} · <b>Auto-Validated:</b> {batchResult.validated_count} · <b>Failed Lint:</b> {batchResult.failed_lint_count} · <b>Rejected Incompatible:</b> {batchResult.rejected_incompatible_count}
                            </p>
                            <div className="table-wrap">
                                <table>
                                    <thead><tr><th>Case ID</th><th>Archetype</th><th>Variant</th><th>Setting</th><th>Linter</th><th>Envelope</th><th>Status</th></tr></thead>
                                    <tbody>
                                        {(batchResult.candidates || []).map(c => (
                                            <tr key={c.case_id}>
                                                <td><code>{c.case_id}</code></td>
                                                <td>{c.archetype_id}</td>
                                                <td>{c.patient_variant?.age_display}, {c.patient_variant?.phenotype_id}, {c.patient_variant?.severity}</td>
                                                <td>{c.patient_variant?.resource_setting}</td>
                                                <td><span className={c.linter_passed ? 'good-tag' : 'warn-tag'}>{c.linter_passed ? 'PASS' : `${c.error_count} ERR`}</span></td>
                                                <td><span className={c.within_approved_envelope ? 'good-tag' : 'case-status'}>{c.within_approved_envelope ? 'In Envelope' : 'Individual Review'}</span></td>
                                                <td><b>DRAFT</b></td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </div>
                    )}
                </section>
            )}

            {/* SUB-TAB 3: GOVERNANCE QUEUE & FAILED-CASE REVIEW */}
            {subTab === 'queue' && (
                <div className="educator-grid">
                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>LIFECYCLE QUEUE</small><h2>Managed Cases & Failed-Case Review</h2></div>
                            <button type="button" className="secondary small-btn" onClick={() => setShowFailedOnly(!showFailedOnly)}>
                                {showFailedOnly ? 'Show All Managed' : `Show Failed Operations (${failedOps.length})`}
                            </button>
                        </div>

                        {showFailedOnly ? (
                            <div className="table-wrap">
                                <table>
                                    <thead><tr><th>Op ID</th><th>Archetype</th><th>Status</th><th>Reason / Errors</th></tr></thead>
                                    <tbody>
                                        {failedOps.map(op => (
                                            <tr key={op.generation_id}>
                                                <td><code>{op.generation_id}</code></td>
                                                <td>{op.archetype_id}</td>
                                                <td><span className="warn-tag">{op.status}</span></td>
                                                <td>{op.failure_reason || `${op.error_count} linter errors`}</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <div className="table-wrap">
                                <table>
                                    <thead><tr><th>Case ID</th><th>Title</th><th>Status</th><th>Pathway</th><th>Linter</th><th>Action</th></tr></thead>
                                    <tbody>
                                        {managedCases.map(mc => (
                                            <tr key={mc.case_id}>
                                                <td><code>{mc.case_id}</code></td>
                                                <td><b>{mc.title}</b><br /><small>{mc.specialty}</small></td>
                                                <td><span className={mc.lifecycle_status === 'published' ? 'good-tag' : 'case-status'}>{mc.lifecycle_status.toUpperCase()}</span></td>
                                                <td>{mc.approval_pathway || (mc.within_approved_envelope ? 'Envelope eligible' : 'Individual')}</td>
                                                <td><span className={mc.linter_passed ? 'good-tag' : 'warn-tag'}>{mc.linter_passed ? 'Pass' : 'Issues'}</span></td>
                                                <td>
                                                    <button
                                                        type="button"
                                                        className="text-action"
                                                        onClick={() => {
                                                            setSelectedManagedCase(mc);
                                                            setSourcesText((mc.source_references || []).join('\n'));
                                                        }}
                                                    >
                                                        Manage →
                                                    </button>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </section>

                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>CASE GOVERNANCE CONTROLS</small><h2>Assign, Review, Approve & Publish</h2></div>
                        </div>
                        {selectedManagedCase ? (
                            <div style={{ display: 'grid', gap: '10px' }}>
                                <div>
                                    <b>{selectedManagedCase.title}</b> (<code>{selectedManagedCase.case_id}</code> · v{selectedManagedCase.version})
                                    <div style={{ fontSize: '12px', color: '#475569' }}>
                                        Status: <b>{selectedManagedCase.lifecycle_status.toUpperCase()}</b> · Author: {selectedManagedCase.author?.display_name} · Hash: <code>{selectedManagedCase.content_hash?.slice(0, 16)}…</code>
                                    </div>
                                </div>

                                {selectedManagedCase.lifecycle_status === 'draft' && (
                                    <>
                                        <div>
                                            <label className="field-label">Clinical Source References (one per line)</label>
                                            <textarea rows={2} value={sourcesText} onChange={e => setSourcesText(e.target.value)} />
                                            <button
                                                type="button"
                                                className="secondary small-btn"
                                                disabled={busy}
                                                onClick={() => handleLifecycleAction(
                                                    selectedManagedCase.case_id,
                                                    `/case-factory/cases/${selectedManagedCase.case_id}/sources`,
                                                    { source_references: sourcesText.split('\n').map(x => x.trim()).filter(Boolean) }
                                                )}
                                            >
                                                Update Sources
                                            </button>
                                        </div>

                                        <div className="two-fields">
                                            <div>
                                                <label className="field-label">Assign Reviewer User ID</label>
                                                <input placeholder="e.g. u-supervisor-1" value={reviewerUid} onChange={e => setReviewerUid(e.target.value)} />
                                            </div>
                                            <div>
                                                <label className="field-label">Reviewer Display Name</label>
                                                <input placeholder="e.g. Prof. Reviewer" value={reviewerName} onChange={e => setReviewerName(e.target.value)} />
                                            </div>
                                        </div>
                                        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                                            <button
                                                type="button"
                                                className="secondary"
                                                disabled={busy || !reviewerUid.trim()}
                                                onClick={() => handleLifecycleAction(
                                                    selectedManagedCase.case_id,
                                                    `/case-factory/cases/${selectedManagedCase.case_id}/assign-reviewer`,
                                                    { reviewer_user_id: reviewerUid.trim(), reviewer_name: reviewerName.trim() || reviewerUid.trim() }
                                                )}
                                            >
                                                Assign Reviewer
                                            </button>
                                            <button
                                                type="button"
                                                className="primary"
                                                disabled={busy}
                                                onClick={() => handleLifecycleAction(
                                                    selectedManagedCase.case_id,
                                                    `/educator/lifecycle/cases/${selectedManagedCase.case_id}/submit-review`,
                                                    { submission_notes: reviewNote || 'Submitted for independent clinical review.' }
                                                )}
                                            >
                                                Submit for Clinical Review →
                                            </button>
                                            {selectedManagedCase.within_approved_envelope && (
                                                <button
                                                    type="button"
                                                    className="secondary"
                                                    disabled={busy}
                                                    onClick={() => handleLifecycleAction(
                                                        selectedManagedCase.case_id,
                                                        `/case-factory/cases/${selectedManagedCase.case_id}/family-approve`,
                                                        { approval_notes: reviewNote || 'Approved within institutional archetype envelope.' }
                                                    )}
                                                >
                                                    Approve via Family Envelope ✓
                                                </button>
                                            )}
                                        </div>
                                    </>
                                )}

                                {selectedManagedCase.lifecycle_status === 'clinical_review' && (
                                    <>
                                        <label className="field-label">Clinical Reviewer Qualification</label>
                                        <input value={reviewQual} onChange={e => setReviewQual(e.target.value)} />
                                        <label className="field-label">Substantive Review Notes (min 10 chars)</label>
                                        <textarea rows={2} value={reviewNote} onChange={e => setReviewNote(e.target.value)} />
                                        <div style={{ display: 'flex', gap: '8px' }}>
                                            <button
                                                type="button"
                                                className="primary"
                                                disabled={busy || reviewNote.trim().length < 10}
                                                onClick={() => handleLifecycleAction(
                                                    selectedManagedCase.case_id,
                                                    `/educator/lifecycle/cases/${selectedManagedCase.case_id}/clinical-review`,
                                                    { decision: 'approve', reviewer_qualification: reviewQual, review_notes: reviewNote }
                                                )}
                                            >
                                                Approve Individually ✓
                                            </button>
                                            <button
                                                type="button"
                                                className="secondary"
                                                disabled={busy || reviewNote.trim().length < 10}
                                                onClick={() => handleLifecycleAction(
                                                    selectedManagedCase.case_id,
                                                    `/educator/lifecycle/cases/${selectedManagedCase.case_id}/clinical-review`,
                                                    { decision: 'request_changes', reviewer_qualification: reviewQual, review_notes: reviewNote }
                                                )}
                                            >
                                                Return to Draft
                                            </button>
                                        </div>
                                    </>
                                )}

                                {selectedManagedCase.lifecycle_status === 'approved' && (
                                    <button
                                        type="button"
                                        className="primary"
                                        disabled={busy}
                                        onClick={() => handleLifecycleAction(
                                            selectedManagedCase.case_id,
                                            `/educator/lifecycle/cases/${selectedManagedCase.case_id}/publish`,
                                            { publication_notes: reviewNote || 'Published with immutable SHA-256 snapshot.' }
                                        )}
                                    >
                                        Publish Approved Case →
                                    </button>
                                )}

                                {selectedManagedCase.lifecycle_status === 'published' && (
                                    <button
                                        type="button"
                                        className="secondary"
                                        disabled={busy}
                                        onClick={() => handleLifecycleAction(
                                            selectedManagedCase.case_id,
                                            `/educator/lifecycle/cases/${selectedManagedCase.case_id}/retire`,
                                            { retirement_reason: reviewNote || 'Retired during scheduled curriculum review.' }
                                        )}
                                    >
                                        Retire Case
                                    </button>
                                )}
                            </div>
                        ) : (
                            <div className="empty-state">Select a case from the managed queue to edit sources, assign reviewers, review, approve, or publish.</div>
                        )}
                    </section>
                </div>
            )}

            {/* SUB-TAB 4: CASE COMPARISON & DUPLICATE DETECTION */}
            {subTab === 'compare' && (
                <div className="educator-grid">
                    <section className="panel">
                        <div className="panel-heading"><div><small>SIDE-BY-SIDE DIFF</small><h2>Case Comparison</h2></div></div>
                        <div className="two-fields">
                            <div>
                                <label className="field-label">Left Case ID</label>
                                <input value={leftCaseId} onChange={e => setLeftCaseId(e.target.value)} placeholder="e.g. cf2-sepsis-... or malaria-001" />
                            </div>
                            <div>
                                <label className="field-label">Right Case ID</label>
                                <input value={rightCaseId} onChange={e => setRightCaseId(e.target.value)} placeholder="e.g. cf2-sepsis-... or sepsis-urosepsis-001" />
                            </div>
                        </div>
                        <button type="button" className="primary" disabled={busy || !leftCaseId || !rightCaseId} onClick={handleCompare}>
                            Compare Case Packages →
                        </button>
                        {compareResult && (
                            <div style={{ marginTop: '12px' }}>
                                <p><b>Exact Hash Match:</b> {compareResult.exact_match ? 'YES' : 'NO'} · <b>Differences:</b> {compareResult.difference_count}</p>
                                <div className="table-wrap">
                                    <table>
                                        <thead><tr><th>Field</th><th>Left ({compareResult.left_case_id})</th><th>Right ({compareResult.right_case_id})</th></tr></thead>
                                        <tbody>
                                            {(compareResult.differences || []).map((d, i) => (
                                                <tr key={i}>
                                                    <td><b>{d.field}</b></td>
                                                    <td><pre style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: '11px' }}>{JSON.stringify(d.left)}</pre></td>
                                                    <td><pre style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: '11px' }}>{JSON.stringify(d.right)}</pre></td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            </div>
                        )}
                    </section>

                    <section className="panel">
                        <div className="panel-heading"><div><small>CATALOG HYGIENE</small><h2>Duplicate & Near-Duplicate Scanner</h2></div></div>
                        <button type="button" className="secondary" disabled={busy} onClick={handleScanDuplicates}>
                            Scan Managed Catalog for Duplicates →
                        </button>
                        {duplicates && (
                            <div style={{ marginTop: '12px', fontSize: '13px' }}>
                                <p><b>Cases Scanned:</b> {duplicates.total_scanned}</p>
                                <p><b>Exact Content-Hash Duplicate Groups:</b> {(duplicates.exact_duplicate_groups || []).length}</p>
                                <p><b>Clinical Fingerprint Near-Duplicate Groups:</b> {(duplicates.near_duplicate_fingerprint_groups || []).length}</p>
                                <p><b>Similar Clinical Clusters:</b> {(duplicates.similar_clinical_clusters || []).length}</p>
                            </div>
                        )}
                    </section>
                </div>
            )}

            {/* SUB-TAB 5: INSTITUTIONAL FAMILY ENVELOPES */}
            {subTab === 'families' && (
                <div className="educator-grid">
                    <section className="panel">
                        <div className="panel-heading"><div><small>INSTITUTIONAL GOVERNANCE</small><h2>Approve Archetype Variation Envelope</h2></div></div>
                        <p style={{ fontSize: '12px', color: '#475569' }}>
                            Approving an archetype family envelope allows variants strictly within that envelope to be family-approved. Variants outside the envelope always require individual clinician review.
                        </p>
                        <label className="field-label">Archetype to Approve</label>
                        <select value={famArchetypeId} onChange={e => setFamArchetypeId(e.target.value)}>
                            {archetypes.map(a => <option key={a.archetype_id} value={a.archetype_id}>{a.title} (v{a.archetype_version})</option>)}
                        </select>
                        <label className="field-label">Approver Clinical Qualification</label>
                        <input value={famQual} onChange={e => setFamQual(e.target.value)} />
                        <label className="field-label">Governance Notes</label>
                        <textarea rows={2} value={famNotes} onChange={e => setFamNotes(e.target.value)} />
                        <label className="field-label">Review Expiry Date (YYYY-MM-DD)</label>
                        <input value={famExpiry} onChange={e => setFamExpiry(e.target.value)} />
                        <button type="button" className="primary full" disabled={busy} onClick={handleApproveFamily}>
                            Approve Institutional Family Envelope ✓
                        </button>
                    </section>

                    <section className="panel">
                        <div className="panel-heading"><div><small>ACTIVE ENVELOPES</small><h2>Approved Archetype Families</h2></div></div>
                        <div className="table-wrap">
                            <table>
                                <thead><tr><th>Family ID</th><th>Archetype</th><th>Approver</th><th>Expiry</th><th>Status</th></tr></thead>
                                <tbody>
                                    {(catalog?.approved_families || []).map(f => (
                                        <tr key={f.family_id}>
                                            <td><code>{f.family_id}</code></td>
                                            <td>{f.archetype_id} v{f.archetype_version}</td>
                                            <td>{f.approver_name} ({f.approver_qualification})</td>
                                            <td>{f.review_expiry_date}</td>
                                            <td><span className={f.status === 'active' && !f.expired ? 'good-tag' : 'warn-tag'}>{f.expired ? 'EXPIRED' : f.status.toUpperCase()}</span></td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </section>
                </div>
            )}

            {/* SUB-TAB 6: BLUEPRINT AUTHORING */}
            {subTab === 'blueprint' && (
                <section className="panel">
                    <div className="panel-heading"><div><small>BLUEPRINT STUDIO</small><h2>Author Institutional ClinicalCaseBlueprint</h2></div></div>
                    <div className="two-fields">
                        <div>
                            <label className="field-label">Archetype Slug (lowercase, underscores)</label>
                            <input value={bpArchetypeId} onChange={e => setBpArchetypeId(e.target.value)} />
                        </div>
                        <div>
                            <label className="field-label">Specialty</label>
                            <input value={bpSpecialty} onChange={e => setBpSpecialty(e.target.value)} />
                        </div>
                    </div>
                    <label className="field-label">Clinical Blueprint Title</label>
                    <input value={bpTitle} onChange={e => setBpTitle(e.target.value)} />
                    <label className="field-label">Pathophysiology</label>
                    <textarea rows={2} value={bpPatho} onChange={e => setBpPatho(e.target.value)} />
                    <div className="two-fields">
                        <div>
                            <label className="field-label">Clinical Guidelines (one per line)</label>
                            <textarea rows={3} value={bpGuidelines} onChange={e => setBpGuidelines(e.target.value)} />
                        </div>
                        <div>
                            <label className="field-label">Learning Objectives (one per line)</label>
                            <textarea rows={3} value={bpObjectives} onChange={e => setBpObjectives(e.target.value)} />
                        </div>
                    </div>
                    <button type="button" className="primary" disabled={busy} onClick={handleSaveBlueprint}>
                        Save Institutional Blueprint v2.0.0 →
                    </button>
                </section>
            )}

            {/* SUB-TAB 7: TRUTHFUL CASE COVERAGE ANALYTICS */}
            {subTab === 'analytics' && analytics && (
                <section className="panel">
                    <div className="panel-heading">
                        <div><small>TRUTHFUL GOVERNANCE REPORTING</small><h2>Case Factory 2.0 Coverage & Governance Metrics</h2></div>
                    </div>
                    <p style={{ fontSize: '12px', color: '#475569', marginBottom: '12px' }}>{analytics.reporting_notice}</p>
                    <div className="analytics-metric-grid" style={{ marginBottom: '14px' }}>
                        <div className="metric-card"><small>Generated Candidates</small><div className="metric-value">{analytics.metrics.generated_candidates}</div></div>
                        <div className="metric-card"><small>Auto-Validated Variants</small><div className="metric-value">{analytics.metrics.automatically_validated_variants}</div></div>
                        <div className="metric-card"><small>Family-Approved Variants</small><div className="metric-value">{analytics.metrics.family_approved_variants}</div></div>
                        <div className="metric-card"><small>Individually Reviewed</small><div className="metric-value">{analytics.metrics.individually_clinically_reviewed_cases}</div></div>
                        <div className="metric-card"><small>Published (Institutional)</small><div className="metric-value" style={{ color: '#059669' }}>{analytics.metrics.published_institutional_cases}</div></div>
                        <div className="metric-card"><small>Built-in Reference Cases</small><div className="metric-value">{analytics.metrics.builtin_reference_cases}</div></div>
                    </div>

                    <div className="educator-grid">
                        <div>
                            <h3>Coverage by Specialty</h3>
                            <ul>{Object.entries(analytics.coverage?.by_specialty || {}).map(([k, v]) => <li key={k}><b>{k}:</b> {v}</li>)}</ul>
                        </div>
                        <div>
                            <h3>Coverage by Age Group & Resource Setting</h3>
                            <ul>{Object.entries(analytics.coverage?.by_age_group || {}).map(([k, v]) => <li key={k}><b>{k}:</b> {v}</li>)}</ul>
                            <ul>{Object.entries(analytics.coverage?.by_resource_setting || {}).map(([k, v]) => <li key={k}><b>{k}:</b> {v}</li>)}</ul>
                        </div>
                    </div>
                </section>
            )}
        </div>
    );
}
