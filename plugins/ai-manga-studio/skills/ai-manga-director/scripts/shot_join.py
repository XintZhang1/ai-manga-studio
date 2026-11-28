"""Measure a shared instant and its incoming/outgoing motion in two editable Blender shots."""
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path


class ShotJoinError(ValueError):
    rule = 'SET.SHOT_JOIN'


class ReturnAlignmentError(ShotJoinError):
    rule = 'SET.RETURN_ALIGNMENT'


def alignment_config(spec):
    config = spec.get('return_alignment')
    if config is None:
        return None
    if not isinstance(config, dict) or not spec['previous'].get('approved_return'):
        raise ReturnAlignmentError('先登记已选上一镜实际回片，再标注预演开场对应。')
    anchors = config.get('anchors')
    if not isinstance(anchors, list) or not anchors or any(not isinstance(row, dict) for row in anchors):
        raise ReturnAlignmentError('请标注上一镜实际画面中的人物、道具和布景锚点。')
    pairs = config.get('inside', [])
    if not isinstance(pairs, list) or any(not isinstance(row, dict) for row in pairs):
        raise ReturnAlignmentError('道具内外关系须登记人物和容器的实际占位编号。')

    def unit_point(value, length):
        return (isinstance(value, list) and len(value) == length
                and all(type(v) in (int, float) and 0 <= v <= 1 for v in value))

    identifiers = set()
    for anchor in anchors:
        name, proxy = anchor.get('id'), anchor.get('proxy_id')
        if not isinstance(name, str) or not name.strip() or name in identifiers or not isinstance(proxy, str) or not proxy.strip():
            raise ReturnAlignmentError('每个画面锚点须有唯一名称和实际占位编号。')
        identifiers.add(name)
        if anchor.get('offscreen') is True:
            if any(field in anchor for field in ('uv', 'bbox_fraction', 'vertex')):
                raise ReturnAlignmentError(name + ' 的画外依据与可见位置冲突。')
            continue
        tolerance = anchor.get('tolerance_px', 24)
        if 'vertex' in anchor and (type(anchor['vertex']) is not int or anchor['vertex'] < 0 or 'bbox_fraction' in anchor):
            raise ReturnAlignmentError(name + ' 须使用单个有效的网格顶点编号或占位取点。')
        if (not unit_point(anchor.get('uv'), 2) or not unit_point(anchor.get('bbox_fraction', [.5, .5, .5]), 3)
                or type(tolerance) not in (int, float) or not math.isfinite(tolerance) or not 0 < tolerance <= 64):
            raise ReturnAlignmentError(name + ' 须登记归一化画面落点、占位取点和有效像素容差。')
    if all(row.get('offscreen') is True for row in anchors):
        raise ReturnAlignmentError('至少要有一个在上一镜画面中可定位的锚点。')
    for row in pairs:
        actor, volume = row.get('subject'), row.get('volume')
        if (not all(isinstance(v, str) and v.strip() for v in (actor, volume)) or actor == volume
                or type(row.get('expected')) is not bool):
            raise ReturnAlignmentError('道具内外关系须登记不同的占位编号和实际内外状态。')
    return config


