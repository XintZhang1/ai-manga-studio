# AI 漫剧逐条制作 Lint

程序核对能从文件、时间轴和节点读取的事实。注明「实证审看」的项目需要当前版本的具体观察和依据；缺项会阻止该阶段放行。

## 制作计划

| 规则 | 适用范围 | 检查方式 | 通过条件 | 依据 |
|---|---|---|---|---|
| PROJECT.RESUME | 所有项目 | 实证审看 | 从当前项目、镜号、认可版本、回片和交接记录接续，定位最早未完成的段落。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| PROJECT.BRIEF | 所有项目 | 实证审看 | 记录作品目标、受众、时长、画幅、风格及下一动作，缺失的故事或实质性选择有具体记录。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| PROJECT.IDS | 所有项目 | 实证审看 | 角色、场景、镜头和道具通过稳定的项目编号关联到原件。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| PROJECT.SOURCES | 所有项目 | 实证审看 | 源素材只读，编辑使用可追溯的派生文件，记录原图、原片来源与版本。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| PROJECT.AUTHORITY | 所有项目 | 实证审看 | 创作风格与本轮范围以用户最新选择为准，既有授权覆盖的工作可直接续办。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| PROJECT.CAPABILITY | 所有项目 | 实证审看 | 资产存在、可打开、骨架存在、能渲染和可用动画分别给出实际验证范围。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| PROJECT.SAFE_LOAD | 所有项目 | 实证审看 | 导入第三方工程时保持用户原件和偏好，仅使用已核实的脚本或原生资源。 | [SKILL](../SKILL.md)、[tools](tools.md)、[local-assets](local-assets.md) |
| STORY.FACTS | 剧情电影 | 实证审看 | 人物当时知道的事实与全剧设定相符，改编依据能追到原剧本或用户修订。 | [story-to-shots](story-to-shots.md)、[tutorial-drama-production](tutorial-drama-production.md)、[tutorial-notes](tutorial-notes.md) |
| STORY.DRAMA | 剧情电影 | 实证审看 | 每场的异常、角色目的、阻力、选择及后果都有可拍的表现。 | [story-to-shots](story-to-shots.md)、[tutorial-drama-production](tutorial-drama-production.md)、[tutorial-notes](tutorial-notes.md) |
| STORY.BEATS | 剧情电影 | 实证审看 | 每个叙事节拍给出触发事件、可见的新事实和观众能读清的结果。 | [story-to-shots](story-to-shots.md)、[tutorial-drama-production](tutorial-drama-production.md)、[tutorial-notes](tutorial-notes.md) |
| STORY.ORDER | 剧情电影 | 实证审看 | 场次及取镜顺序使用当前拍摄本，保留原分镜与补镜的对应。 | [story-to-shots](story-to-shots.md)、[tutorial-drama-production](tutorial-drama-production.md)、[tutorial-notes](tutorial-notes.md) |
| STORY.HANDOFF | 剧情电影 | 实证审看 | 镜尾记录位置、朝向、持物、衣装、光线、未完动作与声音，供下镜承接。 | [story-to-shots](story-to-shots.md)、[tutorial-drama-production](tutorial-drama-production.md)、[tutorial-notes](tutorial-notes.md) |
| STORY.MOTIVE_CUT | 剧情电影 | 实证审看 | 切镜或移动有可见动机，关键动作与对手反应留足可读时间。 | [story-to-shots](story-to-shots.md)、[tutorial-drama-production](tutorial-drama-production.md)、[tutorial-notes](tutorial-notes.md) |
| SET.SHARED | 剧情电影 | 程序核验 | 电影使用已核验的同版可编辑连景母版，并能追到实际摄影机。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| SET.CONNECTED | 剧情电影 | 实证审看 | 相邻街道、门内外、楼层、桥两岸和补镜通道能实际走通，重访沿用同一布景。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| SET.NATURE | 剧情电影 | 实证审看 | 逐场检查顶面、远景、植被、承重、遮挡、尺度与通行，确认摄影经过的中间位置也成立。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| SET.ALL_ACTION | 剧情电影 | 实证审看 | 所有剧情动作、听者反应、群演和过渡已在对应时间段用占位人物预演。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| SET.AXES | 剧情电影 | 实证审看 | 世界坐标、画面左右、演员自身左右分开说明；过门、换位或起身后更新关系。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| SET.CROWD | 剧情电影 | 实证审看 | 每个入画群演可识别，有独立身份、方向和生活动作，遮挡后可接续。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| SET.WALKTHROUGH | 剧情电影 | 实证审看 | 在全片实物场景中审过连贯路线和相邻出入点。 | [space-and-blender](space-and-blender.md)、[SKILL](../SKILL.md) |
| CAST.IDENTITY | 所有项目 | 实证审看 | 每位演员映射到用户指定或已认可的角色图、造型版本及原件指纹。 | [acting-and-look](acting-and-look.md)、[character-scene-workflow](character-scene-workflow.md) |
| CAST.DERIVATIVE | 所有项目 | 实证审看 | 裁切、放大和补充角度注明来源与操作，可区分原图和新增设计。 | [acting-and-look](acting-and-look.md)、[character-scene-workflow](character-scene-workflow.md) |
| CAST.STYLE | 所有项目 | 实证审看 | 脸型、体态、年龄感、服装、发型、配饰和材质按画面尺度继承本片风格。 | [acting-and-look](acting-and-look.md)、[character-scene-workflow](character-scene-workflow.md) |
| CAST.BLOCKOUT | 所有项目 | 实证审看 | 角色身份与三维载体分别登记，明确受到用户授权的最终三维演员例外。 | [acting-and-look](acting-and-look.md)、[character-scene-workflow](character-scene-workflow.md) |
| SCENE.APPROVAL | 所有项目 | 实证审看 | 新定妆与新场景母图有对应版本的用户认可、既有确认或明确选景授权。 | [acting-and-look](acting-and-look.md)、[character-scene-workflow](character-scene-workflow.md) |
| SET.PROXY_SPACE | 使用 Blender 几何占位的镜头或布景 | 程序核验 | 从 Blender 实测网格和逐帧世界坐标，检查占位实形、叠加数量、编号、所指实物与尺寸，并逐号对齐本镜及共享布景的缓存。 | [numbered-white-model](numbered-white-model.md) |
| SET.CAMERA_CLEARANCE | 使用 Blender 几何占位的镜头或布景 | 程序核验 | 按正式摄影机的连续轨迹扫掠机身和近裁剪面所需净空，核对本镜和同一世界的共用实体，检查穿墙、擦檐、帧间穿越及登记的运镜速度和转向上限。 | [numbered-white-model](numbered-white-model.md) |
| PROMPT.PROXY_BINDING | 送拍编号白模视频的镜头 | 程序核验 | 按当版白模的逐帧可见轮廓核对逐件形体、画内位置、原位所指、人物定妆及该拍的触发、动作、反应。实际提示词须写出片段中的对应。 | [numbered-white-model](numbered-white-model.md) |
| REF.WHITE_MATCH | 送拍编号白模视频的镜头 | 程序核验 | 核对实际制图词里的逐号位置与表演、工具收到的当版白模原帧及送拍原图。实测人物和地标落点、人物可见身高、下沿和左右次序，再回读实际素材槽。 | [numbered-white-model](numbered-white-model.md) |
| SET.SHOT_JOIN | 从上一镜的同一故事时刻接拍 | 程序核验 | 读取来镜末两帧及本镜首两帧，核对同一故事帧、全员姿态与速度、持物和布景；连续机位另核对镜头参数和两段实际白模成像。有获准回片时复核真实末帧。 | [numbered-white-model](numbered-white-model.md) |
| PROMPT.PREVIS_AUTHORITY | 完整白模主导实发导演词 | 程序核验 | 实际输入只声明一次连续白模摄影职责，素材、过渡、表演和气氛各段不得另写运镜或重排场景。 | [series-release](series-release.md)、[acting-and-look](acting-and-look.md) |
| PROMPT.ACTING_EVIDENCE | 完整白模主导实发导演词 | 程序核验 | 逐演员逐拍抽查原句、两种可见细节、关键触发与反应、持物所属与实际入画帧。留拍核对真实窗长。 | [series-release](series-release.md)、[acting-and-look](acting-and-look.md) |
| SERIES.REVIEW_ORDER | 逐镜正式剧集 | 程序核验 | 正式台本、分镜顺序和共用布景有原件指纹；承接前镜须是已送达且获本人认可的同版影片。 | [series-release](series-release.md) |
| FILES.RETIRED | 已登记本地回收清单 | 程序核验 | 本地旧料有回收明细，保留原件、路径和当前输入指纹与退役内容逐一核对。 | [series-release](series-release.md) |

