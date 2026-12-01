"""Measure support changes and handoffs against a shot's editable Blender scene."""
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile


RULE = "SET.PHYSICAL_BLOCKING"
PATTERNS = {
    "clearance": r"(?:穿过|通过|穿行|侧身(?:挤|穿|通)?过|挤过|挤进|钻过)(?:一道|一条|这道|那道|一道很|很|十分|非常|了|的|这条|狭窄的|狭窄|窄小的|窄小|窄){0,4}(?:窄门|狭门|窄巷|窄道|狭道|窄缝|狭缝|窄通道)|(?:穿过|通过|挤过|钻过|侧身经过).{0,5}(?:狭窄|窄小|仅容一人)的?(?:门|通道|走廊|巷|缝)|(?:贴着|紧贴|贴近)(?:墙面?|障碍物?|栏杆|门框).{0,9}(?:转身|侧身|走过|绕过|穿行)|(?:转身|侧身).{0,6}(?:贴墙|贴着墙|紧贴墙)|(?:衣摆|裙摆|披风|道具).{0,8}(?:擦过|绕过|贴着)(?:栏杆?|护栏|门框|墙)|\b(?:squeez\w*|sid(?:le|les|ling)|pass(?:es|ing)?|walk(?:s|ing)?) (?:through|past) (?:a |the )?(?:narrow|tight|cramped) (?:door(?:way)?|gap|passage|corridor)\b|\b(?:turns?|pivots?|walks?) (?:with .{0,20} |close |tightly )?against (?:a |the )?wall\b",
    "rise": r"起身|站起|起立|离座|从座位上起来|\b(?:stands? up|standing up|gets? (?:up|to (?:his|her|their) feet)|rises? from (?:the |a )?(?:seat|chair|bench))\b",
    "shore_exit": r"(?:游|爬|涉水|从水中|从水里|登)上岸|(?:爬|走|游|回)上河岸|\b(?:climbs?|swims?|wades?) (?:ashore|onto (?:the )?(?:river)?bank)\b",
    "level_change": r"(?:上|下|登上|走下|踏上|迈上|走上|走下|爬上|沿着)[了过]*(?:楼梯|台阶|阶梯)|(?:走|踏|爬|登)(?:上|下)楼|\b(?:ascends?|descends?) (?:the |a )?(?:stairs?|steps?)\b|\b(?:steps?|walks?|climbs?) (?:up|down|onto|off) (?:the |a )?(?:stairs?|steps?|platform)\b",
    "vehicle_transfer": r"(?:上|下|登上|走下|跨入|进入|离开|跳下|跳上)(?:了)?(?:马车|车厢|汽车|船只|小舟|船|车)(?!道|旁|站|门把|牌)|\b(?:gets?|getting|steps?|stepping|climbs?|climbing) (?:in(?:to)?|out of|on(?:to)?|off) (?:the |a )?(?:bus|train|car|boat|vehicle|carriage)\b|\b(?:boards?|disembarks?)(?: (?:from )?(?:a |the )?(?:boat|ship|train|bus|vehicle))\b",
    "handoff": r"交接|递(?:[给过出回]|到.{0,8}手)|交给|转交|接过|交到.{0,8}手|\bhand(?:s|ed|ing)? (?:over|back|off)\b|\bhands? .{1,35}? to \w|\b(?:handoff|hand-off|passes? .{1,35}? to \w)",
}
PATTERNS["clearance"] += r"|贴墙(?:转身|侧身|穿行|行走)|(?:衣摆|裙摆|披风|衣角).{0,5}绕(?:开|过)?(?:栏杆|护栏|栅栏)|\b(?:hem|cloak|skirt)\b.{0,20}\b(?:sweeps?|brushes?) past (?:a |the )?(?:rail|post)\b"
STRUCTURED = ("title", "action", "actions", "blocking", "beats", "segments", "physical_transitions",
              "shot_action", "script_action", "script", "description", "movement", "end_state",
              "entry_state", "exit_state", "performance", "timeline", "shot_timeline", "performance_beats")
SKIP = {"lines", "dialogue", "speech", "quote", "avoid", "negative", "negative_prompt", "references",
        "physical_blocking", "source_files", "sound", "audio", "audio_contract", "trigger"}
NEGATIVE = re.compile(r"(?:没有|不能|不得|避免|无需|不要|并未|不必|不会|不可|未曾|并不|未|不)\s*(?:让.{1,8}|再|直接|突然|提前|从.{1,5})?\s*$|\b(?:never|without|cannot|must not|do not|does not|doesn't|no)\s*(?:suddenly|immediately)?\s*$", re.I)
SUSPENDED = re.compile(r"(?:腿|足|脚).{0,14}(?:垂|悬|吊).{0,14}(?:河|水|海|空)|(?:脚下|足下).{0,6}(?:河|海|水)|(?:feet|legs)\b.{0,30}(?:hang|dangl|suspend).{0,25}(?:water|river|void)", re.I)
OFFSCREEN = re.compile(r"画外|镜外|不(?:在|出现于)画面|off[- ]?(?:camera|screen)|out of (?:the )?(?:shot|frame)", re.I)
REVERSED_RISE = re.compile(r"(?:先.{0,5})?(?:站起(?:来)?|起身)(?:之后|以后|后|[，,]\s*(?:然后|再|才)).{0,18}(?:收(?:回|腿)|双脚(?:才|再)?落|踩(?:实|稳|上)|把脚.{0,10}岸)|(?:stand(?:s|ing)? up|rise(?:s)?)[ ,]*(?:then|before).{0,32}(?:plant|bring.{0,8}feet|put.{0,8}feet)", re.I)


