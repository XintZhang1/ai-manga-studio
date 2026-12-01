"""A staged, source-indexed rulebook. Display coverage and artistic decisions remain independent."""
import hashlib
import json
from pathlib import Path
import re

import film_layout
import frame_review
import film_routes
import canvas_cleanup
import proxy_space
import proxy_prompt
import camera_path
import shot_join
from director_contract import generation_resolution


ROOT = Path(__file__).resolve().parents[1]
STAGES = ("plan", "submit", "return", "assemble", "deliver")
SCOPE_NAMES = {"all":"所有项目","film":"剧情电影","appearance_retake":"白模外观退片的代表镜复试","rehearsal_ref":"独立视频控制工作流","dance":"原舞项目","rescene":"保留表演换景","actors":"有演员",
               "props":"有道具","dialogue":"有台词","locomotion":"步行或奔跑","physics":"人物物理预演",
               "music":"连续原曲","depth":"LibTV 原舞动捕","case_1a":"1A 原案例","web_free":"网页手点免费",
               "kling":"可灵官方","libtv":"LibTV","seedance_web_images":"Seedance 2.0 网页图片参考","addon":"使用 Blender 插件","retake":"局部重拍",
               "gap":"发现接镜缺口","canvas":"清理画布","obsolete_canvas":"已弃用画布版本","joins":"多镜剪接","handoff":"需外部交接"}
AUTHORITY = ("起点与落点", "路线与朝向", "接触及事件先后", "摄影机与遮挡")
SCOPE_NAMES.update(serial="逐镜正式剧集", whole_film="整片统一预演", previs_led="完整白模主导实发导演词",retirement="已登记本地回收清单")
SCOPE_NAMES["numbered_video"] = "送拍编号白模视频的镜头"
SCOPE_NAMES["blender_proxy"] = "使用 Blender 几何占位的镜头或布景"
SCOPE_NAMES["dialogue_camera"] = "含对白的 Blender 剧情镜头"
SCOPE_NAMES["scene_geometry"] = "新搭建或调整的 Blender 剧情布景"
SCOPE_NAMES["physical_blocking"] = "发生承重、穿越或交接变化，或命中已登记物理经验的镜头"
SCOPE_NAMES["scene_prompt"] = "剧情镜头实际取景与提示词"
SCOPE_NAMES["seedance_video_ref"] = "Seedance 视频参考"
SCOPE_NAMES["return_alignment"] = "沿上一镜实际回片校准白模的 Seedance 接续镜头"
SCOPE_NAMES["seedance_compliance"] = "Seedance 图像、视频与音频参考"
SCOPE_NAMES["character_binding"] = "LibTV 剧情镜头的注册出镜人物"
SCOPE_NAMES['continuous_shot'] = '从上一镜的同一故事时刻接拍'
FREEDOM = ("步幅与步频", "重心与肩胯", "手臂与手势", "表情与呼吸", "衣发余势")
ANCHOR = "演员依据现场自行重新表演"
PROXY = r"(?:白模|人偶|占位|预演|骨架|Blender)"
MOVEMENT = r"(?:步态|关节|摆臂|步频|肢体|身体节奏|动作|姿势|步伐)"
COPY = re.compile(r"(?:严格|完全|机械|精确|照着|按照|依照|跟随|复刻|复制|照搬|逐帧)[^。；;，,\n]{0,18}" + PROXY
                  + r"[^。；;，,\n]{0,18}" + MOVEMENT + "|" + MOVEMENT
                  + r"[^。；;，,\n]{0,10}(?:遵循|照搬|同步|跟随|复刻|复制)[^。；;，,\n]{0,5}" + PROXY + "|"
                  + PROXY + r"[^。；;，,\n]{0,9}" + MOVEMENT + r"[^。；;，,\n]{0,7}(?:一比一|逐帧复制|逐帧复刻|完全一致)|"
                  + r"(?:步态|步频|摆臂|关节)[^。；;，,\n]{0,12}(?:与白模一致|逐帧对齐|恒定不变)|(?:每隔|固定每)\s*\d+\s*帧(?:走|迈|踏)一步", re.I)
NEGATION = re.compile(r"(?:不要|不应|不能|不得|禁止|避免|切勿|无需|不|舍弃|排除|挡住|忽略)[^。；;，,\n]{0,15}$")
PLACEHOLDERS = {"通过", "合格", "已审", "自然", "良好", "ok", "pass", "todo", "待补充"}


def rules():
    result = []
    for line in (ROOT / "assets/production-lint.tsv").read_text("utf8").splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            stage, scope, sources = line[1:].split("|")
            if stage not in STAGES or scope not in SCOPE_NAMES or not all((ROOT/f).is_file() for f in sources.split(",")):
                raise ValueError("核验清单中的阶段、范围或依据文件无效：" + line)
            continue
        code, check, what = line.split("|")
        result.append(dict(id=code, stage=stage, scope=scope, check=check, test=what, sources=sources.split(",")))
    if len({r["id"] for r in result}) != len(result):
        raise ValueError("Duplicate production rule")
    return result


