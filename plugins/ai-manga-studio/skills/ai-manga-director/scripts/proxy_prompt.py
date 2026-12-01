"""Bind visible Blender shapes to the performers, scenery and photographs in the actual shot."""

import hashlib
import math
import re
from pathlib import Path

from proxy_space import read, digest
from film_motion import media_key


class ObjectPromptError(ValueError):
    rule = "PROMPT.PROXY_BINDING"


class ReferenceMatchError(ValueError):
    rule = "REF.WHITE_MATCH"


SHAPES = {"cylinder": "圆柱", "box": "方块", "strip": "面带", "set_mesh": "场景实体"}
MODES = {
    "cast": "原位由一名真人出演",
    "set": "呈现为实景",
    "prop": "成为实物",
    "body_part": "归入演员的身体",
    "guide": "只以演员的表演表达",
}
VAGUE = {"无", "同上", "待补充", "自然", "自然表演", "自然动作", "跟随白模", "保持不变", "按提示词", "todo"}


def applies(plan):
    contract = plan.get("director_contract") or {}
    white = contract.get("white_model") or {}
    return (
        bool(white.get("reference"))
        and any(
            r.get("kind") == "video" and r.get("id") == white["reference"] for r in plan.get("references", [])
        )
    ) or (contract.get("appearance_retake") or {}).get("spatial_mode") == "simple_solids"


def scene_refs(plan):
    fix = (plan.get("director_contract") or {}).get("appearance_retake") or {}
    return [
        r
        for r in plan.get("references", [])
        if r.get("kind") == "image"
        and (
            r.get("id") == fix.get("scene_reference")
            or (r.get("role") == "scene" and (r.get("provenance") or {}).get("kind") != "style_only")
            or (
                r.get("role") == "layout"
                and (r.get("provenance") or {}).get("kind")
                in {"scene_image", "camera_matched_generation", "surveyed_location"}
            )
        )
    ]


def substantive(value):
    return isinstance(value, str) and len(value.strip()) >= 2 and value.strip().lower() not in VAGUE


def compare_ids(actual, expected, label, error):
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    if missing or extra:
        raise error(f"{label}。缺少 {', '.join(missing) or '无'}，多出 {', '.join(extra) or '无'}")


def load_geometry(plan, base):
    c = plan["director_contract"]
    white = c["white_model"]
    cache_path = base / c["proxy_space"]["shot"]
    cache = read(cache_path)
    inv = read(base / white["inventory_snapshot"])
    source_sha = digest(cache_path.parent / cache["blend"])
    if any(
        value != source_sha for value in (cache["blend_sha256"], white["source_sha256"], inv["source_sha256"])
    ):
        raise ObjectPromptError("逐物解释的编号字典与可见性取样须来自同一白模原件")
    start, end = inv["frame_start"], inv["frame_end"]
    if inv["sampled_frames"] != list(range(start, end + 1)):
        raise ObjectPromptError("请逐帧导出物件可见性，短暂入画的形体也须参与送拍核验")
    source_frames = (plan.get("frame_control") or {}).get("source_frames")
    if source_frames is not None and source_frames != end - start + 1:
        raise ObjectPromptError("物件取样没有覆盖导演稿登记的完整源帧")
    local_objects = {r["object"]: k for k, r in cache["by_id"].items() if r["scene"] == inv["scene"]}
    compare_ids(
        [o["name"] for o in inv["objects"] if o["type"] == "MESH"],
        local_objects,
        "取样可见性与本场景的实体网格不一致",
        ObjectPromptError,
    )
    vis = {}
    bounds = {}
    physical = cache["by_id"]
    actor_roots = {
        o["parent"] for o in inv["objects"]
        if o.get("parent") and o["name"] in local_objects
        and physical[local_objects[o["name"]]]["role"] == "actor"
    }
    child_props = {
        local_objects[o["name"]] for o in inv["objects"]
        if o.get("parent") in actor_roots and o["name"] in local_objects
        and physical[local_objects[o["name"]]]["role"] == "prop"
    }
    if child_props:
        physical = {key: {**physical[key], "actor_child": True} if key in child_props else physical[key]
                    for key in physical}
    for o in inv["objects"]:
        if o["name"] in local_objects:
            samples = {
                frame - start: (x / inv["sample_width"], y / inv["sample_height"])
                for frame, pixels, x, y in o["visible_samples"]
                if pixels > 0
            }
            if samples:
                key = local_objects[o["name"]]
                vis[key] = samples
                bounds[key] = {
                    frame - start: (top / inv["sample_height"], bottom / inv["sample_height"])
                    for frame, _, top, _, bottom in o.get("visible_bounds", [])
                }
    return physical, vis, end - start, bounds


