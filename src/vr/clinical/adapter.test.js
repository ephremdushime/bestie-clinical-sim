import test from 'node:test';
import assert from 'node:assert/strict';
import { ClinicalAdapter, VR_EXAMINATIONS, VR_INTERVENTIONS } from './adapter.js';

const store = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) }; };
const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });

function make(handler) {
  const calls = [];
  const fetchImpl = async (url, opts) => { calls.push({ url, body: opts.body && JSON.parse(opts.body), headers: opts.headers, method: opts.method || 'GET' }); return handler(url, opts, calls); };
  return { a: new ClinicalAdapter({ fetchImpl, storage: store() }), calls };
}

test('start/ask/order/finish use the same session id and session token', async () => {
  const { a, calls } = make((url) => {
    if (url === '/api/sessions') return json({ session_id: 7, session_token: 'tok', opening: 'Hi' });
    if (url.endsWith('/chat')) return json({ reply: 'Since yesterday.' });
    if (url.endsWith('/investigations')) return json({ name: 'FBC', result: 'r' });
    return json({ score: 50 });
  });
  await a.start('respiratory-severe-001');
  assert.equal(await a.ask('When did it start?'), 'Since yesterday.');
  await a.order('fbc', 'Assess infection');
  await a.finish({});
  assert.deepEqual(calls.slice(1).map((c) => c.url), ['/api/sessions/7/chat', '/api/sessions/7/investigations', '/api/sessions/7/finish']);
  assert.equal(calls[1].headers['X-Session-Token'], 'tok');
  assert.equal(a.active, false);
});

test('examine and intervene endpoints update clinical state and record findings', async () => {
  const { a, calls } = make((url, opts) => {
    if (url === '/api/sessions') return json({ session_id: 9, session_token: 'tok', opening: 'Help' });
    if (url.endsWith('/examine')) return json({ action: 'auscultate:right_lower', finding: 'Crackles over the right lower chest.', measured: false, state: { vitals: { spo2: 88 }, status: 'unstable' } });
    if (url.endsWith('/intervene')) return json({ action: 'oxygen', label: 'Start supplemental oxygen', already: false, state: { vitals: { spo2: 94 }, status: 'improving' } });
    if (url.endsWith('/state')) return json({ simulated: true, vitals: { spo2: 94 }, status: 'improving', clock: 1.5 });
    return json({});
  });
  await a.start('respiratory-severe-001');

  // Perform examination
  const examRes = await a.examine('auscultate:right_lower');
  assert.match(examRes.finding, /crackles/i);
  assert.equal(a.examinationFindings.length, 1);
  assert.equal(a.patientState.status, 'unstable');

  // Perform intervention
  const intRes = await a.intervene('oxygen');
  assert.equal(intRes.label, 'Start supplemental oxygen');
  assert.deepEqual(a.completedInterventions, ['oxygen']);
  assert.equal(a.patientState.vitals.spo2, 94);
  assert.equal(a.patientState.status, 'improving');

  // Query state
  const state = await a.getState();
  assert.equal(state.vitals.spo2, 94);
  assert.equal(state.status, 'improving');
});

test('duplicate identical questions collapse into one request', async () => {
  const { a, calls } = make((url) => (url === '/api/sessions' ? json({ session_id: 1, opening: 'x' }) : json({ reply: 'ok' })));
  await a.start('c');
  await Promise.all([a.ask('Any pain?'), a.ask('Any pain?')]);
  assert.equal(calls.filter((c) => c.url.endsWith('/chat')).length, 1);
});

test('unsupported test result is passed through, not invented', async () => {
  const msg = 'No case-specific result is configured for this test. It has not been performed in this simulation.';
  const { a } = make((url) => (url === '/api/sessions' ? json({ session_id: 1, opening: 'x' }) : json({ result: msg, configured: false })));
  await a.start('c');
  const r = await a.order('ct-head', 'Headache');
  assert.equal(r.result, msg);
});

test('errors: server detail surfaced; network failure is retryable; indication required', async () => {
  const { a } = make((url) => (url === '/api/sessions' ? json({ session_id: 1, opening: 'x' }) : json({ detail: 'Session is no longer active.' }, 409)));
  await a.start('c');
  await assert.rejects(a.ask('hi'), /no longer active/);
  await assert.rejects(a.order('fbc', ''), /indication/);
  const b = new ClinicalAdapter({ fetchImpl: async () => { throw new TypeError('fetch failed'); }, storage: store() });
  await assert.rejects(b.start('c'), (e) => e.retryable === true);
});

test('actions without a session are rejected', async () => {
  const { a } = make(() => json({}));
  await assert.rejects(a.ask('hello'), /No active encounter/);
  await assert.rejects(a.examine('inspect:general'), /No active encounter/);
  await assert.rejects(a.intervene('oxygen'), /No active encounter/);
  await assert.rejects(a.consultAgent('ai_nurse', 'Vitals?'), /No active encounter/);
});

