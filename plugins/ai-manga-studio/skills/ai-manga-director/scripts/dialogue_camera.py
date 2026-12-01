"""Measure the camera's view of every speaking actor on the evaluated Blender timeline."""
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


class DialogueCameraError(ValueError):
    rule = "SET.DIALOGUE_CAMERA"


# Catch actual speaking directions in older free-form plans. A quoted reaction cue
# ("hearing ...") or a statement that there is no dialogue is not a spoken line.
SPOKEN = re.compile(
    r"(?:说|问|答|喊|念|叫|says?|asks?|replies)\s*(?:道|着|出)?\s*[：:]?\s*[“「\"]"
    r"|(?:说话|开口说|开始说|开始发话|正在发言|台词[:：]|对白[:：])",
    re.I,
)
QUIET = re.compile(r"(?:无|没有|不|未)(?:任何)?(?:对白|台词|开口说|说话)|no (?:dialogue|speech)", re.I)
EXEMPT = {"offscreen", "distant"}


def white_model(plan):
    return plan.get("director_contract", {}).get("white_model") or {}


def applies(plan):
    return (plan.get("workflow", "film") == "film"
            and (white_model(plan).get("prompt_mode") == "previs_led"
                 or "dialogue_camera" in white_model(plan)
                 or bool(plan.get("director_contract", {}).get("proxy_space"))))


def shot_lines(plan, base):
    from proxy_space import read

    project, root = project_context(base)
    storyboard = (project.get("series_review") or {}).get("storyboard") or {}
    board = str(storyboard.get("file") or plan.get("source_files", {}).get("storyboard") or "")
    board = board.partition("#")[0]
    local = plan.get("lines")
    if Path(board).suffix.lower() == ".json":
        board_file = base / board
        if root is not None and (root / board).is_file():
            board_file = root / board
        data = read(board_file)
        if storyboard.get("sha256") and digest(board_file) != storyboard["sha256"]:
            raise DialogueCameraError("对白使用的正式分镜版本已变化，请先核对分镜登记。")
        rows = data.get("rows") or data.get("shots") or []
        row = next((x for x in rows if x.get("id") == plan.get("shot_id")), None)
        if row and "lines" in row:
            if local is not None and local != row["lines"]:
                raise DialogueCameraError("本镜对白表与正式分镜不一致。")
            return row["lines"]
    return local


def has_spoken_cues(plan, prompt=None):
    white = white_model(plan)
    words = [str(segment.get(k, "")) for segment in plan.get("segments", [])
             for k in ("sound", "performance")]
    words.extend(line for window in white.get("performance_windows", [])
                 for line in window.get("actors", {}).values())
    if prompt:
        # Camera and audio style headers can mention dialogue without any spoken line.
        words.append(prompt.split("【分时表演】", 1)[-1] if "【分时表演】" in prompt else "")
    return plan.get("dialogue") is True or any(SPOKEN.search(QUIET.sub("", text)) for text in words)


def frame_lines(plan, lines):
    fps = plan.get("fps") or (plan.get("frame_control") or {}).get("fps")
    seconds = plan.get("duration_seconds")
    if (type(fps) not in (int, float) or type(seconds) not in (int, float)
            or not math.isfinite(fps) or not math.isfinite(seconds) or fps <= 0 or seconds <= 0):
        raise DialogueCameraError("对白表须使用本镜确认的帧率与完整时长。")
    frames = round(seconds * fps)
    if not isinstance(lines, list):
        raise DialogueCameraError("对白表 lines 必须是数组。")
    result = []
    for line in lines:
        # The compiled shooting order stores turns as Blender-local frame pairs.
        if isinstance(line, list) and len(line) >= 5:
            start, end, actor, text, *_ = line
            if type(start) is not int or type(end) is not int:
                raise DialogueCameraError("旧式对白表的开始与结束帧须为整数。")
            line = {"start": start / fps, "end": end / fps, "actor": actor, "en": text}
        if not isinstance(line, dict) or not line.get("actor") or not (line.get("cn") or line.get("en")):
            raise DialogueCameraError("逐句登记说话者编号、原台词和时间段。")
        a, b = line.get("start"), line.get("end")
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (a, b)):
            raise DialogueCameraError("对白起点与结束点请使用相对本镜首帧的秒数。")
        first, end = round(a * fps), round(b * fps)
        if not (0 <= a < b <= seconds and 0 <= first < end <= frames):
            raise DialogueCameraError(f"{line['actor']} 的对白时间超出本镜或未覆盖一帧。")
        scope = line.get("camera_scope", "on_camera")
        reason = line.get("camera_reason", "")
        if scope != "on_camera" and (scope not in EXEMPT or not isinstance(reason, str) or len(reason.strip()) < 4):
            raise DialogueCameraError("画外声或远处声须逐句写明台本中的画外或距离依据。")
        result.append({"actor": line["actor"], "first": first, "last": end - 1,
                       "text": line.get("cn") or line["en"], "scope": scope, "reason": reason})
    return fps, frames, result


