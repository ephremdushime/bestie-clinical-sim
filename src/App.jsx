import React, { useEffect, useMemo, useState } from 'react';
import AnimatedAuthModal from './components/AnimatedAuthModal';
import { ApiError, apiRequest, apiRequestWithMeta } from './utils/api';
import {
    ADMIN_ROLES,
    BEDSIDE_STAFF_ROLES,
    EDUCATOR_ROLES,
    LEARNER_ROLES,
    SPECIALIST_QUEUE_ROLES,
    canLaunchVr,
    getDefaultViewForRole,
    getNavigationForRole,
    getRoleMeta,
    hasPermission,
    isViewAllowedForRole,
} from './config/roles';
import EncounterView from './views/EncounterView';
import EducatorConsoleView from './views/EducatorConsoleView';
import AdminConsoleView from './views/AdminConsoleView';
import WorklistView from './views/WorklistView';

const catalog = [
    { id: 'malaria-001', title: 'Fever and chills', specialty: 'Internal medicine', patient: 'Adult woman', visual: '🧑🏽‍⚕️', description: 'Fever, headache and myalgia; evaluate infectious causes.' },
    { id: 'respiratory-severe-001', title: 'Severe respiratory presentation', specialty: 'Emergency / Internal medicine', patient: 'Adult man', visual: '🫁', description: 'Breathlessness, fever and physiological instability.' },
    { id: 'burn-001', title: 'Burn injury', specialty: 'Emergency / Surgery', patient: 'Adult man', visual: '🩹', description: 'Thermal injury with potential inhalation injury.' },
    { id: 'trauma-001', title: 'Road traffic trauma', specialty: 'Emergency / Trauma surgery', patient: 'Adult woman', visual: '🚑', description: 'Blunt trauma with shock and possible internal injury.' },
    { id: 'pregnancy-001', title: 'Pregnancy with severe headache', specialty: 'Obstetrics', patient: 'Pregnant woman, 32 weeks', visual: '🤰🏽', description: 'Headache, visual symptoms and severe hypertension.' },
    { id: 'pediatric-001', title: 'Child with fever and fast breathing', specialty: 'Pediatrics', patient: '3-year-old child + caregiver', visual: '🧒🏽', description: 'Fever, tachypnoea and reduced oral intake.' }
];

const caseVisuals = {
    'malaria-001': '🧑🏽‍⚕️',
    'respiratory-severe-001': '🫁',
    'burn-001': '🩹',
    'trauma-001': '🚑',
    'pregnancy-001': '🤰🏽',
    'pediatric-001': '🧒🏽',
    'acs-stemi-001': '❤️‍🩹',
    'dka-001': '🧪',
    'peds-dehydration-001': '👶🏾',
    'pph-001': '🩸',
    'surgical-abdomen-001': '🔪',
    'sepsis-urosepsis-001': '🦠'
};

const tests = [
    ['fbc', 'Full blood count (FBC)'],
    ['malaria-rdt', 'Malaria rapid diagnostic test'],
    ['malaria-microscopy', 'Malaria microscopy'],
    ['glucose', 'Blood glucose'],
    ['urinalysis', 'Urinalysis and microscopy'],
    ['urine-protein', 'Urine protein assessment'],
    ['urine-ketones', 'Urine & capillary ketones'],
    ['renal-electrolytes', 'Renal function and electrolytes'],
    ['lft-renal', 'Liver and renal function'],
    ['blood-culture', 'Blood cultures'],
    ['chest-xray', 'Chest X-ray'],
    ['ct-chest', 'CT chest'],
    ['ct-head', 'CT head'],
    ['blood-gas', 'Blood gas and co-oximetry'],
    ['e-fast', 'eFAST ultrasound'],
    ['ct-trauma', 'CT trauma series'],
    ['obstetric-ultrasound', 'Obstetric ultrasound / fetal assessment'],
    ['pulse-ox', 'Pulse oximetry'],
    ['ecg-12lead', '12-Lead ECG'],
    ['troponin', 'High-sensitivity Cardiac Troponin I'],
    ['stool-microscopy', 'Stool microscopy & rotavirus antigen'],
    ['group-save-crossmatch', 'ABO/Rh Group & Emergency Crossmatch'],
    ['coagulation-screen', 'Coagulation profile (INR, APTT, Fibrinogen)'],
    ['crp', 'C-Reactive Protein (CRP)'],
    ['abdominal-ultrasound', 'Focused Abdominal Ultrasound'],
    ['renal-ultrasound', 'Renal & Urinary Tract Ultrasound']
];

const managementOptions = [
    'ABCDE / systematic initial assessment',
    'Urgent senior help / escalation',
    'Oxygenation and monitoring per local protocol',
    'Appropriate focused examination',
    'Appropriate treatment per current local guideline',
    'Check allergies, pregnancy status and medication safety where relevant',
    'Repeat observations and reassess response',
    'Referral / transfer with structured handover',
    'Follow-up and safety-netting',
    'Explain plan and obtain consent'
];

const examManoeuvres = [
    ['inspect:general', 'General inspection'],
    ['inspect:respiratory_effort', 'Work of breathing'],
    ['auscultate:right_lower', 'Auscultate right lung base'],
    ['auscultate:left_lower', 'Auscultate left lung base'],
    ['auscultate:mitral', 'Auscultate cardiac apex'],
    ['palpate:radial', 'Palpate radial pulse'],
    ['palpate:abdomen', 'Palpate abdomen'],
    ['test:crt', 'Capillary refill time (CRT)'],
    ['measure:all', 'Measure bedside vitals']
];

const bedsideInterventions = [
    ['oxygen', 'Start supplemental oxygen'],
    ['fluids', 'IV 0.9% Normal Saline 500 mL bolus'],
    ['antibiotics', 'Empiric IV antibiotics'],
    ['escalate', 'Call senior help / escalate'],
    ['monitoring', 'Attach continuous monitoring']
];

const defaultMedications = [
    ['oxygen-15l', 'Supplemental Oxygen (15 L/min NRB)'],
    ['iv-nacl-500', '0.9% Sodium Chloride IV Bolus (500 mL)'],
    ['iv-hartmanns-1000', "Compound Sodium Lactate (Hartmann's 1000 mL)"],
    ['iv-ceftriaxone', 'Ceftriaxone 2g IV STAT'],
    ['iv-co-amoxiclav', 'Co-Amoxiclav 1.2g IV (Penicillin class)'],
    ['artemether-lumefantrine', 'Artemether-Lumefantrine (ACT 80/480 mg PO)'],
    ['iv-labetalol', 'Labetalol 20 mg IV Bolus'],
    ['iv-mgso4', 'Magnesium Sulfate 4g IV Loading Dose'],
    ['po-enalapril', 'Enalapril 5 mg PO (ACE Inhibitor)'],
    ['iv-morphine', 'Morphine Sulfate 2-5 mg IV Titrated'],
    ['po-paracetamol', 'Paracetamol 1g PO/IV'],
    ['po-aspirin-300', 'Aspirin 300 mg Chewed STAT (Antiplatelet)'],
    ['sl-gtn-400', 'Glyceryl Trinitrate (GTN) 400 mcg Sublingual'],
    ['iv-insulin-actrapid', 'Soluble Insulin Fixed-Rate IV Infusion (0.1 U/kg/hr)'],
    ['iv-oxytocin-pph', 'Oxytocin Uterotonic Protocol (10 IU + 40 IU Infusion)'],
    ['iv-tranexamic-acid', 'Tranexamic Acid (TXA) 1g IV over 10 min'],
    ['iv-dextrose-10-peds', '10% Dextrose Pediatric Hypoglycaemia Bolus (2-5 mL/kg)']
];

const aiTeamMembers = [
    { id: 'ai_nurse', name: 'Staff Nurse Amina', role: 'Senior Emergency & Ward Nurse' },
    { id: 'ai_doctor', name: 'Dr. David Mensah', role: 'Resident / Junior Doctor' },
    { id: 'ai_senior_doctor', name: 'Dr. Eleanor Vance', role: 'Consultant Physician & Attending' },
    { id: 'ai_pharmacist', name: 'Dr. Jean-Luc Habimana', role: 'Senior Clinical Pharmacist' },
    { id: 'ai_lab_scientist', name: 'Dr. Samuel Osei', role: 'Clinical Laboratory Scientist' },
    { id: 'ai_radiologist', name: 'Dr. Priya Nair', role: 'Consultant Radiologist' },
    { id: 'ai_educator', name: 'Prof. Claire Uwimana', role: 'Clinical Educator & OSCE Assessor' }
];

