"""Check what the exact prompt asks the camera to show against reviewed shot frames."""

import hashlib
import json
import re
import unicodedata
from pathlib import Path

from director_contract import digest, project_context, render_prompt


class ScenePromptError(ValueError):
    rule = "PROMPT.SCENE_FRAME"

    def __init__(self, report):
        self.scene_prompt = report
        super().__init__("；".join(
            (f"第 {item['line']} 行 " if "line" in item else "") + item["reason"]
            for item in report["issues"]
        ))


SOUND = r"声音约定|现场声|声音|音频|音效|对白|台词|配乐|sound|audio|dialogue|music"
HEADING = re.compile(r"^【([^】]+)】$")
SOUND_FIELD = re.compile(r"^(?:[-*]\s*)?(?:" + SOUND + r")\s*[:|]", re.I)
CHIPS = re.compile(r"\{\{(?:Node [^{}]+|(?:Image|Video|Audio|Text|Mixed) \d+)\}\}", re.I)
FIXED = re.compile(r"固定(?:在|构图|双人|机位|相机|摄影机|镜头)|锁定(?:机位|构图)|"
                   r"\b(?:locked[- ]off|(?:fixed|static) (?:camera|shot|framing))\b")
MOVING = re.compile(
    r"视差|推镜|拉镜|摇镜|移镜|跟拍|环绕运镜|镜头轻晃|手持(?:拍摄|镜头)|"
    r"(?:机位|镜头|相机|摄影机)\s*[:|]?\s*(?:缓缓|缓慢|慢慢|轻微|轻轻|先|再)?"
    r"(?:移动|平移|旋转|转动|摇移|横移|前移|后移|升降|推进|推近|拉远|变焦)|"
    r"\b(?:parallax|dolly(?:ing)?|tracking shot|handheld (?:camera|shot)|"
    r"(?:camera|shot)\s*(?:[:|]\s*)?(?:slowly )?(?:pan|tilt|zoom|track|orbit)(?:s|ing)?)\b"
)
NEGATION = re.compile(r"(?:不|无|避免|禁止|without|no)\s*$")


def required(plan, project):
    return "scene_prompt" in plan or (
        plan.get("workflow", "film") == "film" and project.get("scene_prompt_lint_required") is True
    )


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def matcher(value):
    phrase = normalized(value)
    start = r"(?<![a-z0-9])" if re.match(r"[a-z0-9]", phrase[0]) else ""
    end = r"(?![a-z0-9])" if re.match(r"[a-z0-9]", phrase[-1]) else ""
    return re.compile(start + re.escape(phrase) + end)


def visual_lines(prompt):
    audio_section = False
    for number, raw in enumerate(prompt.splitlines(), 1):
        line = raw.strip()
        heading = HEADING.fullmatch(line)
        if heading:
            audio_section = re.fullmatch(SOUND, normalized(heading[1]), re.I) is not None
        elif not audio_section and line:
            value = normalized(CHIPS.sub(" ", line))
            if not SOUND_FIELD.match(value):
                yield number, line, value