def native(request):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    scene = bpy.data.scenes.get(request["scene"])
    if scene is None or not scene.camera:
        raise DialogueCameraError("对白检查未找到本镜的正式摄影机。")
    if (scene.render.fps / scene.render.fps_base != request["fps"]
            or scene.frame_end - scene.frame_start + 1 != request["frames"]):
        raise DialogueCameraError("本镜的 Blender 帧率或全长与对白表不一致。")
    bpy.context.window.scene = scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    speakers = {}
    for actor, marker in request["speakers"].items():
        obj = scene.objects.get(marker["object"])
        if obj is None or (obj.get("shot_no") != actor and obj.name not in marker["owned_objects"]):
            raise DialogueCameraError(f"{actor} 的脸部朝向对象不在本镜或不属于该演员。")
        speakers[actor] = (obj, Vector(marker["forward"]), Vector(marker["point"]))

    results = []
    for cue in request["lines"]:
        actor = cue["actor"]
        if cue["scope"] in EXEMPT:
            results.append({**cue, "status": "exempt"})
            continue
        obj, axis, offset = speakers[actor]
        angles, violations = [], {}
        for frame in range(cue["first"], cue["last"] + 1):
            scene.frame_set(scene.frame_start + frame)
            camera = scene.camera.evaluated_get(depsgraph)
            transform = obj.evaluated_get(depsgraph).matrix_world
            face = transform @ offset
            look = camera.matrix_world.translation - face
            forward = transform.to_3x3() @ axis
            projected = world_to_camera_view(scene, camera, face)
            horizontal = Vector((look.x, look.y))
            pointing = Vector((forward.x, forward.y))
            angle = None
            error = None
            if min(horizontal.length, pointing.length) > 1e-6:
                angle = math.degrees(pointing.angle(horizontal))
                angles.append(angle)
            if (obj.hide_render or not (camera.data.clip_start < projected.z < camera.data.clip_end)
                    or not (0 <= projected.x <= 1 and 0 <= projected.y <= 1)):
                error = "脸部出画"
            elif angle is None:
                error = "无法确定水平方向"
            elif angle > 90.0001:
                error = "背向摄影机"
            else:
                hit, _, _, _, blocker, _ = scene.ray_cast(
                    depsgraph, camera.matrix_world.translation, -look.normalized(),
                    distance=max(0.0, look.length - .001),
                )
                owned = request["speakers"][actor]["owned_objects"]
                if hit and blocker != obj and blocker.get("shot_no") != actor and blocker.name not in owned:
                    error = "脸部被遮挡：" + blocker.name
            if error:
                failure = violations.setdefault(error, {"reason": error, "first": frame, "last": frame, "count": 0})
                failure["last"] = frame
                failure["count"] += 1
        results.append({**cue, "status": "blocked" if violations else "pass",
                        "min_degrees": round(min(angles), 2) if angles else None,
                        "max_degrees": round(max(angles), 2) if angles else None,
                        "violations": list(violations.values())})
    return results


