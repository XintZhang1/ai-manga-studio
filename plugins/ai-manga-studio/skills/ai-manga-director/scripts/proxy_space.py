"""Build and validate a numbered spatial dictionary against an editable Blender scene."""
import hashlib
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


class ProxySpaceError(ValueError):
    rule = "SET.PROXY_SPACE"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def required(plan, base=None):
    contract = plan.get("director_contract", {})
    sources = plan.get("source_files", {})
    declared = bool(contract.get("proxy_space") is not None or "white_model" in contract
                or str(sources.get("scene") or "").lower().endswith(".blend")
                or plan.get("film_layout") or contract.get("blocking_objects")
                or any((r.get("provenance") or {}).get("kind") in
                       {"simple_solids", "cast_blocking", "blender_previs", "blender_spatial"}
                       for r in plan.get("references", [])))
    if declared or base is None or plan.get("workflow", "film") != "film":
        return declared
    base = Path(base).resolve()
    project = next((p/"project.json" for p in (base,*base.parents) if (p/"project.json").is_file()), None)
    return bool(project and read(project).get("environment_layout", {}).get("proxy_space_cache"))


def pose(ob, scale):
    from mathutils import Vector
    mat = ob.matrix_world
    corners = [mat @ Vector(corner) for corner in ob.bound_box]
    lo = [min(p[i] for p in corners) for i in range(3)]
    hi = [max(p[i] for p in corners) for i in range(3)]
    def numbers(values):
        if not all(math.isfinite(v) for v in values):
            raise ProxySpaceError(ob.name + " 出现非有限空间坐标")
        return [round(v, 6) for v in values]
    return {"origin_m": numbers([v * scale for v in mat.translation]),
            "center_m": numbers([(a+b)*0.5*scale for a,b in zip(lo,hi)]),
            "world_aabb_size_m": numbers([(b-a)*scale for a,b in zip(lo,hi)]),
            "basis_world": [numbers(list(row)) for row in mat.to_3x3()]}


def native_extract(scene_names):
    import bpy
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from camera_path import moving
    from simple_solids import shape, check_role
    records, scenes, survey = {}, {}, {}
    for name in scene_names:
        sc = bpy.data.scenes.get(name)
        if sc is None:
            raise ProxySpaceError("工程中没有场景 " + name)
        bpy.context.window.scene = sc
        first, last = sc.frame_start, sc.frame_end
        sc.frame_set(first)
        graph = bpy.context.evaluated_depsgraph_get()
        scale = sc.unit_settings.scale_length
        tracked = []
        groups = Counter()
        for ob in sorted(sc.objects, key=lambda x: x.name):
            if ob.instance_type != "NONE" or ob.type not in {"MESH","EMPTY","LIGHT","CAMERA"}:
                raise ProxySpaceError("占位场景有未经编号的实例或非简单几何：" + ob.name)
            if ob.type != "MESH":
                continue
            key = ob.get("proxy_id", "")
            meaning = ob.get("proxy_meaning", "")
            group = ob.get("shot_no", "")
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", key) or key in records:
                raise ProxySpaceError("占位编号缺失、重复或格式错误：" + ob.name)
            if not isinstance(meaning, str) or not meaning.strip() or meaning.strip() in {
                    key, "占位", "方块", "长方体", "圆柱", "平面", "box", "cube", "cylinder", "待补充", "TODO"}:
                raise ProxySpaceError(key + " 缺少它所代表的实物或空间用途")
            if not isinstance(group, str) or not group.strip() or not ob.get("proxy_role"):
                raise ProxySpaceError(key + " 缺少所属编号或占位职责")
            ev = ob.evaluated_get(graph)
            detailed = (ob.get("proxy_shared") and ob.get("geometry_source")
                        and ob["proxy_role"] in {"building", "bridge", "ground", "water", "tree", "landmark"}
                        and not moving(ob))
            if ob.modifiers or ob.data.shape_keys or ob.data.animation_data or ob.particle_systems:
                raise ProxySpaceError(key + " 须提供可直接核对的占位或布景网格")
            if detailed:
                if not ev.data.polygons or not any(p.area > 0 for p in ev.data.polygons):
                    raise ProxySpaceError(key + " 的共用布景网格没有有效实体面")
                measured = "set_mesh"
            else:
                measured = shape(ev.data)
                if measured is None:
                    raise ProxySpaceError(key + " 不是可核对的简单几何体")
                if ob.data.materials and any(mat and mat.node_tree and any(
                        node.type in {"TEX_IMAGE", "TEX_ENVIRONMENT", "GROUP"} or node.type.startswith("TEX_")
                        for node in mat.node_tree.nodes) for mat in ob.data.materials):
                    raise ProxySpaceError(key + " 使用了描绘外观的纹理或材质节点组")
                try:
                    check_role(group, ob["proxy_role"], measured, groups, ob.name)
                except ValueError as exc:
                    raise ProxySpaceError(str(exc)) from exc
            rec = {"scene": name, "object": ob.name, "owner": group, "role": ob["proxy_role"],
                   "meaning": meaning.strip(), "shape": measured, "pose": pose(ev, scale),
                   "shared": bool(ob.get("proxy_shared", False)), "renderable_at_start": not ob.hide_render}
            if detailed:
                data = [tuple(v.co) for v in ev.data.vertices], [tuple(f.vertices) for f in ev.data.polygons]
                rec["geometry_sha256"] = hashlib.sha256(json.dumps(data, allow_nan=False).encode()).hexdigest()
            records[key] = rec
            survey_id = ob.get("survey_landmark_id")
            if survey_id:
                point = list(ob.get("survey_anchor_m", []))
                if (survey_id in survey or len(point) != 3 or not all(math.isfinite(x) for x in point)
                        or not ob.get("survey_meaning", "").strip()):
                    raise ProxySpaceError(key + " 的原场景地标编号、含义或米制坐标无效")
                survey[survey_id] = {"proxy_id": key, "point_m": point, "meaning": ob["survey_meaning"]}
            tracked.append((ob, rec))
        if not tracked:
            raise ProxySpaceError(name + " 没有几何占位")
        # Store changes only; between two recorded Blender frames the last recorded pose applies.
        previous = {ob.name: rec["pose"] for ob, rec in tracked}
        for f in range(first + 1, last + 1):
            sc.frame_set(f)
            for ob, rec in tracked:
                sample = pose(ob.evaluated_get(graph), scale)
                if sample != previous[ob.name]:
                    rec.setdefault("changes", {})[str(f)] = sample
                    previous[ob.name] = sample
        scenes[name] = {"first_frame": first, "last_frame": last,
                        "fps": sc.render.fps / sc.render.fps_base, "meters_per_unit": scale}
    return {"scenes": scenes, "by_id": records, "survey_landmarks": survey,
            "available_scenes": sorted(s.name for s in bpy.data.scenes)}