def _values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, part in value.items():
            if key not in SKIP:
                yield from _values(part)
    elif isinstance(value, (list, tuple)):
        for part in value:
            yield from _values(part)


def _phrases(row):
    if not isinstance(row, dict):
        return []
    result = [s for key in STRUCTURED for s in _values(row.get(key))]
    for section in ("director_contract", "storyboard"):
        if isinstance(row.get(section), dict):
            result += [s for key in STRUCTURED for s in _values(row[section].get(key))]
    return result


def _project_rows(project, shot_id):
    if not isinstance(project, dict) or not shot_id:
        return []
    rows = []
    for key in ("shots", "shot_plan", "storyboard", "physical_transitions", "clearance_pairs"):
        group = project.get(key)
        if isinstance(group, dict):
            if shot_id in group:
                selected = group[shot_id]
                if key in ("physical_transitions","clearance_pairs") and isinstance(selected, list):
                    selected = {key:selected}
                if isinstance(selected, dict):
                    rows.append(selected)
                continue
            group = group.get("shots", group.get("rows", []))
        if isinstance(group, list):
            for item in group:
                if isinstance(item,dict) and item.get("shot_id",item.get("id")) == shot_id:
                    if key in ("physical_transitions","clearance_pairs") and key not in item:
                        rows.append({key:[item]})
                    else:
                        rows.append(item)
    return rows


def _triggers(row, project, prompt):
    shot_id = row.get("shot_id", row.get("id"))
    phrases = []
    declared = set()
    for item in [row, *_project_rows(project, shot_id)]:
        phrases.extend(_phrases(item))
        if item.get("clearance_pairs"):
            declared.add("clearance")
        for event in item.get("physical_transitions") or []:
            name = event.get("kind") if isinstance(event, dict) else event
            if isinstance(name, str):
                declared.add(name)
    if prompt:
        phrases.extend(str(prompt).splitlines())
    for phrase in phrases:
        # Dialogue may mention another time or person. Use the enacted directions.
        phrase = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', ' ', phrase)
        for clause in re.split(r"[。；;\n]", phrase):
            if re.match(r"^\s*(?:对白|台词|dialogue)\s*[:：]", clause, re.I):
                continue
            for kind, pattern in PATTERNS.items():
                if any(not NEGATIVE.search(clause[:m.start()]) for m in re.finditer(pattern, clause, re.I)):
                    declared.add(kind)
    return sorted(declared)


def _named_actions(row, cast):
    """Resolve explicit shot actor IDs immediately preceding an enacted action."""
    actors = {str(k).removesuffix(".B") for k in cast}
    found = set()
    for clause in _phrases(row):
        for actor in actors:
            for kind, pattern in PATTERNS.items():
                for phrase in re.finditer(re.escape(actor)+r"(?![\w.])\s*(?:[：:，,]\s*)?([^。；;，,\n]{0,24})",clause,re.I|re.ASCII):
                    match = re.search(pattern,phrase[1],re.I)
                    prefix = phrase[1][:match.start()] if match else ""
                    other_actor = any(other != actor and other in prefix for other in actors)
                    observer = re.search(r"看着|望着|看见|等着|等待|watch(?:es|ing)?|waits? for",prefix,re.I)
                    if match and not other_actor and not observer and not NEGATIVE.search(prefix):
                        found.add((kind,actor))
    return found


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _ids(value):
    result = [value] if isinstance(value, str) else value
    _require(isinstance(result, list) and result and all(isinstance(x, str) and x.strip() for x in result),
             "接触实体需有稳定编号。")
    return result


def _artifact(ref, base, suffix):
    from director_contract import digest
    _require(isinstance(ref, dict) and isinstance(ref.get("path"), str) and ref["path"].strip(),
             "缺少实际文件路径。")
    path = (base / ref["path"]).resolve(strict=True)
    _require(path.is_file() and path.suffix.lower() == suffix and digest(path) == ref.get("sha256"),
             f"实际文件类型或版本不符：{path.name}")
    return path


