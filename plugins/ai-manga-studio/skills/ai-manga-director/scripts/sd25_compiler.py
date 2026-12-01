"""Compile structured direction once, then pass the official optimizer's text through verbatim."""
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

from sd25_guide import GUIDE_SHA, PAGE, TOOLS, atomic_write, catalog, official, rules, sha, source


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "assets/seedance25-shot.schema.json"
ROLES = {
    "face":"面部身份", "body":"体态与服装", "subject":"主体外观", "scene":"场景布局", "prop":"道具外形",
    "style":"光色与材质", "motion":"动作", "expression":"表情", "camera":"摄影运动", "effect":"动态效果",
    "music":"音乐", "sound":"环境或动作声", "speech":"台词", "voice":"音色", "storyboard":"分镜顺序",
    "keyframe":"关键状态", "first":"首帧", "last":"尾帧", "source":"源视频",
    "start_clip":"转场来镜", "end_clip":"转场去镜", "material":"剪辑素材",
    "coarse_blockout":"粗粒度白模运动", "fine_blockout":"细粒度白模渲染",
}
ROLE_TOOLS = {
    "face":"subject","body":"subject","subject":"subject","scene":"subject","prop":"subject",
    "style":"style","motion":"motion","expression":"motion","camera":"motion","effect":"motion",
    "music":"audio","sound":"audio","speech":"audio","voice":"audio","storyboard":"storyboard",
    "keyframe":"keyframes","first":"first","last":"first_last","coarse_blockout":"coarse_blockout",
    "fine_blockout":"fine_blockout","start_clip":"transition","end_clip":"transition","material":"montage",
}
ROLE_MEDIA = {
    "face":"image video", "body":"image video", "subject":"image video", "scene":"image video",
    "prop":"image video", "style":"image video", "motion":"image video", "expression":"image video",
    "camera":"image video", "effect":"image video", "music":"audio video", "sound":"audio video",
    "speech":"audio video", "voice":"audio video", "storyboard":"image", "keyframe":"image",
    "first":"image", "last":"image", "source":"video", "start_clip":"video", "end_clip":"video",
    "material":"image video audio","coarse_blockout":"video","fine_blockout":"video",
}
CHIP = re.compile(r"\{\{Node ([iva]-[A-Za-z0-9_-]+)\}\}")
BLOCKOUT = re.compile(r"白模(?!特)|灰模|占位模型|\b(?:block[ -]?out|gr[ae]y[ -]?box|white[ -]?model)\b", re.I)


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"JSON 有重复字段 {key}")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def digest(obj):
    return sha(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode())


