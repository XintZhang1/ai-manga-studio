"""Number the visible Blender stand-ins and use their same directions in the shot prompt."""
from collections import deque
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import film_layout
import film_plate


LEGACY_INSTRUCTION = ("图中编号与引线属于导演标记，成片中全部消隐。每个人物编号只由对应定妆的同一位演员出演一次，"
               "在标记处演出，远近景保持同一个人。道具和布景换成真实材质。保留站位、接触和动作先后，"
               "由演员自然处理步态、呼吸、力度与反应。")
INSTRUCTION = ("图中编号与引线属于导演标记，成片中全部消隐。每个人物编号由对应定妆的同一位演员出演一次。"
               "编号确定位置、作用和接触。生成模型自行设计并渲染场景与道具的外形。演员自然处理步态、呼吸和力度。")
EMPTY_FRAME = "本参考是无人无物的空镜，保留原机位与空白空间。"
CROWD_INSTRUCTION = ("主角按各自定妆参演，群演按各自编号的身份、身形与衣着出场。同一编号跨图始终是一个人，"
                     "每人依自己的目光、任务和节奏行动。图中引线落点表示实际位置，成片清除数字、引线及占位外形。"
                     "保留走向、承重、接触与先后，让真人自然处理反应、步幅、停顿和呼吸。")
KINDS = {"cast": "演员", "extra": "群演", "prop": "道具", "set": "布景", "animal": "动物"}
CODE = re.compile(r"[A-Z]+[0-9]+\Z")


def prompt_lines(entries, *, white_model=None):
    instruction = (CROWD_INSTRUCTION if any(row["kind"] == "extra" for row in entries) else INSTRUCTION)
    lines = [instruction if entries else EMPTY_FRAME]
    definitions = {}
    for row in entries:
        code = row["id"]
        if not CODE.fullmatch(code) or code in definitions or row.get("kind") not in KINDS:
            raise ValueError(f"占位物编号重复或类型无效：{code}")
        fields = [row.get(k) for k in ("name", "role", "action")]
        if not all(isinstance(field, str) and field.strip() for field in fields):
            raise ValueError(f"{code} 缺少名称、功能或本镜动作。")
        name, role, action = fields
        definitions[code] = f"〔{code}〕{KINDS[row['kind']]}·{name}。{role}。{action}。"
    if white_model is None:
        return lines + list(definitions.values())
    from white_model_contract import compile_white_model_contract
    white = compile_white_model_contract(white_model, board_prefixes=definitions)
    for entry in white_model["entries"]:
        if entry["id"] in definitions:
            if entry.get("scope") == "offshot":
                raise ValueError(f"{entry['id']} 出现在编号图里，却被白模登记为本镜画外。")
            del definitions[entry["id"]]
    lines.extend(definitions.values())
    lines.extend(white["global_text"].splitlines())
    return lines