def direction_line(plan, reference):
    block = plan.get("director_contract", {}).get("blocking_authority") or {}
    if not reference or block.get("reference") != reference:
        return ""
    body = "这段白模运动视频仅规定" + "、".join(block.get("space", [])) + "。"
    body += ANCHOR + "，独立决定" + "、".join(block.get("actor", [])) + "。忽略白模逐帧关节姿势及机械走路节奏。"
    return body


def choices(plan):
    return (plan.get("director_contract", {}).get("blocking_authority") or {}).get("events") or []


def event_line(event):
    return (f"演员自主表演 F{event['first']:03}–F{event['last']:03}，{event['performer']}。"
            f"现场诱因：{event['trigger']}。演员选择：{event['choice']}。可见回应：{event['response']}。空间落点：{event['landing']}。")


def conflicts(text):
    for match in COPY.finditer(text):
        prefix = text[max(0, match.start()-20):match.start()]
        if not NEGATION.search(prefix) and not re.search(r"(?:不得|不要|不能|避免|禁止|忽略)", match.group()):
            return match.group()
    return None


def repeated_gait(plan):
    seen = set()
    for segment in plan.get("segments", []):
        card = segment.get("performance_card", {})
        directions = "。".join(str(v) for v in (segment.get("performance",""), card.get("gaze_body",""), card.get("breath_rhythm","")))
        current = {s.strip() for s in re.split("[。；;，,！\\n]", directions)
                   if re.search(r"支撑脚先接体重|(?:摆臂|步频|膝角|步幅).{0,8}(?:固定|恒定|精确到|每一帧)",s)
                   and not re.search("避免|禁止|不要|无需|无须|不规定",s)}
        if seen & current: return sorted(seen & current)[0]
        seen.update(current)
    return None


def actor_facts(plan, ref, frames, prompt):
    section = plan.get("director_contract", {}).get("blocking_authority") or {}
    refs = [r for r in plan.get("references", []) if r.get("id") == section.get("reference")]
    linked = len(refs) == 1 and (refs[0].get("node") == ref["node"] if ref.get("node") else
             bool(ref.get("file") and refs[0].get("path") and Path(refs[0]["path"]).as_posix() == Path(ref["file"]).as_posix()))
    space = set(section.get("space", ()))
    actor = set(section.get("actor", ()))
    line = direction_line(plan, section.get("reference"))
    role = plan.get("director_contract", {}).get("reference_roles", {}).get(section.get("reference"), {})
    wording = str(role.get("provides") or "") + " " + prompt
    conflict = conflicts(wording)
    events = choices(plan)
    cast = set(plan.get("identity_map") or {})
    valid = bool(events) and all(isinstance(e, dict) and e.get("performer") in cast
        and type(e.get("first")) is int and type(e.get("last")) is int and 0 <= e["first"] <= e["last"] < frames
        and all(concrete(e.get(k)) for k in ("trigger", "choice", "response", "landing"))
        and event_line(e) in prompt for e in events)
    if not cast:
        valid = section.get("empty_set") is True and not events
    repeat = repeated_gait(plan)
    return {"authority": bool(linked and space == set(AUTHORITY) and line in prompt),
            "freedom": bool(linked and actor == set(FREEDOM) and line in prompt),
            "contradiction": ("存在机械跟随指令："+conflict) if conflict else True,
            "gait_variety": ("多段重复规定同一真人步态："+repeat) if repeat else True, "acting_choice": valid}


def concrete(value):
    return isinstance(value, str) and value.strip().lower() not in PLACEHOLDERS and len(value.strip()) >= 4


def read_object(value, base):
    if isinstance(value, str) and value:
        file = (base / value).resolve()
        return film_layout.read(file), file.parent
    return (value if isinstance(value, dict) else {}), base


