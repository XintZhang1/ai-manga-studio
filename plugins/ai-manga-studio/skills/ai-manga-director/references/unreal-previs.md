# UE 原生动作核验

选用 UE 的镜头把关卡、Sequencer、支撑物和预制人物的骨骼组件写入导演稿的 `ue_previs`。帧区间左闭右开，帧号使用序列的显示帧率，长度单位为厘米。用工程实际的编辑器执行以下命令。

```powershell
python scripts/manga_project.py lint-ue-shot shot.json --editor "C:/path/to/UnrealEngine/Engine/Binaries/Win64/UnrealEditor-Cmd.exe" --out measured.json
```

一个镜头可以在手扶石沿与双脚承重期间使用不同的采样范围。每个 `plant` 项按当前支撑物局部坐标检查脚底滑移，适用于静止地面和运动中的车辆。接触偏移应来自当前鞋底或角色站立基准。用 `clear_segment` 对指定实体扫掠一段肢体，`motion` 检查被绑定骨骼的实际位移，`surface` 检查指定世界点的支撑面。联系摄影机取景核对角色是否被遮住。

```json
{
  "ue_previs": {
    "project": "../../EP02.uproject",
    "map": "/Game/EP02/Maps/EP02_Stage",
    "sequence": "/Game/EP02/Sequences/LS_RiverRise",
    "shot_id": "R06",
    "fps": 24,
    "start": 0,
    "end": 192,
    "receipt": "R06_native.json",
    "checks": [
      {"id":"hip_rise","kind":"motion","actor":"MH_YoungLux","component":"Body","bone":"pelvis","range":[116,167],"min_cm":20}
    ]
  }
}
```

编辑器记录引擎版本、实际相机、每次命中的支撑物、碰撞位置和法线，以及当前工程、关卡、序列和所用资产的指纹。已有记录可由 `lint-physical-blocking PLAN --out RESULT` 重验。资产或阈值变化后重新执行编辑器采样。运动学接触查询和 Chaos 随时间推进的刚体模拟分别记录。

短跳可用 `ballistic` 检查离地后到着地前的连续帧。选择覆盖最高点的至少五帧，指定骨骼、重力相对误差、轨迹拟合误差和最低拱高。报告给出由骨骼世界高度拟合的垂直加速度和当前关卡重力。人物髋部是观察点，全身重心仍需结合姿势审看。

逐镜审片时以原速看准备、换支撑、腾空、落地和收势，再定位有问题的帧。数值通过后仍保留导演对自然度的审阅状态。只有当版镜头已获认可，生成提示词才交接动作职责。示例正文可写为「沿用 UE 参考的起身时机与机位。她听见侍女喊声，先看一眼身旁的人，放下手后呼出一口气。湿衣的深色布料保留吸水后的重量与斜侧日光。」

在 `reference_files` 里为 `previous_return`、`depth_mocap`、`ue_previs` 分别登记可读视频。插件通过 ffprobe 读取文件的实际时长。分镜表可以先写预期时长，待首镜承接素材和后续实际返片就绪再登记原件。

选用 UE 动作的送拍稿可以填写 `ue_generation_direction`。其中 `rendering` 写光照、材质与画面质感，`acting` 写演员看到或听到什么、怎样回应，`dialogue` 和 `sound` 按镜头填写。原速审片认可后，在 `motion_review` 登记 `verdict` 为 `accepted`、本地 `video` 路径、`video_sha256` 和本镜原生记录的 `receipt_sha256`。打包时插件核对两份文件、序列帧率和影片帧数，随后只把一条 UE 参考说明及上述表演、渲染文字写进提示词。技术测量可在审片前独立运行。
