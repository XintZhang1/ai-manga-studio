"""Character counts and completed, comparable LibTV takes for staged dramatic action."""
import hashlib
import json
import re
from pathlib import Path
from acting_budget import UNSPECIFIED, check_acting_budget


class PromptDetailError(ValueError):
    rule = "PROMPT.DETAIL"


def database():
    path = Path(__file__).resolve().parents[1] / "assets" / "film-prompt-comparables.json"
    return json.loads(path.read_text("utf-8-sig"))


def observed_budget(model, mode, unit):
    matches = [r for r in database()["observed"] if r["model"] == model and r["mode"] == mode
               and r["unit"] == unit and r["completed"] and (r.get("task") or r.get("task_sha256")) and r.get("prompt_sha256")]
    return max(matches, key=lambda r: r["length"], default=None)


def measure(plan, prompt, model, mode, live=None, *, limit=UNSPECIFIED, unit="codepoints"):
    if live is not None:
        params = live.get("node", live).get("data", {}).get("params", {})
        if params.get("prompt", "").strip() != prompt.strip():
            raise PromptDetailError("字数必须来自待生成节点图片占位符替换后的实际文字。")
    text = prompt.strip()
    measured = {"actual_codepoints": len(prompt), "trimmed_codepoints": len(text), "han_characters": len(re.findall(r"[\u3400-\u9fff]", text)),
                "prompt_sha256": hashlib.sha256(prompt.encode("utf8")).hexdigest(), "mode": mode}
    budget = check_acting_budget(plan, prompt, limit=limit, unit=unit)
    if budget is not None:
        measured["acting_budget"] = budget
    segments = plan.get("segments", [])
    seen = set()
    fields = {k: 0 for k in ("camera", "action", "performance", "sound", "acting_card")}
    per_beat = []
    for seg in segments:
        row = {}
        for key in fields:
            values = seg.get("performance_card", {}).values() if key == "acting_card" else [seg.get(key, "")]
            n = 0
            for value in values:
                # A repeated state, heading, source ID or reused paragraph cannot fill an acting beat.
                for line in re.split(r"(?<=[。！？])|\n", str(value)):
                    normalized = re.sub(r"\{\{[^}]*\}\}|【[^】]*】|\b[A-Z]+\d+\b|\s+", "", line).strip("。；， ")
                    if normalized and normalized not in seen:
                        seen.add(normalized)
                        n += len(normalized)
            row[key] = n
            fields[key] += n
        per_beat.append(dict(start=seg["start"], end=seg["end"], unique_fields=row))
    measured.update(beats=len(segments), unique_fields=fields, per_beat=per_beat)
    from white_model_contract import uses_on_camera
    from previs_direction import selected, window_line
    if selected(plan):
        white = plan["director_contract"]["white_model"]
        windows = white["performance_windows"]
        actual = set(text.splitlines())
        if not windows or any(window_line(window) not in actual for window in windows):
            raise PromptDetailError("白模主导稿的实际输入缺少分时表演。")
        end = round(plan["duration_seconds"] * plan["fps"])
        if windows[-1]["last"] + 1 != end:
            raise PromptDetailError("白模主导实发表演未覆盖镜尾。")
        measured.update(coverage_frames=end, delivered_performance_windows=len(windows),
                        local_staging_beats=len(segments))
        return measured
    if uses_on_camera(plan):
        # In a spatial previs take, check the photographed action over the actual frames.
        # A previous action scene's word density says little about a held reaction.
        fps = plan.get("fps", 24)
        next_frame = 0
        for seg in segments:
            first, end = (round(seg[key] * fps) for key in ("start", "end"))
            if first != next_frame or end <= first:
                raise PromptDetailError("镜内表演的分拍帧段须连续。")
            for key in ("camera", "action", "performance"):
                line = str(seg.get(key, "")).strip()
                if not line or line not in text:
                    raise PromptDetailError(f"F{first:03} 的 {key} 未进入实际导演词。")
            next_frame = end
        if not segments or next_frame != round(plan["duration_seconds"] * fps):
            raise PromptDetailError("分拍未覆盖本镜首尾。")
        measured["coverage_frames"] = next_frame
        return measured
    return measured

