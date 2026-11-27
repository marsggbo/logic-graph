#!/usr/bin/env python3
"""Comprehensive end-to-end tests for LogicGraph CLI & HTML viewer."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "logic_graph.py"


def run_cli(*args: str, stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin:/usr/local/bin"}
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


class LogicGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_paper_full_lifecycle_projection_and_parity(self) -> None:
        gpath = self.dir / "paper.logicgraph.json"
        r = run_cli(
            "init",
            str(gpath),
            "--title",
            "TieredCache Systems Paper",
            "--archetype",
            "paper",
            "--mode",
            "full",
            "--audience",
            "Systems reviewers",
            "--goal",
            "Reduce tail latency in tiered NVMe/DRAM caches",
            "--language",
            "en",
            "--json",
        )
        self.assertEqual(r.returncode, 0, r.stderr)

        # Build paper graph with 2 ordered branches joining at a shared design node,
        # initially leaving a claim unsupported and a MUST constraint unbound.
        ops = [
            {"op": "add_frame", "id": "f_intro", "title": "Introduction", "kind": "section", "order": 1},
            {"op": "add_frame", "id": "f_design", "title": "System Design", "kind": "section", "order": 2},
            {"op": "add_frame", "id": "f_eval", "title": "Evaluation", "kind": "section", "order": 3},
            {"op": "add_node", "id": "n_prob", "caption": "DRAM vs NVMe Latency Gap", "body": "Cold page misses stall request tail latency under bursty workloads.", "kind": "problem", "frame": "f_intro", "status": "verified"},
            {"op": "add_node", "id": "n_b1", "caption": "Challenge 1: Admission Overhead", "body": "Naive read-ahead wastes limited DRAM cache capacity.", "kind": "claim", "frame": "f_intro", "status": "draft"},
            {"op": "add_node", "id": "n_b2", "caption": "Challenge 2: Burst Amplification", "body": "Batched queries amplify concurrent cold page misses.", "kind": "claim", "frame": "f_intro", "status": "draft"},
            {"op": "add_node", "id": "n_sol", "caption": "Adaptive Async Prefetcher", "body": "Predict hot blocks asynchronously and overlap NVMe reads with compute.", "kind": "solution", "frame": "f_design", "status": "verified"},
            {"op": "add_node", "id": "n_ev1", "caption": "YCSB Benchmark", "body": "Table 1 shows 1.8x throughput gain on YCSB-B.", "kind": "evidence", "frame": "f_eval", "status": "verified"},
            {"op": "add_node", "id": "n_risk", "caption": "Prefetch Queue Contention", "body": "Over-aggressive prefetching can saturate storage IOPS.", "kind": "counter", "frame": "f_design", "status": "verified"},
            {"op": "add_node", "id": "n_mit", "caption": "Cost-Aware Admission Gate", "body": "Utility-based admission bounds wasted I/O bandwidth.", "kind": "solution", "frame": "f_design", "status": "verified"},
            {"op": "add_edge", "id": "e1", "from": "n_prob", "to": "n_b1", "kind": "infer", "text_role": "flow", "order": 1, "label": "first challenge"},
            {"op": "add_edge", "id": "e2", "from": "n_prob", "to": "n_b2", "kind": "infer", "text_role": "flow", "order": 2, "label": "second challenge"},
            {"op": "add_edge", "id": "e3", "from": "n_b1", "to": "n_sol", "kind": "infer", "text_role": "flow"},
            {"op": "add_edge", "id": "e4", "from": "n_b2", "to": "n_sol", "kind": "infer", "text_role": "flow"},
            {"op": "add_edge", "id": "e5", "from": "n_sol", "to": "n_risk", "kind": "qualify", "text_role": "flow"},
            {"op": "add_edge", "id": "e6", "from": "n_risk", "to": "n_mit", "kind": "infer", "text_role": "flow", "label": "mitigated by"},
            {"op": "add_edge", "id": "e7", "from": "n_mit", "to": "n_ev1", "kind": "infer", "text_role": "flow", "label": "evaluated in"},
            {"op": "add_constraint", "id": "c_why", "text": "Motivate DRAM-vs-NVMe gap before listing challenges", "priority": "must", "owner": "user"},
            {"op": "add_constraint", "id": "c_no_hype", "text": "Avoid unmeasured bandwidth claims", "priority": "avoid", "owner": "user"},
        ]
        r = run_cli("edit", str(gpath), "--ops-file", "-", "--expect-revision", "1", "--request-id", "req-001", "--json", stdin_text=json.dumps(ops))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["revision"], 2)

        # Idempotent replay with same request_id should not bump revision
        r_dup = run_cli("edit", str(gpath), "--ops-file", "-", "--request-id", "req-001", "--json", stdin_text=json.dumps(ops))
        self.assertEqual(r_dup.returncode, 0, r_dup.stderr)
        dup_out = json.loads(r_dup.stdout)
        self.assertTrue(dup_out["idempotent_replay"])
        self.assertEqual(dup_out["revision"], 2)

        # Lint should catch unsupported claims (n_b1, n_b2) and uncovered MUST constraint (c_why)
        r_lint = run_cli("lint", str(gpath), "--strict", "--json")
        self.assertEqual(r_lint.returncode, 2)
        lint_data = json.loads(r_lint.stdout)
        codes = {i["code"] for i in lint_data["issues"]}
        self.assertIn("unsupported-claim", codes)
        self.assertIn("uncovered-constraint", codes)

        # Attach evidence references + inline evidence note + bind constraint
        fix_ops = [
            {"op": "add_edge", "id": "e_ref1", "from": "n_ev1", "to": "n_b2", "kind": "support", "text_role": "reference", "label": "miss-rate measurement"},
            {"op": "append_agent_note", "id": "n_b1", "slot": "evidence", "text": "Fixed read-ahead evicts 28% hot pages", "source": "Section 2.2"},
            {"op": "update_node", "id": "n_b1", "status": "verified"},
            {"op": "update_node", "id": "n_b2", "status": "verified"},
            {"op": "update_constraint", "id": "c_why", "satisfied_by": ["n_prob"]},
        ]
        r_fix = run_cli("edit", str(gpath), "--ops-file", "-", "--expect-revision", "2", "--json", stdin_text=json.dumps(fix_ops))
        self.assertEqual(r_fix.returncode, 0, r_fix.stderr)

        r_lint2 = run_cli("lint", str(gpath), "--strict", "--json")
        self.assertEqual(r_lint2.returncode, 0, r_lint2.stdout)
        lint2 = json.loads(r_lint2.stdout)
        self.assertEqual(lint2["summary"]["errors"], 0)
        self.assertEqual(lint2["summary"]["readiness_score"], 100)

        # Verify DFS + Kahn ordering in skeleton projection (n_prob -> n_b1 -> n_b2 -> n_sol -> n_risk -> n_mit -> n_ev1)
        r_skel = run_cli("project", str(gpath), "--format", "skeleton", "--comment-style", "tex")
        self.assertEqual(r_skel.returncode, 0, r_skel.stderr)
        skel = r_skel.stdout
        order_ids = ["n_prob", "n_b1", "n_b2", "n_sol", "n_risk", "n_mit", "n_ev1"]
        positions = [skel.index(f"% lg:node {nid}") for nid in order_ids]
        self.assertEqual(positions, sorted(positions), f"Unexpected order: {positions}")

        # Verify prose projection attaches parenthetical English reference cleanly
        r_prose = run_cli("project", str(gpath), "--format", "prose")
        self.assertEqual(r_prose.returncode, 0, r_prose.stderr)
        self.assertIn("(Table 1 shows 1.8x throughput gain on YCSB-B.)", r_prose.stdout)

        # Draft parity check: missing node + out of order + placeholder detected
        bad_draft = self.dir / "bad.tex"
        bad_draft.write_text("% lg:node n_b1\n% lg:node n_prob\nTODO fill data\n", encoding="utf-8")
        r_bad = run_cli("check-draft", str(gpath), str(bad_draft), "--strict", "--json")
        self.assertEqual(r_bad.returncode, 2)
        bad_rep = json.loads(r_bad.stdout)
        self.assertFalse(bad_rep["passed"])
        self.assertIn("n_sol", bad_rep["missing_nodes"])
        self.assertTrue(len(bad_rep["out_of_order"]) >= 1)
        self.assertIn("TODO", bad_rep["unresolved_markers"])

        # Good draft passes parity check
        good_draft = self.dir / "good.tex"
        good_draft.write_text("\n".join(f"% lg:node {nid}\nClean paragraph for {nid}." for nid in order_ids), encoding="utf-8")
        r_good = run_cli("check-draft", str(gpath), str(good_draft), "--strict", "--json")
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        self.assertTrue(json.loads(r_good.stdout)["passed"])

    def test_transitive_shortcut_vs_unordered_branch(self) -> None:
        gpath = self.dir / "branch.logicgraph.json"
        run_cli("init", str(gpath), "--title", "Branch Check", "--archetype", "custom")
        # A -> B -> C plus transitive shortcut A -> C should NOT trigger unordered-branch
        ops = [
            {"op": "add_node", "id": "a", "caption": "A", "kind": "context"},
            {"op": "add_node", "id": "b", "caption": "B", "kind": "context"},
            {"op": "add_node", "id": "c", "caption": "C", "kind": "conclusion"},
            {"op": "add_edge", "id": "e1", "from": "a", "to": "b", "text_role": "flow"},
            {"op": "add_edge", "id": "e2", "from": "b", "to": "c", "text_role": "flow"},
            {"op": "add_edge", "id": "e3", "from": "a", "to": "c", "text_role": "flow"},
        ]
        run_cli("edit", str(gpath), "--ops", json.dumps(ops))
        lint1 = json.loads(run_cli("lint", str(gpath), "--json").stdout)
        self.assertNotIn("unordered-branch", {i["code"] for i in lint1["issues"]})

        # Adding incomparable branch A -> D without explicit orders MUST trigger unordered-branch
        ops2 = [
            {"op": "add_node", "id": "d", "caption": "D", "kind": "context"},
            {"op": "add_edge", "id": "e4", "from": "a", "to": "d", "text_role": "flow"},
        ]
        run_cli("edit", str(gpath), "--ops", json.dumps(ops2))
        lint2 = json.loads(run_cli("lint", str(gpath), "--json").stdout)
        self.assertIn("unordered-branch", {i["code"] for i in lint2["issues"]})

    def test_protection_locks_atomicity_diff_and_undo(self) -> None:
        gpath = self.dir / "prot.logicgraph.json"
        run_cli("init", str(gpath), "--title", "Protected Doc", "--archetype", "report", "--mode", "light", "--seed")

        # Agent cannot write author_note
        r = run_cli("update-node", str(gpath), "--id", "n_tl", "--author-note", "hack", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stderr)["code"], "AUTHOR_NOTE_PROTECTED")

        # User sets author_note and locks n_tl
        r = run_cli("update-node", str(gpath), "--id", "n_tl", "--author-note", "Keep executive tone", "--locked", "true", "--actor", "user")
        self.assertEqual(r.returncode, 0, r.stderr)

        # Atomic rollback check: op 1 valid, op 2 violates lock on n_tl -> neither applied
        rev_before = json.loads(gpath.read_text(encoding="utf-8"))["revision"]
        bad_batch = [
            {"op": "add_node", "id": "n_temp", "caption": "Should Rollback", "kind": "context"},
            {"op": "update_node", "id": "n_tl", "caption": "Overwritten"},
        ]
        r = run_cli("edit", str(gpath), "--ops", json.dumps(bad_batch), "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stderr)["code"], "ITEM_LOCKED")
        cur_doc = json.loads(gpath.read_text(encoding="utf-8"))
        self.assertEqual(cur_doc["revision"], rev_before)
        self.assertNotIn("n_temp", {n["id"] for n in cur_doc["nodes"]})

        # User-locked constraint: agent may bind satisfied_by, cannot edit text
        run_cli("add-constraint", str(gpath), "--id", "c1", "--text", "Highlight ROI", "--priority", "must", "--owner", "user")
        r_bind = run_cli("bind-constraint", str(gpath), "--id", "c1", "--nodes", "n_tl")
        self.assertEqual(r_bind.returncode, 0, r_bind.stderr)
        r_mut = run_cli("edit", str(gpath), "--ops", json.dumps([{"op": "update_constraint", "id": "c1", "text": "Changed"}]), "--json")
        self.assertEqual(r_mut.returncode, 1)
        self.assertEqual(json.loads(r_mut.stderr)["code"], "CONSTRAINT_LOCKED")

        # Diff and Undo
        r_diff = run_cli("diff", str(gpath), "--from-rev", "1", "--json")
        self.assertEqual(r_diff.returncode, 0, r_diff.stderr)
        self.assertIn("c1", json.loads(r_diff.stdout)["constraints"]["added"])

        r_undo = run_cli("undo", str(gpath), "--steps", "1", "--json")
        self.assertEqual(r_undo.returncode, 0, r_undo.stderr)
        self.assertEqual(json.loads(r_undo.stdout)["restored_revision"], rev_before + 1)

        # Graph-level read_only blocks agent writes and undo
        run_cli("set-protection", str(gpath), "--read-only", "true", "--actor", "user")
        r_ro = run_cli("add-node", str(gpath), "--id", "n_new", "--caption", "Blocked", "--json")
        self.assertEqual(r_ro.returncode, 1)
        self.assertEqual(json.loads(r_ro.stderr)["code"], "GRAPH_READ_ONLY")

    def test_cycle_and_bidirectional_detection(self) -> None:
        gpath = self.dir / "cycle.logicgraph.json"
        run_cli("init", str(gpath), "--title", "Cycle Test", "--archetype", "custom")
        ops = [
            {"op": "add_node", "id": "x", "caption": "X", "kind": "context"},
            {"op": "add_node", "id": "y", "caption": "Y", "kind": "context"},
            {"op": "add_node", "id": "z", "caption": "Z", "kind": "evidence"},
            {"op": "add_edge", "id": "e1", "from": "x", "to": "y", "text_role": "flow"},
            {"op": "add_edge", "id": "e2", "from": "y", "to": "x", "text_role": "flow"},
            {"op": "add_edge", "id": "e3", "from": "z", "to": "x", "text_role": "reference", "direction": "both"},
        ]
        run_cli("edit", str(gpath), "--ops", json.dumps(ops))
        lint = json.loads(run_cli("lint", str(gpath), "--json").stdout)
        codes = {i["code"] for i in lint["issues"]}
        self.assertIn("cycle", codes)
        self.assertIn("bidirectional-reference", codes)

    def test_report_chinese_mermaid_and_offline_html_viewer(self) -> None:
        gpath = self.dir / "weekly.logicgraph.json"
        run_cli("init", str(gpath), "--title", "本周研发周报", "--archetype", "report", "--mode", "light", "--language", "zh", "--seed")
        # Include </script> payload to test XSS / script-break escaping in HTML viewer
        run_cli(
            "update-node",
            str(gpath),
            "--id",
            "n_tl",
            "--caption",
            "服务吞吐提升 1.8x",
            "--body",
            "本周完成异步缓存预取上线，吞吐提升显著</script><script>alert(1)</script>",
            "--status",
            "verified",
        )
        run_cli(
            "update-node",
            str(gpath),
            "--id",
            "n_metric",
            "--caption",
            "压测指标",
            "--body",
            "P99 延迟下降 42%，PR #184",
            "--status",
            "verified",
        )

        # Prose uses CJK wide brackets （...）
        r_prose = run_cli("project", str(gpath), "--format", "prose")
        self.assertEqual(r_prose.returncode, 0, r_prose.stderr)
        self.assertIn("（P99 延迟下降 42%，PR #184）", r_prose.stdout)

        # Mermaid output
        r_mmd = run_cli("render", str(gpath), "--format", "mermaid")
        self.assertEqual(r_mmd.returncode, 0, r_mmd.stderr)
        self.assertIn("flowchart TD", r_mmd.stdout)
        self.assertIn("-.->", r_mmd.stdout)

        # Standalone offline HTML viewer
        html_out = self.dir / "weekly.html"
        r_html = run_cli("render", str(gpath), "--format", "html", "-o", str(html_out))
        self.assertEqual(r_html.returncode, 0, r_html.stderr)
        html_text = html_out.read_text(encoding="utf-8")
        self.assertIn("<!DOCTYPE html>", html_text)
        self.assertNotIn("https://", html_text)
        self.assertNotIn("<script src=", html_text)
        self.assertNotIn("<link ", html_text)
        self.assertNotIn("</script><script>alert(1)</script>", html_text)
        self.assertIn("<\\/script>", html_text)


if __name__ == "__main__":
    unittest.main()
