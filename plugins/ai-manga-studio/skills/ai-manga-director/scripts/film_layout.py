"""Validate a film's shared Blender geography before deriving individual shots."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


PROXY_ROLE = ("静态白模编号图只示意空间、机位、接触部位和人物的位置。"
              "演员根据对手的反应自然处理步态、力度、停顿、呼吸和表情，避免逐帧模仿白模的关节运动。")
SCENERY_ROLE = ("编号参考图中的场景白模只作空间示意。保留地点的相对位置、尺度、通路、"
                "接触面、视线遮挡和连续运镜。最终场景由生成模型按照故事的环境与美术方向自行重新设计、渲染。"
                "可改变单个物体的轮廓、结构细节、材质、色彩和光影。舍弃白模的多面体、规则重复及简化外形。")


def describes_scenery_role(words):
    words=words.lower()
    return (any(w in words for w in ("场景白模","环境白模","set blockout"))
            and any(w in words for w in ("空间示意","空间关系","spatial reference"))
            and any(w in words for w in ("重新设计","自行设计","redesign"))
            and any(w in words for w in ("渲染","render")))


def describes_proxy_role(words):
    words=words.lower()
    return (any(w in words for w in ("blender","白模","占位人物","proxy"))
            and any(w in words for w in ("空间","机位","站位","走位","通道","blocking","staging"))
            and any(w in words for w in ("自然","真人","力度","呼吸","演员","actor"))
            and any(w in words for w in ("机械","僵硬","逐帧模仿","逐帧复制","不是演员表演模板",
                                          "关节运动","关节速度","避免照搬","rigid","mechanical")))


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def receipt(path):
    return path.with_suffix(".verified.json")


def path_for_plan(plan,base):
    ref=plan.get("film_layout")
    if ref:
        return (Path(base)/ref).resolve()
    if len({r["scene"] for r in plan["shots"]})>1:
        raise ValueError("全片开拍前，请在拍摄本 film_layout 关联覆盖全部场景和占位表演的 Blender 母版索引")
    return None


def path_for_shot(base,spec):
    if spec.get("film_layout"):
        return (base/spec["film_layout"]).resolve()
    for directory in (base,*base.parents):
        project=directory/"project.json"
        if project.is_file():
            ref=read(project).get("film_layout")
            return (directory/ref).resolve() if ref else None
    return None


def check_plan(plan,layout):
    rows=layout["shots"]
    if "continuity_spans" in plan and plan["continuity_spans"] != layout.get("continuity_spans", []):
        raise ValueError("全片索引须保留拍摄本登记的画外连续时段和物理限值")
    by_id={row["id"]:row for row in rows}
    expected=[s["id"] for s in plan["shots"]]
    expected_ids=set(expected)
    if len(by_id)!=len(rows) or [r["id"] for r in rows if r["id"] in expected_ids]!=expected:
        raise ValueError("全片白模镜头须覆盖拍摄本，并按剧本顺序排列")
    if layout["fps"]!=plan["fps"]:
        raise ValueError("全片预演与拍摄本帧率不一致")
    frame=layout["frame_start"]
    for row in rows:
        a,b=row["frames"]
        if (a!=frame or b<a or not row["sets"] or not set(row["sets"])<=layout["sets"].keys()
                or not set(row.get("visible_background_ids", ()))<=row.get("background_cast", {}).keys()):
            raise ValueError(f"{row['id']} 的帧段或布景关联不完整")
        frame=b+1
    if frame-1!=layout["frame_end"]:
        raise ValueError("全片时间线缺少末段")
    for s in plan["shots"]:
        row=by_id[s["id"]];a,b=row["frames"]
        if (b-a+1!=round(s["seconds"]*plan["fps"]) or s["scene"]!=row["scene"]
                or not set(s["cast"])<=row["proxy_cast"].keys()
                or not set(s.get("background_cast", ()))<=row.get("background_cast", {}).keys()
                or ("source_ids" in s and s["source_ids"]!=row.get("source_ids"))):
            raise ValueError(f"{s['id']} 的时长、场号、演员或原分镜与全片白模不符")


def validate(path,plan=None):
    layout=read(path)
    proof=read(receipt(path))
    if plan is None and proof.get("shooting_plan"):
        plan=read(path.parent/proof["shooting_plan"])
    if plan is not None:check_plan(plan,layout)
    declared = [(span["actor"], span["shots"]) for span in layout.get("continuity_spans", [])]
    checked = [(span["actor"], span["shots"]) for span in proof.get("continuity_spans", [])]
    if declared != checked:
        raise ValueError("当前母版尚未逐帧核验画外连续时段，请重新运行 film-layout")
    from film_path_physics import check_body_receipt
    for span in proof.get("continuity_spans", []):
        lo, hi = span["frames"]
        check_body_receipt(span.get("body_presence", {}), hi - lo + 1, span["actor"])
    if (proof["layout_sha256"]!=digest(path) or proof["blend_sha256"]!=digest(path.parent/layout["blend"])
            or proof["blend_sha256"]!=layout["blend_sha256"] or proof["revision"]!=layout["revision"]):
        raise ValueError("母版或索引已修改，请从当前 Blender 工程重新核验机位与占位表演")
    return layout


def shot_evidence(path,stages,prompt,expected=None):
    layout=validate(path)
    source=stages.get("film_source",{})
    if not source or (expected and source.get("shot")!=expected):
        raise ValueError("单镜预演帧表须注明派生自全片母版的镜号、摄影机和指纹")
    row=next((r for r in layout["shots"] if r["id"]==source.get("shot")),None)
    if not row or source.get("blend_sha256")!=layout["blend_sha256"] or source.get("camera")!=row["camera"]:
        raise ValueError("逐镜预演与全片母版的镜号、版本或摄影机不符")
    if not describes_proxy_role(prompt):
        raise ValueError("请在实际导演稿的素材职责中写明白模示意范围与真人表演职责，再按模型上限核对")
    if not describes_scenery_role(prompt):
        raise ValueError("实际提交词须写清场景白模的空间示意作用，并把最终环境的设计和渲染交给生成模型")
    return {"shot":row["id"],"camera":row["camera"],"revision":layout["revision"],
            "blend_sha256":layout["blend_sha256"]}


def native(path,out):
    # Runs in Blender with the actual file opened, not against an inferred shot list.
    import bpy
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from film_preproduction import native_support, native_seating
    from film_path_physics import native_cutaways
    layout=read(path);scene=bpy.data.scenes[layout["scene"]]
    if (scene.get("film_layout_revision")!=layout["revision"] or
            (scene.frame_start,scene.frame_end)!=(layout["frame_start"],layout["frame_end"]) or
            scene.render.fps/scene.render.fps_base!=layout["fps"]):
        raise ValueError("Blender 场景的版本、帧率或时间范围不符")
    bindings={m.frame:m.camera.name for m in scene.timeline_markers if m.camera}
    if bindings!={r["frames"][0]:r["camera"] for r in layout["shots"]}:
        raise ValueError("实际时间线的切点或摄影机与索引不符")
    sets={k:bpy.data.collections[v] for k,v in layout["sets"].items()}
    visible_sets=set(scene.collection.children_recursive)
    if any(c not in visible_sets or not any(o.type=="MESH" for o in c.all_objects) for c in sets.values()):
        raise ValueError("布景集合没有可用的场景模型")
    tour_name=layout.get("walkthrough_scene")
    if tour_name:
        tour=bpy.data.scenes[tour_name]
        if (not set(sets.values())<=set(tour.collection.children_recursive)
                or not tour.camera or tour.camera.name!=layout["walkthrough_camera"]):
            raise ValueError("连续勘景没有复用整部电影的实际布景或摄影机")
    def moves(root,start,end):
        for obj in (root,*root.children_recursive):
            anim=obj.animation_data
            if not anim or not anim.action:continue
            for layer in anim.action.layers:
                for strip in layer.strips:
                    bag=strip.channelbag(anim.action_slot)
                    if not bag:continue
                    for fc in bag.fcurves:
                        val=fc.evaluate(start)
                        if any(start<k.co.x<=end and abs(k.co.y-val)>1e-4 for k in fc.keyframe_points):
                            return True
        return False
    for row in layout["shots"]:
        cast=[scene.objects[name] for name in row["proxy_cast"].values()]
        if cast and not any(moves(root,*row["frames"]) for root in cast):
            raise ValueError(f"{row['id']} 只有静止站位，请补上本镜占位表演")
        extras=row.get("background_cast", {})
        if len(set(extras.values()))!=len(extras) or set(extras.values()) & set(row["proxy_cast"].values()):
            raise ValueError(f"{row['id']} 的每个群演编号都要绑定不同的演员")
        for code,name in extras.items():
            if not scene.objects.get(name) or not moves(scene.objects[name],*row["frames"]):
                raise ValueError(f"{row['id']} 的群演 {code} 缺少本镜的实际表演")
    contacts={}
    for row in (r for r in layout["shots"] if r.get("support_contacts")):
        native_support(scene,row)
        contacts[row["id"]]=row["support_contacts"]
    out.write_text(json.dumps({"revision":layout["revision"],"scene":scene.name,"sets":len(sets),"support_contacts":contacts,
                   "seating":native_seating(scene,layout,path),
                   "camera_ranges":len(bindings),"frames":scene.frame_end-scene.frame_start+1,
                   "continuity_spans":native_cutaways(scene,layout),
                   "walkthrough_scene":tour_name,"layout_sha256":digest(path),
                   "blend_sha256":digest(bpy.data.filepath)},ensure_ascii=False,indent=2),"utf-8")


def command(args):
    from shot_preflight import save_receipt
    plan_path=Path(args.plan).resolve();plan=read(plan_path)
    path=path_for_plan(plan,plan_path.parent)
    if path is None:raise ValueError("请先在拍摄本登记 film_layout")
    layout=read(path);check_plan(plan,layout)
    blend=(path.parent/layout["blend"]).resolve()
    exe=args.blender or shutil.which("blender")
    if not exe:raise ValueError("请用 --blender 指定本机 Blender")
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/"inventory.json"
        subprocess.run([str(exe),"--background","--factory-startup","--disable-autoexec",str(blend),
                        "--python-exit-code","1","--python",str(Path(__file__).resolve()),
                        "--",str(path),str(out)],check=True)
        proof=read(out)
    if layout["blend_sha256"]!=proof["blend_sha256"]:raise ValueError("索引未记录当前母版的文件指纹")
    proof["shooting_plan"]=Path(os.path.relpath(plan_path,path.parent)).as_posix()
    save_receipt(receipt(path),proof)
    print(f"{proof['sets']} sets, {proof['camera_ranges']} camera ranges, {proof['frames']} frames")


if __name__=="__main__":
    layout_arg,output_arg=sys.argv[sys.argv.index("--")+1:]
    native(Path(layout_arg),Path(output_arg))
