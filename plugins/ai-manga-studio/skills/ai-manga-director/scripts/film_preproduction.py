"""Read actual film-scale rehearsal, cast-reference and support-contact evidence before a take."""
from fractions import Fraction
from pathlib import Path
import json
import shutil
import subprocess

import film_layout
from director_contract import project_context


def video_shape(movie):
    try:
        import av
    except ImportError:
        exe = shutil.which("ffprobe")
        if not exe:
            raise ValueError("需要 PyAV 或 ffprobe 读取全片预演的帧数")
        call = subprocess.run([exe, "-v","error","-select_streams","v:0","-show_entries",
                               "stream=width,height,avg_frame_rate,nb_frames","-of","json",str(movie)],
                              capture_output=True, check=True, text=True)
        st = json.loads(call.stdout)["streams"][0]
        return int(st["width"]),int(st["height"]),Fraction(st["avg_frame_rate"]),int(st["nb_frames"])
    with av.open(str(movie)) as reader:
        stream = reader.streams.video[0]
        count = stream.frames or sum(1 for _ in reader.decode(stream))
        return stream.width,stream.height,stream.average_rate,count


def whole_movie(master):
    if not master:
        raise ValueError("缺覆盖全片的 Blender 母版")
    layout = film_layout.validate(master)
    record = master.with_suffix(".previs.json")
    if not record.is_file():
        raise ValueError("缺同版全片可播放预演，单镜样段不能覆盖全片")
    proof = film_layout.read(record)
    movie = record.parent / proof["file"]
    if (proof.get("format") != "film-previs-v1" or proof.get("layout_sha256") != film_layout.digest(master)
            or proof.get("blend_sha256") != layout["blend_sha256"] or proof.get("sha256") != film_layout.digest(movie)):
        raise ValueError("全片预演、布景或机位已换版，需重新核对实际成片")
    cuts = [[r["id"],*r["frames"],r["camera"]] for r in layout["shots"]]
    w,h,rate,frames = video_shape(movie)
    if (proof.get("cuts") != cuts or (w,h) not in {(1280,720),(720,1280)} or rate != layout["fps"]
            or frames != layout["frame_end"]-layout["frame_start"]+1):
        raise ValueError("全片预演的实际尺寸、时长或逐镜摄影机与 Blender 母版不一致")
    return True


def image_asset(base, item, label):
    from PIL import Image
    if not isinstance(item,dict) or not item.get("path"):
        raise ValueError("缺人物卡图像："+label)
    p=(base/item["path"]).resolve(strict=True)
    if item.get("sha256") != film_layout.digest(p):
        raise ValueError("人物卡图像版本不符："+label)
    with Image.open(p) as image:
        image.verify()
    return item["sha256"]


def matches_source(reference, sources, base, live_images):
    """A copied hash is not evidence for a different file or a different live node."""
    face = sources[0]["sha256"]
    path = reference.get("path")
    if path and film_layout.digest((base / path).resolve(strict=True)) != face:
        return False
    if reference.get("sha256") not in (None, face):
        return False
    node = reference.get("node") or reference.get("node_id") or reference.get("nodeId")
    if node:
        originals = [s for s in sources if s.get("nodeId") == node]
        if not originals:
            return False
        if live_images is not None:
            items = [i for i in live_images if i.get("nodeId") == node]
            return any(i.get("resourceId") in (None, s.get("resourceId"))
                       for i in items for s in originals)
        return True
    return bool(path) and live_images is None


