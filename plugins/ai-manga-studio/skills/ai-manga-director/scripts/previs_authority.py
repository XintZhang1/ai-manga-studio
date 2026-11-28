"""Validate what the video model actually sees in a single continuous previs take."""
import re

import previs_direction
from previous_shot_reference import is_previous


class CameraPromptError(ValueError):
    rule = "PROMPT.PREVIS_AUTHORITY"


# Positive, independent camera or blocking commands. Observed visibility and actor
# gestures ("把罐子推近一点") are allowed. Canonical source attribution is checked separately.
CAMERA = re.compile(
    r"(?:切到|切至|切回|转到(?:房|双人|两人|人物|近景|中景|全景|特写)|硬切|闪切|跳切|转场到|换成(?:近景|远景|全景|特写)|给.{0,8}特写|"
    r"(?:推|拉|切)(?:成|到|至)(?:大?特写|中景|近景|远景|全景)|"
    r"(?:特写|近景|全景|俯拍|仰拍|越肩)(?:镜头|画面)|"
    r"(?:镜头|机位|摄影机|相机|焦距|景别|画面)(?:从|向|沿|立即|瞬间|突然|缓缓|快速|迅速|慢慢|开始|逐渐|改为|改成|转为|转成|移至|来到|降到|落到|对准|转向|跟随|切换|跟拍|推近|拉远|推进|绕行|穿过|移动|升起|俯冲|变焦)|"
    r"(?:世界坐标|机位坐标|LookAt|FOV)\s*[=:：\d(（]|\(\s*-?\d+(?:\.\d+)?\s*[,，]\s*-?\d+(?:\.\d+)?\s*[,，]\s*-?\d+(?:\.\d+)?\s*\)|"
    r"(?:摇镜|移镜|升格|变焦至|推轨|甩镜|环绕拍摄|另起机位|重新构图)|"
    r"(?:改用|切换到|切换为|镜头为|焦距为|焦距改为)\s*\d+\s*(?:mm|毫米)|"
    r"\b(?:cut to|hard cut|smash cut|zoom (?:in|out)|dolly (?:in|out)|whip pan|rack focus|"
    r"camera (?:pans?|pushes|tracks?|tilts?|moves?|cuts?|flies|swings?))\b)", re.I)
RESTAGE = re.compile(r"(?:改站到|重新站位|凭空出现|瞬移至|跳到另一个场景|(?:布景|房子|房屋|陶摊|建筑|背景)(?:瞬间|突然)(?:变为|换成|移动|消失))")
NEGATED = re.compile(r"(?:不要|不可|不得|不应|禁止|没有|避免|不|never |no |without )\s*$", re.I)


def verify(plan, prompt):
    white = plan["director_contract"]["white_model"]
    videos = [r for r in plan["references"] if r.get("kind") == "video"]
    cameras = [r for r in videos if not is_previous(r)]
    if len(cameras) != 1 or cameras[0]["id"] != white["reference"]:
        raise CameraPromptError("全镜的摄影依据须绑定唯一的完整白模视频。")
    previs_direction.sections(prompt)
    before, _, remainder = prompt.partition("【素材与占位】")
    style = white.get("take_style", "")
    if not isinstance(style,str) or not style.strip() or "\n" in style or not remainder:
        raise CameraPromptError("全局摄影只保留一次白模职责和一行当镜气氛。")
    expected = ["【白模与摄影】", previs_direction.AUTHORITY, previs_direction.PERFORMANCE, style.strip()]
    if [line.strip() for line in before.splitlines() if line.strip()] != expected:
        raise CameraPromptError("白模摄影段多出独立运镜或缺少约定的摄影职责。")
    if any(prompt.count(line) != 1 for line in expected[:3]):
        raise CameraPromptError("摄影和真人表演的职责各声明一次。")
    for line in (style + "\n" + remainder).splitlines():
        for pattern in (CAMERA, RESTAGE):
            for match in pattern.finditer(line):
                if not NEGATED.search(line[:match.start()]):
                    raise CameraPromptError("实发文字另行安排了摄影或布景：" + match.group())
    windows = white["performance_windows"]
    actual = [line.strip() for line in remainder.partition("【分时表演】")[2].splitlines() if line.strip()]
    if actual != [previs_direction.window_line(w) for w in windows]:
        raise CameraPromptError("实际时间轴须逐拍等于已核验的可见表演和白模地标。")
    return {"authority_statements": 1, "camera_sources": 1,
            "performance_windows": len(actual), "landmark_cues": sum(len(w.get("cues",[])) for w in windows)}