def first_actor_cues(plan, geometry):
    """Use the first actually visible pixels, including an actor entering mid-shot."""
    physical, visible, _, bounds = geometry
    white = plan["director_contract"]["white_model"]
    owners, lines = set(), []
    for key in sorted(visible):
        mesh = physical[key]
        if mesh["role"] != "actor":
            continue
        owner = mesh["owner"]
        binding = white["screen_bindings"][key]
        if (mesh["shape"] not in {"box", "cylinder"} or owner in owners
                or binding["use"] != "cast" or binding["owner"] != owner or binding["shape"] != mesh["shape"]):
            raise ObjectPromptError(key + " 需要属于一位演员的一具简单几何占位")
        owners.add(owner)
        frame = min(visible[key])
        if frame not in bounds[key]:
            raise ObjectPromptError(f"{key} 缺少首次入画 F{frame:03d} 的轮廓上下沿")
        x, y = visible[key][frame]
        top, bottom = bounds[key][frame]
        refs = "、".join(binding["looks"])
        lines.append(f"F{frame:03d} {key} {SHAPES[mesh['shape']]} → {binding['target']}（{owner}，定妆{refs}），"
                     f"画面自左、自上({x:.1%},{y:.1%})，可见上下沿({top:.1%},{bottom:.1%})。"
                     "一名演员在此原位完整替换占位，几何体随之消隐。")
    return lines


def point_valid(xy):
    return (
        isinstance(xy, (list, tuple))
        and len(xy) == 2
        and all(type(v) in {float, int} and math.isfinite(v) and 0 <= v <= 1 for v in xy)
    )


def object_lines(white):
    rows = white.get("screen_bindings")
    if not rows:
        return []
    lines = [
        "白模视频逐物对应。坐标为该帧画面从左、从上量到形体内部的百分比。"
        "演员在标出的位置整件替换人体几何，每人只出现一次。视线标记在成片中消隐。"
    ]
    for key, row in rows.items():
        x, y = row["point"]
        looks = "".join("【" + ref + "】" for ref in row.get("looks", []))
        lines.append(
            f"{key} {SHAPES[row['shape']]} F{row['frame']:03d}({x:.0%},{y:.0%})"
            f" {MODES[row['use']]}：{row['target']}{looks}。{row.get('treatment', '')}".rstrip()
        )
    return lines


def performance_line(item):
    if "cue" not in item and "response" not in item:
        return ""
    if not all(substantive(item.get(k)) for k in ("cue", "response")):
        raise ObjectPromptError(f"{item['id']} 的这拍表演缺少触发或可见反应")
    return f" 触发：{item['cue']}。可见反应：{item['response']}。"


SCREEN_EVENTS = {"enter": "开始入画", "leave": "最后可见", "visible": "仍在画内"}


def screen_event_line(event):
    if not isinstance(event, dict) or not isinstance(event.get("mesh"), str) or not event["mesh"].strip():
        raise ObjectPromptError("出入画提示须引用一个几何编号")
    frame, point, kind = event.get("frame"), event.get("point"), event.get("event")
    if type(frame) is not int or not point_valid(point) or not isinstance(kind, str) or kind not in SCREEN_EVENTS:
        raise ObjectPromptError(f"{event['mesh']} 缺少有效的帧号、画面落点或出入画事件")
    return f"F{frame:03d} {event['mesh']}{SCREEN_EVENTS[kind]}（画宽{point[0]:.0%}、画高{point[1]:.0%}）。"


