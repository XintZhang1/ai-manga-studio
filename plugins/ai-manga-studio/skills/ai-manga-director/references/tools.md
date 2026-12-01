# 本地工具与文件合同

这些命令用于早期项目。新建 Seedance 2.5 镜头请用[3.0 制作手册](seedance25-compiler.md)。

仅在需要执行时读。项目管理脚本使用 **Python 3.11+ 标准库**；人物检查/渲染脚本在 **Blender 自带 Python** 中运行。回片和直切需要 FFmpeg，可复用 LibTV 原插件自带的 `.r/2/f.exe` 或其他已安装版本。可灵远程操作复用已安装的 Kling AI 插件，本地工具不直接提交。视频研究时的 Whisper/大模型不是运行依赖。

下列命令为 PowerShell 示例，`$skillRoot` 指向当前实际安装的 `ai-manga-director` 目录，不假定缓存路径永久不变。Codex 应替用户执行本地准备，已连接的平台由插件执行授权生成，用户审阅作品与创作选择。

## 建项目与盘点

```powershell
$skillRoot = 'C:\path\to\ai-manga-director'
python "$skillRoot\scripts\manga_project.py" init 'C:\path\to\MyManga' --title '作品名'
python "$skillRoot\scripts\manga_project.py" inventory --root 'E:\World' --out 'C:\path\to\MyManga\assets\inventory_v001.json'
```

`init` 拒绝覆盖非空目录；接续现有项目应读当前交接。生成 `project.json`、`HANDOFF.md`、阶段文件夹及 `SH001.example.json`。示例带虚构故事和不存在的参考路径，必须替换为用户项目与真实素材，不会自动调用生成。

新项目默认 `character_workflow:proxy_layout_v1`，Blender用规则物体做站位、净空和摄影机预演。`asset_confirmations`初始待确认。先展示人物与背景实际图片，再把真实用户确认及对应路径/哈希登记。未确认只做本地方案，不上传、不生成。

已有剧情白模需要逐物编号时，用 Blender 运行 `white_model_inventory.py` 读取本镜工程，再用 `white_model_contract.py` 将编号、固定关系及模型补全范围写回原来的三层导演词。完整命令和触肩例子见[白模逐项编号](numbered-white-model.md)。

## 按需人物物理合同

仅用户另行要求建模/物理时执行 [物理工作流](dance-physics-preproduction.md)，1A接续读 [实际缺口](case-1a-physics-status.md)。已有项目/新增人物：

```powershell
python "$skillRoot\scripts\manga_project.py" physics-init 'C:\path\to\MyManga' --character C01
```

只新建对应合同并更新项目映射；已有合同拒绝覆盖，直接读取续接。已有同名合同不需重复初始化；默认视频项目没有物理合同。`asset_id`可以是1A，不能把C01当作资产目录名。

合同中的 `scope_id` 与镜头的 `physics_scope_id` 一致，并在 `scope` 记录人物、场景、动作版本及原片时间区间。`source_inputs` 登记决定模拟结果的实际工程/动作/参数/缓存等路径与SHA256；所有路径相对合同文件或使用绝对路径。每类分别记录：

```json
{
  "status": "partial",
  "scope_id": "1A-v009-dance-24to32-scene01-v001",
  "observations": "真实细分衣面初态无穿插；衣物落稳尚未通过，不能晋升。",
  "evidence": [{"path": "实际报告路径", "sha256": "从实际文件计算的SHA256"}]
}
```

五类键为 `clothing_footwear`、`muscle_soft_tissue`、`facial_expression`、`movement_dynamics`、`environment_interaction`。状态 `pending/partial/failed/passed` 由真实结果填写；程序不会接受模拟。`blockers` 保留未完成项，不能为过检查删除仍存在的问题。

通过后在 `motion_exports` 为实际物理MP4登记 `path/sha256/reference_id/scope_id`；其 `reference_id` 必须绑定镜头中同一文件。身份图另用 `identity_map`，不得将静态美图作为运动证据。`source_inputs`必须覆盖会使本次证据失效的真实依赖；脚本不会推断工程所有隐藏依赖。发生改动时重新验证受影响项目。

普通 `package` 允许草稿并在页面/`character-physics.json`中显示未完成项。正式准备生成时使用：

```powershell
python "$skillRoot\scripts\manga_project.py" package 'C:\path\to\MyManga\shots\SH001.json' --for-generation --out 'C:\path\to\MyManga\handoffs\SH001_ready_v001'
```

仅`physics_first_v1`项目要求五类当前范围都为passed、实际观察/证据存在、SHA256匹配、阻塞清空、物理视频绑定准确；拒绝时不创建交接目录。还需按原流程核对平台能力/素材规格。`prepared_not_submitted`仍表示未提交；`package_purpose`区分draft/generation，`character_physics.ready`仅指已记录前置证据完整，不是自动物理评判。旧项目普通打包保持可用但不声明物理通过，进入本次流程须先 `physics-init`。脱离项目的镜头可显式指定 `character_workflow` 与 `character_contracts: {"C01":"相对镜头的合同路径"}`。

