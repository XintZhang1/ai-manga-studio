# 正式剧集逐镜制作

用正式台本开始新剧集时，在独立项目运行 `manga_project.py init <项目> --title <剧名> --series`。先据台本编排完整分镜，建共用 Blender 简体布景。然后运行 `manga_project.py series-setup <项目> --script <正式台本> --storyboard <分镜.json> --environment <共用布景.blend>`。分镜按 `rows[].id` 排序，三个原件按 SHA-256 登记。用 `--canvas <实际 LibTV 项目 ID>` 或已有的 `project.json.libtv_project_id` 绑定画布，回读与送拍时核对。布景、分镜和台本可沿用全片。当前镜以一条 720p 试镜送审。仅在导演已经提出新一轮制作请求后执行生成。

## 白模主导的实际提示词

### 场地与换场

用 `series-setup --scene-index <场地表> --script-extract <原分镜摘录> --sets <布景登记>` 登记正式数据。场地表的 `storyboard_sha256` 对应正式拍摄顺序。`shots[镜号]` 记录场次、开场地点、结束地点、换场判断和原文。跨场号的连续动作可写 `new_scene=false`。同场中的时空跳转写 `new_scene=true`。尚未确定的接点用 `join_status` 表示。镜内有未定位的切点时，在场次的 `pending_segments` 逐条登记 `shot`。`scenes[场次]` 列出地点与 `set_evidence`，每条证据含 `location, source, blender_scene, registered_objects, additional_requirements`。布景登记是数组，每项指定 `blend, sha256, dictionary` 与 `locations[地点].scene / anchors`。运行 `scene-coverage <项目> --out <报告.json>`。只要仍有未建地点或待补布景，命令会保存报告并以状态 1 结束。

