"""Audit physical sets, scene changes, and the single photographic reference at each join."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import subprocess
import tempfile

from director_contract import digest, project_context
from proxy_space import read


def sequence(project, root):
    policy = project["series_review"]
    board = root / policy["storyboard"]["file"]
    if digest(board) != policy["storyboard"]["sha256"]:
        raise ValueError("分镜原件已变，须重新核对场地和换场。")
    rows = read(board)["rows"]
    ids = [row["id"] for row in rows]
    if not rows or len(set(ids)) != len(ids):
        raise ValueError("正式拍摄表缺行或镜号重复。")
    index = {}
    if "scene_index" in policy:
        source = policy["scene_index"]
        file = root / source["file"]
        index = read(file)
        if digest(file) != source["sha256"] or index.get("storyboard_sha256") != digest(board):
            raise ValueError("场地核对表与正式拍摄表版本不同。")
        if set(index["shots"]) != set(ids):
            raise ValueError("场地核对表须逐行覆盖正式拍摄表，不能漏镜或额外补镜。")
    originals = {}
    if "script_extract" in policy:
        record = policy["script_extract"]
        file = root / record["file"]
        script = read(file)
        if digest(file) != record["sha256"] or script.get("sha256") != policy["script"]["sha256"]:
            raise ValueError("换场引文的来源与登记的台本不符。")
        originals = {line["id"]: line for line in script["shots"]}
    joins = project.get("previs", {}).get("join_policy", {})
    breaks = set(joins.get("scene_breaks", []))
    if breaks - set(ids):
        raise ValueError("换场清单含有正式拍摄表以外的镜号。")
    output, previous = [], None
    for row in rows:
        shot = row["id"]
        info = index.get("shots", {}).get(shot, {})
        scene = row.get("scene") or info.get("scene")
        if not scene or info.get("scene", scene) != scene:
            raise ValueError(shot + " 缺少可核对的台本场次或场次不符。")
        location = info.get("location") or row.get("location")
        explicit = info.get("new_scene")
        evidence = info.get("words") or (joins.get("scene_break_evidence", {}).get(shot) or {}).get("words")
        if explicit is not None and (type(explicit) is not bool or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError(shot + " 的换场或跨场承接须有正式分镜原文依据。")
        if evidence and info:
            origin = originals.get(row.get("source_id", shot), {})
            source_text = json.dumps([origin, row], ensure_ascii=False)
            if evidence not in source_text:
                raise ValueError(shot + " 的换场引文未出现在该镜的原台本或拍摄行。")
        if shot in breaks and explicit is False:
            raise ValueError(shot + " 的项目换场与场地核对表相冲突。")
        if previous is None:
            opening = True
        elif info.get("join_status") and explicit is None:
            opening = None
        elif explicit is not None:
            opening = explicit
        elif shot in breaks:
            opening = True
        elif previous["end_location"] and location:
            opening = previous["end_location"] != location
        else:
            opening = previous["scene"] != scene
        pending = info.get("pending_segments") or []
        scene_pending = index.get("scenes", {}).get(scene, {}).get("pending_segments", [])
        pending = pending or [p for p in scene_pending if isinstance(p, dict) and p.get("shot") == shot]
        previous = {"shot": shot, "previous_shot": previous["shot"] if previous else None,
                    "scene": scene, "location": location, "new_scene": opening,
                    "end_location": info.get("end_location") or location, "pending_segments": pending}
        output.append(previous)
    if index and {r["scene"] for r in output} != set(index["scenes"]):
        raise ValueError("正式拍摄顺序与场次清单不全相符。")
    return output, index


def policy_for(plan, base):
    project, root = project_context(base)
    if "series_review" not in project:
        return None
    rows, _ = sequence(project, root)
    shot = plan.get("shot_id")
    record = next((row for row in rows if row["shot"] == shot), None)
    if record is None:
        raise ValueError("正式场次缺少镜号 " + str(shot))
    return record


def continuity_refs(plan):
    kinds = {"return_endpoint", "continuity_frame", "first_frame", "last_frame"}
    roles = {"continuity", "continuity_frame", "endpoint"}
    return [r for r in plan.get("references", []) if r.get("kind") == "image" and
            (r.get("role") in roles or (r.get("provenance") or {}).get("kind") in kinds)]


def check_set_for_shot(plan, base, row):
    project, root = project_context(base)
    policy = project["series_review"]
    if "scene_index" not in policy:
        return
    sources = plan["source_files"]
    env = Path(sources["environment"])
    env = (root / env if (root / env).is_file() else base / env).resolve(strict=True)
    native = read(base / plan["director_contract"]["white_model"]["inventory_snapshot"])["scene"]
    current = read(root / policy["scene_index"]["file"])["scenes"][row["scene"]]
    for model in policy.get("set_models", []):
        location = model["locations"].get(row["location"], {})
        if (root / model["blend"]).resolve() != env or digest(env) != model["sha256"] or not location:
            continue
        if any(e.get("location") == row["location"] and e.get("blender_scene") == native == location["scene"]
               and e.get("registered_objects") and (root / e["source"]).resolve() == (root / model["dictionary"]).resolve()
               for e in current.get("set_evidence", [])):
            return
    raise ValueError(f"{row['shot']} 的开场地点 {row['location']} 没有对应到该镜所用的实测布景。")


def check_cardinality(plan, base):
    from proxy_prompt import scene_refs
    from series_review import endpoint_images
    row = policy_for(plan, base)
    if row is None:
        return None
    if row["new_scene"] is None:
        raise ValueError(row["shot"] + " 的时空接点待核实，不能选开场图或上一镜末帧。")
    if row["pending_segments"]:
        raise ValueError(row["shot"] + " 的镜内换场尚无实帧定位，需先拆到真实切点。")
    images, endpoints = scene_refs(plan), continuity_refs(plan)
    for image in plan.get("references", []):
        if image.get("kind") != "image" or image.get("role") != "layout" or image in images or image in endpoints:
            continue
        if (image.get("provenance") or {}).get("kind") not in {"blender_route_map", "top_down_route"}:
            raise ValueError(str(image.get("id")) + " 是额外的空间示意图，场面只采用原几何白模和对应开场图或衔接帧。")
    if row["new_scene"]:
        if len(images) != 1 or endpoints:
            raise ValueError(f"{row['shot']} 换场开头需要且仅需一张本镜开场图，实际场景图 {len(images)} 张、衔接截图 {len(endpoints)} 张。")
        ref = images[0]["id"]
        reg = plan["director_contract"]["white_model"].get("scene_registration", {}).get(ref, {})
        if type(reg.get("frame")) is not int or reg["frame"] != 0 or reg.get("basis") != "generated_from_previs":
            raise ValueError(ref + " 换场图须从本镜实际 F000 白模首帧制图。")
    else:
        from previous_shot_reference import is_previous
        from seedance_compliance import applies

        if applies(plan.get("model")) and (plan.get("opening_continuity") or {}).get("source") == "previous_certified_clip":
            videos = [ref for ref in plan.get("references", []) if ref.get("kind") == "video" and is_previous(ref)]
            if images or endpoints or len(videos) != 1:
                raise ValueError(row["shot"] + " 同场接续须有唯一前置视频，开场场景图和末帧截图留作本地核验。")
            return row
        if images or len(endpoints) != 1:
            raise ValueError(f"{row['shot']} 连续镜需要上一镜选用回片的一张实际末帧，实际新场景图 {len(images)} 张、衔接截图 {len(endpoints)} 张。")
        if endpoints[0].get("provenance", {}).get("endpoint") != "last":
            raise ValueError(row["shot"] + " 只能用上一镜实际末帧承接。")
        from shot_join import required_file
        join_file = required_file(plan, base)
        if not join_file:
            raise ValueError("连续镜缺少上一镜选用回片的接点记录。")
        join = read(join_file)
        previous = join.get("previous", {})
        selected = previous.get("approved_return", {})
        meta = endpoints[0]["provenance"]
        project, root = project_context(base)
        board = root / project["series_review"]["storyboard"]["file"]
        if (previous.get("shot") != row["previous_shot"] or (join_file.parent / join["storyboard"]).resolve() != board.resolve()
                or not selected.get("video") or not meta.get("source_path") or selected.get("sha256") != meta.get("source_sha256")
                or (join_file.parent / selected["video"]).resolve() != (Path(base) / meta["source_path"]).resolve()):
            raise ValueError("衔接截图与正式上一镜选用的原版回片不符。")
        endpoint_images(plan, base)
    return row


def _same_opening_geometry(plan, base, prior, prior_base):
    """A revised opening may inherit art only when the measured F000 is the same shot."""
    from proxy_prompt import load_geometry

    def signature(doc, directory):
        physical, visible, _, bounds = load_geometry(doc, directory)
        initial_space = {
            key: (item["scene"], item["object"], item["owner"], item["role"], item["shape"], item["pose"])
            for key, item in physical.items()
        }
        projection = {key: (xy[0], bounds[key].get(0)) for key, xy in visible.items() if 0 in xy}
        return initial_space, projection

    if signature(plan, base) != signature(prior, prior_base):
        raise ValueError("历史开场图与本镜 F000 的几何位置、投影或遮挡不一致。")


def verify_sources(plan, base, entry, *, _ancestors=frozenset()):
    """Allow one spatial input; trace edited photographs back to their registered source."""
    from proxy_prompt import load_geometry, verify_creation_prompts, verify_image_slots, verify_photo

    base = Path(base)
    selected_receipt = (base / entry["creation_receipt"]).resolve(strict=True)
    if selected_receipt in _ancestors:
        raise ValueError("开场图版本回执存在循环。")
    verified_history = set()

    def archived_opening(item, receipt, image_sha):
        previous_path = (receipt.parent / item["plan"]).resolve(strict=True)
        if digest(previous_path) != item["plan_sha256"]:
            raise ValueError("历史开场图的原版导演稿已变。")
        key = (previous_path, item["reference"])
        if (key, image_sha) in verified_history:
            return
        prior = read(previous_path)
        old_base = previous_path.parent
        if not plan.get("shot_id") or prior.get("shot_id") != plan["shot_id"]:
            raise ValueError("历史开场图必须来自同一镜号。")
        previous_white = prior["director_contract"]["white_model"]
        previous_entry = previous_white["scene_registration"][item["reference"]]
        if previous_entry.get("frame") != 0 or entry.get("frame") != 0 or previous_entry.get("reference_sha256") != image_sha:
            raise ValueError("历史开场图与原导演稿登记的 F000 图片指纹不符。")

        def cast_looks(doc):
            sources = doc["director_contract"]["white_model"]["image_sources"]
            return {actor: [(ref, sources[ref]["sha256"]) for ref in looks]
                    for actor, looks in doc["identity_map"].items()}

        if cast_looks(plan) != cast_looks(prior):
            raise ValueError("历史开场图的演员定妆已变。")
        _same_opening_geometry(plan, base, prior, old_base)
        old_geometry = load_geometry(prior, old_base)
        verify_image_slots(prior, None, old_base)
        verify_photo(prior, old_base, old_geometry)
        verify_creation_prompts(prior, old_base, old_geometry)
        review = previous_entry["cast_observation"]
        if review.get("sha256") != image_sha or review.get("frame") != 0:
            raise ValueError("历史开场图的逐人审片记录未指向这份实际图片。")
        observed_cast(prior, old_geometry, 0, review)
        verify_sources(prior, old_base, previous_entry, _ancestors=_ancestors | {selected_receipt})
        verified_history.add((key, image_sha))
    refs = {r["id"]: r for r in plan["references"] if r.get("kind") == "image"
            and (r.get("role") == "identity" or (r.get("provenance") or {}).get("kind") == "style_only")}
    plate = (base / entry["plate"]).resolve(strict=True)
    def check(receipt, seen):
        receipt = receipt.resolve(strict=True)
        if receipt in seen:
            raise ValueError("制图回执引用了自身。")
        data = read(receipt)
        spatial = 0
        for item in data["inputs"]:
            src = (receipt.parent / item["path"]).resolve(strict=True)
            sha = digest(src)
            if sha != item["sha256"]:
                raise ValueError("制图输入已变：" + src.name)
            role = item.get("role")
            if role == "white_model_frame" and src == plate:
                spatial += 1
            elif role in {"identity", "style"}:
                asset = refs.get(item.get("reference"), {})
                expected_role = "identity" if asset.get("role") == "identity" else "style"
                if (not asset or role != expected_role or sha != asset.get("sha256")
                        or (base / asset["path"]).resolve() != src):
                    raise ValueError("制图收到未登记的人物或风格原件：" + src.name)
            elif role == "archived_opening" and item.get("plan") and item.get("reference"):
                archived_opening(item, receipt, sha)
            elif role == "art_revision" and item.get("receipt"):
                if check(receipt.parent / item["receipt"], seen | {receipt}) != sha:
                    raise ValueError("修图输入并非这一首帧的上一版制图结果。")
            else:
                raise ValueError("制图有额外的空间或人形模型输入：" + src.name)
        if spatial != 1:
            raise ValueError("制图必须且只能用一张从原几何白模取出的真实首帧作空间依据。")
        original = (receipt.parent / data["output"]["path"]).resolve(strict=True)
        checksum = digest(original)
        if (checksum != data["output"]["sha256"] or not data.get("operation")
                or data.get("mode") != "generated_from_previs"
                or hashlib.sha256(data["prompt"].encode()).hexdigest() != data.get("prompt_sha256")):
            raise ValueError("制图版本、提示词或输出已变。")
        return checksum
    return check(base / entry["creation_receipt"], set())


def observed_cast(plan, geometry, frame, review):
    physical, visible, _, _ = geometry
    expected = {k: physical[k]["owner"] for k, frames in visible.items()
                if frame in frames and physical[k]["role"] == "actor"}
    marked = review.get("actors")
    if not isinstance(marked, dict) or set(marked) != set(expected) or not review.get("observer"):
        raise ValueError("须对实际画面中每一个可见人物占位逐项辨认。")
    for k, owner in expected.items():
        item = marked[k]
        if (item.get("owner") != owner or item.get("occupant") != "performer"
                or type(item.get("bodies")) is not int or item["bodies"] != 1 or item.get("proxy_visible") is not False):
            raise ValueError(k + " 原落点未由唯一的指定演员完整替换，或仍有几何残留。")
    if review.get("stray_proxies") != []:
        raise ValueError("实际画面仍有游离的木桩或几何体，或尚未核对残留。")
    return sorted(expected)


def reviewed_sources(plan, base, geometry, results, blender=None):
    refs = plan["director_contract"]["white_model"]["scene_registration"]
    for rid, entry in refs.items():
        verify_sources(plan, base, entry)
        results[rid]["native_camera_mae"] = verify_camera_plate(plan, base, entry, blender)
        review = entry.get("cast_observation", {})
        if review.get("sha256") != entry["reference_sha256"] or type(review.get("frame")) is not int or review["frame"] != 0:
            raise ValueError(rid + " 须逐人核对交审的这一张原图并记录其指纹。")
        results[rid]["actors"] = observed_cast(plan, geometry, 0, review)
    return results


def verify_camera_plate(plan, base, entry, blender=None):
    """Compare the actual photographic input with the native first frame, without saving the .blend."""
    import numpy as np
    from PIL import Image
    from proxy_space import blender_executable
    contract = plan["director_contract"]
    cache_file = base / contract["proxy_space"]["shot"]
    cache = read(cache_file)
    scene = read(base / contract["white_model"]["inventory_snapshot"])["scene"]
    blend = (cache_file.parent / cache["blend"]).resolve(strict=True)
    if digest(blend) != contract["white_model"]["source_sha256"]:
        raise ValueError("送交制图的摄影机来源工程已变。")
    with tempfile.TemporaryDirectory(prefix="ai-manga-first-frame-") as directory:
        native = Path(directory) / "native.png"
        script = Path(__file__).with_name("simple_solids.py")
        run = subprocess.run([blender_executable(blender), "-b", "--factory-startup", "--disable-autoexec", str(blend),
                              "--python-exit-code", "1", "-P", str(script), "--", scene, str(native), "first-frame"],
                             capture_output=True)
        if run.returncode or not native.is_file():
            reason = (run.stdout + run.stderr).decode("utf8", "replace").splitlines()
            detail = next((r for r in reversed(reason) if "Error:" in r and "script failed" not in r), "")
            raise ValueError("未能只读复核白模的真实摄影机首帧。" + detail)
        plate = base / entry["plate"]
        with Image.open(native) as original, Image.open(plate) as input_image:
            if original.size != input_image.size:
                raise ValueError("制图底片与白模原摄影机画幅不同。")
            def pixels(im):
                return np.asarray(im.convert("RGB").resize((160, 90), Image.Resampling.BOX), dtype=np.int16)
            error = float(np.abs(pixels(original) - pixels(input_image)).mean())
        if error > 3.5:
            raise ValueError(f"实际制图底片与原简单几何工程的摄影机首帧不同，通道均差 {error:.2f}/255。")
        return round(error, 3)


def photo_checks(plan, base, geometry, blender=None):
    from proxy_prompt import verify_photo, verify_creation_prompts
    row = check_cardinality(plan, base)
    if not row or not row["new_scene"]:
        return {}
    results = verify_photo(plan, base, geometry)
    verify_creation_prompts(plan, base, geometry)
    return reviewed_sources(plan, base, geometry, results, blender)


def coverage(project, root, blender=None):
    from proxy_space import verify_file
    rows, index = sequence(project, root)
    sources = project["series_review"].get("set_models", [])
    models, physical, assets = [], {}, {}
    for source in sources:
        dictionary = root / source["dictionary"]
        data = verify_file(dictionary, root / source["blend"], blender=blender)
        if data["blend_sha256"] != source["sha256"]:
            raise ValueError("布景工程不同于专为全季登记的版本。")
        native = data["by_id"]
        assets[str(dictionary.resolve())] = data
        if set(data["available_scenes"]) != set(data["scenes"]):
            raise ValueError("布景缓存未列出这份 Blender 工程的全部实际场景。")
        for location, record in source["locations"].items():
            if (not str(location).strip() or not record.get("anchors") or
                    any(k not in native or native[k]["scene"] != record["scene"] or native[k]["role"] in {"actor","prop"}
                        for k in record["anchors"])):
                raise ValueError(location + " 缺少同一实测布景的建筑、地面或地标编号。")
            physical.setdefault(location, []).append({"blend": source["blend"], **record})
        models.append({"blend": source["blend"], "sha256": data["blend_sha256"],
                       "native_scenes": data["available_scenes"], "simple_meshes": len(native)})
    scenes = []
    for scene in dict.fromkeys(r["scene"] for r in rows):
        block = [r for r in rows if r["scene"] == scene]
        info = index.get("scenes", {}).get(scene, {})
        places = list(dict.fromkeys(info.get("locations") or [r["location"] for r in block if r["location"]]))
        pending = [r["shot"] for r in block if r["pending_segments"]]
        outstanding, confirmed = [], set()
        for evidence in info.get("set_evidence", []):
            cache = assets.get(str((root / evidence["source"]).resolve()), {})
            if (not cache or not evidence.get("registered_objects") or evidence.get("location") not in places
                    or any(k not in cache["by_id"] or cache["by_id"][k]["scene"] != evidence["blender_scene"]
                           for k in evidence["registered_objects"])):
                raise ValueError(scene + " 的实景登记编号或原工程不符。")
            if any(m["scene"] == evidence["blender_scene"] and (root / m["blend"]).resolve() ==
                   ((root / evidence["source"]).parent / cache["blend"]).resolve()
                   for m in physical.get(evidence["location"], [])):
                confirmed.add(evidence["location"])
            outstanding.extend(evidence.get("additional_requirements", []))
        built = [k for k in places if k in confirmed]
        missing = [k for k in places if k not in confirmed]
        status = "verified" if places and not missing and not outstanding else "partial" if built else "unverified"
        scenes.append({"scene": scene, "title": info.get("title", scene), "shots": len(block), "status": status,
                       "locations": places, "verified_locations": built, "unverified_locations": missing,
                       "outstanding_set_details": outstanding, "pending_segments": pending})
    return {"storyboard_sha256": project["series_review"]["storyboard"]["sha256"], "shots": len(rows),
            "scene_count": len(scenes), "status_counts": dict(Counter(s["status"] for s in scenes)),
            "fully_modelled": all(s["status"] == "verified" for s in scenes),
            "models": models, "location_evidence": physical, "scenes": scenes, "sequence": rows}


def command(args):
    from shot_preflight import save_receipt
    from proxy_prompt import first_actor_cues, load_geometry, verify_objects
    import proxy_space
    if args.command == "scene-coverage":
        root = Path(args.project).resolve(strict=True)
        result = coverage(read(root / "project.json"), root, args.blender)
        out = Path(args.out).resolve()
        if out.exists() and (not out.is_file() or read(out).get("status_counts") is None):
            raise ValueError("请把场景覆盖报告写入独立文件。")
        save_receipt(out, result)
        print(result["scene_count"], "场", result["shots"], "镜", result["status_counts"])
        if not result["fully_modelled"]:
            raise SystemExit(1)
        return
    path = Path(args.plan).resolve(strict=True)
    plan, base = read(path), path.parent
    proxy_space.verify_plan(plan, base, blender=args.blender)
    geometry = load_geometry(plan, base)
    verify_objects(plan, geometry)
    if args.command == "actor-cues":
        print("\n".join(first_actor_cues(plan, geometry)))
    elif args.command == "check-cast-frame":
        evidence = Path(args.observation).resolve(strict=True)
        review = read(evidence)
        if (digest(evidence.parent / review["media"]) != review["sha256"] or review.get("shot") != plan["shot_id"]
                or type(review.get("frame")) is not int or not (0 <= review["frame"] <= geometry[2])):
            raise ValueError("审看记录与镜号、原件或帧号不符。")
        print(observed_cast(plan, geometry, review["frame"], review))
    else:
        row = check_cardinality(plan, base)
        if not row:
            raise ValueError("需要正式剧集的分镜顺序与场次。")
        check_set_for_shot(plan, base, row)
        result = photo_checks(plan, base, geometry, args.blender)
        if args.out:
            path_out = Path(args.out).resolve()
            if path_out.exists() and (not path_out.is_file() or read(path_out).get("format") != "ai-manga-scene-reference-check-v1"):
                raise ValueError("请将开场核验写入独立的报告文件。")
            save_receipt(path_out, {"format":"ai-manga-scene-reference-check-v1", "shot":row["shot"],
                                    "kind":"opening" if row["new_scene"] else "continuation", "verified":result})
        print(row["shot"], "F000" if row["new_scene"] else "上一镜实际末帧", "通过")