def native_alignment(scene, frame, config, opening_objects):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    scene.frame_set(frame)
    graph = bpy.context.evaluated_depsgraph_get()
    ids = {ob.get('proxy_id'): ob.evaluated_get(graph) for ob in scene.objects if ob.get('proxy_id')}
    measured = {}
    for anchor in config['anchors']:
        identifier = anchor['proxy_id']
        ob = ids.get(identifier)
        if ob is None or ob.type != 'MESH':
            raise ReturnAlignmentError('本镜开场缺少编号几何体 ' + identifier)
        corners = [Vector(point) for point in ob.bound_box]
        low, high = ([bound(point[axis] for point in corners) for axis in range(3)] for bound in (min, max))
        if 'vertex' in anchor:
            if anchor['vertex'] >= len(ob.data.vertices):
                raise ReturnAlignmentError('本镜开场缺少 ' + anchor['id'] + ' 的网格顶点。')
            local = ob.data.vertices[anchor['vertex']].co
        else:
            local = Vector([a + (b - a) * f for a, b, f in zip(low, high, anchor.get('bbox_fraction', [.5, .5, .5]))])
        def project(point):
            return world_to_camera_view(scene, scene.camera, ob.matrix_world @ point)

        point = project(local)
        points = [project(corner) for corner in corners]
        depth = scene.camera.data
        hidden = opening_objects['mesh:' + identifier]['properties']['hidden']
        outside = (all(v.z < depth.clip_start for v in points) or all(v.z > depth.clip_end for v in points)
                   or (all(v.z > 0 for v in points) and any(all(test(v) for v in points) for test in
                       (lambda v: v.x < 0, lambda v: v.x > 1, lambda v: v.y < 0, lambda v: v.y > 1))))
        measured[anchor['id']] = {
            'uv': [point.x, 1 - point.y], 'offscreen': outside, 'hidden': hidden,
            'point_in_frame': not hidden and depth.clip_start <= point.z <= depth.clip_end
                              and 0 <= point.x <= 1 and 0 <= point.y <= 1,
        }
    inside = []
    for row in config.get('inside', []):
        actor, volume = ids.get(row['subject']), ids.get(row['volume'])
        if any(ob is None or ob.type != 'MESH' for ob in (actor, volume)):
            raise ReturnAlignmentError('内外关系的本镜几何体缺失。')
        center = sum((Vector(v) for v in actor.bound_box), Vector((0, 0, 0))) / 8
        relative = volume.matrix_world.inverted() @ (actor.matrix_world @ center)
        inside.append(all(min(v[i] for v in volume.bound_box) <= relative[i] <= max(v[i] for v in volume.bound_box)
                          for i in range(3)))
    return {'anchors': measured, 'inside': inside}


def compare_alignment(config, measured, evidence, picture_size):
    approved, preview = evidence.get('approved_return', {}), evidence['next']
    if (config.get('source_sha256') != approved.get('sha256') or 'frame_index' not in approved
            or type(config.get('source_frame')) is not int or config['source_frame'] != approved['frame_index']
            or config.get('previs_sha256') != preview['sha256']):
        raise ReturnAlignmentError('锚点必须对应上一镜已选回片的实际末帧和本版白模原件。')
    rows, issues = [], []
    for anchor in config['anchors']:
        name = anchor['id']
        observed = measured['anchors'][name]
        if anchor.get('offscreen') is True:
            passed = observed['offscreen']
            rows.append({'id': name, 'expected_offscreen': True, **observed})
        else:
            expected = anchor['uv']
            error = math.hypot(*[(m - e) * length for m, e, length in zip(observed['uv'], expected, picture_size)])
            tolerance = anchor.get('tolerance_px', 24)
            passed = observed['point_in_frame'] and math.isfinite(error) and error <= tolerance
            rows.append({'id': name, 'expected_uv': expected, 'error_px': error, 'tolerance_px': tolerance, **observed})
        if not passed:
            issues.append(name + ' 的白模开场与实际返片不符')
    relationships = []
    for row, observed in zip(config.get('inside', []), measured['inside']):
        relationships.append({**row, 'observed': observed})
        if observed != row['expected']:
            issues.append(row['subject'] + ' 与 ' + row['volume'] + ' 的内外关系不符')
    return {'rule': ReturnAlignmentError.rule, 'status': 'blocked' if issues else 'pass',
            'source_sha256': approved['sha256'], 'source_frame': approved['frame_index'],
            'previs_sha256': preview['sha256'], 'anchors': rows, 'inside': relationships, 'issues': issues}


def key_for(ob, camera):
    if ob == camera:
        return 'camera'
    if ob.get('contact_anchor'):
        return 'contact:'+ob['contact_anchor']
    if ob.type == 'MESH':
        if not ob.get('proxy_id'):
            raise ShotJoinError('实体缺少稳定占位编号：'+ob.name)
        return 'mesh:'+ob['proxy_id']
    if ob.get('blocking_id'):
        return 'root:'+ob['blocking_id']
    return ob.type.lower()+':'+ob.name


def pose(matrix, meters):
    return {'p':list(matrix.translation*meters), 'q':list(matrix.to_quaternion().normalized()),
            'basis':[list(row) for row in matrix.to_3x3()]}


