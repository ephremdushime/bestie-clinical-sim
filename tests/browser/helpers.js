export const MOCK_USERS = {
    medical_student: {
        user_id: 'u-med-student-1',
        email: 'med.student@teaching-hospital.edu',
        display_name: 'Amara Okafor',
        role: 'medical_student',
        institution_id: 'inst-teaching-hospital',
        institution_name: 'University Teaching Hospital',
        permissions: [
            'case:read',
            'session:create',
            'session:read_own',
            'investigation:order',
            'patient:assess',
            'prescription:draft',
            'medication:administer',
            'note:create',
            'handover:create',
            'osce:submit',
            'portfolio:read_own',
        ],
    },
    nursing_student: {
        user_id: 'u-nurs-student-1',
        email: 'nurs.student@teaching-hospital.edu',
        display_name: 'Grace Uwase',
        role: 'nursing_student',
        institution_id: 'inst-teaching-hospital',
        institution_name: 'University Teaching Hospital',
        permissions: [
            'case:read',
            'session:create',
            'session:read_own',
            'patient:assess',
            'medication:administer',
            'note:create',
            'handover:create',
            'osce:submit',
            'portfolio:read_own',
        ],
    },
    educator: {
        user_id: 'u-educator-1',
        email: 'prof.claire@teaching-hospital.edu',
        display_name: 'Prof. Claire Uwimana',
        role: 'educator',
        institution_id: 'inst-teaching-hospital',
        institution_name: 'University Teaching Hospital',
        permissions: [
            'case:read',
            'case:draft',
            'case:approve',
            'exam:create',
            'exam:close',
            'session:read_institution',
            'portfolio:read_institution',
            'osce:review',
            'osce:view',
            'analytics:read_institution',
        ],
    },
    doctor: {
        user_id: 'u-doctor-1',
        email: 'dr.david@teaching-hospital.edu',
        display_name: 'Dr. David Mensah',
        role: 'doctor',
        institution_id: 'inst-teaching-hospital',
        institution_name: 'University Teaching Hospital',
        permissions: [
            'case:read',
            'session:create',
            'session:read_institution',
            'patient:triage',
            'patient:assess',
            'investigation:order',
            'prescription:create',
            'medication:administer',
            'note:create',
            'handover:create',
            'hospital:read_institution',
        ],
    },
    hospital_admin: {
        user_id: 'u-hosp-admin-1',
        email: 'admin@teaching-hospital.edu',
        display_name: 'Samuel Habimana',
        role: 'hospital_admin',
        institution_id: 'inst-teaching-hospital',
        institution_name: 'University Teaching Hospital',
        permissions: [
            'hospital:manage_institution',
            'hospital:read_institution',
            'audit:read_institution',
            'user:manage_institution',
            'patient:register',
            'exam:close_institution',
        ],
    },
    pharmacist: {
        user_id: 'u-pharm-1',
        email: 'pharm@teaching-hospital.edu',
        display_name: 'Dr. Jean-Luc Habimana',
        role: 'pharmacist',
        institution_id: 'inst-teaching-hospital',
        institution_name: 'University Teaching Hospital',
        permissions: [
            'hospital:read_institution',
            'prescription:read_institution',
            'prescription:approve',
            'prescription:reject',
        ],
    },
};

export async function seedAuthenticatedSession(page, roleKey = 'medical_student', overrides = {}) {
    const user = { ...MOCK_USERS[roleKey], ...overrides };
    const token = `mock-token-${roleKey}`;

    await page.addInitScript(({ t, u }) => {
        sessionStorage.setItem('bcsAccessToken', t);
        sessionStorage.setItem('bcsAccount', JSON.stringify(u));
    }, { t: token, u: user });

    await page.route('**/api/auth/me', (route) =>
        route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ authenticated: true, user }),
        })
    );

    return { user, token };
}
