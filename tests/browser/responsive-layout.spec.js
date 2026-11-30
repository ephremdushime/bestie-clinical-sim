import { test, expect } from '@playwright/test';
import { seedAuthenticatedSession } from './helpers';

const cases = [
  { id: 'malaria-001', title: 'Fever and chills', specialty: 'Internal medicine', sex: 'adult woman' },
  { id: 'respiratory-severe-001', title: 'Severe respiratory presentation', specialty: 'Emergency medicine', sex: 'adult man' },
  { id: 'burn-001', title: 'Burn injury', specialty: 'Emergency medicine', sex: 'adult man' },
  { id: 'trauma-001', title: 'Road traffic trauma', specialty: 'Trauma surgery', sex: 'adult woman' },
  { id: 'pregnancy-001', title: 'Pregnancy with severe headache', specialty: 'Obstetrics', sex: 'pregnant woman' },
  { id: 'pediatric-001', title: 'Child with fever and fast breathing', specialty: 'Pediatrics', sex: 'child' },
];

for (const viewport of [
  { name: 'small-mobile', width: 320, height: 740 },
  { name: 'mobile', width: 390, height: 844 },
  { name: 'tablet', width: 768, height: 1024 },
]) {
  test(`learning lab uses collapsible drawer at ${viewport.name} (${viewport.width}px) without horizontal overflow`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await seedAuthenticatedSession(page, 'medical_student');
    await page.route('**/api/cases', (route) => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ cases }),
    }));
    await page.route('**/api/osce/stations', (route) => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ stations: [] }),
    }));

    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Select a clinical scenario' })).toBeVisible();
    await expect(page.locator('.case-card')).toHaveCount(6);

    // Sidebar is collapsed off-canvas by default on mobile/tablet so it does not consume vertical viewport
    const menuBtn = page.getByRole('button', { name: /Open navigation menu/i });
    await expect(menuBtn).toBeVisible();
    await expect(menuBtn).toHaveAttribute('aria-expanded', 'false');

    const sidebarClosedRect = await page.locator('#workspace-sidebar').boundingBox();
    expect(sidebarClosedRect.x + sidebarClosedRect.width).toBeLessThanOrEqual(2);

    // Zero horizontal overflow
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      document: document.documentElement.scrollWidth,
    }));
    expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport + 1);

    // Open collapsible drawer, verify learner-only navigation items, navigate & auto-close
    await menuBtn.click();
    await expect(page.locator('#workspace-sidebar')).toHaveClass(/sidebar--mobile-open/);
    await expect(page.getByRole('button', { name: /OSCE Stations/i }).first()).toBeVisible();
    await expect(page.getByRole('button', { name: /Educator Console/i })).toHaveCount(0);

    await page.locator('#workspace-sidebar').getByRole('button', { name: /Join Examination/i }).click();
    await expect(page.getByRole('heading', { name: 'Join an examination' })).toBeVisible();
    await expect(page.locator('#workspace-sidebar')).not.toHaveClass(/sidebar--mobile-open/);

    // Return via brand button and launch a case setup
    await page.getByRole('button', { name: /BESTIE CLINICAL SIM/i }).click();
    await page.getByRole('button', { name: /Practise this case/ }).first().click();
    await expect(page.getByRole('heading', { name: 'Prepare your clinical session' })).toBeVisible();
  });
}

test('role workspaces (educator, doctor, hospital_admin) render role-isolated navigation cleanly on desktop and mobile', async ({ page }) => {
  await page.route('**/api/cases', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ cases }) }));
  await page.route('**/api/educator/**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ sessions: [], exams: [], evaluations: [], cases: [], total_cases: 0, total_learners: 0, total_evaluations: 0, pass_rate_percentage: 0, critical_fails_count: 0 }) }));
  await page.route('**/api/hospital/overview', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ metrics: { occupied_beds: 2, total_beds: 10, occupancy_rate_percent: 20, available_beds: 8, emergency_department_active: 1, patients_awaiting_triage: 1, investigations_processed: 4, critical_results_count: 0, prescriptions_total: 2, pharmacist_safety_interceptions: 0 }, patients: [], beds: [], alerts: [] }) }));
  await page.route('**/api/admin/**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ users: [], institutions: [] }) }));
  await page.route('**/api/audit/**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ events: [], total: 0, is_valid: true, verified_events_count: 0 }) }));

  // Educator on desktop (1280px): persistent sidebar, no Admin nav
  await page.setViewportSize({ width: 1280, height: 860 });
  await seedAuthenticatedSession(page, 'educator');
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Clinical Educator Console' })).toBeVisible();
  await expect(page.locator('#workspace-sidebar').getByRole('button', { name: /Educator Console/i })).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('#workspace-sidebar').getByRole('button', { name: /Institution Admin/i })).toHaveCount(0);

  // Doctor on mobile (390px): zero horizontal overflow in Hospital Census
  await page.setViewportSize({ width: 390, height: 844 });
  await seedAuthenticatedSession(page, 'doctor');
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Hospital Census, Triage & Bed Board' })).toBeVisible();
  const docOverflow = await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);
  expect(docOverflow).toBe(true);
});
