import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from director_contract import digest
from scene_prompt_lint import check, require_pass, ScenePromptError


class ScenePromptLintTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.frame = self.base / "reviewed.png"
        self.frame.write_bytes(b"frame fixture")
        self.plan = {"shot_id": "S03", "scene_prompt": {
            "frames": [{"file": self.frame.name, "label": "S03 F000", "sha256": digest(self.frame)}],
            "camera": "fixed",
            "outside_frame": [{"label": "水体", "terms": ["水侧", "河面", "river"]}],
            "required_visual": [{"label": "路通往门槛", "phrases": ["石板路一直铺到石屋门槛"],
                                 "geometry_relation": "路与门槛平接"}],
        }}
        self.scenery = {"fixed_camera": {"status": "pass", "frames_checked": 264},
                        "relations": [{"label": "路与门槛平接", "status": "pass"}]}
        self.prompt = "摄影：固定机位。\n石板路一直铺到石屋门槛。\n动作路径：右掌向左移动。"

    def lint(self, prompt=None, **kwargs):
        return check(self.plan, self.base, prompt or self.prompt, scenery=self.scenery, **kwargs)

    def test_old_water_and_parallax_are_reported_on_exact_line(self):
        result = self.lint(self.prompt + "\n摄影：水侧正侧双人中景，背景门窗视差。")
        self.assertEqual({(row["line"], row["term"]) for row in result["issues"]}, {(4, "水侧"), (4, "视差")})
        with self.assertRaises(ScenePromptError):
            require_pass(result)

    def test_canvas_text_and_relations_are_checked(self):
        actual = "摄影：固定机位。\n空间：石屋前露出河面。"
        node = {"node": {"id": "v-draft", "data": {"params": {"prompt": actual}}}}
        result = self.lint(snapshot=node)
        self.assertEqual(result["stage"], "canvas_readback")
        self.assertEqual({row["code"] for row in result["issues"]},
                         {"prompt_mismatch", "outside_frame", "missing_visual"})

    def test_audio_is_scoped_and_stale_frame_fails(self):
        text = self.prompt + "\n【声音约定】\n对白：他说「河面」。\n【表演卡】\n声音｜远处河面传来声响。"
        self.assertEqual(self.lint(text)["status"], "pass")
        self.frame.write_bytes(b"new frame")
        self.assertEqual(self.lint(text)["issues"][0]["code"], "frame_changed")

    def test_selected_previous_return_is_required_for_continuation(self):
        self.plan["opening_continuity"] = {"source": "previous_certified_clip"}
        self.plan["director_contract"] = {"shot_join": "join.json"}
        approved = {"previous": {"approved_return": {"last_frame_sha256": "different"}}}
        (self.base / "join.json").write_text(json.dumps(approved), encoding="utf-8")
        self.assertEqual(self.lint()["issues"][0]["code"], "wrong_join_frame")
