"""Project-scoped lesson and original-footage review regressions."""
import json
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import physical_review as review
from director_contract import digest


class LessonAndReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        isolation = patch.dict(os.environ, {"CODEX_HOME": str(self.root / "user-data")})
        isolation.start()
        self.addCleanup(isolation.stop)
        self.project = self.make_project("episode")
        self.lesson = {"id":"river-edge", "cues":["石沿"], "when_events":["rise"],
                       "source":"河岸 F104 起身前", "failure":"人在水侧开始承重",
                       "principle":"先找到能承重的实际表面", "question":"原座的哪一侧有实地？",
                       "counterexample":"人物已站稳在平地上朗读。"}

    def make_project(self, name):
        project = self.root / name
        project.mkdir()
        (project / "project.json").write_text("{}", encoding="utf8")
        return project

    def test_lessons_apply_to_the_registered_scope_and_event(self):
        path = review.store_lesson(self.lesson, self.project, "project")
        review.store_lesson(self.lesson, self.project, "project")
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lessons").fetchone()[0], 1)
        original = review.lessons(self.project, ["石沿"], ["rise"])
        self.assertEqual(set(original), {"project/river-edge"})
        self.assertFalse(review.lessons(self.project, ["石沿"], ["handoff"]))
        other = self.make_project("other")
        self.assertFalse(review.lessons(other, ["石沿"], ["rise"]))
        revised = {**self.lesson, "question":"起身时哪只脚先有岸上的支撑？"}
        review.store_lesson(revised, self.project, "project")
        current = review.lessons(self.project, ["石沿"], ["rise"])
        self.assertNotEqual(current["project/river-edge"]["revision"], original["project/river-edge"]["revision"])
        review.store_lesson(self.lesson, self.project, "user")
        self.assertEqual(set(review.lessons(other, ["石沿"], ["rise"])), {"user/river-edge"})

    def test_learns_only_from_the_rejected_version(self):
        retained = "1"*64
        wrong = {"sha256":"2"*64, "status":"rejected", "physical_lessons":[self.lesson]}
        pending = {"sha256":retained,"status":"needs_review","physical_lessons":[self.lesson]}
        accepted = {**pending, "status":"accepted"}
        self.assertFalse(review.remember_return((wrong,pending,accepted), retained, self.project))
        self.assertFalse(review.lesson_db(self.project,"project").exists())
        rejected = {**pending,"user_verdict":"rejected_by_user"}
        saved = review.remember_return((wrong,rejected,rejected),retained,self.project)
        self.assertEqual(saved, {"river-edge":retained})
        self.assertIn("project/river-edge", review.lessons(self.project,["石沿"],["rise"]))

    def prepare_take(self):
        # The physical-geometry suite exercises Blender. This path exercises the director's
        # independent review of a numbered character shot with an unfamiliar action.
        prompt = "画左的人把帽檐扶正。"
        plan = {"workflow":"film","shot_id":"HAT","fps":12,"duration_seconds":1,
                "identity_map":{"A01":["face"]},"source_files":{"scene":"hat.blend","preview":"hat.mp4"},
                "segments":[{"action":prompt}]}
        path = self.project / "hat.mp4"
        writer = cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*"mp4v"),12,(96,64))
        self.assertTrue(writer.isOpened(), "Test requires an MP4 encoder")
        try:
            for f in range(12):
                pixels = np.zeros((64,96,3), np.uint8)
                cv2.rectangle(pixels,(8,18),(43,52),(115,100,90),-1)
                cv2.line(pixels,(8,15+f),(45,27-f),(50,170,233),3)
                writer.write(pixels)
        finally:
            writer.release()
        return plan,prompt,path

    def review_record(self, plan, prompt, preview):
        sheet = self.project / "hat-frames.png"
        self.write_sheet(preview,sheet,0,11)
        return {"preview_sha256":digest(preview), "prompt_sha256":review.prompt_digest(prompt),
                "first":0,"last":11,"sheet":{"path":sheet.name,"sha256":digest(sheet)},
                "primary_question":"帽檐移动时有没有从额头中间穿出去？",
                "support_and_path":"帽子底边一直停留在演员头部的上沿。",
                "motion_and_intersections":"动作从歪斜的帽子起，手将帽檐托正后放开。",
                "camera_and_occlusion":"脸和帽檐都在镜内，头顶留有空隙。",
                "lesson_answers":{}, "verdict":"clear"}

    def write_sheet(self, video, target, first, last):
        sheet = review.sheet_from_video(video, first, last)
        ok,png = cv2.imencode(".png",sheet)
        self.assertTrue(ok)
        target.write_bytes(png.tobytes())

    def test_unfamiliar_formal_performance_needs_its_own_observation(self):
        plan,prompt,preview = self.prepare_take()
        result = review.inspect(plan,self.project,prompt)
        self.assertFalse(result["triggers"])
        self.assertTrue(result["motion_review"]["staged_performance"])
        self.assertEqual(result["status"],"blocked")
        record = self.review_record(plan,prompt,preview)
        plan["physical_motion_review"] = {**record,"primary_question":""}
        self.assertEqual(review.inspect(plan,self.project,prompt)["status"],"blocked")
        plan["physical_motion_review"] = record
        self.assertEqual(review.inspect(plan,self.project,prompt)["status"],"pass")

    def test_changed_preview_prompt_or_wrong_interval_blocks(self):
        plan,prompt,preview = self.prepare_take()
        record = self.review_record(plan,prompt,preview)
        for key in ("preview_sha256","prompt_sha256"):
            with self.subTest(key=key):
                plan["physical_motion_review"] = {**record,key:"a"*64}
                result = review.inspect(plan,self.project,prompt)
                self.assertEqual(result["status"],"blocked")
                self.assertIn("已变"," ".join(result["issues"]))
        different = self.project / "later.png"
        self.write_sheet(preview,different,1,11)
        record["sheet"] = {"path":different.name,"sha256":digest(different)}
        plan["physical_motion_review"] = record
        result = review.inspect(plan,self.project,prompt)
        self.assertEqual(result["status"],"blocked")
        self.assertIn("实际时间段不符"," ".join(result["issues"]))

    def test_answer_matches_current_lesson_revision(self):
        plan,prompt,preview = self.prepare_take()
        review.store_lesson({**self.lesson,"id":"hat","cues":["帽檐"],"when_events":[]},self.project,"project")
        record = self.review_record(plan,prompt,preview)
        plan["physical_motion_review"] = record
        result = review.inspect(plan,self.project,prompt)
        self.assertEqual(result["status"],"blocked")
        current = result["motion_review"]["matched_lessons"]["project/hat"]["revision"]
        record["lesson_answers"]["project/hat"] = {"revision":current,"observation":"末帧帽檐仍停在头部上方。"}
        self.assertEqual(review.inspect(plan,self.project,prompt)["status"],"pass")
        record["lesson_answers"]["project/hat"]["revision"] = "0"*64
        self.assertEqual(review.inspect(plan,self.project,prompt)["status"],"blocked")


if __name__ == "__main__":
    unittest.main()
