// Adapter between VR scene actions and the existing Bestie Clinical Sim API.
// It holds NO clinical facts: every answer, result, observation and report comes from the backend.
const API = '/api';

export const VR_TESTS = [
  ['pulse-ox', 'Pulse oximetry'],
  ['blood-gas', 'Blood gas'],
  ['fbc', 'Full blood count'],
  ['chest-xray', 'Chest X-ray'],
  ['renal-electrolytes', 'Renal function / electrolytes'],
  ['blood-culture', 'Blood cultures'],
  ['ct-chest', 'CT chest'],
];

export const VR_EXAMINATIONS = [
  ['inspect:general', 'General appearance', 'Look at patient alertness, facial distress, cyanosis and posture'],
  ['inspect:respiratory_effort', 'Respiratory effort', 'Check accessory muscle use, sternocleidomastoid indrawing'],
  ['palpate:radial', 'Palpate radial pulse', 'Feel right radial artery at the wrist for rate, rhythm and volume'],
  ['palpate:carotid', 'Palpate carotid pulse', 'Assess central arterial pulse wave and volume'],
  ['palpate:temperature', 'Forehead core temp', 'Palpate forehead for pyrexia (39.1°C) and diaphoresis'],
  ['palpate:pupils', 'Pupillary penlight test', 'Direct and consensual pupillary light constriction'],
  ['palpate:edema', 'Pre-tibial pitting edema', 'Firm pressure over lower tibia for Grade 2+ pitting'],
  ['palpate:trachea', 'Palpate trachea', 'Check suprasternal notch alignment for deviation'],
  ['palpate:abdomen', 'Palpate abdomen', 'Check for peritoneal guarding, rigidity, and focal tenderness'],
  ['auscultate:aortic', 'Aortic area (2nd R ICS)', '2nd right intercostal space, right sternal border'],
  ['auscultate:pulmonic', 'Pulmonic area (2nd L ICS)', '2nd left intercostal space, left sternal border'],
  ['auscultate:erbs', "Erb's point (3rd L ICS)", '3rd left intercostal space, sternal border'],
  ['auscultate:tricuspid', 'Tricuspid area (4th L ICS)', '4th/5th left lower sternal border'],
  ['auscultate:mitral', 'Mitral apex (5th L ICS MCL)', '5th left intercostal space mid-clavicular line'],
  ['auscultate:right_lower', 'Auscultate right lower base', '6th ICS / right posterolateral base for inspiratory crackles'],
  ['auscultate:left_lower', 'Auscultate left lower base', '6th ICS / left posterolateral base'],
  ['auscultate:post_right_base', 'Posterior right base', 'Coarse late-inspiratory crepitations and bronchophony'],
  ['measure:spo2', 'Pulse oximeter (SpO₂)', 'Attach clip probe to digit and obtain current saturation'],
  ['measure:bp', 'Blood pressure cuff', 'Apply cuff to arm and measure systolic/diastolic BP'],
  ['measure:temp', 'Thermometer', 'Measure core tympanic/oral temperature'],
  ['inspect:burn', 'Inspect burn & soot', 'Assess burn depth, blister fluid, and airway soot contamination'],
  ['inspect:wound', 'Inspect trauma wound', 'Check active bleeding, tissue loss, and hematoma margins'],
  ['inspect:emesis', 'Inspect vomitus', 'Observe bedside basin for coffee-ground, bilious or fresh blood'],
];

export const VR_INTERVENTIONS = [
  ['oxygen', 'Start supplemental oxygen', 'Apply oxygen via mask / cannula per emergency protocol'],
  ['fluids', 'IV 0.9% Normal Saline 500 mL bolus', 'Administer crystalloid fluid resuscitation via 20G cannula'],
  ['antibiotics', 'Administer empiric IV antibiotics', 'Guideline-directed antimicrobial therapy after cultures'],
  ['escalate', 'Call senior help / emergency team', 'Urgent clinical escalation for physiologically unstable patient'],
  ['monitoring', 'Continuous bedside monitoring', 'Attach continuous 3-lead ECG, pulse oximetry and automated NIBP'],
];