test('consultAgent, prescribe, and submitHandover synchronize VR actions with backend', async () => {
  const { a, calls } = make((url) => {
    if (url === '/api/sessions') return json({ session_id: 12, session_token: 'tok-vr', opening: 'Help me' });
    if (url.endsWith('/agent-consult')) return json({ reply: 'Staff Nurse Amina: SpO2 94%', state: { vitals: { spo2: 94 }, status: 'improving' } });
    if (url.endsWith('/prescriptions')) return json({ status: 'administered', state: { vitals: { sbp: 104 }, status: 'improving' } });
    if (url.endsWith('/handover')) return json({ allocated_bed: 'ICU-01', senior_response: 'Approved', state: { vitals: { sbp: 104 }, status: 'improving' } });
    return json({});
  });
  await a.start('respiratory-severe-001');
  const ag = await a.consultAgent('ai_nurse', 'Start oxygen');
  assert.match(ag.reply, /Nurse Amina/);
  assert.equal(a.patientState.vitals.spo2, 94);

  const rx = await a.prescribe('iv-nacl-500', 'Sepsis hypotension');
  assert.equal(rx.status, 'administered');
  assert.equal(a.patientState.vitals.sbp, 104);

  const ho = await a.submitHandover({ from_department: 'resus', to_department: 'icu', situation: 'S', background: 'B', assessment: 'A', recommendation: 'R' });
  assert.equal(ho.allocated_bed, 'ICU-01');
  assert.equal(calls.length, 4);
});

test('resume restores shared Web encounter state into VR adapter', async () => {
  const { a } = make((url) => {
    if (url === '/api/sessions/55/encounter') {
      return json({
        session_id: 55,
        case_id: 'respiratory-severe-001',
        mode: 'practice',
        status: 'active',
        patient: { age: 48, sex: 'adult man', vitals: { spo2: 94, hr: 114, rr: 26, sbp: 104, dbp: 66, temp: 39.1 } },
        state: { simulated: true, vitals: { spo2: 94, hr: 114, rr: 26, sbp: 104, dbp: 66, temp: 39.1 }, status: 'improving', clock: 4.5, done_interventions: ['oxygen', 'fluids'] },
        dialogue: [{ role: 'patient', content: 'Please help me breathe.' }, { role: 'student', content: 'Starting oxygen.' }, { role: 'patient', content: 'The oxygen mask is helping.' }],
        examination_findings: [{ action: 'auscultate:right_lower', finding: 'Crackles over right lower chest.' }],
        investigations: [{ test_id: 'fbc', name: 'FBC', result: 'WBC 18.6' }],
      });
    }
    return json({});
  });
  const snap = await a.resume(55);
  assert.equal(a.active, true);
  assert.equal(snap.session_id, 55);
  assert.deepEqual(a.completedInterventions, ['oxygen', 'fluids']);
  assert.equal(a.patientState.vitals.spo2, 94);
  assert.equal(a.transcript.length, 3);
  assert.equal(a.examinationFindings.length, 1);
  assert.equal(a.results.length, 1);
});

test('Stage 2 VR adapter methods: submitClinicalNote, administerPrescription, acknowledgeInvestigation, getWorkflowState', async () => {
  const { a, calls } = make((url) => {
    if (url === '/api/sessions') return json({ session_id: 21, session_token: 'tok-21', opening: 'Help' });
    if (url === '/api/sessions/21/notes') return json({ note_id: 'note-1', note_type: 'doctor_soap_note' });
    if (url === '/api/sessions/21/prescriptions/rx-1/administer') return json({ status: 'administered', state: { vitals: { spo2: 94 }, status: 'improving' } });
    if (url === '/api/sessions/21/investigation-orders/inv-1/acknowledge') return json({ order_id: 'inv-1', status: 'clinically_reviewed' });
    if (url === '/api/sessions/21/workflow') return json({ completed_stages_count: 10, total_stages_count: 15 });
    return json({});
  });
  await a.start('respiratory-severe-001');
  const note = await a.submitClinicalNote({ note_type: 'doctor_soap_note', subjective: 'S', objective: 'O', assessment: 'A', plan: 'P' });
  assert.equal(note.note_id, 'note-1');
  const emar = await a.administerPrescription('rx-1');
  assert.equal(emar.status, 'administered');
  assert.equal(a.patientState.vitals.spo2, 94);
  const ack = await a.acknowledgeInvestigation('inv-1');
  assert.equal(ack.status, 'clinically_reviewed');
  const wf = await a.getWorkflowState();
  assert.equal(wf.total_stages_count, 15);
  assert.equal(calls.length, 5);
});

test('Stage 4 VR adapter methods: getOsceStations, evaluateOsce, getSessionReplay, getEducatorAnalytics, reviewOsceEvaluation, getStudentPortfolio', async () => {
  const { a, calls } = make((url) => {
    if (url === '/api/osce/stations') return json({ stations: [{ station_id: 'osce-resus-001', title: 'Resus' }] });
    if (url === '/api/sessions') return json({ session_id: 33, session_token: 'tok-33', opening: 'Help' });
    if (url === '/api/sessions/33/osce-evaluate') return json({ evaluation_id: 'eval-33', total_score: 85, pass_status: 'pass' });
    if (url === '/api/sessions/33/replay') return json({ session_id: 33, total_steps: 8, timeline: [{ step_number: 1, title: 'Triage' }] });
    if (url === '/api/educator/analytics') return json({ total_evaluations: 12, pass_rate_percentage: 83.3 });
    if (url === '/api/educator/evaluations/eval-33/review') return json({ evaluation_id: 'eval-33', is_certified: true, faculty_reviewer_name: 'Dr. Prof' });
    if (url.startsWith('/api/student/portfolio')) return json({ learner_name: 'Candidate Dr A', total_osce_encounters: 4 });
    return json({});
  });

  const st = await a.getOsceStations();
  assert.equal(st.stations.length, 1);

  await a.start('respiratory-severe-001');
  const ev = await a.evaluateOsce('osce-resus-001');
  assert.equal(ev.evaluation_id, 'eval-33');
  assert.equal(ev.pass_status, 'pass');

  const replay = await a.getSessionReplay();
  assert.equal(replay.total_steps, 8);

  const analytics = await a.getEducatorAnalytics();
  assert.equal(analytics.pass_rate_percentage, 83.3);

  const reviewed = await a.reviewOsceEvaluation('eval-33', { facultyReviewerName: 'Dr. Prof', facultyNotes: 'Approved' });
  assert.equal(reviewed.is_certified, true);

  const portfolio = await a.getStudentPortfolio('Candidate Dr A');
  assert.equal(portfolio.total_osce_encounters, 4);
});