def blender_executable(blender=None):
    exe = blender or os.environ.get("AI_MANGA_BLENDER") or shutil.which("blender")
    if not exe and os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Applications\blender.exe\shell\open\command") as key:
                match = re.match(r'^"([^"]+\.exe)"', winreg.QueryValue(key, None), re.I)
                if match and Path(match[1]).is_file():
                    exe = match[1]
        except OSError:
            pass
        if not exe:
            # This installation is also identified in references/local-assets.md.
            local = Path("E:/World/blender/blender.exe")
            if local.is_file():
                exe = local
    if not exe:
        raise ProxySpaceError("需用 Blender 回读源工程。可用 --blender 导出，或设置 AI_MANGA_BLENDER 指向本机 Blender。")
    return str(exe)


def native_run(blend, scenes, blender):
    exe = blender_executable(blender)
    with tempfile.TemporaryDirectory(prefix="ai-manga-proxy-space-") as work:
        out = Path(work) / "native.json"
        run = subprocess.run([str(exe), "-b", "--factory-startup", "--disable-autoexec", str(blend),
                              "--python-exit-code", "1", "-P", str(Path(__file__).resolve()),
                              "--", str(out), *scenes], capture_output=True)
        if run.returncode or not out.is_file():
            message = (run.stdout + run.stderr).decode("utf8", "replace").splitlines()
            reason = next((line for line in reversed(message) if "ProxySpaceError:" in line), "")
            raise ProxySpaceError(reason or "Blender 未能读取占位场景 " + str(blend))
        return read(out)


def build(blend, scenes, out, blender=None):
    blend, out = Path(blend).resolve(), Path(out).resolve()
    if not scenes or len(set(scenes)) != len(scenes) or out == blend or out.suffix.lower() != ".json":
        raise ProxySpaceError("请选择独立的 JSON 缓存和唯一的源场景")
    source_hash = digest(blend)
    values = native_run(blend, scenes, blender)
    if digest(blend) != source_hash:
        raise ProxySpaceError("建立缓存期间源工程发生变化")
    doc = {"format": "ai-manga-proxy-space-v1", "blend": os.path.relpath(blend, out.parent),
           "blend_sha256": source_hash, **values}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=out.parent, encoding="utf8", delete=False) as f:
        json.dump(doc, f, indent=2, ensure_ascii=False, allow_nan=False)
        tmp = f.name
    os.replace(tmp, out)
    return len(values["by_id"])


def verify_file(file, expected_blend, *, blender=None):
    file, expected = Path(file).resolve(), Path(expected_blend).resolve()
    c = read(file)
    if (c.get("format") != "ai-manga-proxy-space-v1" or not c.get("scenes") or not c.get("by_id")
            or (file.parent / c["blend"]).resolve() != expected or c.get("blend_sha256") != digest(expected)):
        raise ProxySpaceError("缓存与当前源工程的路径或版本不一致：" + file.name)
    actual = native_run(expected, list(c["scenes"]), blender)
    if digest(expected) != c["blend_sha256"] or any(actual[k] != c.get(k) for k in actual):
        raise ProxySpaceError("缓存编号、含义、实测形体、帧段或空间坐标与工程不符：" + file.name)
    return c


