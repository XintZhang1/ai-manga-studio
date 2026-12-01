"""Verify and select an existing take. This path never writes a prompt or runs a model."""
import hashlib
from pathlib import Path
from urllib.parse import urlsplit

from sd25_compiler import checked_record, digest, read, record, require, save, save_version, sha, write_version
from sd25_release import verify


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(bundle):
    bundle = Path(bundle).resolve(strict=True)
    spec = read(bundle)
    paths = {k: (bundle.parent / spec[k]).resolve(strict=True) for k in
             ("shot", "initial", "optimizer", "final", "snapshot", "dispatch", "task", "video")}
    shot, initial, optimizer, final, snapshot, dispatch, task = (
        read(paths[k]) for k in ("shot", "initial", "optimizer", "final", "snapshot", "dispatch", "task"))
    record(initial, "initial")
    record(final, "official")
    require(initial["shot_id"] == final["shot_id"] == shot["shot_id"] and
            shot["projectId"] == final["request"]["projectId"] and
            digest(shot) == initial["input_sha256"], "初编使用了另一份分镜")
    script = (paths["shot"].parent / shot["script"]["path"]).resolve(strict=True)
    require(file_sha(script) == shot["script"]["sha256"], "镜头引用的剧本已经改变")
    require(initial["record_sha256"] == optimizer["initial_sha256"] == final["initial_sha256"] and
            optimizer["skill_sha256"] == final["skill"]["sha256"], "调优回包或官方技能与该镜不匹配")
    if "optimizer_result_sha256" in final:
        require(digest(optimizer) == final["optimizer_result_sha256"], "调优回包已变更")
    prompt = optimizer["optimized_prompt"]
    require(prompt == final["request"]["prompt"] and sha(prompt.encode()) == final["prompt_sha256"],
            "官方终稿逐字不符")
    audit = verify(final, snapshot)
    require(str(dispatch["task_id"]) == str(task["task_id"]) and dispatch["node"] == audit["node"],
            "任务回执与节点不一致")
    require(task.get("outcome") == "SUCCEEDED" and task.get("readiness") == "TERMINAL_READY",
            "需要成功的真实回片")
    candidates = [a for a in task["artifacts"] if a.get("kind") == "video" and a.get("node_key") == audit["node"]]
    multiple = len(candidates) > 1
    if spec.get("resource_id"):
        candidates = [a for a in candidates if a.get("resource_id") == spec["resource_id"]]
    require(len(candidates) == 1 and candidates[0].get("resource_id"), "请指定当前节点选用的唯一视频原件")
    value = file_sha(paths["video"])
    require(value == spec["video_sha256"], "视频原件与下载核验的 SHA-256 不一致")
    original = {}
    if multiple or spec.get("download"):
        require(spec.get("download"), "同一任务的多份原件须分别登记实际下载的 Resource 与文件散列")
        download = read(bundle.parent / spec["download"])
        require(download.get("node") == audit["node"] and download.get("sha256") == value and
                download.get("resource_id") == candidates[0]["resource_id"], "实际下载的文件与所选 Resource 不符")
        url = urlsplit(download.get("original_url", ""))
        if url.hostname and url.path:
            original["original"] = url.hostname + url.path
    return checked_record("selected_take", shot_id=shot["shot_id"], projectId=shot["projectId"],
                          node=audit["node"], task_id=task["task_id"], resource_id=candidates[0]["resource_id"],
                          shot_file_sha256=file_sha(paths["shot"]), script_sha256=shot["script"]["sha256"],
                          prompt_sha256=final["prompt_sha256"], final_sha256=final["record_sha256"],
                          fingerprint=audit["fingerprint"], video_sha256=value, **original), prompt


def command(args):
    selected, prompt = inspect(args.bundle)
    if args.prompt_out:
        write_version(args.prompt_out, prompt.encode("utf-8"))
    if args.out:
        save_version(args.out, selected)
        from director_contract import project_context
        from sd25_release import selection_file
        project, root = project_context(Path(args.bundle).resolve().parent)
        if root and project.get("libtv_project_id") == selected["projectId"]:
            save(selection_file(root, selected["node"]), selected)
    print(f"{selected['shot_id']} · {selected['node']} · {selected['video_sha256']}")


def register(sub):
    cmd = sub.add_parser("sd25-keep", help="核对导演选用的已生成原片、原始分镜和官方终稿")
    cmd.add_argument("bundle", help="同一回片的本地文件索引")
    cmd.add_argument("--out", help="选用记录 JSON")
    cmd.add_argument("--prompt-out", help="官方终稿 UTF-8 原文")
    cmd.set_defaults(func=command)