def verify_objects(plan, geometry):
    white = plan["director_contract"]["white_model"]
    physical, visible, last_frame, _ = geometry
    rows = white.get("screen_bindings") or {}
    actors = {key: physical[key]["owner"] for key in visible if physical[key]["role"] == "actor"}
    if not rows:
        raise ObjectPromptError(
            "缺少白模视频实拍形体、画面落点与原位替换说明。可见人体编号：" + "、".join(sorted(actors))
        )
    compare_ids(rows, visible, "每一件实际入画几何须有一条逐物说明", ObjectPromptError)
    labels = {e["id"]: e["represents"] for e in white["entries"]}
    declared = {r["id"]: r for r in plan["references"]}
    all_cast = {r["owner"] for r in physical.values() if r["role"] == "actor"}
    for key, row in rows.items():
        source = physical[key]
        owner = source["owner"]
        if row.get("owner") != owner or row.get("shape") != source["shape"] or row["shape"] not in SHAPES:
            raise ObjectPromptError(f"{key} 形体或所指编号与 Blender 不符，应为 {owner}/{source['shape']}")
        frame = row.get("frame")
        xy = row.get("point")
        if (
            type(frame) is not int
            or frame not in visible[key]
            or not point_valid(xy)
            or max(abs(a - b) for a, b in zip(xy, visible[key][frame])) > 0.006
        ):
            raise ObjectPromptError(f"{key} 的帧和画面定位与同机位实际轮廓不符")
        mode = row.get("use")
        target = row.get("target")
        if not substantive(target) or target not in source["meaning"] and target != labels[owner]:
            raise ObjectPromptError(f"{key} 的所指实物与原件含义或登记角色不符")
        if key in actors:
            if mode != "cast" or target != labels[owner]:
                raise ObjectPromptError(f"{key} 应原位替换为一名 {labels[owner]}")
            looks = row.get("looks") or []
            identity = plan.get("identity_map", {}).get(owner)
            if identity:
                compare_ids(looks, identity, key + " 须绑定此演员的定妆素材", ObjectPromptError)
            elif not looks:
                raise ObjectPromptError(f"{key} 群演缺少对应外观来源")
            allowed_roles = {"identity"} if identity else {"scene", "identity", "extra"}
            for ref in looks:
                if (
                    ref not in declared
                    or declared[ref]["kind"] != "image"
                    or declared[ref]["role"] not in allowed_roles
                ):
                    raise ObjectPromptError(f"{key} 引用了不适用的外观素材 {ref}")
        elif owner in all_cast or (mode in {"body_part", "guide"} and source.get("actor_child")):
            if mode not in {"body_part", "guide"} or not substantive(row.get("treatment")):
                raise ObjectPromptError(f"{key} 须说明身体部件如何归入 {owner}，或方向标记如何消隐")
        elif mode != ("prop" if source["role"] == "prop" else "set"):
            raise ObjectPromptError(f"{key} 须区分场景和独立实物")
    fps = plan["fps"]
    segments = plan["segments"]
    windows = [(round(seg["start"] * fps), round(seg["end"] * fps) - 1) for seg in segments]
    beats = white["beats"]
    if len(beats) != len(windows):
        raise ObjectPromptError("白模分拍须逐段覆盖实际导演稿")
    frames_by_owner = {}
    for mesh, samples in visible.items():
        frames_by_owner.setdefault(physical[mesh]["owner"], set()).update(samples)
    performances = 0
    verified_events = set()
    for i, ((first, last), beat) in enumerate(zip(windows, beats)):
        bounds = re.fullmatch(r"F(\d+)\s*[-–—]\s*F?(\d+)", beat["key"])
        if not bounds or tuple(map(int, bounds.groups())) != (first, last):
            raise ObjectPromptError(f"第 {i + 1} 拍的白模帧窗与导演稿时间不同")
        stop = max(last, last_frame) if i == len(windows) - 1 else last
        items = {item["id"]: item for item in beat["items"]}
        for owner in items:
            if not any(first <= f <= stop for f in frames_by_owner.get(owner, ())):
                raise ObjectPromptError(f"{beat['key']} 的 {owner} 整拍在画外，不能写成本拍可见动作或地标。")
        for event in beat.get("screen_events", []):
            screen_event_line(event)
            mesh, frame, kind = event["mesh"], event["frame"], event["event"]
            samples = visible.get(mesh, {})
            if not first <= frame <= stop or frame not in samples:
                raise ObjectPromptError(f"{beat['key']} 的 {mesh} 在 F{frame:03d} 没有本拍可见轮廓")
            if (kind == "enter" and frame - 1 in samples) or (kind == "leave" and frame + 1 in samples):
                raise ObjectPromptError(f"{mesh} F{frame:03d} 与白模实际出入画边界不同")
            if max(abs(a - b) for a, b in zip(event["point"], samples[frame])) > .006:
                raise ObjectPromptError(f"{mesh} F{frame:03d} 的画面落点与白模同帧不同")
            verified_events.add((mesh, frame, kind))
        for key, who in actors.items():
            if not any(first <= f <= stop for f in visible[key]):
                continue
            item = items.get(who, {})
            parts = [item.get(k) for k in ("cue", "action", "response")]
            if not all(substantive(t) for t in parts) or len(set(parts)) != 3:
                raise ObjectPromptError(
                    f"{beat['key']} {key}（{labels[who]}）入画，须写触发、具体动作和可见反应"
                )
            performances += 1
    if white.get("prompt_mode") == "previs_led":
        from previs_direction import check_windows
        actors_by_owner = {}
        for mesh, owner in actors.items():
            actors_by_owner.setdefault(owner, set()).update(visible[mesh])
        check_windows(white, actors_by_owner, verified_events, windows[-1][1])
    return {
        "visible_meshes": len(rows),
        "registered_meshes": len(physical),
        "visible_actors": len(actors),
        "actor_beats": performances,
        "source_frames": last_frame + 1,
        "screen_events": len(verified_events),
    }


def reference_lines(white):
    out = []
    for ref, link in white.get("scene_registration", {}).items():
        for a in link["landmarks"]:
            if not point_valid(a.get("photo_xy")) or not point_valid(a.get("white_xy")):
                raise ReferenceMatchError(f"{ref}/{a['id']} 缺少原照片与同机位白模成对的画面落点")
        if white.get("prompt_mode") == "previs_led":
            from previs_direction import photo_line
            out.append(photo_line(ref, white, link))
            continue
        anchors = "；".join(
            f"{a['id']} {a['feature']}在照片({a['photo_xy'][0]:.0%},{a['photo_xy'][1]:.0%})，"
            f"对应白模({a['white_xy'][0]:.0%},{a['white_xy'][1]:.0%})"
            for a in link["landmarks"]
        )
        out.append(
            f"【{ref}】与【{white['reference']}】F{link['frame']:03d} 同机位。"
            f"按照片与白模逐个对位：{anchors}。景深和遮挡随原机位移动。"
        )
    return out