def tags_for(context, plan):
    tags = {"all"}
    workflow = context.get("workflow") or plan.get("workflow") or ("dance" if plan.get("dance_reference_policy")
               else "rescene" if plan.get("scene_edit") else "film")
    if workflow not in {"film", "dance", "rescene", "existing_edit"}:
        raise ValueError("需选择作品实际工作流 film、dance、rescene 或 existing_edit")
    tags.add(workflow)
    if context.get("serial"):tags.add("serial")
    elif workflow=="film":tags.add("whole_film")
    if context.get("local_retirement"):tags.add("retirement")
    if (plan.get("director_contract",{}).get("white_model") or {}).get("prompt_mode")=="previs_led":tags.add("previs_led")
    if proxy_prompt.applies(plan): tags.add("numbered_video")
    if "appearance_retake" in plan.get("director_contract", {}): tags.add("appearance_retake")
    if proxy_space.required(plan) or context.get("blender_proxy"): tags.add("blender_proxy")
    if plan.get('director_contract', {}).get('shot_join') or context.get('continuous_shot'): tags.add('continuous_shot')
    if workflow in {"dance","rescene"}: tags.add("rehearsal_ref")
    provider = context.get("provider") or plan.get("platform")
    if provider == "KlingAI": tags.add("kling")
    if provider == "LibTV": tags.add("libtv")
    if context.get("channel") == "web_free": tags.add("web_free")
    if context.get("seedance_web_images"): tags.add("seedance_web_images")
    if context.get("seedance_video_ref"): tags.add("seedance_video_ref")
    if context.get("return_alignment"): tags.add("return_alignment")
    if context.get("seedance_compliance"): tags.add("seedance_compliance")
    if context.get("dialogue_camera"): tags.add("dialogue_camera")
    if context.get("scene_geometry"): tags.add("scene_geometry")
    if context.get("physical_blocking"): tags.add("physical_blocking")
    if context.get("scene_prompt"): tags.add("scene_prompt")
    if context.get("character_binding"): tags.add("character_binding")
    if (context.get("obsolete_nodes") or context.get("canvas_cleanup")
            or (context.get("retake") and provider == "LibTV")):
        tags.update(("obsolete_canvas","canvas"))
    if context.get("physics_scope_id") or plan.get("physics_scope_id"): tags.add("physics")
    if workflow == "dance" and provider == "LibTV": tags.add("depth")
    if context.get("case") == "1A": tags.add("case_1a")
    if context.get("uses_addon"): tags.add("addon")
    if context.get("master_music") or workflow == "dance": tags.add("music")
    if context.get("actors") or plan.get("identity_map"): tags.add("actors")
    if context.get("props") or plan.get("director_contract", {}).get("props"): tags.add("props")
    if context.get("dialogue") or plan.get("lines"): tags.add("dialogue")
    if context.get("locomotion") or any(re.search("走近|走过|行走|迈步|过桥|步行|跑步|两小步", str(s.get("action",""))) for s in plan.get("segments", [])): tags.add("locomotion")
    for tag in ("retake","gap","canvas","joins","handoff"):
        if context.get(tag): tags.add(tag)
    return tags


def observation(record, base, stage, count, subject, hashes):
    if not isinstance(record, dict): return "unreviewed", "缺少这条要求的实证记录"
    decision = record.get("status")
    if decision == "fail": return "fail", str(record.get("observation") or "实际审查未通过")
    if decision != "pass" or not concrete(record.get("observation")):
        return "unreviewed", "需写具体观察并给出判断"
    if not subject or record.get("subject_sha256") != subject:
        return "unreviewed", "观察未绑定当前导演稿或当前回片"
    evidence = record.get("evidence") or {}
    if not isinstance(evidence, dict) or not evidence.get("file"):
        return "unreviewed", "缺少实际检查依据"
    path = (base / evidence["file"]).resolve()
    if path not in hashes: hashes[path] = film_layout.digest(path) if path.is_file() else None
    if not hashes[path] or hashes[path] != evidence.get("sha256"):
        return "unreviewed", "所引证的文件不存在或版本不同"
    if stage in {"return","assemble","deliver"}:
        span = record.get("frames")
        if (not count or not isinstance(span,list) or len(span)!=2 or not all(type(n) is int for n in span)
                or not 0 <= span[0] <= span[1] < count):
            return "unreviewed","需标明本片实际审查定位的帧段"
    return "pass", record["observation"]


class LintBlocked(ValueError):
    def __init__(self, report):
        self.report = report
        bad = [r["id"] for status in ("fail","unreviewed") for r in report["rules"] if r["status"] == status]
        super().__init__("制作 Lint 未通过：" + "、".join(bad[:7]) + f"（共 {len(bad)} 项）")


def evaluate(stage, context, base, plan, facts, subject, count):
    tags = tags_for(context, plan)
    active = {"plan","submit"} if stage == "submit" else {stage}
    out = []; hashes = {}; notes = context.get("observations") or {}
    duplicate_notes = {}
    for code, note in notes.items():
        if isinstance(note,dict) and concrete(note.get("observation")):
            duplicate_notes.setdefault(note["observation"].strip(),set()).add(code)
    for rule in rules():
        if rule["stage"] not in active: continue
        scope = rule["scope"]; check = rule["check"]
        if scope not in tags:
            status, detail = "not_applicable", "本镜不触发 " + scope
        elif check == "observation":
            note = notes.get(rule["id"])
            status, detail = observation(note, base, rule["stage"], count, subject, hashes)
            if status == "pass" and len(duplicate_notes.get(note["observation"].strip(), ())) > 1:
                status, detail = "unreviewed", "不同规则须有各自的实际观察"
        elif check not in facts or facts[check] is None:
            status, detail = "unreviewed", "尚无本阶段相应的实际输入或核验结果"
        else:
            status = "pass" if facts[check] is True else "fail"
            detail = "已核对实际输入" if status == "pass" else str(facts[check] or "实际输入未满足本条要求")
        row = {**rule, "status": status, "detail": detail}
        if check == "observation" and isinstance(notes.get(rule["id"]), dict):
            row["frames"] = notes[rule["id"]].get("frames")
        out.append(row)
    bad = any(r["status"] in {"unreviewed","fail"} for r in out)
    return {"format":"ai-manga-production-lint-v1","stage":stage,"subject_sha256":subject,"frames":count,
            "status":"blocked" if bad else "ready","rules":out}


