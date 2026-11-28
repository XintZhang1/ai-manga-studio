"""Draw a true orthographic floor plan from evaluated Blender actor tracks."""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

W, H = 1280, 835
COLORS = ("#164f9d", "#a34818", "#753a83", "#167464", "#784e27", "#b0244a", "#4a5f28", "#24798d", "#8e6220", "#4e568d")
DUTY = "俯视走线图只示意人物编号、走位方向、地标和交接位置。摄影机按本镜导演稿取景，真人自行处理步幅、重心和表演，成片去掉编号与线条。"


def native(layout_file, shot_id, guide_file, directory):
    import bpy
    from mathutils import Matrix, Vector

    def read(file):
        def unique(pairs):
            result={}
            for key,value in pairs:
                if key in result:raise ValueError("配置中同一编号或字段重复："+key)
                result[key]=value
            return result
        return json.loads(Path(file).read_bytes(),object_pairs_hook=unique)

    layout, guide = read(layout_file), read(guide_file)
    shot = next(row for row in layout["shots"] if row["id"] == shot_id)
    if guide["shot"] != shot_id:
        raise ValueError("俯视图配置与镜号不符")
    scene = bpy.data.scenes[layout["scene"]]
    bpy.context.window.scene = scene
    cast = {**shot["proxy_cast"], **shot.get("background_cast", {})}
    from film_path_physics import NativeBody, native_meters, render_collections
    start, stop = shot["frames"]
    scene.frame_set(start)
    meters = native_meters(scene, guide.get("scale_reference") or layout.get("scale_reference"))
    people = guide["people"]
    if not people and not guide.get("empty_set"):
        raise ValueError("请列出入画人物，空景应明确注明")
    root_names = [cast[p["cast"]] for p in people.values()]
    if set(root_names)!=set(cast.values()):
        raise ValueError("俯视走线缺少本镜登记的演员或群演，包括暂时处于画外的人物")
    if len(set(root_names)) != len(root_names):
        raise ValueError("每个演员只能对应一个编号")
    roots = {k: scene.objects[name] for k, name in zip(people, root_names)}
    collections = render_collections(bpy.context.view_layer.layer_collection)
    graph = bpy.context.evaluated_depsgraph_get()
    bodies = {}
    for code, root in roots.items():
        window = people[code].get("render_window")
        if window is not None and (not isinstance(window, list) or len(window) != 2
                or any(type(x) is not int for x in window) or not start <= window[0] <= window[1] <= stop):
            raise ValueError(f"{code} 渲染入场区间须为镜头内的两个 Blender 帧号")
        bodies[code] = NativeBody(code, root, graph, meters, collections, window)
    tracks = {k: [] for k in roots}
    cameras = []
    carrier_data = {k:{"relative":[],"world":[]} for k,p in people.items() if (p.get("physics") or {}).get("carrier")}
    anchors = {}
    for key,ref in guide.get("anchors",{}).items():
        obj=scene.objects[ref["object"]];normal=Vector((*ref["normal"],0)).normalized()
        if normal.length<.99 or ref["radius_m"]<=0:raise ValueError("地标需要有效法线和范围")
        anchors[key]={"object":obj.name,"origin":list(obj.matrix_world.translation),"normal":list(normal)[:2],"radius_m":ref["radius_m"]}
    for frame in range(start, stop + 1):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        camera = scene.objects[shot["camera"]].evaluated_get(graph).matrix_world
        cameras.append([round(v, 4) for v in camera.translation])
        for code, obj in roots.items():
            bodies[code].sample(graph, frame)
            matrix = obj.evaluated_get(graph).matrix_world
            if code in carrier_data:
                carrier=scene.objects[people[code]["physics"]["carrier"]].evaluated_get(graph).matrix_world
                carrier_data[code]["relative"].append([round(float(v),6) for v in carrier.inverted() @ matrix.translation]);carrier_data[code]["world"].append([round(float(v),6) for v in carrier.translation])
            heading = matrix.to_quaternion() @ Vector((*people[code].get("forward_axis", (0, 1)), 0)).normalized()
            tracks[code].append([round(v, 6) for v in (*matrix.translation, heading.x, heading.y)])
    scene.frame_set(start)
    right = Vector((*guide.get("right_axis", [1, 0]), 0)).normalized()
    if right.length < .99:
        raise ValueError("需要有效的平面朝向")
    up = Vector((-right.y, right.x, 0))
    bounds = list(guide.get("bounds", []))
    if not bounds:
        points = [p for values in tracks.values() for p in values] + [v["at"] for v in guide["landmarks"]]
        uv = [(Vector((p[0], p[1], 0)).dot(right), Vector((p[0], p[1], 0)).dot(up)) for p in points]
        bounds = [min(u for u,v in uv)-2, min(v for u,v in uv)-2, max(u for u,v in uv)+2, max(v for u,v in uv)+2]
    left, bottom, end, top = bounds
    if left >= end or bottom >= top:
        raise ValueError("俯视范围为空")
    width = max(end-left, (top-bottom)*W/H)
    cx, cy = (end+left)/2, (top+bottom)/2
    bounds = [cx-width/2, cy-width*H/W/2, cx+width/2, cy+width*H/W/2]
    for code, samples in tracks.items():
        for x,y,*_ in samples:
            pos = Vector((x,y,0))
            if not (bounds[0] < pos.dot(right) < bounds[2] and bounds[1] < pos.dot(up) < bounds[3]):
                raise ValueError(f"{code} 的轨迹超出俯视范围，请放宽取景")
    from fnmatch import fnmatchcase
    from film_plate import exclude_surfaces
    excluded = {obj for obj in scene.objects if any(fnmatchcase(obj.name, pattern)
                for pattern in guide.get("cutaway", []))}
    for name in set(cast.values()):
        root = scene.objects[name]
        excluded.update((root, *root.children_recursive))
    exclude_surfaces(excluded)
    for marker in scene.timeline_markers:
        if marker.camera:
            marker.camera = None
    data = bpy.data.cameras.new("route overhead")
    data.type, data.ortho_scale, data.clip_end = "ORTHO", width, 3000
    camera = bpy.data.objects.new("route overhead", data)
    scene.collection.objects.link(camera)
    camera.matrix_world = Matrix((right, up, Vector((0,0,1)))).transposed().to_4x4()
    camera.location = right*cx + up*cy + Vector((0,0,float(guide.get("height", 250))))
    scene.camera = camera
    render = scene.render
    render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light, scene.display.shading.color_type = "STUDIO","MATERIAL"
    scene.display.render_aa = "FXAA"
    render.resolution_x, render.resolution_y, render.resolution_percentage = W,H,100
    render.pixel_aspect_x = render.pixel_aspect_y = 1
    render.use_compositing = render.use_sequencer = render.use_stamp = False
    if hasattr(render.image_settings, "media_type"):
        render.image_settings.media_type = "IMAGE"
    render.image_settings.file_format = "PNG"
    render.filepath = str(directory/"set.png")
    bpy.ops.render.render(write_still=True, scene=scene.name)
    return dict(shot=shot_id, frames=[start,stop], fps=layout["fps"], camera=shot["camera"],
                projection="orthographic_xy", right=list(right)[:2], bounds=bounds,
                tracks=tracks, camera_xyz=cameras, blend_sha256=layout["blend_sha256"],
                body_presence={code: body.receipt() for code, body in bodies.items()},
                meters_per_unit=meters,timeline_start=guide.get("timeline_start",start),
                space_id=guide.get("space_id"),anchors=anchors,contacts=guide.get("contacts",{}),carriers=carrier_data)


