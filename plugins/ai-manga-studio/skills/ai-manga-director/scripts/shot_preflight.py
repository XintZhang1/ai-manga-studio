"""Check the exact video prompt and its reviewed Blender blocking before submission."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path


from acting_budget import check_acting_budget, registered_capacity, units
from director_contract import render_prompt
import film_layout
import film_plate
import film_motion
import film_routes
import film_route_map
import prompt_detail
import production_lint
import blocking_board
import proxy_space
import proxy_prompt
import camera_path
import dialogue_camera
import scene_geometry
import scene_prompt_lint
import physical_review
import shot_join
import series_review
import previous_shot_reference
import seedance_compliance

class PromptLengthError(ValueError):
    rule = "PROMPT.CAP"


class PromptStructureError(ValueError):
    rule = "PROMPT.STRUCTURE"


class RenderedPromptError(ValueError):
    rule = "PROMPT.RENDERED"


NARRATIVE_HEADINGS = ("全局导演层", "素材职责与身份映射", "空间基线", "道具唯一性与持握", "声音约定",
                      "分时镜头与表演卡", "结束衔接")
SEGMENT_FIELDS = ("进入状态", "摄影", "动作路径", "可见表演", "声音", "表演目的", "情绪推进",
                  "节拍与触发", "面部起势/峰值/收束", "视线/身体/支撑", "呼吸与节奏", "表演落点", "禁止反应", "离开状态")
REFERENCE = re.compile(r"\{\{(?:Node [^{}\n]+|(?:Image|Video|Audio|Text|Mixed) \d+)\}\}")


def narrative_sections(prompt, *, focused=False, plan=None):
    """Check the sections emitted by the selected director manuscript."""
    from previs_direction import sections, selected
    if selected(plan or {}) or prompt.lstrip().startswith("【白模与摄影】"):
        try:
            return sections(prompt, plan if selected(plan or {}) else None)
        except ValueError as exc:
            raise PromptStructureError(str(exc)) from exc
    lines = [line.strip() for line in prompt.splitlines()]
    headings = [line[1:-1] for line in lines if line.startswith("【") and line.endswith("】")]
    if [h for h in headings if h in NARRATIVE_HEADINGS] != list(NARRATIVE_HEADINGS):
        raise PromptStructureError("实际导演词须按顺序保留这七个章节：" + "、".join(NARRATIVE_HEADINGS))
    timed = lines[lines.index("【分时镜头与表演卡】")+1:lines.index("【结束衔接】")]
    cuts = [i for i,line in enumerate(timed) if re.fullmatch(r"[0-9.]+–[0-9.]+s",line)]
    if not cuts or "[待补充]" in prompt:
        raise PromptStructureError("请补齐实际导演词中带时间窗的分拍表演与未填字段。")
    if focused is None:
        # A saved final text can predate the manuscript file. Accept the compact numbered
        # form only when it actually carries the numbered direction in every time window.
        blocks = [timed[a+1:b] for a,b in zip(cuts, cuts[1:]+[len(timed)])]
        focused = ("白模编号与职责" in lines and not any(line.startswith("表演目的：") for line in timed)
                   and all(any(re.match(r"^F\d+–(?:F)?\d+ 本拍白模约束", line) for line in block)
                           for block in blocks))
    for start,end in zip(cuts, cuts[1:]+[len(timed)]):
        names = [line.split("：",1)[0] for line in timed[start+1:end] if "：" in line]
        expected = SEGMENT_FIELDS[:5] + SEGMENT_FIELDS[-1:] if focused else SEGMENT_FIELDS
        if [x for x in names if x in SEGMENT_FIELDS] != list(expected):
            raise PromptStructureError(f"{timed[start]} 的实发字段应依次为：" + "、".join(expected))
    if headings[-1] != "结束衔接" or "摄影排演的空间标记。以下每个时刻" in prompt:
        raise PromptStructureError("实际导演词应以结束衔接收尾，测量日志留在预演工程。")
    return len(cuts)


def match_director_plan(prompt, plan, *, bound_text=None, base=None):
    from white_model_contract import uses_on_camera
    beats = narrative_sections(prompt, focused=uses_on_camera(plan), plan=plan)
    terms = plan.get("director_contract", {}).get("retired_prompt_terms", [])
    if not isinstance(terms, list) or any(not isinstance(term, str) or not term.strip() for term in terms):
        raise RenderedPromptError("retired_prompt_terms 须为本镜撤回的非空文字列表。")
    remaining = [term for term in terms if term in prompt]
    if remaining:
        raise RenderedPromptError("实际导演词仍含本镜已撤回的文字：" + "、".join(remaining))
    expected = render_prompt(plan, base).strip()
    # Canvas binds the node mentions to model-specific media names before dispatch.
    if bound_text is not None:
        # The Web editor may insert spaces directly around a media chip.
        chips = re.compile(r"[ \t]*(" + REFERENCE.pattern + r")[ \t]*")
        matches = chips.sub(r"\1", expected) == chips.sub(r"\1", bound_text.strip())
    else:
        matches = REFERENCE.split(expected) == REFERENCE.split(prompt.strip())
    if not matches:
        raise RenderedPromptError("实际导演词与结构化原稿的编译结果不一致。请修改原稿再编译。")
    return beats


from sd25_release import canvas_reference_orders


def canvas_draft_prompt(plan, snapshot=None, *, base=None, blender=None, budget=None, review_only=False):
    """Prepare the exact text for an MCP draft, or verify its persisted text and reference roles."""
    from sd25_compiler import compile_initial, require_structured
    if plan.get("format") == "sd25-shot/1":
        if snapshot is not None:
            raise ValueError("请使用 sd25-readback 对照官方终稿核对实际节点。")
        return compile_initial(plan, Path(base or "."))
    if snapshot is None:
        require_structured(plan)
    import local_retirement
    from character_binding import audit as audit_cast
    retired = local_retirement.for_plan(plan,base)
    character_binding = audit_cast(plan, base, snapshot, enforce=not review_only)
    node = snapshot.get("node", snapshot) if snapshot is not None else None
    actual_prompt = (node.get("data", {}).get("params", {}).get("prompt") or "") if node else None
    expected = render_prompt(plan, base)
    physical = physical_review.require(physical_review.inspect(
        plan, base, expected if snapshot is None else actual_prompt, blender=blender))
    facing = dialogue_camera.require_pass(dialogue_camera.check(plan, base, blender=blender, prompt=actual_prompt))
    scenery = scene_geometry.require_pass(scene_geometry.check(plan, base, blender=blender))
    scene_prompt = scene_prompt_lint.require_pass(scene_prompt_lint.check(
        plan, base, expected if node is None else actual_prompt, snapshot=snapshot, scenery=scenery, blender=blender,
    ))
    serial = series_review.check(plan,base,snapshot)
    series_review.settings(plan,snapshot)
    endpoints = series_review.endpoint_images(plan,base)
    video_references = previous_shot_reference.check(plan, base, snapshot, require_continuation=not review_only)
    check_compliance = seedance_compliance.review if review_only else seedance_compliance.require
    compliance = check_compliance(plan, base, snapshot)
    spatial_dictionary = proxy_space.verify_plan(plan, base, blender=blender)
    camera_sweep = camera_path.verify_plan(plan, base, blender=blender) if spatial_dictionary else None
    continuous = shot_join.verify_plan(
        plan, base, blender=blender,
        require_return_alignment=bool((video_references or {}).get("same_scene_continuation")),
    )
    correction = film_routes.appearance_retake(plan, snapshot, base=base)
    fresh = (plan.get("director_contract",{}).get("white_model") or {}).get("simple_solids")
    if fresh and not correction:
        from simple_solids import verify
        verify(plan,base,snapshot)
    film_routes.check_draft_spatial_video(plan)
    declared = {ref.get("node") for ref in plan["references"]}
    for ref in plan["references"]:
        if not ref.get("node") or "{{Node " + ref["node"] + "}}" not in ref["purpose"]:
            raise RenderedPromptError(f"素材「{ref['id']}」的职责与登记节点不对应。")
    mentions = {m[7:-2] for m in REFERENCE.findall(expected) if m.startswith("{{Node ")}
    if declared != mentions or any(not m.startswith("{{Node ") for m in REFERENCE.findall(expected)):
        raise RenderedPromptError("MCP 导演稿的每项素材须用真实节点 ID 登记并在对应职责中引用。")
    params = node["data"]["params"] if node is not None else {}
    prompt = params["prompt"] if node is not None else expected
    if not isinstance(prompt, str):
        raise RenderedPromptError("画布节点缺少可读的实际导演词。")
    canonical = prompt
    if node is not None:
        if params.get("model") != plan["model"] or (plan.get("canvas_node") and node.get("id") != plan["canvas_node"]):
            raise RenderedPromptError("节点或模型与本镜导演稿不符。")
        orders = canvas_reference_orders(params)
        connected = {key for order in orders.values() for key in order}
        if declared != connected:
            raise RenderedPromptError("实际入边与导演稿不一致。缺少 " + str(sorted(declared-connected)) +
                                      "，多出 " + str(sorted(connected-declared)))
        def source(match):
            kind, index = match.group()[2:-2].split(" ", 1)
            if kind == "Node":
                return match.group()
            slot = int(index) - 1
            order = orders[kind.lower()]
            if not 0 <= slot < len(order):
                raise RenderedPromptError(f"节点回读无法解析素材编号 {match.group()}。")
            return "{{Node " + order[slot] + "}}"
        canonical = REFERENCE.sub(source, prompt)
    correspondence = proxy_prompt.verify(plan, base, snapshot, canonical)
    beats = match_director_plan(prompt, plan, bound_text=canonical, base=base)
    detail = prompt_detail.measure(plan, prompt, plan["model"], params.get("modeType") or plan.get("input_mode"), snapshot,
                                   **(budget or draft_budget(plan, base)))
    return {"status": "reviewed_local" if review_only else "draft_checked",
            "shot": plan["shot_id"], "node": node["id"] if node is not None else None,
            **({"local_retirement":retired} if retired else {}),
            **({"series_review":serial} if serial else {}), **({"endpoint_images":endpoints} if endpoints else {}),
            **({"character_binding":character_binding} if character_binding else {}),
            **({"video_reference_limits":video_references} if video_references else {}),
            **({"seedance_compliance":compliance} if compliance else {}),
            **({"appearance_retake": correction} if correction is not None else {}),
            **({"proxy_space": spatial_dictionary} if spatial_dictionary is not None else {}),
            **({"camera_clearance": camera_sweep} if camera_sweep is not None else {}),
            **({"dialogue_camera": facing} if facing is not None else {}),
            **({"scene_geometry": scenery} if scenery is not None else {}),
            **({"physical_blocking": physical} if physical["status"] == "pass" else {}),
            **({"scene_prompt": scene_prompt} if scene_prompt is not None else {}),
            **({"shot_join": continuous} if continuous is not None else {}),
            **({"proxy_prompt": correspondence} if correspondence else {}),
            "acting_cards": beats, "references": sorted(declared), "prompt": prompt, "prompt_detail": detail}


def draft_command(args):
    output = Path(args.out).resolve()
    inputs = [Path(name).resolve() for name in (args.plan, args.node_readback) if name]
    if output in inputs:
        raise ValueError("请为草稿回执选择独立的输出路径。")
    try:
        plan = read(inputs[0])
        result = canvas_draft_prompt(plan, read(inputs[1]) if args.node_readback else None, base=inputs[0].parent,
                                     blender=getattr(args, "blender", None), review_only=args.review_only)
    except (KeyError, ValueError, OSError) as exc:
        report = {"status": "blocked", "rule": getattr(exc, "rule", "PROMPT.RENDERED"), "reason": str(exc)}
        from character_binding import CharacterBindingError
        if isinstance(exc, CharacterBindingError):
            report["character_binding"] = exc.report
        if isinstance(exc, seedance_compliance.ComplianceBlocked):
            report["seedance_compliance"] = exc.compliance
        if isinstance(exc, scene_prompt_lint.ScenePromptError):
            report["scene_prompt"] = exc.scene_prompt
        if isinstance(exc, physical_review.PhysicalGateError):
            report["physical_blocking"] = exc.physical_blocking
        save_receipt(output, report)
        raise
    save_receipt(output, result)
    status = "本地导演稿核对完成" if args.review_only else "草稿核验通过"
    if result.get("stage")=="initial":
        print(f"{result['shot_id']} 初编通过，下一步为官方 sd25-pe 调优。")
    else:
        print(f"{result['shot']}：{status}，{result['acting_cards']} 拍。")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(path):
    with Path(path).open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def model_budget(spec, base, shot, model, mode):
    cap = read(base/spec["model_contract"])
    contract = cap.get("inputContract", cap)
    if contract.get("model") != model or not cap.get("source"):
        raise ValueError(f"{shot}: expected a sourced input contract for {model}")
    unit = cap["unit"]
    limit = contract["promptSchema"].get("maxLength")
    basis = "model_schema"
    if limit is not None and (type(limit) is not int or limit <= 0):
        raise ValueError(f"{shot}: invalid model prompt limit")
    editor_limit = cap.get("editor_max_length")
    if editor_limit is not None:
        if type(editor_limit) is not int or editor_limit <= 0:
            raise ValueError(f"{shot}: invalid editor limit")
        if limit is None or editor_limit < limit:
            limit, basis = editor_limit, "editor"
    mode = mode or cap.get("input_mode")
    if limit is None:
        basis = "not_published"
    return cap, contract, unit, limit, basis, mode


def draft_budget(plan, base=None):
    spec = plan.get("preflight") or {}
    at = Path(base or ".")
    if isinstance(spec, str):
        path = (at / spec).resolve(strict=True)
        spec, at = read(path), path.parent
    mode = plan.get("input_mode")
    if spec.get("model_contract"):
        _, _, unit, limit, _, _ = model_budget(spec, at, plan.get("shot_id"), plan.get("model"), mode)
        return dict(limit=limit, unit=unit)
    return dict(limit=registered_capacity(plan.get("model"), provider=plan.get("provider")), unit="codepoints")


def acting_budget_command(args):
    plan = read(args.plan) if args.plan else {"workflow":"film"}
    at = Path(args.plan).parent if args.plan else Path(args.prompt).parent
    text = Path(args.prompt).read_bytes().decode("utf-8-sig")
    report = check_acting_budget(plan, text, **draft_budget(plan, at))
    print(json.dumps(report, ensure_ascii=False, indent=2))


def media_info(path):
    try:
        import av
    except ImportError:
        exe = shutil.which("ffprobe")
        if not exe:
            raise ValueError("Use a Python environment with PyAV, or put ffprobe on PATH to inspect the rendered movie")
        result = subprocess.run([exe,"-v","error","-select_streams","v:0","-count_frames",
                                 "-show_entries","stream=width,height,avg_frame_rate,nb_read_frames",
                                 "-of","json",str(path)],check=True,capture_output=True,text=True)
        st = json.loads(result.stdout)["streams"][0]
        return int(st["width"]),int(st["height"]),Fraction(st["avg_frame_rate"]),int(st["nb_read_frames"])
    with av.open(str(path)) as con:
        st = con.streams.video[0]
        return st.width, st.height, st.average_rate, sum(1 for _ in con.decode(video=0))


def camera_still_matches(video, still, index):
    """Compare an exported layout still with its actual reviewed camera frame."""
    try:
        import av
    except ImportError:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise ValueError("Checking a Blender still needs PyAV or ffmpeg")
        def sample(path, frame):
            graph = f"select=eq(n\\,{frame}),scale=64:36:flags=area,format=rgb24"
            return subprocess.check_output([exe, "-v", "error", "-i", str(path), "-vf", graph,
                "-frames:v", "1", "-f", "rawvideo", "pipe:1"])
    else:
        def sample(path, frame):
            with av.open(str(path)) as video_file:
                for n, picture in enumerate(video_file.decode(video=0)):
                    if n == frame:
                        return picture.reformat(width=64, height=36, format="rgb24",
                                                interpolation="AREA").to_ndarray().tobytes()
            return b""
    a, b = sample(video, index), sample(still, 0)
    return len(a) == len(b) == 64*36*3 and sum(abs(x-y) for x,y in zip(a,b)) / len(a) <= 3.5


def blender_input(spec, base, hashes, frames, reference_nodes, reference_files, node_readback,
                  master=None, stages=None, prompt="", declared_nodes=None, white_model=None):
    ref = spec.get("blender_reference")
    if not isinstance(ref, dict) or not ref.get("file"):
        raise ValueError("Attach a Blender camera still or the playblast from this shot before generation")
    path = (base / ref["file"]).resolve()
    digest = sha(path)
    if ref.get("sha256") != digest or ref.get("preview_sha256") != hashes["preview"]:
        raise ValueError("The Blender reference has changed since the current camera review")
    board = board_node = None
    board_ids = []
    board_paths = set()
    board_nodes = set()
    if master:
        marked = ref.get("number_board")
        if not isinstance(marked, dict) or not marked.get("file"):
            raise ValueError("本镜缺少带编号的占位参考图与逐项动作说明；请用 film-board 导出。")
        board = (base/marked["file"]).resolve()
        board_node = marked.get("node")
        proofs = []
        for item in (marked, *ref.get("additional_boards", [])):
            file = (base/item["file"]).resolve()
            if file in board_paths or (item.get("node") and item["node"] in board_nodes):
                raise ValueError("同一镜的互补编号图应来自不同的实际参考。")
            proofs.append(blocking_board.verify(file, item.get("frame"), stages, master))
            board_paths.add(file)
            board_nodes.add(item.get("node"))
        roles = blocking_board.combined_entries(proofs)
        blocking_board.verify_prompt(roles, prompt, white_model=white_model)
        board_ids = [entry["id"] for entry in roles]
        extras = {r["id"] for r in roles if r["kind"] == "extra"}
        film = film_layout.read(master)
        native_shot = next(row for row in film["shots"] if row["id"] == stages["film_source"]["shot"])
        required = set(stages.get("visible_background_ids", [])) | set(native_shot.get("visible_background_ids", []))
        if not required <= extras:
            raise ValueError("本镜有计划入画的群演未在任何机位参考上标到真人站位。")
        if board == path:
            if ref.get("frame") != marked.get("frame") or board_node != ref.get("node"):
                raise ValueError("单镜引用与编号图的帧号或节点不一致。")
        else:
            film_plate.verify(path, ref.get("set_plate"), ref.get("frame"), stages, master)
            if path.suffix.lower() == ".mp4" and media_info(path) != (stages["width"], stages["height"], stages["fps"], frames):
                raise ValueError("连续净景参考的分辨率、帧率或帧数与导演已审看的原机位不一致。")
    elif digest != hashes["preview"]:
        frame = ref.get("frame")
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"} or type(frame) is not int or not 0 <= frame < frames:
            raise ValueError("For a Blender still, identify the reviewed camera frame within this shot")
        if not camera_still_matches(base / spec["preview"], path, frame):
            raise ValueError("The attached still does not match the claimed Blender camera frame")
    target = ref.get("node")
    all_bound = reference_nodes
    if node_readback is not None:
        node = node_readback.get("node", node_readback)
        if ref.get("target_node") != node.get("id") or not ref.get("target_node"):
            raise ValueError("The live input readback belongs to a different video node")
        params = node.get("data", {}).get("params", {})
        if master and path.suffix.lower() == ".mp4" and target not in {
                item.get("nodeId") for item in (params.get("videoList") or []) if isinstance(item, dict)}:
            raise ValueError("本镜连续空间参考须实际连入视频参考。")
        if board:
            live_prompt = params.get("prompt")
            if not isinstance(live_prompt, str) or REFERENCE.split(live_prompt.strip()) != REFERENCE.split(prompt.strip()):
                raise ValueError("画布视频节点上的实际提示词与已核对的编号导演稿不一致。")
            if not board_nodes <= {i.get("nodeId") for i in (params.get("imageList") or []) if isinstance(i, dict)}:
                raise ValueError("本镜的编号图没有全部连入视频节点的图片参考。")
        reference_nodes = {item.get("nodeId") for field in ("imageList", "videoList")
                           for item in (params.get(field) or []) if isinstance(item, dict)}
        all_bound = reference_nodes | {item.get("nodeId") for field in ("audioList", "textList")
                                       for item in (params.get(field) or []) if isinstance(item, dict)}
    if reference_nodes is not None:
        if not target or target not in reference_nodes or (board and (None in board_nodes or not board_nodes <= set(reference_nodes))):
            raise ValueError("The video input list does not contain this shot's reviewed Blender reference")
        if board and declared_nodes and set(all_bound) != declared_nodes:
            raise ValueError("节点连入的素材与导演稿不同，请移除残留旧参考或为新素材补上职责。")
        route = "canvas_readback" if node_readback is not None else "canvas_package"
    elif reference_files is not None:
        files = {Path(p).resolve() for p in reference_files}
        if path not in files or not board_paths <= files:
            raise ValueError("The generation package does not include this shot's reviewed Blender reference")
        route = "media_package"
    else:
        raise ValueError("Read back the video node's input list before submitting the shot")
    result = {"file": ref["file"], "sha256": digest, "node": target, "route": route}
    if board:
        result["numbered_objects"] = board_ids
        result["board_node"] = board_node
        if len(board_nodes) > 1:
            result["board_nodes"] = sorted(n for n in board_nodes if n)
    return result


def inspect(spec, base, prompt, shot, model, seconds, fps, **options):
    try:
        return _inspect(spec,base,prompt,shot,model,seconds,fps,**options)
    except (KeyError,ValueError,OSError,subprocess.CalledProcessError) as exc:
        if options.get("for_submission",True) and not hasattr(exc,"report"):
            try:
                exc.report = production_lint.native_failure(spec,Path(base),exc)
            except (OSError,KeyError,ValueError,TypeError):
                exc.report = {"status":"blocked","rule":getattr(exc,"rule","RUN.INPUTS"),"reason":str(exc)}
        raise


def _inspect(spec, base, prompt, shot, model, seconds, fps, *, for_submission=True,
            reference_nodes=None, reference_files=None, node_readback=None, film_master=None, film_shot=None):
    from sd25_compiler import is_sd25
    if for_submission and is_sd25(model):
        raise ValueError("Seedance 2.5 正式送拍须用 sd25-run 核对官方终稿、真实节点、飞书预演与导演本人对本版的批准。")
    if isinstance(spec, str):
        path = (Path(base)/spec).resolve()
        spec, base = read(path), path.parent
    if not isinstance(spec, dict):
        raise ValueError(f"{shot}: add the current model limit and the reviewed Blender take before generation")
    if spec["shot"] != shot or spec["model"] != model:
        raise ValueError(f"{shot}: preflight identifies a different shot or model")
    base = Path(base)
    ref = spec.get("blender_reference") or {}
    if for_submission and node_readback is None and ref.get("canvas_readback"):
        node_readback = read(base / ref["canvas_readback"])
    snapshot = node_readback or {}
    mode = snapshot.get("node", snapshot).get("data", {}).get("params", {}).get("modeType")
    cap, contract, unit, limit, basis, mode = model_budget(spec, base, shot, model, mode)
    count = units(prompt, unit)
    manuscript = spec.get("director_plan")
    plan = read(base/manuscript) if manuscript else {}
    plan_base = (base / manuscript).parent if manuscript else base
    video_references = previous_shot_reference.check(plan or {"model": model}, plan_base, node_readback,
                                                      require_continuation=for_submission)
    same_scene_video = bool((video_references or {}).get("same_scene_continuation"))
    if same_scene_video and node_readback is None:
        raise previous_shot_reference.ReferenceVideoError("正式接拍须回读画布节点及实际前置视频槽。")
    compliance = None
    from director_contract import project_context
    if for_submission and "series_review" in project_context(base)[0] and not manuscript:
        raise series_review.SeriesError("正式剧集送拍必须提供导演稿和当前画布回读。")
    if for_submission and not manuscript:
        scene_prompt_lint.require_pass(scene_prompt_lint.check(
            {"workflow": spec.get("workflow", "film")}, base, prompt, snapshot=node_readback,
        ))
    numbered = "white_model" in plan.get("director_contract", {})
    if not prompt.strip():
        raise PromptStructureError(f"{shot} 的实际送拍文字为空。")
    if limit is not None and count > limit:
        raise PromptLengthError(f"{shot}: Python counts {count} {unit}, exceeding the model field limit of {limit}.")
    declared_nodes = None
    structure = {}
    live = snapshot.get("node", snapshot).get("data", {}).get("params", {}).get("prompt")
    if node_readback is not None and manuscript and (not isinstance(live, str) or not live.strip()):
        raise RenderedPromptError("送拍节点缺少实际提示词。")
    if isinstance(live, str) and physical_review.prompt_digest(live) != physical_review.prompt_digest(prompt):
        raise RenderedPromptError("送拍文字与当前画布节点的实际文字不符。")
    physical = None
    motion_inputs = None
    if for_submission:
        compliance_plan = plan or {"model": model, "seedance_compliance": spec.get("seedance_compliance")}
        compliance = seedance_compliance.require(compliance_plan, plan_base, node_readback)
        if seedance_compliance.applies(model) and not compliance and (reference_files or reference_nodes):
            raise ValueError("有参考素材时须登记其类型和原件，再核对 Seedance 合规回执。")
    if manuscript:
        context, _ = production_lint.read_object(spec.get("production_lint"), base)
        if "workflow" not in plan and context.get("workflow"):
            plan["workflow"] = context["workflow"]
        checked_cast = None
        if for_submission:
            from character_binding import audit as audit_cast
            layout_path = film_master or film_layout.path_for_shot(base, spec)
            checked_cast = audit_cast(plan, plan_base, node_readback, layout=film_layout.read(layout_path) if layout_path else None)
        declared_nodes = {r["node"] for r in plan.get("references", []) if r.get("node")}
        if film_master or film_layout.path_for_shot(base,spec):
            plan["film_layout"]=True
        if plan["duration_seconds"] != seconds or plan.get("fps", fps) != fps:
            raise ValueError(f"{shot}: director manuscript and Blender durations or frame rates differ")
        if for_submission:
            plan_base = (base / manuscript).parent
            serial = series_review.check(plan,plan_base,node_readback)
            series_review.settings(plan,node_readback)
            series_review.endpoint_images(plan,plan_base)
            if serial:
                return series_review.preflight(spec,base,plan,plan_base,node_readback,prompt,count,limit,basis,unit)
        if for_submission and film_routes.applies(plan):
            if numbered and not isinstance(spec.get("blocking_motion"), dict):
                raise film_motion.MotionLintError("MOTION_BINDING", "逐号白模送拍须登记 blocking_motion 原件。")
            reference_base = plan_base if numbered or "appearance_retake" in plan.get("director_contract", {}) else base
            motion_inputs = film_routes.check_inputs(plan, reference_base, base/spec["preview"], node_readback,
                                                    reference_files, reference_nodes, spec.get("blocking_motion"), spec_base=base)
        correspondence = proxy_prompt.verify(plan, (base / manuscript).parent, node_readback, prompt)
        checked = None
        if node_readback is not None and numbered:
            checked = canvas_draft_prompt(plan,node_readback,base=plan_base,budget=dict(limit=limit, unit=unit),
                                          review_only=not for_submission)
            if checked["prompt"] != prompt:
                raise RenderedPromptError("送拍文字须取自本次节点回读。")
        physical = (checked.get("physical_blocking") if checked is not None else
                    physical_review.require(physical_review.inspect(plan, plan_base, live or prompt)))
        scene_prompt = (checked.get("scene_prompt") if checked is not None else
                        scene_prompt_lint.require_pass(scene_prompt_lint.check(
                            plan, plan_base, prompt, snapshot=node_readback,
                        )))
        structure = {"director_format": "ai-manga", "acting_cards": match_director_plan(prompt, plan, base=(base/manuscript).parent)}
        if scene_prompt:
            structure["scene_prompt"] = scene_prompt
        if checked_cast:
            structure["character_binding"] = checked_cast
        if correspondence:
            structure["proxy_prompt"] = correspondence
        if for_submission:
            facing = (checked.get("dialogue_camera") if checked is not None else
                      dialogue_camera.require_pass(dialogue_camera.check(plan, plan_base, prompt=prompt)))
            if facing is not None:
                structure["dialogue_camera"] = facing
            scenery = (checked.get("scene_geometry") if checked is not None else
                       scene_geometry.require_pass(scene_geometry.check(plan, plan_base)))
            if scenery is not None:
                structure["scene_geometry"] = scenery
            join = shot_join.verify_plan(
                plan, plan_base, base / spec['blend'] if spec.get('blend') else None,
                require_return_alignment=same_scene_video,
            )
            if join: structure['shot_join'] = join
        if for_submission and (proxy_space.required(plan) or film_routes.applies(plan)):
            structure["proxy_space"] = proxy_space.verify_plan(plan, (base / manuscript).parent, base / spec["blend"])
            structure["camera_clearance"] = camera_path.verify_plan(plan, (base / manuscript).parent)
        if film_routes.applies(plan):
            structure["prompt_detail"] = prompt_detail.measure(plan, prompt, model, mode, node_readback, limit=limit, unit=unit)
        if for_submission and film_routes.applies(plan):
            structure["topdown_routes"] = film_route_map.check(plan, base, snapshot=node_readback, package=reference_files,
                connected=reference_nodes, shot=film_shot or shot, layout_path=film_master or film_layout.path_for_shot(base,spec),
                require_binding=True)
            from film_preproduction import require
            structure["film_preproduction"] = require(film_master or film_layout.path_for_shot(base,spec),
                                                      plan,(base/manuscript).parent,node_readback)
    elif model == "kling-v4" and contract.get("provider") == "LibTV":
        structure = {"director_format": "ai-manga", "acting_cards": narrative_sections(prompt)}
    if video_references:
        structure["video_reference_limits"] = video_references
    if not manuscript:
        physical = physical_review.require(physical_review.inspect({**spec, "shot_id": shot}, base, live or prompt))
    if physical and physical["status"] == "pass":
        structure["physical_blocking"] = physical
    if compliance:
        structure["seedance_compliance"] = compliance
    if for_submission and not manuscript:
        context, _ = production_lint.read_object(spec.get("production_lint"), base)
        if (context.get("workflow", spec.get("workflow", "film")) == "film"
                or context.get("blender_proxy") or spec.get("proxy_space")):
            raise proxy_space.ProxySpaceError("使用 Blender 占位的送拍规格须关联含编号空间字典的 director_plan。")
    blend, video, layout = [base/spec[k] for k in ("blend","preview","layout")]
    review = spec["review"]
    hashes = {k:sha(path) for k,path in (("blend",blend),("preview",video),("layout",layout))}
    if review.get("artifacts") != hashes or review.get("status") != "reviewed":
        raise ValueError(f"{shot}: review the current Blender project and rendered blocking")
    if not all(isinstance(review.get(k),str) and review[k].strip() for k in ("space","action","camera","join")):
        raise ValueError(f"{shot}: record the observed space, action, camera and join in the playblast")
    with blend.open("rb") as src:
        header = src.read(12)
    # Blender also supports zstd- and gzip-compressed .blend files.
    if blend.suffix.lower() != ".blend" or not header.startswith((b"BLENDER",b"\x28\xb5\x2f\xfd",b"\x1f\x8b")):
        raise ValueError(f"{shot}: expected an editable Blender project")
    stages = read(layout)
    n = round(seconds*fps)
    if stages.get("shot") != shot or stages.get("fps") != fps or stages.get("frames") != n:
        raise ValueError(f"{shot}: Blender shot, frame rate or duration does not match the requested clip")
    w,h,rate,frames = media_info(video)
    if (w,h)!=(stages["width"],stages["height"]) or rate != fps or frames != n:
        raise ValueError(f"{shot}: actual playblast does not cover the specified camera timeline")
    evidence = {}
    status = "reviewed_local"
    if for_submission:
        master=film_master or film_layout.path_for_shot(base,spec)
        if master:evidence["film_source"]=film_layout.shot_evidence(master,stages,prompt,film_shot)
        evidence["blocking_motion"] = film_motion.verify(spec, base, hashes, stages, master, node_readback,
                                                        reference_files, prompt, plan, reference_nodes, motion_inputs=motion_inputs)
        if not evidence["blocking_motion"].get("local_only") and reference_nodes is not None and spec["blocking_motion"].get("node") not in reference_nodes:
            raise film_motion.MotionLintError("MOTION_BINDING", "待创建的生成节点连接清单遗漏了本镜完整的站位运动视频")
        evidence["blender_input"] = blender_input(spec, base, hashes, frames, reference_nodes, reference_files, node_readback,
                                                 master=master, stages=stages, prompt=prompt, declared_nodes=declared_nodes,
                                                 white_model=plan.get("director_contract", {}).get("white_model"))
        if node_readback is not None:
            live_node = node_readback.get("node", node_readback)
            params = live_node.get("data", {}).get("params", {})
            settings = params.get("settings") or {}
            if settings.get("resolution") is not None and str(settings["resolution"]).lower() != "720p":
                raise ValueError("待生成节点的实际分辨率须为用户指定的 720p")
            if settings.get("duration") is not None and float(settings["duration"]) != seconds:
                raise ValueError("待生成节点的实际时长与整段站位视频不符")
        report = production_lint.submission(spec,base,plan,{**structure,**evidence},prompt,node_readback,reference_files,hashes)
        if report["status"] != "ready":
            raise production_lint.LintBlocked(report)
        evidence["production_lint"] = report
        status = "ready"
    return {**structure, **evidence, "status":status,"shot":shot,"model":model,"limit_source":cap["source"],"limit_basis":basis,"unit":unit,
            "count":count,"limit":limit,"share":round(count/limit,5) if limit is not None else None,"python_characters":len(prompt),
            "utf16_units":units(prompt,"utf16"),"utf8_bytes":units(prompt,"utf8_bytes"),
            "prompt_sha256":hashlib.sha256(prompt.encode("utf8")).hexdigest(),"artifacts":hashes,
            "fps":fps,"frames":frames,"preview_dimensions":[w,h],"review":{k:review[k] for k in ("space","action","camera","join")}}


def save_receipt(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as tmp:
        temp = Path(tmp.name)
        tmp.write((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf8"))
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def command(args):
    spec_path = Path(args.spec).resolve()
    output = Path(args.out).resolve()
    prompt_path = Path(args.prompt).resolve()
    if output in (spec_path, prompt_path):
        raise ValueError("The receipt needs its own output file")
    try:
        spec = read(spec_path)
        prompt = prompt_path.read_bytes().decode("utf-8-sig")
        snapshot = read(args.node_readback) if getattr(args, "node_readback", None) else None
        result = inspect(spec, spec_path.parent, prompt, spec["shot"], spec["model"], spec["seconds"], spec["fps"],
                         for_submission=not getattr(args, "review_only", False), node_readback=snapshot)
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        save_receipt(output, getattr(exc, "report", None) or {"status": "blocked", "reason": str(exc), **({"rule": exc.rule} if hasattr(exc, "rule") else {})})
        raise
    save_receipt(output, result)
    capacity = f"/{result['limit']}" if result['limit'] is not None else ""
    print(f"{result['shot']}: {result['count']}{capacity} {result['unit']}, {result['frames']} reviewed frames")
