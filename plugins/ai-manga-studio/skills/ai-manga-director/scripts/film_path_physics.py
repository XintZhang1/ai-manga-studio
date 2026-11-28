"""Ground-speed and cross-cut continuity from the same actor samples used to draw a shot."""
import math
from pathlib import Path

import film_layout
from film_cut_review import check_registered
from film_motion import MotionLintError

PRECISION_M = 0.001
MODES = {"walk","run","hold","ride","other"}


def fail(rule, detail):
    raise MotionLintError(rule, detail)


def vector(a,b,dt):
    return [(y-x)/dt for x,y in zip(a[:3],b[:3])]


def metric(points,scale):
    return [[p[i]*scale for i in range(3)] for p in points]


def motion(points, fps):
    velocities=[vector(a,b,1/fps) for a,b in zip(points,points[1:])]
    speeds=[math.hypot(*v) for v in velocities]
    accels=[math.dist(a,b)*fps for a,b in zip(velocities,velocities[1:])]
    distance=sum(speeds)/fps
    return dict(distance_m=distance,elapsed_s=(len(points)-1)/fps,
                mean_mps=distance*fps/max(1,len(points)-1),peak_mps=max(speeds,default=0),
                peak_accel_mps2=max(accels,default=0),speed_mps=speeds,accel_mps2=accels)


def limits(person,code):
    profile=person.get("physics") or {}
    if profile.get("mode") not in MODES:
        fail("ROUTE.KINEMATICS",f"{code} 缺少本次动作的速度与加速度上限")
    values=[profile.get(k) for k in ("max_speed_mps","max_accel_mps2")]
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in values):
        fail("ROUTE.KINEMATICS",f"{code} 的物理限值无效")
    return profile


def enforce(record,profile,actor,start,fps):
    for name,limit,offset,unit in (("speed_mps","max_speed_mps",1,"m/s"),("accel_mps2","max_accel_mps2",2,"m/s²")):
        for i,value in enumerate(record[name]):
            if value>profile[limit]+1e-5:
                fail("ROUTE.KINEMATICS",f"{actor} F{start+i+offset} 达到 {value:.3f} {unit}，本段上限 {profile[limit]:g} {unit}")


def native_meters(scene, calibration):
    if scene.unit_settings.system != "NONE":
        return scene.unit_settings.scale_length
    if not calibration or not all(calibration.get(k) for k in ("from_object", "to_object", "distance_m")):
        raise ValueError("无度量单位的工程须提供两个实际物体和实测米数")
    a, b = (scene.objects[calibration[k]].matrix_world.translation for k in ("from_object", "to_object"))
    distance = calibration["distance_m"]
    if (a - b).length <= 0 or not math.isfinite(distance) or distance <= 0:
        raise ValueError("比例标定无效")
    return distance / (a - b).length


def render_collections(layer):
    if layer.exclude or layer.collection.hide_render:
        return set()
    result = {layer.collection}
    for child in layer.children:
        result.update(render_collections(child))
    return result


def body_span(obj, graph, meters, *, allow_hidden=False):
    evaluated = obj.evaluated_get(graph)
    if evaluated.hide_render and not allow_hidden:
        return 0.0
    box = evaluated.bound_box
    scale = evaluated.matrix_world.to_scale()
    return meters * max(abs(box[6][i] - box[0][i]) * scale[i] for i in range(3))


class NativeBody:
    """Witness a renderable part of the same actor in real units, even outside the camera."""

    def __init__(self, actor, root, graph, meters, collections, render_window=None):
        self.actor = actor
        self.meters = meters
        self.render_window = render_window
        self.meshes = sorted(
            (obj for obj in (root, *root.children_recursive)
             if obj.type == "MESH" and collections.intersection(obj.users_collection)),
            key=lambda obj: body_span(obj, graph, meters, allow_hidden=render_window is not None), reverse=True)
        self.reference = max((body_span(obj, graph, meters, allow_hidden=render_window is not None) for obj in self.meshes), default=0.0)
        self.minimum = math.inf
        self.samples = 0

    def sample(self, graph, frame):
        outside_render_window = self.render_window is not None and not self.render_window[0] <= frame <= self.render_window[1]
        for obj in self.meshes:
            if outside_render_window and not obj.evaluated_get(graph).hide_render:
                fail("ROUTE.POSITION", f"{self.actor} F{frame} 在约定入场段之外仍开启渲染")
            span = body_span(obj, graph, self.meters, allow_hidden=outside_render_window)
            if span > PRECISION_M and span >= self.reference / 4:
                self.samples += 1
                self.minimum = min(self.minimum, span)
                return
        fail("ROUTE.POSITION", f"{self.actor} F{frame} 缺少实际尺寸的人物形体，请检查群演缩放、模型和渲染可见性")

    def receipt(self):
        result = {"samples": self.samples, "reference_span_m": self.reference, "min_witness_m": self.minimum}
        if self.render_window is not None:
            result["render_window"] = self.render_window
        return result


