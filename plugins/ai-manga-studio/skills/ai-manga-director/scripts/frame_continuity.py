"""Find visible opening, through-action and closing anchors in the submitted film prompt."""
import re

STAGES = ("opening", "through", "closing")
LABELS = {"opening":"开头","through":"经过","closing":"收尾"}
SPLIT = re.compile(r"[。！？；;!?\n]|(?<!\d)\.(?!\d)")
OBJECT = re.compile(r"手|肩|头|脸|目光|眼|身|膝|脚|鞋|腰|门|窗|墙|地面|床|桌|灶|杆|衣|水|光|影|轮廓|前景|背景|画边|画幅|人物|摄影机|镜头|桥|台阶|另一侧|边缘|"
                    r"\b(?:hand|face|feet|foot|gaze|camera|frame|light|shadow|door|window|edge|figure)\b",re.I)
RELATION = re.compile(r"在|朝|向|面前|留|握|托|靠|贴|立|站|落|停|侧|遮|挡|转|移|从|沿|对着|回到|显出|守|持|垂|贴|压|合|扶|"
                      r"\b(?:at|on|behind|beside|faces?|holds?|rests?|toward|remains?|stays?)\b",re.I)
THROUGH = re.compile(r"随[着同]?|沿|遮|挡|逐渐|仍|持续|保持|始终|一直|原处|原位|不动|不变|再现|重现|出画|入画|继续|承重|"
                     r"从.{1,50}(?:到|移|收|转|落|离)|(?:先|等到|直到).{1,60}(?:再|才|然后)|"
                     r"\b(?:while|remains?|stays?|still|passes?|behind|along|reappear\w*|until)\b",re.I)
OPENING_CLAIM = re.compile(r"(?:承接|沿用|接续|继承|以|从)(?:[^。；！？\n]{0,14})(?:前|上)一?镜[^。；！？\n]{0,12}(?:实际|实拍|真人)?(?:末帧|尾帧)")
NEGATION = re.compile(r"(?:不再|不应|无需|不必|不能|不|禁止|避免|无须|切勿|勿)\s*$")
TAG = re.compile(r"^【帧间连续性】[ \t]*$", re.M)
LINE = re.compile(r"^\s*(开头|经过|收尾)[：:｜|]\s*(\S.*)$",re.M)
REFERENCE = re.compile(r"(?:上一?镜|前一?镜)[^。；！？\n]{0,12}(?:尾帧|末帧)")
COMPLETED = re.compile(r"已(?:经)?(?:实际)?(?:获得|获选|选定|选用|截取|上传|绑定|核验|回读|确认)")
END_HOLD = re.compile(r"收住|收稳|停稳|留在|停在|定在|落在|落定|维持|固定|仍在|末帧|收尾|最后|\b(?:settles?|stays?|remains?)\b",re.I)
GENERIC = re.compile(r"(?:确保|保证|保持|维持|做到)?(?:完全|始终|前后|连贯|自然)?"
                     r"(?:一致性?|连贯性?|稳定性|连续性?)")


class FrameContinuityError(ValueError):
    rule = "PROMPT.FRAME_CONTINUITY"


def marked_state(plan):
    state = plan.get("frame_continuity", (plan.get("director_contract") or {}).get("frame_continuity"))
    if state is not None and (not isinstance(state, dict) or
                              any(not isinstance(state.get(k), str) or not state[k].strip() for k in STAGES)):
        raise FrameContinuityError("frame_continuity 需以 opening、through、closing 写明三处可见关系。")
    return state


def render_notes(plan, prompt, performance_heading):
    """Use existing timed wording, or place an explicitly authored block ahead of the acting windows."""
    state = marked_state(plan)
    if state is None or all(state[k] in prompt for k in STAGES):
        return prompt
    lines = ["【帧间连续性】", *(f"{LABELS[k]}｜{state[k]}" for k in STAGES)]
    return prompt.replace(performance_heading, "\n".join(lines) + "\n\n" + performance_heading, 1)


