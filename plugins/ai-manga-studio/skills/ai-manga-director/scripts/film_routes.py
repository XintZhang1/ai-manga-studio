"""Keep movie rehearsals local and render actor-specific geography into the submitted script."""
from pathlib import Path
import re
from urllib.parse import urlsplit

import film_layout


FREEDOM = "演员按现场发生的事情自行决定步幅、步频、重心、肩胯、手势、表情、呼吸和衣发余势。"
FIELDS = ("start_at","via","end_at","facing","trigger","action","occlusion")
GENERIC = {"往前走","向前走","继续走","往前走两步","自然走动","向前移动","原位","起点","终点","目的地","同上","无","待补充"}
VIDEO_SUFFIXES = {".mp4",".mov",".webm",".avi",".m4v",".mkv"}
VIDEO_ROLES = {"approved_live_action","original_live_action"}
BLENDER_SOURCES = {"cast_blocking", "blender_previs", "blender_spatial", "blender_render_video"}
GHOST_VIDEO = re.compile(r"(?:编号图和预演视频|预演视频与参考图|这段白模运动视频|全程带人站位运动预演|(?:参考|观看|依照|跟着|按|使用|对应|依据)(?:本镜|所附|上传的|这段|完整的)?(?:白模|站位|占位|Blender)(?:运动|动作|预演)?视频)",re.I)


def applies(plan):
    workflow = plan.get("workflow")
    if workflow:
        return workflow == "film"
    return not (plan.get("dance_reference_policy") or plan.get("scene_edit"))


def beat_line(route, beat):
    return (f"F{beat['first']:03}–F{beat['last']:03} {route['id']} {route['actor']}。"
            f"从{beat['start_at']}，经{beat['via']}，到{beat['end_at']}。朝向与视线：{beat['facing']}。"
            f"诱因：{beat['trigger']}。人的回应：{beat['action']}。遮挡与再现：{beat['occlusion']}。")


def prompt_lines(plan):
    routes = plan.get("director_contract",{}).get("actor_routes")
    if routes is None: return []
    lines = ["【人物运动轨迹】", FREEDOM]
    for route in routes:
        for beat in route["beats"]:
            lines.append(beat_line(route,beat))
    if not routes: lines.append("本镜为空景，画面中没有演员。")
    return lines


def facts(plan, frames, prompt):
    import previs_direction
    led = previs_direction.selected(plan)
    contract = plan.get("director_contract",{})
    objects = contract.get("blocking_objects",[])
    routes = contract.get("actor_routes")
    visible = {o["id"] for o in objects if o.get("kind") in {"cast","extra"}}
    cast = set(plan.get("identity_map",{}))
    staged = {actor for segment in plan.get("segments",[])
              for edge in ("entry_state","exit_state") for actor in segment.get(edge,{}).get("characters",{})}
    empty = routes == [] and not (cast or staged or visible) and contract.get("empty_set") is True
    if not isinstance(routes,list): routes = []
    people = [r for r in routes if isinstance(r,dict)]
    ids = [r.get("id") for r in people]
    named = {r.get("actor") for r in people} | set(ids)
    coverage = (empty or (bool(people) and len(people)==len(routes)==len(set(ids)) and all(ids)
                and visible<=set(ids) and (cast | staged)<=named
                and all(isinstance(r.get("actor"),str) and r["actor"].strip() for r in people)))
    window = wording = positions = coverage
    for route in people:
        beats = route.get("beats")
        if not isinstance(beats,list) or not beats:
            window = wording = positions = False
            continue
        last = None
        for beat in beats:
            if not isinstance(beat,dict):
                window = wording = positions = False
                continue
            first,end = beat.get("first"),beat.get("last")
            if (type(first) is not int or type(end) is not int or not 0<=first<=end<frames or
                    (last and (type(last.get("last")) is not int or first!=last["last"]+1))): window=False
            if last and last.get("end_at")!=beat.get("start_at"): positions=False
            if any(not isinstance(beat.get(k),str) or len(beat[k].strip())<2 or beat[k].strip() in GENERIC for k in FIELDS):
                positions=False
            elif beat["start_at"]==beat["end_at"] and beat.get("mode")!="hold":
                positions=False
            try:
                if not led and beat_line(route,beat) not in prompt: wording=False
            except (ValueError,TypeError,KeyError):
                wording=False
            last=beat
        if (route.get("actor") in cast or route.get("id") in cast) and (not isinstance(beats[0],dict) or not isinstance(beats[-1],dict)
                or beats[0].get("first")!=0 or beats[-1].get("last")!=frames-1):
            window=False
    if led:
        reference = contract["white_model"]["reference"]
        white_bound = "【" + reference + "】" in prompt and previs_direction.AUTHORITY in prompt
        route_bound = not people or any(
            "【" + ref["id"] + "】" in prompt and (ref.get("provenance") or {}).get("kind") == "blender_route_map"
            for ref in plan.get("references", [])
        )
        wording = wording and white_bound and route_bound
    elif empty:
        wording = "本镜为空景，画面中没有演员。" in prompt
    return {"cast_routes":coverage, "route_times":window, "route_landmarks":positions,
            "route_prompt":wording and (led or "【人物运动轨迹】" in prompt) and
                           ("white_model" in contract or not GHOST_VIDEO.search(prompt)),
            "authority":positions and wording, "freedom":(previs_direction.PERFORMANCE if led else FREEDOM) in prompt,
            "acting_choice":positions and wording}


