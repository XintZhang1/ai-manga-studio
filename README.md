# AI 漫剧导演工作台

`ai-manga-studio` 是一个 Codex 插件，用于制作剧情漫剧、短片和舞蹈视频。它把剧本、Blender 白模、导演稿、出片和审片放在同一套工作流程里。每个镜头可以追溯到实际使用的人物参考、机位、表演节拍和上一镜接点。

当前版本为 **2.1.0**，加入了剧情成片的双语对白、时间过渡和片尾歌词规范。

## 安装

在支持插件市场的 Codex CLI 中运行：

```sh
codex plugin marketplace add XintZhang1/ai-manga-studio
codex plugin add ai-manga-studio@ai-manga-studio-marketplace
codex plugin list --marketplace ai-manga-studio-marketplace
```

也可以克隆仓库后，将 `codex plugin marketplace add` 的参数换成仓库的本地路径。安装后，在 Codex 中调用 `ai-manga-director` 技能。

## 从哪里开始

给 Codex 一段剧本或一支参考视频，说明要交付什么、已经认可的角色和场景有哪些。接续已有项目时，提供项目目录、当前台本和选用的回片。

> 使用 ai-manga-director，把这段剧情拆成可接拍的镜头。沿用我给的人物和场景，先做 Blender 白模和分拍导演稿，再选一条短镜供审阅。

1. **预演** — 用 Blender 中的简单几何体安排人物站位、走位、接触和摄影机。角色原图固定外观，白模提供空间和动作依据。
2. **导演稿与生成** — 按全局说明、镜头时间轴、镜内分拍编写可执行导演稿。依项目选择 LibTV Seedance 或 Kling，先审代表短镜，再按认可回片的实际接点继续拍摄。
3. **后期交付** — 对齐最终剪辑和声音。剧情成片逐场核对对白，英文在上、中文在下，中文稍大。对白和时间提示用正体，仅歌词用斜体。闪回或回切较早时刻时，按剧情需要添加居中的双语时间提示。

## 依赖

- **Codex** 用于加载技能和运行本地工具。
- **Python、Blender 和 FFmpeg** 按需用于项目检查、白模预演、媒体检查和组接。
- **LibTV 或 Kling** 生成需要各自的插件、账号和可用额度。已有回片可直接进入本地审片和后期。
- **飞书** 是可选的审片渠道，使用单独配置的 MCP 服务。

## 手册

- [技能入口](plugins/ai-manga-studio/skills/ai-manga-director/SKILL.md)
- [脚本命令与项目结构](plugins/ai-manga-studio/skills/ai-manga-director/references/tools.md)
- [正式剧集与逐镜审阅](plugins/ai-manga-studio/skills/ai-manga-director/references/series-release.md)
- [成片字幕与时间过渡](plugins/ai-manga-studio/skills/ai-manga-director/references/review-and-edit.md#成片字幕与时间过渡)