def check_body_receipt(record, count, actor):
    reference = record.get("reference_span_m", 0)
    minimum = record.get("min_witness_m", 0)
    if not (record.get("samples") == count and all(isinstance(v, (int, float)) and math.isfinite(v)
            and v > PRECISION_M for v in (minimum, reference)) and minimum >= reference / 4):
        fail("ROUTE.POSITION", f"{actor} 缺少逐帧实际形体验证，请从对应的 Blender 母版重新导出")


def native_cutaways(scene, layout):
    """Follow the same native root during cutaways, including both sides of each edit."""
    import bpy

    rows = layout["shots"]
    order = [row["id"] for row in rows]
    result = []
    bpy.context.window.scene = scene
    collections = render_collections(bpy.context.view_layer.layer_collection)
    for span in layout.get("continuity_spans", []):
        actor, shots = span["actor"], span["shots"]
        if len(shots) < 3 or shots[0] not in order:
            fail("ROUTE.JOIN", f"{actor} 须登记出画镜、所有插镜和再入画镜")
        start = order.index(shots[0])
        covered = rows[start:start + len(shots)]
        if [row["id"] for row in covered] != shots:
            fail("ROUTE.JOIN", f"{actor} 的画外时段遗漏插镜或镜序有误")
        roots = [{**row["proxy_cast"], **row.get("background_cast", {})}.get(actor) for row in covered]
        if None in roots or len(set(roots)) != 1:
            fail("ROUTE.JOIN", f"{actor} 在 {shots[0]} 至 {shots[-1]} 的每镜均须登记同一 Blender 人物")
        first = max(covered[0]["frames"][0], covered[0]["frames"][1] - 1)
        last = min(covered[-1]["frames"][0] + 1, covered[-1]["frames"][1])
        scene.frame_set(first)
        meters = native_meters(scene, span.get("scale_reference") or layout.get("scale_reference"))
        profile = limits(span, actor)
        root = scene.objects[roots[0]]
        body = NativeBody(actor, root, bpy.context.evaluated_depsgraph_get(), meters, collections)
        carrier = scene.objects.get(profile.get("carrier", "")) if profile["mode"] == "ride" else None
        points, relative, vehicle = [], [], []
        for frame in range(first, last + 1):
            scene.frame_set(frame)
            graph = bpy.context.evaluated_depsgraph_get()
            body.sample(graph, frame)
            position = root.evaluated_get(graph).matrix_world.translation
            points.append(tuple(position))
            if carrier is not None:
                matrix = carrier.evaluated_get(graph).matrix_world
                relative.append(tuple(matrix.inverted() @ position))
                vehicle.append(tuple(matrix.translation))
        data = {"frames": [first,last], "fps": layout["fps"], "meters_per_unit": meters,
                "people": {actor: span}, "tracks": {actor: points},
                "carriers": {actor: {"relative": relative, "world": vehicle}} if carrier is not None else {}}
        stats = physics(data)[actor]
        result.append({"actor": actor, "shots": shots, "root": root.name, "frames": [first,last],
                       "samples": len(points), "body_presence": body.receipt(), "distance_m": stats["distance_m"],
                       "peak_mps": stats["peak_mps"], "peak_accel_mps2": stats["peak_accel_mps2"]})
    return result


