import { test, expect } from '@playwright/test';
import { MOCK_USERS } from './helpers';

const MOCK_INSTITUTIONS = [
    {
        institution_id: 'inst-teaching-hospital',
        name: 'Apex Teaching Hospital & Simulation Center',
        registration_policy: 'approval_required',
        requires_invite: false,
        requires_approval: true,
    },
    {
        institution_id: 'inst-university-med',
        name: 'University Medical College & Health Sciences',
        registration_policy: 'invite_only',
        requires_invite: true,
        requires_approval: false,
    },
];

test.describe('Institutional Auth Portal, Learner-Locked Registration, Accessibility & Responsive Layout (WP2)', () => {
    test('loads lightweight login without Three.js/WebGL canvas, enforces learner-only registration, and handles sign-out/re-sign-in', async ({ page }) => {
        const pageErrors = [];
        const loadedScripts = [];
        page.on('pageerror', (err) => pageErrors.push(err.message));
        page.on('response', (res) => {
            if (res.url().endsWith('.js')) loadedScripts.push(res.url());
        });

        let currentUser = null;
        await page.route('**/api/auth/institutions', (route) =>
            route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({ institutions: MOCK_INSTITUTIONS }),
            })
        );
        await page.route('**/api/auth/me', (route) => {
            if (!currentUser) {
                return route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ detail: 'Authentication required' }) });
            }
            return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: true, user: currentUser }) });
        });
        await page.route('**/api/cases', (route) =>
            route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({
                    cases: [
                        { id: 'malaria-001', title: 'Fever and chills', specialty: 'Internal medicine', sex: 'adult woman', appearance: 'Fictional adult patient' },
                    ],
                }),
            })
        );
        await page.route('**/api/auth/register', async (route) => {
            const payload = route.request().postDataJSON();
            currentUser = {
                ...MOCK_USERS.nursing_student,
                display_name: payload.display_name,
                email: payload.email,
                role: payload.role || 'nursing_student',
            };
            await route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({ authenticated: true, access_token: 'reg-token-123', user: currentUser }),
            });
        });
        await page.route('**/api/auth/logout', async (route) => {
            currentUser = null;
            await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ logged_out: true }) });
        });
        await page.route('**/api/auth/login', async (route) => {
            currentUser = MOCK_USERS.nursing_student;
            await route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({ authenticated: true, access_token: 'login-token-456', user: currentUser }),
            });
        });

        await page.goto('/');

        // Auth-first landing: lightweight card without Three.js/WebGL canvas, Close button, prototype badge, or insecure SSO tab
        const modalTitle = page.getByRole('heading', { name: /Bestie Clinical Sim/i });
        await expect(modalTitle).toBeVisible({ timeout: 15000 });
        await expect(page.locator('canvas')).toHaveCount(0);
        await expect(page.getByRole('button', { name: 'Close' })).toHaveCount(0);
        await expect(page.getByRole('tab', { name: /SSO/i })).toHaveCount(0);
        await expect(page.locator('body')).not.toContainText('EDUCATIONAL PROTOTYPE');
        await expect(page.locator('body')).not.toContainText('Quick Fill');
        expect(loadedScripts.some((u) => /VRApp|three/i.test(u))).toBe(false);

        // Accessible password toggle exposes aria-pressed and switches input type
        const toggleBtn = page.getByRole('button', { name: /Show password/i });
        await expect(toggleBtn).toHaveAttribute('aria-pressed', 'false');
        await toggleBtn.click();
        await expect(page.locator('#login-password')).toHaveAttribute('type', 'text');
        await expect(page.getByRole('button', { name: /Hide password/i })).toHaveAttribute('aria-pressed', 'true');

        // Switch to Create Account tab
        const createAccBtn = page.getByRole('tab', { name: /Create Account/i });
        await createAccBtn.click();
        await expect(createAccBtn).toHaveAttribute('aria-selected', 'true');

        // Institutions list must NOT allow custom self-created institutions
        await expect(page.locator('#reg-inst option[value="custom"]')).toHaveCount(0);

        // Only learner tracks may self-register (Resident/Faculty/Admin must not be present)
        await expect(page.getByText('Medical Student', { exact: true })).toBeVisible();
        await expect(page.getByText('Nursing Student', { exact: true })).toBeVisible();
        await expect(page.getByText('Clinical Learner', { exact: true })).toBeVisible();
        await expect(page.locator('.auth-role-card').filter({ hasText: 'Resident Physician' })).toHaveCount(0);
        await expect(page.locator('.auth-role-card').filter({ hasText: 'Platform Governance Admin' })).toHaveCount(0);

        // Keyboard selection via radiogroup
        const nursingCard = page.getByRole('radio', { name: /Nursing Student/i });
        await nursingCard.focus();
        await page.keyboard.press('Space');
        await expect(nursingCard).toHaveAttribute('aria-checked', 'true');

        const uniqueEmail = `nursing.student.${Date.now()}@teaching-hospital.edu`;
        await page.fill('#reg-name', 'Grace Uwase');
        await page.fill('#reg-email', uniqueEmail);
        await page.fill('#reg-pwd', 'short');
        await expect(page.getByText(/Too short/i)).toBeVisible();
        await page.fill('#reg-pwd', 'SuperStrongNursingPass2026!');
        await expect(page.getByText(/Strong clinical passkey|Good security/i)).toBeVisible();
        await page.fill('#reg-confirm-pwd', 'SuperStrongNursingPass2026!');

        await page.getByRole('button', { name: /Complete Learner Registration/i }).click();

        // Authenticated portal shows nursing student badge & name, zero prototype header
        await expect(page.getByRole('button', { name: /Grace Uwase/i })).toBeVisible({ timeout: 15000 });
        await expect(page.getByText('Nursing Student', { exact: true }).first()).toBeVisible();
        await expect(page.locator('body')).not.toContainText('EDUCATIONAL PROTOTYPE');

        // Sign Out via Account menu -> returns to auth-first portal
        await page.getByRole('button', { name: /Grace Uwase/i }).click();
        await page.getByRole('button', { name: 'Sign Out' }).click();
        await expect(modalTitle).toBeVisible({ timeout: 15000 });

        // Re-sign in with Remember Email checked
        await page.fill('#login-email', uniqueEmail);
        await page.fill('#login-password', 'SuperStrongNursingPass2026!');
        await page.check('#login-remember');
        await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
        await expect(page.getByRole('button', { name: /Grace Uwase/i })).toBeVisible({ timeout: 15000 });

        expect(pageErrors.filter((e) => !e.includes('AudioContext') && !e.includes('WebXR'))).toEqual([]);
    });

    test('renders pending-approval 202 confirmation, password recovery flow, error alerts, and isolates Admin portal', async ({ page }) => {
        await page.route('**/api/auth/institutions', (route) =>
            route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({ institutions: MOCK_INSTITUTIONS }),
            })
        );
        await page.route('**/api/auth/me', (route) =>
            route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ detail: 'Not authenticated' }) })
        );
        await page.route('**/api/auth/register', (route) =>
            route.fulfill({
                status: 202,
                contentType: 'application/json',
                body: JSON.stringify({
                    authenticated: false,
                    approval_required: true,
                    access_token: null,
                    message: 'Registration received and awaiting institutional administrator approval.',
                }),
            })
        );
        await page.route('**/api/auth/password-reset/request', (route) =>
            route.fulfill({
                status: 202,
                contentType: 'application/json',
                body: JSON.stringify({
                    accepted: true,
                    message: 'If an active account matches this email, contact your institutional administrator for a recovery token.',
                }),
            })
        );
        await page.route('**/api/auth/password-reset/confirm', (route) =>
            route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({
                    password_reset: true,
                    message: 'Password updated and prior sessions revoked.',
                }),
            })
        );
        await page.route('**/api/auth/login', async (route) => {
            const payload = route.request().postDataJSON();
            if (payload.password === 'WrongPassword123!') {
                return route.fulfill({
                    status: 401,
                    contentType: 'application/json',
                    body: JSON.stringify({ detail: 'Invalid email or password.' }),
                });
            }
            return route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({ authenticated: true, access_token: 'tok-hospital_admin', user: MOCK_USERS.hospital_admin }),
            });
        });
        await page.route('**/api/cases', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ cases: [] }) }));
        await page.route('**/api/admin/users', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ users: [] }) }));
        await page.route('**/api/admin/institutions', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ institutions: [] }) }));
        await page.route('**/api/audit/**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ events: [], total: 0, intact: true, total_events: 0 }) }));
        await page.route('**/api/hospital/overview', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ metrics: {}, patients: [], beds: [], alerts: [] }) }));

        await page.goto('/');

        // Invalid login shows accessible alert
        await page.fill('#login-email', 'admin@teaching-hospital.edu');
        await page.fill('#login-password', 'WrongPassword123!');
        await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
        await expect(page.getByRole('alert')).toContainText('Invalid email or password.');

        // Pending approval 202 registration flow
        await page.getByRole('tab', { name: /Create Account/i }).click();
        await page.fill('#reg-name', 'Eric Ndayisaba');
        await page.fill('#reg-email', 'eric.ndayisaba@student.org');
        await page.fill('#reg-pwd', 'StrongClinicalPass2026!');
        await page.fill('#reg-confirm-pwd', 'StrongClinicalPass2026!');
        await page.getByRole('button', { name: /Complete Learner Registration/i }).click();
        await expect(page.getByRole('heading', { name: /Account Pending Institutional Approval/i })).toBeVisible();
        await expect(page.evaluate(() => sessionStorage.getItem('bcsAccessToken'))).resolves.toBeNull();
        await page.getByRole('button', { name: /Return to Sign In/i }).click();

        // Forgot password request + confirm flow
        await page.getByRole('button', { name: /Forgot password\?/i }).click();
        await expect(page.getByRole('heading', { name: /Account Password Recovery/i })).toBeVisible();
        await page.fill('#reset-email', 'admin@teaching-hospital.edu');
        await page.getByRole('button', { name: /Request Recovery Guidance/i }).click();
        await expect(page.getByRole('status')).toContainText(/institutional administrator/i);

        await page.fill('#reset-token', 'rst_test_token_1234567890');
        await page.fill('#reset-new-password', 'RotatedAdminPass2026!');
        await page.fill('#reset-confirm-password', 'RotatedAdminPass2026!');
        await page.getByRole('button', { name: /Set New Password/i }).click();
        await expect(page.getByRole('status')).toContainText(/Password updated/i);

        // Sign in as Hospital Admin -> isolated Admin Console without Educator Console nav
        await page.fill('#login-email', 'admin@teaching-hospital.edu');
        await page.fill('#login-password', 'RotatedAdminPass2026!');
        await page.getByRole('button', { name: /Sign In to Workspace/i }).click();

        await expect(page.getByRole('heading', { name: /University Teaching Hospital Administration/i })).toBeVisible({ timeout: 15000 });
        await expect(page.getByRole('button', { name: /Educator Console/i })).toHaveCount(0);
    });

    for (const width of [320, 360, 390, 430, 768, 1024, 1440]) {
        test(`login screen renders cleanly with zero horizontal overflow at ${width}px`, async ({ page }) => {
            await page.setViewportSize({ width, height: width < 768 ? 780 : 900 });
            await page.route('**/api/auth/institutions', (route) =>
                route.fulfill({
                    status: 200,
                    contentType: 'application/json',
                    body: JSON.stringify({ institutions: MOCK_INSTITUTIONS }),
                })
            );
            await page.route('**/api/auth/me', (route) =>
                route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ detail: 'Not authenticated' }) })
            );

            await page.goto('/');
            await expect(page.getByRole('heading', { name: /Bestie Clinical Sim/i })).toBeVisible({ timeout: 15000 });

            const metrics = await page.evaluate(() => {
                const emailBox = document.getElementById('login-email')?.getBoundingClientRect();
                const submitBox = document.querySelector('.auth-submit-btn')?.getBoundingClientRect();
                return {
                    viewport: document.documentElement.clientWidth,
                    document: document.documentElement.scrollWidth,
                    emailHeight: emailBox?.height || 0,
                    submitHeight: submitBox?.height || 0,
                };
            });

            expect(metrics.document).toBeLessThanOrEqual(metrics.viewport + 1);
            expect(metrics.emailHeight).toBeGreaterThanOrEqual(42);
            expect(metrics.submitHeight).toBeGreaterThanOrEqual(44);
        });
    }
});
