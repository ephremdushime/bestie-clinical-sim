import { test, expect } from '@playwright/test';
import { seedAuthenticatedSession } from './helpers';

test('VR bedside procedure modal executes IV cannulation, BVM, and ECG workflows via compact docked HUD', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await seedAuthenticatedSession(page, 'medical_student');

  await page.goto('/?vr=1');

  const canvas = page.getByTestId('vr-canvas');
  await expect(canvas).toBeVisible({ timeout: 25000 });

  // Verify truthful avatar render mode badge, GLB loader button, and 1-click camera presets
  await expect(page.getByTestId('vr-avatar-mode')).toContainText('Procedural Rig');
  await expect(page.getByTestId('load-human-glb-btn')).toBeVisible();
  await page.getByTestId('vr-cam-face-airway').click();
  await expect(page.getByTestId('vr-caption')).toContainText(/Airway & Facial Inspection/i);
  await page.getByTestId('vr-cam-bedside-right').click();

  // Switch to the compact Procedures & Meds HUD tab
  const procTab = page.getByRole('button', { name: /Procedures & Meds/ });
  await expect(procTab).toBeVisible();
  await procTab.click();

  // Open Bedside Clinical Procedure Station
  const procBtn = page.getByRole('button', { name: /Bedside Procedures/ });
  await expect(procBtn).toBeVisible();
  await procBtn.click();

  const modalHeading = page.getByRole('heading', { name: /Bedside Clinical Procedure Station/i });
  await expect(modalHeading).toBeVisible();

  await expect(page.getByText('20G Peripheral IV Cannulation')).toBeVisible();
  await expect(page.getByText('Step 1: Hand Hygiene & Apply Tourniquet')).toBeVisible();

  const step1Btn = page.getByRole('button', { name: /Apply Tourniquet & Palpate Vein/i });
  await step1Btn.click();
  await expect(page.getByText(/Venous engorgement distends the vein lumen/i)).toBeVisible();

  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: /Bag-Valve-Mask/i }).click();
  await expect(dialog.getByText('Bag-Valve-Mask (BVM) Emergency Ventilation')).toBeVisible();

  await dialog.getByRole('button', { name: /12-Lead Diagnostic ECG/i }).click();
  await expect(dialog.getByText('12-Lead Diagnostic ECG Electrode Placement')).toBeVisible();

  await dialog.getByRole('button', { name: 'Close Station' }).click();
  await expect(modalHeading).not.toBeVisible();

  expect(pageErrors.filter((e) => !e.includes('AudioContext') && !e.includes('WebXR'))).toEqual([]);
});

test('VR bay enforces authentication for guests and role restriction for non-bedside specialists', async ({ page }) => {
  await page.route('**/api/auth/me', (route) =>
    route.fulfill({ status: 401, contentType: 'application/json', body: '{}' })
  );
  await page.goto('/?vr=1');
  await expect(page.getByRole('heading', { name: /Bestie Clinical Sim/i })).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('vr-canvas')).toHaveCount(0);

  // Pharmacist cannot launch bedside 3D clinical ward
  await seedAuthenticatedSession(page, 'pharmacist');
  await page.goto('/?vr=1');
  await expect(page.getByRole('heading', { name: /Role Access Restricted/i })).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('link', { name: /Return to Your Role Portal/i })).toBeVisible();
});