def inspect_physical_blocking(shot, base_dir, *, prompt=None, project=None, blender=None):
    from director_contract import digest, project_context
    from proxy_space import blender_executable

    base = Path(base_dir).resolve()
    report = {"rule": RULE, "status": "not_applicable", "triggers": [], "issues": []}
    try:
        disk_project, root = project_context(base)
        kinds = _triggers(shot, project if project is not None else disk_project, prompt)
        report["triggers"] = kinds
        settings = shot.get("physical_blocking")
        if not kinds and settings is None:
            return report
        _require(isinstance(settings, dict), "动作发生承重或归属变化，缺少本镜 physical_blocking 物理预演。")
        blend = _artifact(settings.get("blend"), base, ".blend")
        design = _artifact(settings.get("observations"), base, ".json")
        manifest = json.loads(design.read_text(encoding="utf-8-sig"))
        shot_id = shot.get("shot_id", shot.get("id"))
        checksum = settings["blend"]["sha256"]
        _require(shot_id and manifest["shot"] == shot_id and manifest["blend_sha256"] == checksum,
                 "物理预演与本镜编号或 Blender 版本不符。")
        white = (shot.get("director_contract", {}).get("white_model") or {})
        space_map = (shot.get("director_contract", {}).get("proxy_space") or {})
        scene_name = space_map.get("camera_scene") or (white.get("scene_geometry") or {}).get("scene")
        _require(not scene_name or scene_name == manifest["scene"], "物理预演与本镜正式摄影机场景不同。")
        official = shot.get("source_files", {}).get("scene")
        if official:
            options = [base / official] + ([root / official] if root else [])
            _require(any(p.resolve() == blend for p in options), "物理核验与送拍工程路径不同。")
        if white.get("source_sha256"):
            _require(white["source_sha256"] == checksum, "物理核验与正式白模版本不同。")
        events = manifest.get("events", [])
        pairs = manifest.get("clearance_pairs", [])
        _require(isinstance(events, list) and isinstance(pairs,list) and (events or pairs)
                 and isinstance(manifest["scene"], str) and manifest["scene"],
                 "缺少真实场景和物理转变。")
        named = {e["kind"] for e in events}
        _require("clearance" not in named and named <= PATTERNS.keys() and set(kinds) <= (named | ({"clearance"} if pairs else set())),
                 "物理事件未覆盖本镜实际动作或类型未知。")
        current_rows = [shot, *_project_rows(project if project is not None else disk_project, shot_id)]
        for row in current_rows:
            available = [*events, *[{**pair,"kind":"clearance"} for pair in pairs]]
            for expected in row.get("clearance_pairs") or []:
                matches = [pair for pair in pairs if all(pair.get(k)==v for k,v in expected.items()
                           if k in ("mover","obstacle","frames","allow_touch","substeps"))]
                _require(matches and expected.get("mover") and expected.get("obstacle"), "未实测本镜登记的完整避障对象对与时段。")
            for item in row.get("physical_transitions") or []:
                expected = item if isinstance(item, dict) else {"kind": item}
                keys = ("kind", "id", "actor", "receiver", "prop", "frames", "from_surface", "to_surface","mover","obstacle")
                match = next((e for e in available if all(e.get(k) == expected[k] for k in keys if k in expected)), None)
                _require(match is not None, "实测数量、演员、道具或顺序与声明的关键动作不符。")
                available.remove(match)
        space = [str(prompt or ""), *(_phrases(shot)), *_values(shot.get("space_contract", ""))]
        if "clearance" in kinds and not any(row.get("clearance_pairs") or
                any(isinstance(x,dict) and x.get("kind")=="clearance" and x.get("obstacle")
                    for x in row.get("physical_transitions") or []) for row in current_rows):
            for pair in pairs:
                cue = pair.get("cue")
                _require(isinstance(cue,str) and re.search(PATTERNS["clearance"],cue,re.I)
                         and any(cue in phrase for phrase in space), "本镜避障对象须关联拍摄计划，或逐对引用本镜的实际动作原文 cue。")
        if "rise" in kinds and any(SUSPENDED.search(part) for part in space):
            _require(any(e.get("initial_below") for e in events if e["kind"] == "rise"),
                     "离座前双脚悬于水面或空处，需实测开场脚下的表面。")
        if prompt and any(e["kind"] == "rise" and e.get("initial_below") and not e.get("support_phases") for e in events):
            backwards = REVERSED_RISE.search(prompt)
            _require(not backwards or NEGATIVE.search(prompt[:backwards.start()]), "实发动作写成起身后才收腿或落脚，与先落在支撑面再起身的预演顺序相反。")
        actor_ids = set(shot.get("identity_map") or {})
        for row in current_rows:
            for kind, actor in _named_actions(row, actor_ids):
                _require((kind=="clearance" and any(p["mover"]==actor or p["mover"].startswith(actor+".") for p in pairs))
                         or any(e["kind"]==kind and e["actor"].removesuffix(".B")==actor for e in events),
                         f"没有 {actor} 的 {kind} 实测，另一名演员的资料不能代替。")
        intervals = {}
        image_paths = []
        for pair in pairs:
            ids = [pair["mover"],pair["obstacle"]]
            _require(len(set(_ids(ids)))==2, "避障核验需要两个不同的实体编号。")
            frames = pair["frames"]
            _require(isinstance(frames,list) and len(frames)==2 and all(type(f) is int for f in frames)
                     and 0 <= frames[0] < frames[1], "避障区间须按先后给出起帧与末帧。")
            _require(type(pair.get("allow_touch",True)) is bool and type(pair.get("substeps",1)) is int
                     and 1 <= pair.get("substeps",1) <= 8, "需明确贴面接触策略，子帧采样须为 1–8。")
            _require(isinstance(pair.get("renders"), list) and len(pair["renders"]) == 2, "避障区间需要两张对应原机位首末帧。")
        for e in events:
            frames = e["frames"]
            _require(isinstance(frames, list) and len(frames) == 3 and all(type(f) is int and f >= 0 for f in frames)
                     and frames[0] < frames[1] < frames[2], "须按先后选择三个不同关键帧。")
            if actor_ids:
                _require(e["actor"] in actor_ids or e["actor"].removesuffix(".B") in actor_ids, "实测演员不在本镜定妆名单。")
            group = (e["actor"], e["kind"])
            _require(frames[0] >= intervals.get(group,-1), "同一人物的同类事件关键帧重复、重叠或倒序。")
            intervals[group] = frames[2]
            renders = e["renders"]
            _require(isinstance(renders, list) and len(renders) == 3, "三个关键状态须分别有同版本的原机位画面。")
            # A fixed camera can legitimately see identical pixels while a foot moves
            # behind a wall. Each frame is rendered again and measured independently.
            image_paths.append([_artifact(r, design.parent, ".png") for r in renders])
            _require(len(e["visibility"]) == 3 and all(v in ("context", "contact","offscreen") for v in e["visibility"]),
                     "逐关键帧登记人物可见 context、接触点可见 contact 或剧情明确的 offscreen。")
            if "offscreen" in e["visibility"]:
                citation = e.get("offscreen_evidence")
                _require(isinstance(citation,str) and OFFSCREEN.search(citation) and any(citation in part for part in space),
                         "画外动作须提供本镜原文明确的画外依据。")
            contacts = e["hands"] if e["kind"] == "handoff" else e["feet"]
            lengths = (1,2) if e["kind"] == "rise" and e.get("support_phases") else (2,)
            _require(isinstance(contacts, list) and len(_ids(contacts)) in lengths and len(set(contacts)) == len(contacts),
                     "接触点数量或身份无效。单足离座可逐阶段登记实际承重点。")
            if e["kind"] == "rise" and not e.get("support_phases"):
                words = r"(?:两|双)(?:只)?(?:脚|足)(?:都|已|已经|先|底|再|回岸后|先后|一起|牢牢|稳稳地|回到岸上)?(?:踩|踏|落|着地|站稳)|(?:plant|set)\w* both feet"
                e["_both_planted"] = e.get("plant_both") is True or any(re.search(words,s,re.I) for s in space)
            if e["kind"] != "handoff":
                _ids(e["from_surface"])
                _ids(e["to_surface"])
                if e.get("initial_below"):
                    _ids(e["initial_below"])
        for pair in pairs:
            image_paths.append([_artifact(r, design.parent, ".png") for r in pair["renders"]])
        with tempfile.TemporaryDirectory(prefix="ai-manga-physical-") as tmp:
            temp = Path(tmp)
            manifest_path = temp / "probes.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            run = subprocess.run([blender_executable(blender), "-b", "--factory-startup", "--disable-autoexec",
                                  str(blend), "--python-exit-code", "1", "-P", __file__, "--", str(manifest_path)],
                                 capture_output=True, timeout=600)
            out = temp / "observed.json"
            if run.returncode or not out.exists():
                lines = (run.stdout + run.stderr).decode("utf-8", "replace").splitlines()
                reason = next((s.strip() for s in reversed(lines)
                               if re.match(r"\s*\w+Error:", s)), "Blender 未能复测本镜。")
                raise ValueError(reason)
            report["observations"] = json.loads(out.read_text(encoding="utf-8"))
            from PIL import Image, ImageChops, ImageStat
            for e, paths in zip([*events,*pairs], image_paths):
                for frame, expected in zip(e["frames"], paths):
                    with Image.open(expected) as image, Image.open(temp / f"F{frame}.png") as actual:
                        _require(image.size == actual.size and min(image.size) >= 32, "原画尺寸与本镜渲染不符。")
                        diff = ImageChops.difference(image.convert("RGB"), actual.convert("RGB"))
                        _require(max(ImageStat.Stat(diff).mean) <= .5 and
                                 sum(sum(h[17:]) for h in [ch.histogram() for ch in diff.split()]) <= image.width*image.height*.003,
                                 f"F{frame} 证据图与实际 Blender 同帧重渲染不一致。")
        _require(digest(blend) == checksum and digest(design) == settings["observations"]["sha256"],
                 "核对期间源文件变化。")
        report.update(status="pass", blend_sha256=checksum)
    except (KeyError, TypeError, ValueError, OSError, ImportError, subprocess.SubprocessError) as exc:
        report.update(status="blocked", issues=[str(exc)])
    return report