def reference_brief(plan, geometry, ref):
    """Compose the numbered constraints to give the image maker before a new photo exists."""
    white = plan["director_contract"]["white_model"]
    entry = white["scene_registration"][ref]
    frame = entry["frame"]
    physical, visible, _, bounds = geometry
    actors = sorted(
        key for key, frames in visible.items() if frame in frames and physical[key]["role"] == "actor"
    )
    fixed = plan["director_contract"]["reference_roles"][ref].get("composition_landmarks", [])
    beat = next(
        (
            b
            for seg, b in zip(plan["segments"], white["beats"])
            if round(seg["start"] * plan["fps"]) <= frame < round(seg["end"] * plan["fps"])
        ),
        white["beats"][-1],
    )
    actions = {item["id"]: item["action"] for item in beat["items"]}
    rows = {}
    for key in [*actors, *fixed]:
        if key not in visible or frame not in visible[key]:
            raise ReferenceMatchError(f"{ref} F{frame:03d} 的制图依据中找不到 {key}")
        binding = white["screen_bindings"][key]
        x, y = visible[key][frame]
        line = f"{key} {SHAPES[binding['shape']]} → {binding['target']}，白模内点({x:.1%},{y:.1%})"
        if key in actors:
            if frame not in bounds[key]:
                raise ReferenceMatchError(f"{ref}/{key} 缺少制图所需的白模可见上下沿")
            top, bottom = bounds[key][frame]
            line += f"，可见上下沿({top:.1%},{bottom:.1%})"
            identity = plan.get("identity_map", {}).get(physical[key]["owner"], [])
            if identity:
                line += "，定妆" + "、".join(identity)
            line += "，本拍" + actions[physical[key]["owner"]].rstrip("。")
        rows[key] = line + "。"
    if not rows:
        raise ReferenceMatchError(f"{ref} 的制图依据没有入画人物或构图地标")
    header = (
        f"以【{white['reference']}】F{frame:03d} 的实际摄影机画面为构图底片制作【{ref}】。"
        "以下位置按画面从左、从上计算。就地把人体占位换成一位真人，保留白模中先后遮挡与可见身高。"
        "把固定地标按相同位置和尺度拍成实景，让真人在该位置进行本拍动作。成图去掉编号与辅助线。"
    )
    return header, rows


def check_brief_text(ref, rows, prompt):
    missing = [key for key, line in rows.items() if line not in prompt]
    if missing:
        raise ReferenceMatchError(
            f"{ref} 的实际制图词没有写全同一行的编号、所指与白模实测位置：" + "、".join(missing)
        )
    return len(rows)


def verify_creation_prompts(plan, base, geometry):
    results = {}
    white = plan["director_contract"]["white_model"]
    for ref, entry in white.get("scene_registration", {}).items():
        if entry.get("basis") != "generated_from_previs":
            continue
        if not entry.get("creation_receipt"):
            raise ReferenceMatchError(ref + " 缺少实际制图提示词的回执")
        evidence = read(base / entry["creation_receipt"])
        _, rows = reference_brief(plan, geometry, ref)
        results[ref] = check_brief_text(ref, rows, evidence.get("prompt", ""))
    return results


def brief_command(args):
    path = Path(args.plan).resolve(strict=True)
    plan = read(path)
    out = Path(args.out).resolve()
    if out == path:
        raise ValueError("请将制图提示词写入独立文件")
    geometry = load_geometry(plan, path.parent)
    verify_objects(plan, geometry)
    header, rows = reference_brief(plan, geometry, args.reference)
    out.write_text("\n".join([header, *rows.values()]) + "\n", encoding="utf-8")
    print(f"{args.reference} 已编译 {len(rows)} 项同机位制图对应")