export default function App() {
    // Auth & Session Verification
    const [account, setAccount] = useState(null);
    const [authChecking, setAuthChecking] = useState(true);
    const [sessionNotice, setSessionNotice] = useState('');
    const [sessionVerifyError, setSessionVerifyError] = useState('');
    const [authModalTab] = useState(() => {
        try {
            return window.location.search.includes('register=1') ? 'register' : 'login';
        } catch {
            return 'login';
        }
    });
    const [accountMenuOpen, setAccountMenuOpen] = useState(false);
    const [showPasswordModal, setShowPasswordModal] = useState(false);
    const [showGovernanceModal, setShowGovernanceModal] = useState(false);
    const [currentPassword, setCurrentPassword] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [passwordBusy, setPasswordBusy] = useState(false);

    // Navigation & Global UI State
    const [view, setView] = useState('home');
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState('');

    // Cases & Practice/Exam Setup
    const [cases, setCases] = useState(catalog);
    const [caseId, setCaseId] = useState('malaria-001');
    const [mode, setMode] = useState('practice');
    const [name, setName] = useState('');
    const [examCode, setExamCode] = useState('');
    const [speed, setSpeed] = useState(0.8);
    const [voice, setVoice] = useState(true);

    // Active Encounter State
    const [session, setSession] = useState(null);
    const [messages, setMessages] = useState([]);
    const [draft, setDraft] = useState('');
    const [vitals, setVitals] = useState(null);
    const [appearance, setAppearance] = useState('');
    const [investigation, setInvestigation] = useState('malaria-rdt');
    const [indication, setIndication] = useState('');
    const [results, setResults] = useState([]);
    const [differential, setDifferential] = useState('');
    const [diagnosis, setDiagnosis] = useState('');
    const [management, setManagement] = useState([]);
    const [reflection, setReflection] = useState('');
    const [report, setReport] = useState(null);
    const [timeLeft, setTimeLeft] = useState(null);
    const [hintVisible, setHintVisible] = useState(false);

    // Bedside Physiology & Multidisciplinary Care
    const [simState, setSimState] = useState(null);
    const [examFindings, setExamFindings] = useState([]);
    const [selectedAgent, setSelectedAgent] = useState('ai_nurse');
    const [agentInput, setAgentInput] = useState('');
    const [agentLogs, setAgentLogs] = useState([]);
    const [medId, setMedId] = useState('iv-ceftriaxone');
    const [medIndication, setMedIndication] = useState('');
    const [prescriptions, setPrescriptions] = useState([]);
    const [sbarSit, setSbarSit] = useState('');
    const [sbarBg, setSbarBg] = useState('');
    const [sbarAss, setSbarAss] = useState('');
    const [sbarRec, setSbarRec] = useState('');
    const [sbarTargetDept, setSbarTargetDept] = useState('icu');
    const [sbarAction, setSbarAction] = useState('transfer');
    const [handoverHistory, setHandoverHistory] = useState([]);
    const [workflowState, setWorkflowState] = useState(null);
    const [clinicalNotes, setClinicalNotes] = useState([]);
    const [noteType, setNoteType] = useState('doctor_soap_note');
    const [noteSubj, setNoteSubj] = useState('');
    const [noteObj, setNoteObj] = useState('');
    const [noteAss, setNoteAss] = useState('');
    const [notePlan, setNotePlan] = useState('');

    // Hospital Operations & Team
    const [hospitalOverviewData, setHospitalOverviewData] = useState(null);
    const [agentRegistry, setAgentRegistry] = useState([]);
    const [regName, setRegName] = useState('');
    const [regAge, setRegAge] = useState(45);
    const [regSex, setRegSex] = useState('adult woman');
    const [regComplaint, setRegComplaint] = useState('');
    const [regCaseId, setRegCaseId] = useState('respiratory-severe-001');
    const [regPriority, setRegPriority] = useState('P2 - Very Urgent (Orange)');

    // OSCE & Student Portfolio
    const [osceStations, setOsceStations] = useState([]);
    const [activeOsceStation, setActiveOsceStation] = useState(null);
    const [osceTimeLeft, setOsceTimeLeft] = useState(null);
    const [osceWarningBell, setOsceWarningBell] = useState(false);
    const [activeOsceEvaluation, setActiveOsceEvaluation] = useState(null);
    const [studentPortfolioData, setStudentPortfolioData] = useState(null);
    const [portfolioData, setPortfolioData] = useState(null);

    // Educator Console State
    const [educatorTab, setEducatorTab] = useState('analytics');
    const [educatorAnalytics, setEducatorAnalytics] = useState(null);
    const [educatorOsceEvaluations, setEducatorOsceEvaluations] = useState([]);
    const [caseLibraryData, setCaseLibraryData] = useState(null);
    const [examTitle, setExamTitle] = useState('Clinical reasoning assessment');
    const [examDuration, setExamDuration] = useState(20);
    const [passMark, setPassMark] = useState(70);
    const [examList, setExamList] = useState([]);
    const [sessions, setSessions] = useState([]);
    const [createdExam, setCreatedExam] = useState(null);
    const [selectedCaseForExam, setSelectedCaseForExam] = useState('malaria-001');
    const [draftTopic, setDraftTopic] = useState('Malaria in a young adult');
    const [draftSpecialty, setDraftSpecialty] = useState('Internal medicine / Infectious diseases');
    const [draftLevel, setDraftLevel] = useState('Clinical-year medical student');
    const [draftObjectives, setDraftObjectives] = useState('Focused history and examination\nDifferential diagnosis\nIndication-based investigations and interpretation\nSafe management and follow-up');
    const [sourceNotes, setSourceNotes] = useState('');
    const [sourceRefs, setSourceRefs] = useState('');
    const [generatedCase, setGeneratedCase] = useState(null);
    const [draftBusy, setDraftBusy] = useState(false);
    const [caseReviewer, setCaseReviewer] = useState('');
    const [reviewNotes, setReviewNotes] = useState('');
    const [publishedCase, setPublishedCase] = useState(null);
    const [certifyModalEvaluation, setCertifyModalEvaluation] = useState(null);
    const [certifyReviewer, setCertifyReviewer] = useState('');
    const [certifyNotes, setCertifyNotes] = useState('');
    const [certifyScores, setCertifyScores] = useState({});
    const [certifyIsApproved, setCertifyIsApproved] = useState(true);
    const [activeSessionReplay, setActiveSessionReplay] = useState(null);
    const [replayStepIndex, setReplayStepIndex] = useState(0);

    // Admin / Multi-Tenancy & Audit State
    const [auditLogs, setAuditLogs] = useState([]);
    const [auditTotal, setAuditTotal] = useState(0);
    const [auditDept, setAuditDept] = useState('all');
    const [auditOutcome, setAuditOutcome] = useState('all');
    const [chainStatus, setChainStatus] = useState(null);
    const [auditBusy, setAuditBusy] = useState(false);
    const [institutions, setInstitutions] = useState([]);
    const [selectedTenantUsage, setSelectedTenantUsage] = useState(null);
    const [scimModalTenantId, setScimModalTenantId] = useState('');
    const [scimTokenDesc, setScimTokenDesc] = useState('Enterprise Identity Directory Sync');
    const [scimGeneratedToken, setScimGeneratedToken] = useState(null);
    const [tenantBusy, setTenantBusy] = useState(false);

    const loadCasesForUser = async () => {
        try {
            const d = await apiRequest('/cases');
            if (d.cases?.length) {
                setCases(d.cases.map(c => ({
                    ...c,
                    patient: c.sex || 'Simulated patient',
                    visual: caseVisuals[c.id] || catalog.find(x => x.id === c.id)?.visual || '🩺',
                    description: c.appearance || '',
                })));
            }
        } catch {
            // Non-case roles fall back cleanly without exposing errors
        }
    };

    const loadAuditLogs = async (dept = auditDept, outcome = auditOutcome) => {
        setAuditBusy(true);
        try {
            const params = new URLSearchParams();
            if (dept && dept !== 'all') params.set('department', dept);
            if (outcome && outcome !== 'all') params.set('outcome', outcome);
            params.set('limit', '50');
            const [data, verify] = await Promise.all([
                apiRequest(`/audit/logs?${params.toString()}`).catch(() => ({ events: [], total: 0 })),
                apiRequest('/audit/verify-chain').catch(() => null),
            ]);
            setAuditLogs(data.events || []);
            setAuditTotal(data.total || 0);
            setChainStatus(verify);
        } catch (e) {
            setErr(e.message);
        } finally {
            setAuditBusy(false);
        }
    };

    const loadInstitutions = async () => {
        setTenantBusy(true);
        try {
            const data = await apiRequest('/admin/institutions').catch(() => ({ institutions: [] }));
            setInstitutions(data.institutions || []);
        } catch (e) {
            setErr(e.message);
        } finally {
            setTenantBusy(false);
        }
    };

    const loadHospitalOverview = async (switchView = true) => {
        setErr('');
        if (switchView) setView('hospital');
        try {
            const d = await apiRequest('/hospital/overview');
            setHospitalOverviewData(d);
        } catch (e) {
            setErr(e.message);
        }
    };

    const loadOsceStations = async (switchView = true) => {
        setErr('');
        if (switchView) setView('osce');
        try {
            const d = await apiRequest('/osce/stations');
            setOsceStations(d.stations || []);
        } catch (e) {
            setErr(e.message);
        }
    };

    const loadStudentPortfolio = async (switchView = true) => {
        setErr('');
        if (switchView) setView('portfolio');
        try {
            const [legacyPort, oscePort] = await Promise.all([
                apiRequest('/learner/portfolio').catch(() => null),
                apiRequest('/student/portfolio').catch(() => null),
            ]);
            if (legacyPort) setPortfolioData(legacyPort);
            if (oscePort) setStudentPortfolioData(oscePort);
        } catch (e) {
            setErr(e.message);
        }
    };

    const loadEducatorConsole = async (switchView = true) => {
        setErr('');
        if (switchView) setView('educator');
        try {
            const [d, lib, analytics, evals] = await Promise.all([
                apiRequest('/educator/dashboard').catch(() => ({ sessions: [], exams: [] })),
                apiRequest('/educator/case-library').catch(() => null),
                apiRequest('/educator/analytics').catch(() => null),
                apiRequest('/educator/osce-evaluations').catch(() => ({ evaluations: [] })),
            ]);
            setSessions(d.sessions || []);
            setExamList(d.exams || []);
            if (lib) setCaseLibraryData(lib);
            if (analytics) setEducatorAnalytics(analytics);
            if (evals) setEducatorOsceEvaluations(evals.evaluations || []);
        } catch (e) {
            setErr(e.message);
        }
    };

    const loadAdminConsole = async (switchView = true) => {
        setErr('');
        if (switchView) setView('admin');
        await Promise.all([loadInstitutions(), loadAuditLogs()]);
    };

    const loadAiTeam = async (switchView = true) => {
        setErr('');
        if (switchView) setView('team');
        try {
            const d = await apiRequest('/agents');
            setAgentRegistry(d.agents || []);
        } catch (e) {
            setErr(e.message);
        }
    };

    const bootstrapRoleData = async (user, targetView) => {
        if (!user) return;
        const role = user.role;
        setName(user.display_name || '');
        setCaseReviewer(user.display_name || '');
        if (role === 'nurse') setNoteType('nursing_assessment');
        else setNoteType('doctor_soap_note');

        if (LEARNER_ROLES.has(role) || BEDSIDE_STAFF_ROLES.has(role) || EDUCATOR_ROLES.has(role)) {
            loadCasesForUser();
        }
        if (ADMIN_ROLES.has(role)) {
            await loadAdminConsole(targetView === 'admin');
            if (role !== 'platform_admin') {
                loadHospitalOverview(targetView === 'hospital');
            }
        } else if (EDUCATOR_ROLES.has(role)) {
            await loadEducatorConsole(targetView === 'educator');
            if (targetView === 'osce') await loadOsceStations(true);
        } else if (BEDSIDE_STAFF_ROLES.has(role)) {
            await loadHospitalOverview(targetView === 'hospital');
        } else if (SPECIALIST_QUEUE_ROLES.has(role)) {
            setView('worklist');
        } else if (LEARNER_ROLES.has(role)) {
            if (targetView === 'osce') await loadOsceStations(true);
            else if (targetView === 'portfolio') await loadStudentPortfolio(true);
        }
    };

    const handleAuthenticated = async (userData) => {
        setErr('');
        setSessionNotice('');
        setSessionVerifyError('');
        setAccount(userData);
        const defaultView = getDefaultViewForRole(userData);
        setView(defaultView);
        bootstrapRoleData(userData, defaultView);
    };

    const verifySavedSession = async (externalSignal = undefined) => {
        const token = sessionStorage.getItem('bcsAccessToken') || '';
        if (!token) {
            sessionStorage.removeItem('bcsAccount');
            setAccount(null);
            setSessionVerifyError('');
            setAuthChecking(false);
            return;
        }
        try {
            const { data } = await apiRequestWithMeta('/auth/me', {
                timeoutMs: 10_000,
                retries: 0,
                signal: externalSignal,
            });
            if (!data?.authenticated || !data?.user) {
                sessionStorage.removeItem('bcsAccessToken');
                sessionStorage.removeItem('bcsAccount');
                sessionStorage.removeItem('bcsSessionToken');
                setAccount(null);
                setSessionNotice('Your session could not be verified. Please sign in again.');
                return;
            }
            sessionStorage.setItem('bcsAccount', JSON.stringify(data.user));
            setAccount(data.user);
            setSessionNotice('');
            setSessionVerifyError('');

            let nextView = getDefaultViewForRole(data.user);
            try {
                const params = new URLSearchParams(window.location.search);
                const reqView = params.get('view');
                if (reqView && isViewAllowedForRole(data.user, reqView, false)) {
                    nextView = reqView;
                }
            } catch { }
            setView(nextView);
            setAuthChecking(false);
            bootstrapRoleData(data.user, nextView);
        } catch (verifyErr) {
            if (verifyErr instanceof ApiError && verifyErr.code === 'ABORTED') {
                return;
            }
            if (verifyErr instanceof ApiError && (verifyErr.status === 401 || verifyErr.status === 403)) {
                sessionStorage.removeItem('bcsAccessToken');
                sessionStorage.removeItem('bcsAccount');
                sessionStorage.removeItem('bcsSessionToken');
                setAccount(null);
                setSessionNotice(verifyErr.message || 'Your session has expired or is no longer valid. Please sign in again.');
                setSessionVerifyError('');
                return;
            }
            // Preserve valid saved session on transient network failure, timeout, or 5xx backend error.
            let cachedUser = null;
            try {
                const raw = sessionStorage.getItem('bcsAccount');
                if (raw) cachedUser = JSON.parse(raw);
            } catch { /* ignore invalid cache */ }
            const reason = verifyErr?.message || 'Unable to reach the server to verify your session.';
            setSessionVerifyError(`${reason} Your saved session has been preserved.`);
            if (cachedUser) {
                setAccount(cachedUser);
                setView(getDefaultViewForRole(cachedUser));
            }
        } finally {
            if (!externalSignal?.aborted) {
                setAuthChecking(false);
            }
        }
    };

    useEffect(() => {
        // Purge any legacy insecure dev token keys
        sessionStorage.removeItem('bcsPilotToken');
        sessionStorage.removeItem('bcsEducatorToken');
        sessionStorage.removeItem('bcsAdminToken');
        const controller = new AbortController();
        verifySavedSession(controller.signal);
        return () => controller.abort();
    }, []);

    // Exam countdown timer
    useEffect(() => {
        if (!session || session.mode !== 'exam' || !session.examination?.duration) {
            setTimeLeft(null);
            return;
        }
        setTimeLeft(Number(session.examination.duration) * 60);
        const timer = setInterval(() => setTimeLeft(v => v === null ? null : Math.max(0, v - 1)), 1000);
        return () => clearInterval(timer);
    }, [session?.session_id]);

    // OSCE countdown timer
    useEffect(() => {
        if (osceTimeLeft === null || osceTimeLeft === undefined || osceTimeLeft <= 0) return;
        const interval = setInterval(() => {
            setOsceTimeLeft(t => {
                if (t === null) return null;
                const nextT = t - 1;
                if (nextT === 120) setOsceWarningBell(true);
                return Math.max(0, nextT);
            });
        }, 1000);
        return () => clearInterval(interval);
    }, [osceTimeLeft]);

    const currentCase = useMemo(() => {
        if (session?.mode === 'exam') {
            return {
                title: activeOsceStation?.title || 'Controlled examination',
                specialty: activeOsceStation?.specialty || 'Clinical assessment',
                appearance: session.patient?.appearance || 'Simulated clinical patient',
                age: session.patient?.age,
                sex: session.patient?.sex,
            };
        }
        return cases.find(c => c.id === session?.case_id) || cases.find(c => c.id === caseId) || catalog[0];
    }, [cases, session, caseId, activeOsceStation]);

    const signOut = async () => {
        const token = sessionStorage.getItem('bcsAccessToken') || '';
        try {
            if (token) {
                await fetch('/api/auth/logout', { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
            }
        } catch { }
        sessionStorage.removeItem('bcsAccessToken');
        sessionStorage.removeItem('bcsAccount');
        sessionStorage.removeItem('bcsSessionToken');
        sessionStorage.removeItem('bcsSessionId');
        setAccount(null);
        setAccountMenuOpen(false);
        setSession(null);
        setReport(null);
        setErr('');
    };

    const changePassword = async () => {
        const token = sessionStorage.getItem('bcsAccessToken') || '';
        if (!token) return;
        setPasswordBusy(true);
        setErr('');
        try {
            const response = await fetch('/api/auth/change-password', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || `Password change failed (${response.status})`);
            setShowPasswordModal(false);
            setCurrentPassword('');
            setNewPassword('');
            await signOut();
        } catch (e) {
            setErr(e.message);
        } finally {
            setPasswordBusy(false);
        }
    };

    const resetEncounter = () => {
        sessionStorage.removeItem('bcsSessionToken');
        sessionStorage.removeItem('bcsSessionId');
        setSession(null);
        setTimeLeft(null);
        setOsceTimeLeft(null);
        setOsceWarningBell(false);
        setActiveOsceStation(null);
        setHintVisible(false);
        setMessages([]);
        setResults([]);
        setReport(null);
        setActiveOsceEvaluation(null);
        setDifferential('');
        setDiagnosis('');
        setManagement([]);
        setReflection('');
        setVitals(null);
        setAppearance('');
        setIndication('');
        setErr('');
        setSimState(null);
        setExamFindings([]);
        setAgentLogs([]);
        setPrescriptions([]);
        setHandoverHistory([]);
        setSbarSit('');
        setSbarBg('');
        setSbarAss('');
        setSbarRec('');
        setWorkflowState(null);
        setClinicalNotes([]);
        setNoteSubj('');
        setNoteObj('');
        setNoteAss('');
        setNotePlan('');
    };

    const speak = (text) => {
        if (voice && window.speechSynthesis) {
            window.speechSynthesis.cancel();
            const u = new SpeechSynthesisUtterance(text);
            u.lang = 'en-US';
            u.rate = Number(speed);
            window.speechSynthesis.speak(u);
        }
    };

    const applySimState = (st) => {
        if (!st || !st.vitals) return;
        setSimState(st);
        setVitals({
            Temperature: `${st.vitals.temp} °C`,
            Pulse: `${st.vitals.hr}/min`,
            'Respiratory rate': `${st.vitals.rr}/min`,
            'Blood pressure': `${st.vitals.sbp}/${st.vitals.dbp} mmHg`,
            'SpO₂': `${st.vitals.spo2}%`,
        });
    };

    const refreshSessionState = async (sid) => {
        if (!sid) return;
        try {
            const [st, wf] = await Promise.all([
                apiRequest(`/sessions/${sid}/state`),
                apiRequest(`/sessions/${sid}/workflow`).catch(() => null),
            ]);
            if (st.simulated) applySimState(st);
            if (st.clinical_notes) setClinicalNotes(st.clinical_notes);
            if (wf) setWorkflowState(wf);
        } catch { }
    };

    const start = async (nextMode = mode, overrideCaseId = null, overrideExamCode = undefined) => {
        const targetCase = overrideCaseId || caseId;
        setBusy(true);
        setErr('');
        resetEncounter();
        try {
            const codeToSend = overrideExamCode !== undefined ? overrideExamCode : (nextMode === 'exam' ? examCode.trim().toUpperCase() : null);
            const d = await apiRequest('/sessions', {
                method: 'POST',
                body: JSON.stringify({
                    learner: account?.display_name || name || 'Clinician',
                    case_id: targetCase,
                    mode: nextMode,
                    exam_code: codeToSend || null,
                }),
            });
            sessionStorage.setItem('bcsSessionToken', d.session_token || '');
            sessionStorage.setItem('bcsSessionId', String(d.session_id || ''));
            setSession(d);
            setVitals(d.patient?.vitals || null);
            setAppearance(d.patient?.appearance || '');
            setMessages([{ role: 'patient', content: d.opening }]);
            setMode(nextMode);
            setView('encounter');
            await refreshSessionState(d.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const send = async () => {
        if (!draft.trim() || !session || busy) return;
        if (session.mode === 'exam' && (timeLeft === 0 || osceTimeLeft === 0)) {
            setErr('Examination time has expired. Submit your current work.');
            return;
        }
        const text = draft.trim();
        setDraft('');
        setMessages(p => [...p, { role: 'student', content: text }]);
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/chat`, { method: 'POST', body: JSON.stringify({ message: text }) });
            setMessages(p => [...p, { role: 'patient', content: d.reply }]);
            if (d.state && session.mode !== 'exam') applySimState(d.state);
            speak(d.reply);
        } catch (e) {
            setErr(e.message);
            setDraft(text);
        } finally {
            setBusy(false);
        }
    };

    const orderTest = async () => {
        if (session?.mode === 'exam' && (timeLeft === 0 || osceTimeLeft === 0)) {
            setErr('Examination time has expired. Submit your current work.');
            return;
        }
        if (!session || !indication.trim()) {
            setErr('Enter the clinical indication before requesting this investigation.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/investigations`, { method: 'POST', body: JSON.stringify({ test_id: investigation, indication }) });
            setResults(p => [...p, d]);
            setIndication('');
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const acknowledgeResult = async (orderId) => {
        if (!session || !orderId || busy) return;
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/investigation-orders/${orderId}/acknowledge`, { method: 'POST' });
            setResults(p => p.map(r => r.order_id === orderId ? { ...r, status: d.status, acknowledged_by: d.acknowledged_by } : r));
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const performExam = async (actionKey) => {
        if (!session || busy) return;
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/examine`, { method: 'POST', body: JSON.stringify({ action: actionKey }) });
            setExamFindings(p => [...p, d]);
            if (d.state) await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const performIntervention = async (actionKey) => {
        if (!session || busy) return;
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/intervene`, { method: 'POST', body: JSON.stringify({ action: actionKey }) });
            setExamFindings(p => [...p, { action: actionKey, finding: `Intervention executed: ${d.label}` }]);
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const consultTeamAgent = async (customMsg = null, customAgent = null) => {
        const msg = (customMsg || agentInput).trim();
        const agId = customAgent || selectedAgent;
        if (!session || !msg || busy) return;
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/agent-consult`, { method: 'POST', body: JSON.stringify({ agent_id: agId, message: msg }) });
            setAgentLogs(p => [...p, d]);
            if (!customMsg) setAgentInput('');
            speak(d.reply);
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const prescribeMedication = async (autoAdmin = true) => {
        if (!session || !medIndication.trim()) {
            setErr('Enter the clinical indication before prescribing medication.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/prescriptions`, {
                method: 'POST',
                body: JSON.stringify({ med_id: medId, indication: medIndication, auto_administer: autoAdmin }),
            });
            setPrescriptions(p => [...p, d]);
            setMedIndication('');
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const administerRxOnEmar = async (rxId) => {
        if (!session || !rxId || busy) return;
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/prescriptions/${rxId}/administer`, { method: 'POST' });
            setPrescriptions(p => p.map(rx => rx.prescription_id === rxId ? { ...rx, status: d.status, administered_at: d.administered_at, administered_by: d.administered_by } : rx));
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const submitClinicalNote = async () => {
        if (!session || (!noteSubj.trim() && !noteObj.trim() && !noteAss.trim() && !notePlan.trim())) {
            setErr('Enter content in at least one SOAP clinical note section.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/notes`, {
                method: 'POST',
                body: JSON.stringify({ note_type: noteType, subjective: noteSubj, objective: noteObj, assessment: noteAss, plan: notePlan }),
            });
            setClinicalNotes(p => [...p, d]);
            setNoteSubj('');
            setNoteObj('');
            setNoteAss('');
            setNotePlan('');
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const submitHandover = async () => {
        if (!session || !sbarSit.trim() || !sbarRec.trim()) {
            setErr('Provide Situation and Recommendation for SBAR handover.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/handover`, {
                method: 'POST',
                body: JSON.stringify({
                    from_department: 'resus',
                    to_department: sbarTargetDept,
                    recipient_role: 'ai_senior_doctor',
                    situation: sbarSit,
                    background: sbarBg || 'Presented acutely unwell.',
                    assessment: sbarAss || noteAss || 'Assessed at bedside.',
                    recommendation: sbarRec,
                    disposition_action: sbarAction,
                }),
            });
            setHandoverHistory(p => [...p, d]);
            speak(d.senior_response);
            await refreshSessionState(session.session_id);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const toggleManagement = (item) => setManagement(p => p.includes(item) ? p.filter(x => x !== item) : [...p, item]);

    const finish = async () => {
        if (!session) return;
        setBusy(true);
        setErr('');
        try {
            const d = await apiRequest(`/sessions/${session.session_id}/finish`, {
                method: 'POST',
                body: JSON.stringify({
                    differential: differential.split(',').map(x => x.trim()).filter(Boolean),
                    final_diagnosis: diagnosis,
                    management,
                    reflection,
                }),
            });
            setReport(d);
            setView('report');
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const startOsceStation = async (station) => {
        setExamCode('');
        await start('practice', station.case_id);
        setActiveOsceStation(station);
        setOsceTimeLeft((station.duration_minutes || 8) * 60);
        setOsceWarningBell(false);
        setActiveOsceEvaluation(null);
    };

    const concludeAndEvaluateOsce = async () => {
        if (!session) return;
        setBusy(true);
        setErr('');
        try {
            const stId = activeOsceStation?.station_id || null;
            const d = await apiRequest(`/sessions/${session.session_id}/osce-evaluate`, {
                method: 'POST',
                body: JSON.stringify({ station_id: stId }),
            });
            setActiveOsceEvaluation(d);
            setView('osce-report');
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const submitFacultyReview = async () => {
        if (!certifyModalEvaluation) return;
        setBusy(true);
        setErr('');
        try {
            await apiRequest(`/educator/evaluations/${certifyModalEvaluation.evaluation_id}/review`, {
                method: 'POST',
                body: JSON.stringify({
                    faculty_reviewer_name: account?.display_name || certifyReviewer,
                    faculty_notes: certifyNotes || 'Reviewed and certified by clinical faculty supervisor.',
                    adjusted_scores: certifyScores,
                    is_certified: certifyIsApproved,
                }),
            });
            setCertifyModalEvaluation(null);
            await loadEducatorConsole(false);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const openSessionReplay = async (sid) => {
        setBusy(true);
        setErr('');
        try {
            const replay = await apiRequest(`/sessions/${sid}/replay`);
            setActiveSessionReplay(replay);
            setReplayStepIndex(0);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const inspectTenantUsage = async (instId) => {
        setTenantBusy(true);
        try {
            const usage = await apiRequest(`/admin/institutions/${instId}/usage`);
            setSelectedTenantUsage(usage);
        } catch (e) {
            setErr(e.message);
        } finally {
            setTenantBusy(false);
        }
    };

    const toggleTenantSuspension = async (instId, currentStatus) => {
        setTenantBusy(true);
        setErr('');
        try {
            const action = currentStatus === 'active' ? 'suspend' : 'reactivate';
            await apiRequest(`/admin/institutions/${instId}/${action}`, { method: 'POST' });
            await loadInstitutions();
            if (selectedTenantUsage?.institution_id === instId) {
                await inspectTenantUsage(instId);
            }
        } catch (e) {
            setErr(e.message);
        } finally {
            setTenantBusy(false);
        }
    };

    const createScimToken = async (instId) => {
        if (!instId) return;
        setTenantBusy(true);
        setErr('');
        try {
            const res = await apiRequest(`/admin/institutions/${instId}/scim-tokens`, {
                method: 'POST',
                body: JSON.stringify({
                    description: scimTokenDesc || 'Enterprise SCIM Directory Sync',
                    expires_in_days: 365,
                }),
            });
            setScimGeneratedToken(res);
        } catch (e) {
            setErr(e.message);
        } finally {
            setTenantBusy(false);
        }
    };

    const registerNewPatient = async () => {
        if (!regName.trim() || !regComplaint.trim()) return;
        setBusy(true);
        setErr('');
        try {
            await apiRequest('/hospital/patients', {
                method: 'POST',
                body: JSON.stringify({
                    full_name: regName,
                    age: Number(regAge),
                    sex: regSex,
                    case_id: regCaseId,
                    chief_complaint: regComplaint,
                    triage_priority: regPriority,
                    department: 'resus',
                }),
            });
            setRegName('');
            setRegComplaint('');
            await loadHospitalOverview(false);
        } catch (e) {
            setErr(e.message);
        } finally {
            setBusy(false);
        }
    };

    const createExam = async () => {
        setErr('');
        try {
            const d = await apiRequest('/educator/exams', {
                method: 'POST',
                body: JSON.stringify({
                    title: examTitle,
                    case_id: selectedCaseForExam,
                    duration: Number(examDuration),
                    pass_mark: Number(passMark),
                    creator: account?.display_name || 'Faculty',
                }),
            });
            setCreatedExam(d);
            await loadEducatorConsole(false);
        } catch (e) {
            setErr(e.message);
        }
    };

    const closeExam = async (id) => {
        try {
            await apiRequest(`/educator/exams/${id}/close`, { method: 'POST', body: '{}' });
            await loadEducatorConsole(false);
        } catch (e) {
            setErr(e.message);
        }
    };

    const generateCaseDraft = async () => {
        setDraftBusy(true);
        setErr('');
        setPublishedCase(null);
        try {
            const d = await apiRequest('/educator/case-draft', {
                method: 'POST',
                body: JSON.stringify({
                    topic: draftTopic,
                    specialty: draftSpecialty,
                    learner_level: draftLevel,
                    learning_objectives: draftObjectives.split('\n').map(x => x.trim()).filter(Boolean),
                    source_notes: sourceNotes,
                    source_references: sourceRefs.split('\n').map(x => x.trim()).filter(Boolean),
                    auto_retrieve: true,
                }),
            });
            setGeneratedCase(d);
        } catch (e) {
            setErr(e.message);
        } finally {
            setDraftBusy(false);
        }
    };

    const publishGeneratedCase = async () => {
        if (!generatedCase?.draft_id) return;
        setErr('');
        try {
            const d = await apiRequest(`/educator/case-drafts/${generatedCase.draft_id}/approve-and-publish`, {
                method: 'POST',
                body: JSON.stringify({ reviewer: account?.display_name || caseReviewer, review_notes: reviewNotes }),
            });
            setPublishedCase(d);
            await loadCasesForUser();
        } catch (e) {
            setErr(e.message);
        }
    };

    const navigateView = (targetView) => {
        if (!account) return;
        if (!isViewAllowedForRole(account, targetView, Boolean(session))) {
            setView(getDefaultViewForRole(account));
            return;
        }
        setErr('');
        if (targetView === 'hospital') return loadHospitalOverview(true);
        if (targetView === 'osce') return loadOsceStations(true);
        if (targetView === 'portfolio') return loadStudentPortfolio(true);
        if (targetView === 'educator') return loadEducatorConsole(true);
        if (targetView === 'admin') return loadAdminConsole(true);
        if (targetView === 'team') return loadAiTeam(true);
        setView(targetView);
    };

    // Unauthenticated Auth-First Portal
    if (authChecking) {
        return (
            <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', background: '#f4f7fa', color: '#10253d', fontFamily: 'Inter, system-ui, sans-serif', padding: '24px' }}>
                <div style={{ textAlign: 'center', background: '#ffffff', border: '1px solid #d8e2ec', borderRadius: '14px', padding: '28px 32px', boxShadow: '0 8px 24px rgba(16, 37, 61, 0.06)' }}>
                    <div style={{ width: '44px', height: '44px', margin: '0 auto 12px', borderRadius: '10px', background: '#147d85', color: '#ffffff', display: 'grid', placeItems: 'center', fontWeight: 800, fontSize: '20px' }} aria-hidden="true">B</div>
                    <b style={{ display: 'block', fontSize: '16px', marginBottom: '4px', letterSpacing: '0.02em' }}>BESTIE CLINICAL SIM</b>
                    <small style={{ color: '#486581' }}>Verifying institutional clinical session…</small>
                </div>
            </div>
        );
    }

    if (!account) {
        return (
            <AnimatedAuthModal
                isOpen={true}
                canClose={false}
                defaultTab={authModalTab}
                sessionNotice={sessionNotice}
                sessionVerifyError={sessionVerifyError}
                onRetrySession={() => { setAuthChecking(true); verifySavedSession(); }}
                onAuthenticated={handleAuthenticated}
                onLaunchVr={() => { window.location.href = '/?vr=1'; }}
            />
        );
    }

    const roleMeta = getRoleMeta(account.role);
    const navItems = getNavigationForRole(account, Boolean(session));
    const vrPermitted = canLaunchVr(account);
    const canStartSession = hasPermission(account, 'session:create');
    const canRegisterPatient = hasPermission(account, 'patient:register') || hasPermission(account, 'hospital:manage_institution') || hasPermission(account, 'patient:triage');

    return (
        <div className="app-shell">
            <header className="topbar">
                <button className="brand" onClick={() => navigateView(getDefaultViewForRole(account))}>
                    <span className="brand-icon">B</span>
                    <span>
                        <b>BESTIE CLINICAL SIM</b>
                        <small>{account.institution_name || 'Clinical Reasoning · Simulation · Assessment'}</small>
                    </span>
                </button>
                <div className="top-actions" style={{ position: 'relative' }}>
                    <span
                        style={{
                            padding: '5px 11px',
                            borderRadius: '999px',
                            fontSize: '12px',
                            fontWeight: 700,
                            background: roleMeta.badgeBg,
                            color: roleMeta.badgeColor,
                        }}
                    >
                        {roleMeta.label}
                    </span>

                    {vrPermitted && (
                        <button
                            className="vr-launch-btn small-btn"
                            onClick={() => {
                                const c = session?.case_id || caseId;
                                window.location.href = c ? `/?vr=1&case=${encodeURIComponent(c)}` : '/?vr=1';
                            }}
                        >
                            🥽 Launch 3D / VR Bay
                        </button>
                    )}

                    <button
                        className="secondary small-btn"
                        onClick={() => setAccountMenuOpen(o => !o)}
                        title="Account & Settings"
                    >
                        {account.display_name} ▾
                    </button>

                    {accountMenuOpen && (
                        <div
                            style={{
                                position: 'absolute',
                                top: '115%',
                                right: 0,
                                width: '260px',
                                background: '#ffffff',
                                border: '1px solid #cbd5e1',
                                borderRadius: '12px',
                                boxShadow: '0 16px 36px rgba(15,23,42,0.16)',
                                padding: '12px',
                                zIndex: 1000,
                                display: 'grid',
                                gap: '8px',
                            }}
                        >
                            <div style={{ borderBottom: '1px solid #e2e8f0', paddingBottom: '8px' }}>
                                <b style={{ display: 'block', fontSize: '13px', color: '#0f172a' }}>{account.display_name}</b>
                                <small style={{ display: 'block', color: '#64748b' }}>{account.email}</small>
                                <small style={{ display: 'block', color: '#0369a1', fontWeight: 600, marginTop: '2px' }}>
                                    {account.institution_name || account.institution_id}
                                </small>
                            </div>
                            <button
                                className="secondary small-btn"
                                onClick={() => { setAccountMenuOpen(false); setShowPasswordModal(true); }}
                            >
                                🔑 Change Password
                            </button>
                            <button
                                className="secondary small-btn"
                                onClick={() => { setAccountMenuOpen(false); setShowGovernanceModal(true); }}
                            >
                                ⚖️ AI Governance & Ethics
                            </button>
                            <button className="secondary small-btn" onClick={signOut} style={{ color: '#b91c1c' }}>
                                Sign Out
                            </button>
                        </div>
                    )}
                </div>
            </header>

            <div className="app-body">
                <aside className="sidebar">
                    <div className="side-caption">{roleMeta.track.toUpperCase()} WORKSPACE</div>
                    <nav className="side-nav">
                        {navItems.map(([k, icon, label]) => (
                            <button
                                key={k}
                                className={view === k ? 'active' : ''}
                                onClick={() => navigateView(k)}
                            >
                                <span>{icon}</span>
                                {label}
                            </button>
                        ))}
                    </nav>

                    <div className="side-box">
                        <label className="field-label">Active Institutional Profile</label>
                        <div style={{ fontSize: '13px', lineHeight: 1.4 }}>
                            <b>{account.display_name}</b>
                            <div style={{ color: 'var(--color-text-subtle)', marginTop: '2px' }}>{roleMeta.label}</div>
                            <div style={{ color: '#0f766e', fontSize: '11px', marginTop: '4px', fontWeight: 600 }}>
                                {account.institution_name || account.institution_id}
                            </div>
                        </div>

                        {session && (
                            <div style={{ marginTop: '12px', paddingTop: '10px', borderTop: '1px solid var(--color-border)' }}>
                                <small style={{ display: 'block', fontWeight: 700, color: '#0369a1' }}>ACTIVE ENCOUNTER #{session.session_id}</small>
                                <small style={{ display: 'block', marginTop: '2px' }}>{currentCase.title}</small>
                                {simState?.news2 && (
                                    <small style={{ display: 'block', color: simState.news2.total >= 5 ? '#dc2626' : '#059669', fontWeight: 700, marginTop: '2px' }}>
                                        NEWS2: {simState.news2.total} · Clock T+{simState.clock}m
                                    </small>
                                )}
                                <div style={{ display: 'grid', gap: '6px', marginTop: '8px' }}>
                                    <button className="secondary small-btn" onClick={() => setView('encounter')}>
                                        Open Chart →
                                    </button>
                                    {vrPermitted && (
                                        <button
                                            className="vr-launch-btn small-btn"
                                            onClick={() => { window.location.href = `/?vr=1&case=${encodeURIComponent(session.case_id)}`; }}
                                        >
                                            🥽 Enter 3D / VR Bay
                                        </button>
                                    )}
                                </div>
                            </div>
                        )}
                    </div>
                </aside>

                <main className="main">
                    {sessionVerifyError && (
                        <div className="alert error-alert" role="alert" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                            <span><b>Connection notice:</b> {sessionVerifyError}</span>
                            <button type="button" className="secondary small-btn" onClick={() => { setAuthChecking(true); verifySavedSession(); }}>
                                Retry connection
                            </button>
                        </div>
                    )}
                    {err && (
                        <div className="alert error-alert">
                            <b>Action could not be completed:</b> {err}
                        </div>
                    )}

                    {/* HOME: CLINICAL CASES (Learners & Attending Physicians) */}
                    {view === 'home' && isViewAllowedForRole(account, 'home', Boolean(session)) && (
                        <>
                            <div className="hero">
                                <div>
                                    <div className="eyebrow">{roleMeta.label.toUpperCase()} PORTAL</div>
                                    <h1>Practise the decisions<br />that matter in real life.</h1>
                                    <p>Evaluate realistic physiological scenarios, justify targeted diagnostics, prescribe safely on eMAR, and refine multidisciplinary clinical reasoning.</p>
                                    <div className="hero-actions">
                                        {canStartSession && (
                                            <button className="primary" onClick={() => { setMode('practice'); setView('practice-setup'); }}>
                                                Start practice <span>→</span>
                                            </button>
                                        )}
                                        {hasPermission(account, 'osce:submit') && (
                                            <button className="secondary" onClick={() => loadOsceStations(true)}>⏱ OSCE Stations</button>
                                        )}
                                        {vrPermitted && (
                                            <button className="vr-launch-btn" onClick={() => { window.location.href = `/?vr=1&case=${encodeURIComponent(caseId)}`; }}>
                                                🥽 Enter 3D Hospital Bay
                                            </button>
                                        )}
                                    </div>
                                </div>
                                <div className="hero-visual">
                                    <div className="orb orb-a" /><div className="orb orb-b" />
                                    <div className="patient-illustration"><span>{catalog.find(c => c.id === caseId)?.visual || '🩺'}</span></div>
                                    <div className="floating-card vitals-float"><small>CLINICAL ENGINE</small><b>Dynamic Physiology</b><span>ABCDE · Diagnostics · eMAR</span></div>
                                    {vrPermitted && (
                                        <div className="floating-card xr-float" style={{ cursor: 'pointer' }} onClick={() => { window.location.href = `/?vr=1&case=${encodeURIComponent(caseId)}`; }}>
                                            <span>◈</span><b>3D & WebXR Hospital Bay</b><small style={{ display: 'block', color: '#059669', fontSize: '11px', marginTop: '4px' }}>Enter Immersive Ward →</small>
                                        </div>
                                    )}
                                </div>
                            </div>

                            <div className="section-head">
                                <div>
                                    <div className="eyebrow">CURATED CASE LIBRARY</div>
                                    <h2>Select a clinical scenario</h2>
                                    <p>All physiological parameters, lab reference intervals, and safety gates run deterministically inside your institutional workspace.</p>
                                </div>
                                <span className="count-chip">{cases.length} clinical scenarios</span>
                            </div>

                            <div className="case-grid">
                                {cases.map(c => (
                                    <article className={`case-card ${caseId === c.id ? 'chosen' : ''}`} key={c.id} onClick={() => setCaseId(c.id)}>
                                        <div className="case-card-top">
                                            <span className="case-emoji">{c.visual || '🩺'}</span>
                                            <span className="case-status">
                                                {c.reviewed_status === 'draft' ? 'DRAFT · REVIEW PENDING' : (c.specialty || 'CLINICAL SCENARIO').toUpperCase()}
                                            </span>
                                        </div>
                                        <h3>{c.title}</h3>
                                        <p>{c.description || c.specialty}</p>
                                        <div className="case-meta"><span>{c.specialty}</span><span>{c.patient || 'Simulated patient'}</span></div>
                                        {canStartSession && (
                                            <button
                                                className="text-action"
                                                onClick={e => {
                                                    e.stopPropagation();
                                                    setCaseId(c.id);
                                                    setMode('practice');
                                                    setView('practice-setup');
                                                }}
                                            >
                                                Practise this case <span>→</span>
                                            </button>
                                        )}
                                    </article>
                                ))}
                            </div>

                            <div className="feature-strip">
                                {[
                                    ['◎', 'Guided practice', 'Real-time physiology, hints & structured debrief'],
                                    ['⏱', 'Standardized OSCE', '8-minute timed stations, rubrics & faculty sign-off'],
                                    ['⌁', 'Indication-gated labs', 'Clinical reasoning checks before test interpretation'],
                                    ['◈', 'Meta Quest WebXR', '3D hospital ward, procedures, spatial audio'],
                                ].map(([i, t, d]) => <div key={t}><span>{i}</span><b>{t}</b><small>{d}</small></div>)}
                            </div>
                        </>
                    )}

                    {/* PRACTICE SETUP */}
                    {view === 'practice-setup' && (
                        <div className="setup-wrap">
                            <button className="back-link" onClick={() => navigateView(getDefaultViewForRole(account))}>← Back</button>
                            <div className="page-title">
                                <div className="eyebrow">LEARNING MODE</div>
                                <h1>Prepare your clinical session</h1>
                                <p>Interact with the patient in plain language, conduct ABCDE examinations, justify diagnostics, and execute safe resuscitation.</p>
                            </div>
                            <div className="setup-card">
                                <div className="setup-patient">
                                    <span>{currentCase.visual || '🩺'}</span>
                                    <div><small>SELECTED SCENARIO</small><h2>{currentCase.title}</h2><p>{currentCase.description || currentCase.specialty}</p></div>
                                </div>
                                <label className="field-label">Choose scenario</label>
                                <select value={caseId} onChange={e => setCaseId(e.target.value)}>
                                    {cases.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
                                </select>
                                <div className="two-fields">
                                    <div>
                                        <label className="field-label">Patient speech pace</label>
                                        <select value={speed} onChange={e => setSpeed(Number(e.target.value))}>
                                            <option value="0.65">Slow and clear</option>
                                            <option value="0.8">Comfortable</option>
                                            <option value="1">Normal</option>
                                        </select>
                                    </div>
                                    <div>
                                        <label className="field-label">Spoken patient replies</label>
                                        <select value={voice ? 'on' : 'off'} onChange={e => setVoice(e.target.value === 'on')}>
                                            <option value="on">Enabled (browser voice)</option>
                                            <option value="off">Text only</option>
                                        </select>
                                    </div>
                                </div>
                                <div style={{ display: 'grid', gap: '8px', marginTop: '14px' }}>
                                    <button className="primary full" disabled={busy} onClick={() => start('practice')}>
                                        {busy ? 'Opening clinical encounter…' : 'Enter consultation room →'}
                                    </button>
                                    {vrPermitted && (
                                        <button
                                            className="vr-launch-btn full"
                                            type="button"
                                            onClick={() => { window.location.href = `/?vr=1&case=${encodeURIComponent(caseId)}`; }}
                                        >
                                            🥽 Launch Directly in 3D / VR Ward Bay
                                        </button>
                                    )}
                                </div>
                            </div>
                        </div>
                    )}

                    {/* EXAM JOIN */}
                    {view === 'exam' && isViewAllowedForRole(account, 'exam', Boolean(session)) && (
                        <div className="setup-wrap">
                            <div className="page-title">
                                <div className="eyebrow">CONTROLLED ASSESSMENT</div>
                                <h1>Join an examination</h1>
                                <p>Enter the examination code issued by your educator. Case diagnosis and rubric criteria remain hidden until faculty release.</p>
                            </div>
                            <div className="setup-card exam-join">
                                <div className="exam-symbol">▣</div>
                                <h2>Enter examination code</h2>
                                <label className="field-label">Institutional exam code</label>
                                <input value={examCode} onChange={e => setExamCode(e.target.value.toUpperCase())} placeholder="e.g. 7K2P9Q" maxLength={12} />
                                <div className="exam-rules">
                                    <b>During controlled examinations</b>
                                    <ul>
                                        <li>Formative hints and hidden diagnostic solutions remain locked.</li>
                                        <li>State the clinical indication when requesting investigations.</li>
                                        <li>Your clinical actions and handover are audit-logged for faculty assessment.</li>
                                    </ul>
                                </div>
                                <button className="primary full" disabled={busy || !examCode.trim()} onClick={() => start('exam')}>
                                    {busy ? 'Joining examination…' : 'Begin examination →'}
                                </button>
                            </div>
                        </div>
                    )}

                    {/* OSCE STATIONS */}
                    {view === 'osce' && isViewAllowedForRole(account, 'osce', Boolean(session)) && (
                        <div className="educator-page">
                            <div className="page-title">
                                <div className="eyebrow">STRUCTURED CLINICAL ASSESSMENT</div>
                                <h1>OSCE Examination Stations</h1>
                                <p>Timed 8-minute Objective Structured Clinical Examination stations with candidate door instructions, 5-domain evaluation, and faculty certification.</p>
                            </div>
                            <div className="osce-station-grid">
                                {osceStations.map(st => (
                                    <article className="osce-card" key={st.station_id}>
                                        <div className="osce-card-header">
                                            <span className="osce-badge">{st.specialty}</span>
                                            <span className="osce-time-badge">⏱ {st.duration_minutes || 8} min</span>
                                        </div>
                                        <h3 style={{ margin: '8px 0 4px', fontSize: '18px', fontWeight: 700 }}>{st.title}</h3>
                                        <small style={{ color: 'var(--color-text-subtle)', display: 'block', marginBottom: '8px' }}>Station ID: {st.station_id}</small>
                                        <div className="osce-instructions-box">
                                            <small style={{ fontWeight: 700, color: '#1e40af', display: 'block', marginBottom: '4px' }}>CANDIDATE DOOR INSTRUCTIONS</small>
                                            <p style={{ margin: 0, fontSize: '13px', lineHeight: 1.4 }}>{st.candidate_instructions}</p>
                                        </div>
                                        <div className="osce-domains-preview">
                                            <span className="osce-domain-chip">1. Communication (20%)</span>
                                            <span className="osce-domain-chip">2. ABCDE Exam (25%)</span>
                                            <span className="osce-domain-chip">3. Diagnostics (20%)</span>
                                            <span className="osce-domain-chip">4. Resus/Safety (20%)</span>
                                            <span className="osce-domain-chip">5. SBAR Handover (15%)</span>
                                        </div>
                                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '14px', paddingTop: '10px', borderTop: '1px solid var(--color-border)' }}>
                                            <span style={{ fontSize: '12px', fontWeight: 600, color: '#059669' }}>Pass Mark: {st.pass_mark || 70}%</span>
                                            {canStartSession && (
                                                <button className="primary small-btn" disabled={busy} onClick={() => startOsceStation(st)}>
                                                    Enter OSCE Station →
                                                </button>
                                            )}
                                        </div>
                                    </article>
                                ))}
                            </div>
                        </div>
                    )}

                    {/* HOSPITAL CENSUS & BEDS */}
                    {view === 'hospital' && isViewAllowedForRole(account, 'hospital', Boolean(session)) && (
                        <div className="educator-page">
                            <div className="page-title">
                                <div className="eyebrow">TEACHING HOSPITAL OPERATIONS</div>
                                <h1>Hospital Census, Triage & Bed Board</h1>
                                <p>Real-time emergency queue, department bed allocation, clinical safety escalations, and patient intake.</p>
                            </div>
                            {hospitalOverviewData && (
                                <>
                                    <div className="feature-strip" style={{ marginBottom: '16px' }}>
                                        <div><span>🛏️</span><b>{hospitalOverviewData.metrics?.occupied_beds}/{hospitalOverviewData.metrics?.total_beds} Beds Occupied ({hospitalOverviewData.metrics?.occupancy_rate_percent}%)</b><small>{hospitalOverviewData.metrics?.available_beds} beds available across wards</small></div>
                                        <div><span>🚨</span><b>{hospitalOverviewData.metrics?.emergency_department_active} Resus Bays Active</b><small>{hospitalOverviewData.metrics?.patients_awaiting_triage} patients awaiting triage</small></div>
                                        <div><span>🧪</span><b>{hospitalOverviewData.metrics?.investigations_processed} Diagnostic Orders</b><small>{hospitalOverviewData.metrics?.critical_results_count} priority/critical findings</small></div>
                                        <div><span>💊</span><b>{hospitalOverviewData.metrics?.prescriptions_total} eMAR Orders</b><small>{hospitalOverviewData.metrics?.pharmacist_safety_interceptions} safety checks flagged</small></div>
                                    </div>
                                    {hospitalOverviewData.alerts?.length > 0 && (
                                        <div className="alert critical-alert" style={{ marginBottom: '16px' }}>
                                            <div>
                                                <b>Active Clinical Escalation Alerts</b>
                                                <ul>{hospitalOverviewData.alerts.map(a => <li key={a.id}><b>[{a.department}] {a.title}:</b> {a.detail}</li>)}</ul>
                                            </div>
                                        </div>
                                    )}
                                    <section className="panel" style={{ marginBottom: '16px' }}>
                                        <div className="panel-heading">
                                            <div><small>EMERGENCY & INPATIENT CENSUS</small><h2>Registered patients & triage queue</h2></div>
                                            <span className="count-chip">{hospitalOverviewData.patients?.length || 0} patients</span>
                                        </div>
                                        {hospitalOverviewData.patients?.length ? (
                                            <div className="table-wrap">
                                                <table>
                                                    <thead><tr><th>MRN</th><th>Patient</th><th>Age / Sex</th><th>Chief Complaint</th><th>Allergies</th><th>Triage Priority</th><th>Location</th><th>Action</th></tr></thead>
                                                    <tbody>
                                                        {hospitalOverviewData.patients.map(pt => (
                                                            <tr key={pt.patient_id}>
                                                                <td><b>{pt.mrn}</b></td>
                                                                <td>{pt.full_name}</td>
                                                                <td>{pt.age} · {pt.sex}</td>
                                                                <td>{pt.chief_complaint}</td>
                                                                <td>{pt.allergies}</td>
                                                                <td><span className={pt.triage_priority.includes('P1') ? 'warn-tag' : 'good-tag'}>{pt.triage_priority}</span></td>
                                                                <td>{pt.assigned_bed_id || pt.current_department.toUpperCase()}</td>
                                                                <td>
                                                                    {canStartSession ? (
                                                                        <button className="text-action" onClick={() => { setCaseId(pt.case_id); start('practice', pt.case_id); }}>
                                                                            Receive patient →
                                                                        </button>
                                                                    ) : (
                                                                        <span style={{ color: '#64748b', fontSize: '12px' }}>Census view only</span>
                                                                    )}
                                                                </td>
                                                            </tr>
                                                        ))}
                                                    </tbody>
                                                </table>
                                            </div>
                                        ) : (
                                            <div className="empty-state">No registered patients in this institution's active queue yet.</div>
                                        )}
                                    </section>
                                    <div className="educator-grid">
                                        <section className="panel">
                                            <div className="panel-heading"><div><small>BED ALLOCATION BOARD</small><h2>Ward & Resus Beds</h2></div></div>
                                            <div className="table-wrap">
                                                <table>
                                                    <thead><tr><th>Bed ID</th><th>Department</th><th>Status</th><th>Assigned Case</th></tr></thead>
                                                    <tbody>
                                                        {(hospitalOverviewData.beds || []).map(b => (
                                                            <tr key={b.bed_id}>
                                                                <td><b>{b.bed_id}</b></td>
                                                                <td>{b.department_name}</td>
                                                                <td><span className={b.status === 'available' ? 'good-tag' : 'warn-tag'}>{b.status.toUpperCase()}</span></td>
                                                                <td>{b.case_id || 'Available'}</td>
                                                            </tr>
                                                        ))}
                                                    </tbody>
                                                </table>
                                            </div>
                                        </section>
                                        {canRegisterPatient && (
                                            <section className="panel">
                                                <div className="panel-heading"><div><small>PATIENT INTAKE DESK</small><h2>Register patient arrival</h2></div></div>
                                                <label className="field-label">Patient full name</label>
                                                <input value={regName} onChange={e => setRegName(e.target.value)} placeholder="e.g. Samuel Kamanzi" />
                                                <div className="two-fields">
                                                    <div><label className="field-label">Age</label><input type="number" value={regAge} onChange={e => setRegAge(e.target.value)} /></div>
                                                    <div><label className="field-label">Sex</label><input value={regSex} onChange={e => setRegSex(e.target.value)} /></div>
                                                </div>
                                                <label className="field-label">Linked scenario</label>
                                                <select value={regCaseId} onChange={e => setRegCaseId(e.target.value)}>
                                                    {cases.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
                                                </select>
                                                <label className="field-label">Triage priority</label>
                                                <select value={regPriority} onChange={e => setRegPriority(e.target.value)}>
                                                    <option value="P1 - Immediate (Red)">P1 - Immediate (Red)</option>
                                                    <option value="P2 - Very Urgent (Orange)">P2 - Very Urgent (Orange)</option>
                                                    <option value="P3 - Urgent (Yellow)">P3 - Urgent (Yellow)</option>
                                                    <option value="P4 - Standard (Green)">P4 - Standard (Green)</option>
                                                </select>
                                                <label className="field-label">Presenting chief complaint</label>
                                                <input value={regComplaint} onChange={e => setRegComplaint(e.target.value)} placeholder="Acute dyspnoea and fever" />
                                                <button className="primary full" disabled={busy || !regName.trim() || !regComplaint.trim()} onClick={registerNewPatient}>
                                                    Register patient arrival →
                                                </button>
                                            </section>
                                        )}
                                    </div>
                                </>
                            )}
                        </div>
                    )}

                    {/* SPECIALIST QUEUE WORKLIST (Pharmacist, Lab Scientist, Radiologist) */}
                    {view === 'worklist' && SPECIALIST_QUEUE_ROLES.has(account.role) && (
                        <WorklistView account={account} onError={setErr} />
                    )}

                    {/* TABBED CLINICAL ENCOUNTER VIEW (Learners & Bedside Clinical Staff) */}
                    {view === 'encounter' && session && (
                        <EncounterView
                            account={account}
                            session={session}
                            currentCase={currentCase}
                            vitals={vitals}
                            appearance={appearance}
                            simState={simState}
                            timeLeft={timeLeft}
                            osceTimeLeft={osceTimeLeft}
                            osceWarningBell={osceWarningBell}
                            activeOsceStation={activeOsceStation}
                            concludeAndEvaluateOsce={concludeAndEvaluateOsce}
                            workflowState={workflowState}
                            examManoeuvres={examManoeuvres}
                            bedsideInterventions={bedsideInterventions}
                            examFindings={examFindings}
                            performExam={performExam}
                            performIntervention={performIntervention}
                            messages={messages}
                            draft={draft}
                            setDraft={setDraft}
                            send={send}
                            voice={voice}
                            speak={speak}
                            hintVisible={hintVisible}
                            setHintVisible={setHintVisible}
                            tests={tests}
                            investigation={investigation}
                            setInvestigation={setInvestigation}
                            indication={indication}
                            setIndication={setIndication}
                            orderTest={orderTest}
                            results={results}
                            acknowledgeResult={acknowledgeResult}
                            ImagingPreview={ImagingPreview}
                            defaultMedications={defaultMedications}
                            medId={medId}
                            setMedId={setMedId}
                            medIndication={medIndication}
                            setMedIndication={setMedIndication}
                            prescribeMedication={prescribeMedication}
                            prescriptions={prescriptions}
                            administerRxOnEmar={administerRxOnEmar}
                            aiTeamMembers={aiTeamMembers}
                            selectedAgent={selectedAgent}
                            setSelectedAgent={setSelectedAgent}
                            agentInput={agentInput}
                            setAgentInput={setAgentInput}
                            consultTeamAgent={consultTeamAgent}
                            agentLogs={agentLogs}
                            noteType={noteType}
                            setNoteType={setNoteType}
                            noteSubj={noteSubj}
                            setNoteSubj={setNoteSubj}
                            noteObj={noteObj}
                            setNoteObj={setNoteObj}
                            noteAss={noteAss}
                            setNoteAss={setNoteAss}
                            notePlan={notePlan}
                            setNotePlan={setNotePlan}
                            submitClinicalNote={submitClinicalNote}
                            clinicalNotes={clinicalNotes}
                            sbarAction={sbarAction}
                            setSbarAction={setSbarAction}
                            sbarTargetDept={sbarTargetDept}
                            setSbarTargetDept={setSbarTargetDept}
                            sbarSit={sbarSit}
                            setSbarSit={setSbarSit}
                            sbarBg={sbarBg}
                            setSbarBg={setSbarBg}
                            sbarAss={sbarAss}
                            setSbarAss={setSbarAss}
                            sbarRec={sbarRec}
                            setSbarRec={setSbarRec}
                            submitHandover={submitHandover}
                            handoverHistory={handoverHistory}
                            differential={differential}
                            setDifferential={setDifferential}
                            diagnosis={diagnosis}
                            setDiagnosis={setDiagnosis}
                            managementOptions={managementOptions}
                            management={management}
                            toggleManagement={toggleManagement}
                            reflection={reflection}
                            setReflection={setReflection}
                            finish={finish}
                            busy={busy}
                        />
                    )}

                    {/* REPORT & OSCE REPORT */}
                    {view === 'report' && report && (
                        <div className="report-page">
                            <div className="page-title">
                                <div className="eyebrow">SESSION COMPLETE</div>
                                <h1>Clinical performance report</h1>
                                <p>Case {report.case_id} · {report.mode === 'exam' ? 'Examination submission' : 'Practice debrief'} · {report.status}</p>
                            </div>
                            <div className="report-top">
                                {report.mode !== 'exam' && (
                                    <div className="score-card">
                                        <small>FORMATIVE PERFORMANCE SCORE</small>
                                        <strong>{report.score}<span>/100</span></strong>
                                        <div className="score-bar"><i style={{ width: `${report.score}%` }} /></div>
                                        <p>Formative encounter debrief aligned to your curriculum rubric.</p>
                                    </div>
                                )}
                                {report.mode === 'exam' ? (
                                    <div className="report-summary">
                                        <small>EXAMINATION SUBMITTED</small>
                                        <h2>Awaiting educator review</h2>
                                        <p>{report.summary}</p>
                                        {report.time_expired && <div className="report-pills"><span>Time expired before submission</span></div>}
                                    </div>
                                ) : (
                                    <div className="report-summary">
                                        <small>CASE REVEAL AFTER PRACTICE</small>
                                        <h2>{report.hidden_case_diagnosis}</h2>
                                        <p>{report.summary}</p>
                                        <div className="report-pills">
                                            <span>{report.investigations_ordered} investigations</span>
                                            <span>{report.critical_flags?.length || 0} critical flags</span>
                                            <span>{report.unnecessary_or_unvalidated_tests?.length || 0} tests to review</span>
                                            {report.time_expired && <span>Time expired</span>}
                                        </div>
                                    </div>
                                )}
                            </div>
                            {report.mode !== 'exam' && report.critical_flags?.length > 0 && (
                                <div className="alert critical-alert">
                                    <b>Safety flags to review</b>
                                    <ul>{report.critical_flags.map(x => <li key={x}>{x}</li>)}</ul>
                                </div>
                            )}
                            {report.mode !== 'exam' && (
                                <section className="panel">
                                    <div className="panel-heading"><div><small>RUBRIC CHECKS</small><h2>Domain feedback</h2></div></div>
                                    <div className="domain-list">
                                        {report.domains?.map(d => (
                                            <div key={d.domain} className="domain-row">
                                                <span className={d.status === 'evidence observed' ? 'domain-ok' : 'domain-review'}>{d.status === 'evidence observed' ? '✓' : '!'}</span>
                                                <div><b>{d.domain}</b><p>{d.feedback}</p></div>
                                                <small>{d.status}</small>
                                            </div>
                                        ))}
                                    </div>
                                </section>
                            )}
                            <section className="panel">
                                <div className="panel-heading"><div><small>CONTINUE LEARNING</small><h2>Suggested next steps</h2></div></div>
                                <ul className="report-next">{report.next_steps?.map(x => <li key={x}>{x}</li>)}</ul>
                                <button className="primary" onClick={() => { resetEncounter(); setView(getDefaultViewForRole(account)); }}>
                                    Return to Portal →
                                </button>
                            </section>
                        </div>
                    )}

                    {view === 'osce-report' && activeOsceEvaluation && (
                        <div className="report-page">
                            <div className="page-title">
                                <div className="eyebrow">ASSESSMENT SCORECARD</div>
                                <h1>OSCE Evaluation & Faculty Verification</h1>
                                <p>Station: {activeOsceEvaluation.station_title || activeOsceEvaluation.station_id} · Candidate: {activeOsceEvaluation.learner_name} · Session #{activeOsceEvaluation.session_id}</p>
                            </div>
                            <div className={`scorecard-banner ${activeOsceEvaluation.pass_status || 'fail'}`}>
                                <div>
                                    <div className="scorecard-score-big">{activeOsceEvaluation.percentage}%</div>
                                    <small style={{ textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                                        {activeOsceEvaluation.total_score} points earned · Pass Mark: {activeOsceEvaluation.pass_mark || 70}%
                                    </small>
                                </div>
                                <span className={`good-tag ${activeOsceEvaluation.pass_status === 'pass' ? '' : 'warn-tag'}`} style={{ fontSize: '16px', padding: '6px 14px' }}>
                                    {String(activeOsceEvaluation.pass_status).toUpperCase()}
                                </span>
                            </div>
                            {activeOsceEvaluation.critical_fail && (
                                <div className="alert critical-alert" style={{ margin: '16px 0' }}>
                                    <b>⚠️ CRITICAL SAFETY VIOLATION TRIGGERED — STATION FAILED</b>
                                    <ul>{(activeOsceEvaluation.critical_reasons || []).map((cr, i) => <li key={i}><b>{cr}</b></li>)}</ul>
                                </div>
                            )}
                            <section className="panel" style={{ marginTop: '16px' }}>
                                <div className="panel-heading"><div><small>5-DOMAIN OBJECTIVE RUBRIC</small><h2>Competency Breakdown</h2></div></div>
                                {(activeOsceEvaluation.domain_scores || []).map(d => {
                                    const pct = Math.round((d.score / (d.max_score || 1)) * 100);
                                    const barClass = pct >= 75 ? 'bar-pass' : (pct >= 60 ? 'bar-warn' : 'bar-fail');
                                    return (
                                        <div key={d.domain_id} style={{ marginBottom: '16px' }}>
                                            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '4px' }}>
                                                <b>{d.domain_title}</b>
                                                <span><b>{d.score}</b> / {d.max_score} pts ({pct}%)</span>
                                            </div>
                                            <div className="domain-bar-bg"><div className={`domain-bar-fill ${barClass}`} style={{ width: `${Math.min(100, pct)}%` }} /></div>
                                            <small style={{ color: 'var(--color-text-subtle)', display: 'block', marginTop: '4px' }}>{d.feedback}</small>
                                        </div>
                                    );
                                })}
                            </section>
                            <section className="panel" style={{ marginTop: '16px' }}>
                                <div className="panel-heading"><div><small>EXAMINER DEBRIEF</small><h2>Qualitative Observation</h2></div></div>
                                <p style={{ fontSize: '14px', lineHeight: 1.6 }}>{activeOsceEvaluation.ai_examiner_feedback}</p>
                            </section>
                            <div style={{ display: 'flex', gap: '12px', marginTop: '20px' }}>
                                <button className="primary" onClick={() => openSessionReplay(activeOsceEvaluation.session_id)}>Scrub Session Replay Timeline ⎘</button>
                                <button className="secondary" onClick={() => loadStudentPortfolio(true)}>View Portfolio →</button>
                                <button className="secondary" onClick={() => loadOsceStations(true)}>Return to OSCE Stations</button>
                            </div>
                        </div>
                    )}

                    {/* STUDENT PORTFOLIO */}
                    {view === 'portfolio' && LEARNER_ROLES.has(account.role) && (
                        <div className="educator-page">
                            <div className="page-title">
                                <div className="eyebrow">PERSONAL LEARNING PORTFOLIO</div>
                                <h1>{studentPortfolioData?.learner_name || account.display_name}'s Portfolio</h1>
                                <p>Longitudinal competency progress across 5 OSCE domains, completed attempts, and targeted remediation guidance.</p>
                            </div>
                            {studentPortfolioData ? (
                                <>
                                    <div className="analytics-metric-grid">
                                        <div className="metric-card"><small>OSCE Stations Attempted</small><div className="metric-value">{studentPortfolioData.total_osce_encounters}</div></div>
                                        <div className="metric-card"><small>Stations Passed</small><div className="metric-value">{studentPortfolioData.passes}</div></div>
                                        <div className="metric-card"><small>Pass Rate</small><div className="metric-value">{studentPortfolioData.pass_rate_percentage}%</div></div>
                                        <div className="metric-card"><small>Average Score</small><div className="metric-value">{studentPortfolioData.average_score_percentage}%</div></div>
                                    </div>
                                    {studentPortfolioData.remediation_topics?.length > 0 && (
                                        <div className="alert" style={{ background: '#fffbeb', border: '1px solid #f59e0b', color: '#92400e', marginBottom: '16px' }}>
                                            <b>🎯 TARGETED REMEDIATION RECOMMENDATIONS</b>
                                            <ul style={{ margin: '6px 0 0', paddingLeft: '20px' }}>
                                                {studentPortfolioData.remediation_topics.map((t, idx) => <li key={idx}><b>{t.title}:</b> {t.recommendation}</li>)}
                                            </ul>
                                        </div>
                                    )}
                                    <section className="panel" style={{ marginBottom: '16px' }}>
                                        <div className="panel-heading"><div><small>5-DOMAIN COMPETENCY PROFILE</small><h2>Clinical Mastery Breakdown</h2></div></div>
                                        {(studentPortfolioData.radar_profile || []).map(r => {
                                            const barClass = r.score_percentage >= 75 ? 'bar-pass' : (r.score_percentage >= 60 ? 'bar-warn' : 'bar-fail');
                                            return (
                                                <div key={r.domain_id} style={{ marginBottom: '16px' }}>
                                                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '4px' }}>
                                                        <b>{r.title}</b>
                                                        <span><span className={r.status === 'proficient' ? 'good-tag' : 'warn-tag'}>{r.status.toUpperCase()}</span> <b style={{ marginLeft: '8px' }}>{r.score_percentage}%</b></span>
                                                    </div>
                                                    <div className="domain-bar-bg"><div className={`domain-bar-fill ${barClass}`} style={{ width: `${Math.min(100, r.score_percentage)}%` }} /></div>
                                                </div>
                                            );
                                        })}
                                    </section>
                                    {studentPortfolioData.recent_evaluations?.length > 0 && (
                                        <section className="panel">
                                            <div className="panel-heading"><div><small>STATION HISTORY</small><h2>My OSCE Evaluations</h2></div><span className="count-chip">{studentPortfolioData.recent_evaluations.length}</span></div>
                                            <div className="table-wrap">
                                                <table>
                                                    <thead><tr><th>Station</th><th>Date</th><th>Score</th><th>Status</th><th>Faculty Sign-off</th><th>Actions</th></tr></thead>
                                                    <tbody>
                                                        {studentPortfolioData.recent_evaluations.map(ev => (
                                                            <tr key={ev.evaluation_id}>
                                                                <td><b>{ev.station_title || ev.station_id}</b></td>
                                                                <td>{ev.created_at?.slice(0, 16)}</td>
                                                                <td><b>{ev.percentage}%</b></td>
                                                                <td><span className={ev.pass_status === 'pass' ? 'good-tag' : 'warn-tag'}>{ev.pass_status.toUpperCase()}</span></td>
                                                                <td>{ev.is_certified ? <span className="good-tag">✓ Certified ({ev.faculty_reviewer_name})</span> : <span className="case-status">Pending Review</span>}</td>
                                                                <td><button className="text-action" onClick={() => openSessionReplay(ev.session_id)}>Replay ⎘</button></td>
                                                            </tr>
                                                        ))}
                                                    </tbody>
                                                </table>
                                            </div>
                                        </section>
                                    )}
                                </>
                            ) : (
                                <div className="empty-state">No completed encounters recorded yet. Complete a practice or OSCE station to populate your portfolio.</div>
                            )}
                            {portfolioData?.recent_sessions?.length > 0 && (
                                <section className="panel" style={{ marginTop: '16px' }}>
                                    <div className="panel-heading"><div><small>RECENT ENCOUNTERS</small><h2>Practice History</h2></div></div>
                                    <div className="table-wrap">
                                        <table>
                                            <thead><tr><th>Session</th><th>Case</th><th>Mode</th><th>Score</th><th>Action</th></tr></thead>
                                            <tbody>
                                                {portfolioData.recent_sessions.map(s => (
                                                    <tr key={s.id}>
                                                        <td>#{s.id}</td>
                                                        <td>{s.case_id}</td>
                                                        <td>{s.mode}</td>
                                                        <td>{s.score ?? '—'}</td>
                                                        <td><button className="text-action" onClick={() => openSessionReplay(s.id)}>Replay ⎘</button></td>
                                                    </tr>
                                                ))}
                                            </tbody>
                                        </table>
                                    </div>
                                </section>
                            )}
                        </div>
                    )}

                    {/* AI WORKFORCE DIRECTORY */}
                    {view === 'team' && (
                        <div className="educator-page">
                            <div className="page-title">
                                <div className="eyebrow">MULTIDISCIPLINARY CARE DIRECTORY</div>
                                <h1>Clinical Workforce</h1>
                                <p>Specialized hospital colleagues grounded in real-time patient physiology, validated diagnostic protocols, and clinical safety rules.</p>
                            </div>
                            <div className="case-grid">
                                {(agentRegistry.length ? agentRegistry : aiTeamMembers.map(a => ({ agent_id: a.id, name: a.name, title: a.role, department: 'Clinical Operations', available_tools: [] }))).map(ag => (
                                    <article className="case-card" key={ag.agent_id}>
                                        <div className="case-card-top"><span className="case-status">{(ag.role || 'CLINICAL AGENT').toUpperCase()}</span></div>
                                        <h3>{ag.name}</h3>
                                        <p>{ag.title} · {ag.department}</p>
                                        <div className="case-meta"><span>Tools: {(ag.available_tools || []).join(', ') || 'Advisory'}</span></div>
                                        {session && (
                                            <button className="text-action" onClick={() => { setSelectedAgent(ag.agent_id); setView('encounter'); }}>
                                                Consult in active encounter →
                                            </button>
                                        )}
                                    </article>
                                ))}
                            </div>
                        </div>
                    )}

                    {/* EDUCATOR CONSOLE (Strict Academic Faculty Roles Only) */}
                    {view === 'educator' && EDUCATOR_ROLES.has(account.role) && (
                        <EducatorConsoleView
                            account={account}
                            educatorTab={educatorTab}
                            setEducatorTab={setEducatorTab}
                            educatorAnalytics={educatorAnalytics}
                            educatorOsceEvaluations={educatorOsceEvaluations}
                            setCertifyModalEvaluation={setCertifyModalEvaluation}
                            setCertifyReviewer={setCertifyReviewer}
                            setCertifyNotes={setCertifyNotes}
                            setCertifyIsApproved={setCertifyIsApproved}
                            setCertifyScores={setCertifyScores}
                            openSessionReplay={openSessionReplay}
                            examTitle={examTitle}
                            setExamTitle={setExamTitle}
                            selectedCaseForExam={selectedCaseForExam}
                            setSelectedCaseForExam={setSelectedCaseForExam}
                            cases={cases}
                            examDuration={examDuration}
                            setExamDuration={setExamDuration}
                            passMark={passMark}
                            setPassMark={setPassMark}
                            createExam={createExam}
                            createdExam={createdExam}
                            examList={examList}
                            closeExam={closeExam}
                            caseLibraryData={caseLibraryData}
                            draftTopic={draftTopic}
                            setDraftTopic={setDraftTopic}
                            draftSpecialty={draftSpecialty}
                            setDraftSpecialty={setDraftSpecialty}
                            draftLevel={draftLevel}
                            setDraftLevel={setDraftLevel}
                            draftObjectives={draftObjectives}
                            setDraftObjectives={setDraftObjectives}
                            sourceRefs={sourceRefs}
                            setSourceRefs={setSourceRefs}
                            sourceNotes={sourceNotes}
                            setSourceNotes={setSourceNotes}
                            generateCaseDraft={generateCaseDraft}
                            draftBusy={draftBusy}
                            generatedCase={generatedCase}
                            caseReviewer={caseReviewer}
                            setCaseReviewer={setCaseReviewer}
                            reviewNotes={reviewNotes}
                            setReviewNotes={setReviewNotes}
                            publishGeneratedCase={publishGeneratedCase}
                            publishedCase={publishedCase}
                            sessions={sessions}
                            onError={setErr}
                        />
                    )}

                    {/* INSTITUTION / HOSPITAL / PLATFORM ADMIN CONSOLE */}
                    {view === 'admin' && ADMIN_ROLES.has(account.role) && (
                        <AdminConsoleView
                            account={account}
                            auditLogs={auditLogs}
                            auditTotal={auditTotal}
                            auditDept={auditDept}
                            setAuditDept={setAuditDept}
                            auditOutcome={auditOutcome}
                            setAuditOutcome={setAuditOutcome}
                            chainStatus={chainStatus}
                            auditBusy={auditBusy}
                            loadAuditLogs={loadAuditLogs}
                            institutions={institutions}
                            tenantBusy={tenantBusy}
                            loadInstitutions={loadInstitutions}
                            selectedTenantUsage={selectedTenantUsage}
                            setSelectedTenantUsage={setSelectedTenantUsage}
                            inspectTenantUsage={inspectTenantUsage}
                            toggleTenantSuspension={toggleTenantSuspension}
                            onOpenScimModal={(instId) => { setScimModalTenantId(instId); setScimGeneratedToken(null); }}
                            onError={setErr}
                        />
                    )}
                </main>
            </div>

            {/* MODAL 1: FACULTY REVIEW & CERTIFICATION */}
            {certifyModalEvaluation && (
                <div className="modal-overlay" onClick={() => setCertifyModalEvaluation(null)}>
                    <div className="modal-content" onClick={e => e.stopPropagation()}>
                        <div className="modal-header">
                            <div>
                                <small style={{ color: '#1e40af', fontWeight: 700 }}>CLINICAL FACULTY CERTIFICATION</small>
                                <h3 style={{ margin: '4px 0 0' }}>Evaluation #{certifyModalEvaluation.evaluation_id}</h3>
                            </div>
                            <button className="secondary small-btn" onClick={() => setCertifyModalEvaluation(null)}>✕</button>
                        </div>
                        <div className="modal-body">
                            <p style={{ margin: '0 0 12px', color: 'var(--color-text-subtle)' }}>
                                Candidate: <b>{certifyModalEvaluation.learner_name}</b> · Station: <b>{certifyModalEvaluation.station_title || certifyModalEvaluation.station_id}</b> · AI Examiner Score: <b>{certifyModalEvaluation.percentage}%</b>
                            </p>
                            <div style={{ padding: '10px 12px', background: '#f8fafc', borderRadius: '8px', border: '1px solid #cbd5e1', marginBottom: '14px', fontSize: '13px' }}>
                                <b>Attesting Reviewer:</b> {account.display_name} ({roleMeta.label})
                            </div>
                            <div style={{ marginBottom: '16px' }}>
                                <label className="field-label">Domain Score Adjustments (Optional Faculty Override)</label>
                                {(certifyModalEvaluation.domain_scores || []).map(ds => (
                                    <div key={ds.domain_id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid #f1f5f9' }}>
                                        <span style={{ fontSize: '13px' }}>{ds.domain_title} (max {ds.max_score} pts):</span>
                                        <input
                                            type="number"
                                            min="0"
                                            max={ds.max_score}
                                            value={certifyScores[ds.domain_id] !== undefined ? certifyScores[ds.domain_id] : ds.score}
                                            onChange={e => setCertifyScores(p => ({ ...p, [ds.domain_id]: parseFloat(e.target.value) || 0 }))}
                                            style={{ width: '80px', textAlign: 'right' }}
                                        />
                                    </div>
                                ))}
                            </div>
                            <label className="field-label">Faculty Supervisory Notes & Feedback</label>
                            <textarea rows={4} value={certifyNotes} onChange={e => setCertifyNotes(e.target.value)} placeholder="Record clinical reasoning, safety, and communication feedback..." />
                            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', marginTop: '12px', cursor: 'pointer' }}>
                                <input type="checkbox" checked={certifyIsApproved} onChange={e => setCertifyIsApproved(e.target.checked)} />
                                <b>Certify evaluation as verified clinical faculty assessment</b>
                            </label>
                        </div>
                        <div className="modal-footer">
                            <button className="secondary" onClick={() => setCertifyModalEvaluation(null)}>Cancel</button>
                            <button className="primary" disabled={busy} onClick={submitFacultyReview}>
                                {busy ? 'Saving...' : 'Sign & Certify Evaluation →'}
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* MODAL 2: SCRUBBABLE SESSION REPLAY */}
            {activeSessionReplay && (
                <div className="modal-overlay" onClick={() => setActiveSessionReplay(null)}>
                    <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '960px' }}>
                        <div className="modal-header">
                            <div>
                                <small style={{ color: '#0369a1', fontWeight: 700 }}>CLINICAL ENCOUNTER REPLAY</small>
                                <h3 style={{ margin: '4px 0 0' }}>Encounter #{activeSessionReplay.session_id} Timeline</h3>
                            </div>
                            <button className="secondary small-btn" onClick={() => setActiveSessionReplay(null)}>✕</button>
                        </div>
                        <div className="modal-body">
                            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '12px', fontSize: '13px' }}>
                                <span>Candidate: <b>{activeSessionReplay.learner_name}</b> · Patient: <b>{activeSessionReplay.patient_name || activeSessionReplay.case_id}</b></span>
                                <span>Total Events: <b>{activeSessionReplay.total_steps}</b></span>
                            </div>
                            {activeSessionReplay.timeline?.length > 0 ? (
                                <>
                                    <div className="replay-scrubber">
                                        <button className="secondary small-btn" disabled={replayStepIndex === 0} onClick={() => setReplayStepIndex(i => Math.max(0, i - 1))}>← Previous</button>
                                        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flex: 1, margin: '0 16px' }}>
                                            <input type="range" min="0" max={activeSessionReplay.total_steps - 1} value={replayStepIndex} onChange={e => setReplayStepIndex(Number(e.target.value))} style={{ flex: 1 }} />
                                            <span style={{ fontWeight: 700, fontSize: '13px', minWidth: '90px', textAlign: 'right' }}>Step {replayStepIndex + 1} / {activeSessionReplay.total_steps}</span>
                                        </div>
                                        <button className="secondary small-btn" disabled={replayStepIndex >= activeSessionReplay.total_steps - 1} onClick={() => setReplayStepIndex(i => Math.min(activeSessionReplay.total_steps - 1, i + 1))}>Next →</button>
                                    </div>
                                    {(() => {
                                        const step = activeSessionReplay.timeline[replayStepIndex];
                                        if (!step) return null;
                                        return (
                                            <div className="replay-card">
                                                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                                                    <div>
                                                        <span className={`replay-badge-category cat-${step.category || 'communication'}`}>{step.category || 'EVENT'}</span>
                                                        <b style={{ fontSize: '15px' }}>{step.title}</b>
                                                    </div>
                                                    <span style={{ fontFamily: 'monospace', fontWeight: 700, color: '#2563eb' }}>{step.relative_time_display || '+00:00'}</span>
                                                </div>
                                                <p style={{ margin: '4px 0 8px', fontSize: '14px' }}><b>Actor:</b> {step.actor_name} ({step.actor_role})</p>
                                                <p style={{ margin: '4px 0 10px', fontSize: '14px', lineHeight: 1.5 }}>{step.headline}</p>
                                                {step.details && (
                                                    <details style={{ background: '#f8fafc', padding: '8px 12px', borderRadius: '6px', border: '1px solid #e2e8f0', marginTop: '8px' }}>
                                                        <summary style={{ fontSize: '12px', fontWeight: 600, color: '#475569', cursor: 'pointer' }}>View Event Payload</summary>
                                                        <pre style={{ fontSize: '11px', margin: '6px 0 0', overflowX: 'auto' }}>{JSON.stringify(step.details, null, 2)}</pre>
                                                    </details>
                                                )}
                                                {step.vitals_snapshot && (
                                                    <div style={{ marginTop: '14px', padding: '10px 14px', background: '#f0fdf4', border: '1px solid #86efac', borderRadius: '8px' }}>
                                                        <small style={{ fontWeight: 700, color: '#166534', display: 'block', marginBottom: '6px' }}>VITALS SNAPSHOT</small>
                                                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '16px', fontSize: '13px' }}>
                                                            <span>HR: <b>{step.vitals_snapshot.hr} bpm</b></span>
                                                            <span>BP: <b>{step.vitals_snapshot.sbp}/{step.vitals_snapshot.dbp} mmHg</b></span>
                                                            <span>RR: <b>{step.vitals_snapshot.rr}/min</b></span>
                                                            <span>Temp: <b>{step.vitals_snapshot.temp} °C</b></span>
                                                            <span>SpO₂: <b>{step.vitals_snapshot.spo2}%</b></span>
                                                        </div>
                                                    </div>
                                                )}
                                            </div>
                                        );
                                    })()}
                                </>
                            ) : (
                                <div className="empty-state">No timeline events recorded for this encounter.</div>
                            )}
                        </div>
                        <div className="modal-footer">
                            <button className="primary" onClick={() => setActiveSessionReplay(null)}>Close Replay</button>
                        </div>
                    </div>
                </div>
            )}

            {/* MODAL 3: SCIM 2.0 DIRECTORY TOKEN GENERATOR */}
            {scimModalTenantId && (
                <div className="modal-overlay" onClick={() => setScimModalTenantId('')}>
                    <div className="modal-content" onClick={e => e.stopPropagation()}>
                        <div className="modal-header">
                            <div>
                                <small style={{ color: '#1e40af', fontWeight: 700 }}>DIRECTORY PROVISIONING</small>
                                <h3 style={{ margin: '4px 0 0' }}>SCIM 2.0 Bearer Token</h3>
                            </div>
                            <button className="secondary small-btn" onClick={() => setScimModalTenantId('')}>✕</button>
                        </div>
                        <div className="modal-body">
                            <p style={{ margin: '0 0 12px', color: 'var(--color-text-subtle)' }}>
                                Issue a scoped SCIM 2.0 bearer secret for Okta, Microsoft Entra ID, or institutional identity sync.
                            </p>
                            <p style={{ fontSize: '13px', margin: '0 0 12px' }}>Institution: <code>{scimModalTenantId}</code></p>
                            <label className="field-label">Token Description</label>
                            <input value={scimTokenDesc} onChange={e => setScimTokenDesc(e.target.value)} placeholder="e.g. Okta Production Sync" />
                            {!scimGeneratedToken ? (
                                <button className="primary full" style={{ marginTop: '12px' }} onClick={() => createScimToken(scimModalTenantId)} disabled={tenantBusy}>
                                    {tenantBusy ? 'Issuing token…' : 'Generate SCIM 2.0 Bearer Token →'}
                                </button>
                            ) : (
                                <div style={{ marginTop: '16px', padding: '12px', background: '#f8fafc', border: '1px solid #cbd5e1', borderRadius: '8px' }}>
                                    <small style={{ color: '#0f172a', fontWeight: 700, display: 'block', marginBottom: '4px' }}>
                                        BEARER SECRET (SAVE NOW — SHOWN ONCE)
                                    </small>
                                    <input
                                        readOnly
                                        value={scimGeneratedToken.scim_token || scimGeneratedToken.raw_token || ''}
                                        style={{ fontFamily: 'monospace', fontSize: '12px', marginBottom: '8px' }}
                                    />
                                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                                        <button
                                            className="secondary small-btn"
                                            onClick={() => navigator.clipboard?.writeText(scimGeneratedToken.scim_token || scimGeneratedToken.raw_token || '')}
                                        >
                                            Copy Secret
                                        </button>
                                        <small style={{ color: '#64748b' }}>
                                            {scimGeneratedToken.expires_at ? `Expires: ${new Date(scimGeneratedToken.expires_at).toLocaleDateString()}` : 'Active institutional SCIM token'}
                                        </small>
                                    </div>
                                </div>
                            )}
                        </div>
                        <div className="modal-footer">
                            <button className="secondary" onClick={() => setScimModalTenantId('')}>Done</button>
                        </div>
                    </div>
                </div>
            )}

            {/* MODAL 4: ACCOUNT PASSWORD SECURITY */}
            {showPasswordModal && (
                <div className="modal-overlay" onClick={() => setShowPasswordModal(false)}>
                    <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '460px' }}>
                        <div className="modal-header">
                            <div>
                                <small style={{ color: '#1e40af', fontWeight: 700 }}>ACCOUNT SECURITY</small>
                                <h3 style={{ margin: '4px 0 0' }}>Change Account Password</h3>
                            </div>
                            <button className="secondary small-btn" onClick={() => setShowPasswordModal(false)}>✕</button>
                        </div>
                        <div className="modal-body">
                            <label className="field-label">Current password</label>
                            <input type="password" value={currentPassword} onChange={e => setCurrentPassword(e.target.value)} />
                            <label className="field-label">New password (min 12 chars)</label>
                            <input type="password" value={newPassword} onChange={e => setNewPassword(e.target.value)} />
                        </div>
                        <div className="modal-footer">
                            <button className="secondary" onClick={() => setShowPasswordModal(false)}>Cancel</button>
                            <button className="primary" disabled={passwordBusy || !currentPassword || newPassword.length < 12} onClick={changePassword}>
                                {passwordBusy ? 'Updating…' : 'Update Password →'}
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* MODAL 5: CLINICAL AI GOVERNANCE & ETHICS POLICY */}
            {showGovernanceModal && (
                <div className="modal-overlay" onClick={() => setShowGovernanceModal(false)}>
                    <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '720px' }}>
                        <div className="modal-header">
                            <div>
                                <small style={{ color: '#0f766e', fontWeight: 700 }}>INSTITUTIONAL CLINICAL GOVERNANCE</small>
                                <h3 style={{ margin: '4px 0 0' }}>Trusted Evidence & Bounded Clinical AI</h3>
                            </div>
                            <button className="secondary small-btn" onClick={() => setShowGovernanceModal(false)}>✕</button>
                        </div>
                        <div className="modal-body">
                            <p style={{ marginTop: 0, color: 'var(--color-text-subtle)' }}>
                                All diagnostic intervals, therapeutic contraindications, physiological deterioration, and exam marking rubrics execute inside the validated deterministic case engine rather than unconstrained model output.
                            </p>
                            <div className="rules-grid">
                                <div>
                                    <h3>Permitted Model Scope</h3>
                                    <ul>
                                        <li>Consistent simulated patient dialogue within verified case bounds.</li>
                                        <li>Clinical draft generation queued for institutional educator review.</li>
                                        <li>Transparent rubric explanations citing approved clinical sources.</li>
                                    </ul>
                                </div>
                                <div>
                                    <h3>Prohibited Actions</h3>
                                    <ul>
                                        <li>Fabricating unconfigured lab values or imaging findings.</li>
                                        <li>Disclosing hidden examination diagnoses before submission.</li>
                                        <li>Auto-publishing cases or high-stakes certification without faculty review.</li>
                                    </ul>
                                </div>
                            </div>
                        </div>
                        <div className="modal-footer">
                            <button className="primary" onClick={() => setShowGovernanceModal(false)}>Close</button>
                        </div>
                    </div>
                </div>
            )}

            <footer className="footer">
                <span>BESTIE CLINICAL SIM · CLINICAL EDUCATION & SIMULATION PLATFORM</span>
                <span>
                    Fictional simulation scenarios ·{' '}
                    <button
                        type="button"
                        onClick={() => setShowGovernanceModal(true)}
                        style={{ background: 'none', border: 'none', padding: 0, color: 'inherit', textDecoration: 'underline', cursor: 'pointer', font: 'inherit' }}
                    >
                        AI Governance & Ethics Policy
                    </button>
                </span>
            </footer>
        </div>
    );
}

function ImagingPreview({ testId }) {
    if (testId === 'chest-xray' || testId === 'ct-chest' || testId === 'ct-trauma') {
        return (
            <div className="imaging-preview">
                <div className="imaging-label">SYNTHETIC RADIOGRAPH SCHEMATIC</div>
                <svg viewBox="0 0 300 170" role="img" aria-label="Synthetic illustrative chest X-ray schematic">
                    <rect width="300" height="170" rx="8" fill="#101a1a" />
                    <path d="M119 17 Q150 8 181 17 L203 42 Q219 65 218 136 Q188 156 150 157 Q112 156 82 136 Q81 65 97 42Z" fill="#263635" stroke="#a6c4b6" strokeWidth="2" />
                    <path d="M143 25 L143 142 M157 25 L157 142" stroke="#d2e5dc" strokeWidth="7" opacity=".75" />
                    <path d="M141 42 Q113 25 101 59 Q91 86 104 126 Q118 142 139 126Z" fill="#0b1213" stroke="#71958a" strokeWidth="2" />
                    <path d="M159 42 Q187 25 199 59 Q209 86 196 126 Q182 142 161 126Z" fill="#0b1213" stroke="#71958a" strokeWidth="2" />
                    <g stroke="#b7d1c4" opacity=".55" fill="none">{[0, 1, 2, 3, 4].map(i => <path key={i} d={`M${101 - i * 2} ${54 + i * 14} Q150 ${38 + i * 14} ${199 + i * 2} ${54 + i * 14}`} strokeWidth="2" />)}</g>
                    {testId === 'chest-xray' && <path d="M165 86 Q185 73 195 90 L192 116 Q178 128 164 113Z" fill="#c4d8cb" opacity=".9" />}
                    <text x="12" y="158" fill="#a8c9b9" fontSize="8">SIMULATED · EDUCATIONAL ONLY</text>
                </svg>
                <small>Illustrative schematic for clinical training.</small>
            </div>
        );
    }
    if (testId === 'ct-head') {
        return (
            <div className="imaging-preview">
                <div className="imaging-label">SYNTHETIC CT SCHEMATIC</div>
                <svg viewBox="0 0 300 170" role="img" aria-label="Synthetic illustrative CT slice">
                    <rect width="300" height="170" rx="8" fill="#101a1a" />
                    <circle cx="150" cy="82" r="59" fill="#d5ddd8" />
                    <circle cx="150" cy="82" r="53" fill="#737e78" />
                    <ellipse cx="150" cy="82" rx="43" ry="47" fill="#b8c3bc" />
                    <path d="M148 41 Q131 65 147 80 Q130 98 146 123 M153 41 Q169 65 153 80 Q170 98 154 123" fill="none" stroke="#52605a" strokeWidth="5" />
                    <path d="M122 67 Q140 53 147 71 M178 67 Q160 53 153 71" stroke="#edf2ee" strokeWidth="4" fill="none" />
                    <text x="12" y="158" fill="#a8c9b9" fontSize="8">SIMULATED · EDUCATIONAL ONLY</text>
                </svg>
                <small>Illustrative CT slice for clinical training.</small>
            </div>
        );
    }
    return (
        <div className="imaging-preview">
            <div className="imaging-label">SYNTHETIC ULTRASOUND SCHEMATIC</div>
            <svg viewBox="0 0 300 170" role="img" aria-label="Synthetic illustrative ultrasound image">
                <rect width="300" height="170" rx="8" fill="#101a1a" />
                <path d="M150 12 L38 153 Q150 173 262 153Z" fill="#4c5a55" stroke="#a7bbb1" strokeWidth="2" />
                <path d="M150 20 L60 145 M150 20 L90 151 M150 20 L120 155 M150 20 L180 155 M150 20 L210 151 M150 20 L240 145" stroke="#c5d1cb" strokeWidth="1" opacity=".45" />
                <ellipse cx="154" cy="104" rx="23" ry="10" fill="#101a1a" stroke="#d1ddd6" strokeWidth="2" />
                <text x="12" y="158" fill="#a8c9b9" fontSize="8">SIMULATED · EDUCATIONAL ONLY</text>
            </svg>
            <small>Illustrative ultrasound pattern for clinical training.</small>
        </div>
    );
}