test('Stage 5 VR adapter methods: SSO lookup, config, login, audit logs, verify chain, and institutions', async () => {
  const { a, calls } = make((url, opts) => {
    if (url.startsWith('/api/auth/sso/lookup')) return json({ sso_enabled: true, institution_id: 'inst-univ-01', idp_type: 'oidc' });
    if (url === '/api/auth/sso/config/inst-univ-01') return json({ institution_id: 'inst-univ-01', issuer: 'https://idp.univ.edu', is_active: 1 });
    if (url === '/api/auth/sso/login') return json({ authorization_url: 'https://idp.univ.edu/auth', state_token: 'st-xyz' });
    if (url === '/api/auth/sso/callback') return json({ access_token: 'sso-tok-99', user: { user_id: 'u-99', email: 's@univ.edu' } });
    if (url.startsWith('/api/audit/logs')) return json({ total: 15, events: [{ event_id: 'ev-1', action: 'sso:login', department: 'resus' }] });
    if (url === '/api/audit/verify-chain') return json({ is_valid: true, verified_events_count: 15, chain_head_hash: 'abc123' });
    if (url === '/api/admin/institutions') return json({ institutions: [{ institution_id: 'inst-univ-01', name: 'University Hospital' }] });
    if (url === '/api/admin/institutions/inst-univ-01/usage') return json({ institution_id: 'inst-univ-01', total_users: 24, osce_pass_rate_percent: 88.5 });
    return json({});
  });

  const lookup = await a.lookupSso('student@univ.edu');
  assert.equal(lookup.sso_enabled, true);
  assert.equal(lookup.institution_id, 'inst-univ-01');

  const ssoCfg = await a.getSsoConfig('inst-univ-01');
  assert.equal(ssoCfg.issuer, 'https://idp.univ.edu');

  const loginInit = await a.initiateSsoLogin('inst-univ-01');
  assert.equal(loginInit.state_token, 'st-xyz');

  const callbackRes = await a.completeSsoCallback('st-xyz', 'code-123', { email: 's@univ.edu' });
  assert.equal(callbackRes.access_token, 'sso-tok-99');

  const auditLogs = await a.getAuditLogs({ department: 'resus' });
  assert.equal(auditLogs.total, 15);
  assert.equal(auditLogs.events[0].department, 'resus');

  const chain = await a.verifyAuditChain();
  assert.equal(chain.is_valid, true);
  assert.equal(chain.verified_events_count, 15);

  const insts = await a.getInstitutions();
  assert.equal(insts.institutions.length, 1);

  const usage = await a.getInstitutionUsage('inst-univ-01');
  assert.equal(usage.total_users, 24);
  assert.equal(usage.osce_pass_rate_percent, 88.5);
});