可灵新项目在 `init` 后加 `--platform KlingAI`，使用 `shot.kling.example.json` 模板及固定完整模型 `kling-video-v4_0`。未指定时保持 LibTV 默认；旧项目无需迁移。若同一作品某些镜头使用另一平台，在该镜头文件里明确 `platform/model`，不静默改整个项目。

`inventory` 列出原生模型、压缩包和未完成下载；不展开压缩包，也不自动认定骨架/授权。输出用新文件名，保留历史扫描。

## Blender 原生检查与静态参考

先 `inspect`，根据真实对象/集合选参数，再 `render`。源文件不保存覆盖。

```powershell
& 'E:\World\blender\blender.exe' --background --disable-autoexec 'D:\项目\角色.blend' --python "$skillRoot\scripts\blender_reference.py" -- inspect --out 'D:\项目\角色检查_v001.json'
& 'E:\World\blender\blender.exe' --background --disable-autoexec 'D:\项目\角色.blend' --python "$skillRoot\scripts\blender_reference.py" -- render --target body --view front --style material --width 768 --height 1152 --out 'D:\项目\C01_front_v001.png'
```

`--camera CAMERA` 可用已有相机，不自动构图；否则 `--target` 是用来确定世界范围的身体网格。自动视角约定 Z 向上、正面 -Y，`front/side/back/face`；不符合源人物轴向时先改相机，不把背面图称正面。`--hide-collection` 可重复使用，必须根据原生检查指定真实集合。`--frame` 选择帧。

`material` 用 Cycles CPU、16 样本去噪的参考渲染；适合流程检查，不等同最终高质量母图。`clay` 用 Workbench。输出 PNG 与 `.render.json`（初始 `rendered_needs_visual_review`）。脚本不自动摆姿势、不修骨架、不换服装、不生成新人物角度的几何；得到图后必须看脸、身体、衣服和遮挡。

## 镜头计划与生成包

从 `assets/shot.example.json` 复制真实镜头；所需字段：

| 字段 | 内容 |
|---|---|
| `shot_id/title/intent` | 稳定 ID、标题、这个镜头的叙事目的 |
| `platform/model` | `LibTV` / `Seedance 2.5`；Kling完整制作默认`kling-video-v4_0`，仍需实时能力匹配 |
| `duration_seconds/ratio` | 正数；LibTV 最多 30 秒，可灵按所选模型定义；正整数宽高比 `16:9` 等 |
| `references` | 每项 `id/path/purpose`；可灵还要 `role`；文件必须存在，纯文生视频可无参考 |
| `identity_map` | Cxx 到实际参考 ID 列表；可灵还支持 `element:真实ID`；只映射身份 |
| `global_look/space_contract/audio_contract` | 全局画风、空间职责、声音约定 |
| `segments` | 连续覆盖 0 到总时长；每项 `start/end/camera/action/performance/sound` |
| `end_state/checks` | 下一镜头可接的末状态与可观察检查点 |

Kling另需：`model_policy` 固定用户模型且禁止回退；`identity_sources`登记原图路径/哈希；`references[].provenance`登记真实来源；`director_contract`全局制作说明、参考职责和道具约束；每段`performance_card/entry_state/exit_state`。详细字段与教学依据见 [严格导演合同](director-contract.md)。身份图不能由动态模型渲染擅自替代。单人物舞蹈默认用[双参考短镜头](dual-reference-dance.md)。scene_policy绑定确认后的场景母图，asset_confirmations记录两项实际版本。

```powershell
python "$skillRoot\scripts\manga_project.py" package 'C:\path\to\MyManga\shots\SH001.json' --out 'C:\path\to\MyManga\handoffs\SH001_v001'
```

LibTV 本地交接支持 PNG/JPEG/WebP、MP4/MOV、WAV/MP3/M4A；可灵准备使用 PNG/JPEG、MP4、WAV/MP3，并按当前上传工具与所选模型核实规格。此列表不是 LibTV 原生 Blender 插件接受格式的声明。禁止 `.blend` 当模型参考。脚本检查身份引用和时间覆盖，但不会理解全部语义冲突，Codex 仍需导演审查。

输出 HTML、素材副本、引用清单、提示词和内容哈希；已有交接目录不覆盖。另含asset-confirmation.json：任一图片未确认则禁止上传/生成。Kling只保留review_arguments供审阅；--for-generation会在创建目录前拒绝未确认资产。每次改动新建 v002 等。`prepared_not_submitted` 表示尚未提交。

### 可灵实时参数检查

参考职责、`generation.arguments/bindings/sound/shot_mode` 见 [可灵适配](kling-ai.md)。通过宿主调用 `who_am_i` 后，仅保存 `checked_at/mcpVersion/availableModels`，不要把用户账号字段写入能力快照。快照是本次检查的输入，不是永久能力表。