def save(path, obj):
    atomic_write(path,(json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode())


def write_version(path, data):
    """Publish the complete file once. Identical retries leave the original untouched."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.read_bytes() == data, f"{path.name} 已有另一版本，请用新文件保存。")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
    try:
        try:
            os.link(temp.name, path)
        except FileExistsError:
            require(path.read_bytes() == data, f"{path.name} 已有另一版本，请用新文件保存。")
    finally:
        Path(temp.name).unlink(missing_ok=True)


def save_version(path, obj):
    write_version(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def checked_record(kind, **data):
    record = {"stage":kind, **data}
    return {**record,"record_sha256":digest(record)}


def record(obj, kind):
    data = dict(obj)
    checksum = data.pop("record_sha256", None)
    if data.get("stage") != kind or checksum != digest(data):
        raise ValueError(f"缺少完整的 {kind} 回执，或其内容已变更。")
    return obj


def require(value, msg):
    if not value:
        raise ValueError(msg)


def chip(ref):
    return "{{Node " + ref["node"] + "}}"


def route(shot):
    op = shot["operation"]
    refs = shot["references"]
    roles = Counter(r["use"] for r in refs)
    source_count = roles["source"]
    if op.startswith("edit_") or op in ("append","prepend"):
        require(source_count == 1, f"{op} 需要一条明确的原视频 references[].use=source")
        require(shot["ratio"]=="adaptive",f"{op} 的 ratio 必须为 adaptive")
    else:
        require(not source_count, "请为参考视频指定具体用途，source 只用于编辑或延长。")
    if op.startswith("edit_"):
        require(shot.get("edit") and shot["duration"]==-1,"edit 需要修改前后、保留范围和 duration=-1。")
        main = "audio_edit" if op=="edit_audio" else ("image_edit" if any(r["kind"]=="image" for r in refs) else "visual_edit")
        intent = "edit"
    elif op in ("append","prepend"):
        require(shot.get("boundary"),"延长任务需要 boundary.picture、sound 和 motion。")
        main,intent = op,"extend"
    elif roles["first"] or roles["last"]:
        require(op=="new" and roles["first"]==1 and roles["last"]<=1 and len(refs)==1+roles["last"],
                "锁定帧使用独立 first/last 角色。多素材的近似起落幅使用 keyframe。")
        require(shot["ratio"]=="adaptive","锁定首帧要求 adaptive")
        main,intent = ("first_last","interpolate") if roles["last"] else ("first","generate")
    elif op == "transition":
        require(roles["start_clip"]==roles["end_clip"]==1,"转场须各有一条来镜与去镜。")
        main,intent = "transition","reference"
    elif op == "montage":
        require(len(refs)>=2,"一键成片需要多份素材。")
        main,intent = "montage","reference"
    elif roles["keyframe"]:
        main,intent = ("keyframes" if roles["keyframe"]>1 else "semantic_ends"),"reference"
    elif roles["storyboard"]:
        main,intent = "storyboard","reference"
    else:
        main,intent = ("combine" if len({r["use"] for r in refs})>1 else next(
            (ROLE_TOOLS[r["use"]] for r in refs if r["use"] in ROLE_TOOLS),"structure")),("reference" if refs else "generate")
    if op!="transition": require(not (roles["start_clip"] or roles["end_clip"]),"转场素材要求 operation=transition")
    if op!="montage": require(not roles["material"],"剪辑素材要求 operation=montage")
    if intent!="edit": require("edit" not in shot and shot["duration"]!=-1,"本 LibTV 模式需要 4–30 整数秒；edit 只用于编辑。")
    if intent!="extend": require("boundary" not in shot,"延长边界只用于 append 或 prepend。")
    if intent in ("edit","extend"):
        require(not(roles["first"] or roles["last"]),"编辑或延长与锁定首尾帧是独立用途。")
    return main,intent


def validate(shot, base):
    import jsonschema
    from director_contract import project_context
    err = next(jsonschema.Draft202012Validator(read(SCHEMA)).iter_errors(shot),None)
    require(err is None, f"{err.json_path}: {err.message}" if err else "")
    require(shot["guide_sha256"]==GUIDE_SHA,"guide_sha256 不匹配本版逐字校读的教程")
    project,project_root=project_context(base)
    if project.get("libtv_project_id"):
        require(project["libtv_project_id"]==shot["projectId"],"镜头绑定了别的项目画布")
    if project.get("allow_blockout") is False:
        require(not shot["allow_blockout"],"项目已禁用白模，镜头不能单独覆盖")
    doc=(base/shot["script"]["path"]).read_bytes()
    require(sha(doc)==shot["script"]["sha256"],"script.sha256 与剧本原件不一致")
    script=doc.decode("utf-8-sig")
    ledger = read(project_root/project["dialogue_ledger"]) if project.get("dialogue_ledger") else []
    chars={c["id"]:c["name"] for c in shot["characters"]}
    scenes={s["id"]:s["name"] for s in shot["scenes"]}
    props={p["id"]:p["name"] for p in shot["props"]}
    names={**chars,**scenes,**props}
    require(len(names)==sum(len(shot[k]) for k in ("characters","scenes","props")),"人物/场景/道具 id 重复")
    refs=shot["references"]
    require(len({r["node"] for r in refs})==len(refs),"素材节点重复，每份原件的职责应写在同一条记录。")
    counts=Counter(r["kind"] for r in refs)
    limits=(10,5,5) if shot["model"].endswith("-flash") else (30,10,10)
    for kind,limit in zip(("image","video","audio"),limits):
        require(counts[kind]<=limit, f"{kind} 超过模型输入数量上限 {limit}")
    for kind in ("video","audio"):
        media=[r for r in refs if r["kind"]==kind]
        require(all("seconds" in r for r in media), f"{kind} 引用需要原件实测 seconds")
        require(sum(r["seconds"] for r in media)<=30.001,f"{kind} 原件合计超过 30 秒")
    for idx,r in enumerate(refs):
        label=f"references[{idx}]"
        require(r["node"].startswith(r["kind"][0]+"-") and r["kind"] in ROLE_MEDIA[r["use"]].split(),
                f"{label} 的节点类型与职责不符")
        require(r["owner"] in names, f"{label}.owner 没有对应人物、场景或道具")
        if r["use"] in ("face","body","voice"): require(r["owner"] in chars,f"{label} 需要具名人物")
        if r["use"]=="scene": require(r["owner"] in scenes,f"{label} 的场景不存在")
        if r["use"]=="prop": require(r["owner"] in props,f"{label} 的道具不存在")
        if r["kind"]=="image" and "width" in r and "height" in r:
            require(max(r["width"],r["height"])<=4096,f"{label} 大于 4K")
        require(not BLOCKOUT.search(r["detail"]), f"{label} 使用了白模或占位预演素材")
    cursor=0
    explicit=any("seconds" in b for b in shot["beats"])
    spoken=[]
    for i,b in enumerate(shot["beats"]):
        label=f"beats[{i}]"
        require(b["scene"] in scenes,f"{label}.scene 没有对应场景")
        visible=set(b["visible"])
        require(visible<=chars.keys(),f"{label}.visible 含未登记人物")
        for a in b["actions"]:
            require(a["actor"] in visible|{b["scene"]},f"{label}.actions 的人物不在画内")
        for d in b["dialogue"]:
            require(d["speaker"] in chars and (d["delivery"]!="screen" or d["speaker"] in visible),
                    f"{label}.dialogue 说话人未登记或画内对白人物未入画")
            require(d["delivery"]!="offscreen" or d["speaker"] not in visible,f"{label} 画外声与画内名单冲突")
            require(shot["sound"] and d["text"] in script, f"{label} 的台词与剧本原句或声音开关不符")
            span = d.get("source_span")
            if span:
                row = ledger[span["row"]] if span["row"] < len(ledger) else {}
                line = row.get("text", "")
                require(row.get("speaker") == chars[d["speaker"]] and
                        0 <= span["start"] < span["end"] <= len(line) and
                        line[span["start"]:span["end"]] == d["text"],
                        f"{label} 的跨镜对白须逐字对应账本行及所选范围")
            elif ledger:
                require(any(row["speaker"]==chars[d["speaker"]] and d["text"]==row["text"] for row in ledger),
                        f"{label} 的说话人或完整原句与对白账本不一致，刻意拆分原句时填写 source_span")
            spoken.append(d["text"])
        if explicit:
            win=b.get("seconds",[])
            require(len(win)==2 and win[0]==cursor and win[1]>cursor, f"{label}.seconds 须为无断档的整数秒区间")
            cursor=win[1]
    if explicit and shot["duration"]!=-1: require(cursor==shot["duration"],"分拍时间未覆盖当前任务时长")
    return names,spoken,route(shot)


def storyboard_text(s, names, main, intent):
    refs=s["references"]
    roles={r["use"]:r for r in refs}
    if main in ("keyframes","semantic_ends"):
        first="以"+"、".join(chip(r) for r in refs if r["use"]=="keyframe")+"的顺序作为关键帧。"
    elif intent=="extend":
        target=chip(roles["source"])
        direction="向后" if main=="append" else "向前"
        first=f"{direction}延长{target}。"+("新段起幅承接原片尾帧。" if main=="append" else "新段落幅接入原片首帧。")
    elif intent=="edit":
        e=s["edit"]
        first=f"编辑视频{chip(roles['source'])}。{dict(add='增加',replace='修改',delete='删除')[e['change']]}指定内容。{e['from']} → {e['to']}。保留{e['keep']}。"
    elif main in ("first","first_last"):
        first=chip(roles["first"])+"作为首帧。"+(chip(roles["last"])+"作为尾帧。" if "last" in roles else "")
    elif main=="transition": first="从"+chip(roles["start_clip"])+"无缝衔接到"+chip(roles["end_clip"])+"。"
    elif main=="montage": first="按事件顺序将下列素材一键成片。"
    else: first=""
    def sentence(value):
        return value if value.endswith(("。","！","？",".","!","?","…")) else value+"。"

    lines=["【生成目标】",first+sentence(s["goal"])+sentence(s["look"])]
    if refs:
        lines.extend(["", "【参考素材职责】"])
        for ref in refs:
            lines.append(f"{chip(ref)}用于{names[ref['owner']]}的{ROLES[ref['use']]}。"+sentence(ref["detail"]))
    lines.extend(["", "【事件脚本】"])
    if intent=="extend":
        for key in ("picture","sound","motion"):
            lines.append(sentence(s["boundary"][key]))
    shown_scenes, shown_actors = set(), set()
    scenes={scene["id"]:scene for scene in s["scenes"]}
    actors={actor["id"]:actor for actor in s["characters"]}
    for prop in s["props"]:
        lines.append(f"{prop['name']}起始状态为"+sentence(prop["initial"]))
    for i,b in enumerate(s["beats"],1):
        if b["scene"] not in shown_scenes:
            scene=scenes[b["scene"]]
            lines.append(f"{scene['name']}，{scene['time']}。"+"".join(sentence(scene[k]) for k in ("space","light","ambience")))
            shown_scenes.add(b["scene"])
        for who in b["visible"]:
            if who not in shown_actors:
                actor=actors[who]
                lines.append(actor["name"]+"，"+"".join(sentence(actor[k]) for k in ("appearance","wardrobe","blocking")))
                shown_actors.add(who)
        section=f"阶段{i}" if "seconds" not in b else f"{b['seconds'][0]}–{b['seconds'][1]}秒"
        lines.append(f"【{section} · {names[b['scene']]}】{b['camera']}")
        for a in b["actions"]: lines.append(names[a["actor"]]+"，"+a["action"]+a.get("expression",""))
        for d in b["dialogue"]:
            location={"screen":"画内","offscreen":"画外","voiceover":"内心旁白"}[d["delivery"]]
            lines.append(f"{names[d['speaker']]}{location}{d.get('language','')}台词（{d.get('tone','自然')}）：{{{d['text']}}}")
        lines.append(b["end"])
    lines.extend(["", "【保持一致】"])
    for prop in s["props"]:
        lines.append(f"{prop['name']}最后的状态为"+sentence(prop["final"]))
    lines.append(s["closing"])
    return "\n".join(lines)


def compile_initial(shot, base):
    path,lines=source()  # Entire original read and verified before emitting any text.
    names,spoken,(main,intent)=validate(shot,Path(base))
    refs=shot["references"]
    selected=["optimize","structure","input_limits","asset_advice","camera","performance","relative",main]
    if refs: selected+=["mapping"]+[ROLE_TOOLS[r["use"]] for r in refs if r["use"] in ROLE_TOOLS]
    if shot["duration"]==30: selected.append("long_take")
    if intent in ("edit","extend","interpolate") or main=="first": selected.append("locked")
    if intent=="edit": selected.append("edit_scope")
    if spoken: selected.append("negative_sound_text")
    if any(re.search(r"切到|切至|切镜|转场", b["camera"]) for b in shot["beats"]): selected.append("cut")
    if any("seconds" in b for b in shot["beats"]): selected.append("interval")
    selected+=shot.get("issues",[])
    applied=rules(selected,lines)
    prompt=storyboard_text(shot,names,main,intent)
    require(not BLOCKOUT.search(prompt), "3.0 的制作输入须使用真实表演、人物与场景素材")
    params={"resolution":shot["resolution"],"enableSound":"on" if shot["sound"] else "off","count":1}
    if intent=="edit": params.update(ratio_auto="adaptive",duration_auto=0)
    else: params.update(ratio=shot["ratio"],duration=shot["duration"])
    request={"projectId":shot["projectId"],"model":shot["model"],"intent":intent,
             "name":shot["title"],"params":params,"run":False}
    if main in ("first","first_last"):
        for r in refs: request["startFrameNode" if r["use"]=="first" else "endFrameNode"]=r["node"]
    else:
        for kind in ("image","video","audio"):
            ids=[r["node"] for r in refs if r["kind"]==kind]
            if ids: request[f"reference{kind.title()}Nodes"]=ids
    from sd25_release import selected_resources
    selected_inputs = selected_resources(base, request)
    return checked_record("initial",shot_id=shot["shot_id"],input_sha256=digest(shot),
        **({"selected_resources":selected_inputs} if selected_inputs else {}),
        guide={"url":PAGE,"path":str(path),"sha256":GUIDE_SHA,"lines_read":len(lines),"applied":applied},
        optimizer=official(),main_tool=main,request=request,refs=refs,dialogue=spoken,
        speakers={c["id"]:c["name"] for c in shot["characters"]},
        dialogue_rows=[d for b in shot["beats"] for d in b["dialogue"]],
        allow_blockout=shot["allow_blockout"],
        prompt=prompt,prompt_sha256=sha(prompt.encode()))


def verify_story_labels(draft,prompt):
    """Read-only checks for the dialogue and source roles in the PE's actual text."""
    cast=draft.get("speakers",{})
    aliases={k:re.sub(r"^(?:少年|少女|成年|幼年|青年)","",name) for k,name in cast.items()}
    # Single braces are the official spoken-text notation; double braces are media chips.
    plain = CHIP.sub("", prompt)
    spoken = []
    for match in re.finditer(r"(?<!\{)\{(?!\{)([^{}]*)\}(?!\})|(?:台词|说道|问道|答道|回答|说|问)[^。！？\n“”{}]{0,22}[：:]?\s*“([^”]+)”", plain):
        spoken.append(match.group(1) if match.group(1) is not None else match.group(2))
    if spoken:
        require(spoken == draft["dialogue"], "终稿中的发声内容和原分镜不一致，存在增减、重复、改字或乱序")
    for line, count in Counter(draft["dialogue"]).items():
        # Enclosing quotation marks are optional when the official text uses plain speech.
        if not spoken and not any(line != other and line in other for other in draft["dialogue"]):
            require(plain.count(line) == count, "终稿中原对白出现的次数与分镜不一致")
    verify_cast_references(draft["refs"], aliases, prompt)
    cursor=0
    for row in draft.get("dialogue_rows",[]):
        pos=prompt.find(row["text"],cursor)
        require(pos>=cursor,"调优终稿漏掉了原对白或改变了出声顺序")
        before=prompt[cursor:pos]
        clause=re.split(r"[。！？\n]",before)[-1]
        explicit = []
        for who, alias in aliases.items():
            for name in re.finditer(re.escape(alias), clause) if alias else ():
                leading, tail = clause[:name.start()], clause[name.end():]
                if re.search(r"(?:看着|看向|望着|望向|听着|面对|看了|问起|问了|盯着|注视|迎上|转向|对着|向|对|朝|和|与)\s*$", leading):
                    continue
                if re.match(r"(?:[：:]|[，,]?\s*(?:画内|画外|台词|旁白|说|答|问|开口|轻声|低声|用.{0,8}(?:话|语)))", tail):
                    explicit.append((name.start(), who))
        if explicit:
            latest=max(pos for pos,_ in explicit)
            require(any(pos==latest and who==row["speaker"] for pos,who in explicit),
                    "调优后的实际台词与原说话人不符："+cast[row["speaker"]])
        if row["delivery"]=="offscreen": require(not re.search(r"画内|镜头内|正对镜头",clause),"画外对白被改成画内")
        if row["delivery"]=="screen": require(not re.search(r"画外|旁白|O\.S\.",clause,re.I),"画内对白被改成画外")
        cursor=pos+len(row["text"])
    if draft["main_tool"] in ("append","prepend"):
        forward=draft["main_tool"]=="prepend"
        direction="向前" if forward else "向后"
        boundary="首帧" if forward else "尾帧"
        source_ref=next(chip(r) for r in draft["refs"] if r["use"]=="source")
        relevant=[part for part in re.split(r"[。！？\n]",prompt) if direction in part and re.search("延长|续写|延续",part)]
        bound=[ref for part in relevant for ref in CHIP.findall(part)]
        require(CHIP.fullmatch(source_ref)[1] in bound and len(set(bound))==1,"实际延长指令指向了不同源视频")
        require(boundary in prompt and
                not re.search(r"(?:新段|新片段|延长片段)[^。\n]{0,8}(?:起幅|第一个画面)[^。\n]{0,12}尾帧" if forward
                              else r"(?:新段|新片段|延长片段)[^。\n]{0,8}(?:落幅|最后一个画面)[^。\n]{0,12}首帧",prompt),
                "延长方向与实际边界帧矛盾")


def verify_cast_references(refs, aliases, prompt):
    """Catch explicit reassignments. The official PE may legitimately use unambiguous pronouns."""
    if not aliases:
        return
    alias_owner = {}
    for owner, name in aliases.items():
        if name:
            alias_owner.setdefault(name, set()).add(owner)
    if not alias_owner:
        return
    names = re.compile("|".join(map(re.escape, sorted(alias_owner, key=len, reverse=True))))
    cast_refs = {r["node"]: r["owner"] for r in refs
                 if r["use"] in ("face", "body", "voice", "subject") and r["owner"] in aliases}
    for mention in CHIP.finditer(prompt):
        owner = cast_refs.get(mention[1])
        if owner is None:
            continue
        clause = re.split(r"[。！？；;\n]|\{\{Node|不采用|不使用", prompt[mention.end():], maxsplit=1)[0]
        assignment = re.match(r"\s*(?:用于|给出|定义|锁定|提供|负责|对应|作为|是|代表|展示)\s*([^，,]{0,48})", clause)
        # Also accept and audit the common native form 人名的定妆={{Node …}}.
        before = re.split(r"[。！？；;\n]", prompt[:mention.start()])[-1]
        prefix = re.search(r"([^，,{}]{1,32})[=＝：:]\s*$", before)
        label = names.search(assignment[1]) if assignment else None
        if label is None and prefix:
            label = names.search(prefix[1])
        if label:
            require(owner in alias_owner[label[0]], "官方终稿把人物参考明确指给了另一位演员")


def finalize(draft, result):
    # Never call the compiler here. The official skill owns the final wording.
    record(draft,"initial")
    pe=official()
    require(result.get("initial_sha256")==draft["record_sha256"] and result.get("skill_sha256")==pe["sha256"],
            "调优结果须绑定此次初编和已读取的官方 skill 原件")
    prompt=result["optimized_prompt"]
    require(isinstance(prompt,str) and prompt.strip(),"官方结果缺少 optimized_prompt 原文")
    require(all(line in prompt for line in draft["dialogue"]),"调优后缺少剧本原对白")
    require(set(CHIP.findall(prompt))=={r["node"] for r in draft["refs"]},"调优前后的节点引用不相符")
    verify_story_labels(draft,prompt)
    require(not draft["allow_blockout"] and not BLOCKOUT.search(prompt),"3.0 的终稿与素材须符合无白模制作流程")
    if draft["main_tool"] in ("append","prepend"):
        word="向后" if draft["main_tool"]=="append" else "向前"
        require(word in prompt and any(x in prompt for x in ("延长","续写","延续")),"官方终稿的延长方向不明确")
    key="sd25-draft-"+digest([draft["record_sha256"],prompt])[:40]
    return checked_record("official",shot_id=draft["shot_id"],initial_sha256=draft["record_sha256"],
        **({"selected_resources":draft["selected_resources"]} if draft.get("selected_resources") else {}),
        skill={k:pe[k] for k in ("name","version","sha256")},optimizer_result_sha256=digest(result),
        guide_sha256=GUIDE_SHA,main_tool=draft["main_tool"],
        request={**draft["request"],"prompt":prompt,"idempotencyKey":key},prompt_sha256=sha(prompt.encode()),
        roles={r["node"]:r["detail"] for r in draft["refs"]})


def is_sd25(model):
    return str(model or "").lower().startswith(("star-video2.5","seedance 2.5","seedance-2.5"))


def register(sub):
    a=sub.add_parser("sd25-tools",help="逐字读取官方教程及指令工具清单")
    a.add_argument("--tool",choices=sorted(TOOLS)); a.add_argument("--refresh",action="store_true")
    a.set_defaults(func=catalog)
    commands={
        "sd25-compile":("shot",),
        "sd25-official":("initial","result"),
        "sd25-readback":("final","snapshot"),
        "sd25-chat-approval":("snapshot_check","feishu","user_turn"),
        "sd25-run":("final","snapshot","feishu","approval"),
    }
    for name,fields in commands.items():
        a=sub.add_parser(name)
        for field in fields: a.add_argument(field)
        a.add_argument("--out",required=True)
        a.set_defaults(func=command)


def command(args):
    from sd25_release import prompt_decision,run_request,verify
    name=args.command
    if name=="sd25-compile":
        shot=Path(args.shot).resolve()
        result=compile_initial(read(shot),shot.parent)
    elif name=="sd25-official": result=finalize(read(args.initial),read(args.result))
    elif name=="sd25-readback": result=verify(read(args.final),read(args.snapshot),Path(args.final).resolve().parent)
    elif name=="sd25-chat-approval":
        event=read(args.user_turn)
        require(event.get("role")=="user" and event.get("chat_id") and event.get("message_id"),
                "需要当前 Codex 聊天真实的导演用户消息")
        result=prompt_decision(read(args.snapshot_check),read(args.feishu),channel="codex",
            message_id=event["message_id"],user_id="codex:"+event["chat_id"],
            reply_to=event.get("preview_message_id"),text=event["text"])
    else:
        from director_contract import project_context
        snapshot=read(args.snapshot)
        project,_=project_context(Path(args.final).resolve().parent)
        require(snapshot.get("nodeId") not in project.get("shelved_nodes",[]),"导演已搁置这一版节点。")
        result=run_request(read(args.final),snapshot,read(args.feishu),read(args.approval),Path(args.final).resolve().parent)
    save_version(args.out,result)
    print(f"{name} -> {args.out}")


def require_structured(plan):
    if is_sd25(plan.get("model")) and plan.get("format")!="sd25-shot/1":
        raise ValueError("新写 Seedance 2.5 提示词请提供 sd25-shot/1 JSON，使用 sd25-tools、sd25-compile 和官方 sd25-pe。")
