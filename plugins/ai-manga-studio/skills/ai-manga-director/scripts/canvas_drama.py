"""Compile a narrative shooting plan for an existing LibTV canvas. Local files only."""
import json
import re
from pathlib import Path

import subprocess

import shot_preflight
import film_layout


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def motion_score(shot, fps):
    """Record action changes, held results and dialogue boundaries in frame order."""
    stages = shot.get("motion_stages")
    if stages is None:
        return ""
    if len(stages) != len(shot["beats"]) or any(len(row) != 3 for row in stages):
        raise ValueError(f"{shot['id']}: supply three physical cues for each action beat")
    total = fps * shot["seconds"]
    bounds = [0] + [end for end, _ in shot["beats"]]
    windows = shot.get("motion_windows", {})
    rows = {}
    required = set()
    lines = shot.get("lines", [])
    introduction = (
        "\n【排演采样表｜帧号为导演设计】\n"
        "这张表把上述一次表演展开。每行的三个数分别表示具名动作从本拍起姿到落姿走完的百分比。"
        "0%保留上一拍的受力与视线，100%保持这一拍既成姿势；相邻行间连续缓入缓出。"
        "同一动作跨行仍是同一次，禁止在每个取样点从头演起。听者在自己开口以前保留观察和呼吸。"
        "口型起止以对白段为准；表中口型一栏标记该帧的现场状态。\n"
    )
    for i, cues in enumerate(stages):
        start, end = bounds[i:i+2]
        hold = shot["readable_holds"][i][0] if "readable_holds" in shot else 0
        phases = windows.get(str(i), [[0, .53], [.18, .82], [.48, 1]])
        if len(phases) != 3 or any(not 0 <= a < b <= 1 for a, b in phases):
            raise ValueError(f"{shot['id']}: invalid pose timing in beat {i+1}")
        active_span = max(0, end - start - 1 - hold)
        for lower, upper in phases:
            required.update((start + round(lower * active_span), start + round(upper * active_span)))
        for frame in range(start, end):
            progress = min(1, (frame - start) / max(1, end - start - 1 - hold))
            measures = []
            for cue, (lower, upper) in zip(cues, phases):
                t = min(1, max(0, (progress - lower) / (upper - lower)))
                value = round(100 * t * t * (3 - 2 * t))
                measures.append(f"{cue} {value}%")
            active = "、".join(t[2] for t in lines if t[0] <= frame < t[1])
            speech = f"{active}发声，跟随原句" if active else "闭口听或换气，保持现场声"
            rows[frame] = f"F{frame:03d} / 第{i+1}拍  " + " ｜ ".join(measures) + f" ｜ {speech}"
    required.update((0, total - 1))
    for a, b in zip(bounds, bounds[1:]):
        required.update([a, b-1])
    for end, (hold, _) in zip(bounds[1:], shot.get("readable_holds", [])):
        if hold:
            required.add(end-hold)
    for a, b, *_ in lines:
        required.update([a, b-1])
    return introduction + "\n".join(rows[f] for f in sorted(required))