def native(master, shot_id, frame_index, directory, rehearsal):
    """Render flat object IDs before removing any actors. Zero marks the background."""
    import bpy

    layout = film_layout.read(master)
    shot = next(r for r in layout["shots"] if r["id"] == shot_id)
    scene = bpy.data.scenes[layout["scene"]]
    bpy.context.window.scene = scene
    scene.frame_set(shot["frames"][0] + frame_index)
    if scene.camera.name != shot["camera"]:
        raise ValueError("排演机位与镜头索引不一致")
    render = scene.render
    render.resolution_percentage = 100
    render.use_sequencer = render.use_compositing = render.use_stamp = False
    fmt = render.image_settings
    if hasattr(fmt, "media_type"):
        fmt.media_type = "IMAGE"
    fmt.file_format, fmt.color_mode, fmt.color_depth = "PNG", "RGBA", "8"
    if rehearsal:
        render.filepath = str(directory / "rehearsal.png")
        bpy.ops.render.render(write_still=True, scene=scene.name)
    render.engine = "BLENDER_WORKBENCH"
    render.film_transparent = True
    render.dither_intensity = 0
    scene.display.render_aa = "OFF"
    shading = scene.display.shading
    shading.light, shading.color_type = "FLAT", "OBJECT"
    shading.show_shadows = shading.show_cavity = shading.show_specular_highlight = False
    shading.show_object_outline = shading.show_xray = False
    shading.background_type = "VIEWPORT"
    shading.background_color = (0, 0, 0)
    scene.view_settings.view_transform = "Raw"
    scene.view_settings.look = "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0, 1
    surfaces = [obj for obj in scene.objects if obj.type in {"MESH", "CURVE", "SURFACE", "META", "FONT", "VOLUME", "CURVES", "POINTCLOUD", "GREASEPENCIL"}]
    if len(surfaces) >= 32**3:
        raise ValueError("当前对象遮罩最多支持 32767 个可渲染物件")
    names = {}
    for n, obj in enumerate(surfaces, 1):
        rgb = tuple(8 * ((n >> bits) & 31) + 4 for bits in (10, 5, 0))
        obj.color = tuple(v / 255 for v in rgb) + (1.0,)
        family = {}
        pending = deque([(obj, 0)])
        while pending:
            member, depth = pending.popleft()
            if member.name in family:
                continue
            family[member.name] = depth
            if member.parent:
                pending.append((member.parent, depth+1))
            pending.extend((c.target,depth+1) for c in member.constraints if getattr(c, "target", None))
        shared_collection = set(obj.users_collection)
        same_collection = [name for name in family if shared_collection.intersection(bpy.data.objects[name].users_collection)]
        named = []
        for name, depth in family.items():
            member = bpy.data.objects[name]
            prefix = re.match(r"^([A-Z]+[0-9]+)\s*[|｜]", name)
            code = member.get("blocking_id") or (prefix.group(1) if prefix else None)
            if code:
                named.append((depth, code))
        nearest = min((depth for depth,_ in named), default=None)
        names[str(n)] = {"name": obj.name, "family": family, "same_collection": same_collection,
                         "declared": sorted({code for depth,code in named if depth == nearest})}
    render.filepath = str(directory / "ids.png")
    bpy.ops.render.render(write_still=True, scene=scene.name)
    (directory / "surfaces.json").write_text(json.dumps(names, ensure_ascii=False), encoding="utf8")


def decode_masks(directory):
    import numpy as np
    from PIL import Image

    raw = np.asarray(Image.open(directory / "ids.png").convert("RGBA")).astype(np.int32)
    rgb = raw[:, :, :3] // 8
    encoded = (rgb[:, :, 0] << 10) | (rgb[:, :, 1] << 5) | rgb[:, :, 2]
    encoded[raw[:, :, 3] == 0] = 0
    return encoded, film_layout.read(directory / "surfaces.json")


def visible_groups(directory, registry, decoded=None):
    import numpy as np

    mask, surfaces = decoded if decoded is not None else decode_masks(directory)
    owners = np.zeros(32**3, dtype=np.uint16)
    unmatched = []
    for number in np.unique(mask):
        if not number:
            continue
        if str(number) not in surfaces:
            raise ValueError("Blender 物体遮罩颜色无法辨认，请检查色彩管理与渲染设置。")
        part = surfaces[str(number)]
        owners_by_depth = {}
        for index, row in enumerate(registry.values(), 1):
            # An attached item in its own collection needs an explicit identity. A sleeve in the
            # actor's rig can inherit the actor's ID. An independent cloth in their hand cannot.
            roots = (root for root in row.get("roots", ()) if row["kind"] not in {"cast", "extra"} or root in part["same_collection"])
            depths = [part["family"][root] for root in roots if root in part["family"]]
            if any(fnmatch.fnmatchcase(part["name"], p) for p in row.get("objects", ())):
                depths.append(0)
            if depths:
                owners_by_depth.setdefault(min(depths), []).append(index)
        matches = owners_by_depth[min(owners_by_depth)] if owners_by_depth else []
        if part["declared"]:
            keys = list(registry)
            matches = [i for i in matches if part["declared"] == [keys[i-1]]]
        if len(matches) != 1:
            unmatched.append(part["name"] + ("（撞号）" if matches else ""))
        else:
            owners[number] = matches[0]
    if unmatched:
        raise ValueError("这些入画物件需要各归入唯一编号：" + "、".join(unmatched))
    return owners[mask]