def seedance_image_approval(params):
    images = params.get("imageList") or []
    mixed = [row for row in params.get("mixedList") or [] if isinstance(row, dict) and row.get("mediaType") == "image"]
    by_id = {row.get("nodeId"): row for row in mixed}
    if any(not isinstance(row, dict) or not row.get("nodeId") for row in images):
        return "有参考图缺少真实节点编号"
    slots = {row["nodeId"]: row for row in images}
    order = params.get("imageListOrder") or list(slots)
    if (not slots or len(slots) != len(images) or len(order) != len(slots)
            or set(order) != set(slots) or len(by_id) != len(mixed) or by_id.keys() != slots.keys()):
        return "画布图片与本次素材校验的节点列表不同，请重新读取当前生成节点"
    unresolved = []
    for index, node_id in enumerate(order, 1):
        row = by_id[node_id]
        checked = row.get("complianceCheckedAtMs")
        source_time = row.get("sourceCreatedAtMs")
        same_source = bool(slots[node_id].get("url")) and slots[node_id]["url"] == row.get("url")
        current = type(checked) in (int, float) and checked > 0 and (
            source_time is None or type(source_time) in (int, float) and checked >= source_time)
        approved = bool(row.get("assetId")) or row.get("compliantExempt") is True
        if not (same_source and current and approved):
            unresolved.append(f"第 {index} 张 {node_id}")
    if unresolved:
        return "以下图片缺少当前原件的平台通过或免检记录，须核对网页实际提示：" + "、".join(unresolved)
    return True


