# E:\World 本机资产快照

检查日期 **2026-11-11**。下面是本次实际观察，不是永久清单。使用前重新查文件、当前项目说明及认可版本，不能因路径曾出现就重建用户已经删除的素材。

## 已完成的原生检查

| 资产 | 观察结果 | 适合下一步 | 尚未证明 |
|---|---|---|---|
| Eve Complete | 完整 RAR 内可提取 `.blend`；Blender 5.2.2 LTS 打开；主骨架 368 骨；身体 25,182 顶点，约 1.67 m；70 张打包图像，未见缺失外部贴图 | 已实际渲染全身 384×576、面部 512×512 PNG，并看图核对；可作为静态参考候选 | 双手约束有两处依赖循环；运动、换装变形、表情和精确手部接触未验收 |
| m1063 服装 | `Blend.blend` 原生打开；单个服装网格 52,851 顶点，无骨架；4 张外部 4096 贴图均存在 | 衣物候选，另行试穿/绑定 | 不是完整女性角色；不能直接当作已可动画人物 |

Eve 来源目录：

`E:\World\Blender剑星伊芙Eve Complete星刃3D模型带绑定两套服装`

该目录内 `Eve-complete---Billyhhyb-Patreon-Reward.rar` 是有效内层包；`.blend` 路径为 `Eve complete - Billyhhyb Patreon Reward\Stellarblade Eve v1-by Billyhhyb.blend`。本次提取到工作目录的 `review/asset_probe`，原压缩包不改动。外层 `Eve Complete (Blender).rar` 还包含该内层包及预览。

Eve 的实际身体对象名 `body`、主骨架 `eve`；服装/发型集合包括 `default outfit`、`swimsuit`、`front hair1`、`front hair2`。本次参考使用默认绿色服装，隐藏 `swimsuit`、`front hair2`、`lights.001`，用独立参考灯光渲染。根据命名或可见性不能自行确认另一套衣服没有互穿，换装后需再看图。

m1063 路径：

`E:\World\m1063_Blender+MD+Clo3d女性内衣夹克牛仔短裤3d模型obj\m1063_Blender+MD+Clo3d女性内衣夹克牛仔短裤3d模型obj\2_BLEND\Blend.blend`

其单位比例为 0.01，尺寸不能直接按同样原始数值与 Eve 拼接。当前它只是服装资产，先测比例和适配再使用。

## 不能当作完整可用资产的条目

- `24组Blender人物皮肤3D模型场景`：实际只有 4 个 `.rar.baiduyun.p.downloading` 文件，仍在下载中。
- `Blender室内场景3D资产模型合集包`：实际只有 4 个下载中占位文件，不能称已有完整厨房/浴室/客厅场景。
- Humanify、Global Skin 等名称对应工具/插件，不是已完成角色；鞋类压缩包未做原生审查。
- `E:\World\AGENTS.md` 提及的 Character328 历史交接及若干目录本次未发现。它们不是可自动恢复的素材清单，也不改变本任务 Blender + LibTV 路线。

## 使用原则

`inventory` 只发现候选并标出下载状态；后续检查依次区分：文件存在 → 压缩包完整 → 原生打开 → 贴图/比例/可见服装 → 静态参考可用 → 动作可用。缺角色时先告知现有候选，用户没有选定 Eve 就不能把她默认作为所有故事主角。

现成模型不等于已拥有任意发布权；仅记录用户能提供的用途/来源信息，不杜撰授权。此插件发布包不包含模型、渲染人物图或教程原视频。项目内的派生参考与源路径对应，源 `.blend` 和压缩包只读。

本机原生程序：`E:\World\blender\blender.exe`，本次版本 5.2.2 LTS。下一次执行前重新确认存在和版本。
