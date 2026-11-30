import { test, expect } from '@playwright/test';
import { seedAuthenticatedSession } from './helpers';

test('Web clinical encounter enforces mandatory dictation review/approval gate and supports Live Voice + text fallback (BVIE WP2–WP4)', async ({ page }) => {
  await seedAuthenticatedSession(page, 'medical_student');

  // Inject deterministic fake microphone + MediaRecorder into browser context (no physical mic required)
  await page.addInitScript(() => {
    const fakeStream = {
      getTracks: () => [{ stop: () => {} }],
      getAudioTracks: () => [{ stop: () => {} }],
    };
    if (!navigator.mediaDevices) {
      Object.defineProperty(navigator, 'mediaDevices', { value: {}, configurable: true });
    }
    navigator.mediaDevices.getUserMedia = async () => fakeStream;

    class FakeMediaRecorder {
      constructor() {
        this.mimeType = 'audio/webm';
        this.ondataavailable = null;
        this.onstop = null;
      }
      start() {
        setTimeout(() => {
          this.ondataavailable?.({ data: new Blob(['fake-clinical-speech-bytes'], { type: 'audio/webm' }) });
        }, 10);
      }
      stop() {
        setTimeout(() => this.onstop?.(), 15);
      }
    }
    window.MediaRecorder = FakeMediaRecorder;
  });

  let chatRequests = [];

  await page.route('**/api/cases', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        cases: [
          {
            id: 'respiratory-severe-001',
            title: 'Severe respiratory presentation',
            specialty: 'Emergency / Internal medicine',
            patient: '48-year-old adult man',
            description: 'Breathlessness, fever and physiological instability.',
            is_flagship_programme: true,
          },
        ],
      }),
    })
  );

  await page.route('**/api/learner/portfolio', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ recent_sessions: [] }) })
  );
  await page.route('**/api/student/portfolio', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ total_osce_encounters: 0, passes: 0, pass_rate_percentage: 0, average_score_percentage: 0, radar_profile: [], recent_evaluations: [] }) })
  );
  await page.route('**/api/sessions', (route) => {
    if (route.request().method() === 'POST') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          session_id: 77,
          session_token: 'sess-tok-bvie-77',
          case_id: 'respiratory-severe-001',
          mode: 'practice',
          opening: 'Please help me, doctor. I have been coughing for four days.',
          patient: { age: 48, sex: 'adult man', appearance: 'Visibly breathless', vitals: { 'SpO₂': '88% room air', Pulse: '124/min' } },
        }),
      });
    }
    return route.continue();
  });
  await page.route('**/api/sessions/77/state', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'baseline',
        clock: 0,
        vitals: { temp: 39.1, hr: 124, rr: 32, sbp: 92, dbp: 58, spo2: 88 },
        done: {},
        news2: { total: 10, risk_level: 'High' },
      }),
    })
  );
  await page.route('**/api/sessions/77/workflow', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ completed_stages_count: 1, total_stages_count: 8, current_stage_id: 'history', stages: [] }) })
  );
  await page.route('**/api/voice/synthesize', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ detail: { message: 'No neural TTS configured in browser test', fallback: 'browser_tts' } }),
    })
  );
  await page.route('**/api/voice/dictation/transcribe', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        raw_transcript: 'do you have no chest pain or dis nea and any reaction to 0.5 g amoxycillin',
        provider: 'openai',
        model: 'gpt-4o-mini-transcribe',
        language: 'en',
        chunks_processed: 1,
        latency_ms: 45,
        clinical_context: 'patient_question',
        approval_required: true,
        audio_retained: false,
      }),
    })
  );
  await page.route('**/api/voice/correct', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        original_transcript: 'do you have no chest pain or dis nea and any reaction to 0.5 g amoxycillin',
        corrected_transcript: 'Do you have no chest pain or dyspnoea and any reaction to 0.5 g amoxicillin?',
        material_changes: [
          { original: 'dis nea', corrected: 'dyspnoea', reason: 'Standardized clinical respiratory term' },
          { original: 'amoxycillin', corrected: 'amoxicillin', reason: 'Repaired medication ASR spelling' },
        ],
        uncertain_terms: [
          { term: 'amoxicillin', category: 'medication', reason: 'Confirm exact drug name', requires_confirmation: true },
          { term: '0.5 g', category: 'dosage_or_vital', reason: 'Verify exact dose', requires_confirmation: true },
          { term: 'no chest pain', category: 'negation', reason: 'Confirm negation preserved', requires_confirmation: true },
        ],
        safety_checks: { negations_preserved: true, numbers_and_units_preserved: true, exam_safe: true },
        approval_required: true,
      }),
    })
  );
  await page.route('**/api/sessions/77/chat', async (route) => {
    chatRequests.push(route.request().postDataJSON());
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        reply: 'My wristband notes a penicillin allergy after amoxicillin.',
        emotion: 'distressed',
      }),
    });
  });
  await page.route('**/api/voice/realtime/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        transport: 'turn_streaming_fallback',
        webrtc_available: false,
        session_id: 77,
        clinical_authority: 'backend_patient_engine',
      }),
    })
  );
  await page.route('**/api/voice/realtime/turn', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        turn_id: 'rt-turn-1',
        student_transcript: 'When did your cough start?',
        patient_reply: 'The cough began four days ago.',
        emotion: 'distressed',
        voice_provider: 'browser_fallback',
        clinical_authority: 'backend_patient_engine',
      }),
    })
  );

  await page.goto('/');
  // Start practice and enter the consultation room
  await page.getByRole('button', { name: /Start practice/i }).first().click();
  await page.getByRole('button', { name: /Enter consultation room/i }).click();

  await expect(page.getByText(/Please help me, doctor/i)).toBeVisible({ timeout: 15000 });

  // 1. Dictate question -> verify review/approval panel opens AND /chat was NOT auto-called!
  const dictateBtn = page.getByRole('button', { name: /Dictate question/i });
  await expect(dictateBtn).toBeVisible();
  await dictateBtn.click();
  await page.waitForTimeout(450); // exceed minMs (350ms)
  await page.getByRole('button', { name: /Stop dictation \(patient_question\)/i }).click();

  const reviewRegion = page.getByRole('region', { name: /Transcript review and approval required/i });
  await expect(reviewRegion).toBeVisible({ timeout: 10000 });
  await expect(reviewRegion.getByText(/amoxicillin \(medication\)/i)).toBeVisible();
  await expect(reviewRegion.getByText(/0\.5 g \(dosage_or_vital\)/i)).toBeVisible();
  await expect(reviewRegion.getByText(/no chest pain \(negation\)/i)).toBeVisible();

  // CRITICAL INVARIANT: zero requests sent to /chat prior to explicit Approve + Send!
  expect(chatRequests.length).toBe(0);

  // 2. Click Approve -> populates composer with corrected transcript (still lets student inspect or send)
  await reviewRegion.getByRole('button', { name: /Approve/i }).click();
  await expect(reviewRegion).toHaveCount(0);
  const composer = page.getByPlaceholder(/Ask a history question/i);
  await expect(composer).toHaveValue('Do you have no chest pain or dyspnoea and any reaction to 0.5 g amoxicillin?');

  await page.getByRole('button', { name: /Send/i }).click();
  await expect(page.getByText(/wristband notes a penicillin allergy/i)).toBeVisible({ timeout: 10000 });
  expect(chatRequests.length).toBe(1);

  // 3. Switch to Live Voice mode -> run spoken turn -> verify live captions -> return to Text Fallback
  await page.getByRole('button', { name: /Live Voice/i }).click();
  const livePanel = page.getByTestId('live-voice-panel');
  await expect(livePanel).toBeVisible();

  await livePanel.getByRole('button', { name: /Start Speaking Turn/i }).click();
  await page.waitForTimeout(100);
  await livePanel.getByRole('button', { name: /Finish Turn & Hear Patient/i }).click();
  await expect(page.getByTestId('live-voice-caption')).toContainText(/four days ago/i, { timeout: 10000 });

  await livePanel.getByRole('button', { name: /Text Fallback/i }).click();
  await expect(page.getByPlaceholder(/Ask a history question/i)).toBeVisible();
});