def native_snapshot(scene, frame):
    import bpy
    scene.frame_set(frame)
    graph=bpy.context.evaluated_depsgraph_get()
    camera=scene.camera
    def render_layers(layer):
        if layer.exclude or layer.collection.hide_render:return set()
        result={layer.collection.name}
        for child in layer.children:result.update(render_layers(child))
        return result
    collections=render_layers(bpy.context.view_layer.layer_collection)
    objects={}
    for ob in scene.objects:
        if ob.type=='CAMERA' and ob!=camera:
            continue
        key=key_for(ob,camera)
        ev=ob.evaluated_get(graph)
        properties={name:ob.get(name) for name in ('proxy_role','shot_no','proxy_shared','character_asset','carrier','local_forward','forward_axis','owner') if name in ob}
        properties.update(type=ob.type, parent=key_for(ob.parent,camera) if ob.parent else None,
                          bone_parent=ob.parent_bone, hidden=bool(ev.hide_render or not any(c.name in collections for c in ob.users_collection)))
        if ob.type=='MESH':
            geo=([list(v.co) for v in ev.data.vertices],[list(p.vertices) for p in ev.data.polygons])
            properties.update(geometry=hashlib.sha256(json.dumps(geo).encode()).hexdigest(),color=list(ev.color))
        elif ob==camera:
            data=ev.data
            properties['optics']=[data.type,data.lens,data.sensor_fit,data.sensor_width,data.sensor_height,
                                  data.shift_x,data.shift_y,data.clip_start,data.clip_end,data.ortho_scale,
                                  data.dof.use_dof,data.dof.focus_distance,data.dof.aperture_fstop]
        elif ob.type=='LIGHT':
            properties['light']=[ev.data.type,ev.data.energy,list(ev.data.color)]
        if key in objects:
            raise ShotJoinError('重复的接点编号：'+key)
        objects[key]={'pose':pose(ev.matrix_world,scene.unit_settings.scale_length),'properties':properties,'detail_for':ob.get('join_detail_for')}
        if ob.type=='ARMATURE':
            for bone in ev.pose.bones:
                objects[key+'/'+bone.name]={'pose':pose(ev.matrix_world@bone.matrix,scene.unit_settings.scale_length),
                                             'properties':{'type':'BONE','parent':key},'detail_for':None}
    return objects


def native_side(side, is_previous, alignment=None):
    import bpy
    bpy.ops.wm.open_mainfile(filepath=side['blend'],use_scripts=False)
    scene=bpy.data.scenes[side['scene']]
    bpy.context.window.scene=scene
    if not scene.camera or scene.frame_end<=scene.frame_start:
        raise ShotJoinError('接点需要实际摄影机和相邻运动帧')
    boundary=scene.frame_end if is_previous else scene.frame_start
    scene.frame_set(boundary)
    origin=scene.get('cut_timeline_start',scene.frame_start)
    if not isinstance(origin,int):raise ShotJoinError('剪辑时间轴起帧必须是整数')
    r=scene.render;sh=scene.display.shading
    world = scene.get('proxy_environment_scene')
    if not world and scene.world and any(ob.get('proxy_shared') and ob.get('proxy_id') for ob in scene.objects):
        world = [scene.name_full, scene.world.name_full]
    meta={'world':world, 'units':[scene.unit_settings.system,scene.unit_settings.scale_length],
          'fps':r.fps/r.fps_base,'time_remap':[r.frame_map_old,r.frame_map_new],
          'format':[r.resolution_x,r.resolution_y,r.resolution_percentage,r.pixel_aspect_x,r.pixel_aspect_y],
          'light':[scene.world.name if scene.world else None,list(scene.world.color) if scene.world else None,
                   r.engine,sh.light,sh.color_type,sh.studio_light,sh.background_type,list(sh.background_color),list(sh.single_color),r.film_transparent,
                   scene.view_settings.view_transform,scene.view_settings.look,scene.view_settings.exposure,scene.view_settings.gamma]}
    times=[boundary-1,boundary] if is_previous else [boundary,boundary+1]
    samples = [native_snapshot(scene, f) for f in times]
    return {'meta':meta,'frames':[scene.frame_start,scene.frame_end],'frame':boundary,'timeline':origin+boundary-scene.frame_start,
            'samples':samples,
            **({'alignment': native_alignment(scene, boundary, alignment, samples[0])} if alignment else {})}


def native_pair(args):
    spec=json.loads(Path(args[0]).read_text('utf8'))
    sides = [native_side(spec['previous'], True), native_side(spec['next'], False, spec.get('return_alignment'))]
    Path(args[1]).write_text(json.dumps(sides,allow_nan=False),encoding='utf8')


