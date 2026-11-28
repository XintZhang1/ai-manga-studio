"""Audit a Windows recycle manifest, protected originals and active production inputs."""
import re
import struct
from pathlib import Path

from director_contract import digest, project_context
from film_layout import read


class RetirementError(ValueError):
    rule="FILES.RETIRED"


def inside(root, name):
    path=(root/name).resolve()
    if path==root or not path.is_relative_to(root):
        raise RetirementError(f"回收记录超出项目目录：{name}")
    return path


def bin_records(folder, originals):
    records={}
    for metadata in folder.rglob("$I*"):
        if not metadata.is_file():continue
        data=metadata.read_bytes()
        if len(data)<28:continue
        version,size,_=struct.unpack_from("<QQQ",data)
        if version not in (1,2):continue
        offset=24 if version==1 else 28
        length=len(data) if version==1 else offset+struct.unpack_from("<I",data,24)[0]*2
        if length>len(data):continue
        original=Path(data[offset:length].decode("utf-16-le",errors="replace").split("\0",1)[0])
        if original not in originals:continue
        payload=metadata.with_name("$R"+metadata.name[2:])
        if payload.is_file() and payload.stat().st_size==size:
            records.setdefault(original,set()).add(digest(payload))
    return records


def verify(root, manifest, active=(), bin_dir=None, bound_hashes=()):
    root=Path(root).resolve(strict=True)
    if manifest.get("mechanism")!="Windows Recycle Bin" or not isinstance(manifest.get("files"),list):
        raise RetirementError("缺少 Windows 回收站操作清单。")
    protected=[inside(root,n) for n in ("台本","人物图","story","characters",*manifest.get("protected_paths",[]))]
    for item in manifest.get("preserved",[]):
        file=inside(root,item["relative"])
        if not file.is_file() or digest(file)!=item["sha256"]:
            raise RetirementError("保留的台本或人物原图缺失或已变更："+str(file))
        protected.append(file)
    retired={}
    for row in manifest["files"]:
        path=inside(root,row["relative"]); checksum=row["sha256"]
        if (Path(row["relative"]).is_absolute() or Path(row["full"]).resolve()!=path or
                not re.fullmatch("[0-9a-f]{64}",checksum) or type(row["bytes"]) is not int or row["bytes"]<0 or
                row.get("status")!="sent_to_recycle_bin" or any(path.is_relative_to(k) for k in protected)):
            raise RetirementError("回收路径、方式或保护范围不符："+str(path))
        if path.is_file() and digest(path)==checksum:
            raise RetirementError("旧文件仍在工作区："+str(path))
        retired.setdefault(path,set()).add(checksum)
    hashes=set().union(*retired.values()) if retired else set()
    if hashes.intersection(bound_hashes):raise RetirementError("画布当前挂载的素材指纹与回收内容相同。")
    sources={Path(p).resolve(strict=True) for p in active}
    sources.update((root/n).resolve(strict=True) for n in manifest.get("active_inputs",[]))
    for file in sources:
        if digest(file) in hashes:
            raise RetirementError("在用素材复用了回收文件的内容："+str(file))
    if bin_dir is not None:
        actual=bin_records(Path(bin_dir).resolve(strict=True),retired)
        for path,checksums in retired.items():
            if not checksums<=actual.get(path,set()):
                raise RetirementError("回收站中的原路径、字节数或散列无法与操作清单对应："+str(path))
    return {"status":"pass","retired":len(hashes),"protected":len(manifest.get("preserved",[])),
            "active_inputs":len(sources),"recycle_payload_checked":bin_dir is not None}


def for_plan(plan, base):
    project,root=project_context(base)
    entry=project.get("local_retirement")
    if not entry:return None
    base=Path(base)
    active=[base/r["path"] for r in plan.get("references",[]) if r.get("path")]
    for name in (plan.get("source_files") or {}).values():
        if isinstance(name,str):
            path=Path(name.partition("#")[0])
            active.append(root/path if (root/path).is_file() else base/path)
    images=(plan.get("director_contract",{}).get("white_model") or {}).get("image_sources",{})
    bound={r.get("sha256") for r in [*plan.get("references",[]),*images.values()]}
    return verify(root,read(root/entry),active,bound_hashes=bound)


def command(args):
    from shot_preflight import save_receipt
    manifest=Path(args.manifest).resolve(strict=True)
    out=Path(args.out).resolve()
    if out==manifest:raise ValueError("请将回执写到独立文件。")
    try:
        result=verify(Path(args.project),read(manifest),bin_dir=args.recycle_bin)
    except (ValueError,KeyError,OSError) as exc:
        save_receipt(out,{"status":"blocked","rule":RetirementError.rule,"reason":str(exc)})
        raise
    save_receipt(out,result)
    print("已核对",result["retired"],"项旧素材")