def submission(spec, base, plan, native, prompt, snapshot, package, hashes):
    context, at = read_object(spec.get("production_lint"), base)
    context = canvas_cleanup.for_stage(context, at, spec, base)
    master = native.get("film_source"); motion = native.get("blocking_motion") or {}; board = native.get("blender_input") or {}
    live = (snapshot or {}).get("node", snapshot or {}).get("data",{}).get("params",{})
    settings = live.get("settings") or {}
    seconds, fps = spec["seconds"], spec["fps"]
    subject = hashlib.sha256(prompt.encode("utf8")).hexdigest()
    # A manuscript-based observation remains valid across provider substitution of media labels.
    if spec.get("director_plan"): subject = film_layout.digest(base/spec["director_plan"])
    segments = plan.get("segments", [])
    def continuous():
        cursor = 0
        for seg in segments:
            if seg.get("start") != cursor or not isinstance(seg.get("end"),(float,int)) or seg["end"] <= cursor: return False
            cursor = seg["end"]
        return bool(segments) and cursor == seconds
    contract = film_layout.read(base / spec["model_contract"])
    model = contract.get("inputContract",contract)
    if model.get("provider") or str(spec.get("model", "")).startswith("star-video"):
        context = {**context, "provider": model.get("provider") or "LibTV"}
    from director_contract import project_context
    project,_ = project_context(base)
    if "series_review" in project:context={**context,"serial":True}
    if project.get("local_retirement"):context={**context,"local_retirement":True}
    if "browser" in str(project.get("execution_route","")) and project.get("sample_policy",{}).get("sample_web_quote_credits") == 0:
        context = {**context, "channel":"web_free"}
    facts = {k: True for k in ("motion","motion_proof","frames","motion_binding","motion_role") if motion}
    if (context.get("channel") == "web_free" and context.get("provider") == "LibTV"
            and (live.get("model") or spec.get("model")) in {"star-video2", "star-video2-fast"} and live.get("imageList")):
        context = {**context, "seedance_web_images": True}
        facts["seedance_image_approval"] = seedance_image_approval(live)
    facts.update(contract=True, prompt_limit=True, native_preflight=True, scene_duty=film_layout.describes_scenery_role(prompt))
    facts["prompt_detail"] = bool(native.get("prompt_detail"))
    facts["acting_logic"] = bool((native.get("prompt_detail", {}).get("acting_budget") or {}).get("acting_logic"))
    facts["frame_continuity"] = (native.get("prompt_detail", {}).get("acting_budget") or {}).get("frame_continuity", {}).get("status") == "checked"
    facts["SERIES.REVIEW_ORDER"] = bool(native.get("series_review"))
    facts["FILES.RETIRED"] = bool(native.get("local_retirement"))
    if video_refs := native.get("video_reference_limits"):
        context = {**context, "seedance_video_ref": True}
        missing = video_refs["unmeasured"]
        facts["seedance_video_ref"] = "下列视频参考尚无实测时长：" + "、".join(missing) if missing else True
    if compliance := native.get("seedance_compliance"):
        context = {**context, "seedance_compliance": True}
        facts["seedance_compliance"] = compliance["status"] == "passed"
    if ((native.get("proxy_prompt") or {}).get("PROMPT.PREVIS_AUTHORITY") or {}).get("status")=="pass":
        role = next((r.get("purpose","") for r in plan["references"] if r["id"]==plan["director_contract"]["white_model"]["reference"]),"")
        facts["scene_duty"] = any(x in role for x in ("实景","真人","live action","live-action"))
    facts.update(native.get("film_preproduction",{}))
    facts["appearance_retake"] = bool(motion.get("appearance_retake"))
    if native.get('shot_join'):
        context = {**context,'continuous_shot':True}
        facts['shot_join'] = native['shot_join']['status']=='pass'
        if alignment := native['shot_join'].get('return_alignment'):
            context = {**context, "return_alignment": True}
            facts["return_alignment"] = alignment["status"] == "pass"
    for key, row in (native.get("proxy_prompt") or {}).items():
        facts[key] = row["status"] == "pass"
    if native.get("proxy_space"):
        context = {**context, "blender_proxy": True}
        facts["proxy_space"] = True
        facts["camera_clearance"] = (native.get("camera_clearance") or {}).get("status") == "pass"
    if scenery := native.get("scene_geometry"):
        context = {**context, "scene_geometry": True}
        facts["scene_geometry"] = scenery["status"] == "pass"
    if movement := native.get("physical_blocking"):
        context = {**context, "physical_blocking": True}
        facts["physical_blocking"] = movement["status"] == "pass"
    if scene_prompt := native.get("scene_prompt"):
        context = {**context, "scene_prompt": True}
        facts["scene_prompt"] = scene_prompt["status"] == "pass"
    if facing := native.get("dialogue_camera"):
        context = {**context, "dialogue_camera": True}
        facts["dialogue_camera"] = facing["status"] == "pass"
    if native.get("character_binding"):
        context = {**context, "character_binding": True}
        facts["character_binding"] = native["character_binding"]["status"] == "passed"
    facts.update({k:native.get("topdown_routes",False) for k in ("topdown_routes","kinematic_routes","unique_position","joined_routes")})
    try:
        record, _ = read_object(spec.get("review",{}).get("frame_playback"), base)
        frame_review.verify(base / spec["preview"], record)
        facts["previs_playback"] = True
    except (ValueError,OSError,KeyError) as exc:
        facts["previs_playback"] = str(exc)
    facts.update(film_source=bool(master), board=bool(board.get("numbered_objects")),
                 headings=bool(native.get("acting_cards")), cards=bool(native.get("acting_cards")),
                 prompt_match=bool(plan),timeline=continuous(),
                 states=bool(segments) and all(a.get("exit_state")==b.get("entry_state") for a,b in zip(segments,segments[1:])),
                 resolution=(str(settings.get("resolution") or (plan.get("resolution") if snapshot is None else "") or "").lower()
                             == generation_resolution(plan.get("model"))))
    facts.update(actor_facts(plan, spec.get("blocking_motion") or {}, round(seconds*fps), prompt))
    facts["canvas_clean"] = canvas_cleanup.test_manifest(context.get("canvas_cleanup"), at,
                                                       context.get("project_id"), context.get("obsolete_nodes",[]))
    if motion.get("local_only") or motion.get("policy") == "numbered_white_model":
        facts["local_only"] = True
        facts.update(film_routes.facts(plan,round(seconds*fps),prompt))
    return evaluate("submit", context, at, plan, facts, subject, round(seconds*fps))