def physics(data, *, require_bodies=False):
    fps,scale=data.get("fps"),data.get("meters_per_unit")
    if not all(isinstance(v,(float,int)) and math.isfinite(v) and v>0 for v in (fps,scale)):
        fail("ROUTE.KINEMATICS","需从本镜实际 Blender 场景读取帧率及米制比例")
    lo,hi=data["frames"];result={}
    for actor,samples in data["tracks"].items():
        if require_bodies:
            check_body_receipt(data.get("body_presence", {}).get(actor, {}), hi-lo+1, f"{data['shot']} / {actor}")
        if len(samples)!=hi-lo+1 or not all(len(p)>=3 and all(math.isfinite(v) for v in p[:3]) for p in samples):
            fail("ROUTE.POSITION",f"{actor} 的时间线上每帧须有唯一的有限世界坐标")
        person=data["people"][actor];policy=limits(person,actor)
        points=metric(samples,scale);world=motion(points,fps)
        if policy["mode"]=="ride":
            support=data.get("carriers",{}).get(actor)
            if not support or len(support["relative"])!=len(samples) or len(support["world"])!=len(samples):
                fail("ROUTE.KINEMATICS",f"{actor} 尚未绑定实际载体")
            relative=motion(metric(support["relative"],scale),fps)
            enforce(relative,policy,actor+" 相对载体",lo,fps)
            carrier=motion(metric(support["world"],scale),fps)
            caps=policy.get("carrier_limits") or {}
            for key in ("max_speed_mps","max_accel_mps2"):
                v=caps.get(key)
                if not isinstance(v,(float,int)) or not math.isfinite(v) or v<0:
                    fail("ROUTE.KINEMATICS",f"{actor} 的载体限值无效")
            enforce(carrier,caps,actor+" 的载体",lo,fps)
            world["relative_peak_mps"]=relative["peak_mps"]
        else:enforce(world,policy,actor,lo,fps)
        result[actor]=world
    return result


def endpoint(data,actor,which):
    tags=data.get("contacts",{}).get(which,{})
    if actor not in tags:return None
    tag=tags[actor]
    anchor=data.get("anchors",{}).get(tag["anchor"])
    if not anchor:fail("ROUTE.JOIN",f"{actor} 的 {tag['anchor']} 缺少原生地标")
    pos=data["tracks"][actor][0 if which=="in" else -1]
    scale=data["meters_per_unit"];dx=(pos[0]-anchor["origin"][0])*scale;dy=(pos[1]-anchor["origin"][1])*scale
    signed=dx*anchor["normal"][0]+dy*anchor["normal"][1]
    if math.hypot(dx,dy)>anchor["radius_m"] or (tag["side"]==1 and signed<=0) or (tag["side"]==-1 and signed>=0) or tag["side"] not in (-1,0,1):
        fail("ROUTE.JOIN",f"{actor} 超出 {tag['anchor']} 的指定侧与范围")
    return tag["anchor"],tag["side"]


def compare(left,right):
    if not left.get("space_id") or left.get("space_id")!=right.get("space_id"):
        fail("ROUTE.JOIN","相邻镜需在同一个登记的世界坐标系中")
    fps=left["fps"];u=left["meters_per_unit"];v=right["meters_per_unit"]
    if fps!=right["fps"]:
        fail("ROUTE.JOIN","先将两镜登记到同一剪辑帧率")
    a=left["timeline_start"];b=right["timeline_start"]
    n=left["frames"][1]-left["frames"][0]+1;m=right["frames"][1]-right["frames"][0]+1
    if b<a or b>a+n:
        fail("ROUTE.JOIN","两镜的剪辑时间不连续，须补足实际过渡")
    common=left["tracks"].keys()&right["tracks"].keys();results={}
    for actor in sorted(common):
        x=metric(left["tracks"][actor],u);y=metric(right["tracks"][actor],v)
        for time in range(b,min(a+n,b+m)):
            if math.dist(x[time-a],y[time-b])>PRECISION_M:
                fail("ROUTE.POSITION",f"{actor} 在剪辑 F{time} 同时占据两个世界位置")
        if b==a+n:
            gate1,gate2=endpoint(left,actor,"out"),endpoint(right,actor,"in")
            if gate1!=gate2:
                fail("ROUTE.JOIN",f"{actor} 剪点换了地标或穿到另一侧：{gate1} / {gate2}")
            if gate1:
                l=left["anchors"][gate1[0]];r=right["anchors"][gate1[0]]
                if math.dist(metric([l["origin"]],u)[0],metric([r["origin"]],v)[0])>PRECISION_M or math.dist(l["normal"],r["normal"])>.001:
                    fail("ROUTE.JOIN",f"{gate1[0]} 在两镜有不同的坐标或方位")
            ls=limits(left["people"][actor],actor);rs=limits(right["people"][actor],actor)
            if ls["mode"]=="ride":ls=ls["carrier_limits"]
            if rs["mode"]=="ride":rs=rs["carrier_limits"]
            cap={k:max(ls[k],rs[k]) for k in ("max_speed_mps","max_accel_mps2")}
            segment=motion(x[-2:]+y[:2],fps)
            try:enforce(segment,cap,actor+" 剪点",b-2,fps)
            except MotionLintError as exc:fail("ROUTE.JOIN",str(exc))
            results[actor]={"delta_m":math.dist(x[-1],y[0]),"mps":math.dist(x[-1],y[0])*fps,"landmark":gate1}
    return results