def cast_cards(project, root, plan, snapshot=None):
    cast=plan.get("identity_map") or {}
    refs={r["id"]:r for r in plan.get("references",[]) if r.get("id")}
    staged = {code for seg in plan.get("segments", [])
              for edge in ("entry_state", "exit_state") for code in seg.get(edge, {}).get("characters", {})}
    named = {code for code in staged if code in project.get("identity_sources", {})}
    contract = plan.get("director_contract", {})
    route_names = {row["id"]: row["actor"] for row in contract.get("actor_routes", [])}
    for entry in contract.get("blocking_objects", []):
        if entry.get("kind") == "cast":
            code = entry.get("cast") or entry["id"]
            named.add(code if code in cast else route_names.get(entry["id"], code))
    if not named <= cast.keys():
        raise ValueError("出镜角色没有身份映射：" + "、".join(sorted(named-cast.keys())))
    live_images = None
    if snapshot is not None:
        live_images = snapshot.get("node", snapshot).get("data", {}).get("params", {}).get("imageList") or []
    for actor, ref_ids in cast.items():
        card_key=plan.get("cast_card_keys",{}).get(actor,actor)
        link=project.get("character_cards",{}).get(card_key)
        if not root or not link:
            raise ValueError(actor+" 缺原图、全身、九宫格表情和转面细节卡")
        path=(root/link).resolve(strict=True)
        card=film_layout.read(path)
        face=image_asset(path.parent,card.get("portrait"),actor+" 原始头像")
        sources=[s for s in project.get("identity_sources",{}).get(card_key,[]) if s.get("sha256")==face]
        if card.get("performer")!=actor or not sources or not any(
                film_layout.digest((root/s["path"]).resolve())==face for s in sources):
            raise ValueError(actor+" 的人物卡未绑定本片原始身份图")
        attached=[refs[r] for r in ref_ids if r in refs]
        if not any(matches_source(r, sources, plan["_base"], live_images) for r in attached):
            raise ValueError(actor+" 的镜头身份输入没有连接原始头像")
        hashes=[]
        for kind in ("full_body","expression_grid","turn_details"):
            entry=card.get(kind)
            hashes.append(image_asset(path.parent,entry,actor+" "+kind))
            if entry.get("reference_sha256")!=face or entry.get("status") not in {"reviewed","accepted_by_user"}:
                raise ValueError(actor+" 的 "+kind+" 尚未对照本版原脸审看")
        if len(set(hashes))!=3 or face in hashes[1:]:
            raise ValueError(actor+" 的表情、转面或全身栏复用了同一图像")
    return True


def support(master, project, plan):
    shot=plan.get("layout_shot") or plan.get("shot_id")
    requirements=project.get("required_support_contacts",{}).get(shot,[])
    declared=plan.get("director_contract",{}).get("support_contacts",[])
    if not master:
        if requirements or declared: raise ValueError("带有落座等承托动作的镜头缺 Blender 母版")
        return True
    layout=film_layout.read(master)
    row=next((s for s in layout["shots"] if s["id"]==shot),{})
    events=row.get("support_contacts",[])
    expected={(q["actor"],q["seat"],q["desk"]) for q in requirements+declared}
    actual={(q["actor"],q["seat"],q["desk"]) for q in events}
    if not expected<=actual:
        raise ValueError("导演指定的演员、自有座位与桌子未出现在实际母版")
    if not events: return True
    native=film_layout.read(film_layout.receipt(master))
    verified=native.get("support_contacts",{}).get(shot,[])
    if native.get("blend_sha256")!=layout["blend_sha256"] or verified!=events:
        raise ValueError("实际人体与本桌座面的承托、保持帧段未经 Blender 回读")
    return True


def actual_seat_hold(scene, body, seat, first, last, shot, actor):
    from mathutils import Vector
    bounds = seat.bound_box
    for frame in range(first, last+1):
        scene.frame_set(frame)
        center = seat.matrix_world.inverted() @ body.matrix_world.translation
        gap = (min((body.matrix_world @ Vector(p)).z for p in body.bound_box)
               -max((seat.matrix_world @ Vector(p)).z for p in bounds))
        if (any(not min(p[i] for p in bounds) <= center[i] <= max(p[i] for p in bounds) for i in (0,1))
                or not -.03 <= gap <= .035):
            raise ValueError(f"{shot} F{frame} {actor} 没有坐在指定座面上，高度差 {gap:.3f}m")


def native_support(scene,row):
    for q in row.get("support_contacts",[]):
        cast = {**row["proxy_cast"], **row.get("background_cast", {})}
        actor=scene.objects[cast[q["actor"]]]
        body,seat,desk=[scene.objects[q[k]] for k in ("body","seat","desk")]
        if (body not in actor.children_recursive and body!=actor) or seat.type!="MESH" or body.type!="MESH":
            raise ValueError(row["id"]+" 承托物件不属于实际演员或没有座面")
        owner=q["seat_owner_key"]
        if seat.get(owner)!=q["actor"] or desk.get(owner)!=q["actor"]:
            raise ValueError(row["id"]+" 这不是指定人物的桌椅")
        a,b=q["frames"]
        if not row["frames"][0]<=a<=b<=row["frames"][1]:
            raise ValueError(row["id"]+" 承托时间不在本镜")
        actual_seat_hold(scene, body, seat, a, b, row["id"], q["actor"])


def seating_rows(layout, rule):
    ids = [r["id"] for r in layout["shots"]]
    first, last = ids.index(rule["from"]), ids.index(rule["through"])
    if first > last:
        raise ValueError("座次的起止镜头颠倒")
    return [r for r in layout["shots"][first:last+1] if rule["set"] in r["sets"]]