def native_failure(spec, base, exc):
    """Retain the native failure and mark untouched rules as unreviewed."""
    spec, at = read_object(spec,base)
    ctx, ctx_base = read_object(spec.get("production_lint"),at)
    plan, _ = read_object(spec.get("director_plan"),at)
    key = {"PROMPT.STRUCTURE":"headings","PROMPT.RENDERED":"prompt_match","PROMPT.CAP":"prompt_limit","PROMPT.DETAIL":"prompt_detail","ROUTE.KINEMATICS":"kinematic_routes","ROUTE.POSITION":"unique_position","ROUTE.JOIN":"joined_routes","ROUTE.TOPDOWN":"topdown_routes","FILM.NO_PREVIS_VIDEO":"local_only","MOTION_REQUIRED":"motion","MOTION_SOURCE":"motion_proof","MOTION_BINDING":"motion_binding",
           "MOTION_DIRECTION":"motion_role"}.get(getattr(exc,"rule",None))
    if getattr(exc, "rule", None) in {"PROMPT.PROXY_BINDING","REF.WHITE_MATCH","PROMPT.PREVIS_AUTHORITY","PROMPT.ACTING_EVIDENCE","SERIES.REVIEW_ORDER","FILES.RETIRED"}:
        key = exc.rule
    if getattr(exc, "rule", None) == "PROMPT.ACTING_LOGIC":
        key = "acting_logic"
    if getattr(exc, "rule", None) == "PROMPT.FRAME_CONTINUITY":
        key = "frame_continuity"
    if getattr(exc, "rule", None) == "REF.PREVIOUS_SHOT_VIDEO":
        ctx = {**ctx, "seedance_video_ref": True}
        key = "seedance_video_ref"
    if getattr(exc, "rule", None) == "REF.SEEDANCE_COMPLIANCE":
        ctx = {**ctx, "seedance_compliance": True}
        key = "seedance_compliance"
    if getattr(exc, "rule", None) == "REF.CHARACTER_BINDING":
        ctx = {**ctx, "character_binding": True}
        key = "character_binding"
    if getattr(exc, "rule", None) == "FILM.APPEARANCE_RETAKE": key = "appearance_retake"
    if getattr(exc, "rule", None) == "SET.PROXY_SPACE":
        ctx = {**ctx, "blender_proxy": True}
        key = "proxy_space"
    if getattr(exc, "rule", None) == "SET.SCENE_RELATIONS":
        ctx = {**ctx, "scene_geometry": True}
        key = "scene_geometry"
    if getattr(exc, "rule", None) == "SET.PHYSICAL_BLOCKING":
        ctx = {**ctx, "physical_blocking": True}
        key = "physical_blocking"
    if getattr(exc, "rule", None) == "PROMPT.SCENE_FRAME":
        ctx = {**ctx, "scene_prompt": True}
        key = "scene_prompt"
    if getattr(exc, "rule", None) == "SET.DIALOGUE_CAMERA":
        ctx = {**ctx, "dialogue_camera": True}
        key = "dialogue_camera"
    if getattr(exc, "rule", None) == "SET.CAMERA_CLEARANCE":
        ctx = {**ctx, "blender_proxy": True}
        key = "camera_clearance"
    if getattr(exc,'rule',None)=='SET.SHOT_JOIN':
        ctx = {**ctx,'continuous_shot':True}
        key = 'shot_join'
    if getattr(exc, 'rule', None) == 'SET.RETURN_ALIGNMENT':
        ctx = {**ctx, "return_alignment": True}
        key = "return_alignment"
    from director_contract import project_context
    project,_=project_context(at)
    if "series_review" in project:ctx={**ctx,"serial":True}
    if project.get("local_retirement"):ctx={**ctx,"local_retirement":True}
    reason = str(exc)
    facts = {"native_preflight":reason}
    facts.update(getattr(exc, "preproduction_facts", {}))
    if key: facts[key] = reason
    if "Python counts" in reason: facts["prompt_limit"] = reason
    if generation_resolution(plan.get("model")) in reason: facts["resolution"] = reason
    subject = film_layout.digest(at / spec["director_plan"]) if spec.get("director_plan") else None
    report = evaluate("submit",ctx,ctx_base,plan,facts,subject,None)
    report.update(reason=reason, rule=getattr(exc,"rule",None) or "RUN.INPUTS")
    if key == "scene_prompt":
        report["scene_prompt"] = exc.scene_prompt
    if key == "physical_blocking":
        report["physical_blocking"] = exc.physical_blocking
    return report


def review_accepted(source):
    from director_contract import project_context
    import series_review
    project,root=project_context(source.parent)
    path=source.with_suffix(".review.json")
    serial="series_review" in project
    if serial:
        checksum=film_layout.digest(source)
        matches=[f for f in (root/"returns").glob("*.review.json") if film_layout.read(f).get("sha256")==checksum]
        if len(matches)!=1:return False
        path=matches[0]
    if not path.is_file():return False
    record=film_layout.read(path)
    accepted=record.get("status")=="accepted"
    if serial:
        shot=record.get("shot_id") or record.get("shot")
        try:
            _,previous=series_review.receipts(project,root,shot)
            sent=series_review.latest(root,shot)
            decision=film_layout.read(series_review.decision_path(root,shot))
            policy=project["series_review"]
            accepted=(bool(sent) and decision.get("decision")=="approve" and decision.get("previous_approval")==previous
                      and decision.get("sources")==[policy[k]["sha256"] for k in ("script","storyboard","environment")]
                      and decision.get("review_message_id")==sent["message_id"] and decision.get("sha256")==sent["sha256"]==checksum)
        except (OSError,ValueError,KeyError):return False
    return (accepted and bool(record.get("visual_review")) and bool(record.get("audio_review"))
            and record.get("sha256") == film_layout.digest(source)
            and media_report("return", source, record, path.parent)["status"] == "ready")


