"""Tests for the pure-stdlib JSON-RPC 2.0 Revande NIS MCP Server."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(REPO_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from revande_nis import mcp_server  # noqa: E402


def _rpc(method: str, params: dict | None = None, req_id: int = 1) -> dict:
    resp = mcp_server._handle_request(
        {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    )
    assert resp is not None
    return resp


def _call_tool(name: str, arguments: dict | None = None, req_id: int = 10) -> dict:
    resp = _rpc("tools/call", {"name": name, "arguments": arguments or {}}, req_id=req_id)
    assert "result" in resp
    assert resp["result"]["isError"] is False, resp["result"]
    return json.loads(resp["result"]["content"][-1]["text"])


class TestRevandeNISMCP(unittest.TestCase):
    def test_mcp_initialize_ping_and_tools_list(self) -> None:
        init = _rpc("initialize", {"protocolVersion": "2024-11-05"}, req_id=1)
        self.assertEqual(init["result"]["serverInfo"]["name"], "revande-nis")
        self.assertIs(init["result"]["capabilities"]["tools"]["listChanged"], False)
        self.assertIn("resources", init["result"]["capabilities"])
        self.assertIn("prompts", init["result"]["capabilities"])

        ping = _rpc("ping", req_id=2)
        self.assertEqual(ping["result"], {})

        listed = _rpc("tools/list", req_id=3)
        names = {t["name"] for t in listed["result"]["tools"]}
        expected = {
            "nis_get_spec",
            "nis_score_listing",
            "nis_score_quick_quiz",
            "nis_explain_listing",
            "nis_simulate_fixes",
            "nis_stress_test_listing",
            "nis_score_portfolio",
            "nis_calibrate_weights",
            "nis_verify_spec",
        }
        self.assertTrue(expected.issubset(names))

    def test_mcp_get_spec_and_verify_spec(self) -> None:
        spec = _call_tool("nis_get_spec", {"include_breakpoints": True})
        self.assertTrue(spec["ok"])
        self.assertEqual(len(spec["pillars"]), 6)
        self.assertEqual(sum(len(p["subfactors"]) for p in spec["pillars"]), 24)
        self.assertEqual(len(spec["compound_traps"]), 4)
        self.assertIn("not Airbnb's internal ranking algorithm", spec["disclaimer"])

        ver = _call_tool("nis_verify_spec")
        self.assertTrue(ver["ok"])
        self.assertEqual(ver["invariants_passed"], 15)
        self.assertEqual(ver["spec_sha256"], spec["spec_sha256"])

    def test_mcp_score_explain_simulate_and_stress_test(self) -> None:
        scored = _call_tool("nis_score_listing", {"preset": "overpriced_conversion_stall"})
        self.assertTrue(scored["ok"])
        self.assertGreaterEqual(scored["nis"], 0.0)
        self.assertLessEqual(scored["nis"], 100.0)
        self.assertLessEqual(scored["nis_min"], scored["nis"])
        self.assertLessEqual(scored["nis"], scored["nis_max"])
        self.assertEqual(len(scored["pillar_shapley"]), 6)

        explained = _call_tool(
            "nis_explain_listing",
            {"inputs": {"adr_vs_comp_pct": 22.0, "overall_rating": 4.71}, "target_nis": 25.0},
        )
        self.assertTrue(explained["ok"])
        self.assertGreater(explained["uncertainty_width"], 0)
        self.assertGreater(len(explained["next_best_measurements"]), 0)

        sim = _call_tool(
            "nis_simulate_fixes",
            {
                "preset": "overpriced_conversion_stall",
                "fixes": ["adr_vs_comp_pct", "conversion_rate_vs_market_ratio"],
            },
        )
        self.assertTrue(sim["ok"])
        self.assertLess(sim["projected_nis"], sim["baseline_nis"])
        self.assertGreater(sim["joint_delta_nis"], 0)

        sim_override = _call_tool(
            "nis_simulate_fixes",
            {
                "inputs": {"adr_vs_comp_pct": 25.0, "cleaning_fee_share_pct": 26.0},
                "target_overrides": {"adr_vs_comp_pct": 5.0},
            },
        )
        self.assertTrue(sim_override["ok"])
        self.assertLess(sim_override["projected_nis"], sim_override["baseline_nis"])

        stress = _call_tool("nis_stress_test_listing", {"preset": "fully_booked_underpriced"})
        self.assertTrue(stress["ok"])
        self.assertEqual(len(stress["scenarios"]), 5)

    def test_mcp_quick_quiz_focus_mode_incremental(self) -> None:
        step1 = _call_tool("nis_score_quick_quiz", {"answers": {}})
        self.assertTrue(step1["ok"])
        self.assertFalse(step1["complete"])
        self.assertEqual(step1["next_question"]["step_key"], "pricing")
        self.assertIsNone(step1["evaluation"])

        # Flagged pricing (>0) unlocks precision follow-up 1B before moving to conversion
        step1b = _call_tool("nis_score_quick_quiz", {"answers": {"pricing": 3}})
        self.assertFalse(step1b["complete"])
        self.assertEqual(step1b["next_question"]["step_key"], "pricing_followup")
        self.assertIsNotNone(step1b["evaluation"]["nis"])

        # Complete all 6 healthy answers -> finishes in 6 steps with no follow-ups
        done = _call_tool(
            "nis_score_quick_quiz",
            {
                "answers": {
                    "pricing": 0,
                    "conversion": 0,
                    "calendar": 0,
                    "listing": 0,
                    "trust": 0,
                    "revenue": 0,
                }
            },
        )
        self.assertTrue(done["complete"])
        self.assertIsNone(done["next_question"])
        self.assertLess(done["evaluation"]["nis"], 15.0)

    def test_mcp_portfolio_and_calibrate(self) -> None:
        csv_text = (
            "listing_id,listing_name,adr_vs_comp_pct,overall_rating,min_stay_nights\n"
            "A1,Beach House,26,4.65,4\n"
            "B2,City Loft,0,4.95,1\n"
        )
        port = _call_tool("nis_score_portfolio", {"csv_text": csv_text, "include_markdown": True})
        self.assertTrue(port["ok"])
        self.assertEqual(port["summary"]["listing_count"], 2)
        self.assertEqual(port["listings"][0]["listing_id"], "A1")
        self.assertIn("Beach House", port["markdown_report"])

        records = [
            {"adr_vs_comp_pct": 25.0, "overall_rating": 4.6, "min_stay_nights": 4.0, "observed_negative_impact": 65.0},
            {"adr_vs_comp_pct": 0.0, "overall_rating": 4.95, "min_stay_nights": 1.0, "observed_negative_impact": 5.0},
            {"adr_vs_comp_pct": 15.0, "overall_rating": 4.8, "min_stay_nights": 3.0, "observed_negative_impact": 38.0},
            {"adr_vs_comp_pct": -20.0, "overall_rating": 4.92, "min_stay_nights": 2.0, "observed_negative_impact": 24.0},
            {"adr_vs_comp_pct": 30.0, "overall_rating": 4.5, "min_stay_nights": 5.0, "observed_negative_impact": 78.0},
            {"adr_vs_comp_pct": 5.0, "overall_rating": 4.9, "min_stay_nights": 2.0, "observed_negative_impact": 14.0},
        ]
        cal = _call_tool("nis_calibrate_weights", {"records": records, "bootstrap_samples": 10})
        self.assertTrue(cal["ok"])
        self.assertAlmostEqual(sum(cal["weights"].values()), 1.0, places=4)

    def test_mcp_resources_and_prompts(self) -> None:
        res_list = _rpc("resources/list")
        uris = {r["uri"] for r in res_list["result"]["resources"]}
        self.assertIn("revande-nis://spec/v1.1.0", uris)
        self.assertIn("revande-nis://methodology", uris)

        read_spec = _rpc("resources/read", {"uri": "revande-nis://spec/v1.1.0"})
        parsed = json.loads(read_spec["result"]["contents"][0]["text"])
        self.assertEqual(parsed["version"], "1.0.0")

        prompts = _rpc("prompts/list")
        pnames = {p["name"] for p in prompts["result"]["prompts"]}
        self.assertTrue({"audit_airbnb_listing", "triage_str_portfolio"}.issubset(pnames))

        got = _rpc("prompts/get", {"name": "audit_airbnb_listing", "arguments": {"market_profile": "urban_short_stay"}})
        self.assertIn("urban_short_stay", got["result"]["messages"][0]["content"]["text"])

    def test_mcp_stdio_subprocess_and_cold_rss(self) -> None:
        """Verify real stdio JSON-RPC round-trip and <=25 MiB stdlib cold RSS budget."""
        py_bin = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else sys.executable
        payload = (
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "nis_verify_spec", "arguments": {}}})
            + "\n"
        )
        proc = subprocess.run(
            [py_bin, "-B", "-m", "revande_nis.mcp_server"],
            input=payload,
            text=True,
            capture_output=True,
            cwd=str(REPO_ROOT),
            env={"PYTHONPATH": SRC_DIR, "PATH": "/usr/local/bin:/usr/bin:/bin"},
            timeout=15,
            check=True,
        )
        lines = [json.loads(ln) for ln in proc.stdout.strip().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "revande-nis")
        ver = json.loads(lines[1]["result"]["content"][-1]["text"])
        self.assertTrue(ver["ok"])
        self.assertEqual(ver["invariants_passed"], 15)

        rss_proc = subprocess.run(
            [
                py_bin,
                "-B",
                "-c",
                "import pathlib, revande_nis.mcp_server as m; "
                "lines=[l for l in pathlib.Path('/proc/self/status').read_text().splitlines() if l.startswith('VmRSS:')]; "
                "print(int(lines[0].split()[1]))",
            ],
            text=True,
            capture_output=True,
            cwd=str(REPO_ROOT),
            env={"PYTHONPATH": SRC_DIR, "PATH": "/usr/local/bin:/usr/bin:/bin"},
            timeout=15,
            check=True,
        )
        rss_mib = int(rss_proc.stdout.strip()) / 1024.0
        self.assertLessEqual(rss_mib, 25.0, f"Cold-start RSS exceeded 25 MiB stdlib budget: {rss_mib:.2f} MiB")


if __name__ == "__main__":
    unittest.main()
