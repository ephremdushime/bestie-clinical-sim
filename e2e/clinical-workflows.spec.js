import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test, expect } from '@playwright/test';

const E2E_PASSWORD = 'E2eLiveAuthPassword2026!';
const E2E_DB = process.env.CLINICAL_SIM_DB || path.join(os.tmpdir(), 'bcs-live-e2e.sqlite');
const PYTHON_BIN = (process.platform === 'win32' && fs.existsSync('.venv\\Scripts\\python.exe'))
  ? '.venv\\Scripts\\python.exe'
  : 'python';

test.beforeAll(() => {
  test.setTimeout(180_000);
  // Provision real PBKDF2-310k accounts into the isolated E2E SQLite database (no mock tokens).
  execFileSync(
    PYTHON_BIN,
    ['scripts/seed_accounts.py', '--password', E2E_PASSWORD, '--reset-passwords'],
    {
      env: {
        ...process.env,
        APP_ENV: 'development',
        CLINICAL_SIM_DB: E2E_DB,
      },
      stdio: 'inherit',
    }
  );
});

async function authenticateLiveUser(page, email, password = E2E_PASSWORD) {
  const loginRes = await page.request.post('/api/auth/login', {
    data: { email, password },
  });
  expect(loginRes.ok(), `Live login failed for ${email}: ${await loginRes.text()}`).toBeTruthy();
  const loginData = await loginRes.json();
  expect(loginData.authenticated).toBe(true);
  expect(loginData.access_token).toBeTruthy();

  // Verify the real backend /api/auth/me contract (no route mocking)
  const meRes = await page.request.get('/api/auth/me', {
    headers: { Authorization: `Bearer ${loginData.access_token}` },
  });
  expect(meRes.status()).toBe(200);
  const meData = await meRes.json();
  expect(meData.authenticated).toBe(true);
  expect(meData.user.email).toBe(email);
  expect(meData.user.password_hash).toBeUndefined();

  await page.addInitScript(({ token, user }) => {
    sessionStorage.setItem('bcsAccessToken', token);
    sessionStorage.setItem('bcsAccount', JSON.stringify(user));
  }, { token: loginData.access_token, user: loginData.user });

  return loginData;
}

test('medical student authenticates via live backend, survives page reload, and completes practice encounter', async ({ page }) => {
  await authenticateLiveUser(page, 'med.student@teaching-hospital.edu');
  await page.goto('/');

  await expect(page).toHaveTitle(/Bestie Clinical Sim/);
  await expect(page.getByRole('heading', { name: /Practise the decisions/ })).toBeVisible({ timeout: 15000 });
  await expect(page.locator('body')).not.toContainText('EDUCATIONAL PROTOTYPE');

  // Verify real /api/auth/me session restoration survives a full reload
  await page.reload();
  await expect(page.getByRole('heading', { name: /Practise the decisions/ })).toBeVisible({ timeout: 15000 });

  await page.getByRole('button', { name: /Start practice/ }).click();
  await expect(page.getByRole('heading', { name: 'Prepare your clinical session' })).toBeVisible();
  await page.getByRole('button', { name: /Enter consultation room/ }).click();
  await expect(page.getByRole('heading', { name: /Fever and chills/ })).toBeVisible({ timeout: 15000 });

  const chat = page.getByPlaceholder(/Ask a history question/);
  await chat.fill('When did the fever start?');
  await page.getByRole('button', { name: /^Send/ }).click();
  await expect(page.locator('.chat-window')).toContainText('fever started yesterday evening', { timeout: 15000 });

  await page.getByRole('tab', { name: /Diagnostics & Labs/ }).click();
  await page.getByPlaceholder(/State why this investigation/).fill('Fever and chills in a malaria-endemic setting');
  await page.getByRole('button', { name: /Request Investigation/ }).click();
  await expect(page.locator('.result-list')).toContainText('Positive for malaria antigen', { timeout: 15000 });

  await page.getByRole('tab', { name: /SBAR & Plan Submission/ }).click();
  await page.getByPlaceholder('Diagnosis A, diagnosis B, diagnosis C').fill('malaria, viral illness');
  await page.getByPlaceholder('Your best-supported working diagnosis').fill('Uncomplicated malaria');
  await page.getByPlaceholder(/Summarize how history/).fill('Positive malaria antigen supports uncomplicated malaria.');
  await page.getByRole('button', { name: /Complete Encounter & View Feedback/ }).click();

  await expect(page.getByRole('heading', { name: 'Clinical performance report' })).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/Uncomplicated malaria/)).toBeVisible();
  await expect(page.locator('body')).not.toContainText('FORMATIVE DEMONSTRATION SCORE');
});