```powershell
python "$skillRoot\scripts\manga_project.py" package 'C:\path\to\MyManga\shots\SH001.json' --capabilities 'C:\path\to\MyManga\assets\kling-capabilities.json' --out 'C:\path\to\MyManga\handoffs\SH001_kling_v001'
```

可灵包另有 `kling-plan.json`。基础检查涵盖规范模型名、字段/枚举、必要输入、全部参考绑定、首尾帧职责、时间/画幅、声音冲突和动作源唯一性。媒体规格与组合限制等仍须按其中保存的供应商条件逐项核对。输出不是已授权或已提交任务。

不用 `--capabilities` 可先准备创作草稿，保留`director_contract.blockers`；提供实时能力时要求导演合同通过，否则不产生可提交计划。模型默认固定4.0；旧`live`草稿不能被发送。`director_contract.ready`、`asset_confirmation.ready`、按需物理、上传、费用授权和回片验收分别记录。只有人物与背景的真实版本都确认，才允许上传并在现有生成授权范围内提交。

### 可灵任务记录

`new-kling-trace` 生成一次 UUIDv7，同一目标复用。工具实际提交后用 `record-kling` 记录真实任务 ID；若响应没有 ID，用 `--unknown-outcome` 而不是假造 ID。记录只含任务标识/状态/模型/实际返回费用，不保存结果 URL 或票据。

```powershell
python "$skillRoot\scripts\manga_project.py" new-kling-trace
python "$skillRoot\scripts\manga_project.py" record-kling 'C:\path\to\MyManga' --shot SH001 --take take01 --trace-id '实际UUIDv7' --tool omni_ref_video --model '实时规范模型名' --generation-id '实际任务ID' --status '实际返回状态'
```

这只是把已发生的提交/查询结果追加至 `kling-tasks.jsonl`，不会提交或重试。费用只有提供商确实返回时才填 `--credits-consumed`。已有 ID 的 take 不允许被另一个任务覆盖；未知提交结果也要保留，不能换文件名规避重试授权。

## 回片与剪辑

```powershell
python "$skillRoot\scripts\manga_project.py" returned 'C:\path\to\MyManga' --file 'C:\path\to\downloads\SH001_take01.mp4' --shot SH001 --take take01 --ffmpeg 'D:\实际插件目录\libtv_blender_uploader\.r\2\f.exe'
```

生成 `returns/SH001_take01.mp4`、同名 `.review.json`，并追加 `returns.jsonl` 登记日志。**当前审查状态以 sidecar 为准**；JSONL 是不可变的入库事件，不会随审片自动更新。按 [审片流程](review-and-edit.md) 完成看听后，记录 `status/visual_review/audio_review/issues`，不改原始内容哈希。

可灵回片加 `--generation-id '实际任务ID'`，在审查记录关联来源任务。不能把云端 `succeeded` 状态直接改成镜头 `accepted`。LibTV 原有调用不受影响。

剪辑计划示例保存 `edit/cut_v001.json`，路径相对此文件：

```json
{
  "width": 1280, "height": 720, "fps": 24,
  "clips": [
    {"file": "../returns/SH001_take01.mp4", "in": 0, "out": 8},
    {"file": "../returns/SH002_take02.mp4", "in": 0.4, "out": 7.5}
  ],
  "join_reviews": [{"left_sha256":"第一镜实际指纹","right_sha256":"第二镜实际指纹","trim_us":[[0,8000000],[400000,7500000]],"file":"切点连续画格.mp4","cut_frame":12,"frame_playback":"切点逐帧回放.json"}],
  "production_lint": "剪接审查.json"
}
```

```powershell
python "$skillRoot\scripts\manga_project.py" assemble 'C:\path\to\MyManga\edit\cut_v001.json' --out 'C:\path\to\MyManga\delivery\cut_v001.mp4' --ffmpeg 'D:\实际插件目录\libtv_blender_uploader\.r\2\f.exe'
```

工具要求每条素材有同名 `.review.json`、`accepted` 状态、非空看听记录，且当前文件 SHA-256 与已审版本相符。统一分辨率/帧率、等比留边、48 kHz 双声道，再用 H.264/AAC 直切。缺音轨片段补静音。输出 `.assembly.json` 标记 `assembled_needs_final_review`；还需对完整成片看听验收。

## 当前交接模板

项目每个阶段完成时更新 `HANDOFF.md`：

```text
本次目标：
已认可的故事/人物/场景/镜头版本：
这次新增文件与来源：
实际检查结果（画面、声音、原生应用分别写）：
未完成或仍有问题：
用户当前需要做的具体一步：
下一位 Codex 从哪个文件、哪个状态接续：
```

不要为了更新记录而重跑已通过的生成。角色资产、参考图、预演、生成回片分别版本化；一个文件改名为“最终版”不构成验收。