def verify_observed_frame(video, still, index):
    """Match the original evidence image to its stated frame in presentation order."""
    import av
    from PIL import Image, ImageChops, ImageStat

    with av.open(str(video)) as source:
        frames = enumerate(source.decode(video=0))
        frame = next((frame for i, frame in frames if i == index), None)
    if frame is None:
        fail("ROUTE.JOIN", f"相邻回片不存在所登记的第 {index} 帧")
    decoded = frame.to_image().convert("RGB")
    with Image.open(still) as source_image:
        visual = source_image.convert("RGB")
    if visual.size != decoded.size:
        fail("ROUTE.JOIN", "接镜原始截图的尺寸与回片不同")
    difference = ImageChops.difference(visual, decoded)
    # Allow minor decoder rounding and JPEG compression in otherwise identical stills.
    if max(ImageStat.Stat(difference).mean) > 2 or any(
            sum(channel.histogram()[13:]) > decoded.width * decoded.height * .01
            for channel in difference.split()):
        fail("ROUTE.JOIN", "接镜原始截图与登记的回片帧不同，需核对片源和帧号")


def registered_people(proof, project, root):
    """Cross-check the shot and its neighbor against the production's independent cast call."""
    config = project.get("route_delivery", {})
    registries = config.get("scene_cast_registries", [])
    if not registries:
        if config.get("require_scene_cast_registry"):
            fail("ROUTE.JOIN", "缺少本场已登记的完整人物和群演名单")
        return None
    matching = []
    for rel in registries:
        registry = film_layout.read(Path(root) / rel)
        matching.extend((event, registry) for event in registry["events"] if proof["shot"] in event["shots"])
    if not matching and not config.get("require_scene_cast_registry"):
        return None
    if len(matching) != 1:
        fail("ROUTE.JOIN", f"{proof['shot']} 必须对应唯一的连续场次全员表")
    event, registry = matching[0]
    needed = set(event["members"])
    if len(needed) != len(event["members"]) or not needed <= set(registry["registered_people"]):
        fail("ROUTE.JOIN", "场次人物登记重复或缺少片内编号")
    found = set(proof["tracks"])
    if found != needed:
        fail("ROUTE.JOIN", f"{proof['shot']} 全员走线与场次登记不同：缺 {sorted(needed-found)}，多 {sorted(found-needed)}")
    return needed


def verify_edit_boundary(edit_file, observed, base, edge, duration, fps):
    """Bind the adjacent still to the first or last frame actually used by the edit."""
    edit = film_layout.read(edit_file)
    first, stop, count = (edit.get(k) for k in ("start_frame_inclusive", "end_frame_exclusive", "source_frames"))
    if (any(type(n) is not int for n in (first, stop, count))
            or not 0 <= first < stop <= count or stop - first != duration or edit.get("frame_rate") != fps):
        fail("ROUTE.JOIN", "回片的源帧选择与本片剪辑时长或帧率不一致")
    frame = first if edge == "next" else stop - 1
    if not observed or type(observed.get("frame")) is not int or observed["frame"] != frame:
        fail("ROUTE.JOIN", f"实际剪点须使用回片源 F{frame}，请按剪入剪出登记提取原画面")
    video = (edit_file.parent / edit["source"]).resolve(strict=True)
    still = (Path(base) / observed["still"]).resolve(strict=True)
    if (film_layout.digest(video) != observed.get("video_sha256")
            or film_layout.digest(still) != observed.get("still_sha256")):
        fail("ROUTE.JOIN", "剪点证据与登记的实际回片或截图不同")
    verify_observed_frame(video, still, frame)


