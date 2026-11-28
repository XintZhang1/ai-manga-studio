"""Test the actual clip, native compliance, canvas slot and revised opening."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import previous_shot_reference as previous
import seedance_compliance
import shot_join


class ContinuityWorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source, self.clip = self.root / "chosen.mp4", self.root / "trim.mp4"
        self.movie(self.source, range(12))
        self.movie(self.clip, range(6, 12))
        self.source_node = self.node("v-source")
        self.clip_node = self.node("v-trim")
        self.proof = previous.audit_clip(self.source, self.clip, self.source_node, self.clip_node, "mcp")
        self.save("project.json", {"libtv_project_id": "canvas"})
        self.save("trim.json", self.proof)
        self.save("join.json", {"previous": {"approved_return": {
            "video": self.source.name, "sha256": self.proof["source"]["sha256"],
        }}})
        self.plan = {
            "shot_id": "B", "model": "star-video2.5", "new_scene": False,
            "director_contract": {"shot_join": "join.json"},
            "opening_continuity": {"source": "previous_certified_clip", "reference": "PREV"},
            "seedance_compliance": "native.json",
            "references": [{
                "id": "PREV", "kind": "video", "role": "continuity", "node": "v-trim",
                "path": self.clip.name, "sha256": self.proof["clip"]["sha256"],
                "provenance": {"kind": "previous_shot_video", "source_node": "v-source",
                               "clip_receipt": "trim.json", "uploaded_url": self.proof["clip"]["url"]},
            }],
        }
        self.live = {"projectId": "canvas", "node": {"data": {"params": {"videoList": [
            {"nodeId": "v-trim", "url": self.proof["clip"]["url"]},
        ]}}}}

    def save(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding="utf-8")

    @staticmethod
    def node(key):
        return {"projectId": "canvas", "nodeId": key, "node": {
            "id": key, "data": {"type": "video", "url": [f"https://example.test/{key}.mp4"]},
        }}

    @staticmethod
    def movie(file, numbers):
        writer = cv2.VideoWriter(str(file), cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 36))
        if not writer.isOpened():
            raise RuntimeError("Could not create the video regression fixture")
        try:
            for number in numbers:
                frame = np.full((36, 64, 3), 18 * number, dtype=np.uint8)
                writer.write(frame)
        finally:
            writer.release()

    def test_exact_trim_and_live_binding(self):
        result = previous.check(self.plan, self.root, self.live, require_continuation=True)
        self.assertEqual(result["previous_shot_range"]["first_frame"], 6)
        self.assertEqual(result["previous_shot_range"]["last_frame"], 11)
        self.assertTrue(result["same_scene_continuation"])
        stale = copy.deepcopy(self.live)
        stale["node"]["data"]["params"]["videoList"][0]["url"] = "https://example.test/stale.mp4"
        with self.assertRaises(previous.ReferenceVideoError):
            previous.check(self.plan, self.root, stale, require_continuation=True)

    def test_prepared_clip_still_needs_native_compliance(self):
        self.save("native.json", {"projectId": "canvas", "sources": {"v-trim": self.clip_node}})
        with self.assertRaises(seedance_compliance.ComplianceBlocked):
            seedance_compliance.require(self.plan, self.root, self.live)
        self.clip_node["node"]["data"].update(
            assetVideoCertifiedInPlace=True, assetVideoComplianceCheckedAtMs=100, assetVideoAssetId="asset",
        )
        self.save("native.json", {"projectId": "canvas", "sources": {"v-trim": self.clip_node}})
        self.assertEqual(seedance_compliance.require(self.plan, self.root, self.live)["status"], "passed")

    def test_non_tail_and_missing_previous_are_blocked(self):
        wrong = self.root / "middle.mp4"
        self.movie(wrong, range(2, 8))
        with self.assertRaises(previous.ReferenceVideoError):
            previous.audit_clip(self.source, wrong, self.source_node, self.clip_node, "iab")
        minimal = {"shot_id": "B", "model": "star-video2.5", "new_scene": False}
        with self.assertRaises(previous.ReferenceVideoError):
            previous.check(minimal, self.root, require_continuation=True)
        self.assertIsNone(previous.check({**minimal, "new_scene": True}, self.root, require_continuation=True))


class ReturnAlignmentTests(unittest.TestCase):
    def test_offscreen_anchor_and_actor_inside(self):
        config = {
            "source_sha256": "source", "source_frame": 20, "previs_sha256": "previs",
            "anchors": [
                {"id": "bank", "proxy_id": "G05", "uv": [.75, .85]},
                {"id": "bridge", "proxy_id": "G04", "offscreen": True},
            ],
            "inside": [{"subject": "A06", "volume": "P03", "expected": True}],
        }
        measured = {"anchors": {
            "bank": {"uv": [.75, .84], "point_in_frame": True, "offscreen": False},
            "bridge": {"uv": [1.13, .45], "point_in_frame": False, "offscreen": True},
        }, "inside": [True]}
        evidence = {"approved_return": {"sha256": "source", "frame_index": 20}, "next": {"sha256": "previs"}}
        self.assertEqual(shot_join.compare_alignment(config, measured, evidence, (1280, 720))["status"], "pass")
        wrong = copy.deepcopy(measured)
        wrong["anchors"]["bank"]["uv"] = [.5, .84]
        wrong["anchors"]["bridge"].update(offscreen=False, hidden=True)
        wrong["inside"] = [False]
        blocked = shot_join.compare_alignment(config, wrong, evidence, (1280, 720))
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(len(blocked["issues"]), 3)
        with self.assertRaises(shot_join.ReturnAlignmentError):
            shot_join.compare_alignment({**config, "previs_sha256": "stale"}, measured, evidence, (1280, 720))


if __name__ == "__main__":
    unittest.main()