def is_movie_file(path):
    if path.suffix.lower() in VIDEO_SUFFIXES: return True
    with path.open("rb") as media: header = media.read(12)
    return header[4:8]==b"ftyp" or header[:4]==bytes.fromhex("1a45dfa3") or header[8:12]==b"AVI "


def check_draft_spatial_video(plan):
    """Apply the film's registered white-model choice before writing a manual canvas draft."""
    if plan.get("workflow") != "film":
        return
    from film_motion import MotionLintError
    selected = (plan.get("director_contract", {}).get("white_model") or {}).get("reference")
    for ref in plan.get("references", []):
        provenance = (ref.get("provenance") or {}).get("kind")
        video = ref.get("kind") == "video" or str(ref.get("node", "")).startswith("v-")
        describes_previs = (ref.get("role") == "layout" and provenance not in VIDEO_ROLES and
                            re.search(r"Blender|白模|占位预演|站位预演", str(ref.get("purpose", "")), re.I))
        if video and (provenance in BLENDER_SOURCES or describes_previs):
            simple = ((plan["director_contract"].get("appearance_retake") or {}).get("spatial_mode") == "simple_solids"
                      or bool(plan["director_contract"]["white_model"].get("simple_solids")))
            if not selected or selected != ref.get("id") or provenance != ("simple_solids" if simple else "cast_blocking"):
                raise MotionLintError("FILM.NO_PREVIS_VIDEO", "本镜草稿将未登记的空间预演接入了视频参考：" + str(ref.get("id")))


class AppearanceRetakeError(ValueError):
    rule = "FILM.APPEARANCE_RETAKE"


