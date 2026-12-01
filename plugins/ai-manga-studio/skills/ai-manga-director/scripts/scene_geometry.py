"""Check required scene geometry and authored spatial relations on the real Blender set."""
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from camera_path import shot_source
from director_contract import digest, project_context


class SceneGeometryError(ValueError):
    rule = "SET.SCENE_RELATIONS"


def expects_fixed_camera(plan):
    profile = plan.get("scene_prompt")
    return isinstance(profile, dict) and profile.get("camera") == "fixed"


def required(plan, project):
    if plan.get("workflow", "film") != "film":
        return False
    contract = plan.get("director_contract", {})
    white = contract.get("white_model") or {}
    version = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(plan.get("plugin_version", "")))
    new = version and tuple(map(int, version.groups())) >= (2, 1, 1)
    return ("scene_geometry" in white or expects_fixed_camera(plan)
            or ((white.get("prompt_mode") == "previs_led" or bool(contract.get("proxy_space")))
                and (new or project.get("scene_geometry_required"))))


def native(request):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    scene = bpy.data.scenes.get(request["scene"])
    if scene is None or not scene.camera:
        raise SceneGeometryError("未找到送拍 Blender 场景和正式机位。")
    bpy.context.window.scene = scene
    scale = scene.unit_settings.scale_length
    graph = bpy.context.evaluated_depsgraph_get()
    scene.frame_set(scene.frame_start)
    meshes = {}
    for ob in scene.objects:
        if ob.type != "MESH" or not ob.get("proxy_id"):
            continue
        key = ob["proxy_id"]
        if key in meshes:
            raise SceneGeometryError("场景实体编号重复：" + key)
        evaluated = ob.evaluated_get(graph)
        if not ob.hide_render and evaluated.data.polygons:
            meshes[key] = ob
    missing = sorted(set(request["required_objects"]) - meshes.keys())

    def point(coords, count=3):
        if (not isinstance(coords, list) or len(coords) != count
                or not all(type(x) in (int, float) and math.isfinite(x) for x in coords)):
            raise SceneGeometryError("空间探针须给出有限的米制坐标。")
        return Vector(coords) / scale

    def ray(start, end):
        delta = end - start
        if delta.length < 1e-6:
            raise SceneGeometryError("空间探针的起终点重合。")
        found, hit, _, _, obj, _ = scene.ray_cast(graph, start, delta.normalized(), distance=delta.length)
        return (obj.get("proxy_id", obj.name), hit) if found else (None, None)

    def nonnegative(row, key, default=None):
        value = row.get(key, default)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise SceneGeometryError(f'{row["label"]} 的 {key} 须是非负米数。')
        return value

    def cast(row):
        start, end = point(row["from_m"]), point(row["to_m"])
        hit, position = ray(start, end)
        target = row.get("hits")
        ok = hit in target if target else hit is None
        return ok, {"hit": hit, "hit_m": [round(v * scale, 4) for v in position] if position is not None else None}

    def connected_levels(row):
        levels = []
        for sample in row["samples"]:
            x, y = point(sample["xy_m"], 2)
            top = nonnegative(row, "probe_top_m", 3.) / scale
            hit, pos = ray(Vector((x, y, top)), Vector((x, y, top - 15 / scale)))
            levels.append({"hit": hit, "height_m": round(pos.z * scale, 4) if pos is not None else None})
        contacts = all(d["hit"] in sample["hits"] for d, sample in zip(levels, row["samples"]))
        heights = [x["height_m"] for x in levels]
        largest = max(abs(a-b) for a, b in zip(heights, heights[1:])) if contacts else None
        return contacts and largest <= nonnegative(row, "max_step_m"), {"samples": levels, "max_step_m": largest}

    def support(row):
        child = meshes[row["child"]].evaluated_get(graph)
        base = meshes[row["on"]].evaluated_get(graph)
        coords = [child.matrix_world @ v.co for v in child.data.vertices]
        bottom = min(p.z for p in coords)
        center = child.matrix_world.translation
        inverse = base.matrix_world.inverted()
        eye = inverse @ Vector((center.x, center.y, bottom + .3 / scale))
        down = inverse.to_3x3() @ Vector((0, 0, -1))
        found, location, _, _ = base.ray_cast(eye, down)
        gap = (bottom - (base.matrix_world @ location).z) * scale if found else None
        return gap is not None and abs(gap) <= nonnegative(row, "tolerance_m"), {"gap_m": round(gap, 4) if gap is not None else None}

    def view(row):
        cam = scene.camera.evaluated_get(graph)
        destination = point(row["point_m"])
        projected = world_to_camera_view(scene, cam, destination)
        origin = cam.matrix_world.translation
        ray_end = destination + (destination - origin).normalized() * .08 / scale
        hit, location = ray(origin, ray_end)
        hit_depth = world_to_camera_view(scene, cam, location).z if location is not None else None
        foreground = [world_to_camera_view(scene, cam, meshes[k].evaluated_get(graph).matrix_world.translation).z
                      for k in row.get("behind", [])]
        visible = 0 <= projected.x <= 1 and 0 <= projected.y <= 1 and projected.z > cam.data.clip_start
        return (visible and hit in row["hits"] and (not foreground or hit_depth > max(foreground)),
                {"hit": hit, "image_xy": [round(projected.x, 4), round(projected.y, 4)],
                 "depth_m": round(hit_depth * scale, 3) if hit_depth is not None else None})

    kinds = {"ray": cast, "level_join": connected_levels, "support": support, "view": view}
    measured = []
    for row in request["relations"]:
        samples = []
        for frame in row.get("frames", [0]):
            if type(frame) is not int or not 0 <= frame <= scene.frame_end - scene.frame_start:
                raise SceneGeometryError(row["label"] + " 使用了镜头范围外的帧。")
            scene.frame_set(scene.frame_start + frame)
            try:
                passed, detail = kinds[row["kind"]](row)
            except KeyError as error:
                passed, detail = False, {"missing": str(error)}
            samples.append({"frame": frame, "pass": bool(passed), **detail})
        measured.append({"label": row["label"], "kind": row["kind"], "samples": samples,
                         "status": "pass" if all(x["pass"] for x in samples) else "blocked"})
    report = {"missing_objects": missing, "relations": measured,
              "status": "blocked" if missing or any(x["status"] == "blocked" for x in measured) else "pass"}
    if request.get("verify_fixed_camera"):
        def pose(camera):
            evaluated = camera.evaluated_get(graph)
            lens = evaluated.data
            values = tuple(axis for row in evaluated.matrix_world for axis in row)
            return values + (lens.lens, lens.ortho_scale, lens.shift_x, lens.shift_y,
                             lens.sensor_width, lens.sensor_height, lens.clip_start, lens.clip_end)

        scene.frame_set(scene.frame_start)
        camera = scene.camera
        projection = (camera.data.type, camera.data.sensor_fit)
        baseline = pose(camera)
        proof = {"status": "pass", "camera": camera.name, "frames_checked": 1}
        for frame in range(scene.frame_start + 1, scene.frame_end + 1):
            scene.frame_set(frame)
            current = scene.camera
            proof["frames_checked"] += 1
            if (current != camera or (current.data.type, current.data.sensor_fit) != projection
                    or not all(math.isclose(a, b, abs_tol=1e-5, rel_tol=0)
                               for a, b in zip(pose(current), baseline))):
                proof.update(status="blocked", changed_frame=frame - scene.frame_start)
                break
        report["fixed_camera"] = proof
    return report


