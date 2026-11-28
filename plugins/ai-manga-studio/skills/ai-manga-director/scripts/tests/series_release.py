"""Offline release regressions with the real accepted manuscript, geometry and canvas readback."""
import argparse
from copy import deepcopy
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import acting_evidence, canvas_cleanup, film_routes, local_retirement, previs_authority
import production_lint, proxy_prompt, series_review, shot_preflight
from director_contract import digest, render_prompt
from shot_preflight import save_receipt
from series_review import read


def replay(root):
    cases=[]
    def good(name,condition):
        if not condition:raise AssertionError(name)
        cases.append({"case":name,"observed":"pass"})
    def bad(name,expected,fn):
        try:fn()
        except (KeyError,ValueError,OSError) as exc:
            if expected not in str(exc):raise AssertionError(f"{name} 命中其他原因 {exc}") from exc
            cases.append({"case":name,"observed":"blocked","reason":str(exc)})
        else:raise AssertionError("应当拦截 "+name)
    base=root/"shots"
    plan=read(base/"L01_表演导演稿_v08.json")
    live=read(base/"L01_表演扩写_v08/画布草稿回读.json")
    actual=live["node"]["data"]["params"]["prompt"]
    g=proxy_prompt.load_geometry(plan,base)
    white=plan["director_contract"]["white_model"]
    audit=proxy_prompt.audit(plan,base,live,actual)
    good("定稿和真实节点的摄影、表演、编号及对图均通过",len(audit)==4 and all(r["status"]=="pass" for r in audit.values()))
    for label,where,cmd in (("摄影段重复运镜","style","镜头迅速推进。"),("动作中藏入第二个构图","actor","切到门前两人的近景。"),
                            ("地标提示另起机位","cue","镜头切换到两人。"),("以素材职责指挥变焦","ref","变焦至85毫米。"),
                            ("摄影段夹入世界坐标","style","机位坐标 (-26.0, 2.3, 8.0)。")):
        j=deepcopy(plan);v=j["director_contract"]["white_model"]
        if where=="style":v["take_style"]+=cmd
        if where=="actor":v["performance_windows"][1]["actors"]["E04"]+=cmd
        if where=="cue":v["performance_windows"][1]["cues"][0]["text"]+=cmd
        if where=="ref":j["references"][0]["purpose"]+=cmd
        bad(label,"另行安排",lambda:previs_authority.verify(j,render_prompt(j)))
    bad("正文额外多一行摄影安排","摄影段",lambda:previs_authority.verify(plan,actual.replace("【素材与占位】","此处重新安排摄影。\n【素材与占位】")))
    def mutate(label,message,change):
        j=deepcopy(plan);v=j["director_contract"]["white_model"];change(j,v,v["acting_evidence"])
        bad(label,message,lambda:acting_evidence.verify(j,g,required=True))
    mutate("漏掉一位群演的一拍","漏写",lambda j,v,k:k["actor_details"].pop(0))
    mutate("把表演依据挂到其他人","原句",lambda j,v,k:k["actor_details"][0]["details"].update(contact="右掌根贴着布底"))
    def vague(j,v,k):
        v["performance_windows"][0]["actors"]["E01"]="眼神自然，表演细腻。"
        k["actor_details"][0]["details"]={"gaze":"眼神自然","gesture":"表演细腻"}
    mutate("只剩情绪形容词","空泛",vague)
    def early(j,v,k):
        win=v["performance_windows"][4];win["actors"]["C08"]=win["actors"]["C08"].replace("F172","F170")
        next(x for x in k["timed_objects"] if x["mesh"]=="P09")["frame"]=170
    mutate("侍女已露面，托布提前两帧","实际几何",early)
    def swap(j,v,k):
        x=next(x for x in k["timed_objects"] if x["mesh"]=="C08.02");x["mesh"]="P09"
    mutate("将前臂入画误记为布再次入画","实际几何",swap)
    mutate("动作漏记持物的入画依据","缺失",lambda j,v,k:k["timed_objects"].pop())
    mutate("两人反应顺序倒置","时间顺序",lambda j,v,k:k["beats"][0].update(trigger=k["beats"][0]["settle"]))
    mutate("擅自加长尾部留拍","留拍长度",lambda j,v,k:k["tail_hold"].update(frames=9))
    mutate("分段编辑破坏持物状态","接续状态",lambda j,v,k:j["segments"][1]["entry_state"].update(fixture="changed"))
    bad("同镜挂两张衔接截图","最多带一张",lambda:series_review.endpoint_images({"references":[{"kind":"image","role":"endpoint"}]*2},base))
    bad("送拍挂了审片九宫格","审片多格",lambda:series_review.endpoint_images({"references":[{"kind":"image","provenance":{"kind":"review_grid"}}]},base))
    changed=deepcopy(live);changed["node"]["data"]["params"]["settings"]["resolution"]="1080p"
    bad("实际节点改成1080p","清晰度",lambda:series_review.settings(plan,changed))
    changed=deepcopy(live);changed["node"]["data"]["params"]["count"]=2
    bad("实际节点请求两条试镜","条数",lambda:series_review.settings(plan,changed))
    changed=deepcopy(live);items=changed["node"]["data"]["params"]["imageList"];items[0]["url"]=items[1]["url"]
    bad("正文正确但实际图片槽被换","换源",lambda:proxy_prompt.verify_image_slots(plan,changed,base,actual))
    new=deepcopy(plan);contract=new["director_contract"]
    former=contract.pop("appearance_retake")
    contract["white_model"]["simple_solids"]={k:former[k] for k in ("geometry_receipt","upload_receipt")}
    checked=film_routes.check_inputs(new,base,root/plan["source_files"]["preview"],live)
    good("新项目第一镜使用实测简体白模，无需虚构已弃用镜头",checked["verified_video_inputs"]==1)
    swapped=deepcopy(live);swapped["node"]["data"]["params"]["videoList"][0]["url"]="https://example.invalid/wrong.mp4"
    bad("保留同一资源标识却改视频原件","所指原件",lambda:film_routes.check_inputs(new,base,root/plan["source_files"]["preview"],swapped))
    reviewed=read(root/"returns/L01_v06.review.json")
    clip=(root/"returns"/reviewed["file"]).resolve(strict=True)
    good("已送过的实际影片能核回逐帧审片证据",series_review.return_evidence(root,"L01",clip).is_file())
    still=root/"returns"/reviewed["visual_review"]["continuity_frame"]
    endpoint={"kind":"image","id":"END","path":str(still),"sha256":digest(still),"provenance":{"kind":"return_endpoint","endpoint":"last","source_sha256":digest(clip),"source_path":str(clip)}}
    good("真实回片最后一帧逐像素核对",series_review.endpoint_images({"references":[endpoint]},base)[0]["frame"]==216)
    wrong=deepcopy(endpoint);wrong["provenance"]["endpoint"]="first"
    bad("把实际末帧标为首帧","实际端点",lambda:series_review.endpoint_images({"references":[wrong]},base))
    retired=read(root/"handoffs/L01_本地回收明细.json")
    good("历史回收清单核验",local_retirement.verify(root,retired)["retired"]>0)
    with TemporaryDirectory(prefix="ai-manga-series-test-") as work:
        project=Path(work); paths=plan["source_files"]
        # Only the temporary project's metadata, never linked source media, is written.
        def link(source,rel):
            dest=project/rel;dest.parent.mkdir(parents=True,exist_ok=True)
            try:os.link(source,dest)
            except OSError:shutil.copy2(source,dest)
        for directory in ("blender","shots","delivery","references","人物图","台本","returns"):
            for f in (root/directory).rglob("*"):
                if f.is_file() and "__pycache__" not in f.parts:link(f,f.relative_to(root))
        project_doc=read(root/"project.json")
        for k in ("series_review","shot_scope","canvas_retirement"):project_doc.pop(k,None)
        save_receipt(project/"project.json",project_doc)
        board=paths["storyboard"].split("#")[0]
        script=next((root/board).parent.glob("*.xlsx")).relative_to(root)
        series_review.setup(SimpleNamespace(project=project,script=str(script),storyboard=board,environment=paths["environment"]))
        config=read(project/"project.json")
        following=series_review.order_of(project/board)[1]
        at=project/"shots"
        good("正式剧集使用已登记共用布景，按分镜从第一镜开始",series_review.check(new,at,live)["ordinal"]==1)
        bad("L01未收到影片意见时提前制作L02","当前影片",lambda:series_review.check({**new,"shot_id":"L02"},at,live))
        other=deepcopy(live);other["projectId"]="another"
        bad("同名节点来自另一个项目","实际画布",lambda:series_review.check(new,at,other))
        ns=deepcopy(new);ns["source_files"]["environment"]=paths["scene"]
        bad("从另一栋场景工程开始当前镜","共用布景",lambda:series_review.check(ns,at,live))
        save_receipt(at/"release-plan.json",new)
        hashes={k:digest(project/paths[v]) for k,v in (("blend","scene"),("preview","preview"),("layout","previs_index"))}
        spec={"shot":"L01","seconds":plan["duration_seconds"],"fps":plan["fps"],"model":plan["model"],
              "director_plan":"shots/release-plan.json","blend":paths["scene"],"preview":paths["preview"],"layout":paths["previs_index"],
              "model_contract":"fixture-cap.json","review":{"artifacts":hashes,"status":"reviewed",
              **{k:"本地原件供确定性回归使用" for k in ("space","action","camera","join")}}}
        save_receipt(project/"fixture-cap.json",{"source":"offline test fixture","unit":"codepoints","model":plan["model"],"promptSchema":{"maxLength":9000}})
        try:
            shot_preflight.inspect(spec,project,actual,"L01",plan["model"],spec["seconds"],spec["fps"],node_readback=live)
        except production_lint.LintBlocked as exc:
            rules={r["id"]:r["status"] for r in exc.report["rules"]}
            for rule in ("PROMPT.ACTING_EVIDENCE","PROMPT.PREVIS_AUTHORITY","SERIES.REVIEW_ORDER","REF.WHITE_MATCH","SET.CAMERA_CLEARANCE"):
                good("正式送拍入口 "+rule,rules[rule]=="pass")
            good("逐镜模式整片白模不提前制作，缺失的人工审查继续阻断",rules["FILM.FULL_PREVIS"]=="not_applicable" and "unreviewed" in rules.values())
        else:raise AssertionError("未提供人工审片结论仍放行")
        db=project/"handoffs/feishu-review.sqlite3";db.parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(db)) as ledger, ledger:
            ledger.execute("CREATE TABLE review_delivery(shot TEXT,video TEXT,sha256 TEXT,sent_ms INTEGER,message_id TEXT)")
            ledger.execute("INSERT INTO review_delivery VALUES(?,?,?,?,?)",("L01",str(clip.relative_to(root)),digest(clip),1,"offline-review"))
        bad("发送后未回复又拍同一镜","已送审",lambda:series_review.check(new,at,live))
        evidence=dict(source="current_chat",role="user",subject="draft",shot="L01",sha256=digest(clip),review_message_id="offline-review",text="本测试仅认可导演稿")
        feedback=project/"test-feedback.json";save_receipt(feedback,evidence)
        args=SimpleNamespace(project=project,shot="L01",decision="approve",feedback=feedback,message_id=None)
        bad("仅赞成提示词不能解锁后镜","导演稿",lambda:series_review.record(args))
        evidence.update(subject="returned_video",text="测试样例：这版影片通过");save_receipt(feedback,evidence)
        series_review.record(args)
        good("隔离测试中本人同意当前影片后放行顺序",bool(series_review.receipts(config,project,following)[1]))
        with closing(sqlite3.connect(db)) as ledger, ledger:
            ledger.execute("INSERT INTO review_delivery VALUES(?,?,?,?,?)",("L01",str(clip.relative_to(root)),digest(clip),2,"offline-resend"))
        bad("旧回执不能批准新送审的消息","当前影片",lambda:series_review.receipts(config,project,following))
        original=project/"old.mp4";payload=b"retired-test";target_bin=project/"fixture-bin";target_bin.mkdir()
        body=target_bin/"$Rtest.mp4";body.write_bytes(payload);name=(str(original)+"\0").encode("utf-16-le")
        (target_bin/"$Itest.mp4").write_bytes(struct.pack("<QQQI",2,len(payload),0,len(name)//2)+name)
        manifest={"mechanism":"Windows Recycle Bin","files":[dict(relative=original.name,full=str(original),sha256=digest(body),bytes=len(payload),status="sent_to_recycle_bin")]}
        good("回收站路径、字节数与实际内容匹配",local_retirement.verify(project,manifest,bin_dir=target_bin)["recycle_payload_checked"])
        bad("改名后复用旧素材","复用",lambda:local_retirement.verify(project,manifest,active=[body]))
        manifest["files"][0].update(relative="人物图/portrait.png",full=str(project/"人物图/portrait.png"))
        bad("误把人物原图列入回收清单","保护范围",lambda:local_retirement.verify(project,manifest))
        graph={"projectId":"t","revision":"a","nodes":[{"id":"v-x","type":"video"},{"id":"script","type":"scriptV2","data":{"text":"剧本"}}],"edges":[]}
        save_receipt(project/"before.json",graph);save_receipt(project/"after.json",{**graph,"revision":"b","nodes":[graph["nodes"][1]]})
        cfg=dict(projectId="t",before="before.json",after="after.json",retire_all_videos=True,obsolete=[{"id":"v-x"}])
        good("清掉全部视频且保留原剧本",canvas_cleanup.verify(cfg,project)["status"]=="ready")
        save_receipt(project/"after.json",{**graph,"revision":"b"})
        bad("清理回读仍有视频节点","仍有视频节点",lambda:canvas_cleanup.verify(cfg,project))
    return {"status":"pass","cases":cases}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",type=Path,required=True);parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();report=replay(args.project.resolve(strict=True))
    save_receipt(args.out,report)
    print(len(report["cases"]),"个正式版回归案例符合预期")