def verify_creation(entry, base, ref, plate, photo):
    from PIL import Image
    import numpy as np

    path = (base / entry["creation_receipt"]).resolve()
    evidence = read(path)
    if not evidence.get("operation") or evidence.get("mode") != "generated_from_previs":
        raise ReferenceMatchError(ref + " 缺少实际制图调用的输入输出回执")

    instructions = evidence.get("prompt", "")
    if not instructions or hashlib.sha256(instructions.encode()).hexdigest() != evidence.get("prompt_sha256"):
        raise ReferenceMatchError(ref + " 缺少可核对的实际制图提示词")
    for term in entry.get("retired_reference_terms", []):
        if not substantive(term):
            raise ReferenceMatchError(ref + " 的历史错词记录含有空项")
        if term.casefold() in instructions.casefold():
            raise ReferenceMatchError(ref + " 的实际制图提示词仍含已撤回的布局指令：" + term)

    def original(record):
        file = (path.parent / record["path"]).resolve(strict=True)
        if digest(file) != record["sha256"]:
            raise ReferenceMatchError(ref + " 制图调用的原件指纹不符：" + file.name)
        return file

    inputs = [original(i) for i in evidence["inputs"]]
    if not any(digest(i) == digest(plate) for i in inputs):
        raise ReferenceMatchError(ref + " 的真实制图输入中没有本机位的白模底片")
    output = original(evidence["output"])
    with Image.open(output) as raw, Image.open(photo) as final:
        original_pixels = raw.convert("RGB")
        if original_pixels.size != final.size:
            if evidence.get("normalization") != "rgb_lanczos_resize":
                raise ReferenceMatchError(ref + " 的制图原图需要登记实际导出变换")
            original_pixels = original_pixels.resize(final.size, Image.Resampling.LANCZOS)
        error = np.abs(np.asarray(original_pixels, dtype=np.int16) - np.asarray(final.convert("RGB"))).mean()
        if error > 1.0:
            raise ReferenceMatchError(ref + " 的实际送拍图片与制图输出不一致")
    return evidence["operation"]