def appearance_retake(plan, snapshot=None, *, connected=None, package=None, base=None):
    """Check the chosen still-image correction for a take rejected for visible proxies."""
    contract = plan.get("director_contract", {})
    if "appearance_retake" not in contract:
        return None
    fix = contract["appearance_retake"]
    if not isinstance(fix, dict) or fix.get("spatial_mode") not in ("stills_only", "simple_solids"):
        raise AppearanceRetakeError("外观返修须登记本次选用的空间参考方式。")
    retired = fix.get("retired_nodes")
    if not isinstance(retired, list) or not retired or not all(isinstance(n, str) and n.strip() for n in retired):
        raise AppearanceRetakeError("请登记本次退回的空间参考节点。")
    refs = plan.get("references", [])
    declared = {r.get("node") for r in refs}
    video_node = None
    solid = {}
    if fix["spatial_mode"] == "simple_solids":
        import simple_solids
        try:
            solid = simple_solids.verify(plan, base, snapshot)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise AppearanceRetakeError("简立体核验失败：" + str(exc)) from exc
        video_node = solid["video_node"]
    if declared.intersection(retired) or any((r.get("kind") == "video" or str(r.get("node")).startswith("v-"))
                                             and r.get("node") != video_node for r in refs):
        raise AppearanceRetakeError("导演稿仍引用未经本次核验的视频或已退回的参考节点。")
    scenes = [r for r in refs if r.get("id") == fix.get("scene_reference")]
    if len(scenes) != 1:
        raise AppearanceRetakeError("本次复试缺少独立的实景与群演外观参考图。")
    scene = scenes[0]
    scene_image = (scene.get("role") == "scene" or
                   (scene.get("role") == "layout" and scene.get("provenance", {}).get("kind") == "scene_image"))
    scene_node = scene.get("node")
    if (scene.get("kind") != "image" or not scene_image or not scene_node
            or sum(r.get("node") == scene_node for r in refs) != 1):
        raise AppearanceRetakeError("场景外观须绑定独立图片节点，身份图和走线图各自单列。")
    if connected is not None and (scene_node not in connected or set(retired).intersection(connected)
                                  or (video_node and video_node not in connected)
                                  or any(str(n).startswith("v-") and n != video_node for n in connected)):
        raise AppearanceRetakeError("生成连线缺少本镜场景外观参考或包含已退回的节点。")
    if package is not None:
        files = {Path(p).resolve(strict=True) for p in package}
        movies = {film_layout.digest(p) for p in files if is_movie_file(p)}
        if not scene.get("path") or (base / scene["path"]).resolve() not in files or movies != (
                {solid["video_sha256"]} if video_node else set()):
            raise AppearanceRetakeError("复试上传包中的视频或场景图与本次实核的素材不符。")
    if snapshot is not None:
        params = snapshot.get("node", snapshot).get("data", {}).get("params", {})
        for kind in ("image", "video", "audio", "text", "mixed"):
            rows = params.get(kind + "List", [])
            if kind == "mixed" and "mixedList" not in params:
                # Draft nodes may expose only the combined slot order. The individual
                # media lists above identify the actual connected nodes and their types.
                if "mixedListOrder" not in params:
                    continue
                rows = [dict(nodeId=r["nodeId"], mediaType=source)
                        for source in ("image", "video", "audio") for r in params.get(source + "List", [])]
            if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get("nodeId"), str) for r in rows):
                raise AppearanceRetakeError(f"{kind}List 中有无法识别的实际输入。")
            nodes = [r["nodeId"] for r in rows]
            order = params.get(kind + "ListOrder", nodes)
            if not isinstance(order, list) or any(not isinstance(n, str) for n in order) or sorted(order) != sorted(nodes):
                raise AppearanceRetakeError(f"{kind}ListOrder 与实际素材不一致，需回读本次绑定。")
            if (set(retired).intersection(nodes) or any(n.startswith("v-") and n != video_node for n in nodes)
                    or (video_node in nodes and kind not in ("video", "mixed"))
                    or (kind == "video" and nodes != ([video_node] if video_node else []))):
                raise AppearanceRetakeError(f"{kind}List 中仍有退回的节点或视频。")
            if kind == "image" and nodes.count(scene_node) != 1:
                raise AppearanceRetakeError("实际图片栏缺少本次登记的场景与群演外观图。")
            if kind == "mixed" and rows:
                if [r["nodeId"] for r in rows if r.get("mediaType") == "video"] != ([video_node] if video_node else []):
                    raise AppearanceRetakeError("混合参考栏的视频与本次已核验的视频选择不符。")
                if [r.get("mediaType") for r in rows if r["nodeId"] == scene_node] != ["image"]:
                    raise AppearanceRetakeError("混合参考栏没有以图片绑定同一场景外观节点。")
    return {"scene_node": scene_node, "spatial_mode": fix["spatial_mode"], "retired_nodes": retired, **solid}


