"""Render a camera-led previs as source roles, a numbered key, and the visible acting beats."""
import re
from collections import Counter

HEADINGS = ("白模与摄影", "素材与占位", "分时表演")
EXPANDED_HEADINGS = ("实拍设置", "接点和素材", "编号与机位", "镜尾接续", "分时表演")
AUTHORITY = "全镜沿同一条白模视频逐帧拍摄。机位、焦距、景别、运动速度、遮挡、场景和人物的出入画均取自白模。"
PERFORMANCE = "演员在原落点和原走位上自然表演，眼神、呼吸、衣物和受力交给真人。"


class PrevisFormatError(ValueError):
    rule = "PROMPT.STRUCTURE"


def check_reference_mentions(references, text):
    """Resolve draft/canonical mentions; a raw canvas snapshot supplies numbered medium slots."""
    chips = {value.strip() for value in re.findall(r"\{\{([^{}\n]+)\}\}", text)}
    slots = Counter()
    unknown_nodes = Counter()
    registered_nodes = {r.get("node") for r in references}
    node_types = {"i": "image", "v": "video", "a": "audio", "t": "text"}
    for chip in chips:
        match = re.fullmatch(r"(Image|Video|Audio|Text|Mixed) [1-9]\d*", chip)
        if match:
            slots[match[1].lower()] += 1
        direct = re.fullmatch(r"Node ([ivat]-[\w-]+)", chip)
        if direct and direct[1] not in registered_nodes:
            unknown_nodes[node_types[direct[1][0]]] += 1
    needed = Counter()
    seen = set()
    for ref in references:
        node = ref.get("node") or ""
        key = node or ref["id"]
        if key in seen or ref["id"] in chips or (node and f"Node {node}" in chips):
            continue
        seen.add(key)
        kind = ref.get("kind")
        if kind not in {"image", "video", "audio", "text"}:
            kind = node_types.get(node.split("-")[0])
        # Local continuity drafts may deliberately leave the endpoint unbound. Its
        # attached node is checked by canvas_draft_prompt when a snapshot is supplied.
        if not node and not kind and ref["id"] in {"ENDPOINT", "A_TAIL", "SCENE_OPEN"}:
            kind = "image"
        if not node and kind and unknown_nodes[kind]:
            unknown_nodes[kind] -= 1
            continue
        needed[kind] += 1
    deficit = sum(max(0, count-slots[kind]) for kind, count in needed.items() if kind)
    if deficit > slots["mixed"] or sum(needed.values()) > sum(slots.values()):
        raise PrevisFormatError("摄影和素材层须说明本镜各参考的职责并保留相应的素材引用。")


def selected(plan):
    white = (plan.get("director_contract") or {}).get("white_model") or {}
    return white.get("prompt_mode") == "previs_led"


def legend(white):
    from proxy_prompt import SHAPES
    labels = {row["id"]: row["represents"] for row in white["entries"]}
    groups = {}
    for key, row in white["screen_bindings"].items():
        group = row["owner"], row["shape"], row["use"], tuple(row.get("looks", []))
        groups.setdefault(group, []).append(key)
    lines = []
    scenery = []
    for (owner, shape, use, looks), keys in groups.items():
        ids = owner if shape == "set_mesh" and use == "set" else "、".join(sorted(keys))
        symbol = SHAPES[shape]
        if use == "cast":
            source = "".join(f"【{r}】" for r in looks)
            scenes = [white["scene_registration"][r] for r in looks if r in white.get("scene_registration", {})]
            if scenes and not any(owner == lm["id"] for scene in scenes for lm in scene["landmarks"]):
                lines.append(f"{ids} {symbol}由{labels[owner]}原位出演，衣料与光感沿用{source}。")
            else:
                note = white["screen_bindings"][keys[0]].get("treatment", "") if not scenes else ""
                lines.append(f"{ids} {symbol}由{labels[owner]}原位出演，外观取{source}。{note}")
        elif use in ("guide", "body_part"):
            for key in keys:
                lines.append(f"{key} {white['screen_bindings'][key]['treatment']}")
        elif use == "prop":
            scenery.append(f"{ids}＝{labels[owner]}")
        else:
            scenery.append(f"{ids}（{symbol}）＝{labels[owner]}")
    if scenery:
        lines.append("布景和道具只随白模原轮廓显露。")
        lines.extend("，".join(scenery[i:i + 6]) + "。" for i in range(0, len(scenery), 6))
    return lines


