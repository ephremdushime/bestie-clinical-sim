import { test, expect } from '@playwright/test';
import { MOCK_USERS, seedAuthenticatedSession } from './helpers';

const catalog = [{
  id: 'malaria-001',
  title: 'Fever and chills',
  specialty: 'Internal medicine',
  level: 'Clinical-year student',
  version: '1.0.0',
  appearance: 'Fictional adult patient',
  age: 24,
  sex: 'adult woman',
}];

async function mockCases(page) {
  await page.route('**/api/cases', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ cases: catalog }),
    })
  );
}

test('learner completes practice: tabbed dialogue, investigation and formative report', async ({ page }) => {
  await seedAuthenticatedSession(page, 'medical_student');
  await mockCases(page);

  await page.route('**/api/sessions', async (route) => {
    const body = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        session_id: 101,
        session_token: 'test-session-token',
        case_id: body.case_id,
        mode: body.mode,
        opening: 'I have had fever since yesterday.',
        examination: null,
        patient: { age: 24, sex: 'adult woman', appearance: 'Fictional patient', vitals: { Temperature: '38.9 °C' } },
      }),
    });
  });
  await page.route('**/api/sessions/101/state', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ simulated: false }) })
  );
  await page.route('**/api/sessions/101/workflow', (route) =>
    route.fulfill({ status: 404, contentType: 'application/json', body: '{}' })
  );
  await page.route('**/api/sessions/101/chat', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ reply: 'The fever started last night.' }),
    })
  );
  await page.route('**/api/sessions/101/investigations', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        test_id: 'malaria-rdt',
        name: 'Malaria rapid diagnostic test',
        result: 'Positive for malaria antigen.',
        interpretation: 'Interpret in clinical context.',
        appropriate: true,
        configured: true,
        image_available: false,
        indication: 'Fever in an endemic area',
        indication_feedback: 'The indication is plausible for this case.',
      }),
    })
  );
  await page.route('**/api/sessions/101/finish', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'formative_complete',
        mode: 'practice',
        case_id: 'malaria-001',
        score: 70,
        hidden_case_diagnosis: 'Uncomplicated malaria',
        summary: 'Practice feedback is formative.',
        domains: [],
        critical_flags: [],
      }),
    })
  );

  await page.goto('/');
  await page.getByRole('button', { name: /Start practice/ }).click();
  await page.getByRole('button', { name: /Enter consultation room/ }).click();
  await expect(page.getByRole('heading', { name: 'Fever and chills' })).toBeVisible();
  await expect(page.getByText('I have had fever since yesterday.')).toBeVisible();

  await page.getByPlaceholder(/Ask a history question/).fill('When did it start?');
  await page.getByRole('button', { name: 'Send ↗' }).click();
  await expect(page.getByText('The fever started last night.')).toBeVisible();

  // Switch to Diagnostics & Labs tab
  await page.getByRole('tab', { name: /Diagnostics & Labs/ }).click();
  await page.getByPlaceholder(/State why this investigation/).fill('Fever in a malaria-endemic area');
  await page.getByRole('button', { name: 'Request Investigation →' }).click();
  await expect(page.getByText('Positive for malaria antigen.')).toBeVisible();

  // Switch to SBAR & Plan Submission tab
  await page.getByRole('tab', { name: /SBAR & Plan Submission/ }).click();
  await page.getByPlaceholder('Diagnosis A, diagnosis B, diagnosis C').fill('Malaria, viral illness');
  await page.getByPlaceholder('Your best-supported working diagnosis').fill('Malaria');
  await page.getByPlaceholder(/Summarize how history/).fill('The positive test supports malaria in context.');
  await page.getByRole('button', { name: /Complete Encounter & View Feedback/ }).click();

  await expect(page.getByRole('heading', { name: 'Clinical performance report' })).toBeVisible();
  await expect(page.getByText('Uncomplicated malaria')).toBeVisible();
  await expect(page.getByText('FORMATIVE PERFORMANCE SCORE')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('FORMATIVE DEMONSTRATION SCORE');
});