def same_shared_pose(actual, expected):
    # Blender can round a frozen transform differently from the same animated pose.
    vectors = [(actual[key], expected[key]) for key in ("origin_m", "center_m", "world_aabb_size_m")]
    vectors.extend(zip(actual["basis_world"], expected["basis_world"], strict=True))
    return all(math.isclose(a, b, rel_tol=0.0, abs_tol=5e-6)
               for left, right in vectors for a, b in zip(left, right, strict=True))


def verify_plan(plan, base, expected_blend=None, *, blender=None):
    if expected_blend is None and not required(plan, base):
        return None
    try:
        contract = plan.get("director_contract", {})
        links = contract.get("proxy_space") or {}
        if base is None or not links.get("shot"):
            raise ProxySpaceError("Blender 占位镜头必须登记 director_contract.proxy_space.shot 空间缓存")
        base = Path(base).resolve()
        root = next((p for p in (base, *base.parents) if (p/"project.json").is_file()), base)
        sources = plan.get("source_files", {})
        def source(key):
            path = Path(sources[key])
            return (root/path if (root/path).is_file() else base/path).resolve()
        shot_blend = Path(expected_blend).resolve() if expected_blend else source("scene")
        shot = verify_file(base/links["shot"], shot_blend, blender=blender)
        if sources.get("scene") and source("scene") != shot_blend:
            raise ProxySpaceError("导演稿源工程与送拍使用的 Blender 工程不一致")
        white = contract.get("white_model", {})
        if white:
            owners = {v["object"]:v["owner"] for v in shot["by_id"].values()}
            declared = {name:g["id"] for g in white["entries"] for name in g["objects"]}
            if white["source_sha256"] != shot["blend_sha256"] or any(declared.get(k) != v for k,v in owners.items()):
                raise ProxySpaceError("空间字典的源工程或对象归属与逐号导演稿不一致")
        environment_count = 0
        project = read(root/"project.json") if (root/"project.json").is_file() else {}
        layout = project.get("environment_layout", {})
        if (sources.get("environment") or "environment" in links or layout.get("proxy_space_cache")
                or any(row["shared"] for row in shot["by_id"].values())):
            env_file = (base/links["environment"]).resolve()
            env_blend = source("environment")
            if layout.get("proxy_space_cache") and (env_file != (root/layout["proxy_space_cache"]).resolve()
                    or env_blend != (root/layout["master"]).resolve()):
                raise ProxySpaceError("导演稿指向的共享布景空间字典或源文件与项目登记不符")
            env = verify_file(env_file, env_blend, blender=blender)
            if set(env["available_scenes"]) != set(env["scenes"]):
                raise ProxySpaceError("共享布景空间字典漏了源工程里的场景")
            missing = [key for key, row in shot["by_id"].items() if row["shared"] and key not in env["by_id"]]
            if missing:
                raise ProxySpaceError("本镜共享布景编号没有在母版字典登记：" + "、".join(missing))
            for key in shot["by_id"].keys() & env["by_id"].keys():
                a, b = shot["by_id"][key], env["by_id"][key]
                opening = shot["scenes"][a["scene"]]["first_frame"]
                master = env["scenes"][b["scene"]]
                expected_pose = b["pose"]
                if master["first_frame"] <= opening <= master["last_frame"]:
                    changes = b.get("changes", {})
                    last_change = max((int(f) for f in changes if int(f) <= opening), default=None)
                    if last_change is not None:
                        expected_pose = changes[str(last_change)]
                if (not same_shared_pose(a["pose"], expected_pose)
                        or any(a.get(k) != b.get(k) for k in ("meaning", "owner", "shape", "role", "geometry_sha256"))):
                    raise ProxySpaceError(key + " 在本镜和共享布景中指向不同占位")
            environment_count = len(env["by_id"])
        return {"shot_ids": len(shot["by_id"]), "environment_ids": environment_count, "blend_sha256": shot["blend_sha256"]}
    except (KeyError, TypeError, ValueError, OSError) as exc:
        if isinstance(exc, ProxySpaceError):
            raise
        raise ProxySpaceError("占位空间缓存无法核对：" + str(exc)) from exc


def command(args):
    print(f"已从源工程登记 {build(args.blend, args.scene, args.out, args.blender)} 个占位编号")


if __name__ == "__main__" and "--" in sys.argv:
    output, *names = sys.argv[sys.argv.index("--") + 1:]
    Path(output).write_text(json.dumps(native_extract(names), ensure_ascii=False, allow_nan=False), encoding="utf8")
