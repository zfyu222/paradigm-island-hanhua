# 《范式岛》开发工程发布准备

从项目根目录的 [README](../README.md) 进入工程。Windows Steam 构建 21259010 保存在本机，由工程的 `Game/` 目录联接定位。提取、回填脚本按 StaticHanHua 的 `Projects/paradigm-island` 布局寻找共用工具。

## 可编辑成果

- [正式正文译文](../paradigm-island_text_translated.csv)、[正文资源映射](../paradigm-island_text.mapping.json)和[交付验证](../TranslateFiles/reports/final_validation.json)。
- [正式图片译文](../paradigm-island_images_text_translated.csv)、[图片定位映射](../paradigm-island_images_text.mapping.json)和[贴图覆盖清单](../Repack/player-test-image-coverage.json)。
- [正文提取](../Tools/extract_text.py)、[贴图导出](../Tools/export_images.py)、[程序集工具](../Tools/extract_managed.ps1)、[引擎回填](../Tools/build_patch.py)和[本机验证安装](../Tools/install_patch.py)。

## 重建与核对

1. 在已安装 Python 3.12、UnityPy 1.25.4、fontTools、Pillow 与 PowerShell 7 的开发机上，把工程置于 StaticHanHua 的 `Projects/paradigm-island`。回填依赖工作区 `Tools/localization/workflow_resource_occurrences.py`、`Tools/image_text/core.py`、`Tools/Fonts/NotoSC/NotoSansSC-variable.ttf` 和 Mono.Cecil。原版 Steam 资源由开发者本机提供。
2. 使用提取脚本从原版重新生成与正式验收哈希一致的源文 CSV。准备与贴图覆盖清单一致的本地图片合入清单后，在项目根目录执行 `python Tools/build_patch.py --out Repack/build/local --image-manifest <本地图片合入清单>`。完成的贴图成品含有原游戏画面，需从本地安装和已发布的图片译文重建。
3. 使用 [开场字幕回填](../Tools/build_cinematic_patch.py) 叠加 [过场字幕译文](../Cinematic/paradigm-island-cinematic_text_translated.csv) 和 [时间轴](../Cinematic/timeline.json)。安装 .NET SDK 后运行 `python Tools/build_cinematic_patch.py --base Repack/build/local --out Repack/build/local-cinematic`，字幕回填使用工作区的 Mono.Cecil 0.10.4。
4. 有经哈希核对的原件备份及含字幕的回填目录时，执行 `python Tools/build_release_delta.py --build Repack/build/local-cinematic --exe Game/ParadigmIsland.exe --output Dispatch/Candidate --guide Dispatch/release-notes-draft.txt`。使用 [候选包回放工具](../Tools/verify_release_delta.py) 校验从 ZIP 解压后的两个玩家入口。

首次公开时，从通过审核的文件建立独立默认分支。将源文全文、原始和已合成游戏资源、备份、私有运行记录、模型缓存及 ZIP 排除出开发仓库。社交平台截图留在本机。推送前逐项检查公开资源映射中的原文和外部素材。完整贴图重建依赖本地图片合入清单及排版、视觉复核工件。发布 ZIP 可独立用于核对重建后的目标文件哈希。