def marker_inputs(plan, cues, settings):
    white = white_model(plan)
    entries = {e["id"]: e.get("objects", []) for e in white.get("entries", [])}
    required = {line["actor"] for line in cues if line["scope"] == "on_camera"}
    rows = settings.get("speakers") or {}
    speakers = {}
    for actor in sorted(required):
        marker = rows.get(actor) or {}
        vectors = ("forward", "point")
        if (not marker.get("object")
                or any(not isinstance(marker.get(key), list) or len(marker[key]) != 3
                       or not all(type(v) in (int, float) and math.isfinite(v) for v in marker[key])
                       for key in vectors)
                or not any(marker["forward"])):
            raise DialogueCameraError(f"{actor} 缺少脸部前向及取样点。请登记实际 Blender 对象和本地轴。")
        speakers[actor] = {**marker, "owned_objects": entries.get(actor, [])}
    return speakers


def check(plan, base, *, blender=None, prompt=None):
    from proxy_space import blender_executable, read

    if not applies(plan):
        return None
    base = Path(base).resolve()
    try:
        lines = shot_lines(plan, base)
        if lines is None or lines == []:
            if has_spoken_cues(plan, prompt):
                raise DialogueCameraError("本镜有对白，请从正式分镜或本镜 lines 提供说话人和实际时间。")
            return None
        fps, frames, cues = frame_lines(plan, lines)
        settings = white_model(plan).get("dialogue_camera") or {}
        speakers = marker_inputs(plan, cues, settings)
        result = {"rule": DialogueCameraError.rule, "shot": plan.get("shot_id"), "fps": fps, "frames": frames}
        if not speakers:
            return {**result, "status": "pass", "lines": [{**line, "status": "exempt"} for line in cues]}
        source, scene, checksum = shot_source(plan, base, settings, DialogueCameraError)
        with tempfile.TemporaryDirectory(prefix="ai-manga-dialogue-") as tmp:
            request = Path(tmp) / "request.json"
            output = Path(tmp) / "result.json"
            request.write_text(json.dumps({"scene": scene, "fps": fps, "frames": frames,
                                          "lines": cues, "speakers": speakers}), encoding="utf-8")
            run = subprocess.run([blender_executable(blender), "-b", "--factory-startup", "--disable-autoexec",
                                  str(source), "--python-exit-code", "1", "-P", __file__, "--",
                                  str(request), str(output)], capture_output=True)
            if run.returncode or not output.is_file():
                lines = (run.stdout + run.stderr).decode("utf-8", "replace").splitlines()
                reason = next((line.strip() for line in reversed(lines) if "Error:" in line),
                              "Blender 未返回对白机位检查结果。")
                raise DialogueCameraError(reason)
            measured = read(output)
        if digest(source) != checksum:
            raise DialogueCameraError("对白机位检查期间 Blender 工程发生变化。")
    except (OSError, KeyError, TypeError) as error:
        raise DialogueCameraError(f"无法核对对白机位原件：{error}") from error
    return {**result, "scene": scene, "blend_sha256": checksum, "lines": measured,
            "status": "blocked" if any(line["status"] == "blocked" for line in measured) else "pass"}


def require_pass(report):
    if report and report["status"] == "blocked":
        faults = [f'{line["actor"]} F{v["first"]:03d}–F{v["last"]:03d} {v["reason"]}'
                  for line in report["lines"] for v in line.get("violations", [])]
        raise DialogueCameraError("对白机位检查未通过：" + "、".join(faults))
    return report


def command(args):
    from proxy_space import read
    from shot_preflight import save_receipt

    path = Path(args.plan).resolve(strict=True)
    output = Path(args.out).resolve()
    if output == path or output.suffix.lower() != ".json":
        raise DialogueCameraError("对白机位回执须写入独立 JSON。")
    try:
        report = check(read(path), path.parent, blender=args.blender)
    except DialogueCameraError as error:
        save_receipt(output, {"rule": error.rule, "status": "blocked", "reason": str(error)})
        raise
    save_receipt(output, report or {"rule": DialogueCameraError.rule, "status": "not_applicable"})
    require_pass(report)
    if report:
        print(f'{report["shot"]} 的 {len(report["lines"])} 条对白机位已核对。')


if __name__ == "__main__" and "--" in sys.argv:
    request_path, output_path = map(Path, sys.argv[sys.argv.index("--") + 1:])
    Path(output_path).write_text(json.dumps(native(json.loads(request_path.read_text(encoding="utf-8")))),
                                encoding="utf-8")
