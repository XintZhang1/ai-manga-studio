"""Render every camera cut of a verified Blender film, retaining resumable scene parts."""
import concurrent.futures
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import film_layout


def save(path, value):
    tmp=path.with_suffix(path.suffix+".writing")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    os.replace(tmp,path)


def native(layout_path, output, begin, end):
    import bpy
    config=film_layout.read(layout_path)
    scene=bpy.data.scenes[config["scene"]]
    bpy.context.window.scene=scene
    cuts={r["frames"][0]:r["camera"] for r in config["shots"] if begin<=r["frames"][0]<=end}
    seen={}
    def remember(sc,*_):
        if sc==scene and sc.frame_current in cuts and sc.camera:
            seen[sc.frame_current]=sc.camera.name
    bpy.app.handlers.frame_change_post.append(remember)
    scene.frame_start,scene.frame_end,scene.frame_step=begin,end,1
    scene.render.resolution_percentage=100
    scene.render.use_sequencer=scene.render.use_compositing=scene.render.use_stamp=False
    scene.render.engine="BLENDER_WORKBENCH"
    scene.display.render_aa="FXAA"
    fmt=scene.render.image_settings
    if hasattr(fmt,"media_type"): fmt.media_type="VIDEO"
    fmt.file_format="FFMPEG"
    scene.render.ffmpeg.format="MPEG4";scene.render.ffmpeg.codec="H264"
    scene.render.ffmpeg.constant_rate_factor="HIGH";scene.render.ffmpeg.ffmpeg_preset="REALTIME"
    scene.render.ffmpeg.audio_codec="NONE";scene.render.filepath=str(output)
    # Keep named camera switches, including several successive shots using the same camera.
    scene.frame_set(begin);remember(scene)
    bpy.ops.render.render(animation=True,scene=scene.name)
    if seen!=cuts:
        raise ValueError("实际渲染摄影机与拍摄本不符："+str(set(cuts.items())-set(seen.items())))
    save(output.with_suffix(".json"),dict(frames=[begin,end],cameras=sorted(seen.items()),
         blend_sha256=film_layout.digest(bpy.data.filepath),sha256=film_layout.digest(output)))


def command(args):
    from film_preproduction import video_shape
    master=Path(args.layout).resolve(strict=True);layout=film_layout.validate(master)
    dest=Path(args.out).resolve()
    if dest.suffix.lower()!=".mp4": raise ValueError("请使用 MP4 接收全片预演")
    receipt=master.with_suffix(".previs.json")
    if dest.exists():
        from film_preproduction import whole_movie
        if receipt.is_file() and (receipt.parent/film_layout.read(receipt)["file"]).resolve()==dest and whole_movie(master):
            print(dest);return
        raise ValueError("目标已有其他版本的预演")
    blender=args.blender or shutil.which("blender");ff=args.ffmpeg or shutil.which("ffmpeg")
    if not blender or not ff: raise ValueError("请指定本机 Blender 和 FFmpeg")
    lh=film_layout.digest(master);bh=layout["blend_sha256"]
    temp=Path(args.work).resolve() if args.work else Path(tempfile.gettempdir())/"ai-manga-previs"/lh
    temp.mkdir(parents=True,exist_ok=True)
    groups=[list(values) for _,values in itertools.groupby(layout["shots"],key=lambda v:v["scene"])]
    def part(entry):
        index,rows=entry;first,last=rows[0]["frames"][0],rows[-1]["frames"][1]
        target=temp/f"scene_{index:03d}.mp4";note=target.with_suffix(".json")
        expected=[[r["frames"][0],r["camera"]] for r in rows]
        def valid():
            if not target.is_file() or not note.is_file():return False
            data=film_layout.read(note)
            return (data.get("frames")==[first,last] and data.get("cameras")==expected and
                    data.get("blend_sha256")==bh and data.get("sha256")==film_layout.digest(target) and
                    video_shape(target)[2:]==(layout["fps"],last-first+1))
        if not valid():
            with target.with_suffix(".log").open("w",encoding="utf8") as log:
                subprocess.run([blender,"-b","-t",str(args.threads),"--factory-startup","--disable-autoexec",
                    str(master.parent/layout["blend"]),"--python-exit-code","1","--python",str(Path(__file__).resolve()),
                    "--",str(master),str(target),str(first),str(last)],stdout=log,stderr=subprocess.STDOUT,check=True)
            if not valid():raise ValueError("渲染分场与原机位不符："+rows[0]["scene"])
        print("已核对",rows[0]["scene"],first,last,flush=True)
        return target
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,args.jobs)) as pool:
        movies=list(pool.map(part,enumerate(groups,1)))
    def quote(p):return "'"+p.as_posix().replace("'","'\\''")+"'"
    order=temp/"assembly.txt";order.write_text("".join("file "+quote(v)+"\n" for v in movies),encoding="utf8")
    dest.parent.mkdir(parents=True,exist_ok=True)
    out=dest.with_name(dest.stem+".building.mp4")
    subprocess.run([ff,"-y","-hide_banner","-loglevel","error","-f","concat","-safe","0","-i",str(order),
                    "-c","copy","-movflags","+faststart",str(out)],check=True)
    w,h,rate,frames=video_shape(out)
    if (w,h) not in {(1280,720),(720,1280)} or rate!=layout["fps"] or frames!=layout["frame_end"]-layout["frame_start"]+1:
        raise ValueError("导出的全片时长、帧率或分辨率与母版不符")
    os.replace(out,dest)
    save(receipt,{"format":"film-previs-v1","file":os.path.relpath(dest,master.parent),"layout_sha256":lh,
         "blend_sha256":bh,"sha256":film_layout.digest(dest),"frames":frames,"fps":float(rate),
         "cuts":[[r["id"],*r["frames"],r["camera"]] for r in layout["shots"]]})
    print("全片预演",dest,frames,flush=True)


if __name__=="__main__":
    layout,out,a,b=sys.argv[sys.argv.index("--")+1:]
    native(Path(layout),Path(out),int(a),int(b))
