# Style Discovery · 画风选择与融合

在 ComfyUI 画布里浏览本地 Style Discovery 的 Anima 与 MOSS 画风库。无需启动选片台，不修改数据库或复制图库。适用于 ComfyUI 0.50.0、前端 1.62.4 和 Python 3.11，运行依赖由该版 ComfyUI 提供。

## 首次安装

1. 在运行 ComfyUI 的电脑上准备自己的 [Style Discovery](https://github.com/Kegekkk/StyleDiscovery) 画风库。新用户先在选片台中导入画风，确认能看到图片。分享包不含图库、角色、模型和个人工作流。
2. [下载仓库源码](https://github.com/Kegekkk/StyleDiscovery/archive/refs/heads/main.zip) 并解压。只把其中的 `ComfyUI-StyleDiscovery` 子文件夹复制到 `ComfyUI/custom_nodes/`。安装后的入口文件应为 `ComfyUI/custom_nodes/ComfyUI-StyleDiscovery/__init__.py`。
3. 在插件文件夹内复制 `config.example.json`，将副本命名为 `config.json`。把 `data_dir` 的值改成自己的图库根目录。Windows 路径建议使用正斜杠。升级时保留已有的 `config.json`。
4. 重启 ComfyUI，通过本机的 `127.0.0.1` 或 `localhost` 打开页面，按 Ctrl + Shift + R。双击画布，搜索 **Style Discovery**，点击 **添加画风**。能看到自己的缩略图就说明连接成功。

只选图、输出 IMAGE 和名称可跳过 SnapRef 安装。要向底模应用参考，还需要安装对应的 [SnapRef 节点](https://github.com/ArcAnima/SnapRef) 和适配器。Anima 使用 [SnapRef v3](https://huggingface.co/0ppxnhximxr/snapref-v3)，MOSS 使用 [SnapRef Moss v4](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-v4)。插件依赖这些节点的内部接口，其他版本未必兼容。

## 统一节点

重启 ComfyUI 后，在浏览器按 **Ctrl + Shift + R** 重新加载页面。在画布上搜索 **Style Discovery**，选择 **画风选择与融合**。旧版 Mixer 工作流会自动使用这个节点，原有 MODEL 连线保持不变。部分旧工作流的自定义标题仍显示 Mixer。

只想选图时，点 **添加画风** 后可以直接使用 IMAGE 和 STYLE_NAME，无需连接模型。需要向模型应用参考时，请从未应用 SnapRef 的底模开始，把 MODEL 接到采样器或后续的模型处理节点。

| 底模 | 适配器示例 | 输入 | 输出去向 |
|---|---|---|---|
| Anima | Anima / snapref_v3_fp8.safetensors | model、vae、clip | KSampler 或 LLLite |
| MOSS | MOSS / snapref_moss_v4.safetensors | model、vae | Skip Layer Guidance 或采样器 |

| 启用的画风 | 未连接角色或角色强度为零 | 已连接角色且角色强度大于零 |
|---|---|---|
| 0 张 | 原模型直通 | 纯角色参考 |
| 1 张 | 单画风 | 角色＋画风 |
| 2 张以上 | 画风融合 | 角色＋画风融合 |

整体强度为 0 时，MODEL 始终直通。IMAGE 输出列表中第一张权重大于 0 的参考图，透明区域按白底合成。STYLE_NAME 按列表顺序用 ` + ` 连接启用的画风名称。没有启用的画风时，IMAGE 分支跳过执行，名称为空，模型分支仍可运行。

## 选择与调整

只留一张卡片时，预览会自动放大。用左右箭头或「随机」在刚应用的筛选结果内切换，点画风名称打开图库。添加第二张后显示多张卡片，删除至一张会恢复单图布局。权重为 0 的卡片保留在界面，方便重新启用。

1. **添加画风** 每次添加一张参考图，可从两个库自由组合。选择已融合的卡片时，使用该卡片成图作为一张新参考图。
2. **载入配方** 将历史融合记录拆回当时用的各张参考图与权重，替换当前的画风列表。不会替换模型、角色、提示词、整体强度、保真度或种子。跨库复制的记录仅在成图摘要和原配方信息能唯一对应时恢复。源图缺失时可以改用「添加画风」选择融合成图。
3. 点击卡片放大，点「更换」可保留该位置的权重。滑块与数字框可调 0 到 2，0 停用，1 为正常强度。各权重独立，不强制相加为 1。**整体强度**同时作用于画风和角色。调参后需要运行工作流才能看到新成图，节点上显示的效果是已有历史图。
4. 可将角色图接到 **character**，角色强度独立可调。批次中的图片按同一角色的不同参考处理，启用的角色图与画风图合计最多 8 张。图层较多时可以在卡片区滚动或拉大节点。
5. 保存工作流会记录源图标识、排列和权重，不向 Style Discovery 写入。迁移到其他机器时需同时保留对应画风库。

Anima 纯画风且最多 3 张时使用 SnapRef 的 Style 模式，有角色或超过 3 张时使用 Mix 引擎。MOSS 采用 SnapRef Moss v4 的单图分支强度和多图独立权重。插件依赖对应的 SnapRef 接口。换用不同插件版本、参考模式、模型或生成设置时，成图可能与历史结果有差别。

## 兼容旧版 Loader

旧版 Loader 继续支持原工作流的 IMAGE、STRENGTH、STYLE_NAME 三个输出。新工作流建议使用上面的统一节点。旧 Loader 需要另外连接 SnapRef。

1. 通过本机的 127.0.0.1 或 localhost 打开 ComfyUI。在画布双击，搜索 **Style Discovery**，添加 **画风选择**。
2. 点 **打开画风库**。可按名称、源文件名、编号、收藏、喜欢、融合等筛选。「全部」隐藏已淘汰项。搜索栏以外可用方向键左右切换。
3. 单击卡片查看右侧原图、卡面或历史成图，点击大图放大。双击卡片或点 **应用画风** 确认。打开图库和点击「刷新」都会重新读取本地库。
4. 节点上的左右箭头及「随机」在刚应用的筛选结果中切换。随机只切一次，排队时不会自动改变。保存工作流会记住库、画风标识和强度。筛选条件与预览模式只在本次浏览中使用。

效果图优先显示指定封面，再用最新的可用成图、分享卡面或原图。这里汇总所有角色组合的历史，实际出图还取决于角色、提示词、模型、种子和采样参数。

## 连线

| 场景 | IMAGE | STRENGTH | 设置 |
|---|---|---|---|
| Anima 单画风或带角色 | SnapRef (Mix) → style | style_strength | 角色图可接 character |
| MOSS 单画风 | SnapRef Moss (Advanced) → image_1 | strength | mode 选 Style |
| MOSS 角色加画风 | SnapRef Moss (Advanced) → image_2 | style_strength | 角色接 image_1，mode 选 Mix，mix_roles 填 char,style，style_share 保留 -1 |

- **IMAGE** 始终为原始画风参考图，按 EXIF 方向解码为 RGB。库中已保存的融合画风使用其融合成图作为参考。
- **STRENGTH** 是线性强度，默认 1。连接强度输出后才会控制下游节点。有推荐强度时可单击采用，不会自动修改其他参数。Anima 的 SnapRef (Advanced) 的 strength 是对数刻度，不能直接套用。
- **STYLE_NAME** 输出画风名称。工作流不嵌入图片，在其他机器或更换画风库后可能需要重新选择。

## 图库目录与迁移

两库共用一个配置。即便只用 MOSS，也要填 `moss` 的上一级目录。如果选片台启动时指定了 `--data`，请使用实际指定的目录。配置示例

```json
{"data_dir": "D:/StyleDiscovery/data"}
```

| 画风库 | 数据库相对于 data_dir 的位置 | 图片目录 |
|---|---|---|
| Anima | `library.sqlite3` | `media/` |
| MOSS | `moss/library.sqlite3` | `moss/media/` |

查找顺序为 ComfyUI 进程的环境变量 `STYLE_DISCOVERY_DATA`、插件目录中的 `config.json`、插件同级的 `StyleDiscovery/data`。相对路径从插件目录起算。配置值有误时请修正路径，节点不会扫描磁盘。只修改配置文件后，重新打开画风库或点「刷新」即可。修改环境变量后需重启 ComfyUI。

插件只在本机提供图库查询与预览，请勿将含个人图库的 ComfyUI 实例公开到网络。分享插件时只发原始分享包，保留自己的配置文件和图库。

若提示「画风已移除或库已变更」，请在图库重新选择。若找不到节点，请检查启动日志中的插件导入状态，并确认浏览器未禁用该扩展。

## 测试与来源

在插件目录执行 `python -B -m unittest discover -s tests -v` 可运行独立的数据库测试。测试使用临时库。

画风自动命名逻辑改编自 Style Discovery 的 library.py。相关许可和来源见 LICENSE、NOTICE。插件不附带模型或画风图片。
