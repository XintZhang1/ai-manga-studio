"""Physical blocking regressions. Set AI_MANGA_BLENDER to exercise the rendered fixtures."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from physical_blocking import inspect_physical_blocking
from proxy_space import blender_executable, ProxySpaceError


def file_ref(path):
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def build_fixture(root, variant):
    import bpy
    from mathutils import Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = "Platform" if variant == "flat-step" else "Riverbank"
    scene.frame_start, scene.frame_end = 1, 25
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y = 256, 192
    scene.render.resolution_percentage = 100
    scene.display.shading.color_type = "OBJECT"

    def box(identifier, location, size, color, owner=None):
        bpy.ops.mesh.primitive_cube_add(size=1, location=location)
        obj = bpy.context.object
        obj.name = identifier
        obj["proxy_id"] = identifier
        if owner:
            obj["owner"] = owner
        obj.dimensions = size
        obj.color = (*color, 1)
        return obj

    box("Seat", (0, 0, .23), (2, .34, .46), (.6, .6, .6))
    if variant == "flat-step":
        box("Platform", (0, 1.8, -.05), (4, 3.35, .1), (.4, .4, .4))
    else:
        box("River", (0, 1.8, -.7), (4, 3.35, .1), (.1, .35, .53))
    box("Paving", (0, -1.8, -.1), (4, 3.35, .2), (.5, .42, .3))
    body = box("A03.B", (0, 0, .96), (.40, .3, 1), (.85, .65, .1))
    soles = [box("A03." + side + ".sole", (0, 0, 0), (.16, .24, .08),
             (.9, .83, .7), "A03.B") for side in ("L", "R")]
    landing_y = .68 if variant == "over-river" else -.68
    start_z = .04 if variant == "flat-step" else -.20
    for frame, body_y, body_z, foot_y, foot_z in [
        (1, 0, .96, .68, start_z),
        (6, 0, .96, .68, .66),
        (12, 0, .96, landing_y, .66),
        (17, 0, .96, landing_y, .04),
        (25, landing_y, 1.4, landing_y, .04)
    ]:
        body.location = (0, body_y, body_z)
        body.keyframe_insert(data_path="location", frame=frame)
        for foot, x in zip(soles, (-.28, .28)):
            foot.location = (x, foot_y, foot_z)
            foot.keyframe_insert(data_path="location", frame=frame)
    bpy.ops.object.camera_add(location=(4.2, 2.2, 4.7))
    camera = bpy.context.object
    camera.rotation_euler = (Vector((0, 0, .53)) - camera.location).to_track_quat("-Z","Y").to_euler()
    camera.data.type, camera.data.ortho_scale = "ORTHO", 3.6
    scene.camera = camera
    scene.frame_set(1)
    blend = root / "test.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    for frame in (0, 6, 16, 24):
        scene.frame_set(1 + frame)
        scene.render.filepath = str(root / f"f{frame}.png")
        bpy.ops.render.render(write_still=True)


class ApplicabilityTest(unittest.TestCase):
    def test_level_ground_dialogue(self):
        shot = {"shot_id": "D", "action": "两人一直站在平地上谈话。", "lines":[{"cn":"我昨天走下台阶才看见他。"}]}
        with tempfile.TemporaryDirectory() as root:
            result = inspect_physical_blocking(shot, root, prompt="两人站在原处。对白：“下车以后呢？”")
        self.assertEqual(result["status"], "not_applicable", result)

    def test_original_unsupported_rise(self):
        # The old riverbank shot identified the destination slab only in prose.
        shot = {"shot_id": "H1-old", "action": "从石沿站起来，原座旁的石板路承重。"}
        with tempfile.TemporaryDirectory() as root:
            result = inspect_physical_blocking(shot, root)
        self.assertIn("rise", result["triggers"])
        self.assertEqual(result["status"], "blocked")

    def test_other_transition_in_the_submitted_prompt(self):
        with tempfile.TemporaryDirectory() as root:
            for kind, action in (("vehicle_transfer", "他走下马车。"), ("handoff", "把陶杯递给她。")):
                with self.subTest(kind=kind):
                    result = inspect_physical_blocking({"id":"M", "action":"两人相望。"}, root, prompt=action)
                    self.assertIn(kind, result["triggers"])
                    self.assertEqual(result["status"], "blocked")


class MeasuredBlockingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.blender = blender_executable()
        except ProxySpaceError as error:
            raise unittest.SkipTest(str(error)) from error
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        for variant in ("on-shore", "over-river", "flat-step"):
            root = Path(cls.temp.name) / variant
            root.mkdir()
            subprocess.run([cls.blender, "-b", "--factory-startup", "--disable-autoexec",
                            "--python-exit-code", "1", "-P", str(Path(__file__).resolve()),
                            "--", "fixture", str(root), variant],
                           check=True, capture_output=True, timeout=120)

    def shot(self, variant):
        root = Path(self.temp.name) / variant
        blend = file_ref(root / "test.blend")
        event = {"kind":"rise","actor":"A03.B","feet":["A03.L.sole","A03.R.sole"],
                 "from_surface":"Seat","initial_below":"River","to_surface":["Paving"],
                 "frames":[0,16,24],"visibility":["context","context","contact"],
                 "renders":[file_ref(root / f"f{i}.png") for i in (0, 16, 24)]}
        obs = {"shot":"H1","scene":"Riverbank","blend_sha256":blend["sha256"],"events":[event]}
        return root, blend, obs

    def check(self, root, blend, observations, action="她坐着转向岸内，双脚落地后起身。"):
        path = root / "observation.json"
        path.write_text(json.dumps(observations), encoding="utf-8")
        shot = {"shot_id": "H1", "action":action,
                "source_files":{"scene":blend["path"]},
                "physical_blocking":{"blend":blend,"observations":file_ref(path)}}
        return inspect_physical_blocking(shot, root, blender=self.blender)

    def test_lands_on_paving_before_rising(self):
        result = self.check(*self.shot("on-shore"))
        self.assertEqual(result["status"], "pass", result)

    def test_stands_above_water_with_matching_rendered_evidence(self):
        result = self.check(*self.shot("over-river"))
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn("承重"," ".join(result["issues"]))

    def test_images_from_another_take_blocked_even_when_labels_and_hashes_match(self):
        root, blend, obs = self.shot("on-shore")
        other = Path(self.temp.name) / "over-river" / "f24.png"
        ref = file_ref(other)
        ref["path"] = "../over-river/f24.png"
        obs["events"][0]["renders"][2] = ref
        result = self.check(root, blend, obs)
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn("重渲染"," ".join(result["issues"]))

    def test_labeled_step_down_has_no_height_change(self):
        root, blend, observations = self.shot("flat-step")
        observations["scene"] = "Platform"
        event = observations["events"][0]
        event.pop("initial_below")
        event.update(kind="level_change", from_surface="Platform", frames=[0, 6, 24],
                     renders=[file_ref(root / f"f{i}.png") for i in (0, 6, 24)])
        result = self.check(root, blend, observations, action="她走下台阶，站在街面。")
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn("高度变化", " ".join(result["issues"]))


if __name__ == "__main__":
    if "--" in sys.argv and sys.argv[sys.argv.index("--") + 1] == "fixture":
        root, variant = sys.argv[-2:]
        build_fixture(Path(root), variant)
    else:
        unittest.main()
