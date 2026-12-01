"""Take the previous shot's latter half and verify Seedance video reference inputs."""

from bisect import bisect_right
from fractions import Fraction
from pathlib import Path
import hashlib
import math
import subprocess
import tempfile

from proxy_space import digest, read


MAX_SECONDS = 30
TAIL_POLICIES = {"user_certified_tail_clip", "certified_tail_clip"}
FULL_POLICIES = {"user_certified_full_return", "certified_full_return"}
CERTIFIED_POLICIES = TAIL_POLICIES | FULL_POLICIES
TAIL_METHODS = {"mcp", "iab", "local"}
CLIP_METHODS = TAIL_METHODS | {"reuse"}
TAIL_MAE_LIMIT = 3.5
# MP4's default movie timescale is in milliseconds.
MAX_DISPLAY_SPAN = Fraction(MAX_SECONDS * 1000 - 1, 1000)


class ReferenceVideoError(ValueError):
    rule = "REF.PREVIOUS_SHOT_VIDEO"


def is_previous(ref):
    return (ref.get("provenance") or {}).get("kind") == "previous_shot_video"


def choose_start(timestamps, end):
    """Choose the frame covering the midpoint, or move in to satisfy the duration cap."""
    midpoint = (timestamps[0] + end) / 2
    half = bisect_right(timestamps, midpoint) - 1
    within_limit = bisect_right(timestamps, end - MAX_DISPLAY_SPAN)
    start = max(half, within_limit)
    if start >= len(timestamps):
        raise ReferenceVideoError("上一镜的最后一个画格跨越时长上限，无法按原速裁出视频参考。")
    return start


def picture_digest(frame):
    return hashlib.sha256(frame.to_ndarray(format="yuv420p").tobytes()).hexdigest()


def inspect_movie(path):
    try:
        import av
    except ImportError as exc:
        raise ReferenceVideoError("请用安装了 PyAV 的 ai-manga Python 环境裁出前镜视频参考。") from exc

    with av.open(str(path)) as con:
        if not con.streams.video:
            raise ReferenceVideoError(f"{path.name} 没有视频轨。")
        video = con.streams.video[0]
        timestamps = []
        for frame in con.decode(video):
            if frame.pts is None:
                raise ReferenceVideoError(f"{path.name} 的画格缺少显示时间。")
            time = frame.pts * frame.time_base
            if timestamps and time <= timestamps[-1]:
                raise ReferenceVideoError(f"{path.name} 的画格显示时间乱序。")
            if not timestamps:
                first_hash = picture_digest(frame)
            timestamps.append(time)
        if not timestamps:
            raise ReferenceVideoError(f"{path.name} 没有可解码画格。")
        final_span = (frame.duration or 0) * frame.time_base
        if final_span <= 0:
            final_span = (timestamps[-1] - timestamps[-2] if len(timestamps) > 1
                          else 1 / (video.average_rate or 24))
        end = timestamps[-1] + final_span
        duration = end - timestamps[0]
        if con.duration is not None:
            duration = max(duration, Fraction(con.duration, av.time_base))
        return {"timestamps": timestamps, "end": end, "duration": duration,
                "first_picture": first_hash, "last_picture": picture_digest(frame),
                "size": [video.width, video.height], "has_audio": bool(con.streams.audio)}


def selected_picture(path, index):
    import av

    with av.open(str(path)) as con:
        for i, frame in enumerate(con.decode(video=0)):
            if i == index:
                return picture_digest(frame)
    raise ReferenceVideoError("无法回读已选前镜参考的起帧。")