def verify_photo(plan, base, geometry):
    from PIL import Image
    import cv2
    import numpy as np

    white = plan["director_contract"]["white_model"]
    refs = {r["id"]: r for r in plan["references"]}
    bindings = white.get("scene_registration") or {}
    compare_ids(
        bindings, [r["id"] for r in scene_refs(plan)], "场景参考缺少同机位制图与地标对应", ReferenceMatchError
    )
    physical, visible, _, bounds = geometry
    video = refs[white["reference"]]
    results = {}
    for ref, entry in bindings.items():
        scene = refs[ref]
        file = base / scene["path"]
        source = base / video["path"]
        plate = base / entry["plate"]
        if (
            entry.get("video_sha256") != digest(source)
            or entry["video_sha256"] != video.get("sha256")
            or entry.get("reference_sha256") != digest(file)
            or entry["reference_sha256"] != scene.get("sha256")
            or entry.get("source_frame_sha256") != digest(plate)
        ):
            raise ReferenceMatchError(f"{ref} 的制图底片、当前白模视频或实际参考图指纹不匹配")
        basis = entry.get("basis")
        if basis not in {"generated_from_previs", "surveyed_location"}:
            raise ReferenceMatchError(ref + " 须说明原照片用于搭景，或据白模当帧制图")
        declared_origin = white["image_sources"][ref].get("layout_origin")
        if basis != declared_origin:
            raise ReferenceMatchError(ref + " 的构图来源与原图登记不同")
        generated = (scene.get("provenance") or {}).get(
            "kind"
        ) == "camera_matched_generation" or basis == "generated_from_previs"
        if generated and not entry.get("creation_receipt"):
            raise ReferenceMatchError(ref + " 须提供制图调用回执，以确认白模原帧实际进入了生成")
        creation = verify_creation(entry, base, ref, plate, file) if entry.get("creation_receipt") else None
        if digest(file) == digest(plate):
            raise ReferenceMatchError(ref + " 的摄影外观输入不能是白模制图底片本身")
        f = entry.get("frame")
        cap = cv2.VideoCapture(str(source))
        try:
            if type(f) is not int or not 0 <= f < int(cap.get(cv2.CAP_PROP_FRAME_COUNT)):
                raise ReferenceMatchError(f"{ref} 指向白模以外的制图帧")
            cap.set(cv2.CAP_PROP_POS_FRAMES, f)
            ok, bgr = cap.read()
        finally:
            cap.release()
        with Image.open(plate) as im:
            base_pixels = np.asarray(im.convert("RGB"))
        with Image.open(file) as im:
            photo_size = im.size
        if not ok or base_pixels.shape != bgr.shape or photo_size != tuple(bgr.shape[1::-1]):
            raise ReferenceMatchError(f"{ref} 的照片、制图帧和预演机幅不一致")
        mae = float(np.abs(base_pixels.astype(np.int16) - cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)).mean())
        if mae > 1.0:
            raise ReferenceMatchError(f"{ref} 的制图底片与当前视频实际 F{f:03d} 不同")
        anchors = entry.get("landmarks") or []
        ids = [a["id"] for a in anchors]
        in_frame = {k for k, samples in visible.items() if f in samples}
        appearing_actors = {k for k in in_frame if physical[k]["role"] == "actor"}
        if len(ids) != len(set(ids)) or (in_frame and not anchors):
            raise ReferenceMatchError(f"{ref} 缺少不同实物的对位或重复使用同一编号")
        missing = appearing_actors - set(ids)
        if missing:
            raise ReferenceMatchError(f"{ref} F{f:03d} 缺少可见人物的照片对应：" + "、".join(sorted(missing)))
        cast_owners = {p["owner"] for p in physical.values() if p["role"] == "actor"}
        set_pieces = {
            k for k in in_frame if physical[k]["owner"] not in cast_owners and physical[k]["role"] != "prop"
        }
        layout = plan["director_contract"].get("reference_roles", {}).get(ref, {})
        required = set(layout.get("composition_landmarks", []))
        if set_pieces and not (required & set_pieces):
            raise ReferenceMatchError(f"{ref} 的构图职责须登记实际用来定位的布景编号")
        missing = required - (set(ids) & in_frame)
        if missing:
            raise ReferenceMatchError(f"{ref} 缺少构图职责指定的同帧地标：" + "、".join(sorted(missing)))
        limit = entry.get("tolerance_xy")
        scale = entry.get("height_tolerance_ratio")
        if not point_valid(limit) or min(limit) <= 0 or max(limit) >= 1:
            raise ReferenceMatchError(f"{ref} 须登记这次审阅按横、纵画幅分开测量的位置容差")
        if appearing_actors and (type(scale) not in {float, int} or not 0 < scale < 1):
            raise ReferenceMatchError(f"{ref} 须登记这次审阅对可见身高的相对容差")
        faults, offsets = [], {}
        for a in anchors:
            key = a["id"]
            xy = a.get("photo_xy")
            if key not in in_frame or not point_valid(xy) or not substantive(a.get("feature")):
                raise ReferenceMatchError(f"{ref} 的 {key} 缺少同帧可见轮廓、实景落点或辨认依据")
            target = a.get("white_xy")
            if not point_valid(target) or max(abs(v - g) for v, g in zip(target, visible[key][f])) > 0.006:
                raise ReferenceMatchError(f"{ref}/{key} 提示词的白模落点与同机位实测轮廓不符")
            dx, dy = [v - g for g, v in zip(visible[key][f], xy)]
            offsets[key] = {"interior_delta_px": [round(dx * photo_size[0], 1), round(dy * photo_size[1], 1)]}
            if abs(dx) > limit[0] or abs(dy) > limit[1]:
                faults.append(f"{key} 落点偏移({dx:+.1%},{dy:+.1%})")
            if key in appearing_actors:
                extent = a.get("photo_y_extent")
                if not point_valid(extent) or extent[0] >= extent[1] or f not in bounds[key]:
                    raise ReferenceMatchError(f"{ref}/{key} 须从原照片读出可见上下边界，并重导此帧独立轮廓")
                top, bottom = bounds[key][f]
                measured = extent[1] - extent[0]
                native = bottom - top
                offsets[key]["top_bottom_delta_px"] = [round((extent[0]-top)*photo_size[1], 1),
                                                        round((extent[1]-bottom)*photo_size[1], 1)]
                if abs(measured - native) > scale * native or max(abs(extent[0]-top), abs(extent[1]-bottom)) > limit[1]:
                    faults.append(
                        f"{key} 可见身高 {measured:.1%}/{native:.1%}、下沿偏移 {extent[1] - bottom:+.1%}"
                    )
        actor_points = {a["id"]: a["photo_xy"] for a in anchors if a["id"] in appearing_actors}
        ordered = sorted(actor_points, key=lambda k: visible[k][f][0])
        for left, right in zip(ordered, ordered[1:]):
            if (
                visible[right][f][0] - visible[left][f][0] > 2 * limit[0]
                and actor_points[left][0] >= actor_points[right][0]
            ):
                faults.append(f"{left}、{right} 两人的左右次序颠倒")
        if faults:
            raise ReferenceMatchError(f"{ref} F{f:03d} 实景与白模不合：" + "；".join(faults))
        results[ref] = {
            "frame": f,
            "anchors": ids,
            "decoded_plate_mae": round(mae, 4),
            "measured_offsets_px": offsets,
            "creation_operation": creation,
        }
    return results


def check_chip(rid, node, params, prompt):
    chip = re.search(
        r"^【" + re.escape(rid) + r"】[ \t：:]*(?:\{\{(Node|Mixed|Image|Video) ([^}]+)\}\})",
        prompt,
        re.M,
    )
    if not chip:
        raise ReferenceMatchError(f"{rid} 的实际提示词没有绑定该素材的标记")
    kind, value = chip.groups()
    if kind == "Node":
        resolved = value
    else:
        order = params.get(kind.lower() + "ListOrder")
        if order is None and kind != "Mixed":
            order = [r["nodeId"] for r in params.get(kind.lower() + "List", [])]
        if not order or not value.isdecimal() or not 1 <= int(value) <= len(order):
            raise ReferenceMatchError(f"{rid} 的画布素材槽顺序无法回读")
        resolved = order[int(value) - 1]
    if resolved != node:
        raise ReferenceMatchError(f"{rid} 正文实际引用的素材槽属于另一份素材")