def actual_video_refs(plan,base):
    """Positive evidence for independent live-action inputs; a renamed rehearsal is never eligible."""
    approved = {}
    for ref in plan.get("references",[]):
        p = ref.get("provenance") or {}
        if p.get("kind") not in VIDEO_ROLES: continue
        path = (base / p["source_path"]).resolve(strict=True)
        record = film_layout.read(base / p["source_receipt"])
        digest = film_layout.digest(path)
        if (p.get("sha256")!=digest or record.get("sha256")!=digest or not record.get("resource_id")
                or not record.get("task_id") or record.get("node_id")!=ref.get("node")
                or path.with_suffix(".motion.json").exists() or path.with_suffix(".plate.json").exists()):
            raise ValueError("真人视频参考的来源与实际文件不符")
        approved[ref.get("node")] = (digest, record["resource_id"], p.get("url"))
    return approved


def numbered_reference(plan, base, reviewed, blocking, snapshot, package, connected, spec_base):
    """Resolve the selected shot's rehearsal, independent scene inventory and submitted bytes."""
    from film_motion import MotionLintError, receipt, media_key
    from white_model_contract import compile_white_model_contract
    config = plan["director_contract"]["white_model"]
    if not isinstance(config, dict) or not config.get("reference"):
        raise MotionLintError("MOTION_SOURCE", "逐号白模必须指明唯一的视频参考 reference。")
    refs = [ref for ref in plan["references"] if ref.get("id") == config["reference"]]
    if len(refs) != 1 or (refs[0].get("provenance") or {}).get("kind") != "cast_blocking":
        raise MotionLintError("MOTION_SOURCE", "逐号白模参考须对应唯一的 cast_blocking 预演。")
    ref = refs[0]
    node = ref.get("node")
    video = (base / ref["path"]).resolve(strict=True)
    original = base / ref["provenance"]["source_path"] if ref["provenance"].get("source_path") else reviewed or video
    proof = film_layout.read(receipt(original))
    digest = film_layout.digest(original)
    shot = plan.get("layout_shot") or plan["shot_id"]
    if (proof.get("kind") != "cast_blocking" or proof.get("shot") != shot or proof.get("sha256") != digest
            or film_layout.digest(video) != digest or (reviewed and film_layout.digest(reviewed) != digest)
            or not proof.get("blend_sha256")
            or config.get("source_sha256") != proof["blend_sha256"]):
        raise MotionLintError("MOTION_SOURCE", "逐号白模的镜号、导演清单、源工程或已审预演文件指纹不符。")
    if not config.get("inventory_snapshot"):
        raise MotionLintError("MOTION_SOURCE", "逐号白模缺少同版工程独立导出的对象清单。")
    inventory = film_layout.read(base / config["inventory_snapshot"])
    span = proof.get("native_frames") or proof.get("frames")
    frames = inventory.get("sampled_frames") or []
    cameras = inventory.get("cameras_at_sampled_frames") or []
    if (not proof.get("camera") or not proof.get("scene") or inventory.get("scene") != proof["scene"]
            or span != [inventory.get("frame_start"), inventory.get("frame_end")]
            or not frames or frames[0] != span[0] or frames[-1] != span[-1]
            or frames != sorted(set(frames)) or cameras != [proof["camera"]] * len(frames)):
        raise MotionLintError("MOTION_SOURCE", "独立库存的场景、取样帧段或当镜摄影机与预演回执不符。")
    annotations = compile_white_model_contract(config, inventory)
    if blocking is not None:
        if not blocking.get("file") or film_layout.digest(spec_base / blocking["file"]) != digest or blocking.get("node") != node:
            raise MotionLintError("MOTION_BINDING", "blocking_motion 与导演稿选择的白模原件不一致。")
    if package is not None and digest not in {film_layout.digest(p) for p in package if is_movie_file(Path(p))}:
        raise MotionLintError("MOTION_BINDING", "送拍素材包缺少本镜登记的预演原件。")
    if connected is not None and (not node or node not in connected):
        raise MotionLintError("MOTION_BINDING", "画布连线缺少逐号白模参考节点。")
    if snapshot is not None:
        params = snapshot.get("node", snapshot).get("data", {}).get("params", {})
        rows = [r for r in params.get("videoList") or [] if isinstance(r, dict) and r.get("nodeId") == node]
        if not node or len(rows) != 1:
            raise MotionLintError("MOTION_BINDING", "实际视频栏必须绑定一次当前逐号白模。")
        upload = (blocking or {}).get("upload") or {}
        if isinstance(upload, str):
            upload = film_layout.read(spec_base / upload)
        row = rows[0]
        if (upload.get("status") != "completed" or upload.get("nodeId") != node
                or upload.get("sha256") != digest or upload.get("original_sha256") != digest
                or not upload.get("resourceId") or not media_key(upload.get("url"))
                or media_key(row.get("url")) != media_key(upload["url"])
                or (row.get("resourceId") and row["resourceId"] != upload["resourceId"])):
            raise MotionLintError("MOTION_BINDING", "实际白模素材的原件校验、上传资源或回读地址不符。")
        submitted = params.get("prompt", "")
        from previs_direction import selected
        if selected(plan):
            from proxy_prompt import check_chip, check_prompt_objects
            check_chip(ref["id"],node,params,submitted)
            check_prompt_objects(config,submitted)
            return ref,digest
        token_options = {"{{Node " + node + "}}"}
        for field, order in (("Video", params.get("videoListOrder") or [r.get("nodeId") for r in params["videoList"]]),
                             ("Mixed", params.get("mixedListOrder") or [])):
            if order.count(node) == 1:
                token_options.add("{{" + field + " " + str(order.index(node) + 1) + "}}")
        label = "【" + ref["id"] + "】："
        if not any(line.startswith(label) and any(token in line for token in token_options)
                   for line in submitted.splitlines()):
            raise MotionLintError("MOTION_DIRECTION", "实际导演稿中逐号白模的职责行未绑定该视频。")
        lines = list(annotations["beat_text"].values())
        contract = plan["director_contract"]
        if "blocking_objects" in contract:
            from blocking_board import verify_prompt
            verify_prompt(contract["blocking_objects"], submitted, white_model=config)
        else:
            lines.extend(annotations["global_text"].splitlines())
        if any(line not in submitted for line in lines):
            raise MotionLintError("MOTION_DIRECTION", "实际节点提示词缺少已审逐号职责或分拍白模约束。")
    return ref, digest


