"""API integration tests for Phase 4 bedside equipment and physiology endpoints."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

DB_PATH = Path("test_phys_endpoints.db").resolve()
os.environ["APP_ENV"] = "development"
os.environ["CLINICAL_SIM_DB"] = str(DB_PATH)

import auth_routes
from identity import create_user, init_identity_schema, issue_session
import main
from main import app
from starlette.testclient import TestClient


class TestPhysiologyEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if DB_PATH.exists():
            DB_PATH.unlink()
        main.DB_PATH = DB_PATH
        auth_routes.DB_PATH = DB_PATH
        main.init_db()

        with main.conn() as db:
            init_identity_schema(db)
            db.execute(
                "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
                ("inst-test", "Test University Teaching Hospital", main.now()),
            )
            cls.uid = create_user(
                db,
                email="resident@hospital.test",
                display_name="Dr Resident",
                password="password-123456",
                role="doctor",
                institution_id="inst-test",
            )
            tok = issue_session(db, cls.uid)
            cls.headers = {"Authorization": f"Bearer {tok}"}

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if DB_PATH.exists():
            try:
                DB_PATH.unlink()
            except Exception:
                pass

    def test_session_creation_with_variation_seed(self):
        r = self.client.post(
            "/api/sessions",
            json={"case_id": "respiratory-severe-001", "mode": "practice", "variation_seed": "seed-xyz-123"},
            headers=self.headers,
        )
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        sid = data["session_id"]

        enc = self.client.get(f"/api/sessions/{sid}/encounter", headers=self.headers).json()
        self.assertIn("extended_physiology", enc)
        self.assertEqual(enc["extended_physiology"]["engine_version"], "2.0.0")

    def test_intervene_with_bounds_and_parameters(self):
        # 1. Start new session
        r = self.client.post(
            "/api/sessions",
            json={"case_id": "respiratory-severe-001", "mode": "practice"},
            headers=self.headers,
        )
        sid = r.json()["session_id"]

        # 2. Out of bounds oxygen flow triggers 422
        bad_oxy = self.client.post(
            f"/api/sessions/{sid}/intervene",
            json={"action": "oxygen", "params": {"flow_l_min": 100.0}},
            headers=self.headers,
        )
        self.assertEqual(bad_oxy.status_code, 422)

        # 3. Valid parameterized intervention
        good_oxy = self.client.post(
            f"/api/sessions/{sid}/intervene",
            json={"action": "oxygen", "params": {"flow_l_min": 15.0, "device": "non_rebreather"}},
            headers=self.headers,
        )
        self.assertEqual(good_oxy.status_code, 200, good_oxy.text)
        data = good_oxy.json()
        self.assertEqual(data["action"], "oxygen")
        self.assertEqual(data["state"]["vitals"]["spo2"], 94)
        self.assertEqual(data["state"]["extended_physiology"]["fio2"], 0.81)

    def test_authoritative_bedside_devices(self):
        r = self.client.post(
            "/api/sessions",
            json={"case_id": "respiratory-severe-001", "mode": "practice"},
            headers=self.headers,
        )
        sid = r.json()["session_id"]

        # 1. Acquire 12-lead ECG
        ecg_res = self.client.post(
            f"/api/sessions/{sid}/devices/ecg",
            json={"lead_mode": "12_lead_diagnostic"},
            headers=self.headers,
        )
        self.assertEqual(ecg_res.status_code, 200, ecg_res.text)
        ecg_data = ecg_res.json()
        self.assertEqual(ecg_data["device"], "12_lead_ecg")
        self.assertIn("P-pulmonale", ecg_data["result"]["clinical_interpretation"])

        # 2. Analyze ABG
        abg_res = self.client.post(
            f"/api/sessions/{sid}/devices/abg",
            json={"sample_type": "arterial"},
            headers=self.headers,
        )
        self.assertEqual(abg_res.status_code, 200, abg_res.text)
        abg_data = abg_res.json()
        self.assertEqual(abg_data["device"], "abg_analyzer")
        self.assertLess(abg_data["result"]["ph"], 7.45)
        self.assertGreater(abg_data["result"]["lactate_mmol_l"], 1.0)

        # 3. Defibrillator analyze rhythm (safe)
        defib_chk = self.client.post(
            f"/api/sessions/{sid}/devices/defibrillator",
            json={"action": "analyze_rhythm"},
            headers=self.headers,
        )
        self.assertEqual(defib_chk.status_code, 200, defib_chk.text)
        self.assertFalse(defib_chk.json()["result"]["shock_advised"])

        # 4. Defibrillator deliver shock blocked by ALS safety gate
        defib_shock = self.client.post(
            f"/api/sessions/{sid}/devices/defibrillator",
            json={"action": "deliver_shock", "energy_joules": 200, "synchronized": False},
            headers=self.headers,
        )
        self.assertEqual(defib_shock.status_code, 409)
        self.assertIn("ALS Safety Block", defib_shock.json()["detail"])

        # 5. Check encounter snapshot contains device events
        enc = self.client.get(f"/api/sessions/{sid}/encounter", headers=self.headers).json()
        self.assertTrue(len(enc["device_events"]) >= 3)
        device_types = [d["type"] for d in enc["device_events"]]
        self.assertIn("device_ecg_12_lead", device_types)
        self.assertIn("device_abg_panel", device_types)
        self.assertIn("device_defibrillator", device_types)


if __name__ == "__main__":
    unittest.main()