test('learner joins controlled exam without exposed observations or result', async ({ page }) => {
  await seedAuthenticatedSession(page, 'medical_student');
  await mockCases(page);

  await page.route('**/api/sessions', async (route) => {
    const body = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        session_id: 202,
        session_token: 'test-exam-token',
        case_id: null,
        mode: body.mode,
        opening: 'I feel unwell.',
        examination: { duration: 10, title: 'Controlled examination' },
        patient: { age: 48, sex: 'adult man', appearance: 'Fictional patient', vitals: null },
      }),
    });
  });
  await page.route('**/api/sessions/202/state', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ simulated: false }) })
  );
  await page.route('**/api/sessions/202/finish', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'submitted_pending_educator_review',
        mode: 'exam',
        learner: 'Amara Okafor',
        submitted_at: '2026-10-24T10:00:00Z',
        time_expired: false,
        summary: 'Your examination submission has been recorded.',
      }),
    })
  );

  await page.goto('/');
  await page.getByRole('button', { name: /Join Examination/ }).click();
  await page.getByPlaceholder(/e.g. 7K2P9Q/).fill('ABCD1234');
  await page.getByRole('button', { name: /Begin examination/ }).click();
  await expect(page.getByRole('heading', { name: 'Controlled examination' })).toBeVisible();
  await expect(page.getByText(/Exam rule: request bedside vitals from examination or Nurse Amina/)).toBeVisible();
  await expect(page.getByText('EXAMINATION', { exact: true })).toBeVisible();

  await page.getByRole('tab', { name: /SBAR & Plan Submission/ }).click();
  await page.getByRole('button', { name: /Submit Controlled Examination/ }).click();
  await expect(page.getByText('Awaiting educator review')).toBeVisible();
  await expect(page.getByText(/Your examination submission has been recorded/)).toBeVisible();
});

test('browser account sign-in uses bearer identity for protected workflows', async ({ page }) => {
  await mockCases(page);
  await page.route('**/api/auth/me', (route) =>
    route.fulfill({ status: 401, contentType: 'application/json', body: '{}' })
  );
  await page.route('**/api/auth/login', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        authenticated: true,
        access_token: 'individual-account-token',
        token_type: 'bearer',
        expires_in: 28800,
        user: { ...MOCK_USERS.medical_student, display_name: 'Learner One', email: 'learner@example.test' },
      }),
    })
  );
  await page.route('**/api/sessions', async (route) => {
    expect(route.request().headers()['authorization']).toBe('Bearer individual-account-token');
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        session_id: 303,
        session_token: 'owned-session-token',
        case_id: 'malaria-001',
        mode: 'practice',
        opening: 'Hello, I am the fictional patient.',
        examination: null,
        patient: { age: 24, sex: 'adult woman', appearance: 'Fictional patient', vitals: { Temperature: '38.9 °C' } },
      }),
    });
  });
  await page.route('**/api/sessions/303/state', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ simulated: false }) })
  );

  await page.goto('/');
  await page.fill('#login-email', 'learner@example.test');
  await page.fill('#login-password', 'test-password-long');
  await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
  await expect(page.getByRole('button', { name: /Learner One/i })).toBeVisible();
  await page.getByRole('button', { name: /Start practice/ }).click();
  await page.getByRole('button', { name: /Enter consultation room/ }).click();
  await expect(page.getByRole('heading', { name: 'Fever and chills' })).toBeVisible();
});

test('clinical encounter chart supports guided Next/Back multi-page navigation without horizontal overflow', async ({ page }) => {
  await seedAuthenticatedSession(page, 'medical_student');
  await mockCases(page);

  await page.route('**/api/sessions', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        session_id: 404,
        session_token: 'test-nav-token',
        case_id: 'malaria-001',
        mode: 'practice',
        opening: 'Doctor, I have had fever and chills.',
        examination: null,
        patient: { age: 24, sex: 'adult woman', appearance: 'Febrile adult woman', vitals: { Temperature: '38.9 °C', Pulse: '108/min' } },
      }),
    });
  });
  await page.route('**/api/sessions/404/state', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ simulated: false }) })
  );
  await page.route('**/api/sessions/404/workflow', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        completed_stages_count: 2,
        total_stages_count: 15,
        current_stage_id: 'triage',
        stages: [
          { stage_number: 1, stage_id: 'registration', status: 'completed' },
          { stage_number: 2, stage_id: 'emergency_arrival', status: 'completed' },
          { stage_number: 3, stage_id: 'triage', status: 'in_progress' },
        ],
      }),
    })
  );

  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto('/');
  await page.getByRole('button', { name: /Start practice/ }).click();
  await page.getByRole('button', { name: /Enter consultation room/ }).click();

  // Page 1: History & Bedside Exam
  await expect(page.getByText(/PAGE 1 OF 5/)).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('button', { name: /← Start of Chart/ })).toBeDisabled();

  // Step forward via guided footer Next buttons across all 5 chart dashboards
  await page.getByRole('button', { name: /Next: Diagnostics →/ }).click();
  await expect(page.getByText(/PAGE 2 OF 5/)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Order Investigation' })).toBeVisible();

  await page.getByRole('button', { name: /Next: Pharmacy & eMAR →/ }).click();
  await expect(page.getByText(/PAGE 3 OF 5/)).toBeVisible();
  await expect(page.getByRole('heading', { name: /Prescribe & Administer Medications/ })).toBeVisible();

  await page.getByRole('button', { name: /Next: Team & SOAP →/ }).click();
  await expect(page.getByText(/PAGE 4 OF 5/)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Structured SOAP Clinical Note' })).toBeVisible();

  await page.getByRole('button', { name: /Next: SBAR & Submit →/ }).click();
  await expect(page.getByText(/PAGE 5 OF 5/)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'SBAR Handover & Disposition' })).toBeVisible();

  // Navigate backward via guided Back button
  await page.getByRole('button', { name: /← Back: Team & SOAP/ }).click();
  await expect(page.getByText(/PAGE 4 OF 5/)).toBeVisible();

  // Verify zero horizontal overflow on mobile viewport (390px) inside active encounter chart
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileFits = await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);
  expect(mobileFits).toBe(true);
});

