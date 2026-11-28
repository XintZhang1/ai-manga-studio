"""Render the complete shot camera with its rehearsal cast, and verify the actual video input."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import film_layout


def receipt(path):
    return path.with_suffix(".motion.json")


def native(layout_path, shot, output, standalone):
    import bpy

    layout = film_layout.read(layout_path)
    if standalone:
        if layout.get("shot") != shot:
            raise ValueError("单镜帧表的镜号不符")
        scene = bpy.data.scenes[layout["scene"]]
        start = scene.frame_start
        row = {**layout, "id": shot, "frames": [start, start + layout["frames"] - 1]}
        if row["frames"][1] != scene.frame_end:
            raise ValueError("单镜工程时间线与帧表时长不符")
    else:
        scene = bpy.data.scenes[layout["scene"]]
        row = next(r for r in layout["shots"] if r["id"] == shot)
    bpy.context.window.scene = scene
    camera = scene.objects[row["camera"]]
    casts = {**row["proxy_cast"], **row.get("background_cast", {})}
    meshes = {}
    for code, name in casts.items():
        root = scene.objects[name]
        meshes[code] = [obj for obj in (root, *root.children_recursive)
                        if obj.type == "MESH" and obj.name in bpy.context.view_layer.objects]
    visible = set()
    first, last = row["frames"]
    for frame in range(first, last + 1):
        scene.frame_set(frame)
        if scene.camera != camera:
            raise ValueError(f"{shot} 第 {frame} 帧切到了另一台摄影机")
        for code in meshes.keys() - visible:
            if any(not obj.hide_render and obj.visible_get() for obj in meshes[code]):
                visible.add(code)
    if visible != set(casts):
        raise ValueError("白模视频中有演员整段被隐藏或没有可渲染的人物形体：" + ", ".join(sorted(set(casts) - visible)))
    scene.frame_start, scene.frame_end = first, last
    scene.frame_step = 1
    scene.render.use_compositing = scene.render.use_sequencer = scene.render.use_stamp = False
    scene.render.resolution_percentage = 100
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.render_aa = "FXAA"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    fmt = scene.render.image_settings
    if hasattr(fmt, "media_type"):
        fmt.media_type = "VIDEO"
    fmt.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "HIGH"
    scene.render.ffmpeg.ffmpeg_preset = "REALTIME"
    scene.render.ffmpeg.audio_codec = "NONE"
    scene.render.filepath = str(output)
    scene.frame_set(first)
    bpy.ops.render.render(animation=True, scene=scene.name)
    result = {"kind": "cast_blocking", "shot": shot, "scene": scene.name, "camera": camera.name,
              "frames": [first, last], "fps": scene.render.fps / scene.render.fps_base,
              "proxy_cast": row["proxy_cast"], "background_cast": row.get("background_cast", {}),
              "blend_sha256": film_layout.digest(bpy.data.filepath), "sha256": film_layout.digest(output)}
    receipt(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")


def command(args):
    source = Path(args.layout).resolve()
    if args.blend:
        blend = Path(args.blend).resolve(strict=True)
    else:
        layout = film_layout.validate(source)
        if args.shot not in {row["id"] for row in layout["shots"]}:
            raise ValueError("母版中找不到这个镜号")
        blend = source.parent / layout["blend"]
    output = Path(args.out).resolve()
    blender = args.blender or shutil.which("blender")
    if not blender or output.suffix.lower() != ".mp4":
        raise ValueError("请选择 Blender 可执行文件和输出 MP4")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        movie = Path(directory) / output.name
        subprocess.run([str(blender), "--background", "--factory-startup", "--disable-autoexec", str(blend),
                        "--python-exit-code", "1", "--python", str(Path(__file__).resolve()), "--",
                        str(source), args.shot, str(movie), "standalone" if args.blend else "film"], check=True)
        os.replace(movie, output)
        os.replace(receipt(movie), receipt(output))
    print(f"{args.shot} 完整站位运动视频 {output.name}")


def binding_command(args):
    """Bind the MP4 bytes returned by the source video node to the reviewed playblast."""
    movie = Path(args.movie).resolve(strict=True)
    material = Path(args.original).resolve(strict=True)
    snapshot = film_layout.read(args.source_node)
    upload = film_layout.read(args.upload)
    output = Path(args.out).resolve()
    if output in {movie, material, Path(args.source_node).resolve(), Path(args.upload).resolve(), receipt(movie)}:
        raise ValueError("请将素材绑定回执写到独立 JSON")
    node = snapshot.get("node", snapshot)
    data = node.get("data", {})
    node_id = node.get("id")
    ids = data.get("resourceIds") or []
    entries = node.get("resourceMeta", {}).get("items") or []
    if (upload.get("status") != "completed" or upload.get("nodeId") != node_id or not node_id
            or data.get("type") != "video" or len(ids) != 1 or ids[0] != upload.get("resourceId")
            or len(entries) != 1 or not media_key(entries[0].get("sourceUrl"))):
        raise ValueError("请读取上传成功的单一运动视频原件及其素材节点")
    expected = film_layout.digest(movie)
    proof = film_layout.read(receipt(movie))
    if proof.get("kind") != "cast_blocking" or proof.get("sha256") != expected or film_layout.digest(material) != expected:
        raise ValueError("已连素材节点的源文件与审看的全长带人运动 MP4 不同")
    from shot_preflight import save_receipt
    save_receipt(output, {"status": "completed", "nodeId": node_id, "resourceId": ids[0],
                          "url": entries[0]["sourceUrl"].split("?")[0], "sha256": expected,
                          "original_sha256": expected})
    print(f"{proof['shot']} 已核对画布运动原件 {node_id}")


def media_key(url):
    if not isinstance(url, str) or not url.strip():
        return None
    value = urlsplit(url)
    return (value.netloc.lower(), value.path) if value.scheme in {"https", "http"} and value.netloc else None


class MotionLintError(ValueError):
    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


def verify(spec, base, hashes, stages, master, snapshot, package, prompt, director=None, connected=None, *, motion_inputs=None):
    import film_routes
    movie_project = film_routes.applies(director or {})
    ref = spec.get("blocking_motion") or {}
    if movie_project:
        ref = {"file":spec["preview"]}
    if not isinstance(ref, dict) or not ref.get("file"):
        raise MotionLintError("MOTION_REQUIRED", "缺少本镜完整的 Blender 站位运动视频。请用 film-motion 导出并接入视频参考。")
    movie = (base / ref["file"]).resolve()
    if not movie.is_file() or movie.suffix.lower() != ".mp4" or film_layout.digest(movie) != hashes["preview"]:
        raise MotionLintError("MOTION_SOURCE", "本地站位运动视频必须是本镜实际审过的全长预演")
    if not receipt(movie).is_file():
        raise MotionLintError("MOTION_SOURCE", "白模视频缺少 film-motion 生成的演员与机位导出记录")
    proof = film_layout.read(receipt(movie))
    source_shot = stages.get("film_source", {}).get("shot") if master else spec["shot"]
    if (proof.get("kind") != "cast_blocking" or proof.get("shot") != source_shot
            or proof.get("blend_sha256") != hashes["blend"] or proof.get("sha256") != hashes["preview"]
            or proof.get("fps") != stages["fps"]):
        raise MotionLintError("MOTION_SOURCE", "运动视频的演员导出记录、镜号、工程或媒体指纹不符")
    if master:
        layout = film_layout.read(master)
        row = next(r for r in layout["shots"] if r["id"] == source_shot)
        expected = {**row, "scene": layout["scene"]}
    else:
        expected = stages
    span = proof.get("frames", [])
    if (len(span) != 2 or span[1] - span[0] + 1 != stages["frames"]
            or (master and span != row["frames"])
            or any(proof.get(field) != expected.get(field) for field in ("scene", "camera", "proxy_cast"))
            or proof.get("background_cast") != expected.get("background_cast", {})):
        raise MotionLintError("MOTION_SOURCE", "运动视频的完整帧段、机位或演员表与本镜不同")
    result = {"kind": proof["kind"], "shot": spec["shot"], "camera": proof["camera"], "frames": span,
              "file": ref["file"], "sha256": proof["sha256"], "cast": sorted({**proof["proxy_cast"], **proof["background_cast"]})}
    if movie_project:
        if snapshot is None and package is None and connected is None:
            raise MotionLintError("FILM.NO_PREVIS_VIDEO","请提供实际参考栏、待交付文件或画布连线清单。")
        if motion_inputs is None:
            plan_base = (base / spec["director_plan"]).parent if spec.get("director_plan") else base
            motion_inputs = film_routes.check_inputs(director or {},plan_base,movie,snapshot,package,connected,
                                                    spec.get("blocking_motion"),spec_base=base)
        if snapshot is not None and motion_inputs.get("policy") == "numbered_white_model":
            params = snapshot.get("node", snapshot)["data"]["params"]
            node_id = spec["blocking_motion"]["node"]
            entry = next(item for item in params["videoList"] if item["nodeId"] == node_id)
            if any(entry.get(k) is not None and entry[k] != v for k,v in
                   (("durationSec", spec["seconds"]), ("width", stages["width"]), ("height", stages["height"]))):
                raise MotionLintError("MOTION_BINDING", "实际白模素材尺寸或时长与本镜预演不同。")
        return {**result, **motion_inputs}
    if not film_layout.describes_proxy_role(prompt) or not film_layout.describes_scenery_role(prompt):
        raise MotionLintError("MOTION_DIRECTION", "实际提示词须交代走位示意、真人自然表演与最终场景渲染的职责")
    if snapshot is None:
        if package is None:
            raise MotionLintError("MOTION_BINDING", "请回读实际待生成节点的视频参考栏，只列素材节点不能核准开拍")
        if movie not in {Path(path).resolve() for path in package}:
            raise MotionLintError("MOTION_BINDING", "实际送拍包缺少完整的站位运动视频")
        return {**result, "route": "media_package"}
    node = snapshot.get("node", snapshot)
    if not node.get("id") or node["id"] != (spec.get("blender_reference") or {}).get("target_node"):
        raise MotionLintError("MOTION_BINDING", "回读的生成节点与本镜不同")
    params = node.get("data", {}).get("params", {})
    items = params.get("videoList") or []
    upload = ref.get("upload") or {}
    if isinstance(upload, str):
        upload = film_layout.read(base / upload)
    matches = [item for item in items if isinstance(item, dict) and item.get("nodeId") == ref.get("node")]
    if not ref.get("node") or len(matches) != 1:
        raise MotionLintError("MOTION_BINDING", "实际待生成节点的视频参考栏缺少本镜完整的站位运动视频")
    if (upload.get("status") != "completed" or upload.get("nodeId") != ref["node"] or upload.get("sha256") != proof["sha256"]
            or not upload.get("resourceId") or not media_key(upload.get("url"))
            or media_key(matches[0].get("url")) != media_key(upload.get("url"))):
        raise MotionLintError("MOTION_BINDING", "站位视频的实际媒体地址、素材节点与原文件上传回执不一致")
    entry = matches[0]
    if any(entry.get(key) is not None and entry[key] != expected for key, expected in
           (("durationSec", spec["seconds"]), ("width", stages["width"]), ("height", stages["height"]))):
        raise MotionLintError("MOTION_BINDING", "画布里的运动视频时长或尺寸与已审全片不同")
    if upload.get("original_sha256") != proof["sha256"]:
        raise MotionLintError("MOTION_BINDING", "回读的线上上传原件与审过的运动视频指纹不同")
    node_id = ref["node"]
    video_order = params.get("videoListOrder") or [item.get("nodeId") for item in items if isinstance(item, dict)]
    mixed_order = params.get("mixedListOrder") or []
    tokens = {"{{Node " + node_id + "}}"}
    for group, order in (("Video", video_order), ("Mixed", mixed_order)):
        if node_id in order:
            tokens.add("{{" + group + " " + str(order.index(node_id) + 1) + "}}")
    live_text = params.get("prompt") or ""
    role_lines = [line.lower() for line in live_text.splitlines() if any(token in line for token in tokens)]
    if not any(any(word in line for word in ("站位", "走位", "占位", "blocking", "staging"))
               and any(word in line for word in ("示意", "预演", "参考", "reference", "previs")) for line in role_lines):
        raise MotionLintError("MOTION_DIRECTION", "请在实际提示词中点名已连接的运动视频，说明它负责人物站位与路线")
    return {**result, "route": "canvas_readback", "node": ref["node"], "resource": upload["resourceId"]}


if __name__ == "__main__":
    source, shot, target, mode = sys.argv[sys.argv.index("--") + 1:]
    native(Path(source), shot, Path(target), mode == "standalone")

