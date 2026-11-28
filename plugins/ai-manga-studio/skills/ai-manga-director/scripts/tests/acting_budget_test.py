"""Regression checks for necessary acting, provider limits and separate canvas/draft gates."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acting_budget import ActingContentError, ActingLengthError, check_acting_budget, units
from frame_continuity import FrameContinuityError
from prompt_detail import measure
from shot_preflight import draft_budget, model_budget
from canvas_drama import motion_score


class ActingBudgetTest(unittest.TestCase):
    plan = {"workflow": "film"}
    short = ("镜头内分时表演\nF000–F023 她站在门边，右手托着外套。\n"
             "F024–F047 她把衣领沿门板向钩尖送去。\nF048–F071 衣领停在钩上，她松开手。")

    def test_short_long_and_field_capacity(self):
        short = self.short
        result = check_acting_budget(self.plan, short, limit=20000)
        self.assertEqual(result["frame_continuity"]["status"], "checked")
        # Large source-role metadata must not create a minimum or upper bound on actor prose.
        long = "景物参照。\n" * 2700 + short
        self.assertGreater(len(long), 15000)
        self.assertLess(check_acting_budget(self.plan, long, limit=len(long))["acting_share"], .5)
        self.assertIsNone(check_acting_budget(self.plan, long)["provider_limit"])
        with self.assertRaises(ActingLengthError):
            check_acting_budget({**self.plan, "model": "magi-2"}, long)
        with self.assertRaises(ActingLengthError):
            check_acting_budget(self.plan, long + "。", limit=len(long))
        tagged = short + "✨🎥"
        for unit in ("utf16", "utf8_bytes"):
            capacity = units(tagged, unit)
            self.assertEqual(check_acting_budget(self.plan, tagged, limit=capacity, unit=unit)["provider_units"], capacity)
            with self.assertRaises(ActingLengthError):
                check_acting_budget(self.plan, tagged, limit=capacity - 1, unit=unit)
        self.assertIsNone(check_acting_budget({"workflow": "dance"}, short))

    def test_short_still_needs_timed_acting_and_continuity(self):
        with self.assertRaises(ActingContentError):
            check_acting_budget(self.plan, "她抬起头。")
        with self.assertRaises(FrameContinuityError):
            check_acting_budget(self.plan, "镜头内分时表演\nF000–F023 保持一致。")
        long_hold = "她的手掌一直托着门边的衣料，目光停在原来的位置等对方回应。"
        text = self.short + "\nF072–F095 " + long_hold + "\nF096–F119 " + long_hold
        self.assertGreater(check_acting_budget(self.plan, text)["repeated_acting_codepoints"], 0)

    def test_unknown_capacity_does_not_become_old_accepted_length(self):
        with tempfile.TemporaryDirectory() as path:
            base = Path(path)
            spec = {"model_contract": "model.json"}
            schema = {"model": "camera-test", "promptSchema": {}}
            contract = {"inputContract": schema, "source": "test provider contract", "unit": "codepoints",
                        "accepted_prompt": {"length": 20, "task": "prior", "model": "camera-test"}}
            for provider, editor, expected in [(None, None, None), (320, None, 320), (320, 120, 120)]:
                schema["promptSchema"]["maxLength"] = provider
                contract["editor_max_length"] = editor
                (base / "model.json").write_text(json.dumps(contract), "utf8")
                self.assertEqual(model_budget(spec, base, "A", "camera-test", None)[3], expected)
                self.assertEqual(draft_budget({"model": "camera-test", "preflight": spec}, base)["limit"], expected)

    def test_staged_scene_needs_no_comparable_word_density(self):
        plan = {**self.plan, "duration_seconds": 18, "identity_map": {"actor1": "人", "actor2": "人"},
                "director_contract": {"props": ["道具"]}, "segments": [
                    {"start": 0, "end": 18, "camera": "固定机位", "action": "挂衣", "performance": "微笑"}]}
        result = measure(plan, self.short, "seedance-2.0-fast", "mixed2video")
        self.assertEqual(result["acting_budget"]["actual_codepoints"], len(self.short))

    def test_motion_table_contains_only_timed_changes(self):
        shot = {"id": "A", "seconds": 20, "beats": [[480, "站在窗边观察"]],
                "motion_stages": [["手指接触", "转移目光", "收手"]]}
        score = motion_score(shot, 24)
        marked = [row for row in score.splitlines() if row.startswith("F")]
        self.assertEqual(len(marked), 6)
        self.assertTrue(marked[-1].startswith("F479"))


if __name__ == "__main__":
    unittest.main()