def native_seating(scene, layout, master):
    project, root = project_context(master.parent)
    if not project.get("seating_continuity"):
        return {}
    file = (root / project["seating_continuity"]).resolve(strict=True)
    verified = {}
    for rule in film_layout.read(file)["rules"]:
        rows = seating_rows(layout, rule)
        if not rows or rule["id"] in verified:
            raise ValueError("座次须有唯一名称和非空的适用镜段")
        scene.frame_set(rows[0]["frames"][0])
        front, back = rule["front"], rule["back"]
        def location(key):
            return scene.objects[key].matrix_world.translation.to_2d()
        def direction(person):
            return (location(person["desk"]) - location(person["seat"])).normalized()
        axis = direction(back)
        delta = location(front["seat"]) - location(back["seat"])
        advance, cross = delta.dot(axis), abs(axis.x*delta.y-axis.y*delta.x)
        facing = (location(rule["teaching_board"]) - location(back["seat"])).normalized()
        if (cross > .075 or abs(advance-rule["row_spacing_m"]) > .10 or
                facing.dot(axis) < .65 or direction(front).dot(axis) < .98):
            raise ValueError(rule["id"] + " 的前后桌未沿同一列面向讲台，或相邻排距不对")
        checked = {}
        by_shot = {r["id"]:r for r in rows}
        for shot, holds in rule.get("occupied", {}).items():
            row = by_shot[shot]
            for person in (front, back):
                actor = person["actor"]
                if actor not in holds:
                    continue
                body, seat = scene.objects[person["body"]],scene.objects[person["seat"]]
                root_obj = scene.objects[row["proxy_cast"][actor]]
                if body not in root_obj.children_recursive:
                    raise ValueError(shot + " 占座检查使用了另一名演员的骨盆")
                first, last = holds[actor]
                if not row["frames"][0] <= first <= last <= row["frames"][1]:
                    raise ValueError(shot + " 座次的承托帧段超出本镜")
                actual_seat_hold(scene, body, seat, first, last, shot, actor)
                checked.setdefault(shot,{})[actor] = [first,last]
        verified[rule["id"]] = {"shots":[r["id"] for r in rows], "forward_m":round(advance, 4),
                                "lateral_m":round(cross, 4), "occupied":checked}
    return {"file_sha256":film_layout.digest(file), "rules":verified}


def seating(master, project, root, plan):
    expected = plan.get("director_contract", {}).get("seating_rule")
    link = project.get("seating_continuity")
    if not link and not expected:
        return True
    if not (master and root and link):
        raise ValueError("本镜指定座次缺少同版场景和座次表")
    file = (root/link).resolve(strict=True)
    layout = film_layout.read(master)
    proof = film_layout.read(film_layout.receipt(master))
    entry = proof.get("seating", {})
    if proof.get("blend_sha256") != layout["blend_sha256"] or entry.get("file_sha256") != film_layout.digest(file):
        raise ValueError("座次表与 Blender 母版需要重新实测")
    shot = plan.get("layout_shot") or plan.get("shot_id")
    active = {r["id"] for r in film_layout.read(file)["rules"] if shot in {s["id"] for s in seating_rows(layout, r)}}
    checked = {k for k,v in entry.get("rules", {}).items() if shot in v["shots"]}
    if active != checked or (expected and expected not in checked):
        raise ValueError("本镜前后座关系与场次、演员或已核实的调座时间不同")
    return True


def facts(master,plan,base,snapshot=None):
    project,root=project_context(base)
    if isinstance(master,str): master=(Path(base)/master).resolve()
    if master is None and root and project.get("film_layout"): master=(root/project["film_layout"]).resolve()
    p={**plan,"_base":Path(base)}
    checks={}
    for code,fn,args in (("FILM.FULL_PREVIS",whole_movie,(master,)),
                         ("CAST.FILM_CARDS",cast_cards,(project,root,p,snapshot)),
                         ("SET.SEAT_CONTACT",support,(master,project,p)),
                         ("SET.SEAT_ORDER",seating,(master,project,root,p))):
        if code=='FILM.FULL_PREVIS' and 'series_review' in project:
            continue
        try: checks[code]=fn(*args)
        except (ValueError,OSError,KeyError,TypeError,IndexError,subprocess.CalledProcessError) as e:
            checks[code]=str(e)
    return checks


def require(master,plan,base,snapshot=None):
    checks=facts(master,plan,base,snapshot)
    failed=[k+" "+str(v) for k,v in checks.items() if v is not True]
    if failed:
        error = ValueError("\n".join(failed))
        error.preproduction_facts = checks
        error.rule = next(k for k,v in checks.items() if v is not True)
        raise error
    return checks
