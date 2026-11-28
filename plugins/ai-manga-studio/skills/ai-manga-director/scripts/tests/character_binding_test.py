import json
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from character_binding import CharacterBindingError, audit


def reference(rid, node):
    return {"id": rid, "kind": "image", "role": "identity", "node": node,
            "sha256": "d" * 64, "provenance": {"kind": "approved_character_image"}}


class BindingTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = {"shot_id": "SC1", "version": "v02", "platform": "LibTV",
                     "identity_map": {"A03": ["A03_FACE", "A03_BODY"], "A06": ["A06_FACE"]},
                     "references": [reference("A03_FACE", "i-luxface"), reference("A03_BODY", "i-luxbody"),
                                    reference("A06_FACE", "i-manface")]}
        (self.root / "approved.json").write_text(json.dumps(self.plan), "utf8")
        project = {"platform": "LibTV", "preproduction_runs": {"SC1_v02": {"plan": "approved.json"}}}
        (self.root / "project.json").write_text(json.dumps(project), "utf8")

    def test_approved_cast_is_required_even_if_removed_from_new_manuscript(self):
        empty = {**self.plan, "version": "v03", "identity_map": {}, "references": []}
        with self.assertRaises(CharacterBindingError) as caught:
            audit(empty, self.root)
        self.assertEqual(caught.exception.report["required_cast"], ["A03", "A06"])

    def test_missing_body_and_wrong_node_are_rejected(self):
        wrong = deepcopy(self.plan)
        wrong["identity_map"]["A03"].remove("A03_BODY")
        wrong["references"][2]["node"] = wrong["references"][0]["node"]
        proof = audit(wrong, self.root, enforce=False)
        self.assertEqual(proof["status"], "blocked")
        self.assertTrue(any("A03_BODY" in s for s in proof["issues"]))
        self.assertTrue(any("共用了人物图" in s for s in proof["issues"]))

    def test_actual_image_slots_are_checked(self):
        slots = [{"nodeId": r["node"], "url": f"https://example.test/{r['node']}.png"} for r in self.plan["references"]]
        snapshot = {"node": {"data": {"params": {"imageList": slots[:2]}}}}
        with self.assertRaises(CharacterBindingError):
            audit(self.plan, self.root, snapshot)
        snapshot["node"]["data"]["params"]["imageList"] = slots
        proof = audit(self.plan, self.root, snapshot)
        self.assertEqual(proof["status"], "passed")
        self.assertTrue(proof["actual_slots_checked"])


if __name__ == "__main__":
    unittest.main()
