"""Sweep the evaluated Blender camera rig through the actual numbered set."""
from collections import Counter
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile


class CameraPathError(ValueError):
    rule = "SET.CAMERA_CLEARANCE"


def segment_distance(a, b, c, d):
    """Distance between two finite 3D segments, including parallel or zero-length ones."""
    ab, cd, ac = b-a, d-c, a-c
    u, v, w = ab.dot(ab), ab.dot(cd), cd.dot(cd)
    x, y = ab.dot(ac), cd.dot(ac)
    clamp = lambda t: max(0.0, min(1.0, t))
    denom = u*w-v*v
    s = clamp((v*y-w*x)/denom) if denom > 1e-12 else 0.0
    t = clamp((v*s+y)/w) if w else 0.0
    s = clamp((v*t-x)/u) if u else 0.0
    return (ac+ab*s-cd*t).length


class Solid:
    def __init__(self, vertices, faces, edges, closed):
        from mathutils.bvhtree import BVHTree
        self.points, self.edges, self.closed = vertices, edges, closed
        self.tree = BVHTree.FromPolygons(vertices, faces)
        self.lo = tuple(min(p[i] for p in vertices) for i in range(3))
        self.hi = tuple(max(p[i] for p in vertices) for i in range(3))

    def bound(self, a, b):
        return math.sqrt(sum(max(0, self.lo[i]-max(a[i],b[i]), min(a[i],b[i])-self.hi[i])**2
                             for i in range(3)))

    def inside(self, p):
        from mathutils import Vector
        if not self.closed or any(p[i] < self.lo[i] or p[i] > self.hi[i] for i in range(3)):
            return False
        direction = Vector((.73261,.36721,.57379)).normalized()
        hits, start = 0, p
        while True:
            hit = self.tree.ray_cast(start, direction)[0]
            if hit is None:
                return hits % 2 == 1
            hits += 1
            start = hit + direction*.00002

    def clearance(self, a, b):
        if self.inside(a) or self.inside(b):
            return 0.0
        step = b-a
        if step.length and self.tree.ray_cast(a,step.normalized(),step.length)[0] is not None:
            return 0.0
        ends = min(self.tree.find_nearest(p)[3] for p in (a,b))
        return min(ends, min(segment_distance(a,b,self.points[i],self.points[j]) for i,j in self.edges))


def obstacle(ob, graph, scale):
    src = ob.evaluated_get(graph)
    mesh = src.data
    faces = [tuple(f.vertices) for f in mesh.polygons]
    if not faces:
        raise CameraPathError(ob.name+" 缺少可检测的实体面")
    edges = Counter(tuple(sorted((i,j))) for face in faces for i,j in zip(face,face[1:]+face[:1]))
    points = [v.co.copy() for v in mesh.vertices]
    def at(matrix):
        return Solid([(matrix @ p)*scale for p in points], faces, edges, all(v == 2 for v in edges.values()))
    return at, at(src.matrix_world)


def moving(ob):
    while ob is not None:
        if ob.animation_data or ob.constraints:
            return True
        ob = ob.parent
    return False


