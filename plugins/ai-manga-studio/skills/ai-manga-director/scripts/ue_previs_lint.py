"""UE physical-blocking backend. Run the editor probe or verify its version-bound observations."""
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import uuid
from fractions import Fraction
from pathlib import Path

RULE="SET.PHYSICAL_BLOCKING"
SCHEMA="ai-manga-ue-observations-v2"


def digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as src:
        for buf in iter(lambda:src.read(1024*1024),b""):h.update(buf)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def fingerprint(spec):
    keys=("map","sequence","fps","start","end","checks","shot_id","physics")
    return hashlib.sha256(json.dumps({k:spec.get(k) for k in keys},sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def vector(value):
    if not isinstance(value,list) or len(value)!=3 or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):
        raise ValueError("UE 返回了无效坐标")
    return value


def number(v):
    if type(v) not in (int,float) or not math.isfinite(v) or v<0:raise ValueError("UE lint 容差须为非负有限数")
    return v


def evaluate(spec,record,project):
    issues=[];measured=[]
    start,end,fps=spec["start"],spec["end"],spec["fps"]
    if any(type(x) is not int for x in (start,end,fps)) or fps<=0 or end<=start:raise ValueError("镜头帧区间或帧率无效")
    if Fraction(end-start,fps)>=10:issues.append("单镜必须短于 10 秒")
    if record.get("schema")!=SCHEMA or record.get("request_sha256")!=fingerprint(spec):raise ValueError("缺少与当前检查条件对应的 UE 原生记录")
    if record.get("project")!=str(project.resolve()) or record.get("map")!=spec["map"] or record.get("sequence")!=spec["sequence"]:raise ValueError("记录的工程、关卡或序列不匹配")
    if not record.get("engine_version") or record.get("display_rate")!=[fps,1]:raise ValueError("UE 编辑器或序列帧率未核实")
    if record.get("probe_sha256")!=digest(Path(__file__).with_name("ue_editor_probe.py")):raise ValueError("UE 采样器已经改变，请重新调度编辑器")
    actual=record.get("physics",{})
    for setting,value in spec.get("physics",{}).items():
        observed=actual.get(setting)
        if type(value) is bool:
            matched=observed is value
        else:
            matched=type(observed) in (int,float) and type(value) in (int,float) and math.isclose(observed,value,rel_tol=1e-5,abs_tol=1e-7)
        if not matched:issues.append("UE 运行时物理参数不匹配 "+setting)
    assets=record.get("assets",{})
    required={str(project.resolve()),*(str(p.resolve()) for p in (project.parent/"Config").glob("Default*.ini"))}
    for key,ext in (("map",".umap"),("sequence",".uasset")):
        path=spec[key].split(".",1)[0]
        if not path.startswith("/Game/") or ".." in path.split("/"):raise ValueError("预演关卡和序列应为工程内原生资产")
        required.add(str((project.parent/"Content"/(path[6:]+ext)).resolve()))
    if not required.issubset(assets) or any(not Path(p).is_file() or digest(p)!=h for p,h in assets.items()):
        raise ValueError("原生关卡、序列或其参与测量的资产已变动，请重新调度 UE")
    expected=list(range(start,end))
    if record.get("camera_frames")!=expected:issues.append("正式相机未逐帧求值")
    checks=spec.get("checks")
    if not isinstance(checks,list) or not checks:raise ValueError("缺少可执行的物理检查")
    ids=[c["id"] for c in checks]
    if len(set(ids))!=len(ids) or set(record.get("samples",{}))!=set(ids):raise ValueError("实测项目和请求不一致")
    for c in checks:
        rows=record["samples"][c["id"]];lo,hi=c.get("range",[start,end]);kind=c["kind"]
        if lo<start or hi>end or hi<=lo or [r.get("frame") for r in rows]!=list(range(lo,hi)):raise ValueError("实测帧缺失或越界 "+c["id"])
        row={"id":c["id"],"kind":kind,"frames":len(rows)}
        if kind in ("plant","surface"):
            distances=[];points=[]
            for r in rows:
                if r.get("hit_actor")!=c["surface"] or not r.get("blocking"):issues.append(f"{c['id']} F{r['frame']} 支撑面未命中");break
                pos,hit,nrm=map(vector,(r["point"],r["impact"],r["normal"]))
                if abs(math.sqrt(sum(v*v for v in nrm))-1)>.03:raise ValueError("无效的接触法线")
                distances.append(sum((a-b)*n for a,b,n in zip(pos,hit,nrm)))
                points.append(vector(r["support_local_point"]))
            if distances:
                row["min_gap_cm"]=min(distances);row["max_gap_cm"]=max(distances)
                if min(distances)<-number(c["max_penetration_cm"]) or max(distances)>number(c["max_gap_cm"]):issues.append(c["id"]+" 支撑间距越界")
            if kind=="plant" and points:
                # Measure drift relative to the support, including when riding a moving carriage.
                drift=max(math.dist(points[0],p) for p in points);row["max_drift_cm"]=drift
                if drift>number(c["max_slip_cm"]):issues.append(c["id"]+" 承重期间发生滑移")
        elif kind=="clear_segment":
            for r in rows:
                vector(r["from"]);vector(r["to"])
                if r.get("blocking") is not False:
                    issues.append(f"{c['id']} F{r['frame']} 肢段碰到 {r.get('hit_actor')}");break
        elif kind=="contact_pair":
            distances=[math.dist(vector(r["point"]),vector(r["partner_point"])) for r in rows]
            row["min_distance_cm"]=min(distances);row["max_distance_cm"]=max(distances)
            if min(distances)<number(c.get("min_cm",0)) or max(distances)>number(c["max_cm"]):
                issues.append(c["id"]+" 双方实际接触点间距越界")
        elif kind=="motion":
            pts=[vector(r["point"]) for r in rows];extent=max(math.dist(pts[0],p) for p in pts)
            row["excursion_cm"]=extent
            if "min_cm" not in c and "max_cm" not in c:raise ValueError("位移检查缺少阈值")
            if ("min_cm" in c and extent<number(c["min_cm"])) or ("max_cm" in c and extent>number(c["max_cm"])):issues.append(c["id"]+" 实际骨骼位移越界")
        elif kind=="ballistic":
            if len(rows)<5:raise ValueError("腾空区间至少需要五个连续采样帧")
            gravity=actual.get("world_gravity_z")
            if type(gravity) not in (int,float) or not math.isfinite(gravity) or gravity>=0:
                raise ValueError("缺少当前关卡实测向下重力")
            # Centred time on equally spaced frames makes the linear and quadratic terms orthogonal.
            heights=[vector(r["point"])[2] for r in rows]
            times=[(i-(len(rows)-1)/2)/fps for i in range(len(rows))]
            mean_height=sum(heights)/len(rows);mean_t2=sum(t*t for t in times)/len(rows)
            quadratic=[t*t-mean_t2 for t in times]
            velocity=sum(t*(z-mean_height) for t,z in zip(times,heights))/sum(t*t for t in times)
            half_accel=sum(q*(z-mean_height) for q,z in zip(quadratic,heights))/sum(q*q for q in quadratic)
            residual=max(abs(z-(mean_height+velocity*t+half_accel*q)) for z,t,q in zip(heights,times,quadratic))
            apex=max(heights)-max(heights[0],heights[-1])
            row.update(acceleration_z_cm_s2=2*half_accel,world_gravity_z_cm_s2=gravity,max_fit_error_cm=residual,apex_above_endpoints_cm=apex)
            if (abs(2*half_accel-gravity)>abs(gravity)*number(c["max_gravity_relative_error"])
                    or residual>number(c["max_fit_error_cm"]) or apex<number(c["min_apex_cm"])):
                issues.append(c["id"]+" 腾空弧线与关卡重力不符")
        elif kind=="support_span":
            distances=[]
            for r in rows:
                p,left,right=map(vector,(r["point"],r["left"],r["right"]))
                dx,dy=right[0]-left[0],right[1]-left[1]
                denom=dx*dx+dy*dy
                if denom<.01:raise ValueError("左右承重点重合 "+c["id"])
                t=min(1.,max(0.,((p[0]-left[0])*dx+(p[1]-left[1])*dy)/denom))
                distances.append(math.hypot(p[0]-left[0]-t*dx,p[1]-left[1]-t*dy))
            row["max_horizontal_distance_cm"]=max(distances)
            if max(distances)>number(c["max_horizontal_cm"]):issues.append(c["id"]+" 稳定承重时髋部投影越出双脚范围")
        else:raise ValueError("未识别的 UE 检查 "+str(kind))
        measured.append(row)
    return {"rule":RULE,"backend":"unreal","status":"blocked" if issues else "pass","issues":issues,"measurements":measured,
            "engine_version":record["engine_version"],"physics":actual,"evaluated_frames":len(record["camera_frames"]),"evaluation":"sequencer_and_collision_queries"}


def probe_video(path,ffprobe,count_frames=False):
    options=["-count_frames"] if count_frames else []
    raw=subprocess.check_output([ffprobe,"-v","error",*options,"-show_streams","-show_format","-of","json",str(path)])
    data=json.loads(raw)
    streams=[s for s in data["streams"] if s.get("codec_type")=="video" and not s.get("disposition",{}).get("attached_pic")]
    if not streams:raise ValueError(path.name+" 没有视频流")
    return data.get("format",{}),streams


def media_budget(refs,base,ffprobe):
    roles=("previous_return","depth_mocap","ue_previs");secs={};hashes=set()
    for role in roles:
        p=(base/refs[role]).resolve(strict=True);h=digest(p)
        if h in hashes:raise ValueError("三路视频需要各自实际来源")
        hashes.add(h)
        fmt,streams=probe_video(p,ffprobe)
        values=[]
        for stream in streams:
            if stream.get("duration_ts") not in (None,"N/A") and stream.get("time_base"):values.append(int(stream["duration_ts"])*Fraction(stream["time_base"]))
            elif stream.get("duration") not in (None,"N/A"):values.append(Fraction(stream["duration"]))
        if fmt.get("duration") not in (None,"N/A"):values.append(Fraction(fmt["duration"]))
        if not values or max(values)<=0:raise ValueError(role+" 无法实测媒体时长")
        secs[role]=max(values)
    if sum(secs.values())>30 or any(x>=10 for x in secs.values()):raise ValueError("参考视频超出单路或总时长")
    return {k:float(v) for k,v in secs.items()}


def inspect(plan,base):
    try:
        spec=plan["ue_previs"];base=Path(base);project=(base/spec["project"]).resolve(strict=True)
        record=read(base/spec["receipt"])
        result=evaluate(spec,record,project)
        if spec.get("reference_files") is not None:
            result["reference_seconds"]=media_budget(spec["reference_files"],base,spec.get("ffprobe") or shutil.which("ffprobe") or "ffprobe")
        return result
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as exc:
        return {"rule":RULE,"backend":"unreal","status":"blocked","issues":[str(exc)],"measurements":[]}


def render_direction(plan,base):
    """Write acting and rendering direction for a take whose movement was reviewed at speed."""
    base=Path(base).resolve()
    spec=plan["ue_previs"]
    direction=plan["ue_generation_direction"]
    review=direction.get("motion_review") or {}
    if review.get("verdict")!="accepted":
        raise ValueError("这版 UE 动作仍待原速审片")
    report=inspect(plan,base)
    if report["status"]!="pass":raise ValueError(" / ".join(report["issues"]))
    preview=(base/review["video"]).resolve(strict=True)
    if digest(preview)!=review.get("video_sha256") or digest(base/spec["receipt"])!=review.get("receipt_sha256"):
        raise ValueError("审看的影片或对应原生记录已改变")
    _,streams=probe_video(preview,spec.get("ffprobe") or shutil.which("ffprobe") or "ffprobe",True)
    stream=streams[0]
    if Fraction(stream["avg_frame_rate"])!=spec["fps"] or int(stream["nb_read_frames"])!=spec["end"]-spec["start"]:
        raise ValueError("已审影片与原生镜头的帧率或帧数不符")
    refs=spec.get("reference_files") or {}
    if refs and preview!=(base/refs["ue_previs"]).resolve(strict=True):
        raise ValueError("送拍 UE 视频须与已审版本一致")
    fields=[]
    for key in ("rendering","acting","dialogue","sound"):
        value=direction.get(key,"")
        if not isinstance(value,str) or (key in ("rendering","acting") and not value.strip()):
            raise ValueError("请写明本镜的画面质感和人物表演")
        if value.strip():fields.append(value.strip())
    return "\n".join(["沿用本镜 UE 预演的机位、走位、接触和动作时机。",*fields])+"\n"


def dispatch(spec,base,editor):
    project=(base/spec["project"]).resolve(strict=True);editor=Path(editor).resolve(strict=True)
    if project.suffix.lower()!=".uproject" or editor.stem.lower() not in ("unrealeditor","unrealeditor-cmd"):
        raise ValueError("需提供 UE 编辑器和 .uproject 的实际路径")
    with tempfile.TemporaryDirectory(prefix="ai-manga-ue-") as folder:
        root=Path(folder);nonce=uuid.uuid4().hex;request=root/"request.json";out=root/"native.json"
        req={**spec,"nonce":nonce,"request_sha256":fingerprint(spec),"project":str(project),"output":str(out)}
        request.write_text(json.dumps(req,ensure_ascii=False),encoding="utf-8")
        env={**os.environ,"AI_MANGA_UE_REQUEST":str(request)}
        script=Path(__file__).with_name("ue_editor_probe.py")
        with (root/"session.log").open("wb") as log:
            run=subprocess.run([str(editor),str(project),"-ExecutePythonScript="+str(script),"-NoSplash","-Unattended","-NoSound","-NoSourceControl"],env=env,stdout=log,stderr=subprocess.STDOUT)
        if not out.exists():raise ValueError("UE 未返回本轮采样，退出码 "+str(run.returncode))
        record=read(out)
        if run.returncode or record.get("error") or record.get("nonce")!=nonce:raise ValueError("UE 采样失败 "+str(record.get("error",run.returncode)))
        return record


def command(args):
    plan_path=Path(args.plan).resolve(strict=True);base=plan_path.parent;plan=read(plan_path);spec=plan["ue_previs"]
    output=Path(args.out).resolve();receipt=(base/spec["receipt"]).resolve()
    if len({plan_path,output,receipt})!=3:raise ValueError("请求、原生记录与结果需要独立路径")
    if args.editor:
        record=dispatch(spec,base,args.editor)
        receipt.parent.mkdir(parents=True,exist_ok=True)
        temp=receipt.with_name(receipt.name+"."+uuid.uuid4().hex+".tmp")
        temp.write_text(json.dumps(record,ensure_ascii=False),encoding="utf-8");os.replace(temp,receipt)
    report=inspect(plan,base);output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    if report["status"]!="pass":raise ValueError(" / ".join(report["issues"]))
    print("pass")