def _clearance_mesh(obj, graph, scale):
    """Triangulate the evaluated render proxy in world metres, including modifiers."""
    from collections import Counter
    from mathutils.bvhtree import BVHTree

    ev = obj.evaluated_get(graph)
    _require(ev.type == "MESH" and not ev.hide_render, f"避障实体缺少有效网格 {obj.name}")
    data = ev.to_mesh()
    try:
        data.calc_loop_triangles()
        v = [ev.matrix_world @ p.co * scale for p in data.vertices]
        tris = [tuple(t.vertices) for t in data.loop_triangles if t.area>1e-14]
    finally:
        ev.to_mesh_clear()
    _require(v and tris, f"避障实体没有三角面 {obj.name}")
    edges = Counter(tuple(sorted((t[i],t[(i+1)%3]))) for t in tris for i in range(3))
    lo = [min(p[i] for p in v) for i in range(3)]
    hi = [max(p[i] for p in v) for i in range(3)]
    return {"v":v,"tri":tris,"bvh":BVHTree.FromPolygons(v,tris,all_triangles=True),
            "closed":all(n==2 for n in edges.values()), "lo":lo, "hi":hi}


def _inside(mesh, pt, eps):
    """Odd/even test in a closed solid after excluding points on its skin."""
    from mathutils import Vector
    if not mesh["closed"] or any(pt[k] <= mesh["lo"][k]+eps or pt[k] >= mesh["hi"][k]-eps for k in range(3)):
        return False
    tree = mesh["bvh"]
    dist = tree.find_nearest(pt)[3]
    if dist is None or dist <= eps:
        return False
    votes = 0
    for direction in ((.912,.329,.207),(-.237,.863,.446),(.346,-.196,.918)):
        unit = Vector(direction).normalized()
        origin = pt
        hits = 0
        while True:
            hit = tree.ray_cast(origin,unit)[0]
            if hit is None:
                break
            hits += 1
            _require(hits <= len(mesh["tri"])+1,"避障网格射线求交不收敛，请检查代理网格。")
            origin = hit + unit * (eps*.2)
        votes += hits%2
    return votes >= 2


