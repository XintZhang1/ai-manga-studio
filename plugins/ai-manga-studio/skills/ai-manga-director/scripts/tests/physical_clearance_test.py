"""Check a real Blender doorway at its endpoints and at the in-between frames."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from director_contract import digest
from physical_blocking import inspect_physical_blocking
from proxy_space import blender_executable, ProxySpaceError


def ref(path):
    return {"path":path.name,"sha256":digest(path)}


def build(folder):
    import bpy
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage = 192,160,100
    scene.frame_start,scene.frame_end = 1,9
    def box(name, loc, scale):
        bpy.ops.mesh.primitive_cube_add(size=1,location=loc)
        ob = bpy.context.object
        ob["proxy_id"] = name
        ob.dimensions = scale
        return ob
    box("Jamb", (1,0,1.4),(.9,.8,2.8))
    box("OtherJamb", (-1,0,1.4),(.9,.8,2.8))
    for name,x in (("Clear",0),("Clipped",1),("Tangent",.35)):
        actor = box(name,(x,-2,.75),(.4,.4,1.5))
        for frame,y in ((1,-2),(5,0),(9,2)):
            actor.location.y=y
            actor.keyframe_insert("location",frame=frame)
    bpy.ops.object.camera_add(location=(4,-6,4))
    cam=bpy.context.object
    cam.rotation_euler=(Vector((0,0,1))-cam.location).to_track_quat("-Z","Y").to_euler()
    scene.camera=cam
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder/"door.blend"))
    for f in (0,4,8):
        scene.frame_set(f+1)
        scene.render.filepath=str(folder/f"f{f}.png")
        bpy.ops.render.render(write_still=True)


class TriggerTest(unittest.TestCase):
    def test_dialogue_and_narrow_doorway(self):
        with tempfile.TemporaryDirectory() as d:
            shot={"shot_id":"D","action":"两人在窄门旁坐着交谈。"}
            self.assertEqual(inspect_physical_blocking(shot,d)["status"],"not_applicable")
            result=inspect_physical_blocking(shot,d,prompt="她侧身挤过狭窄的门框。")
            self.assertIn("clearance",result["triggers"])
            self.assertEqual(result["status"],"blocked")


class MeshTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.blender=blender_executable()
        except ProxySpaceError as error:
            raise unittest.SkipTest(str(error)) from error
        cls.temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root=Path(cls.temp.name)
        subprocess.run([cls.blender,"-b","--factory-startup","--disable-autoexec","--python-exit-code","1",
                        "-P",str(Path(__file__).resolve()),"--",str(cls.root)],capture_output=True,check=True,timeout=90)

    def check(self,mover,allow=True,first=0):
        pair={"mover":mover,"obstacle":"Jamb","frames":[first,8],"allow_touch":allow}
        blend=ref(self.root/"door.blend")
        manifest={"scene":"Scene","shot":"D","blend_sha256":blend["sha256"],"clearance_pairs":[
            dict(pair,renders=[ref(self.root/f"f{first}.png"),ref(self.root/"f8.png")])]}
        path=self.root/"probes.json"
        path.write_text(json.dumps(manifest),encoding="utf-8")
        shot={"shot_id":"D","action":"她从走廊穿过窄门。","physical_blocking":{"blend":blend,"observations":ref(path)}}
        project={"clearance_pairs":{"D":[pair]}}
        return inspect_physical_blocking(shot,self.root,project=project,blender=self.blender)

    def test_clear_door(self):
        result=self.check("Clear")
        self.assertEqual(result["status"],"pass",result)
        self.assertEqual(result["observations"][0]["samples"],9)

    def test_crosses_solid_post_in_middle(self):
        result=self.check("Clipped")
        self.assertEqual(result["status"],"blocked",result)
        self.assertRegex(" ".join(result["issues"]),r"F[1-7] Clipped 与 Jamb")

    def test_allowed_tangent(self):
        self.assertEqual(self.check("Tangent")["status"],"pass")
        result=self.check("Tangent",False)
        self.assertEqual(result["status"],"blocked",result)
        self.assertIn("接触"," ".join(result["issues"]))

    def test_mesh_enclosed_by_post(self):
        # At F4 the mover sits inside the taller, wider post (their bases are flush).
        result=self.check("Clipped",first=4)
        self.assertEqual(result["status"],"blocked",result)
        self.assertIn("F4 Clipped 与 Jamb：几何顶点穿入实体内部"," ".join(result["issues"]))


if __name__ == "__main__":
    if "--" in sys.argv:
        build(Path(sys.argv[-1]))
    else:
        unittest.main()