def build_entries(registry, cues, groups, cast, background_cast=None):
    import numpy as np

    if any(not CODE.fullmatch(code) for code in registry):
        raise ValueError("编号采用 C01、P01、S01 等固定写法，同一片跨镜复用编号表。")
    if len(registry) >= 32**3:
        raise ValueError("编号表超出对象遮罩容量。")
    visible = [code for n, code in enumerate(registry, 1) if (groups == n).any()]
    if set(cues) != set(visible):
        raise ValueError(f"请逐项标注可见对象。缺少 {sorted(set(visible)-set(cues))}，未入画 {sorted(set(cues)-set(visible))}")
    height, width = groups.shape
    entries = []
    for n, (code, row) in enumerate(registry.items(), 1):
        if code not in cues:
            continue
        if row["kind"] in {"cast", "extra"}:
            actors = cast if row["kind"] == "cast" else background_cast or {}
            if not row.get("cast") or actors.get(row["cast"]) not in row.get("roots", []):
                raise ValueError(f"{code} 必须绑定本镜登记的独立占位演员根对象。")
        cue = cues[code]
        region = groups == n
        ys, xs = np.nonzero(region)
        if "pin" in cue:
            px, py = pixel(cue["pin"], width, height)
            if not region[py, px]:
                raise ValueError(f"{code} 引线落点没有碰到它在 Blender 中的可见表面。")
        else:
            # The nearest visible pixel to the median lies on the object, even behind railings.
            i = int(np.argmin((xs - np.median(xs))**2 + (ys - np.median(ys))**2))
            px, py = int(xs[i]), int(ys[i])
        entry = {"id": code, "kind": row["kind"], "name": row["name"], "role": row["role"],
                 "action": cue["action"], "pin": [px, py]}
        if "label" in cue:
            entry["label"] = pixel(cue["label"], width, height)
        entries.append(entry)
    prompt_lines(entries)
    return entries


def pixel(point, width, height):
    if len(point) != 2 or any(not math.isfinite(v) or not 0 <= v <= 1 for v in point):
        raise ValueError("编号落点和标签位置使用画面内 0 至 1 的坐标。")
    return [round(point[0]*(width-1)), round(point[1]*(height-1))]


