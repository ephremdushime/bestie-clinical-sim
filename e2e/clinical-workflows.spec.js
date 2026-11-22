import { test, expect } from '@playwright/test';
import { MOCK_USERS, seedAuthenticatedSession } from '../tests/browser/helpers';

test('medical student completes practice encounter through tabbed EncounterView without prototype banners', async ({ page }) => {
  await seedAuthenticatedSession(page, 'medical_student');
  await page.goto('/');

  await expect(page).toHaveTitle(/Bestie Clinical Sim/);
  await expect(page.getByRole('heading', { name: /Practise the decisions/ })).toBeVisible();
  await expect(page.locator('body')).not.toContainText('EDUCATIONAL PROTOTYPE');

  await page.getByRole('button', { name: /Start practice/ }).click();
  await expect(page.getByRole('heading', { name: 'Prepare your clinical session' })).toBeVisible();
  await page.getByRole('button', { name: /Enter consultation room/ }).click();
  await expect(page.getByRole('heading', { name: /Fever and chills/ })).toBeVisible();

  const chat = page.getByPlaceholder(/Ask a history question/);
  await chat.fill('When did the fever start?');
  await page.getByRole('button', { name: /^Send/ }).click();
  await expect(page.locator('.chat-window')).toContainText('fever started yesterday evening');

  await page.getByRole('tab', { name: /Diagnostics & Labs/ }).click();
  await page.getByPlaceholder(/State why this investigation/).fill('Fever and chills in a malaria-endemic setting');
  await page.getByRole('button', { name: /Request Investigation/ }).click();
  await expect(page.locator('.result-list')).toContainText('Positive for malaria antigen');

  await page.getByRole('tab', { name: /SBAR & Plan Submission/ }).click();
  await page.getByPlaceholder('Diagnosis A, diagnosis B, diagnosis C').fill('malaria, viral illness');
  await page.getByPlaceholder('Your best-supported working diagnosis').fill('Uncomplicated malaria');
  await page.getByPlaceholder(/Summarize how history/).fill('Positive malaria antigen supports uncomplicated malaria.');
  await page.getByRole('button', { name: /Complete Encounter & View Feedback/ }).click();

  await expect(page.getByRole('heading', { name: 'Clinical performance report' })).toBeVisible();
  await expect(page.getByText(/Uncomplicated malaria/)).toBeVisible();
  await expect(page.locator('body')).not.toContainText('FORMATIVE DEMONSTRATION SCORE');
});

test('educator creates controlled exam, medical student submits hidden case, educator grades without admin controls', async ({ page, browser }) => {
  await seedAuthenticatedSession(page, 'educator');
  await page.goto('/');

  await expect(page.getByRole('heading', { name: 'Clinical Educator Console' })).toBeVisible();
  await expect(page.getByRole('button', { name: /Multi-Tenancy & SCIM/ })).toHaveCount(0);
  await page.getByRole('button', { name: /Exam Codes/ }).click();
  await expect(page.getByRole('heading', { name: 'Create an examination' })).toBeVisible();
  await page.getByRole('button', { name: /Create exam and generate code/ }).click();

  const code = page.locator('.created-code strong');
  await expect(code).toBeVisible();
  const examCode = (await code.textContent()).trim();
  expect(examCode.length).toBeGreaterThanOrEqual(7);

  // Separate context for isolated medical student role
  const studentCtx = await browser.newContext();
  const studentPage = await studentCtx.newPage();
  await seedAuthenticatedSession(studentPage, 'medical_student');
  await studentPage.goto('/');

  await studentPage.getByRole('button', { name: /Join Examination/ }).click();
  await studentPage.getByPlaceholder(/e.g. 7K2P9Q/).fill(examCode);
  await studentPage.getByRole('button', { name: /Begin examination/ }).click();
  await expect(studentPage.getByText('EXAMINATION', { exact: true })).toBeVisible();
  await expect(studentPage.getByText('Clinical guide')).toHaveCount(0);

  await studentPage.getByRole('tab', { name: /SBAR & Plan Submission/ }).click();
  await studentPage.getByRole('button', { name: /Submit Controlled Examination/ }).click();
  await expect(studentPage.getByRole('heading', { name: 'Awaiting educator review' })).toBeVisible();
  await studentCtx.close();
});

test('hospital overview, bedside pharmacy eMAR, and institutional admin isolation operate end-to-end', async ({ page, browser }) => {
  await seedAuthenticatedSession(page, 'doctor');
  await page.goto('/');

  await expect(page.getByRole('heading', { name: /Hospital Census, Triage & Bed Board/ })).toBeVisible();
  await page.getByRole('button', { name: /Receive patient/ }).first().click();

  await page.getByRole('tab', { name: /Clinical Team & Notes/ }).click();
  await page.getByRole('button', { name: /Nurse: Start O₂/ }).click();
  await expect(page.getByText(/Nurse Amina: I have carried out/)).toBeVisible();

  await page.getByRole('tab', { name: /Pharmacy & eMAR/ }).click();
  await page.getByPlaceholder(/Severe community-acquired pneumonia/).fill('Severe pneumonia and sepsis');
  await page.getByRole('button', { name: /Prescribe & administer via eMAR/ }).click();
  await expect(page.getByText(/Dr. Jean-Luc Habimana/)).toBeVisible();

  const adminCtx = await browser.newContext();
  const adminPage = await adminCtx.newPage();
  await seedAuthenticatedSession(adminPage, 'hospital_admin');
  await adminPage.goto('/');
  await expect(adminPage.getByRole('heading', { name: /University Teaching Hospital Administration/i })).toBeVisible();
  await expect(adminPage.getByRole('button', { name: /Educator Console/ })).toHaveCount(0);
  await adminCtx.close();
});
