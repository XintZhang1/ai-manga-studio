"""Offline checks for the public JSON -> compiler -> official result workflow."""
import copy
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import sd25_compiler as compiler


class OfficialWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.example = SCRIPTS.parent / "assets/example"
        self.shot = compiler.read(self.example / "shot.json")
        # Both replacements are test doubles; no network and no inference in unit tests.
        self.enterContext(patch.object(compiler, "source", return_value=(
            Path("fixture-guide.md"), ["offline source line"] * 1361)))
        self.enterContext(patch.object(compiler, "official", return_value={
            "name": "sd25-pe", "version": "test", "sha256": "f" * 64, "path": "fixture/SKILL.md"}))

    def compile(self, shot=None):
        return compiler.compile_initial(self.shot if shot is None else shot, self.example)

    def test_action_scene_uses_people_and_scene_without_filling_silence(self):
        shot = self.compile()
        self.assertEqual(shot["main_tool"], "combine")
        self.assertEqual(shot["request"]["intent"], "reference")
        self.assertFalse(shot["request"]["run"])
        self.assertEqual(shot["request"]["params"]["duration"], 30)
        self.assertEqual(shot["dialogue"], ["它又走了。"])
        self.assertEqual(shot["prompt"].count("它又走了。"), 1)
        self.assertEqual(shot["request"]["referenceImageNodes"], [r["node"] for r in self.shot["references"]])
        self.assertNotIn("秒", shot["prompt"])

    def test_no_proxy_and_honest_owners(self):
        variants = []
        for key, val in (("use", "coarse_blockout"), ("detail", "greybox layout only"), ("owner", "absent")):
            shot = copy.deepcopy(self.shot)
            shot["references"][0][key] = val
            variants.append(shot)
        variants.append({**self.shot, "allow_blockout": True})
        for shot in variants:
            with self.subTest(ref=shot["references"][0], allow=shot["allow_blockout"]), self.assertRaises(ValueError):
                self.compile(shot)

    def test_official_text_and_updated_json_pass_through_verbatim(self):
        draft = self.compile()
        original = draft["prompt"].replace("第一声滴答", "清楚的一声滴答") + "\n"
        response = {"initial_sha256": draft["record_sha256"], "skill_sha256": "f" * 64,
                    "optimized_prompt": original, "adjusted_json": {"author": "test double"}}
        with patch.object(compiler, "compile_initial", side_effect=AssertionError("compiled twice")):
            final = compiler.finalize(draft, response)
        self.assertEqual(final["request"]["prompt"].encode(), original.encode())
        self.assertEqual(final["optimizer_result_sha256"], compiler.digest(response))
        self.assertFalse(final["request"]["run"])

    def test_reference_and_dialogue_are_each_bound_to_the_official_return(self):
        draft = self.compile()
        for missing in ("它又走了。", "{{Node i-demo-workshop}}"):
            result = {"initial_sha256": draft["record_sha256"], "skill_sha256": "f" * 64,
                      "optimized_prompt": draft["prompt"].replace(missing, "")}
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                compiler.finalize(draft, result)

    def test_versioned_output_preserves_original_bytes_and_allows_same_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "final.json"
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda _: compiler.write_version(target, b"final\n"), range(8)))
            with self.assertRaises(ValueError):
                compiler.write_version(target, b"other\n")
            self.assertEqual(target.read_bytes(), b"final\n")

    def test_official_check_preserves_dialogue_count_and_explicit_cast_assignment(self):
        draft = self.compile()
        speech = "学徒画内台词（轻声）：{它又走了。}"
        self.assertIn(speech, draft["prompt"])
        def adopt(prompt):
            return compiler.finalize(draft, {"initial_sha256": draft["record_sha256"],
                "skill_sha256": "f" * 64, "optimized_prompt": prompt})
        for extra in ("师傅低声回答：{放心吧。}", "学徒又说：{它又走了。}"):
            with self.assertRaises(ValueError):
                adopt(draft["prompt"] + extra)
        with self.assertRaises(ValueError):
            adopt(draft["prompt"].replace("用于学徒的面部身份", "用于师傅的面部身份"))
        looking = draft["prompt"].replace(speech, "学徒望向师傅，轻声说：{它又走了。}")
        self.assertEqual(adopt(looking)["request"]["prompt"], looking)

    def test_deliberate_split_requires_exact_source_span(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "scene.txt").write_bytes((self.example / "scene.txt").read_bytes())
            compiler.save(root / "project.json", {"dialogue_ledger": "ledger.json"})
            compiler.save(root / "ledger.json", [{"speaker": "学徒", "text": "它又走了。"}])
            shot = copy.deepcopy(self.shot)
            row = shot["beats"][-1]["dialogue"][0]
            row["text"] = "走了。"
            with self.assertRaises(ValueError):
                compiler.compile_initial(shot, root)
            row["source_span"] = {"row": 0, "start": 2, "end": 5}
            self.assertEqual(compiler.compile_initial(shot, root)["dialogue"], ["走了。"])


if __name__ == "__main__":
    unittest.main()