def prepare(source, output, receipt, *, ffmpeg, source_node=None):
    from shot_preflight import save_receipt

    source, output, receipt = map(lambda path: Path(path).resolve(), (source, output, receipt))
    if len({source, output, receipt}) != 3 or output.suffix.lower() != ".mp4" or receipt.suffix.lower() != ".json":
        raise ReferenceVideoError("请为前镜参考保留独立的 MP4 与 JSON 回执。")
    if output.exists() or receipt.exists():
        if output.is_file() and receipt.is_file():
            old = read(receipt)
            if (old.get("policy") == "latter_half_under_30s"
                    and old["source"]["node"] == source_node and old["source"]["sha256"] == digest(source)
                    and old["clip"]["sha256"] == digest(output)):
                return old
        raise ReferenceVideoError("目标参考或回执已存在，请选择独立的输出路径。")
    source_hash = digest(source)
    native = inspect_movie(source)
    times = native["timestamps"]
    start = choose_start(times, native["end"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="previous-shot-") as folder:
        candidate = Path(folder) / "reference.mp4"
        command = [str(ffmpeg), "-v", "error", "-copyts", "-i", str(source),
                   "-map", "0:v:0", "-vf", f"trim=start_frame={start},setpts=PTS-STARTPTS",
                   "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "fast",
                   "-crf", "0", "-pix_fmt", "yuv420p", "-threads", "4"]
        if native["has_audio"]:
            command.extend(["-map", "0:a:0", "-af",
                            f"atrim=start={float(times[start]):.9f}:end={float(native['end']):.9f},asetpts=PTS-STARTPTS",
                            "-c:a", "aac", "-b:a", "160k"])
        command.extend(["-movflags", "+faststart", str(candidate)])
        subprocess.run(command, check=True)
        observed = inspect_movie(candidate)
        if not 0 < observed["duration"] < MAX_SECONDS:
            raise ReferenceVideoError("裁出的前镜视频参考必须短于 30 秒。")
        if (digest(source) != source_hash or observed["size"] != native["size"]
                or len(observed["timestamps"]) != len(times) - start or observed["has_audio"] != native["has_audio"]
                or observed["last_picture"] != native["last_picture"]
                or observed["first_picture"] != selected_picture(source, start)):
            raise ReferenceVideoError("参考片段的起止画格或原声与上一镜实际选段不符。")
        result = {"policy":"latter_half_under_30s",
                  "source":{"path":str(source), "node":source_node, "sha256":source_hash,
                            "frames":len(times), "last_picture":native["last_picture"]},
                  "source_range":{"first_frame":start, "last_frame":len(times)-1,
                                  "start_seconds":float(times[start]-times[0]),
                                  "end_seconds":float(native["end"]-times[0])},
                  "clip":{"path":str(output), "sha256":digest(candidate), "frames":len(observed["timestamps"]),
                          "duration_seconds":float(observed["duration"]), "size":observed["size"],
                          "has_audio":observed["has_audio"], "last_picture":observed["last_picture"]}}
        candidate.replace(output)
    try:
        save_receipt(receipt, result)
    except OSError:
        output.unlink(missing_ok=True)
        raise
    return result


def measured_duration(path):
    """Read real file metadata, falling back to OpenCV in the drafting runtime."""
    try:
        import av
    except ImportError:
        import cv2

        media = cv2.VideoCapture(str(path))
        try:
            rate = media.get(cv2.CAP_PROP_FPS)
            count = media.get(cv2.CAP_PROP_FRAME_COUNT)
            return count / rate if rate > 0 and count > 0 else None
        finally:
            media.release()
    with av.open(str(path)) as con:
        return con.duration / av.time_base if con.duration is not None else None


def sample_pictures(path, indices):
    import av

    needed = set(indices)
    frames = {}
    with av.open(str(path)) as movie:
        for index, frame in enumerate(movie.decode(video=0)):
            if index in needed:
                frames[index] = frame.reformat(width=320, height=180, format="rgb24").to_ndarray()
                if len(frames) == len(needed):
                    return frames
    raise ReferenceVideoError(f"{path.name} 缺少本次裁段的比对画格。")


def compare_tail(source, clip, source_info, clip_info, *, recorded_window=None):
    """Read both media files and locate the clip against the actual source tail."""
    import numpy as np

    times, clipped_times = source_info["timestamps"], clip_info["timestamps"]
    count = len(clipped_times)
    offsets = sorted({round(i * (count - 1) / 8) for i in range(9)})
    candidates = [len(times) - count - gap for gap in (0, 1) if len(times) >= count + gap]
    if recorded_window is not None:
        candidates = [start for start in candidates if (start, start + count - 1) ==
                      (recorded_window.get("first_frame"), recorded_window.get("last_frame"))]
    if (not candidates or source_info["size"] != clip_info["size"]
            or source_info["has_audio"] != clip_info["has_audio"]):
        raise ReferenceVideoError("裁段须保留同一回片的画幅及音轨状态。")
    expected = sample_pictures(source, [start + offset for start in candidates for offset in offsets])
    actual = sample_pictures(clip, offsets)
    matches = []
    for start in candidates:
        end = start + count - 1
        period = (times[-1] - times[-2]) if len(times) > 1 else source_info["end"] - times[0]
        error = max(abs((times[start + i] - times[start]) - (time - clipped_times[0]))
                    for i, time in enumerate(clipped_times))
        if error > max(period / 2, Fraction(1, 1000)):
            continue
        deltas = [float(np.abs(expected[start + i].astype(np.int16) - actual[i]).mean()) for i in offsets]
        if max(deltas) <= TAIL_MAE_LIMIT:
            matches.append((sum(deltas) / len(deltas), start, end, deltas))
    if not matches:
        raise ReferenceVideoError("实际裁段的画面或原速时序偏离上一镜末段。")
    _, start, end, deltas = min(matches)
    end_time = times[end + 1] if end + 1 < len(times) else source_info["end"]
    window = {"first_frame": start, "last_frame": end, "start_seconds": float(times[start] - times[0]),
              "end_seconds": float(end_time - times[0])}
    evidence = {"sample_mae": deltas, "tail_mae": deltas[-1], "best_last_frame": end,
                "original_last_frame": len(times) - 1}
    return window, evidence


def video_identity(snapshot):
    from film_motion import media_key

    node = snapshot.get("node") or {}
    data = node.get("data") or {}
    urls = data.get("url") or []
    project, key = snapshot.get("projectId"), snapshot.get("nodeId")
    if (not project or not key or node.get("id") != key or data.get("type") != "video"
            or not isinstance(urls, list) or len(urls) != 1 or not media_key(urls[0])):
        raise ReferenceVideoError("请回读同一画布素材节点的唯一视频原件。")
    return {"projectId": project, "node": key, "url": urls[0]}


def audit_clip(source, clip, source_node, clip_node, method):
    source, clip = Path(source).resolve(strict=True), Path(clip).resolve(strict=True)
    original, result = map(video_identity, (source_node, clip_node))
    if (original["projectId"] != result["projectId"] or method not in CLIP_METHODS
            or (original["node"] == result["node"]) != (method == "reuse")):
        raise ReferenceVideoError("来源和前置必须属于同一画布。裁段须保存为独立视频节点。")
    source_hash, clip_hash = digest(source), digest(clip)
    native, observed = inspect_movie(source), inspect_movie(clip)
    if not 0 < observed["duration"] < MAX_SECONDS:
        raise ReferenceVideoError("Seedance 前置视频须短于 30 秒。")
    if method == "reuse":
        from film_motion import media_key

        if source_hash != clip_hash or media_key(original["url"]) != media_key(result["url"]):
            raise ReferenceVideoError("整段复用须回读并使用同一已选回片原件。")
        window = {"first_frame": 0, "last_frame": len(native["timestamps"]) - 1, "start_seconds": 0.0,
                  "end_seconds": float(native["end"] - native["timestamps"][0])}
        comparison = None
    else:
        window, comparison = compare_tail(source, clip, native, observed)
    if digest(source) != source_hash or digest(clip) != clip_hash:
        raise ReferenceVideoError("比对期间原件发生改变，请重新回读节点。")
    return {
        "policy": "certified_full_return" if method == "reuse" else "certified_tail_clip",
        "execution": {"method": method, "projectId": original["projectId"]},
        "source": {**original, "path": str(source), "sha256": source_hash, "frames": len(native["timestamps"])},
        "clip": {**result, "path": str(clip), "sha256": clip_hash, "frames": len(observed["timestamps"]),
                 "duration_seconds": float(observed["duration"]), "has_audio": observed["has_audio"]},
        "source_range": window,
        **({"comparison": comparison} if comparison else {}),
    }


def audit_command(args):
    from shot_preflight import save_receipt

    output = Path(args.out).resolve()
    if output.suffix.lower() != ".json" or output in {
        Path(path).resolve() for path in (args.source, args.clip, args.source_readback, args.clip_readback)
    }:
        raise ReferenceVideoError("裁段核验须写入独立 JSON。")
    proof = audit_clip(args.source, args.clip, read(args.source_readback), read(args.clip_readback), args.method)
    save_receipt(output, proof)
    print(f"实际前置视频 {proof['clip']['duration_seconds']:.3f} 秒，末段与原片对应。")


def selection_command(args):
    from shot_preflight import save_receipt

    source, output = Path(args.source).resolve(strict=True), Path(args.out).resolve()
    if output.suffix.lower() != ".json" or output == source:
        raise ReferenceVideoError("截取计划须写入独立 JSON。")
    native = inspect_movie(source)
    times, end = native["timestamps"], native["end"]
    start = choose_start(times, end)
    start_sec, end_sec = times[start] - times[0], end - times[0]
    # LibTV's durable selection API uses a 10ms grid. Read back the actual rendered result.
    mcp_start = math.floor(start_sec * 100)
    mcp_end = math.floor(end_sec * 100)
    selection = ({"start_seconds": mcp_start / 100, "end_seconds": mcp_end / 100}
                 if 400 <= mcp_end - mcp_start < MAX_SECONDS * 100 else None)
    save_receipt(output, {"source": str(source), "source_sha256": digest(source),
                          "source_frames": len(times), "first_frame": start, "last_frame": len(times) - 1,
                          "start_seconds": float(start_sec), "end_seconds": float(end_sec),
                          "mcp_range": selection})


def check_certified_opening(plan, base, ref, proof, *, recheck=False):
    """Validate the uploaded source tail used as the sole continuity input."""
    from film_motion import media_key
    from shot_join import required_file

    provenance = ref["provenance"]
    opening = plan.get("opening_continuity") or {}
    original, clip, window = proof["source"], proof["clip"], proof["source_range"]
    join_file = required_file(plan, base)
    approved = read(join_file)["previous"].get("approved_return", {}) if join_file else {}
    source_path = base / original["path"]
    clip_path = base / ref["path"]
    gap = original["frames"] - 1 - window["last_frame"]
    image_roles = {"continuity", "continuity_frame", "endpoint"}
    endpoint_kinds = {"return_endpoint", "continuity_frame", "first_frame", "last_frame"}
    stills = [r for r in plan["references"] if r.get("kind") == "image"
              and (r.get("role") in image_roles or (r.get("provenance") or {}).get("kind") in endpoint_kinds)]
    if (opening.get("source") != "previous_certified_clip" or opening.get("reference") != ref["id"]
            or stills or approved.get("sha256") != original["sha256"]
            or not approved.get("video") or source_path.resolve() != (join_file.parent / approved["video"]).resolve()
            or digest(source_path) != original["sha256"] or original["node"] != provenance.get("source_node")
            or clip["node"] != ref.get("node") or media_key(clip["url"]) != media_key(provenance.get("uploaded_url"))
            or not media_key(clip["url"]) or clip_path.resolve() != (base / clip["path"]).resolve()
            or digest(clip_path) != clip["sha256"] or clip["sha256"] != ref.get("sha256")
            or not 0 < clip["duration_seconds"] < MAX_SECONDS
            or not 0 <= window["first_frame"] <= window["last_frame"] or not 0 <= gap <= 1):
        raise ReferenceVideoError("前置视频须来自已选上一镜，画布原件与接续职责须一致。")
    if proof["policy"] in {"certified_tail_clip", "certified_full_return"} and not proof.get("execution"):
        raise ReferenceVideoError("缺少前置视频的截取或原件复用记录。")
    if proof.get("execution"):
        from director_contract import project_context

        run = proof["execution"]
        project = run.get("projectId")
        configured = project_context(base)[0].get("libtv_project_id")
        if (not project or configured not in (None, project)
                or original.get("projectId") != project or clip.get("projectId") != project
                or run.get("method") not in ({"reuse"} if proof["policy"] in FULL_POLICIES else TAIL_METHODS)):
            raise ReferenceVideoError("裁段执行记录、前镜与前置节点须对应同一画布。")
    if proof["policy"] in FULL_POLICIES:
        native = inspect_movie(source_path) if recheck else None
        duration = float(native["duration"]) if native else measured_duration(source_path)
        if (window["first_frame"] != 0 or gap or clip["frames"] != original["frames"]
                or clip["sha256"] != original["sha256"] or clip["node"] != original["node"]
                or (native and original["frames"] != len(native["timestamps"]))
                or not math.isclose(clip["duration_seconds"], duration or 0.0, abs_tol=.001)):
            raise ReferenceVideoError("整段前置必须是同一已选返片原件，且首尾与原片一致。")
        return window
    comparison = proof["comparison"]
    samples = comparison["sample_mae"]
    if (comparison["best_last_frame"] != window["last_frame"]
            or comparison["original_last_frame"] != original["frames"] - 1
            or not samples or not all(0 <= m <= TAIL_MAE_LIMIT for m in [*samples, comparison["tail_mae"]])):
        raise ReferenceVideoError("截取末段与上一镜实际选用结束画面的比对未通过。")
    if recheck:
        native, observed = inspect_movie(source_path), inspect_movie(clip_path)
        claimed = window if proof["policy"] == "certified_tail_clip" else None
        verified, _ = compare_tail(source_path, clip_path, native, observed, recorded_window=claimed)
        if (original["frames"] != len(native["timestamps"]) or clip["frames"] != len(observed["timestamps"])
                or not 0 < observed["duration"] < MAX_SECONDS
                or clip["frames"] != window["last_frame"] - window["first_frame"] + 1):
            raise ReferenceVideoError("本次实际裁段的源帧区间与回执不符。")
        return verified
    return window


def continuation_required(plan, base=None):
    """A declared new scene starts a scene. Explicit same-scene plans and joins continue it."""
    if base is not None and plan.get("shot_id"):
        from scene_openings import policy_for

        scene = policy_for(plan, base)
        if scene is not None:
            return scene["new_scene"] is False
    new_scene = plan.get("new_scene")
    return new_scene is False or (new_scene is not True
                                  and bool((plan.get("director_contract") or {}).get("shot_join")))


def check(plan, base, snapshot=None, *, require_continuation=False):
    """Keep the video-ref cap and the previous shot's source evidence in draft checks."""
    if not str(plan.get("model", "")).casefold().startswith(("star-video", "seedance")):
        return None
    base = Path(base) if base is not None else None
    node = (snapshot or {}).get("node", snapshot or {})
    params = node.get("data", {}).get("params", {})
    bound = {row["nodeId"]: row for row in params.get("videoList", []) if row.get("nodeId")}
    videos = [r for r in plan.get("references", []) if r.get("kind") == "video"]
    contexts = [r for r in videos if is_previous(r)]
    mandatory = require_continuation and continuation_required(plan, base)
    declared = (plan.get("opening_continuity") or {}).get("source") == "previous_certified_clip"
    if (mandatory or declared) and len(contexts) != 1:
        raise ReferenceVideoError("同场接续须完成上一镜裁段、Seedance 合规校验和前置绑定。每场第一镜豁免。")
    if len(contexts) > 1:
        raise ReferenceVideoError("只绑定一条来自上一镜实际选用回片的末段视频。")
    known = {}
    declared = {r.get("node") for r in videos}
    videos.extend({"id": key, "node": key} for key in sorted(bound.keys() - declared))
    for ref in videos:
        local = base / ref["path"] if base is not None and ref.get("path") else None
        observed = bound.get(ref.get("node"), {}).get("durationSec")
        duration = measured_duration(local) if local is not None and local.is_file() else None
        values = [x for x in (duration,observed) if isinstance(x,(float,int)) and math.isfinite(x) and x > 0]
        if values and max(values) >= MAX_SECONDS:
            raise ReferenceVideoError(f"{ref['id']} 实测 {max(values):.3f} 秒。Seedance 视频参考须短于 30 秒。")
        if values:
            known[ref["id"]] = max(values)
    if contexts:
        ref = contexts[0]
        provenance = ref["provenance"]
        if base is None or not provenance.get("clip_receipt") or not ref.get("path"):
            raise ReferenceVideoError("前镜视频参考须登记裁段回执与实际参考原件。")
        proof = read(base / provenance["clip_receipt"])
        original, clip, window = proof["source"], proof["clip"], proof["source_range"]
        if mandatory and proof.get("policy") not in CERTIFIED_POLICIES:
            raise ReferenceVideoError("同场接续须使用已核对的合规末段或经认可的整段原成片。")
        if proof["policy"] in CERTIFIED_POLICIES:
            window = check_certified_opening(plan, base, ref, proof, recheck=mandatory)
        else:
            tail = [r["provenance"] for r in plan["references"] if r.get("kind") == "image"
                    and (r.get("provenance") or {}).get("kind") == "return_endpoint"
                    and r["provenance"].get("endpoint") == "last"]
            if (len(tail) != 1 or original["sha256"] != tail[0].get("source_sha256")
                    or window["last_frame"] != tail[0].get("frame") or window["last_frame"] != original["frames"]-1
                    or original["node"] != provenance.get("source_node")
                    or proof["policy"] != "latter_half_under_30s" or clip["last_picture"] != original["last_picture"]
                    or clip["sha256"] != ref.get("sha256") or clip["sha256"] != digest(base / ref["path"])
                    or not 0 < clip["duration_seconds"] < MAX_SECONDS):
                raise ReferenceVideoError("前镜视频与本镜使用的实际尾帧、裁段或文件指纹不符。")
        if snapshot is not None:
            from film_motion import media_key

            actual = media_key(bound.get(ref["node"], {}).get("url"))
            prepared_project = (proof.get("execution") or {}).get("projectId")
            if (not actual or actual != media_key(provenance.get("uploaded_url"))
                    or (prepared_project and snapshot.get("projectId") != prepared_project)):
                raise ReferenceVideoError("画布视频参考栏未绑定本次已核对的前镜末段原件。")
        known[ref["id"]] = clip["duration_seconds"]
    if not videos and not bound:
        return None
    return {"limit_exclusive_seconds": MAX_SECONDS, "duration_seconds": known,
            "unmeasured": [r["id"] for r in videos if r["id"] not in known],
            "same_scene_continuation": mandatory,
            **({"previous_shot_range":window} if contexts else {})}


def command(args):
    proof = prepare(args.source, args.out, args.receipt, ffmpeg=args.ffmpeg, source_node=args.source_node)
    window = proof["source_range"]
    print(f"前镜 F{window['first_frame']:03d}–F{window['last_frame']:03d}，"
          f"{proof['clip']['duration_seconds']:.3f} 秒，实际末帧一致。")