def _mesh_collision(a, b, allow_touch):
    eps = .0002  # 0.2 mm in metre-normalized geometry
    if any(a["hi"][k]<b["lo"][k]-eps or b["hi"][k]<a["lo"][k]-eps for k in range(3)):
        return None
    overlaps = a["bvh"].overlap(b["bvh"])
    if not allow_touch and overlaps:
        return "表面发生接触"
    for src,dst in ((a,b),(b,a)):
        for point in src["v"]:
            if _inside(dst,point,eps):
                return "几何顶点穿入实体内部"
            if not allow_touch and dst["bvh"].find_nearest(point)[3] <= eps:
                return "表面发生接触"
    for ia,ib in overlaps:
        pa = [a["v"][n] for n in a["tri"][ia]]
        pb = [b["v"][n] for n in b["tri"][ib]]
        na = (pa[1]-pa[0]).cross(pa[2]-pa[0]).normalized()
        nb = (pb[1]-pb[0]).cross(pb[2]-pb[0]).normalized()
        da = [nb.dot(p-pb[0]) for p in pa]
        db = [na.dot(p-pa[0]) for p in pb]
        if min(da)<-eps and max(da)>eps and min(db)<-eps and max(db)>eps:
            return "三角面横穿障碍表面"
        # Coincident closed solids may have zero strictly interior *vertices*.
        for pts,nrm,target in ((pa,na,b),(pb,nb,a)):
            middle = (pts[0]+pts[1]+pts[2])/3
            if _inside(target,middle,eps):
                return "面片位于实体内部"
            if a["closed"] and b["closed"]:
                for sign in (-1,1):
                    probe = middle + nrm*(eps*3*sign)
                    if _inside(a,probe,eps) and _inside(b,probe,eps):
                        return "实体内部重叠"
    return None