def evidence_lines(plan, prompt, beats):
    selected = marked_state(plan)
    marker = TAG.search(prompt)
    section = None
    if marker:
        section = re.split(r"^【[^】]+】",prompt[marker.end():],maxsplit=1,flags=re.M)[0]
        entries = LINE.findall(section)
        if [label for label,_ in entries] != list(LABELS.values()):
            raise FrameContinuityError("帧间连续性段需按顺序写明开头、经过、收尾的具体画面关系。")
        section = dict(zip(STAGES,(v.strip() for _,v in entries)))
    if selected is not None and section and any(selected[k] not in section[k] for k in STAGES):
        raise FrameContinuityError("登记的帧间关系与提交正文中的同名段落不符。")
    # All formats supported by acting_budget supply the performers' actual timed prose here.
    # A cutaway may contain only a registered visual cue (for example a curtain moving).
    white = (plan.get("director_contract") or {}).get("white_model") or {}
    registered = white.get("performance_windows") or []
    source_beats = [list(b) for b in beats]
    if white.get("prompt_mode") == "previs_led" and len(registered) == len(source_beats):
        for beat, window in zip(source_beats, registered):
            beat.extend(cue["text"] for cue in window.get("cues", []) if cue.get("text") and cue["text"] in prompt)
    windows = [[s.strip() for paragraph in beat for s in SPLIT.split(paragraph) if s.strip()] for beat in source_beats]
    if not windows:
        raise FrameContinuityError("缺少可以定位开头、经过和收尾的分时表演。")
    cast = plan.get("cast") or {}
    names = [name for name in cast.values() if isinstance(name,str) and len(name)>1] if isinstance(cast,dict) else []
    def grounded(s):
        s = GENERIC.sub("", s).replace("保持", "").replace("维持", "")
        return RELATION.search(s) and (OBJECT.search(s) or any(n in s for n in names)
              or re.search(r"[\u3400-\u9fff]{2,}(?:握在|留在|停在|压住|滑过|绕过|贴着|倚着|越过|从.{1,12}到)",s))
    evidence={}
    declared = selected if selected is not None else section
    # Old plans use the per-frame acting windows directly. Distinct physical traces also apply to still shots.
    middle = windows[1:-1] + [windows[0],windows[-1]] if len(windows)>2 else windows
    closing=sorted(reversed(windows[-1]),key=lambda s:not END_HOLD.search(s))
    scopes = (windows[0], [s for win in middle for s in win], closing)
    for key,candidates in zip(STAGES,scopes):
        if declared is not None:
            excerpt=declared[key].strip()
            if excerpt not in prompt:
                raise FrameContinuityError(f"{LABELS[key]}的登记原句未写入实发正文。")
            localized = {"opening": source_beats[:1], "through": source_beats, "closing": source_beats[-1:]}
            if section is None and not any(excerpt in paragraph for beat in localized[key] for paragraph in beat):
                raise FrameContinuityError(f"{LABELS[key]}的原句应属于这一时段的实际表演，或进入片内连续性段。")
            candidates=[excerpt]
        found=next((s for s in candidates if grounded(s) and (key!="through" or THROUGH.search(s))
                    and s not in evidence.values()),None)
        if not found:
            raise FrameContinuityError(f"请写明{LABELS[key]}时入画的人、物或地标与其可见关系；交代运动或遮挡前后如何连上，静镜写持续的位置。")
        evidence[key]=found
    return evidence


def check_frame_continuity(plan,prompt,beats):
    evidence=evidence_lines(plan,prompt,beats)
    new_scene=plan.get("new_scene")
    if new_scene is True:
        opening_lines=list(re.finditer(r"(?:开场|首帧|开头)[^。！？\n]{0,140}",prompt))
        for part in [evidence["opening"],*(m.group() for m in opening_lines)]:
            if any(not NEGATION.search(part[:m.start()]) for m in OPENING_CLAIM.finditer(part)):
                raise FrameContinuityError("换场开头应建立本场的首画面，正文要求继承前场的实际尾帧。")
    for clause in SPLIT.split(prompt):
        if REFERENCE.search(clause) and COMPLETED.search(clause) and not re.search(r"(?:等|待|若|尚未|还未|还没|尚无|未获)",clause):
            referenced = any(
                (ref.get("id") in {"ENDPOINT", "A_TAIL"} or
                 (ref.get("provenance") or {}).get("kind") == "return_endpoint")
                and ref.get("bound") is not False
                and (re.fullmatch(r"i-[\w-]+", ref.get("node") or "") or
                     (ref.get("path") and re.fullmatch(r"[a-fA-F0-9]{64}", ref.get("sha256") or "")))
                for ref in plan.get("references", [])
            )
            if not referenced:
                raise FrameContinuityError("正文声称前镜实拍尾帧已选定或绑定，拍摄稿缺少对应原件；待拍时请用条件表述。")
    mode="scene_opening" if new_scene is True else "continuation" if new_scene is False or (plan.get("opening_continuity") or {}).get("source")=="ENDPOINT" else "within_shot"
    return {"rule":"PROMPT.FRAME_CONTINUITY","status":"checked","mode":mode,"evidence":evidence}
