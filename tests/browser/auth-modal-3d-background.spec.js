import { test, expect } from '@playwright/test';
import { MOCK_USERS } from './helpers';

test.describe('Animated Auth Portal, Learner-Locked Registration & Role Isolation', () => {
    test('renders 3D VR background by default for unauthenticated visitors and locks self-registration to learners', async ({ page }) => {
        const pageErrors = [];
        page.on('pageerror', (err) => pageErrors.push(err.message));

        let currentUser = null;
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
                body: JSON.stringify({ access_token: 'reg-token-123', user: currentUser }),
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
                body: JSON.stringify({ access_token: 'login-token-456', user: currentUser }),
            });
        });

        await page.goto('/');

        // Auth-first landing: modal opens immediately without Close button, demo preset, or prototype badge
        const modalTitle = page.getByRole('heading', { name: /Bestie Clinical Sim/i });
        await expect(modalTitle).toBeVisible({ timeout: 15000 });
        await expect(page.locator('.medical-vr-background-container canvas')).toBeVisible();
        await expect(page.getByRole('button', { name: 'Close' })).toHaveCount(0);
        await expect(page.locator('body')).not.toContainText('EDUCATIONAL PROTOTYPE');
        await expect(page.locator('body')).not.toContainText('Quick Fill');

        // Switch to Create Account tab
        const createAccBtn = page.getByRole('tab', { name: /Create Account/i });
        await createAccBtn.click();
        await expect(createAccBtn).toHaveClass(/active/);

        // Only learner tracks may self-register (Resident/Faculty/Admin must not be present)
        await expect(page.getByText('Medical Student', { exact: true })).toBeVisible();
        await expect(page.getByText('Nursing Student', { exact: true })).toBeVisible();
        await expect(page.getByText('Clinical Learner', { exact: true })).toBeVisible();
        await expect(page.locator('.auth-role-card').filter({ hasText: 'Resident Physician' })).toHaveCount(0);
        await expect(page.locator('.auth-role-card').filter({ hasText: 'Platform Governance Admin' })).toHaveCount(0);

        const nursingCard = page.locator('.auth-role-card').filter({ hasText: 'Nursing Student' });
        await nursingCard.click();
        await expect(nursingCard).toHaveClass(/selected/);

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

        // Re-sign in on login tab
        await page.fill('#login-email', uniqueEmail);
        await page.fill('#login-password', 'SuperStrongNursingPass2026!');
        await page.getByRole('button', { name: /Sign In to Role Workspace/i }).click();
        await expect(page.getByRole('button', { name: /Grace Uwase/i })).toBeVisible({ timeout: 15000 });

        expect(pageErrors.filter((e) => !e.includes('AudioContext') && !e.includes('WebXR'))).toEqual([]);
    });

    test('isolates Educator and Hospital Admin portals upon sign-in and supports Institutional SSO tab', async ({ page }) => {
        let activeRole = 'educator';
        await page.route('**/api/auth/me', (route) =>
            route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ detail: 'Not authenticated' }) })
        );
        await page.route('**/api/auth/login', async (route) => {
            const payload = route.request().postDataJSON();
            activeRole = payload.email.includes('admin') ? 'hospital_admin' : 'educator';
            await route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({ access_token: `tok-${activeRole}`, user: MOCK_USERS[activeRole] }),
            });
        });
        await page.route('**/api/auth/sso/lookup*', (route) =>
            route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({
                    sso_enabled: true,
                    institution_id: 'inst-teaching-hospital',
                    institution_name: 'University Teaching Hospital',
                    idp_type: 'oidc',
                    domain_hint: 'teaching-hospital.edu',
                }),
            })
        );
        await page.route('**/api/educator/**', (route) =>
            route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ sessions: [], exams: [], evaluations: [], cases: [], total_cases: 0, total_learners: 0, total_evaluations: 0, pass_rate_percentage: 0, critical_fails_count: 0 }) })
        );
        await page.route('**/api/cases', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ cases: [] }) }));
        await page.route('**/api/admin/users', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ users: [] }) }));
        await page.route('**/api/admin/institutions', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ institutions: [] }) }));
        await page.route('**/api/audit/**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ events: [], total: 0, intact: true, total_events: 0 }) }));
        await page.route('**/api/hospital/overview', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ metrics: {}, patients: [], beds: [], alerts: [] }) }));

        await page.goto('/');

        // Verify Hospital SSO tab works inside AnimatedAuthModal
        await page.getByRole('tab', { name: /Hospital SSO/i }).click();
        await page.fill('#sso-email', 'faculty@teaching-hospital.edu');
        await page.getByRole('button', { name: /Verify Institutional Federation/i }).click();
        await expect(page.getByText('Federation verified: University Teaching Hospital')).toBeVisible();

        // Switch back to Sign In and log in as Hospital Admin -> isolated Admin Console without Educator Console nav
        await page.getByRole('tab', { name: /Sign In/i }).click();
        await page.fill('#login-email', 'admin@teaching-hospital.edu');
        await page.fill('#login-password', 'ProvisionedAdminPass123!');
        await page.getByRole('button', { name: /Sign In to Role Workspace/i }).click();

        await expect(page.getByRole('heading', { name: /University Teaching Hospital Administration/i })).toBeVisible({ timeout: 15000 });
        await expect(page.getByRole('button', { name: /Educator Console/i })).toHaveCount(0);
    });
});