export const VR_MANAGEMENT = [
  'ABCDE / systematic initial assessment',
  'Urgent senior help / escalation',
  'Oxygenation and monitoring per local protocol',
  'Repeat observations and reassess response',
  'Referral / transfer with structured handover',
];

export class ClinicalAdapter {
  constructor({ fetchImpl = (...a) => fetch(...a), storage = globalThis.sessionStorage, timeoutMs = 20000 } = {}) {
    this.fetch = fetchImpl;
    this.storage = storage;
    this.timeoutMs = timeoutMs;
    this.session = null;
    this.inflight = new Map();
    this.transcript = [];
    this.results = [];
    this.examinationFindings = [];
    this.completedInterventions = [];
    this.patientState = null;
    this.lastDialogueTurn = null;
    this.multiplayerSocket = null;
    this.multiplayerRole = null;
    this.multiplayerRoster = [];
    this.lastMultiplayerSeq = 0;
    this.multiplayerCallbacks = {};
  }

  _headers() {
    const s = this.storage;
    const get = (k) => (s && s.getItem(k)) || '';
    const access = get('bcsAccessToken'), st = get('bcsSessionToken');
    return {
      'Content-Type': 'application/json',
      ...(access ? { Authorization: `Bearer ${access}` } : {}),
      ...(st ? { 'X-Session-Token': st } : {}),
    };
  }

  async getCurrentUser() {
    const access = (this.storage && this.storage.getItem('bcsAccessToken')) || '';
    if (!access) return null;
    try {
      const data = await this._request('/auth/me');
      if (data?.authenticated && data?.user) {
        if (this.storage) {
          this.storage.setItem('bcsAccount', JSON.stringify(data.user));
        }
        return data.user;
      }
      if (this.storage) {
        this.storage.removeItem('bcsAccessToken');
        this.storage.removeItem('bcsAccount');
      }
      return null;
    } catch (err) {
      if (err?.status === 401 || err?.status === 403) {
        if (this.storage) {
          this.storage.removeItem('bcsAccessToken');
          this.storage.removeItem('bcsAccount');
        }
        return null;
      }
      // Preserve saved session on transient network failure or 5xx outage.
      try {
        const cached = this.storage && this.storage.getItem('bcsAccount');
        if (cached) return JSON.parse(cached);
      } catch { /* ignore malformed cache */ }
      return null;
    }
  }