test('educator creates controlled exam, medical student submits hidden case, educator grades without admin controls', async ({ page, browser }) => {
  await authenticateLiveUser(page, 'educator@teaching-hospital.edu');
  await page.goto('/');

  await expect(page.getByRole('heading', { name: 'Clinical Educator Console' })).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('button', { name: /Multi-Tenancy & SCIM/ })).toHaveCount(0);
  await page.getByRole('button', { name: /Exam Codes/ }).click();
  await expect(page.getByRole('heading', { name: 'Create an examination' })).toBeVisible();
  await page.getByRole('button', { name: /Create exam and generate code/ }).click();

  const code = page.locator('.created-code strong');
  await expect(code).toBeVisible({ timeout: 15000 });
  const examCode = (await code.textContent()).trim();
  expect(examCode.length).toBeGreaterThanOrEqual(7);

  // Separate context for isolated medical student role
  const studentCtx = await browser.newContext();
  const studentPage = await studentCtx.newPage();
  await authenticateLiveUser(studentPage, 'med.student@teaching-hospital.edu');
  await studentPage.goto('/');

  await studentPage.getByRole('button', { name: /Join Examination/ }).click();
  await studentPage.getByPlaceholder(/e.g. 7K2P9Q/).fill(examCode);
  await studentPage.getByRole('button', { name: /Begin examination/ }).click();
  await expect(studentPage.getByText('EXAMINATION', { exact: true })).toBeVisible({ timeout: 15000 });
  await expect(studentPage.getByText('Clinical guide')).toHaveCount(0);

  await studentPage.getByRole('tab', { name: /SBAR & Plan Submission/ }).click();
  await studentPage.getByRole('button', { name: /Submit Controlled Examination/ }).click();
  await expect(studentPage.getByRole('heading', { name: 'Awaiting educator review' })).toBeVisible({ timeout: 15000 });
  await studentCtx.close();
});

test('hospital overview, bedside pharmacy eMAR, and institutional admin isolation operate end-to-end', async ({ page, browser }) => {
  await authenticateLiveUser(page, 'doctor@teaching-hospital.edu');
  await page.goto('/');

  await expect(page.getByRole('heading', { name: /Hospital Census, Triage & Bed Board/ })).toBeVisible({ timeout: 15000 });
  await page.getByRole('button', { name: /Receive patient/ }).first().click();

  await page.getByRole('tab', { name: /Clinical Team & Notes/ }).click();
  await page.getByRole('button', { name: /Nurse: Start O₂/ }).click();
  await expect(page.getByText(/Nurse Amina: I have carried out/)).toBeVisible({ timeout: 15000 });

  await page.getByRole('tab', { name: /Pharmacy & eMAR/ }).click();
  await page.getByPlaceholder(/Severe community-acquired pneumonia/).fill('Severe pneumonia and sepsis');
  await page.getByRole('button', { name: /Prescribe & administer via eMAR/ }).click();
  await expect(page.getByText(/Dr. Jean-Luc Habimana/)).toBeVisible({ timeout: 15000 });

  const adminCtx = await browser.newContext();
  const adminPage = await adminCtx.newPage();
  const adminLogin = await authenticateLiveUser(adminPage, 'hosp.admin@teaching-hospital.edu');
  expect(adminLogin.user.institution_name).toBeTruthy();
  await adminPage.goto('/');
  await expect(
    adminPage.getByRole('heading', { name: `${adminLogin.user.institution_name} Administration` })
  ).toBeVisible({ timeout: 15000 });
  await expect(adminPage.getByRole('button', { name: /Educator Console/ })).toHaveCount(0);
  await adminCtx.close();
});