def verify_neighbors(data,plan,base):
    spec=plan.get("route_continuity")
    if not isinstance(spec,dict) or not data.get("space_id") or type(data.get("timeline_start")) is not int:
        fail("ROUTE.JOIN","须登记本镜的剪辑时段、世界坐标系和相邻镜")
    for edge in ("in","out"):
        for actor in data.get("contacts",{}).get(edge,{}):endpoint(data,actor,edge)
    from director_contract import project_context
    project,root=project_context(base)
    registered = registered_people(data, project, root)
    source=spec.get("sequence_plan") or (str(root/project["shooting_plan"]) if root and project.get("shooting_plan") else None)
    if not source:
        fail("ROUTE.JOIN","须从登记的全片顺序确认前后镜及片头片尾")
    sequence_file=(Path(base)/source).resolve()
    sequence=film_layout.read(sequence_file)
    bounds={}
    cursor=0
    for row in sequence["shots"]:
        if "edit_frames" in row:
            first,last=row["edit_frames"]
        elif "frames" in row:
            first,last=(f-sequence.get("frame_start",1) for f in row["frames"])
        else:
            first=cursor
            last=first+round(row["seconds"]*data["fps"])-1
        if type(first) is not int or type(last) is not int or first<0 or last<first:
            fail("ROUTE.JOIN", "拍摄本缺少有效的剪辑帧区间")
        bounds[row["id"]]=(first,last)
        cursor=last+1
    order=[row["id"] for row in sequence["shots"]]
    if data["shot"] not in order or len(order)!=len(set(order)):
        fail("ROUTE.JOIN","本镜须在全片顺序中唯一可辨")
    index=order.index(data["shot"])
    def edit_span(s):
        first=s["timeline_start"]
        return first, first+s["frames"][1]-s["frames"][0]
    if data["fps"]!=sequence.get("fps",data["fps"]) or edit_span(data)!=bounds[data["shot"]]:
        fail("ROUTE.JOIN","本镜的时长或全局起止帧与登记的剪辑时间轴不符")
    for edge in ("previous","next"):
        rel=spec.get(edge)
        other=index+(-1 if edge=="previous" else 1)
        if not 0<=other<len(order) and rel:
            fail("ROUTE.JOIN","登记的片头或片尾之外出现了相邻镜")
        if order and 0<=other<len(order) and (not rel or rel.get("shot")!=order[other]):
            fail("ROUTE.JOIN","须核对拍摄本中的相邻镜 "+order[other])
        if not rel:
            if spec.get(edge+"_boundary") not in (("film_start",) if edge=="previous" else ("film_end",)):
                fail("ROUTE.JOIN","缺少"+edge+"的走线或真实片头片尾登记")
            continue
        directory=Path(base);file=(directory/rel["map"]).resolve(strict=True)
        adjacent=film_layout.read(file.with_suffix(".route-map.json"))
        if adjacent["sha256"]!=film_layout.digest(file) or adjacent["shot"]!=rel["shot"]:
            fail("ROUTE.JOIN","相邻镜俯视图失效或镜号错误")
        start,end=edit_span(adjacent)
        lo,hi=bounds[rel["shot"]]
        edit = sequence["shots"][other].get("source_edit")
        if edit:
            verify_edit_boundary((sequence_file.parent / edit).resolve(strict=True), rel.get("edit_boundary"),
                                 directory, edge, hi - lo + 1, data["fps"])
        if not lo<=start<=end<=hi or (edge=="previous" and end!=hi) or (edge=="next" and start!=lo):
            fail("ROUTE.JOIN","来镜或去镜的走线缺少剪辑表上的真实交接帧")
        if adjacent.get("layout_path"):
            source_path=Path(adjacent["layout_path"])
            if film_layout.digest(source_path)!=adjacent["layout_sha256"] or film_layout.validate(source_path)["blend_sha256"]!=adjacent["blend_sha256"]:
                fail("ROUTE.JOIN","相邻镜的 Blender 工程或走线图需要重新导出")
        physics(adjacent, require_bodies=True)
        adjacent_registered = registered_people(adjacent, project, root)
        expected=set(rel.get("carry",[]))
        if registered is not None and adjacent_registered is not None and expected != registered & adjacent_registered:
            fail("ROUTE.JOIN", "相邻镜的完整到场名单中有人未列入连续跟踪，须包括画外群演")
        if not expected<=data["tracks"].keys()&adjacent["tracks"].keys():fail("ROUTE.JOIN","接镜缺少需要连续跟踪的演员")
        left,right=(adjacent,data) if edge=="previous" else (data,adjacent)
        check_registered(project,root,left,right)
        compare(left,right)
        for item in rel.get("observations",[]):
            video=(directory/item["video"]).resolve(strict=True)
            still=(directory/item["still"]).resolve(strict=True)
            if film_layout.digest(video)!=item["video_sha256"] or film_layout.digest(still)!=item["still_sha256"] or type(item["frame"]) is not int or item["frame"]<0:
                fail("ROUTE.JOIN","已拍接点原件或可见帧变更")
            verify_observed_frame(video, still, item["frame"])
            side="in" if edge=="next" else "out"
            expected=endpoint(adjacent,item["actor"],side)
            if expected!=(item["anchor"],item["side"]) or not item.get("visible_landmarks"):
                fail("ROUTE.JOIN","实际画面标定的门或方向与走线不一致")
        if rel.get("has_returned") and not rel.get("observations"):
            fail("ROUTE.JOIN","已有回片的相邻镜需要可辨认人物、门和地标的原片凭据")
    return True
