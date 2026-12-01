# 《范式岛》Paradigm Island 简体中文汉化工程

适用于 Windows Steam 构建 21259010。玩家可从 [GitHub Releases](https://github.com/zfyu222/paradigm-island-hanhua/releases/) 下载补丁。[Steam 商店](https://store.steampowered.com/app/2780990/)

## 可编辑文件

| 内容 | 译文与定位 |
| --- | --- |
| 界面、对白、选项与任务 | [正文译文](paradigm-island_text_translated.csv) · [正文资源映射](paradigm-island_text.mapping.json) |
| 标题、菜单和场景贴图等 | [图片译文](paradigm-island_images_text_translated.csv) · [图片定位映射](paradigm-island_images_text.mapping.json) · [贴图覆盖](Repack/player-test-image-coverage.json) |
| 开场过场 4 条同步字幕 | [字幕译文](Cinematic/paradigm-island-cinematic_text_translated.csv) · [时间轴](Cinematic/timeline.json) · [复核记录](Cinematic/review.json) |

## 构建

1. 将本工程放在 [StaticHanHua 工作区](https://github.com/zfyu222/StaticHanHua)的 `Projects/paradigm-island` 下，使用 `Game/` 目录联接定位本机的原版 Steam 安装。安装 Python 3.12、UnityPy 1.25.4、fontTools、Pillow、PowerShell 7 和 .NET SDK。
2. 用 [文本提取脚本](Tools/extract_text.py)从本机原版重建正文源 CSV，并通过 [资源映射](paradigm-island_text.mapping.json)的 SHA-256 核对。贴图从本机原版通过 [贴图导出脚本](Tools/export_images.py)取得。图片合入需另备经视觉复核的本地纹理成品与合入清单，以 [覆盖清单](Repack/player-test-image-coverage.json)为准。
3. 运行 `python Tools/build_patch.py --out Repack/build/local --image-manifest <本地图片合入清单>`。回填需要工作区的 [资源映射模块](https://github.com/zfyu222/StaticHanHua/blob/f421b17aa580cd4d555d4ba5ee80f68a8aa668c9/Tools/localization/workflow_resource_occurrences.py)、[图像哈希模块](https://github.com/zfyu222/StaticHanHua/blob/f421b17aa580cd4d555d4ba5ee80f68a8aa668c9/Tools/image_text/core.py)、[Noto Sans SC](https://github.com/zfyu222/StaticHanHua/tree/f421b17aa580cd4d555d4ba5ee80f68a8aa668c9/Tools/Fonts/NotoSC)以及两个版本的 Mono.Cecil。将 0.9.6 置于工作区的 `Tools/XUnity.AutoTranslator/libs/Mono.Cecil.dll`，将 0.10.4 置于 `Tools/XUnity.AutoTranslator/libs/MonoMod/Mono.Cecil.dll`。[Mono.Cecil 上游](https://github.com/jbevain/cecil)
4. 运行 `python Tools/build_cinematic_patch.py --base Repack/build/local --out Repack/build/local-cinematic`。脚本根据视频帧号叠加字幕，用现有中文后备字体绘制。字幕不改写原片。构建与回放命令见 [制作说明](Dispatch/developer-release-prep.md)。

## 验证

正文与图片的导出摘要可用于核对工作副本的译文和源文哈希。构建完成后可用 [本机安装工具](Tools/install_patch.py)和 [Windows 差分包回放工具](Tools/verify_release_delta.py)检查目标文件、安装和还原。完整画面重建需要本机游戏以及自行重建的贴图成品。

- [正文导出摘要](TranslateFiles/reports/final_validation.json)
- [图片导出摘要](TranslateFiles/image-text/TranslateFiles/reports/final_validation.json)
- [发布封面素材出处](Dispatch/Artwork/source.md)