def compile_shot(shot, cast, fps, *, film=False):
    sid = shot["id"]
    duration = shot["seconds"]
    frames = duration * fps
    actors = shot["cast"]
    if not actors or len(set(actors)) != len(actors) or any(a not in cast for a in actors):
        raise ValueError(f"{sid}: invalid cast")
    if not isinstance(frames, int) or duration < 3 or duration > 30:
        raise ValueError(f"{sid}: wrong duration for this route")
    spaces = shot["space"]
    beats = shot["beats"]
    holds = shot.get("readable_holds")
    if holds is not None and len(holds) != len(beats):
        raise ValueError(f"{sid}: give each action beat its own visible result")
    start = 0
    acting = []
    for index, (end, action) in enumerate(beats):
        if not isinstance(end, int) or not start < end <= frames or not action.strip():
            raise ValueError(f"{sid}: invalid action at F{start}")
        acting.append(f"[F{start:03d}–F{end-1:03d}] {action}")
        if holds is not None:
            hold, result = holds[index]
            if type(hold) is not int or not 0 <= hold < end-start or not isinstance(result, str) or not result.strip():
                raise ValueError(f"{sid}: invalid reading interval in beat {index+1}")
            if hold:
                acting.append(f"  F{end-hold:03d}–F{end-1:03d} 保持本拍结果可见。{result} 保留自然呼吸和现场运动。")
        start = end
    if start != frames:
        raise ValueError(f"{sid}: missing end of timeline")
    dialogue = []
    prev_end = prev_start = -1
    performer_end = {}
    for turn in shot.get("lines", []):
        a, b, who, words, reaction, *overlap = turn
        if who not in actors or not words.strip() or not reaction.strip() or not 0 <= a < b <= frames:
            raise ValueError(f"{sid}: invalid dialogue {words!r}")
        if a < prev_start or a < performer_end.get(who, 0) or (a < prev_end and not any(overlap)):
            raise ValueError(f"{sid}: give simultaneous speakers a dramatic trigger and separate voice tracks")
        count = len(re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)*", words))
        if count > 4 and (b-a)/fps < count/4.5:
            raise ValueError(f"{sid}: read the line aloud and give it more time: {words}")
        note = f"；{overlap[0]}" if overlap else ""
        dialogue.append(f"F{a:03d}–F{b-1:03d} {cast[who]['name']} “{words}”。{reaction}{note}")
        prev_end, prev_start, performer_end[who] = max(prev_end, b), a, b
    refs = [cast[a]["node"] for a in actors]
    binding = [f"{a} {cast[a]['name']} = {{{{Node {cast[a]['node']}}}}}。{cast[a]['role']}" for a in actors]
    for detail in shot.get("prop_references", []):
        node, appearance = detail["node"], detail["appearance"]
        if not isinstance(node, str) or not node.strip() or node in refs or not isinstance(appearance, str) or not appearance.strip():
            raise ValueError(f"{sid}: supply a separate prop reference and its visible purpose")
        refs.append(node)
        binding.append(f"局部道具参考 = {{{{Node {node}}}}}。{appearance}")
    sections = [
        "【全局与空间】", f"{duration} 秒，{fps} fps 导演时间，16:9。{shot['look']}",
        spaces, shot["camera"], shot["light"],
        *([film_layout.SCENERY_ROLE] if film else []),
        "【人物与表演】", *binding, *([film_layout.PROXY_ROLE] if film else []), shot["objective"], shot["turn"], shot["acting"],
        "【镜内调度】", *acting,
        "【对白、声音与接镜】", *dialogue, shot["sound"], shot["exit"],
    ]
    if shot.get("detail"):
        sections.extend(["【分镜拍摄细节】", shot["detail"]])
    if not all(isinstance(s, str) and s.strip() for s in sections):
        raise ValueError(f"{sid}: empty direction")
    prompt = "\n".join(sections)
    if shot.get("motion_stages"):
        prompt += motion_score(shot, fps)
    return {"id": sid, "scene": shot["scene"], "name": shot["title"], "prompt": prompt, "left": refs,
            "settings": {"ratio_auto":"16:9", "duration":duration, "resolution":"720p", "count":1}}


def compile_canvas(plan):
    fps = plan["fps"]
    if type(fps) is not int or fps <= 0 or not plan["shots"]:
        raise ValueError("Specify a positive integer frame rate and ordered shots")
    cast = plan["cast"]
    if len({v["node"] for v in cast.values()}) != len(cast):
        raise ValueError("Different actors share a reference")
    shots = [compile_shot(s, cast, fps, film=bool(plan.get("film_layout"))) for s in plan["shots"]]
    if len({s["id"] for s in shots}) != len(shots):
        raise ValueError("Duplicate shot ID")
    model = plan.get("model", "kling-v4")
    ratio_key = plan.get("ratio_parameter", "ratio_auto" if model == "kling-v4" else "ratio")
    for shot in shots:
        shot["settings"].pop("ratio_auto")
        shot["settings"][ratio_key] = plan.get("ratio", "16:9")
        shot["settings"] = {**plan.get("video_settings", {}), **shot["settings"]}
    return {"model": model, "projectId":plan["projectId"], "run":False, "shots":shots}