test('student learning portfolio renders KPI cards, competency radar, practice history, filters, and mobile layout', async ({ page }) => {
  await seedAuthenticatedSession(page, 'medical_student');
  await mockCases(page);

  await page.route('**/api/learner/portfolio', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        total_encounters: 2,
        completed_encounters: 1,
        encounters: [
          {
            session_id: 34,
            learner: 'Amara Okafor',
            case_id: 'malaria-001',
            mode: 'practice',
            status: 'completed',
            created_at: '2026-12-01T10:15:00+00:00',
            score: 84,
          },
          {
            session_id: 35,
            learner: 'Amara Okafor',
            case_id: 'respiratory-severe-001',
            mode: 'practice',
            status: 'active',
            created_at: '2026-12-01T11:30:00+00:00',
            score: null,
          },
        ],
        competency_domains: [
          { domain: 'Communication and history', observed: 2, total: 2, mastery_percent: 100 },
          { domain: 'Management and safety', observed: 1, total: 2, mastery_percent: 50 },
        ],
      }),
    })
  );

  await page.route('**/api/student/portfolio', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        learner_name: 'Amara Okafor',
        total_osce_encounters: 1,
        passes: 1,
        pass_rate_percentage: 100,
        average_score_percentage: 82,
        radar_profile: [
          { domain_id: 'communication', title: 'Communication & Professionalism', score_percentage: 85, status: 'proficient' },
          { domain_id: 'abcde_assessment', title: 'Systematic ABCDE Physical Examination', score_percentage: 80, status: 'proficient' },
          { domain_id: 'diagnostic_justification', title: 'Targeted Investigations & Indication Justification', score_percentage: 90, status: 'proficient' },
          { domain_id: 'acute_stabilization', title: 'Acute Resuscitation & Patient Safety', score_percentage: 65, status: 'developing' },
          { domain_id: 'sbar_handover', title: 'Structured SBAR Handover & Escalation', score_percentage: 88, status: 'proficient' },
        ],
        remediation_topics: [
          { domain_id: 'acute_stabilization', title: 'Acute Resuscitation & Patient Safety', recommendation: 'Review oxygen escalation timing.' },
        ],
        recent_evaluations: [
          {
            evaluation_id: 'eval-1',
            session_id: 34,
            station_id: 'osce-resp-01',
            station_title: 'Acute Hypoxaemia OSCE Station',
            created_at: '2026-12-01T10:30:00+00:00',
            percentage: 82,
            pass_status: 'pass',
            is_certified: true,
            faculty_reviewer_name: 'Prof. Claire Uwimana',
          },
        ],
      }),
    })
  );

  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto('/');
  await page.locator('#workspace-sidebar').getByRole('button', { name: /My Portfolio/i }).click();

  await expect(page.getByRole('heading', { name: /Amara Okafor's Portfolio/ })).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('img', { name: /5-domain OSCE clinical competency radar chart/i })).toBeVisible();
  await expect(page.getByRole('img', { name: /Clinical Score Trajectory/i })).toBeVisible();
  await expect(page.getByRole('progressbar', { name: /Case Library Coverage/i })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Acute Hypoxaemia OSCE Station' })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Fever and chills' })).toBeVisible();
  await expect(page.getByText('Communication and history')).toBeVisible();
  await expect(page.getByText(/Review oxygen escalation timing/)).toBeVisible();

  // Toggle optional Obsidian Dark Mode and verify data-theme attribute & persistence
  await page.getByRole('button', { name: /Switch to dark theme/i }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.getByRole('button', { name: /Switch to light theme/i }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');

  // Filter Practice & Exams table via liquid-pill tab + search
  await page.getByRole('tab', { name: /Practice & Exams/ }).click();
  await page.getByPlaceholder(/Search case, station, or #session/).fill('34');
  await expect(page.getByRole('cell', { name: '#34' })).toBeVisible();
  await expect(page.getByRole('cell', { name: '#35' })).toHaveCount(0);

  // Mobile zero-overflow check (390px)
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileFits = await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);
  expect(mobileFits).toBe(true);
});