  async _request(path, opts = {}) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), this.timeoutMs);
    try {
      const r = await this.fetch(API + path, { ...opts, headers: { ...this._headers(), ...(opts.headers || {}) }, signal: ctrl.signal });
      if (!r.ok) {
        let m = `Request failed (${r.status})`;
        try { m = (await r.json()).detail || m; } catch { /* keep default */ }
        const e = new Error(m); e.status = r.status; throw e;
      }
      return await r.json();
    } catch (e) {
      if (e.name === 'AbortError') { const t = new Error('The server took too long to respond. Please retry.'); t.retryable = true; throw t; }
      if (e.status === undefined) e.retryable = true; // network failure
      throw e;
    } finally { clearTimeout(timer); }
  }

  // Collapse duplicate identical requests (e.g. double trigger pulls) into one call.
  _dedupe(key, fn) {
    if (this.inflight.has(key)) return this.inflight.get(key);
    const p = fn().finally(() => this.inflight.delete(key));
    this.inflight.set(key, p);
    return p;
  }

  async start(caseId, learner = 'Student') {
    const d = await this._request('/sessions', { method: 'POST', body: JSON.stringify({ learner, case_id: caseId, mode: 'practice' }) });
    this.storage?.setItem('bcsSessionToken', d.session_token || '');
    this.storage?.setItem('bcsSessionId', String(d.session_id || ''));
    this.session = d;
    this.transcript = [{ role: 'patient', content: d.opening }];
    this.results = [];
    this.examinationFindings = [];
    this.completedInterventions = [];
    this.patientState = null;
    return d;
  }

  async resume(sessionId) {
    const d = await this._request(`/sessions/${sessionId}/encounter`, { method: 'GET' });
    this.session = { session_id: d.session_id, case_id: d.case_id, mode: d.mode, patient: d.patient, opening: d.dialogue?.[0]?.content || '' };
    this.storage?.setItem('bcsSessionId', String(d.session_id));
    this.transcript = d.dialogue || [];
    this.results = d.investigations || [];
    this.examinationFindings = d.examination_findings || [];
    this.completedInterventions = d.state?.done_interventions || [];
    this.patientState = d.state || null;
    return d;
  }

  get active() { return !!this.session; }

  async ask(text, options = {}) {
    const turn = await this.askWithMetadata(text, options);
    return turn.reply;
  }

  async askWithMetadata(text, { language = 'en' } = {}) {
    const message = String(text || '').trim();
    if (!message) throw new Error('Nothing to send.');
    this._need();
    const payload = language && language !== 'en' ? { message, language } : { message };
    return this._dedupe(`chat:${language}:${message}`, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/chat`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      this.transcript.push({ role: 'student', content: message }, { role: 'patient', content: d.reply });
      if (d.state) this.patientState = d.state;
      this.lastDialogueTurn = d;
      return d;
    });
  }

  async getPatientMemory(sessionId = null) {
    const sid = sessionId ?? this.session?.session_id;
    if (!sid) throw new Error('No active encounter. Start a case first.');
    return this._request(`/sessions/${sid}/patient-memory`, { method: 'GET' });
  }

  async order(testId, indication) {
    this._need();
    if (!indication || indication.trim().length < 3) throw new Error('A clinical indication is required.');
    return this._dedupe('inv:' + testId, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/investigations`, { method: 'POST', body: JSON.stringify({ test_id: testId, indication }) });
      this.results.push(d);
      return d;
    });
  }

  async examine(actionKey) {
    this._need();
    if (!actionKey || !actionKey.trim()) throw new Error('Examination action key is required.');
    return this._dedupe('exam:' + actionKey, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/examine`, { method: 'POST', body: JSON.stringify({ action: actionKey }) });
      this.examinationFindings.push(d);
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async intervene(actionKey, params = {}) {
    this._need();
    if (!actionKey || !actionKey.trim()) throw new Error('Intervention action key is required.');
    const paramKey = params && Object.keys(params).length > 0 ? JSON.stringify(params) : '';
    return this._dedupe(`intervene:${actionKey}:${paramKey}`, async () => {
      const payload = { action: actionKey };
      if (params && typeof params === 'object' && Object.keys(params).length > 0) {
        payload.params = params;
      }
      const d = await this._request(`/sessions/${this.session.session_id}/intervene`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      if (!this.completedInterventions.includes(actionKey)) {
        this.completedInterventions.push(actionKey);
      }
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async acquireEcg(leadMode = '12_lead_diagnostic') {
    this._need();
    return this._dedupe(`device:ecg:${leadMode}`, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/devices/ecg`, {
        method: 'POST',
        body: JSON.stringify({ lead_mode: leadMode }),
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async analyzeAbg(sampleType = 'arterial') {
    this._need();
    return this._dedupe(`device:abg:${sampleType}`, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/devices/abg`, {
        method: 'POST',
        body: JSON.stringify({ sample_type: sampleType }),
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async useDefibrillator(action, energyJoules = 150, synchronized = false) {
    this._need();
    if (!action || !action.trim()) throw new Error('Defibrillator action is required.');
    return this._dedupe(`device:defib:${action}:${energyJoules}:${synchronized}`, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/devices/defibrillator`, {
        method: 'POST',
        body: JSON.stringify({
          action: action.trim(),
          energy_joules: energyJoules,
          synchronized: !!synchronized,
        }),
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async getState() {
    this._need();
    const d = await this._request(`/sessions/${this.session.session_id}/state`, { method: 'GET' });
    if (d.simulated) this.patientState = d;
    return d;
  }

  async consultAgent(agentId, message, toolCall = null, toolArgs = {}) {
    this._need();
    return this._dedupe(`agent:${agentId}:${message}`, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/agent-consult`, {
        method: 'POST',
        body: JSON.stringify({ agent_id: agentId, message, tool_call: toolCall, tool_args: toolArgs }),
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async prescribe(medId, indication, dose = null, route = null) {
    this._need();
    return this._dedupe(`rx:${medId}`, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/prescriptions`, {
        method: 'POST',
        body: JSON.stringify({ med_id: medId, indication, dose, route, auto_administer: true }),
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async submitHandover(payload) {
    this._need();
    return this._dedupe('handover:' + (payload.to_department || 'icu'), async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/handover`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async submitClinicalNote(payload) {
    this._need();
    return this._dedupe('note:' + (payload.note_type || 'doctor_soap_note') + ':' + (payload.assessment || ''), async () => {
      return await this._request(`/sessions/${this.session.session_id}/notes`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    });
  }

  async administerPrescription(prescriptionId) {
    this._need();
    return this._dedupe('emar:' + prescriptionId, async () => {
      const d = await this._request(`/sessions/${this.session.session_id}/prescriptions/${prescriptionId}/administer`, {
        method: 'POST',
      });
      if (d.state) this.patientState = d.state;
      return d;
    });
  }

  async acknowledgeInvestigation(orderId) {
    this._need();
    return this._dedupe('ack-inv:' + orderId, async () => {
      return await this._request(`/sessions/${this.session.session_id}/investigation-orders/${orderId}/acknowledge`, {
        method: 'POST',
      });
    });
  }

  async getWorkflowState() {
    this._need();
    return await this._request(`/sessions/${this.session.session_id}/workflow`, { method: 'GET' });
  }

  async getOsceStations() {
    return await this._request('/osce/stations', { method: 'GET' });
  }

  async getOsceStation(stationId) {
    return await this._request(`/osce/stations/${encodeURIComponent(stationId)}`, { method: 'GET' });
  }

  async evaluateOsce(stationId = null, evaluatorRole = 'ai_examiner') {
    this._need();
    return this._dedupe('osce-eval:' + this.session.session_id, async () => {
      return await this._request(`/sessions/${this.session.session_id}/osce-evaluate`, {
        method: 'POST',
        body: JSON.stringify({ station_id: stationId, evaluator_role: evaluatorRole }),
      });
    });
  }

  async getSessionOsceEvaluation(sessionId = null) {
    const sid = sessionId || (this.session && this.session.session_id);
    if (!sid) throw new Error('No session ID provided.');
    return await this._request(`/sessions/${sid}/osce-evaluation`, { method: 'GET' });
  }

  async getSessionReplay(sessionId = null) {
    const sid = sessionId || (this.session && this.session.session_id);
    if (!sid) throw new Error('No session ID provided.');
    return await this._request(`/sessions/${sid}/replay`, { method: 'GET' });
  }

  async getEducatorAnalytics() {
    return await this._request('/educator/analytics', { method: 'GET' });
  }

  async reviewOsceEvaluation(evaluationId, { facultyReviewerName, facultyNotes, adjustedScores = {}, isCertified = true, reviewerQualification = null }) {
    return await this._request(`/educator/evaluations/${encodeURIComponent(evaluationId)}/review`, {
      method: 'POST',
      body: JSON.stringify({
        faculty_reviewer_name: facultyReviewerName,
        faculty_notes: facultyNotes,
        adjusted_scores: adjustedScores,
        is_certified: isCertified,
        reviewer_qualification: reviewerQualification,
      }),
    });
  }

  async getStudentPortfolio(learner = null) {
    const q = learner ? `?learner=${encodeURIComponent(learner)}` : '';
    return await this._request(`/student/portfolio${q}`, { method: 'GET' });
  }

  async exportStudentPortfolio(learner = null) {
    const q = learner ? `?learner=${encodeURIComponent(learner)}` : '';
    return await this._request(`/student/portfolio/export${q}`, { method: 'GET' });
  }

  async exportEvaluationCertificate(evaluationId) {
    return await this._request(`/educator/evaluations/${encodeURIComponent(evaluationId)}/export`, { method: 'GET' });
  }

  // --- Stage 5: Enterprise SSO, Audit Logs, and Multi-Tenancy ---

  async lookupSso(email) {
    return await this._request(`/auth/sso/lookup?email=${encodeURIComponent(email)}`, { method: 'GET' });
  }

  async getSsoConfig(institutionId) {
    return await this._request(`/auth/sso/config/${encodeURIComponent(institutionId)}`, { method: 'GET' });
  }

  async initiateSsoLogin(institutionId, redirectUri = 'https://bestie-clinical-sim.edu/auth/callback') {
    return await this._request('/auth/sso/login', {
      method: 'POST',
      body: JSON.stringify({ institution_id: institutionId, redirect_uri: redirectUri }),
    });
  }

  async completeSsoCallback(stateToken, code = null, claims = null) {
    return await this._request('/auth/sso/callback', {
      method: 'POST',
      body: JSON.stringify({ state_token: stateToken, code, assertion_claims: claims }),
    });
  }

  async getAuditLogs(params = {}) {
    const qs = new URLSearchParams(params).toString();
    return await this._request(`/audit/logs${qs ? '?' + qs : ''}`, { method: 'GET' });
  }

  async verifyAuditChain() {
    return await this._request('/audit/verify-chain', { method: 'GET' });
  }

  async getInstitutions() {
    return await this._request('/admin/institutions', { method: 'GET' });
  }

  async getInstitutionUsage(institutionId) {
    return await this._request(`/admin/institutions/${encodeURIComponent(institutionId)}/usage`, { method: 'GET' });
  }

  async getEventLedger(sessionId = null) {
    const sid = sessionId || (this._need(), this.session.session_id);
    return await this._request(`/sessions/${sid}/events`, { method: 'GET' });
  }

  async submitEventCorrigendum(eventId, { reason, corrected }) {
    this._need();
    if (!eventId || !String(eventId).trim()) throw new Error('Target event ID is required for corrigendum.');
    if (!reason || String(reason).trim().length < 5) throw new Error('Corrigendum reason must be at least 5 characters.');
    if (!corrected || typeof corrected !== 'object' || Object.keys(corrected).length === 0) {
      throw new Error('Corrigendum requires a non-empty corrected payload.');
    }
    return await this._request(`/sessions/${this.session.session_id}/events/${encodeURIComponent(eventId)}/corrigendum`, {
      method: 'POST',
      body: JSON.stringify({ reason: String(reason).trim(), corrected }),
    });
  }

  async repeatEncounter({ variationSeed = null } = {}) {
    this._need();
    const s = await this._request(`/sessions/${this.session.session_id}/repeat`, {
      method: 'POST',
      body: JSON.stringify({ variation_seed: variationSeed }),
    });
    this.session = s;
    if (s.session_token) this.storage?.setItem('bcsSessionToken', s.session_token);
    this.transcript = [{ role: 'patient', text: s.opening }];
    this.results = [];
    this.examinationFindings = [];
    this.completedInterventions = [];
    this.patientState = s.patient || null;
    return s;
  }

  async listLifecycleCases() {
    return await this._request('/educator/lifecycle/cases', { method: 'GET' });
  }

  async authorLifecycleCase(casePayload, changeNotes = '') {
    return await this._request('/educator/lifecycle/cases', {
      method: 'POST',
      body: JSON.stringify({ case: casePayload, change_notes: changeNotes }),
    });
  }

  async submitCaseForReview(caseId, submissionNotes = '') {
    return await this._request(`/educator/lifecycle/cases/${encodeURIComponent(caseId)}/submit-review`, {
      method: 'POST',
      body: JSON.stringify({ submission_notes: submissionNotes }),
    });
  }

  async reviewLifecycleCase(caseId, { decision = 'approve', reviewerQualification, reviewNotes, reviewExpiryDate = null }) {
    return await this._request(`/educator/lifecycle/cases/${encodeURIComponent(caseId)}/clinical-review`, {
      method: 'POST',
      body: JSON.stringify({
        decision,
        reviewer_qualification: reviewerQualification,
        review_notes: reviewNotes,
        review_expiry_date: reviewExpiryDate,
      }),
    });
  }

  async publishLifecycleCase(caseId, publicationNotes = '') {
    return await this._request(`/educator/lifecycle/cases/${encodeURIComponent(caseId)}/publish`, {
      method: 'POST',
      body: JSON.stringify({ publication_notes: publicationNotes }),
    });
  }

  async retireLifecycleCase(caseId, retirementReason) {
    return await this._request(`/educator/lifecycle/cases/${encodeURIComponent(caseId)}/retire`, {
      method: 'POST',
      body: JSON.stringify({ retirement_reason: retirementReason }),
    });
  }

  async getHospitalDepartments() {
    return await this._request('/hospital/departments', { method: 'GET' });
  }

  async getPatientTransfers(sessionId = null) {
    const sid = sessionId || (this._need(), this.session.session_id);
    return await this._request(`/sessions/${sid}/transfers`, { method: 'GET' });
  }

  async transferPatient({
    toDepartment,
    reasonForTransfer,
    roomId = null,
    targetBedId = null,
    handoverId = null,
    sbar = null,
    receivingRole = 'receiving_team',
  }) {
    this._need();
    if (!toDepartment || !String(toDepartment).trim()) {
      throw new Error('Target receiving department is required.');
    }
    if (!reasonForTransfer || String(reasonForTransfer).trim().length < 5) {
      throw new Error('Reason for transfer must be at least 5 characters.');
    }
    const res = await this._request(`/sessions/${this.session.session_id}/transfers`, {
      method: 'POST',
      body: JSON.stringify({
        to_department: String(toDepartment).trim(),
        reason_for_transfer: String(reasonForTransfer).trim(),
        room_id: roomId,
        target_bed_id: targetBedId,
        handover_id: handoverId,
        sbar,
        receiving_role: receivingRole,
      }),
    });
    if (res.patient_status) this.patientState = res.patient_status;
    return res;
  }

  async getInvestigationQueue() {
    return await this._request('/hospital/queue/investigations', { method: 'GET' });
  }

  async processDiagnosticOrder(orderId, { interpretation = null, isCritical = null } = {}) {
    if (!orderId || !String(orderId).trim()) throw new Error('Order ID is required.');
    return await this._request(`/hospital/queue/investigations/${encodeURIComponent(orderId)}/process`, {
      method: 'POST',
      body: JSON.stringify({
        interpretation: interpretation ? String(interpretation).trim() : null,
        is_critical: isCritical,
      }),
    });
  }

  async getPrescriptionQueue() {
    return await this._request('/hospital/queue/prescriptions', { method: 'GET' });
  }

  async verifyPrescriptionQueueItem(prescriptionId, { action = 'verify', pharmacistNote = 'Verified by clinical pharmacist' } = {}) {
    if (!prescriptionId || !String(prescriptionId).trim()) throw new Error('Prescription ID is required.');
    return await this._request(`/hospital/queue/prescriptions/${encodeURIComponent(prescriptionId)}/verify`, {
      method: 'POST',
      body: JSON.stringify({
        action,
        pharmacist_note: pharmacistNote,
      }),
    });
  }

  async getHospitalOverview() {
    return await this._request('/hospital/overview', { method: 'GET' });
  }

  async getHospitalCensus() {
    return await this._request('/hospital/dashboard', { method: 'GET' });
  }

  async getHospitalBeds() {
    return await this._request('/hospital/beds', { method: 'GET' });
  }

  async getInvestigationCatalogue() {
    return await this._request('/hospital/investigations/catalogue', { method: 'GET' });
  }

  async getPharmacyCatalogue() {
    return await this._request('/hospital/pharmacy/catalogue', { method: 'GET' });
  }

  async finish({ differential = [], final_diagnosis = '', management = [], reflection = '' }) {
    this._need();
    return this._dedupe('finish', async () => {
      const report = await this._request(`/sessions/${this.session.session_id}/finish`, { method: 'POST', body: JSON.stringify({ differential, final_diagnosis, management, reflection }) });
      this.session = null;
      this.storage?.removeItem('bcsSessionToken');
      return report;
    });
  }

  // --- Multiplayer Shared Encounter (Phase 7 / TD-08, WP-02 server-controlled roles) ---

  async getMultiplayerTicket(sessionId = null, roleClaim = null) {
    const sid = sessionId || (this._need(), this.session.session_id);
    const body = roleClaim ? { role_claim: roleClaim } : {};
    return await this._request(`/sessions/${sid}/ws-ticket`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  async getMultiplayerRoster(sessionId = null) {
    const sid = sessionId || (this._need(), this.session.session_id);
    return await this._request(`/sessions/${sid}/multiplayer/roster`, { method: 'GET' });
  }

  async getMultiplayerState(sessionId = null) {
    const sid = sessionId || (this._need(), this.session.session_id);
    return await this._request(`/sessions/${sid}/multiplayer/state`, { method: 'GET' });
  }

  connectMultiplayer({
    sessionId = null,
    roleClaim = null,
    lastSeq = 0,
    wsUrl = null,
    wsFactory = null,
    onJoined = null,
    onEvent = null,
    onPresence = null,
    onCatchup = null,
    onState = null,
    onChat = null,
    onError = null,
    onOpen = null,
    onClose = null,
  } = {}) {
    const sid = sessionId || (this._need(), this.session.session_id);
    this.multiplayerRole = roleClaim;
    this.lastMultiplayerSeq = lastSeq;
    this.multiplayerCallbacks = {
      onJoined,
      onEvent,
      onPresence,
      onCatchup,
      onState,
      onChat,
      onError,
      onOpen,
      onClose,
    };

    return this.getMultiplayerTicket(sid, roleClaim).then((ticketData) => {
      const ticket = ticketData.ticket;
      const path = ticketData.websocket_path || `/ws/rooms/session-${sid}`;
      const hasWindow = typeof window !== 'undefined' && window.location;
      const defaultHost = hasWindow ? window.location.host : 'localhost:8000';
      const defaultProto = hasWindow && window.location.protocol === 'https:' ? 'wss://' : 'ws://';
      const defaultUrl = `${defaultProto}${defaultHost}${path}?ticket=${ticket}`;
      const targetUrl = wsUrl ? (wsUrl.includes('?') ? `${wsUrl}&ticket=${ticket}` : `${wsUrl}?ticket=${ticket}`) : defaultUrl;

      const createSocket = wsFactory || ((u) => new WebSocket(u));
      const ws = createSocket(targetUrl);
      this.multiplayerSocket = ws;

      ws.onopen = (evt) => {
        if (this.lastMultiplayerSeq > 0) {
          this.requestMultiplayerCatchup(this.lastMultiplayerSeq);
        }
        if (this.multiplayerCallbacks.onOpen) this.multiplayerCallbacks.onOpen(evt);
      };

      ws.onmessage = (evt) => {
        let data;
        try {
          data = typeof evt.data === 'string' ? JSON.parse(evt.data) : evt.data;
        } catch {
          return;
        }
        this._handleMultiplayerFrame(data);
      };

      ws.onerror = (err) => {
        if (this.multiplayerCallbacks.onError) this.multiplayerCallbacks.onError(err);
      };

      ws.onclose = (evt) => {
        this.multiplayerSocket = null;
        if (this.multiplayerCallbacks.onClose) this.multiplayerCallbacks.onClose(evt);
      };

      return { ticket: ticketData, socket: ws };
    });
  }

  _handleMultiplayerFrame(data) {
    if (!data || typeof data !== 'object') return;
    const type = data.type;

    if (type === 'joined') {
      if (data.encounter_role) this.multiplayerRole = data.encounter_role;
      this.lastMultiplayerSeq = data.current_seq || this.lastMultiplayerSeq;
      this.multiplayerRoster = data.roster || [];
      if (data.state) this.patientState = data.state;
      if (this.multiplayerCallbacks.onJoined) this.multiplayerCallbacks.onJoined(data);
      if (this.multiplayerCallbacks.onState && data.state) this.multiplayerCallbacks.onState(data.state);
    } else if (type === 'event') {
      if (data.seq && data.seq > this.lastMultiplayerSeq) {
        this.lastMultiplayerSeq = data.seq;
      }
      if (data.state) this.patientState = data.state;
      if (this.multiplayerCallbacks.onEvent) this.multiplayerCallbacks.onEvent(data);
      if (this.multiplayerCallbacks.onState && data.state) this.multiplayerCallbacks.onState(data.state);
    } else if (type === 'catchup') {
      if (data.to_seq && data.to_seq > this.lastMultiplayerSeq) {
        this.lastMultiplayerSeq = data.to_seq;
      }
      if (data.state) this.patientState = data.state;
      if (this.multiplayerCallbacks.onCatchup) this.multiplayerCallbacks.onCatchup(data);
      if (this.multiplayerCallbacks.onState && data.state) this.multiplayerCallbacks.onState(data.state);
    } else if (type === 'presence') {
      this.multiplayerRoster = data.roster || [];
      if (this.multiplayerCallbacks.onPresence) this.multiplayerCallbacks.onPresence(data);
    } else if (type === 'chat') {
      if (this.multiplayerCallbacks.onChat) this.multiplayerCallbacks.onChat(data);
    } else if (type === 'action_result') {
      if (data.seq && data.seq > this.lastMultiplayerSeq) {
        this.lastMultiplayerSeq = data.seq;
      }
    } else if (type === 'error') {
      if (this.multiplayerCallbacks.onError) this.multiplayerCallbacks.onError(data);
    }
  }

  sendMultiplayerAction(action, payload = {}) {
    if (!this.multiplayerSocket || this.multiplayerSocket.readyState !== 1) {
      throw new Error('Multiplayer WebSocket is not connected.');
    }
    this.multiplayerSocket.send(JSON.stringify({ type: 'action', action, payload }));
  }

  sendMultiplayerChat(text) {
    if (!this.multiplayerSocket || this.multiplayerSocket.readyState !== 1) {
      throw new Error('Multiplayer WebSocket is not connected.');
    }
    this.multiplayerSocket.send(JSON.stringify({ type: 'chat', text: String(text).trim() }));
  }

  sendMultiplayerPing() {
    if (!this.multiplayerSocket || this.multiplayerSocket.readyState !== 1) {
      return;
    }
    this.multiplayerSocket.send(JSON.stringify({ type: 'ping' }));
  }

  requestMultiplayerCatchup(fromSeq = null) {
    if (!this.multiplayerSocket || this.multiplayerSocket.readyState !== 1) {
      return;
    }
    const seq = fromSeq !== null ? fromSeq : this.lastMultiplayerSeq;
    this.multiplayerSocket.send(JSON.stringify({ type: 'catchup', from_seq: seq }));
  }

  disconnectMultiplayer() {
    if (this.multiplayerSocket) {
      try {
        if (this.multiplayerSocket.readyState === 1) {
          this.multiplayerSocket.send(JSON.stringify({ type: 'leave' }));
        }
        this.multiplayerSocket.close();
      } catch {
        // ignore
      }
      this.multiplayerSocket = null;
    }
  }

  reset() {
    this.session = null;
    this.transcript = [];
    this.results = [];
    this.examinationFindings = [];
    this.completedInterventions = [];
    this.patientState = null;
    this.storage?.removeItem('bcsSessionToken');
  }

  _need() { if (!this.session) throw new Error('No active encounter. Start a case first.'); }
}
