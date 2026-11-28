"""Measure every cut in a native Blender film and carry reviewed discontinuities to shot preflight."""
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import film_layout
from film_motion import MotionLintError


FORMAT = "film-cut-review-v1"


def native(master, output):
    import bpy
    from film_path_physics import native_meters, motion
    from shot_preflight import save_receipt

    layout = film_layout.read(master)
    scene = bpy.data.scenes[layout["scene"]]
    bpy.context.window.scene = scene
    scene.frame_set(layout["frame_start"])
    meters = native_meters(scene, layout.get("scale_reference"))
    fps = layout["fps"]
    cuts = []
    for left, right in zip(layout["shots"], layout["shots"][1:]):
        end, start = left["frames"][1], right["frames"][0]
        outgoing = {**left["proxy_cast"], **left.get("background_cast", {})}
        incoming = {**right["proxy_cast"], **right.get("background_cast", {})}
        common = sorted(outgoing.keys() & incoming.keys())
        samples = {key: [] for key in common}
        frames = list(range(max(left["frames"][0], end - 1), min(right["frames"][1], start + 1) + 1))
        for frame in frames:
            scene.frame_set(frame)
            graph = bpy.context.evaluated_depsgraph_get()
            roots = outgoing if frame <= end else incoming
            for key in common:
                root = scene.objects[roots[key]].evaluated_get(graph)
                samples[key].append(tuple(root.matrix_world.translation * meters))
        edge = frames.index(end)
        actors = {}
        for key, points in samples.items():
            delta = math.dist(points[edge], points[edge + 1])
            stats = motion(points, fps)
            actors[key] = {"points_m": points, "delta_m": delta, "cut_mps": delta * fps,
                           "peak_accel_mps2": stats["peak_accel_mps2"] if len(points) >= 3 else None}
        cuts.append({"previous": left["id"], "next": right["id"], "frames": [end, start],
                     "actors": actors, "decision": "measured"})
    save_receipt(output, {"format": FORMAT, "blend_sha256": film_layout.digest(bpy.data.filepath),
                          "layout_sha256": film_layout.digest(master), "fps": fps, "meters_per_unit": meters,
                          "cuts": cuts})


def apply_decisions(report, decisions, plan):
    if decisions.get("blend_sha256") != report["blend_sha256"]:
        raise ValueError("剪点决定须对应本次实测的 Blender 母版")
    cuts = {(cut["previous"], cut["next"]): cut for cut in report["cuts"]}
    shots = {row["id"]: row for row in plan["shots"]}
    for item in decisions["cuts"]:
        pair = (item["previous"], item["next"])
        cut = cuts.get(pair)
        if cut is None or cut["decision"] != "measured":
            raise ValueError(f"{pair} 须是本版中唯一、相邻的剪点")
        decision, reason = item["decision"], item["reason"]
        if decision not in {"restage", "story_time_cut"} or not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"{pair} 缺少修订或剧情跨时的具体依据")
        if decision == "restage":
            actors = item.get("actors")
            if (not isinstance(actors, list) or not actors
                    or any(not isinstance(key, str) or key not in cut["actors"] for key in actors)):
                raise ValueError(f"{pair} 的修订须指向本次实测到的演员")
            cut["affected_actors"] = sorted(set(actors))
        else:
            incoming = shots[pair[1]]
            source = [incoming.get("entry_state", "")]
            for beat in incoming.get("beats", []):
                if isinstance(beat, str):
                    source.append(beat)
                elif isinstance(beat, list) and len(beat) >= 2:
                    source.append(beat[1])
            quote = item.get("script_quote", "")
            if not isinstance(quote, str) or not quote.strip() or not any(quote in text for text in source if isinstance(text, str)):
                raise ValueError(f"{pair} 的跨时依据须出自后一镜的原剧本动作或入镜状态")
            cut["script_quote"] = quote
        cut.update(decision=decision, reason=reason)


def previous_review(layout, master):
    ref = layout.get("previous_cut_review")
    if ref is None:
        return None
    path = (master.parent / ref["path"]).resolve()
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != ref["sha256"]:
        raise MotionLintError("ROUTE.JOIN", "前版剪点记录已改变，请找回登记的原件")
    prior = json.loads(payload)
    if prior.get("format") != FORMAT or prior.get("blend_sha256") == layout["blend_sha256"]:
        raise MotionLintError("ROUTE.JOIN", "剪点继承需要之前另一版母片的实测记录")
    return prior


