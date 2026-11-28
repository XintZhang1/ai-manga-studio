"""Exercise continuity checks against acted beats, compiled notes and scene boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frame_continuity import FrameContinuityError, check_frame_continuity, render_notes


class FrameContinuityTest(unittest.TestCase):
    beats = [["她站在窗边，右手托着外套。"], ["她向左侧走，衣袖沿门板滑过挂钩。"], ["衣摆停在门框左侧。"]]
    prose = "\n".join(beat[0] for beat in beats)
    heading = "【分时表演】"

    def test_timed_prose_needs_no_section(self):
        result = check_frame_continuity({"new_scene": False}, self.prose, self.beats)
        self.assertEqual(result["mode"], "continuation")
        self.assertEqual(result["evidence"]["closing"], self.beats[-1][0][:-1])

    def test_static_shot_or_cutaway(self):
        notes = {"opening": "霜纹落在窗格下端。", "through": "窗影一直留在同一条木缝。", "closing": "水珠停在玻璃右侧。"}
        plan = {"new_scene": True, "frame_continuity": notes}
        text = render_notes(plan, self.heading + "\n" + self.prose, self.heading)
        self.assertEqual(text.count("【帧间连续性】"), 1)
        self.assertEqual(check_frame_continuity(plan, text, self.beats)["evidence"], notes)
        self.assertEqual(render_notes(plan, text, self.heading), text)
        cues = [{"cues": [{"text": s}]} for s in notes.values()]
        plan = {"fps": 24, "director_contract": {"white_model": {"prompt_mode": "previs_led", "performance_windows": cues}}}
        result = check_frame_continuity(plan, "\n".join(notes.values()), [[], [], []])
        self.assertIn("窗影", result["evidence"]["through"])

    def test_generic_copy_and_misplaced_declaration_fail(self):
        beats = [["镜头保持动作连续。"], ["人物保持一致。"], ["前后帧保持一致。"]]
        with self.assertRaises(FrameContinuityError):
            check_frame_continuity({"new_scene": True}, "\n".join(b[0] for b in beats), beats)
        with self.assertRaises(FrameContinuityError):
            check_frame_continuity({"workflow": "film"}, "\n".join(b[0] for b in beats), beats)
        plan = {"frame_continuity": dict(zip(("closing", "through", "opening"), (b[0] for b in self.beats)))}
        with self.assertRaises(FrameContinuityError):
            check_frame_continuity(plan, self.prose, self.beats)

    def test_scene_reset_and_actual_reference_claim(self):
        with self.assertRaises(FrameContinuityError):
            check_frame_continuity({"new_scene": True}, "开头承接上一镜实拍尾帧。" + self.prose, self.beats)
        with self.assertRaises(FrameContinuityError):
            check_frame_continuity({"new_scene": False}, "上一镜实际末帧已经上传。" + self.prose, self.beats)
        pending = {"new_scene": False, "opening_continuity": {"source": "ENDPOINT"},
                   "references": [{"id": "ENDPOINT", "bound": False}]}
        with self.assertRaises(FrameContinuityError):
            check_frame_continuity(pending, "上一镜实际末帧已经上传 {{Node i-portrait}}。" + self.prose, self.beats)
        registered = {"new_scene": False, "references": [{"id": "ENDPOINT", "node": "i-tail"}]}
        check_frame_continuity(registered, "上一镜实际末帧已经上传。" + self.prose, self.beats)
        conditional = "待上一镜实际末帧已核验时再绑定。"
        check_frame_continuity({"new_scene": False}, conditional + self.prose, self.beats)


if __name__ == "__main__":
    unittest.main()
