import React, { useMemo, useState } from 'react';
import { AlertBanner, EmptyState, LoadingSkeleton, PageHeader, StatusBadge } from '../ui/WorkspacePrimitives';

export default function HospitalWorkspaceView({
    account,
    hospitalOverviewData,
    cases,
    canStartSession,
    canRegisterPatient,
    busy,
    onRefresh,
    onReceivePatient,
    regName,
    setRegName,
    regAge,
    setRegAge,
    regSex,
    setRegSex,
    regCaseId,
    setRegCaseId,
    regPriority,
    setRegPriority,
    regComplaint,
    setRegComplaint,
    onRegisterPatient,
}) {
    const [searchQuery, setSearchQuery] = useState('');
    const [priorityFilter, setPriorityFilter] = useState('all');
    const [deptFilter, setDeptFilter] = useState('all');

    const patients = hospitalOverviewData?.patients || [];
    const beds = hospitalOverviewData?.beds || [];

    const filteredPatients = useMemo(() => {
        const q = searchQuery.trim().toLowerCase();
        return patients.filter((pt) => {
            if (priorityFilter !== 'all' && !String(pt.triage_priority || '').includes(priorityFilter)) {
                return false;
            }
            if (deptFilter !== 'all' && String(pt.current_department || '').toLowerCase() !== deptFilter) {
                return false;
            }
            if (!q) return true;
            return (
                String(pt.full_name || '').toLowerCase().includes(q)
                || String(pt.mrn || '').toLowerCase().includes(q)
                || String(pt.chief_complaint || '').toLowerCase().includes(q)
            );
        });
    }, [patients, searchQuery, priorityFilter, deptFilter]);

    const filteredBeds = useMemo(() => {
        if (deptFilter === 'all') return beds;
        return beds.filter((b) => String(b.department || b.department_id || '').toLowerCase() === deptFilter
            || String(b.department_name || '').toLowerCase().includes(deptFilter));
    }, [beds, deptFilter]);

    const metrics = hospitalOverviewData?.metrics || {};

    return (
        <div className="educator-page">
            <PageHeader
                eyebrow="TEACHING HOSPITAL OPERATIONS"
                title="Hospital Census, Triage & Bed Board"
                description="Real-time simulated emergency queue, department bed allocation, clinical safety escalations, learner supervision, and patient intake."
                actions={(
                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
                        <StatusBadge variant="info">
                            {account?.institution_name || account?.institution_id || 'Institution Scoped'}
                        </StatusBadge>
                        {onRefresh && (
                            <button type="button" className="secondary small-btn" disabled={busy} onClick={onRefresh}>
                                {busy ? 'Refreshing…' : '↻ Refresh Board'}
                            </button>
                        )}
                    </div>
                )}
            />

            <AlertBanner variant="info" title="Educational Simulation Boundary">
                This teaching-hospital worklist tracks fictional simulation cases only. Do not enter real patient-identifiable data or treat simulated records as clinical EHR charts.
            </AlertBanner>

            {!hospitalOverviewData ? (
                <LoadingSkeleton cards={4} />
            ) : (
                <>
                    <div className="feature-strip" style={{ marginBottom: '16px', marginTop: 0 }}>
                        <div>
                            <span>🛏️</span>
                            <b>{metrics.occupied_beds ?? 0}/{metrics.total_beds ?? 0} Beds Occupied ({metrics.occupancy_rate_percent ?? 0}%)</b>
                            <small>{metrics.available_beds ?? 0} beds available across wards</small>
                        </div>
                        <div>
                            <span>🚨</span>
                            <b>{metrics.emergency_department_active ?? 0} Resus Bays Active</b>
                            <small>{metrics.patients_awaiting_triage ?? 0} patients awaiting triage</small>
                        </div>
                        <div>
                            <span>🧪</span>
                            <b>{metrics.investigations_processed ?? 0} Diagnostic Orders</b>
                            <small>{metrics.critical_results_count ?? 0} priority/critical findings</small>
                        </div>
                        <div>
                            <span>💊</span>
                            <b>{metrics.prescriptions_total ?? 0} eMAR Orders</b>
                            <small>{metrics.pharmacist_safety_interceptions ?? 0} safety checks flagged</small>
                        </div>
                    </div>

                    {hospitalOverviewData.alerts?.length > 0 && (
                        <div className="alert critical-alert" role="alert" style={{ marginBottom: '16px' }}>
                            <div>
                                <b>Active Clinical Escalation Alerts</b>
                                <ul style={{ margin: '6px 0 0', paddingLeft: '18px' }}>
                                    {hospitalOverviewData.alerts.map((a) => (
                                        <li key={a.id}><b>[{a.department}] {a.title}:</b> {a.detail}</li>
                                    ))}
                                </ul>
                            </div>
                        </div>
                    )}

                    <section className="panel" style={{ marginBottom: '16px' }}>
                        <div className="panel-heading">
                            <div>
                                <small>EMERGENCY & INPATIENT CENSUS</small>
                                <h2>Registered patients & triage queue</h2>
                            </div>
                            <span className="count-chip">{filteredPatients.length} / {patients.length} patients</span>
                        </div>

                        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', marginBottom: '14px' }}>
                            <input
                                aria-label="Search patients by name, MRN, or chief complaint"
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                                placeholder="Search MRN, patient name, or chief complaint…"
                                style={{ flex: 2, minWidth: '200px' }}
                            />
                            <select
                                aria-label="Filter by triage priority"
                                value={priorityFilter}
                                onChange={(e) => setPriorityFilter(e.target.value)}
                                style={{ flex: 1, minWidth: '150px' }}
                            >
                                <option value="all">All Priorities</option>
                                <option value="P1">P1 — Immediate (Red)</option>
                                <option value="P2">P2 — Very Urgent (Orange)</option>
                                <option value="P3">P3 — Urgent (Yellow)</option>
                                <option value="P4">P4 — Standard (Green)</option>
                            </select>
                            <select
                                aria-label="Filter by department"
                                value={deptFilter}
                                onChange={(e) => setDeptFilter(e.target.value)}
                                style={{ flex: 1, minWidth: '150px' }}
                            >
                                <option value="all">All Departments</option>
                                <option value="resus">Emergency Resus</option>
                                <option value="medical">Acute Medical</option>
                                <option value="icu">ICU</option>
                                <option value="obs">Obstetrics</option>
                                <option value="peds">Pediatrics</option>
                            </select>
                        </div>

                        {filteredPatients.length ? (
                            <div className="table-wrap">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>MRN</th>
                                            <th>Patient</th>
                                            <th>Age / Sex</th>
                                            <th>Chief Complaint</th>
                                            <th>Allergies</th>
                                            <th>Triage Priority</th>
                                            <th>Location</th>
                                            <th>Action</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {filteredPatients.map((pt) => (
                                            <tr key={pt.patient_id}>
                                                <td><b>{pt.mrn}</b></td>
                                                <td>{pt.full_name}</td>
                                                <td>{pt.age} · {pt.sex}</td>
                                                <td>{pt.chief_complaint}</td>
                                                <td>{pt.allergies}</td>
                                                <td>
                                                    <StatusBadge variant={String(pt.triage_priority).includes('P1') ? 'danger' : String(pt.triage_priority).includes('P2') ? 'warning' : 'success'}>
                                                        {pt.triage_priority}
                                                    </StatusBadge>
                                                </td>
                                                <td>{pt.assigned_bed_id || String(pt.current_department || '').toUpperCase()}</td>
                                                <td>
                                                    {canStartSession ? (
                                                        <button
                                                            type="button"
                                                            className="text-action"
                                                            onClick={() => onReceivePatient(pt.case_id)}
                                                        >
                                                            Receive patient →
                                                        </button>
                                                    ) : (
                                                        <span style={{ color: 'var(--color-text-subtle)', fontSize: '12px' }}>Census view only</span>
                                                    )}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <EmptyState
                                title={patients.length ? 'No patients match active filters' : 'No registered simulated patients'}
                                description={patients.length ? 'Clear or adjust the triage priority or department filter to view all queued patients.' : 'Use the Patient Intake Desk to register a simulated arrival for your institution.'}
                            />
                        )}
                    </section>

                    <div className="educator-grid">
                        <section className="panel">
                            <div className="panel-heading">
                                <div><small>BED ALLOCATION BOARD</small><h2>Ward & Resus Beds</h2></div>
                                <span className="count-chip">{filteredBeds.length} beds</span>
                            </div>
                            {filteredBeds.length ? (
                                <div className="table-wrap">
                                    <table>
                                        <thead><tr><th>Bed ID</th><th>Department</th><th>Status</th><th>Assigned Case</th></tr></thead>
                                        <tbody>
                                            {filteredBeds.map((b) => (
                                                <tr key={b.bed_id}>
                                                    <td><b>{b.bed_id}</b></td>
                                                    <td>{b.department_name}</td>
                                                    <td>
                                                        <StatusBadge variant={b.status === 'available' ? 'success' : 'warning'}>
                                                            {String(b.status).toUpperCase()}
                                                        </StatusBadge>
                                                    </td>
                                                    <td>{b.case_id || 'Available'}</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            ) : (
                                <EmptyState title="No beds match filter" description="Select All Departments to inspect full ward capacity." />
                            )}
                        </section>

                        {canRegisterPatient && (
                            <section className="panel">
                                <div className="panel-heading"><div><small>PATIENT INTAKE DESK</small><h2>Register patient arrival</h2></div></div>
                                <label className="field-label" htmlFor="intake-name">Simulated patient name</label>
                                <input id="intake-name" value={regName} onChange={(e) => setRegName(e.target.value)} placeholder="e.g. Samuel Kamanzi (fictional)" />
                                <div className="two-fields">
                                    <div>
                                        <label className="field-label" htmlFor="intake-age">Age</label>
                                        <input id="intake-age" type="number" value={regAge} onChange={(e) => setRegAge(e.target.value)} />
                                    </div>
                                    <div>
                                        <label className="field-label" htmlFor="intake-sex">Sex</label>
                                        <input id="intake-sex" value={regSex} onChange={(e) => setRegSex(e.target.value)} />
                                    </div>
                                </div>
                                <label className="field-label" htmlFor="intake-case">Linked scenario</label>
                                <select id="intake-case" value={regCaseId} onChange={(e) => setRegCaseId(e.target.value)}>
                                    {cases.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
                                </select>
                                <label className="field-label" htmlFor="intake-priority">Triage priority</label>
                                <select id="intake-priority" value={regPriority} onChange={(e) => setRegPriority(e.target.value)}>
                                    <option value="P1 - Immediate (Red)">P1 - Immediate (Red)</option>
                                    <option value="P2 - Very Urgent (Orange)">P2 - Very Urgent (Orange)</option>
                                    <option value="P3 - Urgent (Yellow)">P3 - Urgent (Yellow)</option>
                                    <option value="P4 - Standard (Green)">P4 - Standard (Green)</option>
                                </select>
                                <label className="field-label" htmlFor="intake-complaint">Presenting chief complaint</label>
                                <input id="intake-complaint" value={regComplaint} onChange={(e) => setRegComplaint(e.target.value)} placeholder="Acute dyspnoea and fever" />
                                <button
                                    type="button"
                                    className="primary full"
                                    style={{ marginTop: '12px' }}
                                    disabled={busy || !regName.trim() || !regComplaint.trim()}
                                    onClick={onRegisterPatient}
                                >
                                    Register patient arrival →
                                </button>
                            </section>
                        )}
                    </div>
                </>
            )}
        </div>
    );
}
