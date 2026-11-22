import React, { useEffect, useState } from 'react';
import { apiRequest } from '../utils/api';

export default function WorklistView({ account, onError }) {
    const role = account?.role;
    const isPharmacy = role === 'pharmacist';
    const isRadiology = role === 'radiologist';

    const [orders, setOrders] = useState([]);
    const [prescriptions, setPrescriptions] = useState([]);
    const [busy, setBusy] = useState(false);
    const [notes, setNotes] = useState({});

    const loadQueue = async () => {
        setBusy(true);
        try {
            if (isPharmacy) {
                const d = await apiRequest('/hospital/queue/prescriptions');
                setPrescriptions(d.prescriptions || []);
            } else {
                const d = await apiRequest('/hospital/queue/investigations');
                setOrders(d.orders || []);
            }
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    useEffect(() => {
        loadQueue();
    }, [role]);

    const processDiagnostic = async (orderId, currentCritical) => {
        setBusy(true);
        try {
            await apiRequest(`/hospital/queue/investigations/${orderId}/process`, {
                method: 'POST',
                body: JSON.stringify({
                    interpretation: notes[orderId] || undefined,
                    is_critical: currentCritical,
                }),
            });
            await loadQueue();
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const verifyRx = async (prescriptionId, action) => {
        setBusy(true);
        try {
            await apiRequest(`/hospital/queue/prescriptions/${prescriptionId}/verify`, {
                method: 'POST',
                body: JSON.stringify({
                    action,
                    pharmacist_note: notes[prescriptionId] || (action === 'verify' ? 'Renal, pregnancy, and allergy screen clear. Dispensed to eMAR.' : 'Held pending prescriber clarification.'),
                }),
            });
            await loadQueue();
        } catch (e) {
            onError?.(e.message);
        } finally {
            setBusy(false);
        }
    };

    const heading = isPharmacy
        ? { eyebrow: 'PHARMACY OPERATIONS', title: 'Clinical Pharmacy Verification Queue', sub: 'Review medication safety flags, verify dosing, and dispense or hold orders within your institution.' }
        : isRadiology
            ? { eyebrow: 'DIAGNOSTIC IMAGING SUITE', title: 'Radiology Reporting Worklist', sub: 'Inspect ordered radiographic/ultrasound studies, append consultant interpretations, and flag critical findings.' }
            : { eyebrow: 'CLINICAL LABORATORY', title: 'Specimen & Microbiology Worklist', sub: 'Process blood/urine specimens, validate results, and issue priority critical value alerts within your institution.' };

    return (
        <div className="educator-page">
            <div className="page-title">
                <div className="eyebrow">{heading.eyebrow}</div>
                <h1>{heading.title}</h1>
                <p>{heading.sub}</p>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '12px' }}>
                <button className="secondary small-btn" onClick={loadQueue} disabled={busy}>
                    {busy ? 'Refreshing…' : '↻ Refresh Queue'}
                </button>
            </div>

            {isPharmacy ? (
                <section className="panel">
                    <div className="panel-heading">
                        <div><small>INSTITUTIONAL MEDICATION ORDERS</small><h2>Prescriptions Awaiting / Completed Verification</h2></div>
                        <span className="count-chip">{prescriptions.length} orders</span>
                    </div>
                    {prescriptions.length ? (
                        <div style={{ display: 'grid', gap: '12px' }}>
                            {prescriptions.map(rx => (
                                <article className="result-card" key={rx.prescription_id}>
                                    <div className="result-title">
                                        <b>{rx.medication_name} ({rx.dose} · {rx.route})</b>
                                        <span className={rx.status === 'blocked_contraindicated' ? 'warn-tag' : 'good-tag'}>
                                            {rx.status}
                                        </span>
                                    </div>
                                    <small>Session #{rx.session_id} · Case {rx.case_id} · Prescribed by {rx.prescribed_by} · Indication: {rx.indication}</small>
                                    {rx.safety_flags?.length > 0 && (
                                        <p style={{ color: '#b91c1c', fontWeight: 600 }}>Safety Flags: {rx.safety_flags.join('; ')}</p>
                                    )}
                                    <p>{rx.pharmacist_note}</p>
                                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center', marginTop: '8px', flexWrap: 'wrap' }}>
                                        <input
                                            style={{ flex: 1, minWidth: '220px' }}
                                            placeholder="Pharmacist clinical note (dosing / allergy check)…"
                                            value={notes[rx.prescription_id] || ''}
                                            onChange={e => setNotes(p => ({ ...p, [rx.prescription_id]: e.target.value }))}
                                        />
                                        <button className="primary small-btn" disabled={busy} onClick={() => verifyRx(rx.prescription_id, 'verify')}>
                                            ✓ Verify & Dispense
                                        </button>
                                        <button className="secondary small-btn" disabled={busy} onClick={() => verifyRx(rx.prescription_id, 'hold')}>
                                            ⏸ Hold Order
                                        </button>
                                    </div>
                                </article>
                            ))}
                        </div>
                    ) : (
                        <div className="empty-state">No prescriptions currently queued in your institution.</div>
                    )}
                </section>
            ) : (
                <section className="panel">
                    <div className="panel-heading">
                        <div><small>INSTITUTIONAL DIAGNOSTIC WORKLIST</small><h2>Ordered Studies & Specimens</h2></div>
                        <span className="count-chip">{orders.length} items</span>
                    </div>
                    {orders.length ? (
                        <div style={{ display: 'grid', gap: '12px' }}>
                            {orders.map(o => (
                                <article className="result-card" key={o.order_id}>
                                    <div className="result-title">
                                        <b>{o.test_name} ({o.category})</b>
                                        <span className={o.is_critical ? 'warn-tag' : 'good-tag'}>
                                            {o.is_critical ? 'CRITICAL PRIORITY' : o.status}
                                        </span>
                                    </div>
                                    <small>Session #{o.session_id} · Ordered by {o.ordered_by} · Specimen: {o.specimen} · Indication: {o.indication}</small>
                                    <p><b>Result:</b> {o.result}</p>
                                    <p><b>Interpretation:</b> {o.interpretation}</p>
                                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center', marginTop: '8px', flexWrap: 'wrap' }}>
                                        <input
                                            style={{ flex: 1, minWidth: '220px' }}
                                            placeholder="Append specialist clinical report / verification note…"
                                            value={notes[o.order_id] || ''}
                                            onChange={e => setNotes(p => ({ ...p, [o.order_id]: e.target.value }))}
                                        />
                                        <button className="primary small-btn" disabled={busy} onClick={() => processDiagnostic(o.order_id, o.is_critical)}>
                                            ✓ Publish Report
                                        </button>
                                        <button className="secondary small-btn" disabled={busy} onClick={() => processDiagnostic(o.order_id, true)}>
                                            🚨 Flag Critical Alert
                                        </button>
                                    </div>
                                </article>
                            ))}
                        </div>
                    ) : (
                        <div className="empty-state">No pending diagnostic orders in your queue yet.</div>
                    )}
                </section>
            )}
        </div>
    );
}
