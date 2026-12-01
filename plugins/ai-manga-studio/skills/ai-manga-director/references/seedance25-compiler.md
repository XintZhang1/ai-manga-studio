# 从导演 JSON 到正式节点

在技能目录以 Python 3.11 或更高版本运行 `python scripts/manga_project.py`，下列命令均接在该入口之后。编译使用 `jsonschema`。飞书审稿可用项目已配置的 MCP 服务。LibTV 账号、素材和授权由各项目提供。

## 教程与官方优化器

`sd25-tools` 给出校读过的官方全文、本地路径、SHA-256 和 55 条可检索指令。比如 `sd25-tools --tool combine` 读取组合参考，`sd25-tools --tool append` 读取续写。首次获取后每次编译先核对全篇。用 `sd25-tools --refresh` 与上游原文比对。目录保留官方教程介绍的所有方法，3.0 的实际制作选项使用无白模素材。获取官方技能的命令来自[火山引擎教程](https://docs.volcengine.com/docs/ark/seedance-2-5-prompt-guide?lang=zh)。

```sh
npx --yes skills@latest add "https://arkdocs.tos-cn-beijing.volces.com/skills/" --skill sd25-pe --agent codex --global --yes
```

编译结果中的 `optimizer.path` 指向 `sd25-pe/SKILL.md`。它是供当前模型执行的官方指令技能。按它自己的更新步骤、素材盘点、主任务模板和最终自检实际调优。

## 一次初编

`init 项目目录 --title 剧名 --canvas 画布UUID` 建立项目。把实际剧本放进项目并登记原始字节散列。生产用表演数据参照[JSON Schema](../assets/seedance25-shot.schema.json)。每份画布素材填写实际节点、媒体种类、用途、归属人物或场景和采用范围。图在此镜只提供环境时，即使画上有人也要明确其职责。两个演员的脸、体态服装可以分图提供。同一张图足以认清一人时可以只用一张。实际素材要由导演或模型查看，格式验证只能核实声明和绑定。

角色用 `characters`，空间、灯光和环境声用 `scenes`。在 `beats` 中给定触发、具体动作、他人的可见反应、摄影与结束状态。道具跟随真实持有人。对话保留原句、说话人、画内外位置。剧本有说话人账本时，在项目用 `dialogue_ledger` 给出含 `speaker`、`text` 的文件。有账本时逐句保留完整原文。导演指定把一句话拆给相邻镜头时，填入 `source_span` 的账本行 `row` 与字符区间 `[start,end)`，均从零起算。没有指定秒点就写阶段，允许全段只有动作或一句话。

```sh
python scripts/manga_project.py sd25-compile shot.json --out initial.json
python scripts/manga_project.py sd25-official initial.json optimizer.json --out final.json
```

两条命令之间，由宿主实际执行官方 `sd25-pe`。将返回正文逐字保存在 `optimizer.json` 的 `optimized_prompt`；另存 `initial_sha256`（初编的 `record_sha256`）和 `skill_sha256`（实际加载的官方文件散列）。若有调优后的 JSON，可直接放入同一回包归档。第二条命令只读检查，直接传递官方正文。新文件名可保留每个版本，重复保存相同字节可重入。

[双人修表练习](../assets/example/shot.json)含五张占位编号的参考图、四段表演和一句原始对白。可用 `sd25-compile assets/example/shot.json --out initial.json` 本地试编。练习编号仅用于说明；准备实际节点时填写自己画布中已核对的素材。

## 选择生成操作

- 开新场用 `operation=new`，有真实参考时走组合参考；固定首帧、首尾帧或有序关键帧按实际任务选择。素材上的运镜、主体外观与声音各自说明用途。
- 同场向后接用 `append`，向前补用 `prepend`。指定源视频，分别填接点画面、声音、运动。`ratio=adaptive`，指定要增加的 4 至 30 整数秒。静态接点只按需选一张实际端点图。
- 改动已有画面或声音用 `edit_visual` 或 `edit_audio`，登记唯一母版、增改删与保留范围。填 `ratio=adaptive`、`duration=-1`，编译器映射到 LibTV 对应参数。多素材剪辑与双端转场使用 `montage` 和 `transition`。
- 画布接受的参数取自当前 LibTV 模型契约；传节点引用并接上原件。正式草稿取 `final.json` 内的 `request`，保留 `run:false` 和幂等键。

## 逐镜送审

1. 用 LibTV `read_node` 保存刚建成的真实节点。运行 `sd25-readback final.json node.json --out checked.json`，逐字核验并还原素材编号。
2. 在已授权会话用 `ai_manga_feishu_review.send_prompt_rehearsal(project_dir,readback_file)` 发送，保存实际回执 `feishu.json`。回执绑定节点、参数、原件和终稿版本。
3. 等导演直接回复该预演。用 `get_prompt_approval(project_dir,readback_file,receipt_file)` 读取，保存 `director_approval` 为 `approval.json`。导演在当前 Codex 对话明确批准时，可用 `sd25-chat-approval checked.json feishu.json user-turn.json --out approval.json` 记录实际用户事件的 `role`、`chat_id`、`message_id`、`text` 和关联的 `preview_message_id`。
4. 回读原节点为 `latest.json`。运行 `sd25-run final.json latest.json feishu.json approval.json --out run.json`，再把请求交给 LibTV。项目 `shelved_nodes` 内的节点保留在画布。重新改动的草稿另发预演、另获批准。
5. 下载平台交付的原件，核验媒体及 SHA-256。导演选用后，延长引用该回片的实际节点。Blender 使用原声与原画面排剪。

## 回到已经选用的镜头

`sd25-keep bundle.json --out selected.json --prompt-out prompt.txt` 只读核对一条成功回片的来源，输出可复验的选用记录和逐字终稿。索引的 `shot`、`initial`、`optimizer`、`final`、`snapshot`、`dispatch`、`task`、`video` 分别指向原始分镜、初编、官方回包、终稿、真实节点回读、生成受理回执、成功任务回读和本地原片，路径以索引为准。用实际下载核验值填写 `video_sha256`；同一任务有多条视频时以 `resource_id` 指定原件，并用 `download` 指向实际下载核验记录。记录需含 `node`、`resource_id` 和文件 `sha256`，可附来自服务端的 `original_url`。使用 `--out` 时会在本项目登记所选原件。接拍草稿和实际运行都回读同一 Resource；平台只返回 URL 时核对已登记的原件地址。该操作无须重新编译、调优或生成。
