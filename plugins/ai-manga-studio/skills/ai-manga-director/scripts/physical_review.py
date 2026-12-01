"""Keep observed blocking failures reusable and bind motion review to the actual take."""
import hashlib
import json
import os
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import unicodedata

from director_contract import digest, project_context


RULE = "SET.PHYSICAL_BLOCKING"
RISK_CUES = re.compile(
    r"穿过(?:门|洞|人群|狭窄)|挤过|侧身通过|翻过(?:栏杆|墙)|跨过|"
    r"钻进|钻出|拥抱|搀扶|扛起|抱起|(?:推|拉)开(?:门|窗)|"
    r"\b(?:squeezes? (?:past|through)|ducks? (?:under|through)|climbs? over|vaults? over|embraces?|hugs?)\b", re.I)
FIELDS = ("failure", "principle", "question", "source", "counterexample")
CHIP = re.compile(r"\{\{(?:Node [^{}\n]+|(?:Image|Video|Mixed|Audio|Text) \d+)\}\}")
SCHEMA = "CREATE TABLE IF NOT EXISTS lessons (id TEXT PRIMARY KEY, spec TEXT NOT NULL)"


def prompt_digest(prompt):
    text = re.sub(r"[ \t]*<ref>[ \t]*", "<ref>", CHIP.sub("<ref>", prompt)).strip()
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf8")).hexdigest()


def lesson_db(project_root, scope):
    if scope == "project":
        if not project_root:
            raise ValueError("请指定含 project.json 的项目。")
        return Path(project_root) / "review" / "physical-lessons.sqlite3"
    if scope != "user":
        raise ValueError("未知的经验范围。")
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return home / "ai-manga-studio" / "physical-lessons.sqlite3"


def store_lesson(spec, project_root, scope):
    if not isinstance(spec, dict) or not all(isinstance(spec.get(k), str) and spec[k].strip() for k in FIELDS):
        raise ValueError("经验需写明原镜及帧段、实际问题、适用原则、复查问题和一个不适用的情形。")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,96}", str(spec.get("id", ""))):
        raise ValueError("经验 id 需为稳定的字母数字短名。")
    cues = spec.get("cues")
    if not isinstance(cues, list) or not cues or not all(isinstance(c, str) and len(c.strip()) >= 2 for c in cues):
        raise ValueError("cues 需要能定位动作的短语。")
    clean = {key:spec[key].strip() for key in ("id", *FIELDS)}
    clean["cues"] = sorted({v.strip() for v in cues})
    when = spec.get("when_events", [])
    if not isinstance(when,list) or not all(isinstance(v,str) and v.strip() for v in when):
        raise ValueError("when_events 须为适用动作类型的列表。")
    if when:
        clean["when_events"] = sorted(set(when))
    payload = json.dumps(clean, ensure_ascii=False, sort_keys=True)
    db = lesson_db(project_root, scope)
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(SCHEMA)
        conn.execute("INSERT INTO lessons VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET spec=excluded.spec",
                     (clean["id"], payload))
    return db


def remember_return(review_sources, subject, base):
    """Learn only from structured observations attached to this rejected media version."""
    root = project_context(base)[1]
    saved = {}
    for row in review_sources:
        if row.get("sha256") != subject:
            continue
        if not any(row.get(k) in ("rejected","rejected_by_user") for k in ("status","user_verdict")):
            continue
        for item in row.get("physical_lessons", []):
            store_lesson(item, root, "project")
            saved[item["id"]] = subject
    return saved


def lessons(root, lines, triggers):
    matches = {}
    for scope in (("user", "project") if root else ("user",)):
        path = lesson_db(root, scope)
        if not path.is_file():
            continue
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            for name, raw in conn.execute("SELECT id,spec FROM lessons ORDER BY id"):
                item = json.loads(raw)
                if item.get("when_events") and not set(item["when_events"]).intersection(triggers):
                    continue
                if any(has_cue(c, text) for c in item["cues"] for text in lines):
                    revision = hashlib.sha256(raw.encode("utf8")).hexdigest()
                    matches[scope + "/" + name] = {"revision":revision, "question":item["question"],
                                                   "principle":item["principle"], "counterexample":item["counterexample"]}
    return matches


def has_cue(cue, text):
    cue = unicodedata.normalize("NFKC",cue).strip().casefold()
    text = unicodedata.normalize("NFKC",text).casefold()
    left = r"(?<![a-z0-9])" if cue[0].isascii() and cue[0].isalnum() else ""
    right = r"(?![a-z0-9])" if cue[-1].isascii() and cue[-1].isalnum() else ""
    return re.search(left + re.escape(cue) + right, text) is not None


