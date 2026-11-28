# 1A到《寄明月》：已核对的资产、物理缺口与下一步

2026-11-12读取本机记录的快照，不是新模拟结果；每次续接重新核对本节引用的实际文件。项目根 `E:/BehindFog`，以下相对路径从此起算。本次只更新流程，不修改1A生产资产或原物理验收。

## 明确的当前来源

- 身份及可复用静态外观：`assets/Models/1A/portrait_refine_v002/current_candidate.json` 指向 `candidate_v012/1A_portrait_refined.blend`。选择依据为同目录 `kinematics_handoff.json`，含当前脸形、眉毛、121487根原生发丝、全框金色眼镜及头颈外观。此状态不再以较早 `appearance/final_v001` 或 `head_finish/v002` 代称。文件清单与历史SHA以交接为准，本次不宣称重新运行了Blender验收。
- 动作头回接：`assets/Models/1A/motion/head_refresh_v001/handoff_v005.json`，工程 `1A_motion_selected_head_v005.blend`。保存重开、192骨架姿态保持、代表口腔接触及预览已有记录；`dynamic_hair_contact`、`coupled_physics`和运行时均false。来源文件中的“接收待完成”被此较晚回接记录部分覆盖，但不能扩成完整物理通过。
- 八秒冻结动作：`assets/Models/1A/motion/jimingyue_kinematics_v001/composition_fan_timed_v009/merged_performance.npz`，记录SHA256 `1896857ce5f257de9c7c69f2714037d154100ab9572ec525f892f3a3fdf6b670`；原片PTS约24.001–31.959秒，192采样。差分用 `time_s`，`source_pts` 为1/16000秒tick。每个报告必须注明片段时间/原片时间及动作身份。
- 全曲身体：`docs/architect/tasks/1a-full-dance-motion.md` 于2026-11-12记载3403帧真实身体观测，完整逐镜拟合仍在准备，输出范围 `motion/jimingyue_full_performance_v001/body/`。不能把八秒循环或现存全长文件名说成整曲物理已完成。

## 五类物理现状

| 类别 | 可复用成果 | 本轮仍必须解决 | 证据入口 |
| --- | --- | --- | --- |
| 衣鞋自然状态 | 原衣片/缝合/扣合、鞋楦语义及部分脚袜局部修复；最终654048细分衣面初态0自交/0人体交叉；细分接触传力方向导数、虚功、互反力检查已通过 | 衣物初态仍约11.3倍局部主伸长，扣件间距与预载未自然消退；重力首个非线性步未通过，整衣落稳/动态双向未完成。鞋脚承重/滑动/摩擦不是静态合脚即可继承 | `docs/architect/tasks/1a-human-garment-motion.md`，`assets/Models/1A/motion/human_garment_motion_v001/`；`docs/architect/tasks/1a-foot-performance.md` |
| 肌肉/软组织 | 原皮肤精确嵌入体积、全局隐式方程、接触互反和CCD；当前domain_v011/setup_v006为10633动态皮肤点、115726体积单元；准备112步受力残差约0.000356506 N | 同步状态主伸长约2.855仍不合格；113步大边界运动仍在修复，未覆盖目标PTS88与完整八秒。质量/材料/有限支撑未完成解剖标定，胸部域重叠去重和整衣双向未完；主动肌肉收缩/肌力没有已验证交付证据 | `docs/architect/tasks/1a-soft-tissue-reduced.md`，`assets/Models/1A/motion/soft_tissue_reduced_v001/` |
| 表情模拟 | FACS/口腔/眼睑、328根原生睫毛与受限控制；八秒嘴形192样本接触已检查；新静态头回接九姿态口腔交叉清零 | 八秒特定曲线通过不覆盖所有表情组合；历史中性/强制闭唇仍43/69对唇相交；需在当前v005头下重验目标组合和连续接触。睫毛仅控制折线检查，面部肌力未测；不能把51键存在当全脸生理模拟完成 | `docs/architect/tasks/1a-face-performance-rig.md`、`1a-eyelid-finish.md`、`1a-dance-expression-finish.md`、`1a-motion-head-refresh.md`；`motion/dance_expression_finish_v001/README.md` |
| 动作力度 | 原341骨、骨长、真实PTS、身体/面部观测与受限拟合，已能计算驱动速度/加速度 | 仍有24脚/帧与支撑假设冲突、严格高跟支撑16处失败；部分目标不可达。动力学力矩、地面反力、承重/动量和全身响应没有整体通过；全曲拟合未完成 | `docs/architect/tasks/1a-foot-performance.md`、`1a-full-dance-motion.md`；`motion/jimingyue_fit_v001/report.md` |
| 环境交互 | 局部扇子握持真实几何、四姿态接口；静态/局部接触核与等反力检查 | 旧整段扫描126–133采样仍碰左上腿（原片29.251–29.543秒），`integration_allowed=false`；抓握力/摩擦/力矩、释放与连续碰撞未验收，脚地承重也未通过。更换动作后须重新扫描，不把旧失败时刻机械套入新动作 | `docs/architect/tasks/1a-fan-grasp.md`、`1a-foot-performance.md`；`motion/fan_grasp_v001/` |

毛发独立缺口：`docs/architect/tasks/1a-dance-hair-contact.md` 保留121487根及原映射，0/88/130离散姿态的头/身体中心线交叉已处理，但各与衣物仍31976/37429/19974根交叉。八秒惯性、衰减、有限半径及连续接触尚未完成，`integration_allowed=false`。这些数字属于该旧检查源，不是对当前新头/新衣的重新测量；当前组合仍需新的真实检查。

物理字段公共合同：`tools/blender/one_a_human_garment_motion/contracts/simulation_fields_v1.md`；当前不同 `simulation_information_*` 保存不同实验域。索引/格式通过不代表求解通过；不能把多个试验的质量、节点、时间和通过项拼成一个不存在的全角色结果。

## 近期推进顺序

1. 保留当前外观，选定同一当前头/身体/衣鞋/扇/地面和冻结动作；重算与新头颈相关的碰撞/附着输入。1A原细雕与投影历史作为复用来源，不再作为必经返工清单。
2. 解决真实纸样预应变/扣合加载与自然落稳；并续接当前软组织准备112→113步及已知失败窗口，保持原材料/骨架/阈值，不用改名或放宽门槛推进。
3. 补齐实际承重/接触反力、动作力矩和肌肉建模缺口；把鞋地、手扇、身体、衣物与毛发纳入同一动作范围。动作不可行时记录原因及待决定的上游修订；本次不解除冻结动作约定。
4. 在当前头上验证本段所需表情、口腔/眼睑/眉睫随动；用投影即可提供身份外观，不因省雕刻省掉这一动态检查。
5. 从连续初态贯通八秒全部原PTS和帧间接触，物理量与真实外观分别通过，再按实际机位导出参考MP4。完整3403帧扩展按摄影机分段续接；物理时间不能在剪辑点任意归零。
6. 对这段已通过的参考建立第一条生成模型验证：身份图负责脸，物理视频负责身体/表情/接触时序；回片比较物理保持。此步骤需要实际生成授权，本次更新未执行。

八秒贯通以前可准备故事、原片观测、参数校准和生成包草稿；不能交付“已完成真实物理参考”。当前五类均不应自动登记为完整 `passed`。已有失败不由本工作流更新消除。