def route_proofs(paths, report, layout):
    from film_path_physics import physics

    rows = {row["id"]: row for row in layout["shots"]}
    result = {}
    for path in paths:
        sidecar = path.with_suffix(".route-map.json")
        payload = sidecar.read_bytes()
        data = json.loads(payload)
        shot = data["shot"]
        if (shot in result or shot not in rows or data.get("kind") != "blender_route_map"
                or data.get("sha256") != film_layout.digest(path)
                or data.get("blend_sha256") != report["blend_sha256"]
                or data.get("layout_sha256") != report["layout_sha256"]):
            raise MotionLintError("ROUTE.JOIN", f"{shot} 的走线图须唯一且出自当前实测母版")
        row = rows[shot]
        expected = set(row["proxy_cast"]) | set(row.get("background_cast", {}))
        people = {person["cast"]: code for code, person in data["people"].items()}
        if (set(people) != expected or len(people) != len(data["people"])
                or set(data["tracks"]) != set(data["people"]) or data["frames"] != row["frames"]
                or data.get("timeline_start") != row["frames"][0] - layout["frame_start"]
                or data["fps"] != report["fps"] or data["meters_per_unit"] != report["meters_per_unit"]):
            raise MotionLintError("ROUTE.JOIN", f"{shot} 的完整演员、帧段或实际比例与母版不同")
        physics(data, require_bodies=True)
        result[shot] = (data, people, {"map_sha256": data["sha256"],
                                       "route_sha256": hashlib.sha256(payload).hexdigest()})
    return result


def inherited_hold(held, left, right):
    """A split keeps the old cut between the outgoing and incoming source shots."""
    exact = held.get((left["id"], right["id"]))
    if exact:
        return exact
    candidates = [(a, b) for a in {left["id"], *left.get("source_ids", [])}
                  for b in {right["id"], *right.get("source_ids", [])} if (a, b) in held]
    if len(candidates) > 1:
        raise MotionLintError("ROUTE.JOIN", f"{left['id']} → {right['id']} 对应多个前版待修剪点，请明确原镜覆盖顺序")
    return held[candidates[0]] if candidates else None


def held_pairs(prior):
    return {(c["previous"], c["next"]): c for c in (prior or {}).get("cuts", []) if c["decision"] == "restage"}


def resolve_joins(report, layout, prior, paths):
    from film_path_physics import PRECISION_M, compare, metric

    rows = {row["id"]: row for row in layout["shots"]}
    held = held_pairs(prior)
    proofs = route_proofs(paths, report, layout)
    if prior is not None:
        report["previous_review_sha256"] = layout["previous_cut_review"]["sha256"]
    for cut in report["cuts"]:
        left, right = cut["previous"], cut["next"]
        old = inherited_hold(held, rows[left], rows[right])
        if old:
            cut["inherited_from"] = [old["previous"], old["next"]]
        if cut["decision"] == "restage" or (cut["decision"] == "story_time_cut" and not old):
            continue
        if left not in proofs or right not in proofs:
            if old:
                cut.update(decision="restage", affected_actors=old["affected_actors"],
                           reason="前版已退回此剪点，需要本版两侧完整的俯视走线复核。")
            continue
        a, left_ids, left_ref = proofs[left]
        b, right_ids, right_ref = proofs[right]
        if old:
            missing = set(old["affected_actors"]) - cut["actors"].keys()
            if missing:
                cut.update(decision="restage", affected_actors=old["affected_actors"],
                           reason="前版退回的演员缺少本版两侧实测走线：" + "、".join(sorted(missing)))
                continue
        if any(a["people"][code]["cast"] != b["people"][code]["cast"] for code in a["people"].keys() & b["people"].keys()):
            raise MotionLintError("ROUTE.JOIN", f"{left} → {right} 的同一编号被分配给不同的人物")
        for actor, measurements in cut["actors"].items():
            code = left_ids[actor]
            if right_ids[actor] != code:
                raise MotionLintError("ROUTE.JOIN", f"{left} → {right} 的 {actor} 在来镜和去镜必须使用同一个编号")
            points = metric(a["tracks"][code][-2:], a["meters_per_unit"]) + metric(b["tracks"][code][:2], b["meters_per_unit"])
            native_points = measurements["points_m"]
            if len(points) != len(native_points) or any(math.dist(p, q) > PRECISION_M for p, q in zip(points, native_points)):
                raise MotionLintError("ROUTE.POSITION", f"{left} → {right} 的 {code} 剪点走线偏离实际 Blender 坐标")
        compare(a, b)
        cut.update(decision="verified_join", route_evidence=[left_ref, right_ref])
        if old:
            cut["resolved_actors"] = old["affected_actors"]


def require_join(report, previous, following):
    for cut in report["cuts"]:
        if (cut["previous"], cut["next"], cut["decision"]) == (previous, following, "restage"):
            distances = "、".join(f"{key} {cut['actors'][key]['delta_m']:.2f} 米" if key in cut["actors"]
                                 else f"{key} 缺少两侧实测" for key in cut["affected_actors"])
            raise MotionLintError("ROUTE.JOIN", f"{previous} → {following} 已登记待修，一帧位移 {distances}。{cut['reason']}")


