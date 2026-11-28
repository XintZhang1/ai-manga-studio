"""Exercise the production acting gate with short, complete or truncated white-model prompts."""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acting_budget import ActingContentError, check_acting_budget
from previs_direction import PrevisFormatError, window_line


class PrevisFormatTest(unittest.TestCase):
    def setUp(self):
        self.windows = [
            {"first": 0, "last": 11, "actors": {"A01": "她站在门旁，衣领留在右手。"}},
            {"first": 12, "last": 23, "actors": {"A01": "手沿门板移到钩下。衣领停在钩上。"}},
        ]
        self.plan = {"workflow": "film", "references": [{"id": "PRE", "node": "v-pre"}, {"id": "LOOK", "node": "i-look"}],
                     "director_contract": {"white_model": {"prompt_mode": "previs_led", "reference": "PRE",
                         "screen_bindings": {"A01_LUX": {"use": "cast", "target": "拉克丝"}},
                         "performance_windows": self.windows}}}
        self.preamble = ("【白模与摄影】\n摄影机沿白模在门内随她转肩。\n"
                         "【素材与占位】\n{{Video 1}}给机位。A01_LUX 圆柱由拉克丝出演，脸取{{Image 1}}。\n")
        self.acting = "【分时表演】\n" + "\n".join(map(window_line, self.windows))

    def test_necessary_short_form_passes_without_boilerplate(self):
        result = check_acting_budget(self.plan, self.preamble + self.acting)
        self.assertEqual(len(result["by_beat"]), 2)
        self.assertEqual(result["frame_continuity"]["status"], "checked")

    def test_real_time_windows_cannot_replace_first_two_layers(self):
        for omitted in ("【白模与摄影】", "【素材与占位】"):
            with self.subTest(omitted=omitted), self.assertRaises(PrevisFormatError):
                check_acting_budget(self.plan, self.preamble.replace(omitted, "") + self.acting)
        with self.assertRaises(PrevisFormatError):
            check_acting_budget(self.plan, self.acting)
        with self.assertRaises(PrevisFormatError):
            check_acting_budget(self.plan, self.preamble.replace("A01_LUX", "别的占位") + self.acting)
        with self.assertRaises(PrevisFormatError):
            check_acting_budget(self.plan, self.preamble.replace("Video 1", "Image 2") + self.acting)
        with self.assertRaises(ActingContentError):
            check_acting_budget(self.plan, self.preamble + self.acting.replace("F012–023", "F012–022"))

    def test_expanded_format_and_unscoped_prompt(self):
        legacy = ("【实拍设置】\n门内近景。\n【接点和素材】\n{{Node v-pre}}决定白模机位。{{Node i-look}}给外观。\n"
                  "【编号与机位】\nA01_LUX 圆柱对应拉克丝。\n【镜尾接续】\n外套在门钩上。\n")
        check_acting_budget(self.plan, legacy + self.acting)
        check_acting_budget({"workflow": "film"}, self.acting)


if __name__ == "__main__":
    unittest.main()