def check(plan, base, prompt, *, snapshot=None, scenery=None, blender=None, force=False):
    base = Path(base or ".").resolve()
    project, _ = project_context(base)
    if not force and not required(plan, project):
        return None
    profile = plan.get("scene_prompt")
    report = {"rule": ScenePromptError.rule, "shot": plan.get("shot_id"),
              "stage": "canvas_readback" if snapshot is not None else "draft", "frames": [], "issues": []}
    issues = report["issues"]

    def issue(code, reason, **location):
        issues.append({"code": code, "reason": reason, **location})

    if snapshot is not None:
        node = snapshot.get("node", snapshot)
        actual = node.get("data", {}).get("params", {}).get("prompt")
        report["node"] = node.get("id")
        if actual != prompt:
            issue("prompt_mismatch", "待提交文字须与画布实际提示词一致。")
        prompt = actual
    if not isinstance(prompt, str) or not prompt.strip():
        issue("missing_prompt", "缺少实际提示词。")
        prompt = ""
    report["prompt_sha256"] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    if not isinstance(profile, dict):
        issue("missing_profile", "先用本镜实帧登记导演稿的 scene_prompt。")
        return {**report, "status": "blocked"}

    frames = profile.get("frames")
    if not isinstance(frames, list) or not frames:
        issue("missing_frame", "登记至少一张已核对的本镜画面或选用回片接点。")
    else:
        for row in frames:
            try:
                label, path = row["label"], base / row["file"]
                if not isinstance(label, str) or not label.strip():
                    raise ValueError("缺少实帧说明")
                checksum = digest(path)
                if checksum != row["sha256"]:
                    raise ValueError("文件与核对时的指纹不符")
            except (KeyError, OSError, TypeError, ValueError) as error:
                issue("frame_changed", f"场景依据实帧无法核验：{error}")
            else:
                report["frames"].append({"label": label, "file": row["file"], "sha256": checksum})

    if (plan.get("opening_continuity") or {}).get("source") == "previous_certified_clip":
        from shot_join import required_file

        try:
            record = required_file(plan, base)
            if record is None:
                raise ValueError("缺少上一镜接点记录")
            previous = json.loads(record.read_text(encoding="utf-8-sig"))["previous"]["approved_return"]
            selected = previous["last_frame_sha256"]
            if selected not in {row["sha256"] for row in report["frames"]}:
                issue("wrong_join_frame", "场景依据须包括当前已选上一镜的实际末帧。")
        except (KeyError, OSError, ValueError) as error:
            issue("missing_join_frame", f"无法核验选用回片的末帧：{error}")

    lines = list(visual_lines(prompt))
    camera = profile.get("camera")
    if camera not in ("fixed", "moving"):
        issue("camera_mode", "按本镜预演登记机位为 fixed 或 moving。")
    if camera == "fixed":
        for number, raw, value in lines:
            for match in MOVING.finditer(value):
                if not NEGATION.search(value[:match.start()]):
                    issue("camera_conflict", f"实测固定机位，提示词写了「{match[0]}」。",
                          line=number, text=raw, term=match[0])
        if not any(FIXED.search(value) for _, _, value in lines):
            issue("camera_missing", "实际提示词缺少已核对的固定构图指令。")
    required_visual, outside = profile.get("required_visual"), profile.get("outside_frame", [])
    if not isinstance(required_visual, list) or not required_visual:
        issue("missing_requirements", "登记至少一项本镜必须保留的可见物体或空间关系。")
        required_visual = []
    if not isinstance(outside, list):
        issue("invalid_outside_frame", "画外元素须逐项登记在 outside_frame。")
        outside = []
    relations = [row.get("geometry_relation") for row in required_visual if isinstance(row, dict)
                 and row.get("geometry_relation")]
    if (camera == "fixed" or relations) and scenery is None:
        import scene_geometry
        try:
            scenery = scene_geometry.check(plan, base, blender=blender, force=True)
        except scene_geometry.SceneGeometryError as error:
            issue("geometry_evidence", str(error))
    if scenery is not None:
        report["blend_sha256"] = scenery.get("blend_sha256")
    if camera == "fixed":
        camera_proof = (scenery or {}).get("fixed_camera") or {}
        report["fixed_camera"] = camera_proof
        if camera_proof.get("status") != "pass":
            reason = "当前 Blender 没有通过固定机位的全帧检查。"
            if "changed_frame" in camera_proof:
                reason += f"首次变化在 F{camera_proof['changed_frame']:03d}。"
            issue("camera_evidence", reason)
    verified_relations = {row["label"] for row in (scenery or {}).get("relations", []) if row["status"] == "pass"}

    for rows, key in ((outside, "terms"), (required_visual, "phrases")):
        for row in rows:
            label = row.get("label") if isinstance(row, dict) else None
            terms = row.get(key) if isinstance(row, dict) else None
            if (not isinstance(label, str) or not label.strip() or not isinstance(terms, list) or not terms
                    or any(not isinstance(term, str) or not normalized(term) for term in terms)):
                issue("invalid_vocabulary", f"{key} 项须有场景说明及实际措辞。")
                continue
            patterns = [(term, matcher(term)) for term in terms]
            if key == "terms":
                for number, raw, value in lines:
                    term = next((term for term, pattern in patterns if pattern.search(value)), None)
                    if term:
                        issue("outside_frame", f"「{term}」指向已核对在画外的{label}。",
                              line=number, text=raw, term=term)
                continue
            relation = row.get("geometry_relation")
            if relation is not None and (not isinstance(relation, str) or relation not in verified_relations):
                issue("geometry_relation", f"「{label}」关联的 Blender 空间关系未测实。")
            if not any(pattern.search(value) for _, pattern in patterns for _, _, value in lines):
                issue("missing_visual", f"实际提示词没有交代「{label}」。")
    return {**report, "status": "blocked" if issues else "pass"}


def require_pass(report):
    if report and report["status"] == "blocked":
        raise ScenePromptError(report)
    return report


def command(args):
    from shot_preflight import read, save_receipt

    plan_path = Path(args.plan).resolve()
    prompt_path = Path(args.prompt).resolve() if args.prompt else None
    node_path = Path(args.node_readback).resolve() if args.node_readback else None
    out = Path(args.out).resolve()
    if out in (plan_path, prompt_path, node_path) or out.suffix.lower() != ".json":
        raise ValueError("场景提示词回执须写入独立 JSON。")
    plan = read(plan_path)
    snapshot = read(node_path) if node_path else None
    if snapshot is not None:
        prompt = snapshot.get("node", snapshot).get("data", {}).get("params", {}).get("prompt")
    elif prompt_path:
        prompt = prompt_path.read_text(encoding="utf-8-sig")
    else:
        prompt = render_prompt(plan, plan_path.parent)
    report = check(plan, plan_path.parent, prompt, snapshot=snapshot, blender=args.blender, force=True)
    save_receipt(out, report)
    require_pass(report)
    print(f"{report['shot']} 已通过场景提示词检查。")
