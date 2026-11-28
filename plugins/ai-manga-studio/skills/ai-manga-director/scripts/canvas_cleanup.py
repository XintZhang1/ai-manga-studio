"""Check a LibTV retirement against the project's before/after graph reads."""
from pathlib import Path

import film_layout


def graph(data, project):
    if data.get("projectId") != project:
        raise ValueError("画布回读来自另一个项目")
    revision = data.get("revision")
    revision = revision.get("token") if isinstance(revision, dict) else revision
    nodes, edges = data.get("nodes"), data.get("edges")
    if not revision or not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError("需要带版本、完整节点和连线的实际画布回读")
    return revision, {n["id"] for n in nodes}, {(e["source"], e["target"]) for e in edges}


def verify(plan, base, expected_project=None):
    if "canvases" in plan:
        inventory=film_layout.read(base/plan["project_inventory"])
        ids=set(plan["target_projects"])
        known={v.get("projectId") or v.get("id") for v in inventory["projects"]}
        rows=plan["canvases"]
        if not ids or not ids<=known or len(rows)!=len(ids) or {r["projectId"] for r in rows}!=ids:
            raise ValueError("清理范围与登记的各实际画布未逐一对应")
        checked=[verify({**r,"retire_all_videos":True},base,r["projectId"]) for r in rows]
        return {"status":"ready","canvases":checked,"deleted":[n for c in checked for n in c["deleted"]]}
    project = plan["projectId"]
    if not project or (expected_project and project != expected_project):
        raise ValueError("清理清单不属于当前电影画布")
    old_rev, before, old_edges = graph(film_layout.read(base / plan["before"]), project)
    new_rev, after, edges = graph(film_layout.read(base / plan["after"]), project)
    retired = {row["id"] for row in plan["obsolete"]}
    keep = set(plan.get("preserve", []))
    reuse = {node for node, reason in plan.get("reuse", {}).items() if isinstance(reason, str) and reason.strip()}
    if plan.get("retire_all_videos"):
        prior=film_layout.read(base/plan["before"])["nodes"]
        current={n["id"]:n for n in film_layout.read(base/plan["after"])["nodes"]}
        def kind(n):return str(n.get("type","")).lower()
        def video(n):return kind(n) in {"video","videonode"} or n["id"].startswith("v-")
        if not {n["id"] for n in prior if video(n)}<=retired or any(video(n) for n in current.values()):
            raise ValueError("全画布视频清理后仍有视频节点，或遗漏了原先的视频")
        keep.update(n["id"] for n in prior if kind(n) in {"script","scriptv2","storyboard","character","charactercard"})
        for n in prior:
            if n["id"] in keep and (n["id"] not in current or current[n["id"]].get("data")!=n.get("data")):
                raise ValueError("保留的角色图、角色卡或分镜剧本内容发生变化："+n["id"])
    if (not retired and not plan.get("retire_all_videos")) or (retired and old_rev == new_rev) or not retired <= before:
        raise ValueError("弃用清单须对应删除前实际存在的节点与两个不同版本")
    remaining = retired & (after | {node for pair in edges for node in pair})
    if remaining:
        raise ValueError("画布仍有弃用节点或连线：" + ", ".join(sorted(remaining)))
    if any(source not in after or target not in after for source, target in edges):
        raise ValueError("删除后的画布仍有指向缺失节点的连线")
    if retired & (reuse | keep) or not (reuse | keep) <= after:
        raise ValueError("角色、共用素材或在用镜头已被误删")
    for source, target in old_edges:
        if source in retired and target in after and target not in retired:
            raise ValueError("已删节点仍属于在用下游：" + target)
    parents = {source for source, target in old_edges if target in retired}
    live_parents = {source for source, target in edges if target in after}
    orphans = (parents & after) - live_parents - reuse - keep
    if orphans:
        raise ValueError("还有仅服务于弃用镜头的输入。清理或登记实际复用用途：" + ", ".join(sorted(orphans)))
    return {"status":"ready", "projectId":project, "before_revision":old_rev, "after_revision":new_rev,
            "deleted":sorted(retired), "preserved":len(keep | reuse), "remaining_nodes":len(after)}


def test_manifest(value, base, project=None, obsolete=()):
    if not value:
        return "缺少弃用清单与删除后的画布回读"
    if not project:
        return "缺少当前电影的画布项目 ID，无法核对清单归属"
    try:
        path = (base / value).resolve(strict=True)
        checked = verify(film_layout.read(path), path.parent, project)
        if not set(obsolete) <= set(checked["deleted"]):
            return "这份回读未覆盖本次登记的全部弃用节点"
    except (ValueError, OSError, TypeError, KeyError) as exc:
        return str(exc)
    return True


def for_stage(context, relative_to, record, base):
    """Bind receipts to the current movie, including retirements from an earlier chat."""
    from director_contract import project_context
    project, root = project_context(base)
    policy = project.get("canvas_retirement") or {}
    manifest = None
    for data, folder in ((record, base), (context, relative_to), (policy, root)):
        if folder and data.get("canvas_cleanup"):
            manifest = str((folder / data["canvas_cleanup"]).resolve())
            break
    if not (manifest or policy.get("obsolete_nodes") or record.get("obsolete_nodes")):
        return context
    pending = set(policy.get("obsolete_nodes",[])) | set(record.get("obsolete_nodes",[])) | set(context.get("obsolete_nodes",[]))
    return {**context, "canvas_cleanup":manifest, "obsolete_nodes":sorted(pending),
            "project_id":project.get("libtv_project_id") or record.get("project_id") or context.get("project_id")}


def command(args):
    import json
    from shot_preflight import save_receipt

    path = Path(args.manifest).resolve(strict=True)
    out = Path(args.out).resolve()
    if out == path:
        raise ValueError("请将核验结果保存到单独文件")
    try:
        result = verify(film_layout.read(path), path.parent, args.project)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        save_receipt(out, {"rule":"CANVAS.OBSOLETE", "status":"blocked", "reason":str(exc)})
        raise ValueError(str(exc)) from exc
    save_receipt(out, {"rule":"CANVAS.OBSOLETE", **result})
    print(json.dumps({"status":"ready","deleted":len(result["deleted"])},ensure_ascii=False))