def photo_line(ref, white, link):
    ids = "、".join(item["id"] for item in link["landmarks"])
    return f"【{ref}】与【{white['reference']}】F{link['frame']:03d}同机位，按{ids}逐项对位。"


def window_line(window):
    cues = [item["text"].strip() for item in window.get("cues", [])]
    acting = []
    for actor, text in window["actors"].items():
        line = text.strip()
        arrival = window.get("arrivals", {}).get(actor)
        if arrival and arrival["frame"] != window["first"] and not re.match(r"^F\d+", line):
            line = f"F{arrival['frame']:03d} {line}"
        acting.append(f"{actor} {line}")
    return f"F{window['first']:03d}–{window['last']:03d}　" + " ".join(cues + acting)


def check_windows(white, frames_by_actor, verified_events, last):
    from proxy_prompt import ObjectPromptError, substantive
    windows = white.get("performance_windows")
    if not isinstance(windows, list) or not windows:
        raise ObjectPromptError("白模主导稿缺少本镜的表演时间窗")
    cursor, seen = 0, set()
    for win in windows:
        first, end = win.get("first"), win.get("last")
        actors, cues = win.get("actors"), win.get("cues", [])
        arrivals = win.get("arrivals", {})
        if (type(first) is not int or type(end) is not int or first != cursor or end < first
                or not isinstance(actors, dict) or not isinstance(cues, list) or not (actors or cues)):
            raise ObjectPromptError("白模主导稿的表演或空镜时间窗必须连续且有内容")
        if not isinstance(arrivals, dict) or not arrivals.keys() <= actors.keys():
            raise ObjectPromptError("入画提示必须对应本拍的已编号演员")
        for owner, text in actors.items():
            samples = frames_by_actor.get(owner, set())
            if not substantive(text) or not any(first <= f <= end for f in samples):
                raise ObjectPromptError(f"F{first:03d}–{end:03d} 的 {owner} 缺少同帧可见依据或具体表演")
            for frame in map(int, re.findall(r"F(\d+)", text)):
                if not first <= frame <= end or frame not in samples:
                    raise ObjectPromptError(f"{owner} F{frame:03d} 的实发表演在白模同帧看不见")
            if owner in arrivals:
                arrival = arrivals[owner]
                if not isinstance(arrival, dict) or not isinstance(arrival.get("mesh"), str) or type(arrival.get("frame")) is not int:
                    raise ObjectPromptError(f"{owner} 入画提示须指明人体形体和帧号")
                mesh, frame = arrival["mesh"], arrival["frame"]
                binding = white["screen_bindings"].get(mesh, {})
                if (binding.get("use") != "cast" or binding.get("owner") != owner or not first <= frame <= end
                        or (mesh, frame, "enter") not in verified_events):
                    raise ObjectPromptError(f"{owner} F{frame:03d} 与白模人体的实际入画边界不符")
                stamped = re.match(r"^\s*F(\d+)", text)
                if stamped and int(stamped[1]) != frame:
                    raise ObjectPromptError(f"{owner} 的文字入画提示必须对应白模 F{frame:03d}")
        for cue in cues:
            if (not isinstance(cue, dict) or type(cue.get("frame")) is not int or not first <= cue["frame"] <= end
                    or (cue.get("mesh"), cue["frame"], cue.get("event")) not in verified_events
                    or not substantive(cue.get("text"))):
                raise ObjectPromptError(f"F{first:03d}–{end:03d} 的画面提示必须取自已核验的白模事件")
            if any(int(frame) != cue["frame"] for frame in re.findall(r"F(\d+)", cue["text"])):
                raise ObjectPromptError(f"{cue['mesh']} 的实发地标时间与白模 F{cue['frame']:03d} 不符")
        seen.update(actors)
        cursor = end + 1
    if cursor != last + 1 or set(frames_by_actor) != seen:
        raise ObjectPromptError("表演时间窗须覆盖整镜，并为本镜每位可见演员交代一次可见表演")