def check_registered(project, root, left, right):
    source = left.get("blend_sha256")
    if not source or source != right.get("blend_sha256"):
        return
    lineage = None
    master = left.get("layout_path") or right.get("layout_path")
    if master:
        master = Path(master)
        layout = film_layout.read(master)
        prior = previous_review(layout, master)
        if prior:
            rows = {row["id"]: row for row in layout["shots"]}
            if inherited_hold(held_pairs(prior), rows[left["shot"]], rows[right["shot"]]):
                lineage = layout["previous_cut_review"]["sha256"]
    resolved = False
    for item in project.get("route_delivery", {}).get("cut_reviews", []):
        if item["blend_sha256"] != source:
            continue
        path = root / item["path"]
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != item["sha256"]:
            raise MotionLintError("ROUTE.JOIN", "全片剪点复核记录已改变，须重新登记本版实测")
        report = json.loads(payload)
        if report.get("format") != FORMAT or report.get("blend_sha256") != source:
            raise MotionLintError("ROUTE.JOIN", "全片剪点复核记录与本次 Blender 母版不符")
        require_join(report, left["shot"], right["shot"])
        if lineage and report.get("previous_review_sha256") == lineage:
            submitted = [left.get("sha256"), right.get("sha256")]
            resolved |= any(c["previous"] == left["shot"] and c["next"] == right["shot"]
                            and c["decision"] == "verified_join"
                            and [e["map_sha256"] for e in c.get("route_evidence", [])] == submitted
                            for c in report["cuts"])
    if lineage and not resolved:
        raise MotionLintError("ROUTE.JOIN", f"{left['shot']} → {right['shot']} 的前版退片尚未用本版两镜走线复核并登记")


def command(args):
    from shot_preflight import save_receipt

    master, output = Path(args.layout).resolve(), Path(args.out).resolve()
    layout = film_layout.validate(master)
    proof = film_layout.read(film_layout.receipt(master))
    plan_path = (master.parent / proof["shooting_plan"]).resolve() if proof.get("shooting_plan") else None
    blend = (master.parent / layout["blend"]).resolve()
    decisions = Path(args.decisions).resolve() if args.decisions else None
    maps = [Path(p).resolve(strict=True) for p in args.route_map]
    inputs = {master, blend, plan_path, decisions, film_layout.receipt(master), *maps, *(p.with_suffix(".route-map.json") for p in maps)}
    if layout.get("previous_cut_review"):
        inputs.add((master.parent / layout["previous_cut_review"]["path"]).resolve())
    if output in inputs or output.suffix.lower() != ".json":
        raise ValueError("请为剪点复核选择独立的 JSON 输出文件")
    prior = previous_review(layout, master)
    exe = args.blender or shutil.which("blender")
    if not exe:
        raise ValueError("请用 --blender 指定本机 Blender")
    with tempfile.TemporaryDirectory() as directory:
        raw = Path(directory) / "cuts.json"
        subprocess.run([str(exe), "--background", "--factory-startup", "--disable-autoexec", str(blend),
                        "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
                        "--", str(master), str(raw)], check=True)
        report = film_layout.read(raw)
    if report["blend_sha256"] != layout["blend_sha256"] or report["layout_sha256"] != film_layout.digest(master):
        raise ValueError("实测期间母版或空间索引发生变化，请重新核验")
    if decisions:
        if plan_path is None:
            raise ValueError("登记剪点决定前，须先用 film-layout 将本版拍摄本绑定到母版")
        apply_decisions(report, film_layout.read(decisions), film_layout.read(plan_path))
        report["shooting_plan_sha256"] = film_layout.digest(plan_path)
    resolve_joins(report, layout, prior, maps)
    if args.check_shot and args.check_shot not in {row["id"] for row in layout["shots"]}:
        raise ValueError("所查镜号不在这份全片索引中")
    save_receipt(output, report)
    if args.check_shot:
        for cut in report["cuts"]:
            if args.check_shot in (cut["previous"], cut["next"]):
                require_join(report, cut["previous"], cut["next"])
    pending = sum(c["decision"] == "restage" for c in report["cuts"])
    verified = sum(c["decision"] == "verified_join" for c in report["cuts"])
    print(f"实测 {len(report['cuts'])} 个剪点，待修 {pending} 处，两侧走线已核验 {verified} 处" if decisions or prior or maps
          else f"实测 {len(report['cuts'])} 个剪点，尚未登记导演的剪点决定")


if __name__ == "__main__":
    layout_arg, output_arg = sys.argv[sys.argv.index("--") + 1:]
    native(Path(layout_arg), Path(output_arg))

