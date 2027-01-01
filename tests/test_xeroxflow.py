"""Comprehensive automated tests for XeroxFlow parser, pricing, security & ALL 10 safety rules."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

# Isolate test DB & storage before importing app
_TMP_DIR = Path(tempfile.mkdtemp(prefix="xeroxflow_test_"))
os.environ["XEROXFLOW_DATA_DIR"] = str(_TMP_DIR / "data")
os.environ["XEROXFLOW_DB_PATH"] = str(_TMP_DIR / "data" / "test.db")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app.main import app  # noqa: E402
from app.parser import parse_message  # noqa: E402
from app.pricing import DEFAULT_PRICING, calculate_items_estimate, calculate_job_estimate, expand_page_range  # noqa: E402
from app.security import sanitize_filename, validate_and_scan_upload  # noqa: E402
from app.bridge import ensure_bridge_table_and_secret  # noqa: E402


def _make_sample_pdf(pages: int = 4) -> bytes:
    tmp_pdf = _TMP_DIR / f"sample_{pages}p.pdf"
    c = canvas.Canvas(str(tmp_pdf))
    for i in range(pages):
        c.drawString(72, 720, f"Test page {i + 1} of {pages}")
        c.showPage()
    c.save()
    return tmp_pdf.read_bytes()


class TestParser(unittest.TestCase):
    def test_standard_instructions(self):
        p = parse_message("Print 20 copies, black and white, double side, A4")
        self.assertEqual(p.intent, "instructions")
        self.assertEqual(p.copies, 20)
        self.assertEqual(p.color_mode, "bw")
        self.assertEqual(p.duplex_mode, "double")
        self.assertEqual(p.paper_size, "A4")

    def test_color_a3_sets_and_page_range(self):
        p = parse_message("Print 5 sets, colour, A3, single-sided, pages 1 to 10 only")
        self.assertEqual(p.copies, 5)
        self.assertTrue(p.is_sets)
        self.assertTrue(p.collate)
        self.assertEqual(p.color_mode, "color")
        self.assertEqual(p.paper_size, "A3")
        self.assertEqual(p.duplex_mode, "single")
        self.assertEqual(p.page_range, "1-10")

    def test_hinglish_phrases(self):
        p = parse_message("3 copies rangin dono side A4")
        self.assertEqual(p.copies, 3)
        self.assertEqual(p.color_mode, "color")
        self.assertEqual(p.duplex_mode, "double")

    def test_exact_start_only(self):
        self.assertEqual(parse_message("START").intent, "start")
        self.assertEqual(parse_message("start.").intent, "start")
        self.assertEqual(parse_message("START XF-1002").target_job_ref, "XF-1002")
        self.assertEqual(parse_message("START 1").target_job_ref, "1")
        # Must NOT match casual sentences containing "start"
        casual = parse_message("please start printing when ready")
        self.assertNotEqual(casual.intent, "start")

    def test_ambiguous_detection(self):
        p = parse_message("Print 2 or 3 copies B&W colour single double")
        self.assertTrue(p.copies_ambiguous)
        self.assertTrue(p.color_ambiguous)
        self.assertTrue(p.duplex_ambiguous)

    def test_cancel_and_status(self):
        self.assertEqual(parse_message("CANCEL").intent, "cancel")
        self.assertEqual(parse_message("CANCEL ALL").target_job_ref, "ALL")
        self.assertEqual(parse_message("STATUS").intent, "status")

    def test_multi_variant_bw_and_color(self):
        p = parse_message("1 copy B&W and 1 copy colour, single side, A4")
        self.assertEqual(p.intent, "instructions")
        self.assertFalse(p.color_ambiguous)
        self.assertFalse(p.copies_ambiguous)
        self.assertEqual(len(p.items), 2)
        self.assertEqual(p.items[0].copies, 1)
        self.assertEqual(p.items[0].color_mode, "bw")
        self.assertEqual(p.items[0].duplex_mode, "single")
        self.assertEqual(p.items[1].copies, 1)
        self.assertEqual(p.items[1].color_mode, "color")
        self.assertEqual(p.items[1].duplex_mode, "single")

    def test_multi_variant_page1_color_rest_bw(self):
        p = parse_message("Page 1 colour, rest B&W, 1 copy, single side")
        self.assertEqual(p.intent, "instructions")
        self.assertEqual(len(p.items), 2)
        self.assertEqual(p.items[0].page_range, "1")
        self.assertEqual(p.items[0].color_mode, "color")
        self.assertEqual(p.items[1].page_range, "REST")
        self.assertEqual(p.items[1].color_mode, "bw")
        self.assertEqual(p.items[0].copies, 1)
        self.assertEqual(p.items[1].copies, 1)

    def test_hinglish_multi_variant(self):
        p = parse_message("ek b&w aur ek rangin dono side")
        self.assertEqual(p.intent, "instructions")
        self.assertEqual(len(p.items), 2)
        self.assertEqual({it.color_mode for it in p.items}, {"bw", "color"})
        self.assertTrue(all(it.duplex_mode == "double" for it in p.items))

    def test_parser_additional_edge_cases(self):
        # No delimiter between two copy+color pairs
        p1 = parse_message("1 bw 1 color")
        self.assertEqual(len(p1.items), 2)
        self.assertEqual([(i.copies, i.color_mode) for i in p1.items], [(1, "bw"), (1, "color")])

        # No comma with "1st page" + "rest" + trailing "1 copy single side"
        p2 = parse_message("1st page color rest bw 1 copy single side")
        self.assertEqual(len(p2.items), 2)
        self.assertEqual([(i.page_range, i.color_mode, i.copies, i.duplex_mode) for i in p2.items], [("1", "color", 1, "single"), ("REST", "bw", 1, "single")])

        # "first page colour, rest B&W, single side, 1 copy" -> 2 items, NOT 3!
        p3 = parse_message("first page colour, rest B&W, single side, 1 copy")
        self.assertEqual(len(p3.items), 2)
        self.assertEqual(p3.items[0].page_range, "1")
        self.assertEqual(p3.items[1].page_range, "REST")
        self.assertTrue(all(i.copies == 1 and i.duplex_mode == "single" for i in p3.items))

        # "front page color remaining bw" & "cover page colour rest bw"
        for phrase in ("front page color remaining bw", "cover page colour rest bw"):
            pm = parse_message(phrase)
            self.assertEqual(len(pm.items), 2, phrase)
            self.assertEqual(pm.items[0].page_range, "1", phrase)
            self.assertEqual(pm.items[1].page_range, "REST", phrase)

        # Trailing numbers after colour
        p4 = parse_message("a4 colour 1, b&w 2")
        self.assertEqual(len(p4.items), 2)
        self.assertEqual([(i.copies, i.color_mode, i.paper_size) for i in p4.items], [(1, "color", "A4"), (2, "bw", "A4")])

        # Ordinal copy split
        p5 = parse_message("print 2 copies B&W, 1st copy single, 2nd copy double")
        self.assertEqual(len(p5.items), 2)
        self.assertEqual([(i.copies, i.color_mode, i.duplex_mode) for i in p5.items], [(1, "bw", "single"), (1, "bw", "double")])


class TestPricing(unittest.TestCase):
    def test_duplex_sheet_math(self):
        est = calculate_job_estimate(
            total_pages=5, copies=2, color_mode="bw", duplex_mode="double",
            paper_size="A4", page_range="all", pricing=DEFAULT_PRICING,
        )
        # 5 pages duplex = 3 physical sheets per copy * 2 copies = 6 sheets * ₹3 = ₹18
        self.assertEqual(est["sheets_per_copy"], 3)
        self.assertEqual(est["total_sheets"], 6)
        self.assertEqual(est["total_amount"], 18.0)

    def test_bulk_discount_and_gst(self):
        p = dict(DEFAULT_PRICING, gst_enabled=True, gst_percent=18.0)
        est = calculate_job_estimate(
            total_pages=10, copies=10, color_mode="bw", duplex_mode="single",
            paper_size="A4", page_range="all", pricing=p,
        )
        # 100 sheets * ₹2 = ₹200, 10% discount = ₹20, taxable = ₹180, GST 18% = ₹32.40, total = ₹212.40
        self.assertEqual(est["subtotal"], 200.0)
        self.assertEqual(est["discount"], 20.0)
        self.assertEqual(est["gst_amount"], 32.4)
        self.assertEqual(est["total_amount"], 212.4)

    def test_multi_item_pricing_rollup(self):
        res = calculate_items_estimate(
            total_pages=4,
            items=[
                {"copies": 1, "color_mode": "bw", "duplex_mode": "single", "paper_size": "A4", "page_range": "all"},
                {"copies": 1, "color_mode": "color", "duplex_mode": "single", "paper_size": "A4", "page_range": "all"},
            ],
            pricing=DEFAULT_PRICING,
        )
        # 4 B&W @ ₹2 = ₹8 + 4 Colour @ ₹10 = ₹40 => ₹48, 8 sheets total
        self.assertEqual(res["total_sheets"], 8)
        self.assertEqual(res["total_amount"], 48.0)
        self.assertEqual(res["items"][0]["subtotal"], 8.0)
        self.assertEqual(res["items"][1]["subtotal"], 40.0)

    def test_odd_duplex_single_rate_option(self):
        p = dict(DEFAULT_PRICING, odd_duplex_single_rate=True)
        est = calculate_job_estimate(
            total_pages=5, copies=1, color_mode="bw", duplex_mode="double",
            paper_size="A4", page_range="all", pricing=p,
        )
        # 2 full double sheets @ ₹3 = ₹6 + 1 odd single page @ ₹2 = ₹8
        self.assertEqual(est["subtotal"], 8.0)

    def test_expand_page_range_preserve_order(self):
        self.assertEqual(expand_page_range(5, "2, 1, 1", preserve_order=True), [2, 1, 1])
        self.assertEqual(expand_page_range(5, "2, 1, 1", preserve_order=False), [1, 2])


class TestSecurity(unittest.TestCase):
    def test_reject_disguised_executable(self):
        ok, err, _, _ = validate_and_scan_upload("invoice.pdf", b"MZ\x90\x00not a pdf")
        self.assertFalse(ok)
        self.assertIn("signature", err.lower())

    def test_reject_unsupported_extension(self):
        ok, _, _, _ = validate_and_scan_upload("script.bat", b"echo hello")
        self.assertFalse(ok)

    def test_reject_pdf_launch_action(self):
        ok, err, _, _ = validate_and_scan_upload("bad.pdf", b"%PDF-1.4 /Launch /URI")
        self.assertFalse(ok)
        self.assertIn("launch", err.lower())

    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("../../evil/test?.pdf"), "test_.pdf")


class TestEndToEndSafetyWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(app)
        cls.client = cls.client_cm.__enter__()
        login_res = cls.client.post("/api/auth/login", json={"username": "admin", "password": "xerox123"})
        assert login_res.status_code == 200, login_res.text
        cls.headers = {"Authorization": f"Bearer {login_res.json()['token']}"}
        # Fast virtual printing for tests
        cls.client.put("/api/settings", json={"updates": {"simulate_print_seconds": 0.1}}, headers=cls.headers)
        cls.pdf_4p = _make_sample_pdf(4)
        cls.bridge_headers = {"X-Bridge-Secret": ensure_bridge_table_and_secret()}

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)
        shutil.rmtree(_TMP_DIR, ignore_errors=True)

    def _wait_for_status(self, job_id: int, expected: set[str], timeout: float = 5.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/jobs/{job_id}", headers=self.headers)
            job = r.json()["job"]
            if job["status"] in expected:
                return job
            time.sleep(0.1)
        return self.client.get(f"/api/jobs/{job_id}", headers=self.headers).json()["job"]

    def test_full_safety_rules_lifecycle(self):
        rahul = "919820000001"
        priya = "919820000002"

        # Rule 1: Upload PDF MUST NOT print (even with "START" in caption!)
        r_up = self.client.post(
            "/api/bridge/document",
            data={"phone": rahul, "name": "Rahul", "caption": "START"},
            files={"file": ("notes.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_up.status_code, 200)
        job = r_up.json()["job"]
        job_id = job["id"]
        self.assertEqual(job["page_count"], 4)
        self.assertEqual(job["status"], "Document Received")
        self.assertFalse(job["start_command_received"])

        # Rule 6: START while instructions missing must be BLOCKED
        r_early = self.client.post(
            "/api/bridge/text",
            json={"phone": rahul, "name": "Rahul", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_early.json()["status"], "blocked")

        # Rule 2: Sending complete instructions MUST NOT print
        r_inst = self.client.post(
            "/api/bridge/text",
            json={"phone": rahul, "name": "Rahul", "text": "Print 5 copies, black and white, double side, A4"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_inst.json()["job"]["status"], "Waiting for START")
        self.assertTrue(r_inst.json()["job"]["settings_confirmed"])

        # Rule 3: Another customer's START must NOT trigger Rahul's job
        r_other = self.client.post(
            "/api/bridge/text",
            json={"phone": priya, "name": "Priya", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_other.json()["status"], "no_pending_job")
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}", headers=self.headers).json()["job"]["status"], "Waiting for START")

        # Rule 3 (new owner-only control): Customer START ONLY confirms quote — NEVER prints automatically!
        r_start = self.client.post(
            "/api/bridge/text",
            json={"phone": rahul, "name": "Rahul", "text": "START", "external_message_id": "msg_start_1"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_start.json()["status"], "awaiting_owner_approval")
        after_cust_start = self.client.get(f"/api/jobs/{job_id}", headers=self.headers).json()["job"]
        self.assertEqual(after_cust_start["status"], "Ready to Print")
        self.assertTrue(after_cust_start["start_command_received"])

        # Resuming a paused queue MUST NOT auto-print a customer-confirmed job before owner approves!
        self.client.post("/api/queue/pause", json={"paused": True}, headers=self.headers)
        res_resume = self.client.post("/api/queue/pause", json={"paused": False}, headers=self.headers).json()
        self.assertEqual(res_resume["resumed_jobs_started"], 0)
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}", headers=self.headers).json()["job"]["status"], "Ready to Print")

        # ONLY shop owner clicking Start Print (/admin-print) begins printing!
        r_owner_print = self.client.post(f"/api/jobs/{job_id}/admin-print", headers=self.headers)
        self.assertEqual(r_owner_print.status_code, 200)
        done_job = self._wait_for_status(job_id, {"Completed", "Failed"})
        self.assertEqual(done_job["status"], "Completed")
        self.assertTrue(Path(done_job["print_artifact_path"]).exists())

        # Rule 8: Duplicate START (new message ID AND same message ID) must NOT duplicate print
        r_dup_id = self.client.post(
            "/api/bridge/text",
            json={"phone": rahul, "name": "Rahul", "text": "START", "external_message_id": "msg_start_1"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_dup_id.json()["status"], "duplicate_ignored")
        r_dup = self.client.post(
            "/api/bridge/text",
            json={"phone": rahul, "name": "Rahul", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_dup.json()["status"], "duplicate_start_blocked")

        # Rule 5: Multiple pending jobs -> disambiguation required
        self.client.post(
            "/api/bridge/document",
            data={"phone": priya, "name": "Priya", "caption": "2 copies colour single side"},
            files={"file": ("doc1.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        r_doc2 = self.client.post(
            "/api/bridge/document",
            data={"phone": priya, "name": "Priya", "caption": "3 copies B&W double side"},
            files={"file": ("doc2.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        doc2_code = r_doc2.json()["job"]["job_code"]
        doc2_id = r_doc2.json()["job"]["id"]
        r_amb = self.client.post(
            "/api/bridge/text",
            json={"phone": priya, "name": "Priya", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_amb.json()["status"], "disambiguation_needed")

        # Rule 7: CANCEL permanently stops doc2
        r_cancel = self.client.post(
            "/api/bridge/text",
            json={"phone": priya, "name": "Priya", "text": f"CANCEL {doc2_code}"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_cancel.json()["status"], "ok")
        self.assertEqual(self.client.get(f"/api/jobs/{doc2_id}", headers=self.headers).json()["job"]["status"], "Cancelled")

        # Rule 9: Master Emergency Stop blocks owner Start Print; customer START never prints anyway
        self.client.post("/api/queue/emergency-stop", json={"active": True, "reason": "test stop"}, headers=self.headers)
        r_es_start = self.client.post(
            "/api/bridge/text",
            json={"phone": priya, "name": "Priya", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_es_start.json()["status"], "awaiting_owner_approval")
        doc1_id = self.client.get("/api/jobs", params={"phone": priya, "status": "Ready to Print"}, headers=self.headers).json()["jobs"][0]["id"]
        r_es_admin = self.client.post(f"/api/jobs/{doc1_id}/admin-print", headers=self.headers)
        self.assertEqual(r_es_admin.status_code, 400)
        self.client.post("/api/queue/emergency-stop", json={"active": False}, headers=self.headers)
        self.client.post("/api/queue/pause", json={"paused": False}, headers=self.headers)
        self.assertEqual(self.client.get(f"/api/jobs/{doc1_id}", headers=self.headers).json()["job"]["status"], "Ready to Print")

        # Rule 10: Corrupted PDF rejected cleanly
        r_bad = self.client.post(
            "/api/bridge/document",
            data={"phone": rahul, "name": "Rahul"},
            files={"file": ("corrupt.pdf", b"%PDF-1.4 garbage bytes", "application/pdf")},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_bad.json()["status"], "rejected")

        # Verify receipt & CSV export endpoints
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}/receipt", headers=self.headers).status_code, 200)
        csv_res = self.client.get("/api/reports/export-csv", headers=self.headers)
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("XF-", csv_res.text)

        # Verify WhatsApp secret masking
        self.client.put("/api/settings", json={"updates": {"whatsapp_access_token": "EAAG_super_secret_token_9999"}}, headers=self.headers)
        s_res = self.client.get("/api/settings", headers=self.headers).json()["settings"]
        self.assertEqual(s_res["whatsapp_access_token"], "")
        self.assertIn("****", s_res["whatsapp_access_token_masked"])

    def test_mixed_bw_and_color_workflow_and_hash_enforcement(self):
        amit = "919820000099"
        # Configure distinct virtual printer routing names for B&W vs Colour
        self.client.post(
            "/api/printers/routing",
            json={
                "default_bw_printer": "Virtual BW Laser",
                "default_color_printer": "Virtual Color Inkjet",
            },
            headers=self.headers,
        )

        # Upload 4-page PDF with mixed instruction right in caption
        r_up = self.client.post(
            "/api/bridge/document",
            data={"phone": amit, "name": "Amit", "caption": "1 copy B&W and 1 copy colour, single side, A4"},
            files={"file": ("mixed.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_up.status_code, 200)
        job = r_up.json()["job"]
        job_id = job["id"]
        self.assertEqual(job["status"], "Waiting for START")
        self.assertEqual(len(job["items"]), 2)
        self.assertEqual(job["total_sheets"], 8)
        self.assertEqual(job["estimated_cost"], 48.0)  # 4*2 + 4*10
        self.assertEqual(job["items"][0]["printer_name"], "Virtual BW Laser")
        self.assertEqual(job["items"][1]["printer_name"], "Virtual Color Inkjet")

        # Rule 4: Owner modifies job items AFTER quote was sent -> customer START must be blocked once!
        r_edit = self.client.put(
            f"/api/jobs/{job_id}/items",
            json={
                "items": [
                    {"label": "Cover Colour", "copies": 1, "color_mode": "color", "duplex_mode": "single", "paper_size": "A4", "page_range": "1"},
                    {"label": "Rest B&W", "copies": 1, "color_mode": "bw", "duplex_mode": "single", "paper_size": "A4", "page_range": "2-4"},
                ]
            },
            headers=self.headers,
        )
        self.assertEqual(r_edit.status_code, 200)
        edited = r_edit.json()["job"]
        self.assertEqual(edited["estimated_cost"], 16.0)  # 1*10 + 3*2

        # First START blocked due to hash mismatch (owner edited job -> confirmed_settings_hash cleared!)
        r_stale = self.client.post(
            "/api/bridge/text",
            json={"phone": amit, "name": "Amit", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_stale.json()["status"], "blocked")
        self.assertIn("updated", r_stale.json()["reply"].lower())

        # Second START confirms updated quote for owner review (still does NOT auto-print!)
        r_ok = self.client.post(
            "/api/bridge/text",
            json={"phone": amit, "name": "Amit", "text": "START"},
            headers=self.bridge_headers,
        )
        self.assertEqual(r_ok.json()["status"], "awaiting_owner_approval")
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}", headers=self.headers).json()["job"]["status"], "Ready to Print")

        # Shop owner clicks Start Print -> prints BOTH sets!
        r_print = self.client.post(f"/api/jobs/{job_id}/admin-print", headers=self.headers)
        self.assertEqual(r_print.status_code, 200)
        done = self._wait_for_status(job_id, {"Completed", "Failed", "Partially Completed"})
        self.assertEqual(done["status"], "Completed")
        self.assertEqual(len(done["items"]), 2)
        self.assertTrue(all(it["status"] == "Completed" for it in done["items"]))
        self.assertTrue(all(Path(it["print_artifact_path"]).exists() for it in done["items"]))

        # Verify Page 1 Colour / Rest B&W NLP resolution too
        r_p1 = self.client.post(
            "/api/bridge/document",
            data={"phone": amit, "name": "Amit", "caption": "Page 1 colour, rest B&W, 1 copy, single side"},
            files={"file": ("cover.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        p1_job = r_p1.json()["job"]
        self.assertEqual(p1_job["items"][0]["page_range"], "1")
        self.assertEqual(p1_job["items"][1]["page_range"], "2-4")
        self.assertEqual(p1_job["estimated_cost"], 16.0)

        # Reset routing back to default simulator
        self.client.post(
            "/api/printers/routing",
            json={"default_bw_printer": "", "default_color_printer": "", "default_a3_printer": ""},
            headers=self.headers,
        )

        # Verify CSV export includes new variant & discount/GST columns
        csv_text = self.client.get("/api/reports/export-csv", headers=self.headers).text
        self.assertIn("Variants", csv_text)
        self.assertIn("Page Range", csv_text)
        self.assertIn("Payment Method", csv_text)

    def test_bugfix_regressions(self):
        phone = "919820000111"

        # Regression: malformed page_range returns clean 400 (never HTTP 500)
        r_j = self.client.post(
            "/api/bridge/document",
            data={"phone": phone, "name": "Reg", "caption": "1 copy B&W and 1 copy colour, single side, A4"},
            files={"file": ("reg.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        jid = r_j.json()["job"]["id"]
        item1_id = r_j.json()["job"]["items"][0]["id"]
        r_bad_pr = self.client.put(
            f"/api/jobs/{jid}/items",
            json={"items": [{"label": "Bad", "copies": 1, "color_mode": "bw", "duplex_mode": "single", "paper_size": "A4", "page_range": "abc-xyz"}]},
            headers=self.headers,
        )
        self.assertEqual(r_bad_pr.status_code, 400)

        # Regression: dynamic auto-routing updates pending jobs immediately
        self.client.post("/api/printers/routing", json={"default_color_printer": "Virtual Dynamic Color"}, headers=self.headers)
        refreshed = self.client.get(f"/api/jobs/{jid}", headers=self.headers).json()["job"]
        color_it = next(i for i in refreshed["items"] if i["color_mode"] == "color")
        self.assertEqual(color_it["printer_name"], "Virtual Dynamic Color")
        self.client.post("/api/printers/routing", json={"default_bw_printer": "", "default_color_printer": "", "default_a3_printer": ""}, headers=self.headers)

        # Regression: PATCH on multi-variant job rejects print fields cleanly (400)
        r_patch_multi = self.client.patch(f"/api/jobs/{jid}", json={"copies": 10}, headers=self.headers)
        self.assertEqual(r_patch_multi.status_code, 400)

        # Regression: retry_single_job_item on Cancelled job MUST stay Cancelled (Rule 7!)
        self.client.post(f"/api/jobs/{jid}/cancel", headers=self.headers)
        r_revive = self.client.post(f"/api/jobs/{jid}/items/{item1_id}/retry", headers=self.headers)
        self.assertEqual(r_revive.status_code, 400)
        self.assertEqual(self.client.get(f"/api/jobs/{jid}", headers=self.headers).json()["job"]["status"], "Cancelled")

        # Regression: PATCH with payment_status + copies on Cancelled job MUST be rejected
        r_mut = self.client.patch(f"/api/jobs/{jid}", json={"payment_status": "paid", "copies": 999}, headers=self.headers)
        self.assertEqual(r_mut.status_code, 400)
        self.assertNotEqual(self.client.get(f"/api/jobs/{jid}", headers=self.headers).json()["job"]["copies"], 999)

        # Regression: Partial failure + Emergency Stop retry MUST NOT mutate status + edit preserves Completed item
        self.client.post("/api/printers/simulate-fail", json={"fail_next": True}, headers=self.headers)
        r_p = self.client.post(
            "/api/bridge/document",
            data={"phone": phone, "name": "Reg", "caption": "1 copy B&W and 1 copy colour, single side, A4"},
            files={"file": ("part.pdf", self.pdf_4p, "application/pdf")},
            headers=self.bridge_headers,
        )
        p_id = r_p.json()["job"]["id"]
        self.client.post(f"/api/jobs/{p_id}/admin-print", headers=self.headers)
        done_p = self._wait_for_status(p_id, {"Partially Completed", "Completed", "Failed"})
        self.assertEqual(done_p["status"], "Partially Completed")

        self.client.post("/api/queue/emergency-stop", json={"active": True, "reason": "reg"}, headers=self.headers)
        r_es = self.client.post(f"/api/jobs/{p_id}/retry", headers=self.headers)
        self.assertEqual(r_es.status_code, 400)
        self.assertEqual(self.client.get(f"/api/jobs/{p_id}", headers=self.headers).json()["job"]["status"], "Partially Completed")
        self.client.post("/api/queue/emergency-stop", json={"active": False}, headers=self.headers)
        self.client.post("/api/queue/pause", json={"paused": False}, headers=self.headers)

        # Regression: invalid settings rejected
        self.assertEqual(self.client.put("/api/settings", json={"updates": {"whatsapp_mode": "invalid"}}, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.put("/api/settings", json={"updates": {"retention_hours": -5}}, headers=self.headers).status_code, 400)

        # Wait briefly for any queued print to finish before tearDown
        self._wait_for_status(p_id, {"Completed", "Partially Completed", "Failed"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