def draw(scene_image, data, guide, output, font_path=None):
    from PIL import Image, ImageDraw, ImageFont, ImageEnhance
    font_file = font_path or next((p for p in ("C:/Windows/Fonts/msyh.ttc","/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc","DejaVuSans.ttf") if Path(p).is_file()),"DejaVuSans.ttf")
    fonts = {size:ImageFont.truetype(str(font_file),size) for size in (16,19,21,24,28,36,46)}
    columns=max(1,math.ceil(len(guide["people"])/7))
    per_column=max(1,math.ceil(len(guide["people"])/columns))
    canvas = Image.new("RGB",(1760+410*(columns-1),1020),"#f6f5ef")
    top,left = 112,32
    plate = Image.open(scene_image).convert("RGB")
    plate = ImageEnhance.Color(plate).enhance(.55)
    plate = Image.blend(plate,Image.new("RGB",plate.size,"#f3f3e8"),.31)
    canvas.paste(plate,(left,top))
    d=ImageDraw.Draw(canvas); ink="#1b2c35"; dark="#354854"; white="#fffdf7"
    def write(x,y,text,size=21,color=ink):
        d.text((x,y),text,font=fonts[size],fill=color,anchor="lt")
    def pill(x,y,text,color,size=19):
        w=d.textlength(text,font=fonts[size])
        d.rounded_rectangle((x-5,y-4,x+w+6,y+size+5),5,fill=white,outline=color,width=1)
        write(x,y,text,size,color)
    rx,ry=data["right"];l,b,r,t=data["bounds"]
    def at(point):
        x,y=point[:2]
        return (left+(x*rx+y*ry-l)/(r-l)*W,top+(t-(-x*ry+y*rx))/(t-b)*H)
    def arrow(a,z,color):
        dx,dy=z[0]-a[0],z[1]-a[1];dist=math.hypot(dx,dy)
        if dist<1:return
        ux,uy=dx/dist,dy/dist
        tri=[z,(z[0]-14*ux+6*uy,z[1]-14*uy-6*ux),(z[0]-14*ux-6*uy,z[1]-14*uy+6*ux)]
        d.polygon(tri,fill=color,outline=white)
    write(32,24,guide.get("title",data["shot"])+"  ·  人物俯视走线",46)
    n=data["frames"][1]-data["frames"][0]+1;fps=data["fps"]
    write(34,81,f'{data["shot"]}     {n/fps:g} 秒   /   {fps:g} 帧每秒',19,dark)
    for feature in guide["landmarks"]:
        x,y=at(feature["at"]);dx,dy=feature.get("label_offset",[0,0])
        if not (left<=x+dx<left+W-35 and top<=y+dy<top+H-20):
            raise ValueError("地标标签超出图面："+feature["name"])
        pill(x+dx,y+dy,feature["name"],"#50605c",16)
    people=guide["people"]; marks=[]
    for i,(key,person) in enumerate(people.items()):
        color=person.get("color",COLORS[i%len(COLORS)]);pts=[at(v) for v in data["tracks"][key]]
        d.line(pts,fill=white,width=10,joint="curve");d.line(pts,fill=color,width=5,joint="curve")
        acc=0
        for j,(a,z) in enumerate(zip(pts,pts[1:]),1):
            acc+=math.dist(a,z)
            if acc>128:
                arrow(pts[max(0,j-7)],z,color);acc=0
        x,y=pts[0];d.ellipse((x-7,y-7,x+7,y+7),fill=white,outline=color,width=4)
        x,y=pts[-1];d.rectangle((x-6,y-6,x+6,y+6),fill=color,outline=white,width=2)
        dx,dy=person.get("label_offset",[7,-28])
        stationary=max(math.dist(pts[0],v) for v in pts)<4
        p=pts[person.get("label_frame",0)];marks.append((p[0]+dx,p[1]+dy,key+(" · 原地" if stationary else ""),color))
        pins=person.get("marks",[])
        if not pins and i==0 and not stationary:
            pins=[{"frame":v} for v in sorted({0,(n-1)//2,n-1})]
        for pin in pins:
            f=pin["frame"];a=pts[f];dx,dy=pin.get("offset",[10,7]);d.ellipse((a[0]-4,a[1]-4,a[0]+4,a[1]+4),fill=white,outline=color,width=2)
            if pin.get("show_facing"):
                s=data["tracks"][key][f];z=at((s[0]+.85*s[3],s[1]+.85*s[4]));d.line((a,z),fill=color,width=3);arrow(a,z,color)
            marks.append((a[0]+dx,a[1]+dy,pin.get("label",f"{f/fps:g}s"),color))
    for x,y,s,c in marks:pill(x,y,s,c)
    detail=guide.get("detail")
    if detail:
        width,height=detail.get("size",[520,328]);x0,y0=detail["origin"];extent=detail["width_m"]/data["meters_per_unit"]
        cx,cy=at(detail["center"]);ratio=width/(extent*W/(r-l))
        source_width=width/ratio;source_height=height/ratio
        box=(cx-left-source_width/2,cy-top-source_height/2,cx-left+source_width/2,cy-top+source_height/2)
        inset=plate.transform((width,height),Image.Transform.EXTENT,box,Image.Resampling.BICUBIC)
        canvas.paste(inset,(x0,y0));d.rectangle((x0,y0,x0+width,y0+height),outline=ink,width=3)
        def zoom(point):
            x,y=at(point);return (x0+width/2+(x-cx)*ratio,y0+height/2+(y-cy)*ratio)
        def in_box(pt):return x0+4<pt[0]<x0+width-4 and y0+4<pt[1]<y0+height-4
        for j,line in enumerate(detail["segments"]):
            code=line["actor"];samples=data["tracks"][code];lo,hi=line["range"]
            if not 0<=lo<hi<len(samples):raise ValueError("门口放大图的帧段超出本镜")
            points=[zoom(v) for v in samples[lo:hi+1]];col=line["color"]
            if not all(in_box(v) for v in points):raise ValueError("人物路线超出放大图范围")
            d.line(points,fill=white,width=9);d.line(points,fill=col,width=5)
            accumulated=0
            for i,(a,z) in enumerate(zip(points,points[1:]),1):
                accumulated+=math.dist(a,z)
                if accumulated>=34:arrow(points[max(0,i-6)],z,col);accumulated=0
            a=points[-1];d.ellipse((a[0]-4,a[1]-4,a[0]+4,a[1]+4),fill=white,outline=col,width=2)
            px,py=line["label_at"];pill(x0+px,y0+py,line["label"],col,16)
        for key in detail.get("anchors",[]):
            a=zoom(data["anchors"][key]["origin"])
            if in_box(a):pill(a[0]-19,a[1]-17,key,ink,16)
        pill(x0+11,y0+11,detail["title"],ink,19)
        bar=width/detail["width_m"]*.5;d.line((x0+13,y0+height-18,x0+13+bar,y0+height-18),fill=ink,width=3)
        write(x0+int(bar)+23,y0+height-28,"0.5 m",16,ink)
    sx=1340;write(sx,121,"人物与方向",28)
    y=172
    for i,(key,person) in enumerate(people.items()):
        sx=1340+410*(i//per_column);y=172+89*(i%per_column)
        col=person.get("color",COLORS[i%len(COLORS)]);write(sx,y,key,24,col);write(sx+64,y,person["name"],24)
        y+=31;write(sx,y,person["action"],19,dark);y+=27
        stat=data["kinematics"][key];write(sx,y,f'{stat["distance_m"]:.2f} m  /  峰速 {stat["peak_mps"]:.2f} m/s',16,col);y+=31
    if not people:write(sx,y,"空景",24);y+=55
    sx=1340;y=172+89*per_column+12
    d.line((sx,y,canvas.width-36,y),fill="#c1c9c6",width=2);y+=25;write(sx,y,"接镜与地标",28);y+=50
    for line in guide.get("notes",[]):
        write(sx,y,line,19,dark);y+=34
    if y>965:raise ValueError("走线图侧栏文字超出图面")
    d.ellipse((34,971,45,982),fill=white,outline=ink,width=3);write(54,967,"起点",19,ink)
    d.polygon([(126,969),(138,977),(126,985)],fill=ink);write(147,967,"行进方向",19,ink)
    d.rectangle((270,971,281,982),fill=ink);write(291,967,"落点",19,ink)
    write(385,967,"同色同编号为同一人",19,ink)
    write(840,967,"俯视图仅示意走位。成片使用本镜机位和真人表演。",19,dark)
    canvas.save(output)


def receipt(image):
    return Path(image).with_suffix(".route-map.json")


def command(args):
    import film_layout
    import film_path_physics
    source=Path(args.layout).resolve();layout=film_layout.validate(source);guide_file=Path(args.guide).resolve()
    result=Path(args.out).resolve()
    if result.suffix.lower()!=".png":raise ValueError("人物走线图须输出静态 PNG")
    result.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=result.parent) as tmp:
        tmp=Path(tmp)
        subprocess.run([args.blender or shutil.which("blender") or "blender","--background","--factory-startup",
                        "--disable-autoexec",str(source.parent/layout["blend"]),"--python-exit-code","1","--python",
                        str(Path(__file__).resolve()),"--",str(source),args.shot,str(guide_file),str(tmp)],check=True)
        data=film_layout.read(tmp/"tracks.json");guide=film_layout.read(guide_file)
        data["people"]=guide["people"]
        data["kinematics"]=film_path_physics.physics(data)
        draw(tmp/"set.png",data,guide,tmp/"map.png",args.font)
        data.update(kind="blender_route_map",layout_sha256=film_layout.digest(source),layout_path=str(source),sha256=film_layout.digest(tmp/"map.png"),
                    people=guide["people"],landmarks=guide["landmarks"],empty_set=bool(guide.get("empty_set",False)))
        (tmp/"map.json").write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),"utf8")
        os.replace(tmp/"map.png",result);os.replace(tmp/"map.json",receipt(result))
    print(f"{args.shot} · {result.name}")


def check(plan, base, *, snapshot=None, package=None, connected=None, shot=None, layout_path=None, require_binding=False):
    import film_layout
    from film_motion import MotionLintError
    def stop(message):
        raise MotionLintError("ROUTE.TOPDOWN",message)
    refs=[v for v in plan.get("references",[]) if (v.get("provenance") or {}).get("kind")=="blender_route_map"]
    if len(refs)!=1:stop("每镜需一张来自当前 Blender 走位的独立静态俯视图。")
    ref=refs[0]
    try:
        image=(base/ref["path"]).resolve(strict=True);proof=film_layout.read(receipt(image))
        master=layout_path or film_layout.path_for_shot(base,plan)
        if not master:stop("俯视图缺少连景工程。")
        layout=film_layout.validate(master)
        shot=shot or plan.get("shot_id") or proof["shot"]
        row=next(x for x in layout["shots"] if x["id"]==shot)
        expected={v["id"] for v in plan["director_contract"]["actor_routes"]}
        count=row["frames"][1]-row["frames"][0]+1
        nominal=round(proof["fps"]*plan["duration_seconds"])
        control=plan.get("frame_control") or {}
        valid_span=(nominal==count or (count==nominal+1 and control.get("source_frames")==count and control.get("source_end_frame")==count-1))
        if (image.suffix.lower()!=".png" or proof["kind"]!="blender_route_map" or proof["projection"]!="orthographic_xy"
                or proof["sha256"]!=film_layout.digest(image) or proof["layout_sha256"]!=film_layout.digest(master)
                or proof["blend_sha256"]!=layout["blend_sha256"] or proof["shot"]!=shot or proof["frames"]!=row["frames"]
                or proof["fps"]!=layout["fps"] or not valid_span
                or set(proof["tracks"])!=expected or set(proof["people"])!=expected or not proof["landmarks"]
                or {p["cast"] for p in proof["people"].values()}!=set(row["proxy_cast"])|set(row.get("background_cast",{}))
                or (not expected and not (proof["empty_set"] and plan["director_contract"].get("empty_set")))
                or any(len(track)!=count for track in proof["tracks"].values())):
            stop("俯视图、镜号、场景版本、时长或出镜人物与本镜不符。")
        from film_path_physics import physics,verify_neighbors
        physics(proof, require_bodies=True)
        if require_binding:
            from director_contract import project_context
            if "series_review" in project_context(base)[0]:
                from series_review import check as check_order
                from shot_join import verify_plan
                check_order(plan,base,snapshot)
                verify_plan(plan,base)
            else:
                verify_neighbors(proof,plan,base)
        words=ref.get("purpose","").lower()
        if not (any(v in words for v in ("俯视","鸟瞰","overhead","top-down")) and
                any(v in words for v in ("走位","走线","路线","路径","blocking","route")) and
                any(v in words for v in ("机位","镜位","摄影机","camera")) and
                any(v in words for v in ("表演","真人","perform","acting"))):
            stop("参考职责需注明俯视走线、正式机位和演员表演。")
        if package is not None and not any(Path(p).resolve().is_file() and film_layout.digest(p)==proof["sha256"] for p in package):
            stop("实际送拍文件中缺少这张走线图。")
        if snapshot is not None or connected is not None:
            node=ref.get("node")
            if not isinstance(node,str) or not node.startswith("i-"):stop("走线图尚未绑定静态图片节点。")
            if connected is not None and node not in connected:stop("实际画布连线缺少走线图。")
            if snapshot is not None:
                params=snapshot.get("node",snapshot).get("data",{}).get("params",{})
                inputs=[item for item in params.get("imageList",[]) if isinstance(item,dict) and item.get("nodeId")==node]
                if len(inputs)!=1:
                    stop("生成节点的实际图片参考栏缺少这张俯视走线图。")
                from film_motion import media_key
                uploaded=ref["provenance"]
                if not uploaded.get("sha256"):
                    from proxy_prompt import verify_image_slots
                    verify_image_slots(plan,snapshot,base)
                    uploaded=plan["director_contract"]["white_model"]["image_sources"][ref["id"]]
                item=inputs[0]
                resource=uploaded.get("resource_id")
                expected_url=media_key(uploaded.get("url")) or tuple(uploaded.get("media_key",[]))
                same_resource=bool(resource and item.get("resourceId")==resource)
                same_file=bool(expected_url and media_key(item.get("url"))==expected_url)
                if uploaded.get("sha256")!=proof["sha256"] or not (same_resource or same_file):
                    stop("实际图片栏的素材与这次上传的俯视图不同，需重新绑定当前版本。")
            elif require_binding and package is None:
                stop("只有画布连线，须回读生成节点的图片参考栏或核验送拍素材文件。")
        elif require_binding and package is None:stop("须核验实际图片参考栏或实际送拍素材清单。")
    except (OSError,KeyError,StopIteration,TypeError,ValueError) as exc:
        if getattr(exc,"rule",None):raise
        stop("无法核对本镜走线图及其导出凭据："+str(exc))
    return True


if __name__=="__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    layout,shot,guide,work=sys.argv[sys.argv.index("--")+1:]
    root=Path(work);record=native(layout,shot,guide,root)
    (root/"tracks.json").write_text(json.dumps(record,ensure_ascii=False),"utf8")