def cut_facts(plan, base):
    clips = plan.get("clips", [])
    accepted = bool(clips) and all(review_accepted((base / c["file"]).resolve(strict=True)) for c in clips)
    try:
        joins = frame_review.verify_joins(plan, base)
        verified = True
    except (ValueError, OSError, KeyError, TypeError) as exc:
        joins, verified = [], str(exc)
    facts = {"accepted":accepted, "joins_verified":verified}
    for field in ("join_visual","join_sound"):
        for info, shown in zip(plan.get("join_reviews",[]),joins):
            record = info.get(field) or {}
            frames = record.get("frames",[])
            if record.get("status") == "fail":
                facts[field] = record.get("observation") or "接点审查失败"
                break
            if not (record.get("status") == "pass" and isinstance(frames,list) and len(frames)==2
                    and all(type(f) is int for f in frames) and 0 <= frames[0] < shown["cut_frame"] <= frames[1] < shown["frames"]
                    and record.get("subject_sha256")==shown["source_sha256"] and concrete(record.get("observation"))):
                facts[field] = None
                break
        else:
            facts[field] = True if joins else None
    return facts, joins


def edit_report(plan_file):
    edit = film_layout.read(plan_file)
    base = plan_file.parent
    context, at = read_object(edit.get("production_lint"), base)
    context = canvas_cleanup.for_stage(context, at, edit, base)
    context = {**context, "joins":len(edit.get("clips", [])) > 1}
    facts, joins = cut_facts(edit, base)
    facts["canvas_clean"] = canvas_cleanup.test_manifest(context.get("canvas_cleanup"), at,
                                                       context.get("project_id"), context.get("obsolete_nodes",[]))
    count = sum(round((float(c["out"]) - float(c.get("in",0))) * edit["fps"]) for c in edit["clips"])
    report = evaluate("assemble", context, at, {}, facts, film_layout.digest(plan_file), count)
    report["joins"] = joins
    return report


def permitted_size(width, height, context, base, edit):
    if min(width,height) == 720:
        return True
    exception = context.get("existing_export_exception") or {}
    if (context.get("workflow") != "existing_edit" or [width,height] != [1080,1920]
            or exception.get("project") != "神的随波逐流" or not edit):
        return False
    files = {film_layout.digest((base / c["file"]).resolve(strict=True)) for c in edit["clips"]}
    return (set(exception.get("approved_source_sha256",[])) == files
            and "1080p" in exception.get("user_instruction","") and "导出" in exception["user_instruction"])


def media_report(stage, source, context, base):
    subject = film_layout.digest(source)
    frames, fps, sound = frame_review.decode(source)
    try:
        evidence, _ = read_object(context.get("frame_playback"), base)
        frame_review.verify(source,evidence,frames,subject)
        played=True
    except (ValueError, OSError, KeyError) as exc: played=str(exc)
    import av
    with av.open(str(source)) as media:
        w,h = media.streams.video[0].width, media.streams.video[0].height
    sidecar = source.with_suffix(".review.json")
    canonical = film_layout.read(sidecar) if sidecar.is_file() else {}
    rejected = any(row.get("sha256", subject) == subject and (row.get("status") in {"rejected","rejected_by_user"}
                   or row.get("user_verdict") in {"rejected","rejected_by_user"}) for row in (context, canonical))
    facts = dict(source=context.get("sha256") == subject, playback=played, user_verdict=not rejected)
    try: receipt, _ = read_object(context.get("generation_receipt"), base)
    except (OSError,ValueError): receipt = {}
    facts["web_receipt"] = bool(receipt.get("task_id") and receipt.get("resource_id") and receipt.get("sha256") == subject)
    joins = []
    if stage == "deliver":
        assembly = source.with_suffix(".assembly.json")
        assembly = film_layout.read(assembly) if assembly.is_file() else {}
        edit_file = context.get("edit_plan") or assembly.get("source_plan")
        edit = None
        edit_base = base
        if edit_file:
            path = (base / edit_file).resolve(strict=True)
            edit, edit_base = film_layout.read(path), path.parent
            context = {**context, "joins": len(edit["clips"]) > 1}
            report = edit_report(path)
            joins = report["joins"]
            facts["accepted"] = report["status"] == "ready"
            facts["joins_verified"] = (assembly.get("output_sha256") == subject and
                  assembly.get("source_plan_sha256") == film_layout.digest(path) and assembly.get("joins") == joins
                  and all(r["status"] == "pass" for r in report["rules"] if r["id"] == "CUT.PLAYBACK" and context["joins"]))
            if not facts["joins_verified"]:
                facts["accepted"] = False
        else:
            facts["accepted"] = review_accepted(source)
        facts["export_size"] = permitted_size(w,h,context,edit_base,edit)
    plan,_ = read_object(context.get("director_plan"),base)
    report=evaluate(stage,context,base,plan,facts,subject,len(frames))
    report["media"] = {"file":source.name,"width":w,"height":h,"fps":fps,"frames":len(frames),"has_audio":sound}
    if joins: report["joins"] = joins
    if rejected: report["status"]="blocked"
    if rejected and stage == "return":
        from physical_review import remember_return
        recorded = remember_return((context, canonical), subject, base)
        if recorded:
            report["recorded_physical_lessons"] = recorded
    return report