def angular_step(first,second):
    import numpy as np
    a=np.array(first);b=np.array(second)
    real=np.dot(a,b)
    vector=a[0]*b[1:]-b[0]*a[1:]+np.cross(a[1:],b[1:])
    if real<0:vector=-vector;real=-real
    length=np.linalg.norm(vector)
    return vector*(math.degrees(2*math.atan2(length,real))/length) if length>1e-12 else np.zeros(3)


def media_frame(path, tail):
    import cv2
    cap=cv2.VideoCapture(str(path))
    try:
        count=round(cap.get(cv2.CAP_PROP_FRAME_COUNT));fps=cap.get(cv2.CAP_PROP_FPS)
        if count<1 or fps<=0:raise ShotJoinError('无法解码接点视频 '+str(path))
        index=count-1 if tail else 0
        if tail:cap.set(cv2.CAP_PROP_POS_FRAMES,index)
        ok,frame=cap.read()
        if not ok:raise ShotJoinError('无法解码接点帧 '+str(path))
        if tail and cap.read()[0]:raise ShotJoinError('登记的末帧之后仍有视频画面')
        return frame,index,count,fps
    finally:cap.release()


def match_endpoint(video, still, tail, *, capture_kind=None):
    """Identify a PNG endpoint, including LibTV's browser-rendered RGB capture."""
    import cv2
    import numpy as np
    expected, index, count, _ = media_frame(video, tail)
    actual = cv2.imdecode(np.fromfile(still, dtype=np.uint8), cv2.IMREAD_COLOR)
    if actual is None or actual.shape != expected.shape:
        return None
    if np.array_equal(expected, actual):
        return {"frame_index": index, "comparison": "exact_pixels"}
    if capture_kind != "libtv_canvas" or Path(still).suffix.lower() != ".png":
        return None

    # Browser and OpenCV RGB conversions can disagree by a few code values.
    delta = np.abs(expected.astype(np.int16) - actual)
    mean_delta = float(delta.mean())
    fraction_over_eight = float((delta.max(axis=2) > 8).mean())
    if mean_delta > 2.5 or fraction_over_eight > 0.0025:
        return None

    # Compare nearby frames in the same color space to catch one-frame offsets.
    size = (320, 180)
    target = cv2.resize(actual, size, interpolation=cv2.INTER_AREA).astype(np.int16)
    endpoint = cv2.resize(expected, size, interpolation=cv2.INTER_AREA)
    distance = float(np.abs(endpoint - target).mean())
    first = max(0, index - 5) if tail else 1
    stop = index if tail else min(count, 6)
    with_neighbors = cv2.VideoCapture(str(video))
    try:
        if first < stop:
            with_neighbors.set(cv2.CAP_PROP_POS_FRAMES, first)
        for _ in range(first, stop):
            ok, neighbor = with_neighbors.read()
            if not ok:
                return None
            sample = cv2.resize(neighbor, size, interpolation=cv2.INTER_AREA)
            if not np.array_equal(expected, neighbor) and float(np.abs(sample - target).mean()) <= distance + 0.05:
                return None
    finally:
        with_neighbors.release()
    return {"frame_index": index, "comparison": "libtv_canvas",
            "mean_channel_delta": mean_delta, "fraction_over_8": fraction_over_eight}