def check_bilingual_dialogue(shots, script):
    """Verify ordered spoken English in numbered Chinese scenes with bilingual quotes."""
    heading = re.compile(r"(?m)^[ \t]*(\d{1,3})[　\t ]+[^\n]*[｜|][^\n]*$")
    # The Chinese translation after a quote distinguishes spoken dialogue from a title,
    # inscription or punctuation around a character's silent thought.
    spoken = re.compile(r"“([A-Za-z][^”\n]*)”[ \t]*（")
    headings = list(heading.finditer(script))
    scripts = {}
    for i, match in enumerate(headings):
        scene = f"S{int(match[1]):02d}"
        if scene in scripts:
            raise ValueError(f"Duplicate scene heading: {scene}")
        end = headings[i+1].start() if i+1 < len(headings) else len(script)
        scripts[scene] = spoken.findall(script[match.end():end])
    by_scene = {}
    for shot in shots:
        by_scene.setdefault(shot["scene"], []).extend(line[3] for line in shot.get("lines", []))
    for scene, lines in by_scene.items():
        if scene not in scripts:
            raise ValueError(f"{scene}: missing screenplay heading")
        original = scripts[scene]
        if original != lines:
            first = next((i for i, pair in enumerate(zip(original, lines)) if pair[0] != pair[1]),
                         min(len(original), len(lines)))
            expected = original[first] if first < len(original) else "<end of scene>"
            found = lines[first] if first < len(lines) else "<end of scene>"
            raise ValueError(f"{scene}, dialogue {first+1}: screenplay {expected!r}, shooting plan {found!r}")


