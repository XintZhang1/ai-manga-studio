# AI 漫剧导演工作台 3.0

用真实人物和场景参考制作 Seedance 2.5 剧情镜头。模型填写人物、场景、素材职责、表演和对白 JSON。本地编译器按火山引擎教程核验并编译一次，官方 `sd25-pe` 负责最后的提示词。导演收到实际画布草稿并批准后再生成。全程无白模。[火山引擎官方教程](https://docs.volcengine.com/docs/ark/seedance-2-5-prompt-guide?lang=zh)

## 安装

```sh
codex plugin marketplace add XintZhang1/ai-manga-studio
codex plugin add ai-manga-studio@ai-manga-studio-marketplace
python -m pip install jsonschema
npx --yes skills@latest add "https://arkdocs.tos-cn-beijing.volces.com/skills/" --skill sd25-pe --agent codex --global --yes
```

使用 Python 3.11 或更新版本。在 Codex 中调用 `$ai-manga-director`。LibTV 用于实际画布与生成，飞书使用项目配置的审稿会话。Blender 可以安排摄影、标记动作和剪辑实际回片。

## 制作一个镜头

给导演原剧本、已经确定的分镜、演员定妆和场景依据。如果演员有独立的脸图与全身图，分别写清哪张锁定身份、哪张给出服装和身形。场景图定义座次、空间与光。每一拍说明谁注意到了什么、手里的道具怎样移动、另一人何时回应。一句对白可以放在动作完成后才说，镜长由这段表演决定。

1. 运行 `sd25-tools` 逐字核对教程和适用指令。`sd25-compile` 检查结构化 JSON 与原剧本，输出初稿。
2. 当前导演模型实际使用官方 `sd25-pe` 调优。`sd25-official` 逐字采用回包终稿，调优结果直接进入草稿节点。
3. 先创建 `run:false` 节点并回读，将完整终稿发飞书。每次生成或延长都等待导演对同一版本明确批准。回片使用 720p，可做单段 30 秒参考生成，并从选中原片的实际端点延长。
4. 导演选用已有回片时，用 `sd25-keep` 核对原片、原分镜和已经拍摄的提示词，直接回到那一版。

从[技能入口](plugins/ai-manga-studio/skills/ai-manga-director/SKILL.md)开始。具体字段、安装官方技能与送审命令见[制作手册](plugins/ai-manga-studio/skills/ai-manga-director/references/seedance25-compiler.md)。包内附[双人修表练习](plugins/ai-manga-studio/skills/ai-manga-director/assets/example/shot.json)，可在本地试编。既有项目的 Kling、舞蹈和后期工具保留[兼容入口](plugins/ai-manga-studio/skills/ai-manga-director/legacy-workflows.md)。