def check(plan, base, *, blender=None, force=False):
    from proxy_space import blender_executable, read

    base = Path(base).resolve()
    try:
        project, _ = project_context(base)
        if not force and not required(plan, project):
            return None
        settings = (plan.get("director_contract", {}).get("white_model") or {}).get("scene_geometry") or {}
        objects, relations = settings.get("required_objects"), settings.get("relations")
        if not isinstance(objects, list) or not objects or not all(isinstance(k, str) and k for k in objects):
            raise SceneGeometryError("先按台本和认可布景登记本镜必须具备的实体编号 required_objects。")
        if not isinstance(relations, list) or not relations:
            raise SceneGeometryError("请登记场景关键物体的承托、连通、净空或构图关系。")
        kinds = {"ray", "level_join", "support", "view"}
        for row in relations:
            if (not isinstance(row, dict) or row.get("kind") not in kinds
                    or not isinstance(row.get("label"), str) or not row["label"].strip()
                    or not row.get("frames", [0])):
                raise SceneGeometryError("场景关系要有具体名称、可测关系类型和核对帧。")
            if row["kind"] == "level_join" and len(row.get("samples", [])) < 2:
                raise SceneGeometryError("连续路面的接点须提供至少两个地面样本。")
        if all(row["kind"] == "view" for row in relations):
            raise SceneGeometryError("至少登记一个可测量的实体接触、承托或通路关系。")
        source, scene, checksum = shot_source(plan, base, settings, SceneGeometryError)
        with tempfile.TemporaryDirectory(prefix="ai-manga-scene-") as tmp:
            request = Path(tmp) / "request.json"
            output = Path(tmp) / "result.json"
            request.write_text(json.dumps({**settings, "scene": scene,
                                           "verify_fixed_camera": expects_fixed_camera(plan)}), encoding="utf-8")
            run = subprocess.run([blender_executable(blender), "-b", "--factory-startup", "--disable-autoexec",
                                  str(source), "--python-exit-code", "1", "-P", __file__, "--",
                                  str(request), str(output)], capture_output=True)
            if run.returncode or not output.is_file():
                lines = (run.stdout + run.stderr).decode("utf-8", "replace").splitlines()
                message = next((line.strip() for line in reversed(lines) if "Error:" in line),
                               "Blender 未返回场景关系检查结果。")
                raise SceneGeometryError(message)
            report = read(output)
        if digest(source) != checksum:
            raise SceneGeometryError("检查期间 Blender 源工程发生变化。")
    except (OSError, KeyError, TypeError) as error:
        raise SceneGeometryError(f"无法核验场景建模原件：{error}") from error
    return {"rule": SceneGeometryError.rule, "scene": scene, "blend_sha256": checksum, **report}


def require_pass(report):
    if report and report["status"] == "blocked":
        reasons = [f"缺少实体 {key}" for key in report["missing_objects"]]
        reasons += [row["label"] for row in report["relations"] if row["status"] == "blocked"]
        raise SceneGeometryError("场景建模检查未通过：" + "、".join(reasons))
    return report


def command(args):
    from proxy_space import read
    from shot_preflight import save_receipt

    plan = Path(args.plan).resolve(strict=True)
    out = Path(args.out).resolve()
    if out == plan or out.suffix.lower() != ".json":
        raise SceneGeometryError("场景关系回执须写入独立 JSON。")
    try:
        report = check(read(plan), plan.parent, blender=args.blender, force=True)
    except SceneGeometryError as error:
        save_receipt(out, {"rule": error.rule, "status": "blocked", "reason": str(error)})
        raise
    save_receipt(out, report)
    require_pass(report)
    print(f'{report["scene"]} 的 {len(report["relations"])} 项场景关系已核对。')


if __name__ == "__main__" and "--" in sys.argv:
    request_path, output_path = map(Path, sys.argv[sys.argv.index("--") + 1:])
    data = json.loads(request_path.read_text(encoding="utf-8"))
    Path(output_path).write_text(json.dumps(native(data), ensure_ascii=False), encoding="utf-8")