def prepared_canvas(args, plan_path):
    plan = read(plan_path)
    from sd25_compiler import compile_initial, is_sd25, require_structured
    if plan.get("format")=="sd25-shot/1":
        if getattr(args,"shot",None) and args.shot != plan["shot_id"]:
            raise ValueError("所选镜号与这份分镜不同。")
        if getattr(args,"for_generation",False):
            raise ValueError("送拍请用 sd25-run 核对官方终稿、节点与飞书。")
        draft=compile_initial(plan,plan_path.parent)
        return {"model":plan["model"],"run":False,"shots":[draft]}
    if is_sd25(plan.get("model")):
        require_structured(plan)
    master=None
    if getattr(args,'for_generation',False):
        master=film_layout.path_for_plan(plan,plan_path.parent)
        if master:film_layout.validate(master,plan)
    selected = getattr(args, 'shot', None)
    from director_contract import project_context
    from series_review import SeriesError
    project,_ = project_context(plan_path.parent)
    serial = 'series_review' in project or bool((project.get('shot_scope') or {}).get('active'))
    if serial and selected is None and len(plan['shots']) != 1:
        raise SeriesError("逐镜送审项目必须选择一个当前分镜。")
    shooting_plan = plan
    if selected is not None:
        matching = [shot for shot in plan['shots'] if shot['id'] == selected]
        if len(matching) != 1:
            raise ValueError(f"Expected one occurrence of {selected} in the shooting plan")
        shooting_plan = {**plan, 'shots': matching}
    result = compile_canvas(shooting_plan)
    for shot, draft in zip(shooting_plan['shots'], result['shots']):
        final_file = shot.get('final_prompt_file')
        manuscript = shot.get('director_plan')
        directing = {"workflow":"film", "model":result["model"], "preflight":shot.get("preflight"),
                     "input_mode":plan.get("input_mode")}
        directing_base = plan_path.parent
        if serial and not manuscript:
            raise SeriesError("逐镜项目需要当前镜头的正式导演稿。")
        if manuscript or final_file:
            if manuscript:
                directing = read(plan_path.parent/manuscript)
                directing_base = (plan_path.parent/manuscript).parent
                if plan.get("film_layout"):
                    directing["film_layout"]=plan["film_layout"]
                if serial or (directing.get('director_contract') or {}).get('white_model',{}).get('prompt_mode')=='previs_led':
                    draft['prompt'] = shot_preflight.canvas_draft_prompt(directing,base=directing_base,review_only=True)['prompt']
                else:
                    draft['prompt'] = shot_preflight.render_prompt(directing,(plan_path.parent/manuscript).parent)
                for ref in directing['references']:
                    node = ref.get('node')
                    if node and node not in draft['left']:
                        draft['left'].append(node)
                import film_routes
                if film_routes.applies(directing):
                    reference_base = (plan_path.parent / manuscript).parent if "white_model" in directing.get("director_contract", {}) else plan_path.parent
                    film_routes.check_inputs(directing,reference_base,connected=draft['left'])
            else:
                draft['prompt'] = (plan_path.parent/final_file).read_bytes().decode('utf-8-sig')
            if manuscript:
                shot_preflight.match_director_plan(draft['prompt'], directing,base=(plan_path.parent/manuscript).parent)
            else:
                shot_preflight.narrative_sections(draft['prompt'], focused=None)
            for reference in draft['left']:
                if "{{Node " + reference + "}}" not in draft['prompt']:
                    raise ValueError(f"{shot['id']}: the final canvas draft dropped input reference {reference}")
            for _, _, _, words, *_ in shot.get('lines', []):
                if words not in draft['prompt']:
                    raise ValueError(f"{shot['id']}: the final prompt dropped the scripted line {words!r}")
        if shot.get("preflight"):
            budget = shot_preflight.draft_budget({"model": result["model"], "input_mode": plan.get("input_mode"),
                                                  "preflight": shot["preflight"]}, plan_path.parent)
        else:
            budget = shot_preflight.draft_budget(directing, directing_base)
        draft["acting_budget"] = shot_preflight.check_acting_budget(directing, draft["prompt"], **budget)
        if getattr(args, 'for_generation', False):
            if not (manuscript or final_file):
                shot_preflight.narrative_sections(draft['prompt'])
            actual = draft['prompt']
            if 'series_review' in project:
                from series_review import readback_for_generation
                _,actual=readback_for_generation(shot.get('preflight'),plan_path.parent)
            draft['preflight'] = shot_preflight.inspect(shot.get('preflight'), plan_path.parent,
                actual,shot.get('take_id', shot['id']),result['model'],shot['seconds'],plan['fps'],
                reference_nodes=draft['left'],film_master=master,film_shot=shot["id"])
        else:
            draft['preflight'] = {'status':'draft'}
    if plan.get("bilingual_screenplay"):
        script_path = plan_path.parent / plan["bilingual_screenplay"]
        check_bilingual_dialogue(plan["shots"], script_path.read_text(encoding="utf-8-sig"))
    return result


def command(args):
    plan_path = Path(args.plan).resolve()
    output = Path(args.out).resolve()
    if output == plan_path:
        raise ValueError("Write the compiled canvas to a separate output file")
    try:
        result = prepared_canvas(args, plan_path)
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        if getattr(args, "for_generation", False) or isinstance(exc, (shot_preflight.PromptStructureError, shot_preflight.RenderedPromptError)):
            shot_preflight.save_receipt(output, getattr(exc,"report",None) or {"status": "blocked", "reason": str(exc), **({"rule": exc.rule} if hasattr(exc, "rule") else {})})
        raise
    shot_preflight.save_receipt(output, result)
    print(f"{len(result['shots'])} shots -> {output}")