## 开拍

| 规则 | 适用范围 | 检查方式 | 通过条件 | 依据 |
|---|---|---|---|---|
| MOTION.FULL | 所有项目 | 程序核验 | 每段新拍镜头均有审过的本镜本地全长站位预演。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| MOTION.PROVENANCE | 所有项目 | 程序核验 | 运动视频能追到原工程、实际机位、演员、首末帧与文件指纹。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| MOTION.DURATION | 所有项目 | 程序核验 | 原件解码的帧率、帧数和时长等于本镜完整时间段。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| MOTION.REVIEW_FRAMES | 所有项目 | 程序核验 | 逐帧观看本地完整预演，核对首末帧和原件指纹。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| MOTION.BOUND | 独立视频控制工作流 | 程序核验 | 网页视频参考栏或真实上传包指向该运动原件，画布输入需核验实际节点及素材身份。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| MOTION.LIVE_ROLE | 独立视频控制工作流 | 程序核验 | 真实导演词将已连接的运动视频明确指向站位、路线或接触示意。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| MOTION.FINAL_SCENE | 所有项目 | 程序核验 | 实际提示词说明模型自行设计、渲染真实场景与人物，保留空间关系。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| PROMPT.DETAIL | 剧情电影 | 程序核验 | 实发剧情提示词逐拍写明必要动作和神情，核对真实文字及分时表演依据。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| PROMPT.ACTING_LOGIC | 剧情电影 | 程序核验 | 按分拍正文核查写明的动作状态、承接和物件关系，对相互矛盾的指令报告对应镜拍。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| PROMPT.FRAME_CONTINUITY | 剧情电影 | 程序核验 | 从实发正文取开头、运动或持续状态、收尾的三处画面依据，分别核对换场起幅与同场接续。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| PROMPT.SCENE_FRAME | 启用场景核对的剧情镜头 | 程序核验 | 按审过的实帧和 Blender 摄影机核对实际提示词。拦截画外地标、与固定机位冲突的摄影指令和缺失的关键画面关系。 | [preflight-and-joins](preflight-and-joins.md#场景提示词核对) |
| FILM.FULL_PREVIS | 整片统一预演 | 程序核验 | 核对全片可播放预演原件、实际帧率帧数、全体镜段和对应的可编辑 Blender 母版。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| CAST.FILM_CARDS | 剧情电影 | 程序核验 | 每位具名出镜角色有原始头像、全身图、九宫格表情、转面细节；本镜真实身份输入接回同一原件。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| SET.SEAT_CONTACT | 剧情电影 | 程序核验 | 剧本指定使用自己的桌椅时，核对承托物归属及实际 Blender 帧段中骨盆与座面的接触。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| SET.SEAT_ORDER | 剧情电影 | 程序核验 | 按故事时间与讲台方向实测相邻前后桌是否同列，并在指定帧段检查两名演员是否实际坐在各自位置。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| FILM.NO_PREVIS_VIDEO | 剧情电影 | 程序核验 | 默认仅在本地审看预演；选择逐号白模参考时，核验该镜登记的完整预演、逐号提示词及实际输入。真人素材独立核验。 | [numbered-white-model](numbered-white-model.md) |
| REF.PREVIOUS_SHOT_VIDEO | Seedance 视频参考 | 程序核验 | 同场接续使用已选上一镜短于 30 秒的实际末段。回读源与裁段，实测对应帧，核对合规原件及当前画布视频槽。已获认可的短整段可复用。 | [libtv-seedance25](libtv-seedance25.md) |
| SET.RETURN_ALIGNMENT | 沿上一镜实际回片校准白模的 Seedance 接续镜头 | 程序核验 | 对照实际末帧读取当前 Blender 开场，核对取景位置、画外地标、人物道具及当版预演。 | [numbered-white-model](numbered-white-model.md#按实际返片标定下一镜) |
| REF.SEEDANCE_COMPLIANCE | Seedance 图像、视频与音频参考 | 程序核验 | 建节点及送拍前逐项核对图像、视频和音频实际原件的平台通过或免检证据，来源或版本不符即拦截。 | [libtv-seedance25](libtv-seedance25.md)、[preflight-and-joins](preflight-and-joins.md) |
| REF.CHARACTER_BINDING | LibTV 剧情镜头的注册出镜人物 | 程序核验 | 按审阅版演员名单逐人核对身份映射和定妆原件。准备时查每个原件节点，建好后核对实际图片栏。漏绑、错绑或只写文字时拦截。 | [libtv-seedance25](libtv-seedance25.md)、[preflight-and-joins](preflight-and-joins.md) |
| FILM.APPEARANCE_RETAKE | 白模外观退片的代表镜复试 | 程序核验 | 逐项核对场景外观、实际素材与退回节点。选用简立体视频时，核对网格实形、独立同机位逐帧复渲、上传原件和真实视频槽。 | [numbered-white-model](numbered-white-model.md) |
| ROUTE.CAST | 剧情电影 | 程序核验 | 所有主角和画面上编号的入镜群演分别有自己的轨迹，空景明确登记。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.TIME | 剧情电影 | 程序核验 | 每条路线的时间窗有序、连续，主角从镜首到镜尾，走出画面仍交代其去向。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.LANDMARKS | 剧情电影 | 程序核验 | 写清起点、途中地标、朝向、触发和可见回应、遮挡与落点，相邻段位置相接。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.TOPDOWN | 剧情电影 | 程序核验 | 每镜交付同场景真俯视静态走线图，逐帧读取具名演员与群演的地面轨迹，标起讫、方向和地标。送拍须在实际图片栏或素材包核实同图。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.POSITION | 剧情电影 | 程序核验 | 同一演员每帧只有一个世界位置，重叠时段逐帧对齐。本镜、前后镜及连续画外时段均从母版核验有实际尺寸的可渲染形体。只有坐标、形体消失或异常缩小均退回。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.KINEMATICS | 剧情电影 | 程序核验 | 以真实场景比例和帧率逐帧核算距离、速度、矢量加速度。走、停、跑与载体依本镜限值核验，任何一帧超限即退回。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.JOIN | 剧情电影 | 程序核验 | 相邻镜核对同一地标、门侧和真实剪入剪出帧。回片有裁头裁尾时以采用的源帧为准。人物出画到再入画的每个插镜仍登记同一演员，并逐帧核对全程位移、速度和加速度。 全片剪点实测登记的待修动作，在同版母片的两侧镜头送拍时拦截。剧本跨时另记原文。修订母版继承原先待修的剪点；两张本版全员走线图的交接坐标须与原生采样吻合，逐帧速度、加速度及地标侧别通过后才能解除。拆镜沿用原镜号继承退回；即使剧本写了换课，前版已退回的人物仍须在本版两侧实测。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| ROUTE.SUBMITTED | 剧情电影 | 程序核验 | 逐人逐段路线确实进入模型实际收到的文字，旧预演引用已移除。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| MOTION.SPATIAL_ONLY | 剧情电影 | 程序核验 | 空间与接触来自本地排演，并表达为有地标的文字走位。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| MOTION.ACTOR_FREEDOM | 剧情电影 | 程序核验 | 导演词明确演员自主决定步幅、重心、节奏、表情及衣发余势。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| MOTION.NO_COPY | 剧情电影 | 程序核验 | 检查真实正向指令，拦住要求从白模复制关节、恒定步频、逐帧轨迹或机械摆臂的冲突。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| MOTION.GAIT_REPETITION | 剧情电影 | 程序核验 | 遇到不同戏剧情境时，检查表演卡是否重复指挥同一种机械承重或摆臂，给演员保留反应余地。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| MOTION.ACTOR_CHOICE | 剧情电影 | 程序核验 | 有演员动作的镜头至少写明一次现场诱因、演员自主选择、可见回应和空间落点。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| BOARD.MARKED | 剧情电影 | 程序核验 | 实际接入同镜逐物编号图，标记与原机位及当前工程对应。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| BOARD.ROLES | 剧情电影 | 程序核验 | 每个入画身份、群演、道具、动物和重要布景的职责能在实际提示词中找到。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| BOARD.LEADERS | 剧情电影 | 实证审看 | 编号引线落到对应物体可见表面，实际布景净底保留该地标；遮挡变化时用互补画格说明同一编号。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| BOARD.CLEAN | 剧情电影 | 实证审看 | 编号图使用净景投影，定妆图与角色影像保持可区分，最终画面去除编号、人偶和引线。 | [space-and-blender](space-and-blender.md)、[director-contract](director-contract.md) |
| PROMPT.STRUCTURE | 所有项目 | 程序核验 | 实际定稿有全局、时间轴及镜内分时表演三层。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.TIMELINE | 所有项目 | 程序核验 | 时间轴从零覆盖整镜，段落无空洞、重复或倒序。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.CARDS | 所有项目 | 程序核验 | 每段的表演目的、情绪、触发、面部、视线与身体、呼吸、落点、禁止反应齐全。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.CAMERA | 所有项目 | 实证审看 | 本地在白模中逐拍核对机位、景别、视点、光线与运镜，并确认关键接触可见。白模主导实发词沿用一次摄影职责。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.FRAME_BASIS | 所有项目 | 实证审看 | 帧号从零起算，注明源帧率、输出帧率与映射，实测、估计、导演目标可区分。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.NUMBERS | 所有项目 | 实证审看 | 只量化与本镜有关的数量、距离、方向、接触窗口或摄影，不把目标帧写成平台保证。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.CAP | 所有项目 | 程序核验 | 按当前模型有效单位统计实际提交字符串，并核验字段来源及实际容量。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.BUDGET | 所有项目 | 程序核验 | 按模型或编辑器公布的容量核对实际输入；容量未知时记录实际长度。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.RENDERED | 所有项目 | 程序核验 | 实际节点措辞与结构化导演稿相符，素材占位符已解析。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.REFERENCE_ROLE | 所有项目 | 实证审看 | 每份素材有明确的提供项和排除项，不得由多个冲突来源同时控制同一表演。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.STATE | 所有项目 | 程序核验 | 各段结束状态与下一段进入状态连续。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROMPT.EMOTION | 所有项目 | 实证审看 | 情绪有可见起势、峰值和回落，AU 编码有可观察的自然语言说明。 | [director-contract](director-contract.md)、[frame-numeric-control](frame-numeric-control.md) |
| PROP.UNIQUE | 有道具 | 实证审看 | 唯一道具的数量、所有者、持握手、空闲手及遮挡前后归属一致。 | [director-contract](director-contract.md)、[space-and-blender](space-and-blender.md) |
| PROP.TRANSFER | 有道具 | 实证审看 | 交接、开门等动作明确发起者、接触面、释放、承接与道具状态的改变。 | [director-contract](director-contract.md)、[space-and-blender](space-and-blender.md) |
| VOICE.WORDS | 有台词 | 实证审看 | 台词、语言、说话人及可用呼吸时长与用户剧本一致。 | [acting-and-look](acting-and-look.md)、[sylaslux-orchard-19s](memory/sylaslux-orchard-19s.md) |
| VOICE.LISTENER | 有台词 | 实证审看 | 听者的目光和反应发生在实际触发词之后，静默有可见原因。 | [acting-and-look](acting-and-look.md)、[sylaslux-orchard-19s](memory/sylaslux-orchard-19s.md) |
| VOICE.OVERLAP | 有台词 | 实证审看 | 有抢话或结巴时，指出具体被打断或难以出口的词及重叠位置。 | [acting-and-look](acting-and-look.md)、[sylaslux-orchard-19s](memory/sylaslux-orchard-19s.md) |
| RUN.ROUTE | 所有项目 | 实证审看 | 模型、平台、执行入口与用户当前选项一致；只写方案不启动账号、上传或生成。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.LIVE_CONTRACT | 所有项目 | 程序核验 | 生成使用当前模型和模式的真实能力、相容输入以及可核实的合同。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.INPUTS | 所有项目 | 程序核验 | 实际开拍输入可以读取，现有模型合同、导演稿、原生摄影机、素材与参数的核验已完成。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.RESOLUTION | 所有项目 | 程序核验 | 新试镜、重拍、正片的目标输出为 720p。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.SAMPLE | 所有项目 | 实证审看 | 首试为单条代表短镜；扩拍前已有相似度、体态、背景、水印审查和用户认可，遇退片先修该范围。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.NO_FALLBACK | 所有项目 | 实证审看 | 不因所选入口受限而切换未获授权的模型、档位或渠道。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.COST | 所有项目 | 实证审看 | 现场核实报价、数量、时长和渠道；账单以服务实际返回为据。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| RUN.SINGLE_SUBMIT | 所有项目 | 实证审看 | 明确授权后按同一任务身份单次提交，未知结果查原回执。 | [SKILL](../SKILL.md)、[libtv-seedance25](libtv-seedance25.md)、[kling-ai](kling-ai.md) |
| WEB.ZERO | 网页手点免费 | 实证审看 | 按钮明确显示本次单条零积分、正确模型、时长和720p，再在网页手点一次。 | [preflight-and-joins](preflight-and-joins.md)、[dance-kling-browser](dance-kling-browser.md) |
| WEB.INPUTS | 网页手点免费 | 实证审看 | 点击前回读真实视频节点的图、视频及需要的音频输入，核对镜号和绑定。 | [preflight-and-joins](preflight-and-joins.md)、[dance-kling-browser](dance-kling-browser.md) |
| WEB.IMAGE_APPROVAL | Seedance 2.0 网页图片参考 | 程序核验 | Seedance 2.0 网页送拍逐张核对真实图片、节点与平台的通过或免检回执。缺失、退回、换图后沿用旧回执均拦截，现场按图号查看提示。 | [preflight-and-joins](preflight-and-joins.md) |
| LIBTV.MODE | LibTV | 实证审看 | 实际入口的模型、模式和比例与本镜一致，静帧、图组、首尾控制、视频与音频各用实际支持的输入。 | [libtv-seedance25](libtv-seedance25.md)、[tools](tools.md) |
| LIBTV.HANDOFF | 需外部交接 | 实证审看 | 交接单给出所选模型、镜号、时长、真实素材及职责、完整导演词与接镜点，能力未知的部分有标识。 | [libtv-seedance25](libtv-seedance25.md)、[tools](tools.md) |
| SET.ARRIVAL | 剧情电影 | 实证审看 | 变位有可见起点、沿途行走和到达落稳，拍得到经过的固定地标、门槛或船岸关系。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| SET.CONTACT | 剧情电影 | 实证审看 | 有触碰或邀请时核对发起者、对方身体左右、接触面、撤手和对方看懂后的动作顺序；无此动作写明本镜实际内容。 | [preflight-and-joins](preflight-and-joins.md)、[space-and-blender](space-and-blender.md) |
| KLING.MODEL | 可灵官方 | 实证审看 | 核实账号当前可用的工具与模型；默认完整 4.0 按用户选择锁定，无隐式降级。 | [kling-ai](kling-ai.md) |
| KLING.SLOTS | 可灵官方 | 实证审看 | 每项真实上传和 Element 对应唯一正确槽位，核实总数、时长及首尾帧等角色。 | [kling-ai](kling-ai.md) |
| KLING.OMNI | 可灵官方 | 实证审看 | 按实时组合校验全能参考、多镜头选项、音频和输入视频计费。 | [kling-ai](kling-ai.md) |
| KLING.TICKET | 可灵官方 | 实证审看 | 上传面板与票据只走一种已授权路径，长期记录排除签名链接与密钥。 | [kling-ai](kling-ai.md) |
| KLING.TRACE | 可灵官方 | 实证审看 | 每次提交有可追溯身份，未知任务不重发，只有真实消耗及生成 ID 可入账。 | [kling-ai](kling-ai.md) |
| ADDON.BOUNDS | 使用 Blender 插件 | 实证审看 | 核对当前原生插件的可用版本、实际帧率、帧数、导出及有界面导入能力。 | [libtv-blender-addon](libtv-blender-addon.md) |
| ADDON.HANDOFF | 使用 Blender 插件 | 实证审看 | Blender 工程留在本地，向平台交付可用 MP4/PNG，确认实际绑定并移除临时凭据。 | [libtv-blender-addon](libtv-blender-addon.md) |
| DANCE.CHOREO | 原舞项目 | 实证审看 | 用对应原舞视频控制编舞、节拍、轨迹、握持和接触，排除原舞演员身份。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DANCE.ALIGN | 原舞项目 | 实证审看 | 原舞与空间辅助分开绑定，并按原时间段、帧数及帧率对齐。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DANCE.SILENT | 原舞项目 | 实证审看 | 空间视频静音，原曲与后期连续母带有可追溯来源。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DANCE.NO_LIPSYNC | 原舞项目 | 实证审看 | 没有用户的演唱或说话指示时，舞蹈不添加对白和对口型。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DANCE.CAMERA | 原舞项目 | 实证审看 | 运镜服务于音乐与动作，关键脚、手、道具可见，近景与退镜不截断动作峰值。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DANCE.PHOTO | 原舞项目 | 实证审看 | 按用户路线保比例准备原身份图与需要的8K放大，新增参考按所选生成工具标注。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DANCE.ACCESSORY | 原舞项目 | 实证审看 | 配饰固定位置、重量、延迟与接触受同一身体驱动。 | [dance-kling-browser](dance-kling-browser.md)、[dual-reference-dance](dual-reference-dance.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| DEPTH.REAL | LibTV 原舞动捕 | 实证审看 | 使用真实深度提取的结果和资源编号，记录可用能力、短区间测试、费用或用户明确例外。 | [depth-motion-workflow](depth-motion-workflow.md)、[case-mangzhong-production](case-mangzhong-production.md) |
| DEPTH.AUTHORITY | LibTV 原舞动捕 | 实证审看 | 深度只提供姿态、前后层次及重心，原舞保留节拍和真实接触。 | [depth-motion-workflow](depth-motion-workflow.md)、[case-mangzhong-production](case-mangzhong-production.md) |
| DEPTH.SYNC | LibTV 原舞动捕 | 实证审看 | 实际绑定静音深度片，与原舞时段和画格对齐，功能缺失可追溯。 | [depth-motion-workflow](depth-motion-workflow.md)、[case-mangzhong-production](case-mangzhong-production.md) |
| PHYS.SCOPE | 人物物理预演 | 实证审看 | 冻结真实角色、场景、动作版本和原时间范围，证据及缓存全有来源。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| PHYS.CLOTH | 人物物理预演 | 实证审看 | 按真实支撑与重力审查衣鞋发接触、分层、摩擦、变形和落稳。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| PHYS.TISSUE | 人物物理预演 | 实证审看 | 区分骨架运动、被动软组织和主动肌力，质量、形变、时滞、接触力及已知缺口如实记录。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| PHYS.FACE | 人物物理预演 | 实证审看 | 眼睑、唇颌、牙舌、视线与表情增量可动，实际接触与闭合已审。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| PHYS.FORCE | 人物物理预演 | 实证审看 | 以真实 PTS、骨长、支撑和惯量检验起动、制动、重心及力度，未知量保持未知。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| PHYS.ENV | 人物物理预演 | 实证审看 | 鞋地、手道具、自接触及衣发与环境间实际接触与作用反作用完整。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| PHYS.CACHE | 人物物理预演 | 实证审看 | 输入快照、验证阈值、初态和连续缓存可追溯，回片通过与源物理通过分别记录。 | [dance-physics-preproduction](dance-physics-preproduction.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| EDIT.FREEZE | 保留表演换景 | 实证审看 | 冻结用户认可的原表演和机位，用原回片作编辑输入。 | [character-scene-workflow](character-scene-workflow.md)、[libtv-seedance25](libtv-seedance25.md)、[case-mangzhong-production](case-mangzhong-production.md) |
| EDIT.MASTER | 保留表演换景 | 实证审看 | 实际接入已授权的同一场景母图或已有授权的原片场景，不仅在词中点名。 | [character-scene-workflow](character-scene-workflow.md)、[libtv-seedance25](libtv-seedance25.md)、[case-mangzhong-production](case-mangzhong-production.md) |
| EDIT.LIGHT | 保留表演换景 | 实证审看 | 换景保住动作，同时重建脚下接触、受光、反射和景深；局部合成依据用户选择。 | [character-scene-workflow](character-scene-workflow.md)、[libtv-seedance25](libtv-seedance25.md)、[case-mangzhong-production](case-mangzhong-production.md) |
| CASE1A.CUT | 1A 原案例 | 实证审看 | 本案例按已确认的同一月宫和6–10秒镜头切机位，双手接触同一把扇。 | [case-1a-production](case-1a-production.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| CASE1A.MUSIC | 1A 原案例 | 实证审看 | 原舞提供母带依据，最终使用连续原曲；历史建模与未通过的物理窗口分别保留。 | [case-1a-production](case-1a-production.md)、[case-1a-physics-status](case-1a-physics-status.md) |
| CANVAS.OBSOLETE | 已弃用画布版本 | 程序核验 | 重拍先删除已弃用输出和只服务于它们的中间节点，回读本片画布确认旧节点与相关连线都已消失，保留角色和在用素材。 | [preflight-and-joins](preflight-and-joins.md) |

## 回片审查

| 规则 | 适用范围 | 检查方式 | 通过条件 | 依据 |
|---|---|---|---|---|
| REVIEW.SOURCE | 所有项目 | 程序核验 | 审查实际回片原件及生成版本，记录文件指纹、尺寸、帧率、时长与音轨。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.EVERY_FRAME | 所有项目 | 程序核验 | 从真实首帧到真实末帧逐帧显示，包括平台多出的尾帧。缺一帧、倒序、换版或只解码均阻断。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.FULL_SOUND | 所有项目 | 实证审看 | 听完原速整段原声，记录声音与画面的实际对应；预期静音有明确依据。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.EVENT | 所有项目 | 实证审看 | 按具体帧段检查故事事件与触发，结果实际拍到并且可读。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.IDENTITY | 所有项目 | 实证审看 | 逐帧核对脸、年龄感、发型、体态、服装、配饰以及遮挡后身份。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.ENVIRONMENT | 所有项目 | 实证审看 | 逐帧检查背景人物和自然环境动态，树屋质感和布景比例延续。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.CAMERA | 所有项目 | 实证审看 | 检查机位动机、轴线、景别、遮挡、焦点及构图随时间变化。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.RENDER | 所有项目 | 实证审看 | 逐帧检查漏出白模、标注、甩动纹理、穿模、画质突变及异常复制。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.WATERMARK | 所有项目 | 实证审看 | 检查原件、导出和需要核对的播放器表面的水印，按用户实际要求处置。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| REVIEW.USER_VERDICT | 所有项目 | 程序核验 | 用户判废的精确版本不能进入接受、组接、交付或作为后镜的认可端点。 | [review-and-edit](review-and-edit.md)、[preflight-and-joins](preflight-and-joins.md) |
| RETURN.PROXY_LEAK | 白模外观退片的代表镜复试 | 实证审看 | 对时比较返片、白模及真人场景参考，记录原占位处演员、方向标记、真实支撑物各自呈现为何物，保留群演、布景和露出几何残影的画格依据。 | [numbered-white-model](numbered-white-model.md) |
| WEB.RECEIPT | 网页手点免费 | 程序核验 | 网页受理后将实际任务号、返回素材和回片文件指纹对应到本镜。 | [preflight-and-joins](preflight-and-joins.md)、[libtv-seedance25](libtv-seedance25.md) |
| ACT.TORSO | 有演员 | 实证审看 | 连续观察肩、胸廓、髋的相对运动，身体对现场事物有符合角色的响应。 | [acting-and-look](acting-and-look.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| ACT.WEIGHT | 有演员 | 实证审看 | 连续观察支撑侧与承重换边、制动及恢复，避免身体整体刚性平移。 | [acting-and-look](acting-and-look.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| ACT.SECONDARY | 有演员 | 实证审看 | 衣发和随身物的余势与身体有关，表情、呼吸及视线允许不同步。 | [acting-and-look](acting-and-look.md)、[proxy-dance-workflow](proxy-dance-workflow.md) |
| GAIT.CONTACT | 步行或奔跑 | 实证审看 | 逐帧看触地、推离和后跟收住，鞋底与路面纹理可判读，遮挡段明确标记。 | [director-contract](director-contract.md)、[review-and-edit](review-and-edit.md) |
| GAIT.RHYTHM | 步行或奔跑 | 实证审看 | 在原速与逐帧回放中审步距、步频、上身与摆臂的自然变化，识别照搬占位动作。 | [director-contract](director-contract.md)、[review-and-edit](review-and-edit.md) |
| GAIT.RESPONSE | 步行或奔跑 | 实证审看 | 观察人物遇到坡度、行人或目标时的选择和真实反应；缺乏反应或明显僵硬则退片。 | [director-contract](director-contract.md)、[review-and-edit](review-and-edit.md) |
| VOICE.RETURN | 有台词 | 实证审看 | 听审台词、声线、唇形、停顿、重叠与听者反应，转写只作定位。 | [acting-and-look](acting-and-look.md)、[review-and-edit](review-and-edit.md) |
| PROP.RETURN | 有道具 | 实证审看 | 逐帧观察道具手别、支撑、转移、遮挡后归属与数量。 | [space-and-blender](space-and-blender.md) |
| DANCE.RETURN | 原舞项目 | 实证审看 | 对照原舞真实节拍、音乐、转身、手脚和接触，单独评价深度或空间辅助造成的偏差。 | [dual-reference-dance](dual-reference-dance.md)、[depth-motion-workflow](depth-motion-workflow.md) |
| EDIT.RETURN | 保留表演换景 | 实证审看 | 核对真实换景回片是否保留了冻结表演、机位、真实接触阴影及接缝。 | [case-mangzhong-production](case-mangzhong-production.md) |

## 剪接

| 规则 | 适用范围 | 检查方式 | 通过条件 | 依据 |
|---|---|---|---|---|
| CUT.ACCEPTED | 所有项目 | 程序核验 | 每个参与连剪的真实回片有本版本的逐帧回放、听审及明确验收。 | [preflight-and-joins](preflight-and-joins.md)、[review-and-edit](review-and-edit.md) |
| CUT.PLAYBACK | 多镜剪接 | 程序核验 | 每个接点的连续窗口对得上实际两段源文件的裁切帧，并有逐帧播放凭据。 | [preflight-and-joins](preflight-and-joins.md)、[review-and-edit](review-and-edit.md) |
| CUT.JOIN | 多镜剪接 | 实证审看 | 每一处切点各自记录跨越切换帧的观察，核对前镜收势、后镜起势、站位、方向及持物。 | [preflight-and-joins](preflight-and-joins.md)、[review-and-edit](review-and-edit.md) |
| CUT.SOUND | 多镜剪接 | 实证审看 | 每一处实际切点单独听两侧声尾、声头和音量，记录具体声音与画面的关系。 | [preflight-and-joins](preflight-and-joins.md)、[review-and-edit](review-and-edit.md) |
| CUT.GAP | 发现接镜缺口 | 实证审看 | 发现缺步、跳位或门扇状态断裂时，补出确实发生且能接上的动作并检查两侧边界。 | [preflight-and-joins](preflight-and-joins.md) |
| CUT.RETAKE | 局部重拍 | 实证审看 | 局部重拍保留来源、原区间、动作因果及入出点，已认可表演按用户范围保留。 | [review-and-edit](review-and-edit.md) |
| CUT.CANVAS | 清理画布 | 程序核验 | 剪接前核对同项目删除前后两次画布回读，引用同一份弃用清单，确认角色和仍用素材都在。 | [preflight-and-joins](preflight-and-joins.md) |

## 成片交付

| 规则 | 适用范围 | 检查方式 | 通过条件 | 依据 |
|---|---|---|---|---|
| EXPORT.RESOLUTION | 所有项目 | 程序核验 | 新成片导出为720p，指定旧片剪辑例外需对应用户原话和同一素材。 | [review-and-edit](review-and-edit.md)、[tools](tools.md) |
| EXPORT.FRAMES | 所有项目 | 程序核验 | 对最终导出本身从头到尾逐帧回放，检查全部接缝、首尾及黑帧。 | [review-and-edit](review-and-edit.md)、[tools](tools.md) |
| EXPORT.SOURCES | 所有项目 | 程序核验 | 交付使用的源版本均有实际逐帧验收；若为单镜直交，核对同一文件的验收。 | [review-and-edit](review-and-edit.md)、[tools](tools.md) |
| EXPORT.JOINS | 多镜剪接 | 程序核验 | 成片对应的实际剪辑单、输出指纹和每个切点均有当前版本的核验。 | [preflight-and-joins](preflight-and-joins.md)、[review-and-edit](review-and-edit.md) |
| EXPORT.AUDIO | 所有项目 | 实证审看 | 听完整个最终导出，核对声源、接缝、静音、音画同步与片尾。 | [review-and-edit](review-and-edit.md)、[tools](tools.md) |
| EXPORT.CAPTIONS | 所有项目 | 实证审看 | 有字幕时逐帧核对时码、词句、清晰度与安全框；无字幕按实际交付约定。 | [review-and-edit](review-and-edit.md)、[tools](tools.md) |
| EXPORT.RECORD | 所有项目 | 实证审看 | 提供可用成片、真实版本、时长、认可镜头与工程索引，准确标明未审或未完成项。 | [review-and-edit](review-and-edit.md)、[tools](tools.md) |
| MUSIC.MASTER | 连续原曲 | 实证审看 | 母带保持连续，按原片起止帧与真实音轨校验原速、切入点、音频包或解码 PCM。 | [review-and-edit](review-and-edit.md)、[case-1a-production](case-1a-production.md) |