def draw_board(base, entries, output):
    from PIL import Image, ImageDraw, ImageFont

    with Image.open(base) as frame:
        image = frame.convert("RGB")
    w, h = image.size
    draw = ImageDraw.Draw(image)
    size = max(13, round(h * .032))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        font = ImageFont.truetype("arialbd.ttf", size)
    colors = {"cast": "#F7C761", "extra": "#FFAD83", "prop": "#DDB4FF", "set": "#AEE8E7", "animal": "#FFC29F"}
    boxes, placements = [], []
    pad = max(4, size//4)
    for entry in entries:
        code, (x,y) = entry["id"], entry["pin"]
        tw = math.ceil(draw.textlength(code, font)) + 2 * pad
        th = size + 2 * pad
        preferred = entry.get("label")
        candidates = [preferred] if preferred else []
        for radius in (1.6, 2.6, 4.2, 6.2, 8.5):
            for angle in (-45, 45, -135, 135, 0, 180, 90, -90):
                a = math.radians(angle)
                candidates.append((x+size*radius*math.cos(a), y+size*radius*math.sin(a)))
        for cx,cy in candidates:
            left = max(pad, min(w-tw-pad, round(cx-tw/2)))
            top = max(pad, min(h-th-pad, round(cy-th/2)))
            box = (left,top,left+tw,top+th)
            if any(box[0]-pad < b[2] and box[2]+pad > b[0] and box[1]-pad < b[3] and box[3]+pad > b[1] for b in boxes):
                continue
            if any(box[0]-pad <= e["pin"][0] <= box[2]+pad and box[1]-pad <= e["pin"][1] <= box[3]+pad for e in entries):
                continue
            break
        else:
            raise ValueError(f"{code} 的编号遮挡其他标记，请在本镜给它设置 label 坐标。")
        boxes.append(box)
        placements.append((entry, box))
    for entry, (l,t,r,b) in placements:
        x,y = entry["pin"]
        edge = (max(l,min(r,x)), max(t,min(b,y)))
        color = colors[entry["kind"]]
        draw.line((edge,(x,y)), fill="#19242C", width=max(4,pad))
        draw.line((edge,(x,y)), fill=color, width=max(2,pad//2))
        draw.ellipse((x-pad,y-pad,x+pad,y+pad), fill=color, outline="#18242A", width=2)
    for entry, box in placements:
        l,t,r,b = box
        color = colors[entry["kind"]]
        draw.rounded_rectangle(box,radius=pad,fill="#172328",outline=color,width=2)
        draw.text(((l+r)/2,(t+b)/2),entry["id"],anchor="mm",font=font,fill=color,stroke_width=0)
    image.save(output)


def command(args):
    master, plate, out = (Path(p).resolve() for p in (args.layout, args.plate, args.out))
    layout = film_layout.validate(master)
    shot = next((r for r in layout["shots"] if r["id"] == args.shot), None)
    if shot is None or plate.suffix.lower() != ".png" or out.suffix.lower() != ".png":
        raise ValueError("选择本镜单帧净景 PNG 及单独的编号图输出文件。")
    metadata = {"file": film_plate.proof_path(plate).name}
    plate_proof = film_plate.verify(plate, metadata, args.frame, {"film_source": {"shot": args.shot}}, master)
    registry = film_layout.read(args.registry)
    cues = film_layout.read(args.cues)
    if cues.get("shot") != args.shot or cues.get("frame") != args.frame:
        raise ValueError("动作表的镜号与零起算帧号必须对应所选参考图。")
    manuscript = Path(args.director_plan).resolve() if args.director_plan else None
    if manuscript:
        plan = film_layout.read(manuscript)
        if not isinstance(plan.get("director_contract"), dict) or not plan.get("segments"):
            raise ValueError("请选择包含导演合同和分时表演的本镜导演稿。")
    blender = args.blender or shutil.which("blender")
    if not blender:
        raise ValueError("请用 --blender 指定 Blender 可执行文件。")
    rehearsal = Path(args.rehearsal_out).resolve() if args.rehearsal_out else None
    if out == plate or (rehearsal and (rehearsal in (out,plate) or rehearsal.suffix.lower() != ".png")):
        raise ValueError("净景、导演排演和生成编号图各自使用一个 PNG 文件。")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        directory = Path(tmp)
        subprocess.run([str(blender), "--background", "--factory-startup", "--disable-autoexec", str(master.parent/layout["blend"]),
                        "--python-exit-code", "1", "--python", str(Path(__file__).resolve()), "--",
                        str(master), args.shot, str(args.frame), str(directory), "1" if rehearsal else "0"], check=True)
        decoded = decode_masks(directory)
        groups = visible_groups(directory, registry, decoded)
        entries = build_entries(registry, cues["objects"], groups, shot["proxy_cast"], shot.get("background_cast"))
        if "retained_objects" in plate_proof:
            mask, surfaces = decoded
            for entry in entries:
                if entry["kind"] == "set":
                    x, y = entry["pin"]
                    entry["surface"] = surfaces[str(int(mask[y, x]))]["name"]
            verify_set_pins(entries, plate_proof)
        board = directory / "board.png"
        draw_board(plate, entries, board)
        if rehearsal:
            draw_board(directory/"rehearsal.png", entries, directory/"director.png")
            rehearsal.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(directory/"director.png", rehearsal)
        proof = {"kind": "numbered_blocking", "shot": args.shot, "frame": args.frame,
                 "camera": shot["camera"], "blend_sha256": layout["blend_sha256"],
                 "registry": os.path.relpath(Path(args.registry).resolve(), out.parent),
                 "definitions": {e["id"]: registry[e["id"]] for e in entries},
                 "cues": os.path.relpath(Path(args.cues).resolve(), out.parent), "cues_sha256": film_layout.digest(args.cues),
                 "plate": os.path.relpath(plate, out.parent), "plate_sha256": film_layout.digest(plate),
                 "sha256": film_layout.digest(board), "objects": entries}
        proof_temp = directory/"board.json"
        proof_temp.write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf8")
        os.replace(board, out)
        os.replace(proof_temp, out.with_suffix(".board.json"))
        if manuscript:
            proofs = [proof]
            for other in getattr(args, "with_board", ()):
                companion = Path(other).resolve()
                other_frame = film_layout.read(companion.with_suffix(".board.json"))["frame"]
                proofs.append(verify(companion, other_frame, {"film_source": {"shot": args.shot}}, master))
            plan["director_contract"]["blocking_objects"] = combined_entries(proofs)
            with tempfile.NamedTemporaryFile(dir=manuscript.parent, delete=False, mode="w", encoding="utf8") as stream:
                json.dump(plan, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            os.replace(stream.name, manuscript)
    print(f"{args.shot}: {len(entries)} visible roles -> {out.name}")


def verify_set_pins(entries, plate_proof):
    if "retained_objects" not in plate_proof:
        return
    kept = set(plate_proof["retained_objects"])
    missing = [r["id"] for r in entries if r["kind"] == "set" and r.get("surface") not in kept]
    if missing:
        raise ValueError("编号所指的布景在净景底图中缺失：" + "、".join(missing)
                         + "。请将对应的地形或布景集合加入 film-plate 的 --shared-collection，再导出编号图。")


def verify(board, frame, stages, master, prompt=None):
    metadata = film_layout.read(board.with_suffix(".board.json"))
    plate = board.parent / metadata["plate"]
    proof = film_plate.verify(plate, {"file": film_plate.proof_path(plate).name}, frame, stages, master)
    registry = film_layout.read(board.parent / metadata["registry"])
    cues = board.parent / metadata["cues"]
    rows = metadata["objects"]
    if (board.suffix.lower() != ".png" or metadata.get("kind") != "numbered_blocking" or metadata.get("frame") != frame
            or any(metadata.get(k) != proof[k] for k in ("camera", "shot", "blend_sha256"))
            or metadata.get("sha256") != film_layout.digest(board) or metadata.get("plate_sha256") != proof["sha256"]
            or metadata.get("definitions") != {r["id"]: registry.get(r["id"]) for r in rows}
            or metadata.get("cues_sha256") != film_layout.digest(cues)):
        raise ValueError("编号图、布景、全片编号表或本镜动作已改变，请从当前机位重新导出。")
    verify_set_pins(rows, proof)
    actions = film_layout.read(cues)["objects"]
    if (set(actions) != {r["id"] for r in rows} or any(
            any(r[k] != registry[r["id"]][k] for k in ("name", "role", "kind"))
            or r["action"] != actions[r["id"]]["action"] for r in rows)):
        raise ValueError("编号图例与全片对象职责或本镜动作表不一致。")
    if prompt is not None:
        verify_prompt(rows, prompt)
    return metadata


def combined_entries(proofs):
    rows = {}
    for proof in proofs:
        for entry in proof["objects"]:
            role = {key: entry[key] for key in ("id", "kind", "name", "role", "action")}
            if role != rows.setdefault(entry["id"], role):
                raise ValueError(f"{entry['id']} 在同镜的不同参考图中出现了互相矛盾的身份或动作。")
    return list(rows.values())


def verify_prompt(rows, prompt, *, white_model=None):
    expected = prompt_lines(rows, white_model=white_model)
    expected_lines = set(expected)
    white_prefixes = tuple(entry["id"] + "　" for entry in white_model["entries"]) if white_model else ()
    actual = [INSTRUCTION if line == LEGACY_INSTRUCTION else line for line in prompt.splitlines()
              if line.startswith("〔") or line.startswith(white_prefixes) or line in expected_lines
              or line in (INSTRUCTION, LEGACY_INSTRUCTION, CROWD_INSTRUCTION, EMPTY_FRAME)]
    if actual != expected:
        raise ValueError("实际提交词必须逐项对应图上的编号、角色、功能和本镜动作。")


if __name__ == "__main__":
    master_file, shot_id, frame, directory, rehearsal = sys.argv[sys.argv.index("--")+1:]
    native(Path(master_file), shot_id, int(frame), Path(directory), rehearsal == "1")
