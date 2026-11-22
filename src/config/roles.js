export const ROLE_META = {
    learner: { label: 'Clinical Learner', track: 'learner', badgeBg: '#e0f2fe', badgeColor: '#0369a1' },
    medical_student: { label: 'Medical Student', track: 'learner', badgeBg: '#dcfce7', badgeColor: '#15803d' },
    nursing_student: { label: 'Nursing Student', track: 'learner', badgeBg: '#fae8ff', badgeColor: '#86198f' },
    nurse: { label: 'Registered Nurse', track: 'clinical', badgeBg: '#fce7f3', badgeColor: '#be185d' },
    doctor: { label: 'Resident Physician', track: 'clinical', badgeBg: '#dbeafe', badgeColor: '#1d4ed8' },
    senior_doctor: { label: 'Attending / Consultant', track: 'clinical', badgeBg: '#e0e7ff', badgeColor: '#3730a3' },
    lab_scientist: { label: 'Clinical Lab Scientist', track: 'specialist', badgeBg: '#fef3c7', badgeColor: '#b45309' },
    radiologist: { label: 'Radiologist', track: 'specialist', badgeBg: '#fef3c7', badgeColor: '#b45309' },
    pharmacist: { label: 'Clinical Pharmacist', track: 'specialist', badgeBg: '#d1fae5', badgeColor: '#065f46' },
    educator: { label: 'Clinical Educator', track: 'faculty', badgeBg: '#ede9fe', badgeColor: '#6d28d9' },
    clinical_supervisor: { label: 'Clinical Supervisor', track: 'faculty', badgeBg: '#ede9fe', badgeColor: '#5b21b6' },
    hospital_admin: { label: 'Hospital Administrator', track: 'admin', badgeBg: '#f1f5f9', badgeColor: '#334155' },
    institution_admin: { label: 'Institution Administrator', track: 'admin', badgeBg: '#f1f5f9', badgeColor: '#0f172a' },
    platform_admin: { label: 'Platform Governance Admin', track: 'platform', badgeBg: '#fee2e2', badgeColor: '#991b1b' },
};

export const LEARNER_ROLES = new Set(['learner', 'medical_student', 'nursing_student']);
export const EDUCATOR_ROLES = new Set(['educator', 'clinical_supervisor']);
export const SPECIALIST_QUEUE_ROLES = new Set(['lab_scientist', 'radiologist', 'pharmacist']);
export const BEDSIDE_STAFF_ROLES = new Set(['nurse', 'doctor', 'senior_doctor']);
export const ADMIN_ROLES = new Set(['hospital_admin', 'institution_admin', 'platform_admin']);

export function getRoleMeta(role) {
    return ROLE_META[role] || { label: role || 'User', track: 'learner', badgeBg: '#f1f5f9', badgeColor: '#334155' };
}

export function hasPermission(account, permission) {
    if (!account) return false;
    if (Array.isArray(account.permissions)) {
        return account.permissions.includes(permission);
    }
    return false;
}

export function canLaunchVr(account) {
    if (!account) return false;
    return LEARNER_ROLES.has(account.role) || BEDSIDE_STAFF_ROLES.has(account.role) || EDUCATOR_ROLES.has(account.role);
}

export function getDefaultViewForRole(account) {
    if (!account) return 'home';
    const r = account.role;
    if (r === 'platform_admin' || r === 'institution_admin' || r === 'hospital_admin') return 'admin';
    if (EDUCATOR_ROLES.has(r)) return 'educator';
    if (SPECIALIST_QUEUE_ROLES.has(r)) return 'worklist';
    if (BEDSIDE_STAFF_ROLES.has(r)) return 'hospital';
    return 'home';
}

export function getNavigationForRole(account, hasActiveSession) {
    if (!account) return [];
    const r = account.role;

    if (r === 'platform_admin') {
        return [
            ['admin', '🏛️', 'Platform Governance'],
        ];
    }
    if (r === 'institution_admin' || r === 'hospital_admin') {
        return [
            ['admin', '⚙️', 'Institution Admin'],
            ['hospital', '🏥', 'Hospital Census & Beds'],
            ['team', '👥', 'Workforce Directory'],
        ];
    }
    if (EDUCATOR_ROLES.has(r)) {
        return [
            ['educator', '▤', 'Educator Console'],
            ['osce', '⏱', 'OSCE Stations'],
            ['team', '👥', 'AI Clinical Workforce'],
        ];
    }
    if (SPECIALIST_QUEUE_ROLES.has(r)) {
        const label = r === 'lab_scientist' ? 'Lab Specimen Queue' : r === 'radiologist' ? 'Imaging Worklist' : 'Pharmacy eMAR Queue';
        const ico = r === 'lab_scientist' ? '🧪' : r === 'radiologist' ? '🩻' : '💊';
        return [
            ['worklist', ico, label],
            ['team', '👥', 'Clinical Team'],
        ];
    }
    if (r === 'nurse') {
        return [
            ['hospital', '🏥', 'Triage & Ward Beds'],
            ...(hasActiveSession ? [['encounter', '◉', 'Bedside Chart']] : []),
            ['team', '👥', 'Clinical Team'],
        ];
    }
    if (r === 'doctor' || r === 'senior_doctor') {
        return [
            ['hospital', '🏥', 'Ward & Patients'],
            ['home', '📋', 'Clinical Cases'],
            ...(hasActiveSession ? [['encounter', '◉', 'Active Encounter']] : []),
            ['team', '👥', 'Clinical Team'],
        ];
    }
    // Learners (medical_student, nursing_student, learner)
    return [
        ['home', '🩺', 'Clinical Cases'],
        ...(hasActiveSession ? [['encounter', '◉', 'Active Encounter']] : []),
        ['osce', '⏱', 'OSCE Stations'],
        ['exam', '▣', 'Join Examination'],
        ['portfolio', '📊', 'My Portfolio'],
    ];
}

export function isViewAllowedForRole(account, view, hasActiveSession) {
    if (!account) return false;
    const allowedViews = new Set(getNavigationForRole(account, hasActiveSession).map(([v]) => v));
    // Sub-views unlocked from allowed parent views
    if (allowedViews.has('home') || allowedViews.has('hospital')) allowedViews.add('practice-setup');
    if (hasActiveSession && (LEARNER_ROLES.has(account.role) || BEDSIDE_STAFF_ROLES.has(account.role))) {
        allowedViews.add('encounter');
        allowedViews.add('report');
        allowedViews.add('osce-report');
    }
    if (account.role === 'educator' || account.role === 'clinical_supervisor') {
        allowedViews.add('educator');
    }
    if (ADMIN_ROLES.has(account.role)) {
        allowedViews.add('admin');
    }
    return allowedViews.has(view);
}
