"""Backend API smoke tests. Run from backend/: python ../tests/smoke_test.py"""
import os, tempfile, sys
from pathlib import Path

# Set an isolated database before importing the app.
tmp = tempfile.NamedTemporaryFile(prefix='bcs-test-', suffix='.db', delete=False)
tmp.close()
os.environ['CLINICAL_SIM_DB'] = tmp.name
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi.testclient import TestClient
import main

client = TestClient(main.app)
assert client.get('/api/health').status_code == 200
# Unauthenticated callers must be rejected on protected clinical/educator routes in ALL modes.
assert client.get('/api/cases').status_code == 401
assert client.post('/api/sessions', json={'learner':'Anon','case_id':'malaria-001','mode':'practice'}).status_code == 401

from identity import create_user, issue_session, init_identity_schema
dev_db = main.conn()
init_identity_schema(dev_db)
dev_db.execute("INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
               ('dev-institution','Dev Teaching Hospital','2026-01-01T00:00:00+00:00'))
dev_learner_id = create_user(dev_db, email='dev-learner@example.test', display_name='Smoke test',
                             password='learner-test-password-123', role='medical_student', institution_id='dev-institution')
dev_edu_id = create_user(dev_db, email='dev-educator@example.test', display_name='Dev Educator',
                         password='educator-test-password-123', role='educator', institution_id='dev-institution')
dev_learner_hdr = {'Authorization': f'Bearer {issue_session(dev_db, dev_learner_id)}'}
dev_edu_hdr = {'Authorization': f'Bearer {issue_session(dev_db, dev_edu_id)}'}
dev_db.commit()
dev_db.close()

public = client.get('/api/cases', headers=dev_learner_hdr).json()['cases']
assert len(public) >= 6
assert 'diagnosis' not in str(public).lower()
assert 'antimalarial' not in str(public).lower()

s = client.post('/api/sessions', headers=dev_learner_hdr, json={'learner':'Smoke test','case_id':'malaria-001','mode':'practice'})
assert s.status_code == 200, s.text
sid = s.json()['session_id']
r = client.post(f'/api/sessions/{sid}/investigations', headers=dev_learner_hdr, json={'test_id':'malaria-rdt','indication':'Fever and chills in malaria-endemic setting'})
assert r.status_code == 200 and r.json()['configured'] and r.json()['appropriate']
r = client.post(f'/api/sessions/{sid}/investigations', headers=dev_learner_hdr, json={'test_id':'ct-head','indication':'Routine screening'})
assert r.status_code == 200 and r.json()['configured'] and not r.json()['appropriate'] and not r.json()['image_available']
r = client.post(f'/api/sessions/{sid}/finish', headers=dev_learner_hdr, json={'differential':['malaria','viral illness'],'final_diagnosis':'Malaria','management':['Appropriate treatment per current local guideline','Follow-up and safety-netting'],'reflection':'Positive malaria RDT supports diagnosis'})
assert r.status_code == 200 and r.json()['status'] == 'formative_unvalidated'

exam = client.post('/api/educator/exams', headers=dev_edu_hdr, json={'title':'Smoke test exam','case_id':'pregnancy-001','duration':5,'pass_mark':70})
assert exam.status_code == 200, exam.text
join = client.post('/api/sessions', headers=dev_learner_hdr, json={'learner':'Exam test','case_id':'trauma-001','mode':'exam','exam_code':exam.json()['code']})
assert join.status_code == 200 and join.json()['case_id'] is None
assert join.json()['session_token'] and 'pass_mark' not in join.json()['examination']
assert join.json()['examination']['title'] == 'Controlled examination'
assert join.json()['patient']['vitals'] is None
assert join.json()['examination']['duration'] == 5
exam_finish = client.post(f"/api/sessions/{join.json()['session_id']}/finish", headers=dev_learner_hdr, json={
    'differential':['preeclampsia','migraine'], 'final_diagnosis':'Preeclampsia',
    'management':['Urgent obstetric referral','Monitor observations'], 'reflection':'Escalate urgently'
})
assert exam_finish.status_code == 200, exam_finish.text
assert exam_finish.json()['status'] == 'submitted_pending_educator_review'
assert 'hidden_case_diagnosis' not in exam_finish.json() and 'score' not in exam_finish.json()
assert 'diagnosis' not in str(exam_finish.json()).lower()
# Production mode must reject requests when the access secret is not configured/supplied.
main.APP_ENV = 'production'
try:
    main.validate_production_configuration()
    raise AssertionError('Unsafe production configuration should be rejected')