对白与场景在 `lint-draft` 和正式送拍入口检查。台本先确定说话人、画外例外和重要场景关系。反打背景及运镜经过区域要进入实际 Blender。新制白模导演稿登记当前 `plugin_version`，填写[对白机位和场景建模](space-and-blender.md#对白机位和场景建模检查)字段。检查失败后先修工程，再更新实际预演和同机位参考。

### 单张开场图

先运行 `actor-cues <导演稿>`。由本镜简单几何摄影机实际 F000 制作一张开场图，人物形象取自对应的定妆原件。用 `proxy-reference-brief` 编译逐物制图词。生成回执里的输入用 `role=white_model_frame`、`role=identity` 或已登记的 `role=style` 标明用途。定妆、风格图用 `reference` 指向导演稿的对应素材。对同一作品修图时用 `role=art_revision` 加 `receipt` 指向上一版真实生成回执。程序会沿版本回溯至同一张几何首帧。

在 `scene_registration[素材].cast_observation` 登记所审图片 `sha256`、`frame=0`、`observer`、`actors` 和 `stray_proxies`。每个可见的人物网格记录所属演员 `owner`、实际所见内容 `occupant`、该处人数 `bodies` 和是否留下占位 `proxy_visible`。只有亲眼见到指定演员在原落点取代几何时才填 `occupant=performer`。运行 `check-scene-opening <导演稿>` 核对首帧、投影、制作来源和辨认记录。导演确认具体版本后，`series_review.approved_scene_openings[镜号]` 登记 `role=user, decision=approve`、原话 `text` 及该图 `sha256`。试拍回片的逐帧审阅表用 `director_plan / cast_observation` 引用原稿和实帧辨认文件。实帧文件还须登记 `media, shot`，可独立运行 `check-cast-frame <导演稿> <辨认文件>`。

白模视频唯一决定本镜的摄影、焦距、景别、运动、遮挡、出入画、人物落点和布景。导演稿选 `white_model.prompt_mode = previs_led`。首镜使用简单实体时，将独立几何复渲回执、实际上传回执登记在 `white_model.simple_solids.geometry_receipt / upload_receipt`。人物、道具和补充机位职责沿用编号字典及本镜取样。每张真实图片需绑定实际素材栏位。构图图须保留生成时给模型的同帧白模原件和逐号指示。

`PROMPT.PREVIS_AUTHORITY` 对本地渲染正文和画布实际正文核验同一结构。摄影职责写一次，附一行声光气氛。其他文字用于说明素材、几何编号和当拍的可见表演。摄影口令、额外剪切、焦段变化、世界坐标和另排布景会触发检查。例如屋瓦在某一帧退出，可依实测作为地标提示；加上“切到门前两人的近景”会被拦截。画布一旦换图、换白模或改字，必须重读该镜节点。正文按模型上限及可见内容核对，白模主导稿按需收短摄影、扩充表演。

## 分拍表演的代码依据

本地每段保留八维表演卡和人物、持物的入段与出段状态。实发 `performance_windows` 依摄影可见性写人物。用教程中的诱因、反应和落点组织一段动作。远景可写肩背、步幅、重心与承重；面部可读时再写目光、眼睑、呼吸和克制的反应。演员在画外时不安排可见动作。道具先入画、手后露出时，分别登记物体和手臂。

在 `white_model.acting_evidence` 记录以下四项。它们保存在本地，渲染器只把人物表演原句发送给模型。

| 字段 | 核对内容 |
| --- | --- |
| `actor_details` | 实发的每一组窗口起帧、演员编号恰好一行。用 `details` 逐项引用本拍原句，至少两种不同的可见或可听细节。可选 gaze、expression、breath、posture、gesture、contact、reaction、voice、hold、weight、timing。同一段泛泛的形容词、缺人或重复摘句会被拦截。 |
| `timed_objects` | 演员原句写到具体 F 帧时，登记 actor、mesh、frame、event 和该帧后的 words 原句。enter、leave、visible 对照逐帧白模轮廓与所属关系。 |
| `beats` | 关键动作在 trigger、action、settle 三处分别登记 actor、frame、words。核对顺序、演员该帧可见、原句在本拍正文中。静态环境无演员时填空数组。 |
| `tail_hold` | 导演确有尾部留拍时，登记 frames 和 actors 各自的原句。核对窗口、实际尾帧与持续可见性。 |

例如实发“右掌根贴着布底，目光在她眼边留半拍”，可登记 `{"first":178,"actor":"C08","details":{"contact":"右掌根贴着布底","gaze":"目光在她眼边留半拍"}}`。新镜使用自己的编号、原句和帧号。检查依据涵盖触发与动作顺序；相似度、表演是否可信和回片是否真的跳切，都需要看实际影片。

## 草稿、送拍、回片与接续

1. `lint-draft <导演稿> --out <草稿回执>` 先核对源工程、编号、参考图和分时表演。保存单镜画布草稿后，加 `--node-readback <实际节点快照>` 再核。最后以真实模型字段、图片和视频槽顺序、实际时长画幅、720p、单条设置运行 `lint <送拍规格> --prompt <实际文字> --node-readback <实际节点> --out <送拍回执>`。正式剧集每镜须用已核验的完整白模。
2. 回片在项目 returns 下登记实际文件 SHA-256 与逐帧可见播放回执 `frame_playback.visible_frame_receipt`；同一条回片的 `visual_review` 逐项记录 `identity_and_body`、`background`、`camera_and_buildings` 和 `watermark`。飞书 MCP 的 Python 需要 PyAV。发送工具回读附件字节、记录消息 ID，送达后停在该镜。按需查收。新剧集默认关闭飞书和 LibTV 后台监听。本人要求重发时给这次请求一个稳定的 resend_id。
3. 飞书取本人针对当前消息的实际回复，也可按本人在当前对话的明确审片意见登记。运行 `series-review <项目> --shot <镜号> --decision approve|revise --feedback <意见原件.json>`。飞书另传 `--message-id <具体回复ID>`，意见原件是 MCP 的实际输出。当前对话记录使用 `source=current_chat, role=user, subject=returned_video, shot, sha256, review_message_id, text`，保存导演原话，结合上下文确认评价对象。认可插件、剧本或草稿应在各自的记录里登记。已绑定的飞书单聊允许本人直接回复，群聊须指定 `series_review.reviewer_id`。
4. 修改意见放行当前镜返修。导演同意当前影片后，连续镜使用上一镜该版实际末帧的无损 PNG。登记图片的 `provenance.kind=return_endpoint`、`endpoint=last`、`source_path`、`source_sha256` 和图片的 `path/sha256`。沿用 LibTV 原生截帧时，回读截图与来源视频的画布连线，两处接点记录注明 `capture_kind=libtv_canvas`，并在 `approved_return.last_frame_sha256` 保存原图指纹。检查会核对解码色差与相邻帧。实际换场由正式分镜和场地表判定，仅提交本镜几何白模 F000 对应的单张开场图。多格、中间帧和旧版端点留作本地审片。
5. 清理后可用 `lint-canvas` 核对画布前后回读。全清视频传 `retire_all_videos=true` 与需保留的角色图 ID；多画布清单可用 `project_inventory`、`target_projects` 和每个画布的 `canvases`。本地使用 `lint-retirement <项目> <回收清单> --out <回执>`，清理当场可用 `--recycle-bin <本用户回收站目录>` 比对真实回收文件。清单含 files、可选 preserved、protected_paths 与 active_inputs。在 `project.json.local_retirement` 登记清单后，制作入口会再查所有本镜输入的原件散列。

完整规则可用 `lint-rules --markdown` 导出。实际表演和美术按用户审片判断。版本记录只针对当前剧集的真实原件，正式项目重新登记台本、布景、镜号和角色图。