def sections(prompt, plan=None):
    lines = [ln.strip() for ln in prompt.splitlines() if ln.strip()]
    sections_by_name = {}
    names = []
    for line in lines:
        heading = re.fullmatch(r"【([^【】]+)】", line)
        if heading:
            names.append(heading[1])
            sections_by_name[heading[1]] = []
        elif names:
            sections_by_name[names[-1]].append(line)
    layout = EXPANDED_HEADINGS if names[:1] == [EXPANDED_HEADINGS[0]] else HEADINGS
    allowed = (list(layout), [*layout[:-1], "帧间连续性", layout[-1]])
    if names not in allowed or lines[0] != f"【{layout[0]}】":
        raise PrevisFormatError("白模主导导演稿须依序保留【白模与摄影】【素材与占位】【分时表演】，或本片完整的展开版标题。")
    if any(not sections_by_name[name] for name in names):
        raise PrevisFormatError("白模主导导演稿有空白的章节。")
    camera = "\n".join(sections_by_name[layout[0]])
    mapping_name = "编号与机位" if layout == EXPANDED_HEADINGS else "素材与占位"
    if layout == EXPANDED_HEADINGS:
        camera += "\n" + "\n".join(sections_by_name["接点和素材"])
    if not re.search(r"白模|预演|previs", camera, re.I) or not re.search(r"机位|摄影|镜|取景|camera", camera, re.I):
        raise PrevisFormatError("摄影层须写明本镜白模及其摄影职责。")
    if plan is not None:
        white = plan["director_contract"]["white_model"]
        mapping_lines = sections_by_name[mapping_name]
        for mesh, binding in (white.get("screen_bindings") or {}).items():
            item = binding["owner"] if binding.get("shape") == "set_mesh" and binding.get("use") == "set" else mesh
            token = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(item) + r"(?![A-Za-z0-9_.])")
            matching = [line for line in mapping_lines if token.search(line)]
            if not any(re.search(r"＝|=|→|对应|替换|代替|所指|代表|由|是|为|出演|plays?|represents?", line, re.I)
                       or any(binding.get(key) and binding[key] in line for key in ("target", "treatment"))
                       for line in matching):
                raise PrevisFormatError(f"素材与占位层缺少 {mesh} 对应的人物、布景或道具。")
        preamble = "\n".join(lines[:lines.index(f"【{layout[-1]}】")])
        check_reference_mentions(plan.get("references", []), preamble)
    time_lines = lines[lines.index("【分时表演】") + 1:]
    cursor = 0
    for line in time_lines:
        span = re.fullmatch(r"F(\d+)–(\d+)\s+(.+)", line)
        if not span or int(span[1]) != cursor or int(span[2]) < cursor:
            raise PrevisFormatError("白模主导实发表演时间窗缺失或不连续")
        cursor = int(span[2]) + 1
    if not time_lines:
        raise PrevisFormatError("白模主导实发稿缺少表演时间窗")
    return len(time_lines)


def render(plan, actor_cues=()):
    from proxy_prompt import reference_lines
    from white_model_contract import compile_white_model_contract
    white = plan["director_contract"]["white_model"]
    if not white.get("screen_bindings") or not any(
        ref.get("id") == white.get("reference") and ref.get("kind") == "video" for ref in plan["references"]
    ):
        raise ValueError("白模主导稿需要本镜完整的视频参考与逐物编号")
    compile_white_model_contract(white)
    lines = ["【白模与摄影】", AUTHORITY, PERFORMANCE, white["take_style"], "", "【素材与占位】"]
    for ref in plan["references"]:
        lines.append(f"【{ref['id']}】{ref['purpose']}")
    lines.extend(reference_lines(white))
    lines.extend(legend(white))
    lines.extend(actor_cues)
    lines.extend(["", "【分时表演】"])
    lines.extend(window_line(win) for win in white["performance_windows"])
    from frame_continuity import render_notes
    return render_notes(plan, "\n".join(lines) + "\n", "【分时表演】")