def verify_image_slots(plan, snapshot, base, prompt=None):
    white = plan["director_contract"]["white_model"]
    evidence = white.get("image_sources") or {}
    refs = {r["id"]: r for r in plan["references"] if r["kind"] == "image"}
    compare_ids(evidence, refs, "每张实发图片须逐项登记来源和用途", ReferenceMatchError)
    if not refs:
        return 0
    if not white.get("image_source_receipt"):
        raise ReferenceMatchError("缺少独立的图片原件回执，不能仅凭导演稿自证图像身份")
    originals = read(Path(base) / white["image_source_receipt"])
    params = snapshot.get("node", snapshot)["data"]["params"] if snapshot else {}
    layout_ids = {r["id"] for r in scene_refs(plan)}
    if snapshot and layout_ids:
        video = next(r for r in plan["references"] if r["id"] == white["reference"])
        clip = next((r for r in params.get("videoList", []) if r.get("nodeId") == video["node"]), None)
        if not clip:
            raise ReferenceMatchError("实际视频栏没有与场景参考图配对的白模视频")
        if prompt is not None:
            check_chip(white["reference"], video["node"], params, prompt)
        receipt = (plan["director_contract"].get("appearance_retake") or {}).get("upload_receipt")
        if receipt:
            origin = read(Path(base) / receipt)
            if origin.get("sha256") != video.get("sha256") or media_key(origin.get("url")) != media_key(
                clip.get("url")
            ):
                raise ReferenceMatchError("与场景参考图配对的实际白模视频已换源")
    actual = {x.get("nodeId"): x for x in params.get("imageList", []) if isinstance(x, dict)}
    owners = {rid: who for who, images in plan.get("identity_map", {}).items() for rid in images}
    identity_slots = [rid for ids in plan.get("identity_map", {}).values() for rid in ids]
    if len(identity_slots) != len(set(identity_slots)):
        raise ReferenceMatchError("同一张专属人物图被分配给多名演员")
    for rid, ref in refs.items():
        e = evidence[rid]
        source = originals.get(ref.get("node"), {})
        fields = ["node", "sha256", "media_key", "role"]
        if e.get("role") == "identity":
            fields.extend(["owner", "identity_view"])
        if rid in layout_ids:
            fields.append("layout_origin")
        if "asset_id" in source:
            fields.append("asset_id")
        if not re.fullmatch("[0-9a-f]{64}", str(source.get("sha256", ""))):
            raise ReferenceMatchError(f"{rid} 缺少实物图片摘要")
        if any(k not in source or source[k] != e.get(k) for k in fields):
            raise ReferenceMatchError(f"{rid} 的图像、用途、演员或定妆视图与独立的已选原件不一致")
        if e.get("node") != ref.get("node") or e.get("role") != ref["role"] or not e.get("media_key"):
            raise ReferenceMatchError(f"{rid} 的画布原件或用途与导演稿不同")
        if ref["role"] == "identity" and (not owners.get(rid) or e.get("owner") != owners[rid]):
            raise ReferenceMatchError(f"{rid} 的定妆所属演员与角色映射不同")
        if ref.get("sha256") and e.get("sha256") != ref["sha256"]:
            raise ReferenceMatchError(f"{rid} 绑定的图片原件与本地选图指纹不符")
        if ref.get("path") and digest(Path(base) / ref["path"]) != e["sha256"]:
            raise ReferenceMatchError(f"{rid} 实际本地选图与画布已选原件指纹不符")
        if snapshot:
            row = actual.get(e["node"], {})
            key = media_key(row.get("url"))
            if (
                row.get("resourceId")
                and source.get("resource_id")
                and row["resourceId"] != source["resource_id"]
            ):
                raise ReferenceMatchError(f"{rid} 实际资源编号不同")
            if prompt is not None:
                check_chip(rid, e["node"], params, prompt)
            matching_file = bool(key and list(key) == e["media_key"])
            # LibTV sends an assetId for a cast asset, while a canvas scene upload can retain only its original URL.
            compare_asset = row.get("assetId") or (ref["role"] == "identity" and e.get("asset_id"))
            if not matching_file or compare_asset and row.get("assetId") != e.get("asset_id"):
                raise ReferenceMatchError(f"{rid} 画布实际图片已缺失或换源，请重新核对该角色或布景")
    return len(refs)