def action_lines(plan, prompt):
    result = []
    for seg in plan.get("segments", []):
        if isinstance(seg, dict):
            result.extend(seg[k] for k in ("action", "performance") if isinstance(seg.get(k), str))
    sound_section = False
    for raw in (prompt or "").splitlines():
        line = raw.strip().casefold()
        if line.startswith("【"):
            sound_section = bool(re.fullmatch(r"【(?:声音约定|对白|音效|音乐)】", line))
            continue
        # An actor quoting a future action does not enact it in this shot.
        if sound_section or re.match(r"^(对白|台词|声音|音效|dialogue|sound)\s*[:：]", line, re.I):
            continue
        result.append(re.sub(r"“[^”]*”|「[^」]*」", "", line))
    return result


class PhysicalGateError(ValueError):
    rule = RULE

    def __init__(self, result):
        self.physical_blocking = result
        super().__init__("；".join(result["issues"]))


def inspect(plan, base, prompt, *, blender=None):
    if "ue_previs" in plan:
        import ue_previs_lint
        return ue_previs_lint.inspect(plan, Path(base or ".").resolve())
    from physical_blocking import inspect_physical_blocking
    base = Path(base or ".").resolve()
    report = inspect_physical_blocking(plan, base, prompt=prompt, blender=blender)
    try:
        observation = review(plan, base, prompt, report)
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
        observation = {"issues":[str(exc)]}
    if observation:
        report["motion_review"] = observation
        report["issues"].extend(observation["issues"])
        report["status"] = "blocked" if report["issues"] else "pass"
    return report


def require(report):
    if report["status"]=="blocked":
        raise PhysicalGateError(report)
    return report


def command(args):
    from director_contract import render_prompt
    from shot_preflight import read, save_receipt
    plan_path = Path(args.plan).resolve(strict=True)
    plan = read(plan_path)
    base = plan_path.parent
    output = Path(args.out).resolve()
    if output.suffix.lower() != ".json" or output in {Path(p).resolve() for p in (plan_path,args.prompt,args.node_readback) if p}:
        raise ValueError("请将核验回执保存为单独的 JSON 文件。")
    prompt = Path(args.prompt).read_text(encoding="utf-8-sig") if args.prompt else ("" if "ue_previs" in plan else render_prompt(plan,base))
    if args.node_readback:
        snap = read(args.node_readback)
        node = snap.get("node",snap)
        text = node.get("data",{}).get("params",{}).get("prompt")
        if not isinstance(text,str) or not text.strip() or (plan.get("canvas_node") and node.get("id")!=plan["canvas_node"]):
            result = {"rule":RULE,"status":"blocked","issues":["缺少本镜实际节点正文。"]}
            save_receipt(output,result)
            require(result)
        if prompt_digest(text)!=prompt_digest(prompt):
            result = {"rule":RULE,"status":"blocked","issues":["实际节点导演词与本地待拍版本不同。"]}
            save_receipt(output,result)
            require(result)
        prompt = text
    report = inspect(plan,base,prompt,blender=args.blender)
    save_receipt(output,report)
    require(report)
    print(report["status"])


def lesson_command(args):
    from shot_preflight import read
    root=project_context(args.project)[1]
    path=store_lesson(read(args.case), root, args.scope)
    print(path)


def frames_command(args):
    from shot_preflight import read
    import cv2
    path = Path(args.plan).resolve(strict=True)
    output = Path(args.out).resolve()
    if output.suffix.casefold() != ".png":
        raise ValueError("关键帧图须保存为 PNG。")
    sheet = sheet_from_video(preview_path(read(path),path.parent), args.first, args.last)
    ok, encoded = cv2.imencode(".png",sheet)
    if not ok:
        raise ValueError("生成关键帧图失败。")
    output.parent.mkdir(parents=True,exist_ok=True)
    encoded.tofile(output)
    print(digest(output))



def preview_path(plan, base):
    file = plan.get("source_files", {}).get("preview")
    if not isinstance(file, str) or not file:
        raise ValueError("缺少本镜原机位预演。")
    local = Path(base) / file
    root = project_context(base)[1]
    path = (local if local.is_file() or root is None else root / file).resolve(strict=True)
    if not path.is_file():
        raise ValueError("预演文件无法读取。")
    return path