def measure(spec_file, blender=None, expected_blend=None):
    import cv2
    import numpy as np
    from proxy_space import blender_executable,digest,read
    spec_file=Path(spec_file).resolve(strict=True);spec=read(spec_file)
    base=spec_file.parent
    prv,nxt=spec['previous'],spec['next']
    if spec['camera'] not in ('match','cut'):raise ShotJoinError('机位衔接须声明 match 或 cut')
    sequence=[item['id'] for item in read(base/spec['storyboard'])['rows']]
    if sequence.count(nxt['shot'])!=1 or sequence.count(prv['shot'])!=1 or sequence.index(nxt['shot'])!=sequence.index(prv['shot'])+1:
        raise ShotJoinError('两镜不是分镜表中相邻的唯一镜号')
    alignment = alignment_config(spec)
    native={k:{**spec[k],'blend':str((base/spec[k]['blend']).resolve(strict=True))} for k in ('previous','next')}
    if alignment:
        native['return_alignment'] = alignment
    if (expected_blend and Path(native['next']['blend'])!=Path(expected_blend).resolve()) or (native['previous']['blend'],prv['scene'])==(native['next']['blend'],nxt['scene']):
        raise ShotJoinError('接点工程与本镜或来镜身份不符')
    hashes={k:digest(native[k]['blend']) for k in ('previous','next')}
    if hashes['previous']!=prv['approved_blend_sha256']:raise ShotJoinError('来镜工程不是已认可版')
    with tempfile.TemporaryDirectory(prefix='manga-cut-') as tmp:
        config=Path(tmp)/'sources.json';out=Path(tmp)/'measure.json';config.write_text(json.dumps(native),encoding='utf8')
        run=subprocess.run([str(blender_executable(blender)),'-b','--factory-startup','--disable-autoexec','--python-exit-code','3','-P',__file__,'--',str(config),str(out)],capture_output=True)
        if run.returncode or not out.is_file():raise ShotJoinError('Blender 接点取样失败：'+(run.stdout+run.stderr).decode('utf8','replace')[-1200:])
        old,new=read(out)
    if hashes!={k:digest(native[k]['blend']) for k in ('previous','next')}:raise ShotJoinError('取样期间源工程发生改变')
    issues=[]
    if old['timeline']!=new['timeline']:issues.append('剪辑时间未落在同一帧')
    if not old['meta']['world'] or old['meta']!=new['meta']:issues.append('世界、光照、帧率、时间映射、计量或画幅不同')
    before,tail=old['samples'];head,after=new['samples']; fps=old['meta']['fps']
    missing=sorted(tail.keys()-head.keys());extras=sorted(head.keys()-tail.keys())
    if missing:issues.append('继承对象缺失 '+', '.join(missing))
    legacy_points={};legacy_errors=[]
    if prv.get('pose_cache'):
        cache=base/prv['pose_cache'];pose_cache=read(cache)
        if digest(cache)!=prv['pose_cache_sha256'] or pose_cache['frame']!=old['frame'] or pose_cache['from']!=prv['shot'] or pose_cache['to']!=nxt['shot']:
            issues.append('来镜末帧姿势缓存的镜号、帧号或版本不符')
        for actor in pose_cache['state']['actors'].values():
            code=actor['actor'];root='root:'+code
            if root not in tail or np.linalg.norm(np.array(tail[root]['pose']['p'])-actor['root'])>.001:issues.append(code+' 末帧缓存与原工程的演员站位不同')
            for kind in ('hands','feet'):
                for side in ('left','right'):
                    key='contact:'+code+'.'+kind+'.'+side;legacy_points[key]=actor[kind][side]
                    if key not in head or head[key]['properties'].get('owner')!=code:issues.append('缺少同一演员的接触点 '+key);continue
                    parent=head[key]['properties']['parent']
                    while parent in head and parent!=root:parent=head[parent]['properties'].get('parent')
                    if parent!=root:issues.append(key+' 没有绑定到该演员')
                    error=float(np.linalg.norm(np.array(head[key]['pose']['p'])-legacy_points[key]));legacy_errors.append(error)
                    if error>.001:issues.append(f'{key} 接触点相差 {error:.6f} 米')
    late_cast = nxt.get("late_entry_cast", [])
    late_keys = set()
    if (not isinstance(late_cast, list) or any(not isinstance(x, str) or not x for x in late_cast)
            or len(set(late_cast)) != len(late_cast)):
        raise ShotJoinError("晚入场演员须使用唯一角色编号列表。")
    for code in late_cast:
        root = "root:" + code
        members = {root}
        attached = True
        while attached:
            attached = {k for k in extras if k not in members
                        and head[k]["properties"].get("parent") in members}
            members.update(attached)
        actors = [k for k in members if k in head and head[k]["properties"].get("proxy_role") == "actor"
                  and head[k]["properties"].get("shot_no") == code]
        if (not members <= set(extras) or len(actors) != 1 or head.get(root, {}).get("properties", {}).get("type") != "EMPTY"
                or any(not head[k]["properties"]["hidden"] or not after[k]["properties"]["hidden"]
                       or head[k]["properties"]["parent"] != after[k]["properties"]["parent"] for k in members)):
            issues.append(code + " 晚入场角色在接点两帧须保留隐藏的完整占位与归属")
        else:
            late_keys.update(members)
    for k in extras:
        if k in late_keys:continue
        if k in legacy_points and head[k]['properties']['type']=='EMPTY':continue
        item=head[k];props=item['properties'];owner=item['detail_for']
        if not (owner and 'root:'+owner in tail and props.get('parent')=='root:'+owner and props.get('proxy_role')=='landmark' and props['hidden']):
            issues.append('接点突然新增实体 '+k)
    peaks={};seen=sorted(tail.keys()&head.keys()); limits={'position_m':.001,'rotation_deg':.1,'basis_delta':.001,'velocity_delta_m_s':.035,'angular_velocity_delta_deg_s':3.0}
    for key in seen:
        if key=='camera' and spec['camera']=='cut':continue
        left,right=tail[key],head[key]
        # Optics and visibility are part of a camera match. Allow harmless float roundoff in focal length.
        pa,pb=left['properties'].copy(),right['properties'].copy()
        if key=='camera':
            aa,bb=pa.pop('optics'),pb.pop('optics')
            if any((abs(a-b)>1e-4 if isinstance(a,(int,float)) and isinstance(b,(int,float)) else a!=b) for a,b in zip(aa,bb)):issues.append('camera 镜头参数不连续')
        if pa!=pb:issues.append(key+' 归属、形体、可见性或外观改变')
        a,b,c,d=[row[key]['pose'] for row in (before,tail,head,after)]
        p0,p1,p2,p3=[np.array(p['p']) for p in (a,b,c,d)]
        metrics={'position_m':np.linalg.norm(p1-p2),'rotation_deg':np.linalg.norm(angular_step(b['q'],c['q'])),
                 'basis_delta':np.max(np.abs(np.array(b['basis'])-c['basis'])),
                 'velocity_delta_m_s':np.linalg.norm((p3-p2)-(p1-p0))*fps,
                 'angular_velocity_delta_deg_s':np.linalg.norm(angular_step(c['q'],d['q'])-angular_step(a['q'],b['q']))*fps}
        for metric,value in metrics.items():
            if metric not in peaks or value>peaks[metric]['value']:peaks[metric]={'value':float(value),'object':key}
            if not math.isfinite(value) or value>limits[metric]:issues.append(f'{key} {metric}={value:.6g}')
    previews=[]; evidence={}
    for key,data,native_data in [('previous',prv,old),('next',nxt,new)]:
        path=base/data['previs_video'];frame,index,count,rate=media_frame(path,key=='previous');previews.append(frame)
        evidence[key]={'sha256':digest(path),'index':index,'frames':count}
        if count!=native_data['frames'][1]-native_data['frames'][0]+1 or abs(rate-fps)>1e-4:issues.append(key+' 预演视频帧数或时基不符')
    if spec['camera']=='match':
        if previews[0].shape!=previews[1].shape:issues.append('接镜画幅不同')
        else:
            delta=np.abs(previews[0].astype('int16')-previews[1]); evidence['mean_pixel_delta']=float(delta.mean());evidence['fraction_over_16']=float((delta.max(axis=2)>16).mean())
            if evidence['mean_pixel_delta']>2 or evidence['fraction_over_16']>.012:issues.append('前白模末帧与后白模实际首帧画面不连续')
    if prv.get('approved_return'):
        ref = prv['approved_return']
        video, image = base / ref['video'], base / ref['last_frame']
        source_sha, image_sha = digest(video), digest(image)
        match = match_endpoint(video, image, True, capture_kind=ref.get('capture_kind'))
        if source_sha != ref['sha256'] or ref.get('last_frame_sha256', image_sha) != image_sha or match is None:
            issues.append('真人接点并非所选认可回片的实际末帧')
        evidence['approved_return'] = {'sha256': source_sha, 'last_frame_sha256': image_sha, **(match or {})}
    return_match = compare_alignment(alignment, new['alignment'], evidence, previews[1].shape[1::-1]) if alignment else None
    if return_match:
        issues.extend(return_match['issues'])
    props=[k for k in seen if tail[k]['properties'].get('proxy_role')=='prop']
    cast=[k for k in seen if tail[k]['properties'].get('character_asset')]
    if not cast:
        cast=[k for k in seen if tail[k]['properties'].get('proxy_role')=='actor']
    return {'rule':'SET.SHOT_JOIN','status':'blocked' if issues else 'pass','previous':prv['shot'],'next':nxt['shot'],'blend_sha256':hashes,'world':old['meta']['world'],
            'blender_frames':[old['frame'],new['frame']],'absolute_frames':[old['timeline'],new['timeline']],'fps':fps,'camera':spec['camera'],
            'shared_objects':len(seen),'shared_meshes':sum(k.startswith('mesh:') for k in seen),'actors':cast,'props':props,'new_hidden_body_markers':[k for k in extras if k not in legacy_points and k not in late_keys],
            'late_entry_cast':late_cast, 'late_entry_hidden_objects':sorted(late_keys),
            'cached_contact_points':len(legacy_errors),'max_contact_error_m':max(legacy_errors,default=0),
            'limits':limits,'maximum_measured':peaks,'video_evidence':evidence,'issues':issues,
            **({'return_alignment': return_match} if return_match else {})}