def native(scene_name, env_path, env_scene_name, override_radius):
    import bpy
    scene = bpy.data.scenes[scene_name]
    bpy.context.window.scene = scene
    scene.frame_set(scene.frame_start)
    scale = scene.unit_settings.scale_length
    graph = bpy.context.evaluated_depsgraph_get()
    static, dynamic, groups = {}, {}, {}
    def collect(sc, external):
        dg = bpy.context.evaluated_depsgraph_get()
        for ob in sc.objects:
            if ob.type in {"CAMERA","EMPTY","LIGHT"} and ob.instance_type == "NONE":
                continue
            key = ob.get("proxy_id")
            if ob.type != "MESH" or ob.instance_type != "NONE" or not key or ob.modifiers or ob.data.shape_keys:
                raise CameraPathError(ob.name+" 需要可检测的编号几何实体")
            if external and key in groups:
                continue
            if key in groups:
                raise CameraPathError("碰撞实体编号重复 "+key)
            groups[key] = ob.get("proxy_role")
            build, solid = obstacle(ob,dg,sc.unit_settings.scale_length)
            if moving(ob):
                if external:
                    raise CameraPathError(key+" 在共用布景中运动，须实例化到本镜按实际动作检查")
                dynamic[key] = (ob,build)
            else:
                static[key] = solid
    collect(scene,False)
    if env_path:
        with bpy.data.libraries.load(env_path,link=False) as (source,target):
            if env_scene_name not in source.scenes:
                raise CameraPathError("共用母版缺少对应物理场景")
            target.scenes = [env_scene_name]
        external = target.scenes[0]
        bpy.context.window.scene = external
        external.frame_set(external.frame_start)
        collect(external,True)
        bpy.context.window.scene = scene
        graph = bpy.context.evaluated_depsgraph_get()
    if not groups or not scene.camera:
        raise CameraPathError("正式机位及可检测实体都须在场")
    first,last = scene.frame_start,scene.frame_end
    fps = scene.render.fps/scene.render.fps_base
    nearest = {"all":(math.inf,None,None),"building":(math.inf,None,None)}
    collisions, peaks, limits = {}, {"speed_m_s":0., "accel_m_s2":0., "turn_deg_s":0.}, {}
    peak_frames = {}
    def record_peak(metric, value, frame):
        if value > peaks[metric]:
            peaks[metric], peak_frames[metric] = value, frame
    previous = None
    dt = .25/fps
    camera_names = set()
    track = []
    def test(key, solid, a, b, pad, frame, radius):
        building = groups[key]=="building"
        threshold = max(radius,nearest["all"][0],nearest["building"][0] if building else 0)
        if solid.bound(a,b)-pad > threshold:
            return
        distance = max(0.0, solid.clearance(a,b)-pad)
        for tag in (("all","building") if building else ("all",)):
            if distance < nearest[tag][0]:
                nearest[tag] = (distance,key,frame)
        if distance < radius or distance <= 1e-6:
            entry = collisions.setdefault(key,{"first_blender_frame":frame,"last_blender_frame":frame,
                                               "minimum_center_clearance_m":distance})
            entry["last_blender_frame"] = frame
            entry["minimum_center_clearance_m"] = min(distance,entry["minimum_center_clearance_m"])
    for tick in range((last-first)*4+1):
        frame = first+tick*.25
        scene.frame_set(math.floor(frame),subframe=frame%1)
        cam = scene.camera.evaluated_get(graph)
        camera_names.add(cam.name)
        center = cam.matrix_world.translation*scale
        rotation = cam.matrix_world.to_quaternion()
        if tick % 4 == 0:
            track.append({"frame":int(frame), "camera":cam.name, "world_m":[round(v,6) for v in center],
                          "world_quaternion":[round(v,7) for v in rotation], "lens_mm":cam.data.lens})
        near = cam.data.clip_start
        corners = cam.data.view_frame(scene=scene)
        if cam.data.type == "ORTHO":
            near_extent = max(math.sqrt(p.x*p.x+p.y*p.y+near*near) for p in corners)*scale
        elif cam.data.type == "PERSP":
            near_extent = max((p*(near/abs(p.z))).length for p in corners)*scale
        else:
            raise CameraPathError(cam.name+" 需要为当前镜头类型定义实际近裁剪面")
        rig_radius = float(override_radius if override_radius is not None else cam.get("rig_radius_m",.20))
        if not math.isfinite(rig_radius) or rig_radius < .05:
            raise CameraPathError("机身净空半径必须是有效米制尺寸")
        radius = max(rig_radius,near_extent)
        current = {key:build(ob.evaluated_get(graph).matrix_world) for key,(ob,build) in dynamic.items()}
        if previous and previous[0]==cam.name:
            _,a,q,old_solids,old_velocity=previous
            velocity=(center-a)/dt
            angle=rotation.rotation_difference(q).angle
            record_peak("speed_m_s", velocity.length, frame)
            record_peak("turn_deg_s", math.degrees(min(angle,2*math.pi-angle))/dt, frame)
            if old_velocity is not None:
                record_peak("accel_m_s2", (velocity-old_velocity).length/dt, frame)
        else:
            a,old_solids,velocity=center,current,None
        for metric,prop in (("speed_m_s","max_speed_m_s"),("accel_m_s2","max_accel_m_s2"),("turn_deg_s","max_turn_deg_s")):
            cap=cam.get(prop)
            if cap is not None:
                if not math.isfinite(cap) or cap<=0: raise CameraPathError("摄影运动上限无效 "+prop)
                limits[metric]=min(float(cap),limits.get(metric,math.inf))
        for key,solid in static.items():
            test(key,solid,a,center,0,frame,radius)
        for key,solid in current.items():
            old=old_solids[key]
            shift=solid.points[0]-old.points[0]
            # Translation is exact in the obstacle frame. Other vertex motion adds a conservative envelope.
            pad=max((p-q-shift).length for p,q in zip(solid.points,old.points))
            test(key,old,a,center-shift,pad,frame,radius)
        previous=(cam.name,center,rotation,current,velocity)
    violations={k:{"measured":round(peaks[k],4),"limit":v} for k,v in limits.items() if peaks[k]>v}
    return {"status":"blocked" if collisions or violations else "pass","scene":scene_name,
            "frames":[first,last],"fps":fps,"substeps_per_frame":4,"sweep_intervals":(last-first)*4,
            "obstacle_count":len(groups),"cameras":sorted(camera_names),"rig_radius_m":rig_radius,
            "required_clearance_m":radius,"collisions":collisions,"motion_violations":violations,
            "camera_track":track,
            "motion_peaks":{k:round(v,4) for k,v in peaks.items()},"motion_peak_frames":peak_frames,"motion_limits":limits,
            "nearest":{k:{"center_clearance_m":round(v[0],5),"id":v[1],"blender_frame":v[2]}
                       for k,v in nearest.items() if math.isfinite(v[0])}}