def sheet_from_video(path, first, last):
    """Sample evenly across the declared interval from decoded source frames."""
    import cv2
    import numpy as np
    if type(first) is not int or type(last) is not int or not 0 <= first < last:
        raise ValueError("请给出动作起点和结束帧。")
    movie = cv2.VideoCapture(str(path))
    try:
        total = int(movie.get(cv2.CAP_PROP_FRAME_COUNT))
        if last >= total or not movie.isOpened():
            raise ValueError("审片区间超过实际预演或文件无法解码。")
        samples = sorted({round(first + (last-first)*i/8) for i in range(9)})
        thumbs = []
        for frame in samples:
            movie.set(cv2.CAP_PROP_POS_FRAMES, frame)
            ok, pixels = movie.read()
            if not ok or pixels is None:
                raise ValueError(f"预演 F{frame} 无法解码。")
            h, w = pixels.shape[:2]
            scale = min(320/w, 180/h)
            pic = cv2.resize(pixels, (max(1, round(w*scale)), max(1, round(h*scale))), interpolation=cv2.INTER_AREA)
            cell = np.zeros((204,320,3), dtype=np.uint8)
            px,py = (320-pic.shape[1])//2, (180-pic.shape[0])//2
            cell[py:py+pic.shape[0],px:px+pic.shape[1]] = pic
            cv2.putText(cell, f"F{frame:03}", (8,198), cv2.FONT_HERSHEY_SIMPLEX,.5,(225,225,225),1,cv2.LINE_AA)
            thumbs.append(cell)
    finally:
        movie.release()
    while len(thumbs) % 3:
        thumbs.append(np.zeros_like(thumbs[0]))
    return np.vstack([np.hstack(thumbs[i:i+3]) for i in range(0,len(thumbs),3)])


def review(plan, base, prompt, physical):
    if plan.get("workflow", "film") not in ("film","drama","narrative") and not plan.get("physical_blocking"):
        return None
    root = project_context(base)[1]
    lines = action_lines(plan, prompt)
    matched = lessons(root, lines, physical.get("triggers", []))
    cues = sorted({m.group() for line in lines for m in RISK_CUES.finditer(line)})
    declared = plan.get("physical_risks") or []
    if not isinstance(declared, list) or not all(isinstance(q,str) and q.strip() for q in declared):
        raise ValueError("physical_risks 应写本镜具体的物理问题。")
    # A filmed performance still needs an open-ended look when its particular
    # failure mode has never appeared in the catalogue.
    sources = plan.get("source_files") or {}
    staged_performance = bool(sources.get("scene") and sources.get("preview") and plan.get("segments")
                              and (plan.get("identity_map") or plan.get("cast") or
                                   any(isinstance(row,dict) and (row.get("entry_state") or {}).get("characters")
                                       for row in plan["segments"])))
    if not (physical.get("triggers") or cues or matched or declared or staged_performance):
        return None
    result = {"matched_lessons":matched, "movement_cues":cues, "shot_questions":declared,
              "staged_performance":staged_performance, "issues":[]}
    try:
        record = plan.get("physical_motion_review")
        if not isinstance(record, dict):
            raise ValueError("缺少本镜动作审片。看原速预演及关键帧，核对身体与环境接触、动作连续性和被遮住的部分。")
        path = preview_path(plan,base)
        if record.get("preview_sha256") != digest(path) or record.get("prompt_sha256") != prompt_digest(prompt):
            raise ValueError("预演或实发词已变，请复核新版本。")
        first, last = record["first"], record["last"]
        sheet = sheet_from_video(path, first, last)
        import cv2
        import numpy as np
        ref = record["sheet"]
        image = (Path(base)/ref["path"]).resolve(strict=True)
        if image.suffix.casefold() != ".png" or digest(image) != ref["sha256"]:
            raise ValueError("关键帧图与审片时的版本不一致。")
        saved = cv2.imdecode(np.fromfile(image, dtype=np.uint8), cv2.IMREAD_COLOR)
        if saved is None or not np.array_equal(saved, sheet):
            raise ValueError("关键帧图与本版预演的实际时间段不符。")
        count = round(float(plan["duration_seconds"])*float(plan["fps"]))
        if first!=0 or last!=count-1:
            raise ValueError("本镜动作审查须覆盖完整镜头，避免略去进出或穿越的中段。")
        for field in ("primary_question","support_and_path","motion_and_intersections","camera_and_occlusion"):
            statement=record.get(field)
            if not isinstance(statement,str) or len(statement.strip())<8 or len(set(statement.strip()))<5:
                raise ValueError("指出这场表演最值得查的具体问题，再记录画面中的承重、动作与穿插、可见范围。")
        if record.get("verdict")!="clear":
            raise ValueError("原速审片仍有待修动作、穿插或画面不足以判定关键事件。")
        answers = record.get("lesson_answers", {})
        if not isinstance(answers,dict):
            raise ValueError("经验观察格式无效。")
        for key, item in matched.items():
            answer=answers.get(key,{})
            if not isinstance(answer,dict) or answer.get("revision")!=item["revision"] or len(str(answer.get("observation","")).strip())<8:
                raise ValueError("此镜匹配的退片经验缺少本版观察：" + key)
        result.update(first=first,last=last,preview_sha256=record["preview_sha256"],sheet_sha256=ref["sha256"])
    except (ValueError, TypeError, KeyError, OSError) as exc:
        result["issues"].append(str(exc))
    return result
