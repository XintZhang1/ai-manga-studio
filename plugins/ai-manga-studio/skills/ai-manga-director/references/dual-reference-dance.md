# 原舞主控、Blender辅助的短镜头

舞蹈默认用原舞控制编舞，用Blender规则物体安排站位和机位。详见[占位与表演流程](proxy-dance-workflow.md)。占位场景可留在本地指导导演稿；确需空间视频约束时再绑定原舞和Blender双参考。

先按[人物/场景工作流](character-scene-workflow.md)完成角色准备，登记 `source_motion_blender_spatial`。按原舞时间轴记录站位和朝向，在切点检查占用范围与构图；表情依据动作分时设计。

## 素材权责

- 原始人物图片：目标演员的脸、发型、眼镜、体态、衣服、鞋与配饰。
- 原舞视频：动作次序、速度、原曲节拍、握持、四肢轨迹、承重和实际接触。排除源演员身份、衣服、原片布景、字幕和水印。
- Blender视频：人物在画面中的大致站位、空间占用和已说明的近似效果。排除精确舞步、握扇与接触标准；未通过的穿插、僵硬和物理不能成为目标。

有冲突时依上述职责处理。不要因为导演稿写得长就认为时间正确：起身、落脚、开扇、收扇等转折必须在原舞实际帧中定位。用文字解释可见动作，不能重新编排其速度。近景遮挡处记录“原片不可见”，不把Blender推测当成观测。

只有一把折扇，握持和辅助手按原舞执行。左手辅助触碰扇骨/扇柄与左手拥有第二把扇子是两回事；不得以绝对空手约束破坏原片合扇动作。

## 短镜头设计

按用户确认的时长范围把完整原曲切成无漏段的时间线。1A当前选择6–10秒独立生成。每镜仍写全局层、时间轴和八维表演卡；动作起势、峰值、收束与下一镜状态明确，不能因变短而退回一句“跟视频跳舞”。

先根据原舞落脚、转身、手势或音乐句尾选择切点，再安排机位与布景。允许舞台空间在明确剪辑切点改变，镜头内保持一种主要摄影动作。需要看清脚步时保留全身，强调握扇/表情的中近景不得遮掉正在审查的身体接触。场景变化不能导致服装、扇子数量和舞步重新开始。

用户要求统一布景时，用同一场景母图与`scene_id`控制各镜，切机位不重新设计建筑。1A后来改为统一嫦娥月宫，此决定覆盖前一版月庭/灯廊/月台换景计划；已认可的人物回片保留。

双视频逐镜同起点、同帧数、同帧率；只去掉Blender音轨。保留原片，不把两条参考拼成左右分屏代替两个有明确职责的输入。所选4.0全能参考当前允许多个视频，但所有参考视频时长合计最多30秒；逐次依据实时能力复核。两段同长6–10秒参考合计12–20秒，另有输出时长；输入视频也计费，不能把输出秒数当作全部费用。

## 数据合同

在project.json与每镜保存相同的 `dance_reference_policy`：

```json
{
  "mode": "source_motion_blender_spatial",
  "motion_reference_id": "DANCE_SOURCE",
  "spatial_reference_id": "BLENDER_SPACE",
  "motion_source": {"path": "实际原舞路径", "sha256": "实际哈希"},
  "output_duration_range_seconds": [6, 10]
}
```

原舞参考 `role=motion`、`provenance.kind=motion_video`，提供 `motion/timing/prop_grip`；Blender参考 `role=layout`、`provenance.kind=blender_spatial`，只提供 `positioning/approximate_effects`，排除 `identity/motion/prop_grip`。两个media对象登记相同 `source_range_frames/fps/frame_count`，分别测得 `has_audio=true/false`。每镜 `cut_contract` 保存 `scene_id/camera_id/entry_cut/exit_cut`。

镜头道具的 `other_hand=source_assist_only` 表示另一只手不持第二件道具，但允许原舞明确存在的辅助接触。其他作品继续使用其真实持物规则，不推广为所有道具的固定要求。

准备工具检查来源、时长、角色职责和状态，不能自动验收自然度。先审正式首镜的原图人物、原舞握持和脚步，再推进已授权余镜。重做按Kling单次提交与新授权规则执行，禁止用改名绕过收费重试。
