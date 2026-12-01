"""Load the reviewed first-party guide and select source lines before writing a shot."""
import hashlib
import json
import os
import tempfile
import urllib.request
from pathlib import Path


PAGE = "https://docs.volcengine.com/docs/ark/seedance-2-5-prompt-guide?lang=zh"
MARKDOWN = "https://docs.volcengine.com/docs/zh/ark/seedance-2-5-prompt-guide.md"
GUIDE_SHA = "d34e8fff4709df358f55fb0880d37737ce4fcf31e35fd60dc464307b9e88b485"

# The coordinates refer to the complete Markdown body, including tables and examples.
# Separate recommendations from constraints and production operations from text templates.
TOOLS = {
    "optimize": ("官方 sd25-pe 调优", "workflow", 7, 20),
    "long_take": ("单段长视频", "parameter", 22, 32),
    "subject": ("人物、物件、场景和声音身份", "reference", 38, 40),
    "motion": ("动作、表情、摄影与特效运动", "reference", 41, 41),
    "blockout": ("白模与外观、场景配合", "reference", 42, 42),
    "style": ("画面风格与主体", "reference", 43, 43),
    "audio": ("音乐、旋律、台词与音色", "reference", 44, 44),
    "board": ("宫格故事板与主体", "reference", 45, 45),
    "keyframes": ("按顺序传入独立关键帧", "reference", 322, 340),
    "semantic_ends": ("参考图中的起幅与落幅", "reference", 178, 186),
    "first": ("锁定实际首帧", "role", 68, 71),
    "first_last": ("锁定首帧和尾帧", "role", 68, 71),
    "visual_edit": ("增加、替换或删除画面元素", "edit", 1189, 1205),
    "image_edit": ("用图指定替换或添加的目标", "edit", 1207, 1243),
    "audio_edit": ("增加、修改、移除声音或改配音", "edit", 1245, 1257),
    "append": ("从原片实际尾帧向后延长", "extend", 1261, 1285),
    "prepend": ("向前延长至原片实际首帧", "extend", 68, 72),
    "montage": ("多素材一键成片", "reference", 1287, 1335),
    "transition": ("两条视频间补转场", "reference", 1337, 1355),
    "combine": ("叠加参考职责或分步处理", "routing", 51, 54),
    "locked": ("编辑、首尾和延长的参数与触发词", "required", 56, 72),
    "unlocked": ("分镜与关键帧的贴合程度", "routing", 74, 81),
    "input_limits": ("正式版和 Flash 的分项输入上限", "required", 83, 91),
    "asset_advice": ("数量、时长、视角、图片和 MOV 建议", "advice", 93, 105),
    "structure": ("素材、概述、事件顺序、持续条件", "writing", 107, 144),
    "mapping": ("每份素材的编号和采用范围", "writing", 146, 166),
    "edit_scope": ("编辑对象、时段与变化前后", "writing", 168, 176),
    "interval": ("连续整数秒区间", "timing", 188, 204),
    "timepoint": ("事件触发时间点", "timing", 206, 210),
    "relative": ("动作先后和相对时间", "timing", 212, 216),
    "negative_sound_text": ("字幕和各类声音的单独控制", "writing", 218, 230),
    "camera": ("景别、机位、运镜及对焦", "camera", 234, 242),
    "cut": ("转场触发点和转场方式", "camera", 244, 246),
    "performance": ("概括主要动作，以可见变化写表情", "character", 248, 252),
    "proxy_mapping": ("白模与各张参考图的对应", "reference", 254, 266),
    "coarse_blockout": ("粗粒度占位的运动与摄影", "reference", 957, 1045),
    "fine_blockout": ("精细模型的重渲染", "reference", 1047, 1071),
    "storyboard": ("线稿与概念分镜的不同用法", "reference", 268, 320),
    "versions": ("2.5 的时间、参考视角、画幅与 MOV", "advice", 342, 350),
    "style_mismatch": ("跨模型风格接续", "diagnosis", 356, 380),
    "glowing_eyes": ("自然人眼与可见反应", "diagnosis", 382, 434),
    "cast_swap": ("按登场顺序整理人物图和音色", "diagnosis", 436, 506),
    "spelling": ("正确文字图或按字母顺序呈现", "diagnosis", 508, 572),
    "subtitles": ("台词与语气分开，检查参考字幕", "diagnosis", 574, 674),
    "jpeg_decode": ("图片解码失败时规范采样或转 PNG", "media", 676, 694),
    "edit_duration": ("编辑时长偏差与输入帧数", "media", 696, 734),
    "complexity": ("把多步操作拆成独立任务", "routing", 736, 780),
    "reframe": ("重构画幅时改用参考生成", "routing", 782, 825),
    "texture": ("纹理异常时核查参考图尺寸", "media", 827, 847),
    "bgm": ("背景音乐控制与后期处理", "diagnosis", 849, 897),
    "translation": ("按角色、语种、台词和口型重配", "diagnosis", 899, 931),
    "audio_noise": ("排查描述引起的非剧情水声或回声", "diagnosis", 933, 949),
    "reference_examples": ("主体、运动、声音与风格示例出处", "example", 951, 955),
    "board_example": ("分镜图、人物与场景的完整例子", "example", 1073, 1139),
    "keyframe_example": ("多幅关键帧之间的连续变化", "example", 1141, 1187),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def source(refresh=False):
    root = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache")
    path = root / "ai-manga-studio" / "sources" / (GUIDE_SHA + ".md")
    if refresh or not path.exists():
        with urllib.request.urlopen(MARKDOWN, timeout=30) as response:
            data = response.read().decode("utf-8-sig").replace("\r\n", "\n").encode()
        if sha(data) != GUIDE_SHA:
            raise ValueError("官方正文与本版校读的原文不同。请复核新版原文及规则行号。")
        atomic_write(path, data)
    data = path.read_bytes()
    if sha(data) != GUIDE_SHA:
        raise ValueError("教程原文校验失败，请用 sd25-tools --refresh 重新获取。")
    return path, data.decode().splitlines()


def official():
    # The official package is a text skill for the host agent, not an inference API.
    for root in (Path.cwd()/".agents/skills", Path.home()/".agents/skills", Path.home()/".codex/skills"):
        path = root / "sd25-pe/SKILL.md"
        if path.is_file():
            data = path.read_bytes()
            body = data.decode("utf-8-sig")
            if "name: sd25-pe" in body and "owner: seedance" in body:
                version = next(line.split(":", 1)[1].strip() for line in body.splitlines() if "skill_version:" in line)
                return {"name":"sd25-pe", "version":version, "sha256":sha(data), "path":str(path)}
    raise ValueError("请从指南指定的火山引擎技能源安装 sd25-pe。")


def rules(selected, lines):
    result = {}
    for key in dict.fromkeys(selected):
        label, kind, first, last = TOOLS[key]
        original = "\n".join(lines[first-1:last])
        result[key] = {"name":label, "kind":kind, "lines":[first,last], "source_sha256":sha(original.encode())}
    return result


def catalog(args):
    path, lines = source(args.refresh)
    if args.tool:
        _, _, start, end = TOOLS[args.tool]
        print("\n".join(lines[start-1:end]))
        return
    print(json.dumps({"guide":PAGE,"sha256":GUIDE_SHA,"verbatim":str(path),"line_count":len(lines),
                      "instructions":rules(TOOLS, lines)},ensure_ascii=False,indent=2))