def catalog_markdown():
    lines=["# AI 漫剧逐条制作 Lint","","程序核对能从文件、时间轴和节点读取的事实。注明「实证审看」的项目需要当前版本的具体观察和依据；缺项会阻止该阶段放行。",""]
    for stage in STAGES:
        lines.extend(["## "+{"plan":"制作计划","submit":"开拍","return":"回片审查","assemble":"剪接","deliver":"成片交付"}[stage],"","| 规则 | 适用范围 | 检查方式 | 通过条件 | 依据 |","|---|---|---|---|---|"])
        for r in rules():
            if r["stage"]!=stage:continue
            links="、".join("["+Path(f).stem+"]("+("../" if f=="SKILL.md" else "")+(f if f=="SKILL.md" else f.removeprefix("references/"))+")" for f in r["sources"])
            method = "实证审看" if r["check"] in {"observation","join_visual","join_sound"} else "程序核验"
            lines.append(f'| {r["id"]} | {SCOPE_NAMES[r["scope"]]} | {method} | {r["test"]} | {links} |')
        lines.append("")
    return "\n".join(lines)


def command(args):
    from shot_preflight import save_receipt
    if args.command=="lint-rules":
        content=catalog_markdown() if args.markdown else json.dumps(rules(),ensure_ascii=False,indent=2)
        if args.out:Path(args.out).write_text(content+"\n","utf8")
        else:print(content)
        return
    path=Path(args.context).resolve(strict=True)
    ctx=film_layout.read(path); base=path.parent
    if args.stage == "assemble":
        report=edit_report(path)
    elif args.stage in {"return","deliver"}:
        source=base/ctx["file"]
        if not source.is_file() and path.name.endswith(".review.json"):
            # Older returned records used project-relative paths inside the returns directory.
            sibling = base / Path(ctx["file"]).name
            if sibling.with_suffix(".review.json") == path and sibling.is_file() and film_layout.digest(sibling)==ctx.get("sha256"):
                source = sibling
        report=media_report(args.stage,source.resolve(strict=True),ctx,base)
    elif args.stage=="plan":
        plan,at=read_object(ctx.get("director_plan"),base)
        file=(base/ctx["director_plan"]).resolve(strict=True)
        layout = (at / plan["film_layout"]) if isinstance(plan.get("film_layout"),str) else None
        try: shared = bool(layout and film_layout.validate(layout))
        except (OSError,ValueError,KeyError) as exc: shared = str(exc)
        facts = {"film_source": shared}
        from director_contract import project_context
        import series_review, local_retirement
        project,root=project_context(at)
        if project.get("local_retirement"):
            ctx={**ctx,"local_retirement":True}
            try: facts["FILES.RETIRED"]=bool(local_retirement.for_plan(plan,at))
            except (ValueError,OSError,KeyError) as exc:facts["FILES.RETIRED"]=str(exc)
        if "series_review" in project:
            ctx={**ctx,"serial":True}
            try:
                facts["SERIES.REVIEW_ORDER"]=bool(series_review.check(plan,at))
                series_review.settings(plan,None)
                series_review.endpoint_images(plan,at)
                facts["film_source"]=True
            except (ValueError,OSError,KeyError) as exc:facts["SERIES.REVIEW_ORDER"]=str(exc)
        try:
            join=shot_join.verify_plan(plan,at)
            if join:
                ctx={**ctx,'continuous_shot':True};facts['shot_join']=True
        except shot_join.ShotJoinError as exc:
            ctx={**ctx,'continuous_shot':True};facts['shot_join']=str(exc)
        if proxy_space.required(plan, at) or ctx.get("blender_proxy"):
            ctx = {**ctx, "blender_proxy": True}
            try:
                facts["proxy_space"] = bool(proxy_space.verify_plan(plan, at))
            except proxy_space.ProxySpaceError as exc:
                facts["proxy_space"] = str(exc)
            if facts["proxy_space"] is True:
                try:
                    facts["camera_clearance"] = camera_path.verify_plan(plan, at)["status"] == "pass"
                except camera_path.CameraPathError as exc:
                    facts["camera_clearance"] = str(exc)
        if proxy_prompt.applies(plan):
            try:
                from director_contract import render_prompt
                for key, row in proxy_prompt.audit(plan,at,prompt=render_prompt(plan,at)).items():
                    facts[key] = True if row["status"] == "pass" else row["reason"]
            except (ValueError, KeyError, TypeError, OSError) as exc:
                facts[getattr(exc, "rule", "PROMPT.PROXY_BINDING")] = str(exc)
        report=evaluate("plan",ctx,base,plan,facts,film_layout.digest(file),None)
    else:raise ValueError("送拍请运行 lint 单镜核验文件 --prompt 实际提示词 --node-readback 实际节点 --out 回执")
    if Path(args.out).resolve()==path:raise ValueError("请将核验结果写到独立文件")
    save_receipt(Path(args.out),report)
    if report["status"]!="ready":raise LintBlocked(report)
    print(report["stage"],report["status"])