except RuntimeError:
    pass
main.PILOT_TOKEN = 'p' * 40
main.EDUCATOR_TOKEN = 'e' * 40
os.environ['CORS_ORIGINS'] = 'https://sim.example.edu'
main.validate_production_configuration()
assert client.post('/api/sessions', json={'learner':'No token','case_id':'malaria-001','mode':'practice'}).status_code == 401
main.PILOT_TOKEN = 'test-pilot-secret'
# Production educator routes must use individually provisioned identity sessions,
# not the old shared educator token. Provision fixtures directly, as an offline admin would.
identity_db = main.conn()
init_identity_schema(identity_db)
identity_db.execute("INSERT INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
                    ('test-institution','Test Institution','2026-01-01T00:00:00+00:00'))
learner_id = create_user(identity_db,email='learner@example.test',display_name='Test Learner',
                          password='learner-test-password-123',role='learner',institution_id='test-institution')
educator_id = create_user(identity_db,email='educator@example.test',display_name='Verified Educator',
                           password='educator-test-password-123',role='educator',institution_id='test-institution')
learner_token = issue_session(identity_db,learner_id)
educator_token = issue_session(identity_db,educator_id)
identity_db.commit()
identity_db.close()
assert client.get('/api/educator/dashboard').status_code == 401
assert client.get('/api/educator/dashboard', headers={'X-Educator-Token':'e'*40}).status_code == 401
assert client.get('/api/educator/dashboard', headers={'Authorization':f'Bearer {learner_token}'}).status_code == 403
assert client.get('/api/educator/dashboard', headers={'Authorization':f'Bearer {educator_token}'}).status_code == 200
legacy_start = client.post('/api/sessions', headers={'X-Pilot-Token':'test-pilot-secret'}, json={'learner':'Unverified session','case_id':'malaria-001','mode':'practice'})
assert legacy_start.status_code == 401, legacy_start.text
secure = client.post('/api/sessions', headers={'Authorization':f'Bearer {learner_token}'}, json={'learner':'Forged label','case_id':'malaria-001','mode':'practice'})
assert secure.status_code == 200, secure.text
secure_data = secure.json()
assert client.post(f"/api/sessions/{secure_data['session_id']}/chat", headers={'X-Session-Token':secure_data['session_token']}, json={'message':'When did it start?'}).status_code == 401
assert client.post(f"/api/sessions/{secure_data['session_id']}/chat", headers={'Authorization':f'Bearer {learner_token}'}, json={'message':'When did it start?'}).status_code == 200
main.APP_ENV = 'development'

case_draft = client.post('/api/educator/case-draft', headers={'Authorization':f'Bearer {educator_token}'}, json={'topic':'Pediatric dehydration','specialty':'Pediatrics','source_references':['educator supplied protocol']})
assert case_draft.status_code == 200 and case_draft.json()['status'] == 'draft_requires_clinical_review'
assert client.get('/api/educator/dashboard', headers={'Authorization':f'Bearer {educator_token}'}).status_code == 200
# Template-only scaffold must not be publishable, even with an independent reviewer and approver.
draft_id = case_draft.json()['draft_id']
edu2_db = main.conn()
rev_id = create_user(edu2_db,email='rev@example.test',display_name='Rev Educator',password='reviewer-test-password-123',role='educator',institution_id='test-institution')
app_id = create_user(edu2_db,email='app@example.test',display_name='App Educator',password='approver-test-password-123',role='educator',institution_id='test-institution')
rev_tok = issue_session(edu2_db, rev_id)
app_tok = issue_session(edu2_db, app_id)
edu2_db.commit(); edu2_db.close()
assert client.post(f'/api/educator/case-drafts/{draft_id}/review', headers={'Authorization':f'Bearer {rev_tok}'}, json={'reviewer':'Rev Educator','review_notes':'Template check review'}).status_code == 200
blocked = client.post(f'/api/educator/case-drafts/{draft_id}/approve-and-publish', headers={'Authorization':f'Bearer {app_tok}'}, json={'reviewer':'App Educator','review_notes':'This test does not represent clinical approval.'})
assert blocked.status_code == 422, blocked.text
print('PASS: API smoke tests, exam result confidentiality, and production access-token gate, per-session authorization and exam-case confidentiality.')
os.unlink(tmp.name)