def check(blend, scene, environment=None, environment_scene=None, radius=None, blender=None):
    from proxy_space import blender_executable, digest, read
    blend=Path(blend).resolve(strict=True)
    env=Path(environment).resolve(strict=True) if environment else None
    if bool(env)!=bool(environment_scene): raise CameraPathError("共享布景文件与场景名须同时登记")
    files=[blend]+([env] if env else [])
    hashes=[digest(f) for f in files]
    with tempfile.TemporaryDirectory(prefix="ai-manga-camera-") as work:
        out=Path(work)/"result.json"
        args=[str(out),scene,str(env) if env else "",environment_scene or "",str(radius) if radius is not None else ""]
        result=subprocess.run([blender_executable(blender),"-b","--factory-startup","--disable-autoexec",str(blend),
                               "--python-exit-code","1","-P",__file__,"--",*args],capture_output=True)
        if result.returncode or not out.is_file():
            lines=(result.stdout+result.stderr).decode("utf8","replace").splitlines()
            reason=next((line.strip() for line in reversed(lines) if "Error:" in line),"Blender 未返回机位检查结果")
            raise CameraPathError(reason)
        report=read(out)
    if hashes != [digest(f) for f in files]:raise CameraPathError("机位检查期间工程发生变化")
    report.update(format="ai-manga-camera-clearance-v1",blend_sha256=hashes[0],environment_sha256=hashes[1] if env else None)
    return report


def require_pass(report):
    if report["status"]!="pass":
        faults=[f"{key}（Blender 帧 {v['first_blender_frame']:g}–{v['last_blender_frame']:g}）"
                for key,v in report["collisions"].items()]
        faults.extend(report["motion_violations"])
        raise CameraPathError("摄影机实体净空或运动超限："+"、".join(faults))
    return report


def shot_source(plan, base, settings, error_type):
    from director_contract import digest, project_context
    from proxy_space import read

    contract = plan.get("director_contract", {})
    white = contract.get("white_model") or {}
    filename = plan.get("source_files", {}).get("scene")
    _, root = project_context(base)
    source = (root / filename if root and filename and (root / filename).is_file()
              else base / filename if filename else None)
    scene = settings.get("scene")
    link = (contract.get("proxy_space") or {}).get("shot")
    if link:
        path = base / link
        data = read(path)
        linked = (path.parent / data["blend"]).resolve(strict=True)
        if source is not None and source.resolve() != linked:
            raise error_type("检查的镜头与编号空间字典须使用同一份 Blender 工程。")
        source = linked
        name = contract["proxy_space"].get("camera_scene")
        if not name and len(data["scenes"]) == 1:
            name = next(iter(data["scenes"]))
        if scene and name and scene != name:
            raise error_type("检查的场景与正式摄影机所在场景不一致。")
        scene = name or scene
    if not source or not source.is_file() or not scene:
        raise error_type("检查须关联本镜的可编辑 Blender 和实际摄影机场景。")
    source = source.resolve(strict=True)
    checksum = digest(source)
    if white.get("source_sha256") != checksum:
        raise error_type("检查使用的 Blender 与本镜白模源指纹不一致。")
    return source, scene, checksum


def verify_plan(plan,base,*,blender=None):
    from proxy_space import read
    base=Path(base)
    links=plan["director_contract"]["proxy_space"]
    shot=read(base/links["shot"])
    scenes=list(shot["scenes"])
    name=links.get("camera_scene") or (scenes[0] if len(scenes)==1 else None)
    if name not in scenes: raise CameraPathError("请指定本镜实际摄影机所在场景 camera_scene")
    source=(base/links["shot"]).parent/shot["blend"]
    env_file=env_name=None
    if links.get("environment"):
        path=base/links["environment"]; env=read(path)
        matches={env["by_id"][k]["scene"] for k,v in shot["by_id"].items() if v["scene"]==name and v["shared"]}
        env_name=links.get("environment_scene") or (next(iter(matches)) if len(matches)==1 else None)
        if env_name not in env["scenes"] or matches-{env_name}: raise CameraPathError("请选择与本镜共用物件同世界的母版场景 environment_scene")
        env_file=path.parent/env["blend"]
    return require_pass(check(source,name,env_file,env_name,blender=blender))


def command(args):
    from shot_preflight import save_receipt
    result=check(args.blend,args.scene,args.environment,args.environment_scene,args.radius,args.blender)
    out=Path(args.out).resolve()
    if out.suffix.lower()!=".json":raise CameraPathError("机位检查回执须写入独立 JSON")
    save_receipt(out,result)
    require_pass(result)
    print(f"{result['sweep_intervals']} 段摄影机扫掠通过，实测 {result['obstacle_count']} 个实体。")


if __name__=="__main__" and "--" in sys.argv:
    dest,sc,env,env_sc,radius=sys.argv[sys.argv.index("--")+1:]
    Path(dest).write_text(json.dumps(native(sc,env,env_sc,float(radius) if radius else None),allow_nan=False),encoding="utf8")