def _clearance(scene, graph, objects, pair):
    start,end = pair["frames"]
    _require(end <= scene.frame_end - scene.frame_start, "避障末帧超出本镜实际时长。")
    mover,obstacle = pair["mover"],pair["obstacle"]
    steps = pair.get("substeps",1)
    nearest_boxes = math.inf
    moved = False
    baseline = None
    allow_touch = pair.get("allow_touch",True)
    for tick in range(start*steps,end*steps+1):
        frame, sub = divmod(tick,steps)
        scene.frame_set(scene.frame_start+frame,subframe=sub/steps)
        a,b = [_clearance_mesh(objects[k],graph,scene.unit_settings.scale_length) for k in (mover,obstacle)]
        nearest_boxes = min(nearest_boxes, math.sqrt(sum(max(0,a["lo"][i]-b["hi"][i],b["lo"][i]-a["hi"][i])**2 for i in range(3))))
        relative = [a["v"][i]-b["v"][j] for i,j in ((0,0),(len(a["v"])//2,0),(-1, len(b["v"])//2))]
        if baseline is None:
            baseline = relative
        elif any((u-v).length>.0002 for u,v in zip(baseline,relative)):
            moved = True
        reason = _mesh_collision(a,b,allow_touch)
        _require(reason is None,f"F{tick/steps:g} {mover} 与 {obstacle}：{reason}。")
    _require(moved, "登记的避障区间没有测到实体间的相对运动。")
    return {"kind":"clearance","mover":mover,"obstacle":obstacle,"frames":[start,end],
            "samples":(end-start)*steps+1,"substeps":steps,"allow_touch":allow_touch,
            "nearest_aabb_distance_m":round(nearest_boxes,5),
            "scope":"只检查登记的变形后代理网格和采样时刻；开口面只测表面横穿，不推断开放面的实体内外。采样之间的快速或薄小接触、未建模的衣料、人体等须单独审看。"}



def _native(manifest, folder):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    scene = bpy.data.scenes[manifest["scene"]]
    _require(scene.camera, "镜头缺少实际摄影机。")
    bpy.context.window.scene = scene
    scale = scene.unit_settings.scale_length
    rate = scene.render.fps / scene.render.fps_base
    _require(scale > 0 and rate > 0, "无效的 Blender 米制或帧率。")
    objects = {}
    for ob in scene.objects:
        key = ob.get("proxy_id")
        if key:
            _require(key not in objects, f"重复实体编号 {key}")
            objects[key] = ob
    graph = bpy.context.evaluated_depsgraph_get()

    def evaluated(key):
        ob = objects[key].evaluated_get(graph)
        _require(not ob.hide_render, f"接触实体未进入本镜渲染：{key}")
        return ob

    def owned(key, actor):
        ob = objects[key]
        aliases = {actor, objects[actor].get("shot_no"), actor.removesuffix(".B")} - {None}
        while ob:
            if ob == objects[actor] or ob.get("owner") in aliases or ob.get("blocking_id") in aliases:
                return True
            ob = ob.parent
        return False

    def bounds(key):
        ob = evaluated(key)
        _require(ob.type == "MESH" and ob.data.polygons, f"缺少有效实体网格 {key}")
        return [ob.matrix_world @ Vector(p) for p in ob.bound_box]

    def center(key):
        ob = evaluated(key)
        if ob.type == "EMPTY":
            return ob.matrix_world.translation
        return sum(bounds(key), Vector()) / 8

    def contact_points(key):
        ob = evaluated(key)
        _require(ob.type == "MESH" and len(ob.data.vertices), "足底需要能量测接触面积的网格。")
        pts = [ob.matrix_world @ v.co for v in ob.data.vertices]
        low = min(p.z for p in pts)
        base = [p for p in pts if (p.z - low) * scale < .012]
        # Curved shoe soles can have a single tangent point.
        return [sum(base, Vector())/len(base), *[max(base, key=lambda p: p.x*x + p.y*y)
                                                   for x,y in ((1,1),(-1,1),(1,-1),(-1,-1))]]

    def visible(point, allowed):
        cam = scene.camera.evaluated_get(graph)
        p = world_to_camera_view(scene, cam, point)
        if not (0 <= p.x <= 1 and 0 <= p.y <= 1 and cam.data.clip_start <= p.z <= cam.data.clip_end):
            return False
        start = cam.matrix_world.translation
        delta = point - start
        if not delta.length:
            return False
        found, _, _, _, hit, _ = scene.ray_cast(graph, start, delta.normalized(), distance=delta.length)
        return not found or hit.get("proxy_id") in allowed

    def ray_floor(point, ignore):
        # Start above a sole so a few centimetres of penetration cannot masquerade as support.
        origin = point + Vector((0, 0, .16/scale))
        down = Vector((0, 0, -1))
        for _ in range(48):
            ok, hit, _, _, obj, _ = scene.ray_cast(graph, origin, down)
            if not ok:
                return None, math.inf
            if obj.get("proxy_id") not in ignore and obj.name not in ignore:
                return obj.get("proxy_id", obj.name), (point.z-hit.z)*scale
            origin = hit + down*(.0002/scale)
        raise ValueError("射线未能离开角色或随身道具。")

    def support(key, source, ignore):
        points = bounds(key)
        center_bottom = sum(sorted(points, key=lambda p:p.z)[:4], Vector()) / 4
        hit, gap = ray_floor(center_bottom, ignore)
        return hit in source and abs(gap) <= .045

    def touches(spec, ignore):
        key, on = spec["contact"], spec["on"]
        if spec.get("mode","sole") == "sole":
            probes = [ray_floor(p,ignore) for p in contact_points(key)]
            return all(obj==on and abs(g)<=.045 for obj,g in probes)
        holder = evaluated(on)
        pt = center(key)
        hit, nearest, _, _ = holder.closest_point_on_mesh(holder.matrix_world.inverted() @ pt)
        return hit and (holder.matrix_world @ nearest - pt).length*scale <= .07

    def submerged(point, sources, actor_top):
        start = Vector((point.x, point.y, actor_top / scale))
        for key in sources:
            water = evaluated(key)
            inv = water.matrix_world.inverted()
            ok, location, _, _ = water.ray_cast(inv @ start, inv.to_3x3() @ Vector((0,0,-1)))
            if ok and (water.matrix_world @ location).z >= point.z-.04/scale:
                return True
        return False

    reports = []
    rendered = set()
    for e in manifest.get("events",[]):
        start, transfer, end = e["frames"]
        _require(end <= scene.frame_end-scene.frame_start, "关键帧超出该镜实际时长。")
        actor = e["actor"]
        handoff = e["kind"] == "handoff"
        other = e["receiver"] if handoff else actor
        contacts = e["hands"] if handoff else e["feet"]
        _require(all(owned(key, owner) for key, owner in zip(contacts, (actor,other))),
                 "脚底或手部接触点不属于指定演员。")
        if handoff:
            prop = e["prop"]
            _require(actor != other and len(set([actor,other,prop,*contacts])) == 5, "交接需有独立的物件、两人和各自手部。")
            _require(objects[prop].get("proxy_role") in (None, "prop") and objects[prop].type == "MESH",
                     "交接物必须是本镜实际道具网格。")
            _require(evaluated(prop).data.polygons, "交接物缺失可见几何。")
        else:
            source, target = set(_ids(e["from_surface"])), set(_ids(e["to_surface"]))
            _require((not source & target or e["kind"] == "level_change")
                     and all(k in objects and objects[k].type == "MESH" for k in source | target)
                     and not (source | target) & {actor,*contacts}, "起点与终点须属于可分辨的真实承托面。")
            if e.get("initial_below"):
                below = set(_ids(e["initial_below"]))
                _require(not below & target and below <= objects.keys(), "悬足面和落脚面必须可区分。")
            phases = e.get("support_phases")
            if phases is not None:
                _require(e["kind"] == "rise" and isinstance(phases,dict) and set(phases)=={"transfer","end"},
                         "替代承重点需同时登记离座过渡及结束时的支撑。")
                for rules in phases.values():
                    _require(isinstance(rules,list) and rules, "每阶段至少有一个实测承重点。")
                    for spec in rules:
                        _require(owned(spec["contact"],actor) and spec["contact"]!=actor and spec["on"] in objects
                                 and not owned(spec["on"],actor) and spec.get("mode","sole") in ("sole","grip"),
                                 "替代承重点需属于本演员并接触独立的承托物。")
        family = {k for k in objects if owned(k, actor) or owned(k, other)}
        feet_last = None
        head_start = None
        mid_top = None
        ground_start = None
        keyframes = []
        peak_move = 0.
        for f in range(start,end+1):
            scene.frame_set(scene.frame_start + f)
            boundary = f in (start, transfer, end)
            if boundary:
                mode = e["visibility"][e["frames"].index(f)]
                actor_visible = any(visible(p,family) for p in [center(actor), *bounds(actor)])
                if handoff:
                    actor_visible = actor_visible and any(visible(p,family) for p in [center(other), *bounds(other)])
                if mode != "offscreen":
                    _require(actor_visible, f"F{f} 关键动作所属人物被遮挡或在画外。")
            if handoff:
                origin = center(prop)
                points = [center(k) for k in contacts]
                gaps = [(origin-p).length*scale for p in points]
                # Hand contacts use the prop's nearest evaluated surface, independent of its size.
                piece = evaluated(prop)
                inv = piece.matrix_world.inverted()
                for n,p in enumerate(points):
                    ok, nearest, _, _ = piece.closest_point_on_mesh(inv @ p)
                    if ok:
                        gaps[n] = min(gaps[n], (piece.matrix_world @ nearest-p).length*scale)
                if f < transfer:
                    _require(gaps[0] <= .12, f"F{f} 递出者提前丢失道具接触。")
                if f > transfer:
                    _require(gaps[1] <= .12, f"F{f} 接收者没有接住道具。")
                if f == transfer:
                    _require(max(gaps) <= .12, f"F{f} 交接当帧两人没有共同接触道具。")
                if f in (start,end):
                    _require(gaps[1 if f==start else 0] > .12, f"F{f} 未观察到持有者切换。")
                if boundary:
                    contact_visible = visible(origin,{prop,*contacts})
                    record = {"frame":f,"hand_gap_m":gaps,"visible_contact":contact_visible}
            else:
                soles = [contact_points(k) for k in contacts]
                points = [group[0] for group in soles]
                measurements = [[ray_floor(p,family) for p in group] for group in soles]
                hits = [{name for name,_ in group} for group in measurements]
                gaps = [[gap for _,gap in group] for group in measurements]
                for group in measurements:
                    _require(all(g>=-.045 or (e["kind"]=="shore_exit" and k in source) for k,g in group),
                             f"F{f} 足底穿过实景表面。")
                planted = [hitset <= target and all(abs(g)<=.045 for g in group) for hitset,group in zip(hits,gaps)]
                on_source = [hitset <= source and all(abs(g)<=.045 for g in group) for hitset,group in zip(hits,gaps)]
                top = max(p.z for p in bounds(actor))*scale
                if f == start:
                    head_start = top
                    ground_start = min(p.z for p in points)*scale
                if e["kind"] == "rise":
                    if f == start or (f == transfer and phases is None):
                        _require(support(actor,source,family), f"F{f} 转身离座前缺少原座承重。")
                    if f == start and e.get("initial_below"):
                        _require(all(h <= below and min(g)>.045 for h,g in zip(hits,gaps)), "开场足底未悬于指定表面上方。")
                    if f <= transfer and phases is None:
                        _require(top <= head_start+.09, f"F{f} 新承托面未建立就已起身。")
                    if f >= transfer and phases is None:
                        required = all(planted) if e.get("_both_planted", e.get("plant_both", False)) else any(planted)
                        _require(required, f"F{f} 离座期间缺少目标面承重。")
                    if phases:
                        if f in (transfer,end):
                            required = phases["transfer" if f == transfer else "end"]
                            _require(all(touches(spec,family) for spec in required), f"F{f} 指定的承重点未接触实物。")
                        else:
                            _require(support(actor,source,family) or any(touches(spec,family)
                                     for spec in phases["transfer"]+phases["end"]), f"F{f} 离座或换手时失去全部已登记承重。")
                    if f == transfer:
                        mid_top = top
                    if f == end:
                        _require((phases is not None or top-mid_top >= .10) and not support(actor,source,family),
                                 "未观察到从坐姿起身离座。")
                else:
                    if f == start and e["kind"] == "shore_exit":
                        _require(all(submerged(p,source,top) for p in points), "上岸前双足位于指定水体之外。")
                    elif f == start:
                        _require(all(on_source), "开场双足没有起点承托。")
                    if f == transfer and source != target:
                        _require(not all(on_source) and not all(planted), "中间帧未显示离开旧面、进入新面的过渡。")
                    if f == end:
                        _require(all(planted), "双足尚未到达目标承托面。")
                        if e["kind"] == "level_change":
                            _require(abs(min(p.z for p in points)*scale-ground_start) >= .04, "没有实际高度变化。")
                if boundary:
                    # A shin or clothing may cover the middle of a shoe while its toe
                    # and near edge remain legible. Check the actual mesh silhouette.
                    contact_visible = [sum(visible(p, {k}) for p in [center(k), *bounds(k)]) >= 2 for k in contacts]
                    record = {"frame":f,"below":[sorted(str(n) for n in s) for s in hits],
                              "sole_gap_m":[[round(g,4) if math.isfinite(g) else None for g in group] for group in gaps],
                              "visible_contact":contact_visible,"actor_top_m":round(top,4)}
            current = [origin] if handoff else points
            if feet_last:
                step = max((a-b).length*scale for a,b in zip(current,feet_last))
                peak_move = max(peak_move, step)
                _require(step <= max(.16,12/rate), f"F{f} 接触点逐帧位置发生跳变。")
            feet_last = [p.copy() for p in current]
            if boundary:
                if e["visibility"][e["frames"].index(f)] == "contact":
                    _require(all(contact_visible) if isinstance(contact_visible,list) else contact_visible,
                             f"F{f} 标为可见的接触点实际处于画外或被遮挡。")
                if mode == "offscreen":
                    _require(not (any(contact_visible) if isinstance(contact_visible,list) else contact_visible),
                             f"F{f} 已声明画外的接触实际可见。")
                keyframes.append(record)
                if f not in rendered:
                    scene.render.image_settings.file_format = "PNG"
                    scene.render.filepath = str(folder / f"F{f}.png")
                    bpy.ops.render.render(write_still=True)
                    rendered.add(f)
        reports.append({"kind":e["kind"],"actor":actor,"frames":keyframes,"sampled_frames":end-start+1,
                        "scope":"实测登记接触点的轨迹、承托和关键帧取景；全身碰撞、真实人体力学及真人回片另行检查。",
                        "largest_contact_step_m":round(peak_move,4)})
    for pair in manifest.get("clearance_pairs",[]):
        reports.append(_clearance(scene,graph,objects,pair))
        for frame in pair["frames"]:
            if frame not in rendered:
                scene.frame_set(scene.frame_start+frame)
                scene.render.image_settings.file_format = "PNG"
                scene.render.filepath = str(folder / f"F{frame}.png")
                bpy.ops.render.render(write_still=True)
                rendered.add(frame)
    return reports


if __name__ == "__main__" and "--" in sys.argv:
    manifest_path = Path(sys.argv[sys.argv.index("--")+1])
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    measured = _native(data, manifest_path.parent)
    (manifest_path.parent/"observed.json").write_text(json.dumps(measured,ensure_ascii=False),encoding="utf-8")