def required_file(plan,base):
    from proxy_space import read
    base=Path(base);declared=plan.get('director_contract',{}).get('shot_join')
    root=next((p for p in (base,*base.parents) if (p/'project.json').is_file()),None)
    policy=read(root/'project.json').get('previs',{}).get('join_policy',{}) if root else {}
    shot=plan.get('shot_id');registered=policy.get('records',{}).get(shot)
    if registered:
        file=(root/registered).resolve()
        if declared and (base/declared).resolve()!=file:raise ShotJoinError('导演稿与项目登记的接点不同')
        return file
    if declared:return (base/declared).resolve()
    if policy.get('storyboard') and shot:
        order=[r['id'] for r in read(root/policy['storyboard'])['rows']]
        if shot in order[1:]:
            from scene_openings import policy_for
            row = policy_for(plan,base)
            opening = row['new_scene'] if row else shot in policy.get('scene_breaks',[])
            if not opening:raise ShotJoinError('连续分镜缺少与上一镜的接点登记：'+shot)
    return None


def verify_plan(plan,base,expected_blend=None,blender=None,*,require_return_alignment=False):
    if base is None:return None
    file=required_file(plan,base)
    if not file:
        if require_return_alignment:
            raise ReturnAlignmentError('同场接续须登记从上一镜实际回片标定的白模开场。')
        return None
    from proxy_space import read
    root = next((p for p in (Path(base), *Path(base).parents) if (p / 'project.json').is_file()), Path(base))
    if not expected_blend:
        scene=plan.get('source_files',{}).get('scene')
        if not scene:raise ShotJoinError('缺少本镜的实际 Blender 源工程')
        expected_blend=(root/scene) if (root/scene).is_file() else Path(base)/scene
    spec = read(file)
    if spec['next']['shot']!=plan.get('shot_id'):raise ShotJoinError('接点对应的分镜号不符')
    if require_return_alignment:
        alignment = alignment_config(spec)
        if not alignment:
            raise ReturnAlignmentError('同场接续须按上一镜实际回片标注并核验本版白模开场。')
        preview = plan.get('source_files', {}).get('preview')
        candidates = ((Path(base) / preview).resolve(), (root / preview).resolve()) if preview else ()
        selected = (file.parent / spec['next']['previs_video']).resolve()
        if selected not in candidates:
            raise ReturnAlignmentError('通过标定的白模视频必须是当前导演稿使用的版本。')
        for ref in plan.get('references', []):
            provenance = ref.get('provenance') or {}
            if ref.get('kind') == 'video' and ref.get('role') == 'layout' and provenance.get('kind') == 'cast_blocking':
                source_preview = provenance.get('source_path') or ref.get('path')
                if (not source_preview or (Path(base) / source_preview).resolve() != selected
                        or provenance.get('source_sha256') not in (None, alignment.get('previs_sha256'))):
                    raise ReturnAlignmentError('画布所用走位白模与通过回片标定的预演版本不符。')
    result=measure(file,blender,expected_blend)
    require_pass(result)
    return result


def require_pass(result):
    if result.get('return_alignment', {}).get('status') == 'blocked':
        raise ReturnAlignmentError('；'.join(result['return_alignment']['issues']))
    if result['status']!='pass':raise ShotJoinError('；'.join(result['issues'][:10]))


def command(args):
    from shot_preflight import save_receipt
    out=Path(args.out).resolve()
    if out==Path(args.join).resolve() or out.suffix.lower()!='.json':raise ShotJoinError('接点回执须写入独立 JSON')
    result=measure(args.join,args.blender)
    save_receipt(out,result)
    require_pass(result)
    print(f"{result['previous']} → {result['next']}：{result['shared_objects']} 个接点对象，{len(result['actors'])} 名演员。")


if __name__=='__main__' and '--' in sys.argv:
    native_pair(sys.argv[sys.argv.index('--')+1:])