def check_inputs(plan,base,local_file=None,snapshot=None,package=None,connected=None,legacy=None, *, spec_base=None):
    from film_motion import MotionLintError,media_key
    correction = appearance_retake(plan, snapshot, connected=connected, package=package, base=base)
    approved = actual_video_refs(plan,base)
    numbered = "white_model" in plan.get("director_contract", {})
    selected = None
    selected_hash = None
    if not correction and (plan.get("director_contract",{}).get("white_model") or {}).get("simple_solids"):
        from simple_solids import verify
        correction = {"spatial_mode":"simple_solids",**verify(plan,base,snapshot)}
    if correction and correction["spatial_mode"] == "simple_solids":
        selected = next(r for r in plan["references"] if r.get("node") == correction["video_node"])
        selected_hash = correction["video_sha256"]
        if local_file and film_layout.digest(local_file) != selected_hash:
            raise AppearanceRetakeError("已审的本镜视频与简立体工程实渲原件不一致。")
        if legacy and (legacy.get("node") != selected["node"] or not legacy.get("file")
                       or film_layout.digest((spec_base or base) / legacy["file"]) != selected_hash):
            raise AppearanceRetakeError("blocking_motion 指向其他视频。")
    elif numbered:
        selected, selected_hash = numbered_reference(plan, base, local_file, legacy, snapshot, package, connected, spec_base or base)
    denied = {legacy.get("node")} if not numbered and isinstance(legacy,dict) and legacy.get("node") else set()
    videos_allowed = set(approved)
    if selected and selected.get("node"):
        if selected["node"] in approved:
            raise MotionLintError("MOTION_BINDING", "同一视频节点不能兼作真人原件与白模。")
        videos_allowed.add(selected["node"])
    def stop(what):
        raise MotionLintError("FILM.NO_PREVIS_VIDEO","电影白模仅供本地审看。"+what)
    if denied & set(approved): stop("真人参考错误地指向旧白模节点。")
    for ref in plan.get("references",[]):
        if ref is selected:
            continue
        node = ref.get("node","")
        if (node in denied or (node.startswith("v-") and node not in approved)
                or (ref.get("provenance") or {}).get("kind") in BLENDER_SOURCES
                or GHOST_VIDEO.search(str(ref.get("purpose","")))):
            stop("导演稿仍声明了旧视频参考："+str(ref.get("id",node)))
    if connected is not None and any(n in denied or (str(n).startswith("v-") and n not in videos_allowed) for n in connected):
        stop("画布连线仍含白模或来源未核实的视频。")
    if package is not None:
        forbidden_digest = film_layout.digest(local_file) if local_file else None
        allowed_hashes = {v[0] for v in approved.values()}
        for item in package:
            path=Path(item).resolve(strict=True)
            if is_movie_file(path):
                digest=film_layout.digest(path)
                if selected_hash and digest == selected_hash:
                    continue
                if (digest==forbidden_digest or digest not in allowed_hashes or path.with_suffix(".motion.json").exists()
                        or path.with_suffix(".plate.json").exists()): stop("上传包中包含了预演或未经核实的视频："+path.name)
    if snapshot is not None:
        node=snapshot.get("node",snapshot)
        params=node.get("data",{}).get("params",{})
        if not node.get("id") or not isinstance(params.get("imageList"),list):
            stop("需要实际视频节点的输入回读。")
        videos=params.get("videoList",[])
        if not isinstance(videos,list): stop("视频输入列表无法核实。")
        for v in videos:
            if selected and isinstance(v,dict) and v.get("nodeId") == selected.get("node"):
                continue
            if not isinstance(v,dict) or v.get("nodeId") not in approved: stop("实际视频参考栏中有白模或未知视频。")
            _,rid,url=approved[v["nodeId"]]
            if not (v.get("resourceId")==rid or (media_key(url) and media_key(v.get("url"))==media_key(url))):
                stop("实际视频参考素材与已核实的真人原件不同。")
        ids={v["nodeId"] for v in videos}
        for item in params.get("mixedList") or []:
            if not isinstance(item, dict): continue
            nid = item.get("nodeId", "")
            looks_video = nid.startswith("v-") or Path(urlsplit(item.get("url") or "").path).suffix.lower() in VIDEO_SUFFIXES
            if item.get("mediaType") == "video" or looks_video:
                if item.get("mediaType") != "video" or nid not in ids:
                    stop("混合素材栏含未核实或伪装的视频。")
                source = next(v for v in videos if v["nodeId"] == nid)
                if media_key(item.get("url")) != media_key(source.get("url")):
                    stop("混合视频素材和视频栏所指原件不同。")
        for field in ("imageList","audioList","textList"):
            for item in params.get(field) or []:
                if not isinstance(item,dict): continue
                nid=item.get("nodeId","")
                if (nid in denied or nid.startswith("v-") or Path(urlsplit(item.get("url") or "").path).suffix.lower() in VIDEO_SUFFIXES):
                    stop("其他参考栏中混入了视频。")
        for value in (params.get("mixedListOrder") or [])+(params.get("videoListOrder") or []):
            if value in denied or (str(value).startswith("v-") and value not in ids): stop("素材顺序中残留视频。")
        if not videos and re.search(r"\{\{Video\s",params.get("prompt",""),re.I): stop("实际提示词仍引用视频槽位。")
    return {**({"appearance_retake": correction} if correction is not None else {}),
            "policy":"numbered_white_model" if numbered else "film_text_routes",
            "local_only":not numbered,"verified_video_inputs":len(approved) + int(numbered),"input_check":
            "live" if snapshot is not None else "package" if package is not None else "canvas_plan"}