def check_prompt_objects(white, prompt, actor_cues=()):
    from white_model_contract import _sentence
    if white.get("prompt_mode") == "previs_led":
        from previs_direction import legend, window_line, AUTHORITY, PERFORMANCE
        actual = set(prompt.splitlines())
        for line in [*actor_cues, AUTHORITY, PERFORMANCE, *legend(white), *(window_line(w) for w in white["performance_windows"])]:
            if line not in actual:
                raise ObjectPromptError("白模主导实发稿缺少占位或当拍表演：" + line[:96])
        return

    for line in object_lines(white):
        if line not in prompt:
            raise ObjectPromptError("实际送拍词未包含逐物对应：" + line[:105])
    lines = prompt.splitlines()
    for beat in white["beats"]:
        section = next((line for line in lines if line.startswith(beat["key"] + " 本拍白模约束")), "")
        for item in beat["items"]:
            perf = performance_line(item)
            if item["id"] + "：" + _sentence(item["action"]) + perf not in section:
                raise ObjectPromptError(f"实际送拍词在 {beat['key']} 缺少 {item['id']} 的动作与可见反应")
        for event in beat.get("screen_events", []):
            if screen_event_line(event) not in section:
                raise ObjectPromptError(f"实际送拍词在 {beat['key']} 缺少 {event['mesh']} 的同帧出入画提示")


def audit(plan, base, snapshot=None, prompt=None):
    from acting_evidence import ActingError, verify as check_acting
    from director_contract import project_context
    if not applies(plan):
        return {}
    try:
        geometry = load_geometry(plan, Path(base))
    except (ValueError, OSError, TypeError, KeyError, IndexError) as exc:
        return {
            err.rule: {"status": "blocked", "reason": f"白模原件或逐帧取样无法核对。{exc}"}
            for err in (ObjectPromptError, ReferenceMatchError)
        }
    white = plan["director_contract"]["white_model"]

    def objects():
        facts = verify_objects(plan, geometry)
        if prompt is not None:
            cues = first_actor_cues(plan, geometry) if white.get("prompt_mode") == "previs_led" else []
            check_prompt_objects(white, prompt, cues)
            facts["first_actor_cues"] = cues
        return facts

    def references():
        from scene_openings import check_cardinality, reviewed_sources
        policy = check_cardinality(plan, Path(base))
        images = verify_image_slots(plan, snapshot, base, prompt)
        errors = []
        try:
            photos = verify_photo(plan, Path(base), geometry)
            if policy and policy["new_scene"]:
                reviewed_sources(plan, Path(base), geometry, photos)
        except ReferenceMatchError as exc:
            errors.append(str(exc))
        try:
            briefs = verify_creation_prompts(plan, Path(base), geometry)
        except ReferenceMatchError as exc:
            errors.append(str(exc))
        if errors:
            raise ReferenceMatchError("。".join(errors))
        if prompt is not None:
            for line in reference_lines(white):
                if line not in prompt:
                    raise ReferenceMatchError("实际送拍词未包含同机位参考关系：" + line[:100])
        return {"scene_images": photos, "bound_images": images, "creation_prompt_rows": briefs}

    result = {}
    checks = [(ObjectPromptError, objects), (ReferenceMatchError, references)]
    import previs_authority, previs_direction
    formal = 'series_review' in project_context(base)[0]
    compact = previs_direction.selected(plan)
    if compact:
        checks.append((previs_authority.CameraPromptError, lambda: previs_authority.verify(plan,prompt if prompt is not None else previs_direction.render(plan))))
    if formal or compact or 'acting_evidence' in white:
        checks.append((ActingError, lambda: check_acting(plan, geometry, required=(formal or compact))))
    for error, check in checks:
        try:
            result[error.rule] = {"status": "pass", **check()}
        except (ValueError, OSError, TypeError, KeyError, IndexError) as exc:
            result[error.rule] = {"status": "blocked", "reason": str(exc)}
    return result


def verify(plan, base, snapshot=None, prompt=None):
    from acting_evidence import ActingError
    result = audit(plan, base, snapshot, prompt)
    from previs_authority import CameraPromptError
    for error in (ObjectPromptError, ReferenceMatchError, CameraPromptError, ActingError):
        item = result.get(error.rule, {})
        if item.get("status") == "blocked":
            raise error(item["reason"])
    return result or None


def command(args):
    from director_contract import render_prompt
    from shot_preflight import save_receipt

    path = Path(args.plan).resolve(strict=True)
    out = Path(args.out).resolve()
    snap = Path(args.node_readback).resolve(strict=True) if args.node_readback else None
    if out in (path, snap):
        raise ValueError("请把核验结果写入独立文件")
    plan = read(path)
    data = read(snap) if snap else None
    try:
        prompt = data.get("node", data)["data"]["params"]["prompt"] if data else render_prompt(plan, path.parent)
    except (ObjectPromptError, ReferenceMatchError) as exc:
        facts = audit(plan, path.parent, data)
        facts[exc.rule] = {"status": "blocked", "reason": str(exc)}
    else:
        facts = audit(plan, path.parent, data, prompt)
    blocked = any(v["status"] != "pass" for v in facts.values())
    status = ("blocked" if blocked else "pass") if facts else "not_applicable"
    save_receipt(out, {"shot": plan["shot_id"], "status": status, "rules": facts})
    for key, v in facts.items():
        print(key, v["status"], v.get("reason", ""))
    if blocked:
        raise SystemExit(1)