test('Phase 1 Milestone 2 VR adapter methods: getEventLedger and submitEventCorrigendum', async () => {
  const { a } = make((url, opts) => {
    if (url === '/api/sessions') return json({ session_id: 91, session_token: 'tok-91', opening: 'Help', patient: {} });
    if (url === '/api/sessions/91/events') {
      return json({
        session_id: 91,
        events: [{ event_id: 'ev-001', seq: 1, event_type: 'session_started', prev_hash: 'GENESIS', event_hash: 'h1' }],
        verification: { valid: true, event_count: 1, head_hash: 'h1' },
      });
    }
    if (url === '/api/sessions/91/events/ev-001/corrigendum') {
      const body = JSON.parse(opts.body);
      return json({
        corrigendum: { event_id: 'ev-002', seq: 2, event_type: 'corrigendum', corrigendum_of: 'ev-001', payload: body },
        verification: { valid: true, event_count: 2, head_hash: 'h2' },
      });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');
  const ledger = await a.getEventLedger();
  assert.equal(ledger.verification.valid, true);
  assert.equal(ledger.events[0].event_id, 'ev-001');

  await assert.rejects(() => a.submitEventCorrigendum('ev-001', { reason: 'shrt', corrected: { a: 1 } }), /at least 5 characters/);
  const corr = await a.submitEventCorrigendum('ev-001', {
    reason: 'Corrected initial documentation timestamp note',
    corrected: { note: 'Updated onset to 4 days' },
  });
  assert.equal(corr.corrigendum.corrigendum_of, 'ev-001');
  assert.equal(corr.verification.event_count, 2);
});

test('Phase 1 Milestone 3 VR adapter methods: case lifecycle governance and repeatEncounter', async () => {
  const { a } = make((url, opts) => {
    if (url === '/api/sessions') return json({ session_id: 101, session_token: 'tok-101', opening: 'Opening 1', patient: { age: 48 } });
    if (url === '/api/sessions/101/repeat') {
      const b = JSON.parse(opts.body);
      return json({
        session_id: 102,
        repeat_of_session_id: 101,
        variation_seed: b.variation_seed,
        session_token: 'tok-102',
        opening: 'Opening 1',
        patient: { age: 48 },
      });
    }
    if (url === '/api/educator/lifecycle/cases' && opts.method === 'POST') {
      return json({ case_id: 'custom-cap-001', lifecycle_status: 'draft', version: '0.1.0-draft' });
    }
    if (url === '/api/educator/lifecycle/cases/custom-cap-001/submit-review') {
      return json({ case_id: 'custom-cap-001', lifecycle_status: 'clinical_review' });
    }
    if (url === '/api/educator/lifecycle/cases/custom-cap-001/clinical-review') {
      return json({ case_id: 'custom-cap-001', lifecycle_status: 'approved' });
    }
    if (url === '/api/educator/lifecycle/cases/custom-cap-001/publish') {
      return json({ case_id: 'custom-cap-001', lifecycle_status: 'published', version: '1.0.0' });
    }
    if (url === '/api/educator/lifecycle/cases/custom-cap-001/retire') {
      return json({ case_id: 'custom-cap-001', lifecycle_status: 'retired' });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');
  const repeated = await a.repeatEncounter({ variationSeed: 'seed-alpha' });
  assert.equal(repeated.session_id, 102);
  assert.equal(repeated.repeat_of_session_id, 101);
  assert.equal(repeated.variation_seed, 'seed-alpha');
  assert.equal(a.session.session_id, 102);

  const draft = await a.authorLifecycleCase({ id: 'custom-cap-001', title: 'Custom CAP' });
  assert.equal(draft.lifecycle_status, 'draft');
  const inReview = await a.submitCaseForReview('custom-cap-001', 'Ready for review');
  assert.equal(inReview.lifecycle_status, 'clinical_review');
  const approved = await a.reviewLifecycleCase('custom-cap-001', {
    decision: 'approve',
    reviewerQualification: 'MMed Internal Medicine',
    reviewNotes: 'Clinically accurate and guideline-aligned.',
  });
  assert.equal(approved.lifecycle_status, 'approved');
  const pub = await a.publishLifecycleCase('custom-cap-001', 'Published for cohort');
  assert.equal(pub.lifecycle_status, 'published');
  assert.equal(pub.version, '1.0.0');
  const ret = await a.retireLifecycleCase('custom-cap-001', 'Superseded by updated national guideline');
  assert.equal(ret.lifecycle_status, 'retired');
});

test('Phase 1 Milestone 4 VR adapter methods: getHospitalDepartments, getPatientTransfers, and transferPatient', async () => {
  const { a } = make((url, opts) => {
    if (url === '/api/sessions') return json({ session_id: 201, session_token: 'tok-201', opening: 'Help', patient: {} });
    if (url === '/api/hospital/departments') {
      return json({ total: 23, departments: [{ department_id: 'resus', name: 'Emergency Resuscitation Bay' }] });
    }
    if (url === '/api/sessions/201/transfers' && opts.method === 'GET') {
      return json({
        session_id: 201,
        current_location: { department_id: 'icu', room_id: 'ICU Bed 01' },
        department_journey: ['resus', 'radiology', 'resus', 'inpatient_ward', 'icu'],
        total_transfers: 4,
      });
    }
    if (url === '/api/sessions/201/transfers' && opts.method === 'POST') {
      const b = JSON.parse(opts.body);
      return json({
        transfer_id: 'trf-001',
        session_id: 201,
        transfer_seq: 1,
        sending_department: 'resus',
        receiving_department: b.to_department,
        transport_route: ['resus', b.to_department],
        patient_status: { status: 'improving', vitals: { spo2: 94 } },
      });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');
  const depts = await a.getHospitalDepartments();
  assert.equal(depts.total, 23);

  await assert.rejects(() => a.transferPatient({ toDepartment: '', reasonForTransfer: 'Valid reason' }), /receiving department/);
  await assert.rejects(() => a.transferPatient({ toDepartment: 'radiology', reasonForTransfer: 'bad' }), /at least 5 characters/);

  const trf = await a.transferPatient({
    toDepartment: 'radiology',
    reasonForTransfer: 'Transport for urgent portable/suite chest imaging after oxygen stabilization',
  });
  assert.equal(trf.transfer_id, 'trf-001');
  assert.equal(trf.receiving_department, 'radiology');

  const trail = await a.getPatientTransfers();
  assert.equal(trail.total_transfers, 4);
  assert.deepEqual(trail.department_journey, ['resus', 'radiology', 'resus', 'inpatient_ward', 'icu']);
});

test('Phase 3 VR adapter methods: askWithMetadata (emotion, viseme_timeline, language) and getPatientMemory', async () => {
  const { a } = make((url, opts) => {
    if (url === '/api/sessions') return json({ session_id: 301, session_token: 'tok-301', opening: 'Help', patient: {} });
    if (url === '/api/sessions/301/chat' && opts.method === 'POST') {
      const b = JSON.parse(opts.body);
      return json({
        reply: b.language === 'rw' ? 'Nitwa John Smith, muganga.' : 'My name is John Smith, doctor.',
        model: 'deterministic-fallback',
        emotion: 'distressed',
        intent: 'identity',
        disclosure_tier: 'when_asked',
        language: b.language || 'en',
        language_validation_status: b.language === 'rw' ? 'draft_pending_native_clinical_review' : 'validated',
        viseme_timeline: [{ offset_ms: 0, duration_ms: 120, viseme: 'PP', weight: 0.85 }],
        prompt_injection_blocked: false,
        turn_index: 1,
        state: { status: 'unstable', vitals: { spo2: 88 } },
      });
    }
    if (url === '/api/sessions/301/patient-memory' && opts.method === 'GET') {
      return json({
        session_id: 301,
        total_turns: 1,
        disclosed_fact_domains: ['identity'],
        history_coverage_percent: 13,
        current_emotion: 'distressed',
        prompt_injections_blocked: 0,
      });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');
  const turn = await a.askWithMetadata('Witwa nde?', { language: 'rw' });
  assert.equal(turn.language, 'rw');
  assert.equal(turn.language_validation_status, 'draft_pending_native_clinical_review');
  assert.equal(turn.emotion, 'distressed');
  assert.equal(turn.viseme_timeline[0].viseme, 'PP');
  assert.equal(a.lastDialogueTurn.intent, 'identity');

  const mem = await a.getPatientMemory();
  assert.equal(mem.session_id, 301);
  assert.equal(mem.total_turns, 1);
  assert.deepEqual(mem.disclosed_fact_domains, ['identity']);
});

test('Phase 4 Physiology v2 bedside equipment methods: acquireEcg, analyzeAbg, useDefibrillator, and parameterized intervene', async () => {
  const calls = [];
  const { a } = make((url, opts) => {
    calls.push({ url, opts });
    const b = opts?.body ? JSON.parse(opts.body) : {};
    if (url === '/api/sessions' && opts.method === 'POST') {
      return json({ session_id: 401, session_token: 'tok-401', mode: 'practice', opening: 'Help me.' });
    }
    if (url === '/api/sessions/401/intervene' && opts.method === 'POST') {
      return json({
        action: b.action,
        label: 'Start supplemental oxygen',
        already: false,
        params: b.params || {},
        state: {
          simulated: true,
          status: 'improving',
          vitals: { spo2: 95, rr: 24, hr: 104, sbp: 110, dbp: 70, temp: 37.8 },
          extended_physiology: { fio2: 0.81, map_mmhg: 83, gcs: 15, avpu: 'Alert', crt_seconds: 1.6, rhythm: 'sinus_tachycardia' },
        },
      });
    }
    if (url === '/api/sessions/401/devices/ecg' && opts.method === 'POST') {
      return json({
        device: '12_lead_ecg',
        result: {
          lead_mode: b.lead_mode || '12_lead_diagnostic',
          rate_bpm: 104,
          rhythm: 'Sinus tachycardia',
          axis: 'Rightward axis (+95°)',
          clinical_interpretation: 'Sinus tachycardia (104 bpm) with P-pulmonale secondary to severe hypoxic pneumonia/sepsis; no acute coronary occlusion.',
          urgent_action_indicated: false,
        },
        state: { status: 'improving', vitals: { hr: 104 } },
      });
    }
    if (url === '/api/sessions/401/devices/abg' && opts.method === 'POST') {
      return json({
        device: 'abg_analyzer',
        result: {
          sample_type: b.sample_type || 'arterial',
          ph: 7.39,
          paco2_mmhg: 33.0,
          pao2_mmhg: 81.0,
          hco3_mmol_l: 21.0,
          base_excess_mmol_l: -3.1,
          lactate_mmol_l: 2.1,
          pao2_fio2_ratio: 100,
          primary_disorder: 'Type 1 hypoxaemic respiratory failure with mild lactic acidosis and respiratory alkalosis',
        },
        state: { status: 'improving' },
      });
    }
    if (url === '/api/sessions/401/devices/defibrillator' && opts.method === 'POST') {
      if (b.action === 'deliver_shock') {
        const err = new Error('ALS Safety Block: Delivering a shock is contraindicated in conscious perfusing rhythm.');
        err.status = 409;
        throw err;
      }
      return json({
        device: 'biphasic_defibrillator',
        result: {
          action: b.action,
          detected_rhythm: 'sinus_tachycardia',
          shock_advised: false,
          message: 'No shock advised — patient is in sinus_tachycardia with palpable pulse.',
        },
        state: { status: 'improving' },
      });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');

  // 1. Parameterized intervention
  const intv = await a.intervene('oxygen', { flow_l_min: 15, device: 'non_rebreather' });
  assert.equal(intv.action, 'oxygen');
  assert.equal(intv.params.flow_l_min, 15);
  assert.equal(a.patientState.extended_physiology.fio2, 0.81);

  // 2. ECG acquisition
  const ecg = await a.acquireEcg('12_lead_diagnostic');
  assert.equal(ecg.device, '12_lead_ecg');
  assert.equal(ecg.result.rate_bpm, 104);
  assert.match(ecg.result.clinical_interpretation, /P-pulmonale/);

  // 3. ABG analysis
  const abg = await a.analyzeAbg('arterial');
  assert.equal(abg.device, 'abg_analyzer');
  assert.equal(abg.result.ph, 7.39);
  assert.equal(abg.result.paco2_mmhg, 33.0);

  // 4. Defibrillator rhythm analysis (safe)
  const defib = await a.useDefibrillator('analyze_rhythm');
  assert.equal(defib.result.shock_advised, false);

  // 5. Defibrillator shock attempt (rejected by safety rule with 409)
  await assert.rejects(
    () => a.useDefibrillator('deliver_shock', 200, false),
    (err) => {
      assert.equal(err.status, 409);
      assert.match(err.message, /ALS Safety Block/);
      return true;
    }
  );
});

test('Phase 5 hospital workflow queues and catalogue methods invoke backend endpoints', async () => {
  const { a, calls } = make((url, opts) => {
    const b = opts.body && typeof opts.body === 'string' ? JSON.parse(opts.body) : opts.body;
    if (url === '/api/hospital/queue/investigations') {
      return json({
        total_pending: 2,
        orders: [
          { order_id: 'ord-101', test_key: 'fbc', status: 'pending' },
          { order_id: 'ord-102', test_key: 'cxr', status: 'in_progress' },
        ],
      });
    }
    if (url === '/api/hospital/queue/investigations/ord-101/process' && opts.method === 'POST') {
      return json({
        success: true,
        order_id: 'ord-101',
        status: 'reported',
        interpretation: b?.interpretation || 'Processed',
        is_critical: b?.is_critical || false,
      });
    }
    if (url === '/api/hospital/queue/prescriptions') {
      return json({
        total_pending: 1,
        prescriptions: [
          { prescription_id: 'rx-201', medication: 'ceftriaxone', status: 'pending_verification' },
        ],
      });
    }
    if (url === '/api/hospital/queue/prescriptions/rx-201/verify' && opts.method === 'POST') {
      return json({
        success: true,
        prescription_id: 'rx-201',
        status: 'verified',
        action: b?.action || 'verify',
        pharmacist_note: b?.pharmacist_note || 'Approved',
      });
    }
    if (url === '/api/hospital/overview') {
      return json({ total_departments: 23, total_beds: 120, occupied_beds: 45 });
    }
    if (url === '/api/hospital/dashboard') {
      return json({ total_admitted: 45, census_by_department: { resus: 2, icu: 6 } });
    }
    if (url === '/api/hospital/beds') {
      return json({ beds: [{ bed_id: 'icu-01', department: 'icu', status: 'occupied' }] });
    }
    if (url === '/api/hospital/investigations/catalogue') {
      return json({ tests: [{ key: 'fbc', name: 'Full Blood Count', category: 'haematology' }] });
    }
    if (url === '/api/hospital/pharmacy/catalogue') {
      return json({ medications: [{ id: 'ceftriaxone', name: 'Ceftriaxone IV', category: 'antibiotic' }] });
    }
    return json({});
  });

  // 1. Investigation queue
  const invQueue = await a.getInvestigationQueue();
  assert.equal(invQueue.total_pending, 2);
  assert.equal(invQueue.orders[0].order_id, 'ord-101');

  // 2. Process diagnostic order
  const procRes = await a.processDiagnosticOrder('ord-101', {
    interpretation: 'Neutrophilia with toxic granulations',
    isCritical: false,
  });
  assert.equal(procRes.success, true);
  assert.equal(procRes.status, 'reported');
  assert.match(procRes.interpretation, /Neutrophilia/);

  // 3. Prescription verification queue
  const rxQueue = await a.getPrescriptionQueue();
  assert.equal(rxQueue.total_pending, 1);

  // 4. Verify prescription queue item
  const rxVerif = await a.verifyPrescriptionQueueItem('rx-201', {
    action: 'verify',
    pharmacistNote: 'Dose reconciled against renal function.',
  });
  assert.equal(rxVerif.success, true);
  assert.equal(rxVerif.status, 'verified');
  assert.match(rxVerif.pharmacist_note, /renal function/);

  // 5. Hospital overview and census
  const overview = await a.getHospitalOverview();
  assert.equal(overview.total_departments, 23);

  const census = await a.getHospitalCensus();
  assert.equal(census.total_admitted, 45);

  const beds = await a.getHospitalBeds();
  assert.equal(beds.beds.length, 1);

  // 6. Catalogues
  const invCat = await a.getInvestigationCatalogue();
  assert.equal(invCat.tests[0].key, 'fbc');

  const rxCat = await a.getPharmacyCatalogue();
  assert.equal(rxCat.medications[0].id, 'ceftriaxone');
});

test('Phase 6 OSCE evidence-based rubric and educator portfolio exports invoke backend endpoints', async () => {
  const { a, calls } = make((url, opts) => {
    const b = opts.body && typeof opts.body === 'string' ? JSON.parse(opts.body) : opts.body;
    if (url === '/api/sessions') {
      return json({ session_id: 88, session_token: 'tok-osce', opening: 'Help' });
    }
    if (url === '/api/osce/stations') {
      return json({ stations: [{ station_id: 'osce-resus-001', title: 'Acute Dyspnoea & Sepsis' }] });
    }
    if (url === '/api/osce/stations/osce-resus-001') {
      return json({ station_id: 'osce-resus-001', pass_mark: 70, time_allowed_minutes: 15 });
    }
    if (url === '/api/sessions/88/osce-evaluate' && opts.method === 'POST') {
      return json({
        evaluation_id: 'eval-abc123',
        session_id: 88,
        station_id: b.station_id || 'osce-resus-001',
        total_score: 82.0,
        percentage: 82.0,
        pass_status: 'pass',
        critical_fail: false,
        verification_hash: 'hash-abc-sha256',
        evidence_timeline: [{ domain: 'acute_stabilization', item: 'oxygen', status: 'observed' }],
      });
    }
    if (url === '/api/sessions/88/osce-evaluation') {
      return json({
        evaluation_id: 'eval-abc123',
        session_id: 88,
        total_score: 82.0,
        pass_status: 'pass',
      });
    }
    if (url === '/api/educator/evaluations/eval-abc123/review' && opts.method === 'POST') {
      return json({
        evaluation_id: 'eval-abc123',
        faculty_reviewer_name: b.faculty_reviewer_name,
        is_certified: b.is_certified,
        certifying_faculty_qualification: b.reviewer_qualification,
        verification_hash: 'hash-reviewed-sha256',
      });
    }
    if (url === '/api/student/portfolio?learner=Jane%20Doe') {
      return json({
        learner_name: 'Jane Doe',
        total_osce_encounters: 3,
        pass_rate_percentage: 100.0,
        radar_profile: [{ domain_id: 'communication', score_percentage: 85 }],
      });
    }
    if (url === '/api/student/portfolio/export?learner=Jane%20Doe') {
      return json({
        export_metadata: {
          document_type: 'Official Virtual Clinical Simulation Portfolio',
          transcript_verification_digest: 'digest-sha256',
        },
        student_profile: { learner_name: 'Jane Doe', overall_pass_rate: 100.0 },
      });
    }
    if (url === '/api/educator/evaluations/eval-abc123/export') {
      return json({
        document_type: 'Educational OSCE Simulation Assessment Record (Not Clinical Competency Certification)',
        is_clinical_competency_certification: false,
        evaluation_id: 'eval-abc123',
        tamper_evident_seal: { algorithm: 'SHA-256', verification_hash: 'hash-reviewed-sha256', status: 'verified' },
      });
    }
    if (url === '/api/educator/analytics') {
      return json({
        total_evaluations: 12,
        total_learners: 5,
        pass_rate_percentage: 83.3,
        domain_competencies: [{ domain_id: 'acute_stabilization', average_percentage: 78.5 }],
      });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');

  // 1. Stations
  const stations = await a.getOsceStations();
  assert.equal(stations.stations[0].station_id, 'osce-resus-001');

  const station = await a.getOsceStation('osce-resus-001');
  assert.equal(station.pass_mark, 70);

  // 2. Evaluate OSCE
  const evalRes = await a.evaluateOsce('osce-resus-001', 'ai_examiner');
  assert.equal(evalRes.evaluation_id, 'eval-abc123');
  assert.equal(evalRes.pass_status, 'pass');
  assert.equal(evalRes.critical_fail, false);
  assert.equal(evalRes.verification_hash, 'hash-abc-sha256');

  // 3. Get Session OSCE Evaluation
  const sessEval = await a.getSessionOsceEvaluation();
  assert.equal(sessEval.evaluation_id, 'eval-abc123');

  // 4. Review and Certify Evaluation
  const reviewRes = await a.reviewOsceEvaluation('eval-abc123', {
    facultyReviewerName: 'Dr. Jane Smith',
    facultyNotes: 'Excellent resuscitation and clear SBAR handover.',
    adjustedScores: { communication: 20 },
    isCertified: true,
    reviewerQualification: 'MBChB, FRCP, Senior Clinical Educator',
  });
  assert.equal(reviewRes.is_certified, true);
  assert.equal(reviewRes.certifying_faculty_qualification, 'MBChB, FRCP, Senior Clinical Educator');
  assert.equal(reviewRes.verification_hash, 'hash-reviewed-sha256');

  // 5. Student Portfolio
  const port = await a.getStudentPortfolio('Jane Doe');
  assert.equal(port.total_osce_encounters, 3);
  assert.equal(port.pass_rate_percentage, 100.0);

  // 6. Export Portfolio
  const portExport = await a.exportStudentPortfolio('Jane Doe');
  assert.equal(portExport.export_metadata.document_type, 'Official Virtual Clinical Simulation Portfolio');
  assert.equal(portExport.export_metadata.transcript_verification_digest, 'digest-sha256');

  // 7. Export Assessment Record
  const certExport = await a.exportEvaluationCertificate('eval-abc123');
  assert.equal(certExport.document_type, 'Educational OSCE Simulation Assessment Record (Not Clinical Competency Certification)');
  assert.equal(certExport.is_clinical_competency_certification, false);
  assert.equal(certExport.tamper_evident_seal.status, 'verified');

  // 8. Educator Analytics
  const analytics = await a.getEducatorAnalytics();
  assert.equal(analytics.total_evaluations, 12);
  assert.equal(analytics.pass_rate_percentage, 83.3);
});

test('ClinicalAdapter multiplayer encounter: ticket, presence roster, event sync and actions (Phase 7 / TD-08)', async () => {
  const sentFrames = [];
  class MockWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 1; // OPEN
      this.sent = sentFrames;
      setTimeout(() => {
        if (this.onopen) this.onopen({});
      }, 0);
    }
    send(str) {
      this.sent.push(JSON.parse(str));
    }
    close() {
      this.readyState = 3; // CLOSED
      if (this.onclose) this.onclose({});
    }
  }

  const eventsReceived = [];
  const presenceReceived = [];
  const catchupReceived = [];
  const chatsReceived = [];

  const { a } = make(async (url, opts) => {
    if (url === '/api/sessions') {
      return json({ session_id: 88, session_token: 'st-88', opening: 'Patient in respiratory failure' });
    }
    if (url === '/api/sessions/88/ws-ticket') {
      const body = JSON.parse(opts.body);
      return json({
        ticket: 'ticket-xyz-123',
        expires_in: 60,
        room: 'session-88',
        role_claim: body.role_claim,
        websocket_path: '/ws/rooms/session-88',
      });
    }
    if (url === '/api/sessions/88/multiplayer/roster') {
      return json({
        session_id: 88,
        roster: [
          { user_id: 'u-1', display_name: 'Dr. Sarah', encounter_role: 'doctor', online: true },
          { user_id: 'u-2', display_name: 'Nurse Alex', encounter_role: 'triage_nurse', online: true },
        ],
      });
    }
    if (url === '/api/sessions/88/multiplayer/state') {
      return json({
        session_id: 88,
        current_seq: 4,
        state: { vitals: { HR: 110, SpO2: 89 }, done_interventions: ['oxygen'] },
      });
    }
    return json({});
  });

  await a.start('respiratory-severe-001');
  assert.equal(a.session.session_id, 88);

  // 1. Get ticket
  const ticketRes = await a.getMultiplayerTicket(88, 'triage_nurse');
  assert.equal(ticketRes.ticket, 'ticket-xyz-123');
  assert.equal(ticketRes.room, 'session-88');

  // 2. REST Roster and State inspection
  const rosterRes = await a.getMultiplayerRoster(88);
  assert.equal(rosterRes.roster.length, 2);

  const stateRes = await a.getMultiplayerState(88);
  assert.equal(stateRes.current_seq, 4);
  assert.equal(stateRes.state.vitals.SpO2, 89);

  // 3. Connect via WebSocket
  const conn = await a.connectMultiplayer({
    sessionId: 88,
    roleClaim: 'triage_nurse',
    lastSeq: 2,
    wsFactory: (url) => new MockWebSocket(url),
    onEvent: (ev) => eventsReceived.push(ev),
    onPresence: (p) => presenceReceived.push(p),
    onCatchup: (c) => catchupReceived.push(c),
    onChat: (ch) => chatsReceived.push(ch),
  });

  assert.ok(conn.socket);
  assert.ok(conn.socket.url.includes('session-88'));
  assert.ok(conn.socket.url.includes('ticket=ticket-xyz-123'));

  // Simulate server sending "joined"
  conn.socket.onmessage({
    data: JSON.stringify({
      type: 'joined',
      session_id: 88,
      user_id: 'u-2',
      display_name: 'Nurse Alex',
      encounter_role: 'triage_nurse',
      current_seq: 3,
      roster: [
        { user_id: 'u-1', display_name: 'Dr. Sarah', encounter_role: 'doctor' },
        { user_id: 'u-2', display_name: 'Nurse Alex', encounter_role: 'triage_nurse' },
      ],
      state: { vitals: { HR: 115, SpO2: 88 }, done_interventions: [] },
    }),
  });

  assert.equal(a.lastMultiplayerSeq, 3);
  assert.equal(a.multiplayerRoster.length, 2);
  assert.equal(a.patientState.vitals.SpO2, 88);

  // Simulate server broadcasting an "event"
  conn.socket.onmessage({
    data: JSON.stringify({
      type: 'event',
      seq: 4,
      event_type: 'sim_intervene',
      actor: { user_id: 'u-1', display_name: 'Dr. Sarah', role: 'doctor' },
      event: { type: 'sim_intervene', key: 'oxygen' },
      state: { vitals: { HR: 100, SpO2: 95 }, done_interventions: ['oxygen'] },
    }),
  });

  assert.equal(a.lastMultiplayerSeq, 4);
  assert.equal(eventsReceived.length, 1);
  assert.equal(eventsReceived[0].seq, 4);
  assert.equal(a.patientState.vitals.SpO2, 95);

  // Simulate presence update
  conn.socket.onmessage({
    data: JSON.stringify({
      type: 'presence',
      event: 'peer_joined',
      roster: [
        { user_id: 'u-1', display_name: 'Dr. Sarah', encounter_role: 'doctor' },
        { user_id: 'u-2', display_name: 'Nurse Alex', encounter_role: 'triage_nurse' },
        { user_id: 'u-3', display_name: 'Student Sam', encounter_role: 'observer' },
      ],
    }),
  });
  assert.equal(presenceReceived.length, 1);
  assert.equal(a.multiplayerRoster.length, 3);

  // 4. Send action and chat
  a.sendMultiplayerAction('intervene', { action: 'fluids' });
  a.sendMultiplayerChat('IV fluid line connected');
  a.sendMultiplayerPing();
  a.requestMultiplayerCatchup(2);

  assert.equal(sentFrames.length, 4);
  assert.equal(sentFrames[0].type, 'action');
  assert.equal(sentFrames[0].action, 'intervene');
  assert.equal(sentFrames[1].type, 'chat');
  assert.equal(sentFrames[1].text, 'IV fluid line connected');
  assert.equal(sentFrames[2].type, 'ping');
  assert.equal(sentFrames[3].type, 'catchup');
  assert.equal(sentFrames[3].from_seq, 2);

  // 5. Disconnect
  a.disconnectMultiplayer();
  assert.equal(sentFrames[4].type, 'leave');
  assert.equal(a.multiplayerSocket, null);
});

test('WP1 getCurrentUser honors authenticated contract, clears only on 401/403, and preserves session on 5xx/network errors', async () => {
  const s = store();
  const cached = { id: 'u-1', user_id: 'u-1', name: 'Amara', display_name: 'Amara', role: 'medical_student' };
  s.setItem('bcsAccessToken', 'valid-token-1');
  s.setItem('bcsAccount', JSON.stringify(cached));

  // 1. Valid /api/auth/me response with authenticated: true
  const okAdapter = new ClinicalAdapter({
    fetchImpl: async () => json({ authenticated: true, user: cached }, 200),
    storage: s,
  });
  const okUser = await okAdapter.getCurrentUser();
  assert.equal(okUser.user_id, 'u-1');
  assert.equal(s.getItem('bcsAccessToken'), 'valid-token-1');

  // 2. Transient network failure MUST NOT clear saved token
  const netAdapter = new ClinicalAdapter({
    fetchImpl: async () => { throw new TypeError('Failed to fetch'); },
    storage: s,
  });
  const netUser = await netAdapter.getCurrentUser();
  assert.equal(netUser.user_id, 'u-1');
  assert.equal(s.getItem('bcsAccessToken'), 'valid-token-1');

  // 3. Server 503 outage MUST NOT clear saved token
  const outageAdapter = new ClinicalAdapter({
    fetchImpl: async () => json({ detail: 'Service unavailable' }, 503),
    storage: s,
  });
  const outageUser = await outageAdapter.getCurrentUser();
  assert.equal(outageUser.user_id, 'u-1');
  assert.equal(s.getItem('bcsAccessToken'), 'valid-token-1');

  // 4. Explicit 401 MUST clear saved token and cached account
  const unauthAdapter = new ClinicalAdapter({
    fetchImpl: async () => json({ detail: 'Session has expired.' }, 401),
    storage: s,
  });
  const unauthUser = await unauthAdapter.getCurrentUser();
  assert.equal(unauthUser, null);
  assert.equal(s.getItem('bcsAccessToken'), null);
  assert.equal(s.getItem('bcsAccount'), null);
});







