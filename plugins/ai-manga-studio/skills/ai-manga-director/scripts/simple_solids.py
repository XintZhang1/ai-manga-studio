"""Certify a simple-volume spatial reference against an actual Blender camera render."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from fractions import Fraction


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def shape(mesh):
    """Recognize the actual faces and vertex positions, independently of labels and filenames."""
    vertices = [tuple(round(float(a), 5) for a in v.co) for v in mesh.vertices]
    faces = [list(f.vertices) for f in mesh.polygons]
    n = len(vertices)
    if not faces or len(set(vertices)) != n:
        return None
    edges = Counter(tuple(sorted((a, b))) for face in faces for a, b in zip(face, face[1:] + face[:1]))
    if len(edges) != len(mesh.edges) or set(i for e in edges for i in e) != set(range(n)):
        return None
    if set(edges.values()) == {2}:
        levels = sorted({v[2] for v in vertices})
        if len(levels) != 2:
            return None
        caps = [face for face in faces if len({vertices[i][2] for i in face}) == 1]
        sides = [face for face in faces if face not in caps]
        if len(caps) != 2 or len(sides) * 2 != n or any(len(f) != 4 for f in sides):
            return None
        rings = [[vertices[i][:2] for i in cap] for cap in caps]
        xy = rings[0]
        count = len(xy)
        if (set(xy) != set(rings[1]) or count != n // 2 or count < 4
                or any(len({vertices[i][:2] for i in f}) != 2 for f in sides)):
            return None
        vectors = [(xy[(j + 1) % count][0] - x, xy[(j + 1) % count][1] - y) for j, (x, y) in enumerate(xy)]
        turns = [a*d - b*c for (a,b),(c,d) in zip(vectors, vectors[1:] + vectors[:1])]
        if not (all(v > 0 for v in turns) or all(v < 0 for v in turns)):
            return None
        if count == 4:
            return "box" if all(abs(a*c + b*d) < 1e-4 * math.hypot(a,b) * math.hypot(c,d)
                                for (a,b),(c,d) in zip(vectors, vectors[1:] + vectors[:1])) else None
        # A regularly sampled circle remains an ellipse under rotation and scaling.
        # Fit both XY coordinates to a single shared revolution, then check every
        # vertex. Convexity alone would accept an irregular polygon as a round rim.
        basis = [(math.cos(math.tau*i/count),math.sin(math.tau*i/count)) for i in range(count)]
        for component in zip(*xy):
            center = sum(component) / count
            a = 2 * sum((v-center)*c for v,(c,s) in zip(component,basis)) / count
            b = 2 * sum((v-center)*s for v,(c,s) in zip(component,basis)) / count
            tolerance = max(0.00002, math.hypot(a,b) * 0.0001)
            if any(abs(v - center - a*c - b*s) > tolerance for v,(c,s) in zip(component,basis)):
                return None
        return "cylinder"
    # Each station in a ground ribbon or bridge ramp has exactly two endpoints.
    if len(faces) == 1 and len(faces[0]) == n == 4:
        from mathutils import Vector
        points = [Vector(vertices[i]) for i in faces[0]]
        sides = [b-a for a,b in zip(points,points[1:]+points[:1])]
        normals = [a.cross(b) for a,b in zip(sides,sides[1:]+sides[:1])]
        normal = normals[0].normalized()
        if (all(normal.dot(other) > 0 for other in normals)
                and abs((points[3]-points[0]).dot(normal)) <= 1e-5*max(s.length for s in sides)):
            return "strip"
        return None
    if not (1 <= len(faces) <= 12 and n == 2 * (1 + len(faces))
            and all(len(f) == 4 for f in faces) and max(edges.values()) == 2):
        return None
    for axis in (0, 1):
        stations = defaultdict(set)
        for i, v in enumerate(vertices):
            stations[v[axis]].add(i)
        keys = sorted(stations)
        if len(keys) != len(faces) + 1 or any(len(ids) != 2 for ids in stations.values()):
            continue
        expected = {frozenset(stations[a] | stations[b]) for a,b in zip(keys, keys[1:])}
        if expected == {frozenset(f) for f in faces}:
            return "strip"
    return None


ROLE_SHAPES = {"actor": {"box", "cylinder"}, "building": {"box"}, "tree": {"box", "cylinder"},
               "bridge": {"box", "strip"}, "water": {"strip"}, "ground": {"box", "strip"},
               "prop": {"box", "cylinder"}, "landmark": {"box", "cylinder"}}
ROLE_LIMITS = {"actor": 1, "building": 5, "tree": 2, "bridge": 3, "water": 1,
               "ground": 2, "prop": 1, "landmark": 2}


def check_role(owner, role, measured, groups, object_name):
    if not owner or measured not in ROLE_SHAPES.get(role, ()):
        raise ValueError(f"{object_name} 的实测形状 {measured} 不适用该占位职责 {role}。")
    groups[owner, role] += 1
    if groups[owner, role] > ROLE_LIMITS[role]:
        raise ValueError(f"{owner} 的 {role} 几何叠加过多。")


def native(scene_name, work):
    import bpy
    scene = bpy.data.scenes[scene_name]
    bpy.context.window.scene = scene
    if (scene.render.engine != "BLENDER_WORKBENCH" or scene.display.shading.color_type not in {"SINGLE", "OBJECT"}
            or scene.sequence_editor or getattr(scene, "compositing_node_group", None) or not scene.camera):
        raise ValueError("需要直接从简单实体的 Workbench 摄影机渲染。")
    geometry = {}
    groups = Counter()
    graph = bpy.context.evaluated_depsgraph_get()
    for ob in scene.objects:
        if ob.instance_type != "NONE":
            raise ValueError("场景还含实例化几何：" + ob.name)
        if ob.type in {"EMPTY", "CAMERA", "LIGHT"}:
            continue
        if ob.type != "MESH" or ob.modifiers or ob.data.shape_keys or ob.data.animation_data:
            raise ValueError("场景包含额外的可渲染形体或几何变形：" + ob.name)
        evaluated = ob.evaluated_get(graph)
        measured = shape(evaluated.data)
        owner, role = ob.get("shot_no"), ob.get("proxy_role")
        check_role(owner, role, measured, groups, ob.name)
        geometry[ob.name] = dict(owner=owner, role=role, shape=measured,
                                 vertices=len(evaluated.data.vertices), faces=len(evaluated.data.polygons))
    if not geometry:
        raise ValueError("镜头没有可核对的空间实体。")
    size = [v * scene.render.resolution_percentage // 100 for v in (scene.render.resolution_x,scene.render.resolution_y)]
    native_info = dict(scene=scene.name, camera=scene.camera.name, range=[scene.frame_start,scene.frame_end],
                       fps=scene.render.fps / scene.render.fps_base, size=size, geometry=geometry)
    if min(size) != 720 or scene.frame_step != 1:
        raise ValueError("需逐帧核对同机位的原尺寸 720p 摄影参考。")
    (work / "native.json").write_text(json.dumps(native_info,ensure_ascii=False),encoding="utf8")
    scene.render.filepath = str(work / "frame_")
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(animation=True, scene=scene.name)


def certify(args):
    blend, video, out = (Path(p).resolve() for p in (args.blend,args.video,args.out))
    if out in (blend,video):
        raise ValueError("核验回执需要独立的输出文件。")
    source_hash, video_hash = digest(blend), digest(video)
    with tempfile.TemporaryDirectory(prefix="aimanga-solids-") as tmp:
        work = Path(tmp)
        subprocess.run([args.blender,"-b","--disable-autoexec",str(blend),"--python-exit-code","1","-P",__file__,
                        "--",args.scene,str(work)],check=True)
        info = read(work / "native.json")
        first, last = info["range"]
        probe = subprocess.run([args.ffmpeg,"-nostdin","-hide_banner","-i",str(video),"-map","0:v:0",
                                "-vf","showinfo=checksum=0","-frames:v","1","-f","null","-"],
                               check=True, capture_output=True).stderr.decode("utf8","replace")
        rate = re.search(r"config in time_base: [\d/]+, frame_rate: ([\d/]+)",probe)
        size = re.search(r"\bs:(\d+)x(\d+)\s",probe)
        if (not rate or not size or Fraction(rate[1]) != Fraction(str(info["fps"]))
                or list(map(int,size.groups())) != info["size"]):
            raise ValueError("实交 MP4 的原生帧率或画幅与 Blender 工程不同。")
        common = ["-map","0:v:0","-vf","scale=160:90:flags=area,format=rgb24","-fps_mode","passthrough",
                  "-threads","1","-f","rawvideo","-"]
        def pixels(options):
            return subprocess.check_output([args.ffmpeg,"-nostdin","-v","error",*options,*common])
        source = pixels(["-start_number",str(first),"-i",str(work / "frame_%04d.png")])
        actual = pixels(["-i",str(video)])
        step, count = 160 * 90 * 3, last - first + 1
        if len(source) != step * count or len(actual) != len(source):
            raise ValueError("实际 MP4 和原机位复渲的画格数不一致。")
        errors = [sum(abs(a-b) for a,b in zip(source[i:i+step],actual[i:i+step])) / step
                  for i in range(0,len(source),step)]
        peak = max(errors)
        if peak > 3.5:
            raise ValueError(f"实际视频在 F{errors.index(peak):03} 与工程同机位复渲不符，平均通道差 {peak:.2f}/255。")
    if source_hash != digest(blend) or video_hash != digest(video):
        raise ValueError("核验期间 Blender 工程或视频发生变化。")
    result = dict(format="ai-manga-simple-solids-v1", shot=args.shot, **info, frames_compared=count,
                  max_mean_channel_error=peak, blend=os.path.relpath(blend,out.parent), blend_sha256=source_hash,
                  video=os.path.relpath(video,out.parent), video_sha256=video_hash)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print(f"{args.shot}: {len(info['geometry'])} meshes, {count} actual movie frames matched, maximum MAE {peak:.3f}.")


def verify(plan, base, snapshot):
    from film_motion import media_key
    from white_model_contract import compile_white_model_contract
    if base is None:
        raise ValueError("需要导演稿所在目录以核对工程、视频和上传原件。")
    contract = plan["director_contract"]
    white = contract["white_model"]
    fix = contract.get("appearance_retake") or white.get("simple_solids") or {}
    videos = [r for r in plan["references"] if r.get("kind") == "video"]
    if (len(videos) != 1 or videos[0]["id"] != fix.get("spatial_reference",white["reference"]) or white["reference"] != videos[0]["id"]
            or videos[0].get("provenance", {}).get("kind") != "simple_solids" or not videos[0].get("node")):
        raise ValueError("简立体复试必须选中本镜已核验的唯一白模视频。")
    ref = videos[0]
    receipt = base / fix["geometry_receipt"]
    evidence = read(receipt)
    blend = receipt.parent / evidence["blend"]
    video = base / ref["path"]
    video_hash = digest(video)
    first, last = evidence["range"]
    if (evidence["format"] != "ai-manga-simple-solids-v1" or evidence["shot"] != plan["shot_id"]
            or not evidence["geometry"] or evidence["frames_compared"] != last - first + 1
            or not 0 <= evidence["max_mean_channel_error"] <= 3.5 or evidence["fps"] != plan["fps"]
            or evidence["video_sha256"] != video_hash or digest(blend) != evidence["blend_sha256"]
            or white["source_sha256"] != evidence["blend_sha256"]):
        raise ValueError("源工程或实际视频与同机位逐帧复渲记录不一致。")
    inventory = read(base / white["inventory_snapshot"])
    compile_white_model_contract(white, inventory)
    objects = evidence["geometry"]
    expected_actors = {r["id"] for r in contract.get("actor_routes", [])}
    actors = [o["owner"] for o in objects.values() if o["role"] == "actor"]
    owners = {name:e["id"] for e in white["entries"] for name in e["objects"]}
    if (sorted(actors) != sorted(expected_actors)
            or set(objects) != {o["name"] for o in inventory["objects"] if o["type"] == "MESH"}
            or any(owners[name] != o["owner"] for name,o in objects.items())
            or evidence["scene"] != inventory["scene"] or evidence["range"] != [inventory["frame_start"],inventory["frame_end"]]
            or set(inventory["cameras_at_sampled_frames"]) != {evidence["camera"]}):
        raise ValueError("实测几何、演员清单、编号映射或机位与本镜独立工程清单不符。")
    upload = read(base / fix["upload_receipt"])
    if (upload["status"] != "completed" or upload["nodeId"] != ref["node"] or not upload["resourceId"]
            or upload["original_sha256"] != video_hash or upload["sha256"] != video_hash):
        raise ValueError("实际上传原件与重新渲染核对的视频或节点不同。")
    if snapshot is not None:
        params = snapshot.get("node", snapshot)["data"]["params"]
        rows = params.get("videoList", [])
        if len(rows) != 1 or rows[0].get("nodeId") != ref["node"]:
            raise ValueError("实际视频栏未绑定本次核验的简体几何视频。")
        typed = rows + [r for r in params.get("mixedList", []) if r.get("mediaType") == "video"]
        for row in typed:
            rid = row.get("resourceId")
            original_url, actual_url = media_key(upload.get("url")), media_key(row.get("url"))
            same_source = bool(rid or (original_url and actual_url)) and (not rid or rid==upload["resourceId"])
            if original_url and actual_url:
                same_source = same_source and original_url==actual_url
            if row.get("nodeId") != ref["node"] or not same_source:
                raise ValueError("实际视频栏或混合栏所指原件与已核对上传的资源不同。")
    return dict(video_node=ref["node"], video_sha256=video_hash, blend_sha256=evidence["blend_sha256"],
                frames_compared=evidence["frames_compared"], measured_meshes=len(objects))


if __name__ == "__main__":
    if "--" in sys.argv:
        scene_arg, dest_arg, *mode = sys.argv[sys.argv.index("--") + 1:]
        if mode == ["first-frame"]:
            import bpy
            sc = bpy.data.scenes[scene_arg]
            bpy.context.window.scene = sc
            if not sc.camera:
                raise ValueError("白模工程缺少活动摄影机。")
            sc.render.use_sequencer = False
            sc.render.use_compositing = False
            sc.frame_set(sc.frame_start)
            settings = sc.render.image_settings
            if hasattr(settings, "media_type"):
                settings.media_type = "IMAGE"
            settings.file_format = "PNG"
            sc.render.filepath = str(Path(dest_arg))
            bpy.ops.render.render(write_still=True, scene=sc.name)
        elif not mode:
            native(scene_arg, Path(dest_arg))
        else:
            raise ValueError("未知的白模核对方式。")
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        for name in ("blend", "scene", "video", "shot", "out"):
            parser.add_argument("--" + name, required=True)
        parser.add_argument("--blender", default="blender")
        parser.add_argument("--ffmpeg", default="ffmpeg")
        certify(parser.parse_args())
