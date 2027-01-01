"""End-to-end tests for Option 3: Central Managed WhatsApp Relay Hub + Shop PC Client."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import uvicorn
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

# Isolate BOTH hub DB and shop DB before importing
_TMP = Path(tempfile.mkdtemp(prefix="xf_hub_test_"))
os.environ["XF_HUB_DATA_DIR"] = str(_TMP / "hub_data")
os.environ["XF_HUB_DB_PATH"] = str(_TMP / "hub_data" / "hub.db")
os.environ["XF_HUB_ADMIN_KEY"] = "test-admin-secret"
os.environ["XF_DEMO_SHOP_KEY"] = "xf-demo-key-shop101"
os.environ["XF_HUB_WHATSAPP_NUMBER"] = "919999911111"

os.environ["XEROXFLOW_DATA_DIR"] = str(_TMP / "shop_data")
os.environ["XEROXFLOW_DB_PATH"] = str(_TMP / "shop_data" / "shop.db")

ROOT = Path(__file__).resolve().parent.parent


def _make_pdf(pages: int = 3) -> bytes:
    p = _TMP / f"hub_test_{pages}p.pdf"
    c = canvas.Canvas(str(p))
    for i in range(pages):
        c.drawString(72, 720, f"Hub Relay Page {i + 1}")
        c.showPage()
    c.save()
    return p.read_bytes()


def _import_isolated(pkg_dir: Path, mod_name: str):
    """Import hub app and shop backend app cleanly under separate module namespaces."""
    import importlib
    sys.path.insert(0, str(pkg_dir))
    return importlib.import_module(mod_name)


class TestManagedHubEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Start Hub on a local ephemeral port so shop backend httpx client talks to it over real HTTP
        cls.hub_port = 18766
        cls.hub_url = f"http://127.0.0.1:{cls.hub_port}"

        sys.path.insert(0, str(ROOT / "hub"))
        import app.main as hub_main_mod  # noqa: E402
        cls.hub_app = hub_main_mod.app
        cls.hub_media_dir = Path(os.environ["XF_HUB_DATA_DIR"]) / "relay_media"

        cfg = uvicorn.Config(cls.hub_app, host="127.0.0.1", port=cls.hub_port, log_level="error")
        cls.hub_server = uvicorn.Server(cfg)
        cls.hub_thread = threading.Thread(target=cls.hub_server.run, daemon=True)
        cls.hub_thread.start()

        # Clear hub's `app` package cache so shop backend's `app` imports cleanly
        for k in list(sys.modules.keys()):
            if k == "app" or k.startswith("app."):
                del sys.modules[k]
        sys.path.remove(str(ROOT / "hub"))
        sys.path.insert(0, str(ROOT / "backend"))

        import httpx
        for _ in range(40):
            try:
                if httpx.get(f"{cls.hub_url}/api/hub/health", timeout=1.0).status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)

        from app.main import app as shop_app  # noqa: E402
        cls.shop_cm = TestClient(shop_app)
        cls.shop = cls.shop_cm.__enter__()
        login = cls.shop.post("/api/auth/login", json={"username": "admin", "password": "xerox123"})
        assert login.status_code == 200, login.text
        cls.shop_headers = {"Authorization": f"Bearer {login.json()['token']}"}

        cls.pdf_3p = _make_pdf(3)

    @classmethod
    def tearDownClass(cls):
        cls.shop_cm.__exit__(None, None, None)
        cls.hub_server.should_exit = True
        cls.hub_thread.join(timeout=3)
        shutil.rmtree(_TMP, ignore_errors=True)

    def test_multi_shop_routing_isolation_and_print_flow(self):
        import httpx

        admin_hdrs = {"X-Hub-Admin-Key": "test-admin-secret"}

        # 1. Founder creates a second shop (SHOP102)
        c_res = httpx.post(
            f"{self.hub_url}/api/hub/admin/shops",
            json={"shop_name": "Patel Xerox Center", "owner_phone": "+919811112222"},
            headers=admin_hdrs,
        )
        self.assertEqual(c_res.status_code, 200, c_res.text)
        shop2_code = c_res.json()["shop_code"]
        shop2_key = c_res.json()["shop_api_key"]
        self.assertEqual(shop2_code, "SHOP102")
        self.assertIn("wa.me/919999911111?text=SHOP102", c_res.json()["wa_qr_link"])

        # 2. Configure local shop PC XeroxFlow into Easy Mode (SHOP101)
        self.shop.put(
            "/api/settings",
            json={
                "updates": {
                    "whatsapp_mode": "managed_hub",
                    "hub_url": self.hub_url,
                    "hub_shop_code": "SHOP101",
                    "hub_api_key": "xf-demo-key-shop101",
                    "simulate_print_seconds": 0.1,
                }
            },
            headers=self.shop_headers,
        )

        # 3. Verify Hub connection & crisp SVG QR standee generation
        sync_info = self.shop.post("/api/hub-client/sync-now", headers=self.shop_headers)
        self.assertEqual(sync_info.status_code, 200)
        self.assertTrue(sync_info.json()["ok"])
        self.assertEqual(sync_info.json()["shop_code"], "SHOP101")

        qr_res = self.shop.get("/api/hub-client/qr.svg", headers=self.shop_headers)
        self.assertEqual(qr_res.status_code, 200)
        self.assertIn("<svg", qr_res.text)

        # 4. Unrouted customer gets polite "scan QR code" prompt
        unrouted = httpx.post(
            f"{self.hub_url}/api/hub/simulate/inbound",
            json={"customer_phone": "919800000009", "customer_name": "Unknown", "text": "hello"},
        )
        self.assertEqual(unrouted.json()["status"], "unrouted")

        # 5. Customer A scans SHOP101 QR; Customer B scans SHOP102 QR
        conn_a = httpx.post(
            f"{self.hub_url}/api/hub/simulate/inbound",
            json={"customer_phone": "919820001111", "customer_name": "Aarav", "text": "SHOP101"},
        )
        self.assertEqual(conn_a.json()["status"], "connected")
        self.assertEqual(conn_a.json()["shop_code"], "SHOP101")

        conn_b = httpx.post(
            f"{self.hub_url}/api/hub/simulate/inbound",
            json={"customer_phone": "919820002222", "customer_name": "Bhavna", "text": "SHOP102"},
        )
        self.assertEqual(conn_b.json()["status"], "connected")
        self.assertEqual(conn_b.json()["shop_code"], "SHOP102")

        # 6. Customer A sends PDF + instructions to SHOP101; Customer B sends PDF to SHOP102
        httpx.post(
            f"{self.hub_url}/api/hub/simulate/document",
            data={"customer_phone": "919820001111", "customer_name": "Aarav", "caption": "2 copies B&W double side A4"},
            files={"file": ("aarav_notes.pdf", self.pdf_3p, "application/pdf")},
        )
        httpx.post(
            f"{self.hub_url}/api/hub/simulate/document",
            data={"customer_phone": "919820002222", "customer_name": "Bhavna", "caption": "1 copy colour single side"},
            files={"file": ("bhavna_private.pdf", self.pdf_3p, "application/pdf")},
        )

        # 7. SHOP101 syncs — MUST get ONLY Aarav's PDF (NOT Bhavna's!), MUST NOT print yet!
        s1 = self.shop.post("/api/hub-client/sync-now", headers=self.shop_headers).json()
        self.assertEqual(s1["sync"]["processed"], 1)

        jobs = self.shop.get("/api/jobs", headers=self.shop_headers).json()["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["original_filename"], "aarav_notes.pdf")
        self.assertEqual(jobs[0]["page_count"], 3)
        self.assertEqual(jobs[0]["status"], "Waiting for START")

        # Hub media file MUST be wiped after ACK for customer privacy!
        leftover_shop1 = list(self.hub_media_dir.glob("*"))
        self.assertEqual(len(leftover_shop1), 1)  # Only Bhavna's undelivered SHOP102 file remains!

        # 8. Customer A replies START through Hub -> confirms quote ONLY (does NOT auto-print!)
        httpx.post(
            f"{self.hub_url}/api/hub/simulate/inbound",
            json={"customer_phone": "919820001111", "customer_name": "Aarav", "text": "START"},
        )
        self.shop.post("/api/hub-client/sync-now", headers=self.shop_headers)

        job_id = jobs[0]["id"]
        after_start = self.shop.get(f"/api/jobs/{job_id}", headers=self.shop_headers).json()["job"]
        self.assertEqual(after_start["status"], "Ready to Print")
        self.assertTrue(after_start["start_command_received"])

        # Shop owner reviews and clicks Start Print -> prints and sends reply via Hub!
        self.assertEqual(self.shop.post(f"/api/jobs/{job_id}/admin-print", headers=self.shop_headers).status_code, 200)
        deadline = time.time() + 5.0
        final_status = ""
        while time.time() < deadline:
            final_status = self.shop.get(f"/api/jobs/{job_id}", headers=self.shop_headers).json()["job"]["status"]
            if final_status == "Completed":
                break
            time.sleep(0.1)
        self.assertEqual(final_status, "Completed")

        # Verify outbound replies flowed back through Hub to Aarav
        out_log = httpx.get(f"{self.hub_url}/api/hub/outbound-log").json()["messages"]
        aarav_replies = [m for m in out_log if m["to_phone"] == "919820001111" and m["shop_code"] == "SHOP101"]
        self.assertGreaterEqual(len(aarav_replies), 3)

        # Verify SHOP102 still has Bhavna's isolated file waiting for SHOP102's key
        poll_2 = httpx.post(
            f"{self.hub_url}/api/hub/agent/poll",
            json={"ack_event_ids": [], "limit": 10},
            headers={"X-Shop-Code": shop2_code, "X-Shop-Key": shop2_key},
        ).json()
        self.assertEqual(len(poll_2["events"]), 1)
        self.assertEqual(poll_2["events"][0]["filename"], "bhavna_private.pdf")


if __name__ == "__main__":
    unittest.main(verbosity=2)
