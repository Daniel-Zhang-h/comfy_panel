# ComfyUI 配置台（comfy_panel）

一个面向 ComfyUI 的**轻量 Web 配置台**：把「选模型组 → 填参数 → 生成/运行工作流 → 管理模型下载 → 我的工作流 → 工作流画布」收拢到一个页面里。
纯 Python 标准库 + 单个 `index.html`，**零第三方依赖、无需构建、无需 npm**，改完刷新页面即生效。

> 配套文档：
> - [docs/开发文档.md](docs/开发文档.md) —— 架构、数据模型、接口清单、关键流程、扩展指南、排障
> - [docs/开发规范.md](docs/开发规范.md) —— 编码约定、兼容性规则、测试/发布流程、改动清单

---

## 1. 能做什么

| 页面 / 标签 | 作用 |
| --- | --- |
| **配置与运行**（`view=work`） | 左侧按「功能类型」分类（文生图 / 图生图 / 优化·放大 / 图生视频 / 首尾帧 / 文生视频 / 视频生成视频 / 控图扩展）列出**模型组**；选中模型组 → 选**配方** → 填表单 → 生成工作流 JSON / 直接运行 / 跳转 ComfyUI。支持模型禁用（置灰）、移除（从本次工作流去掉，可再追加）、覆盖主干/VAE/编码器、追加 LoRA、保存当前配置、新增模型组、全新配置（从主模型自适应筛选）。缺失模型显示「⬇ 下载」并跳转下载页自动解析。缺失自定义节点显示「缺组件」并拦截运行。 |
| **我的工作流**（`view=my`） | 读取 ComfyUI `user/default/workflows` 目录（本机 + 所连远端）的全部 JSON 工作流；卡片显示格式/节点/模型/缺模型/缺组件/主提示词；可查看转换后的 API JSON、直接运行、导入上传（粘贴 JSON 或选文件，可选同步到远端）、删除、`⤓ 载入到配置台`（变成模型组 + 可编辑表单）。 |
| **工作流画布**（`view=canvas`） | 以「工作流」为节点的高级编排：新建/改名/删除画布，添加工作流节点，拖动、连线（图片→图片 / 视频→视频，类型不匹配会拒绝）、删节点/连线。每个节点的「✎ 参数」弹窗和「配置与运行」同套配置：提示词库/正负面提示词/翻译、尺寸预设、种子随机、图片选择（点「选择图片」从左侧滑出图库抽屉：缩略图网格、搜索、input/output/本机 output 分组、悬停预览、上传；也可接上游输出）、模型配置（移除旁路 LoRA、追加 LoRA、覆盖主干/VAE/编码器/CLIP Vision、缺模型直接下载）；不接上游时直接用选的图运行。运行后输出（图片/视频首帧）直接显示在画布节点上，可点开放大/播放、下载，刷新后仍保留；按拓扑顺序一键运行或单跑，上游输出自动作为下游输入（`xxx [output]`）。画布页有「运行日志与进度」面板：总进度、已用/总用时、当前节点、**每个节点的开始/结束时间、耗时、输出、报错**，以及带时间戳的滚动日志（可复制/清空）；右下角有**全页面进度浮窗**，切到任意标签页都能看到运行中/已完成/出错与总用时；**刷新页面会自动接续之前提交的 ComfyUI 任务并保留日志**。 |
| **资产展示**（`view=asset`） | 效果样例库、提示词库、模型清单、模型组合图谱、生成记录（默认只展示最近 20 条，可切换最近 50 / 100 条；按模型筛选、搜索、多选下载、灯箱预览播放视频、标题编辑）。删除 / 删除所选 / 清空所有都会**同时真正删除服务器上对应的输出文件（图片/视频）**：面板与 ComfyUI 同机时直接删除本机 output 目录文件（清空所有会清空整个 output 目录）；连接远程 ComfyUI 时通过 SSH 删除远端 output 文件（`settings.ssh` 需配置主机/账号/密码或密钥）。 |
| **模型下载**（`view=dl`） | 粘贴链接解析（HuggingFace / hf-mirror / ModelScope / Civitai / GitHub / 直链等）→ 选目录 → 队列下载（断点续传 `.part`、暂停/取消/重试/删除、完成后自动刷新模型）；推荐模型列表；已安装模型管理（改名/重置名字/删除/定位/复制链接）；模型名映射（英文下载名 ↔ 界面中文名）；缺失模型按名反查链接。下载一律落到**运行配置台这台机器的** ComfyUI `models` 目录。 |

### 架构一句话

```
浏览器（index.html，单文件 SPA）
        │  fetch JSON  /api/*
        ▼
配置台 server.py（stdlib ThreadingHTTPServer，默认 :8189）
        │  /prompt /history /view /object_info /userdata ...  （HTTP，目标 = 当前所连 ComfyUI）
        ▼
ComfyUI（默认 127.0.0.1:8188，或设置里切换到的远程如 http://100.99.220.50:8188）
```

**「本机」的定义**：运行配置台 `server.py` 的这台机器。模型扫描、图片目录、下载落盘、改名/重置都以这台机器上「界面配置的项目位置（`COMFYUI_ROOT` / `settings.project_root`）+ `models_root`」为准；所连 ComfyUI 在另一台机器时，`is_local_comfy()` 为 false，前端会额外提示「本机已装 · 所连 ComfyUI 未装」并提供上传（SSH 上传为可选功能，凭据在设置里）。

---

## 2. 运行环境与启动

- Python **3.8+**（只用标准库：`http.server`、`urllib`、`json`、`threading`、`socket` 等）。`paramiko` 仅 SSH 上传/远程操作可选使用，未安装不影响主体功能。
- 一个可访问的 ComfyUI 实例（默认 `http://127.0.0.1:8188`；可在页面右上角连接状态处切换/添加地址，保存于 `settings.json`）。
- 面板默认监听 `127.0.0.1:8189`。

| 环境变量 | 说明 | 默认值 |
| --- | --- | --- |
| `COMFYUI_ROOT` | ComfyUI 安装目录（决定 `models/`、`input/`、`output/`、`user/default/workflows/`） | Windows: `C:\soft\ComfyUI-aki-v3\ComfyUI`；Linux/macOS: `~/ComfyUI` |
| `COMFY_PANEL_WORKSPACE` | 工作区（`downloads/remote` 等） | Windows: 本仓库上级目录；其他: `COMFYUI_ROOT` |
| `COMFY_PANEL_HOST` | 面板监听地址（`0.0.0.0` 允许外部访问，**面板无登录，注意安全**） | `127.0.0.1` |
| `COMFY_PANEL_PORT` | 面板端口 | `8189` |

### Windows

```bat
cd comfy_panel
python server.py
:: 或双击 start.bat
```

打开 `http://127.0.0.1:8189/`。

常用深链：`?view=work|my|canvas|asset|dl`（例如 `http://127.0.0.1:8189/?view=my`）。

### Linux / 服务器

```bash
./start.sh            # 后台启动
./start.sh fg         # 前台（适合 systemd / Docker）
./start.sh stop|restart|status|log
```

systemd 示例见 `comfy-panel.service.example`（复制到 `/etc/systemd/system/comfy-panel.service` 后按实际路径修改）。

### 部署

- **服务器（git + systemd）**：`./deploy.sh`（见脚本头部注释），从 GitHub 拉取并重启；状态 JSON 默认保留服务器本地版本（`--clean` 才以远端为准）。
- **离线更新包**：仓库上级目录的 `comfy_panel_update.zip`（含 `server.py`、`index.html`、`wf_templates/*.json`），解压覆盖后重启服务即可。

---

## 3. 目录结构

```
comfy_panel/
├── server.py                 # 全部后端：HTTP 服务、工作流转换/生成、模型组、下载引擎、画布、我的工作流
├── index.html                # 全部前端：样式 + HTML + 原生 JS（单文件，无构建）
├── wf_templates/             # 随面板分发的工作流模板（界面格式 JSON，配方按 recipe.workflow 引用）
├── wf_cache/                 # 面板生成/缓存的工作流（运行时产生）
├── wf_api/                   # API 格式工作流副本（运行时产生，不要放进 ComfyUI workflows 目录）
├── docs/
│   ├── 开发文档.md
│   └── 开发规范.md
├── start.sh / start.bat      # 启动脚本
├── deploy.sh                 # 服务器 git 部署脚本
├── comfy-panel.service.example
├── settings.json             # 连接地址、项目/模型目录、SSH、history_cleared 等运行设置
├── sync_cache.json           # 所连 ComfyUI 的模型清单缓存（用于远程模式对比/提示）
├── history.json              # 生成记录 {items:[...]}
├── prompts.json              # 提示词库
├── custom_groups.json        # 自定义模型组 {items:[...]}
├── group_configs.json        # 内置模型组的保存快照
├── wf_recipes.json           # 「我的工作流」载入到配置台后生成的自定义配方（按需创建）
├── canvases.json             # 工作流画布 {items:[...]}（按需创建）
├── model_links.json          # 模型名 → 下载链接记录
├── model_name_map.json       # 模型名映射（界面中文名 ↔ 下载英文名）
├── model_renames.json        # 模型改名记录（新名 → 原名 等）
├── dl_state.json             # 下载任务状态（继续/历史任务）
├── object_info_cache.json(.meta)  # ComfyUI /object_info 缓存（动态 UI→API 转换用，TTL 5 分钟）
└── extension_node_map.json   # 节点类型 → 组件仓库映射缓存（来自 ComfyUI-Manager，TTL 7 天）
```

> 运行时状态 JSON 由面板自己读写，**不要手改**；`deploy.sh` 的 `STATE_FILES` 会保护它们不被上游覆盖。
> 仓库上级目录还有历史脚本/测试产物（`*.py`、`*.png`、下载目录等），不属于面板运行必需。

---

## 4. 五分钟上手（换模型/换人开发先看这里）

1. 读 [docs/开发文档.md](docs/开发文档.md) 的 **§2 领域模型** 和 **§5 关键流程**，理解 `Category → Group → Recipe → workflow JSON → API prompt` 这条主线。
2. 启动：`python server.py`，确认 `curl -s http://127.0.0.1:8189/api/bootstrap` 返回 JSON 且 `status.online` 为 true。
3. 找功能：
   - 改页面/交互 → `index.html`（`setView()` 切 5 个 view；每个功能一段独立 `function`）。
   - 改接口/生成逻辑 → `server.py` 的 `do_GET` / `do_POST`（约 6400 行起，路由都是 `if path == "/api/..."` 平铺）。
   - 加一个「工作流配方」→ 按开发文档 **§7.1** 四步走（GROUPS + RECIPES + `wf_templates/*.json` + 必要时 WIDGET_MAP/NODE_PORT_DEFS/下载链接）。
4. 改完必做：Python/JS 语法检查（命令见开发规范 §5.1）→ 重启本地 8189 → 用接口或页面验证。
5. 发布：更新 `comfy_panel_update.zip`；需要长期部署时提交 git 并用 `deploy.sh` 或覆盖 zip。

### 视频加速与补帧（8GB 显存适用）

`wf_templates/` 自带三份可直接从「我的工作流」载入或运行的界面格式工作流，所有节点均为 ComfyUI 原生节点（无需安装自定义组件）：

| 工作流 | 作用 | 缺模型时在管理端下载 |
| --- | --- | --- |
| `视频加速-5B-4步蒸馏.json` | Wan2.2-TI2V-5B-Q4 + FastWan rank128 LoRA + EasyCache，steps 4–8 / cfg 1，25 帧 | 「模型下载 → 视频加速与补帧」→ `Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors` → `loras` |
| `视频加速-首尾帧-14B-4步蒸馏.json` | Wan2.1-FLF2V-14B-Q3 + LightX2V rank64 LoRA + EasyCache，steps 4–8 / cfg 1 | 同上分组 → `lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` → `loras` |
| `视频后处理-帧插值补帧2倍.json` | RIFE 2× 补帧 + 4x-UltraSharp 2× 超分（提升流畅度与清晰度） | 同上分组 → `rife_v4.26.safetensors` → `frame_interpolation` |

在服务器上部署的面板点「⬇ 下载」时，下载任务由服务器进程直接拉取到服务器 ComfyUI 的 `models/` 目录，无需本地下载再上传；下载完成后重启 ComfyUI 让模型列表生效。

推荐列表内置了这些模型的真实直链（`DL_RECOMMEND_SPECS.url` / `DL_OFFLINE_FALLBACK_FILES`）：即使服务器访问 HuggingFace API 超时，下载页也会**秒开并显示下载地址**，体积由后台线程慢慢补齐；缺模型点「⬇ 下载」时 `/api/dl/find_model` 会按目录+文件名（含大小写/符号归一化）自动命中内置直链，未精确命中时列出同目录推荐直链一键选用。若部署后下载页仍显示「暂时取不到推荐列表」，通常是旧 `server.py` 进程仍占着 8189 端口，需先彻底结束旧进程再重启面板。

下载器 `dl_open()` 默认**绕过环境变量 HTTP_PROXY/HTTPS_PROXY 直连**，避免失效代理导致 `<urlopen error Tunnel connection failed: 502 Bad Gateway>`；直连失败才回退走代理，证书异常自动不校验重试；`dl_open_for_download()` 在 `hf-mirror.com` 与 `huggingface.co` 之间自动切换镜像并把实际可用的 URL 回写到任务记录。

### 文生视频 / 视频生成视频 / 控图扩展（直链下载）

| 分组 | 模型（点「⬇ 下载」自动命中直链） | 来源 / 体积 |
| --- | --- | --- |
| 文生视频 · Wan2.2-5B（免首帧图） | 主模型 `unet/图生视频主模型-Wan2.2-5B-Q4.gguf`（已装，与图生视频共用）；可选 `Wan2.2-T2V-A14B-HighNoise/LowNoise-Q3_K_M.gguf` | `QuantStack/Wan2.2-TI2V-5B-GGUF`（Q4_K_M ≈3.4GB）；`QuantStack/Wan2.2-T2V-A14B-GGUF`（HighNoise + LowNoise 成对，各 ≈7.2GB） |
| 视频生成视频 · Wan2.2-VACE（待补模型） | `Wan2.2-VACE-Fun-A14B-high-noise/low-noise-Q3_K_M.gguf` + `VAE-Wan2.1视频.safetensors` | `QuantStack/Wan2.2-VACE-Fun-A14B-GGUF`（双专家成对，各 ≈8.6GB） |
| 控图扩展 · ControlNet SD1.5（姿态 + 深度） | `control_v11p_sd15_openpose_fp16.safetensors`、`control_v11f1p_sd15_depth_fp16.safetensors`；下载页同组另含 canny / lineart | `comfyanonymous/ControlNet-v1-1_fp16_safetensors`（各 ≈722MB，SD1.5 底模用） |

- **文生视频**：Wan2.2 的 5B 模型（TI2V-5B）本身是「文生视频 + 图生视频」二合一，`Wan22ImageToVideoLatent` 不接 `start_image` 就是纯文生视频，所以不需要再下单独的 5B T2V 模型（原来的 `wan2.2_t2v_5B_Q4_K_M.gguf` 是不存在的文件名，已移除）。配方「Wan2.2-5B 文生视频 · 文字直接出片」对应 `wf_templates/文生视频-Wan2.2-5B-GGUF低显存.json`。T2V-A14B 是进阶可选：专用 14B 双专家，体量大、4GB 显存很慢，需 HighNoise + LowNoise 成对 + Wan2.1 VAE。
- **控图扩展**：ControlNet v1.1 SD1.5 fp16 是 ComfyUI 官方整理版（比原版 .pth 小一半）；原版 `lllyasviel/ControlNet-v1-1` 的 .pth 直链也登记在 `DL_KNOWN_LINKS`（`control_v11p_sd15_openpose.pth` / `control_v11f1p_sd15_depth.pth`）。本机 ComfyUI 已装 `ControlNetLoader` / `ControlNetApplyAdvanced` / `OpenposePreprocessor` / `DepthAnythingV2Preprocessor`，下载后即可搭 ControlNet 工作流。
- **视频生成视频**：`Wan2.2-VACE-Fun-A14B` 同样是 14B MoE 双专家（HighNoise + LowNoise 成对，Q3_K_M 各 ≈8.6GB，合计 ≈17.3GB），配 UMT5 编码器 + Wan2.1 VAE；4GB 显存很慢、8GB 显存可跑但偏慢。

### 常见问题速查

| 现象 | 原因 / 处理 |
| --- | --- |
| 页面显示 ComfyUI 未连接 | 右上角切到可用地址；确认目标 ComfyUI 在跑、`/system_stats` 可访问。 |
| 提示「还缺 N 个模型」 | 模型组里标红的模型点「⬇ 下载」→ 下载页已自动填目标名；没有链接则粘贴链接或先配置模型名映射。下载落盘到**面板所在机器**的项目 `models` 目录，完成后刷新。 |
| 提示「缺少组件」 | 工作流用了所连 ComfyUI 未安装的自定义节点，按提示的「⬇ 下载组件 / ZIP」安装到 `custom_nodes` 并重启 ComfyUI，或先在 ComfyUI-Manager 里安装。 |
| 新放的模型远端不识别 | 远端 ComfyUI 需要重启或走面板「刷新模型」；`/api/models` 清单由 ComfyUI 启动时扫描。 |
| 下载报 `502 Bad Gateway` 或 `HTTP 404` | 先查地址是否漏了 HuggingFace 仓库子目录：FastWan 在 `FastWan/`、LightX2V 在 `Lightx2v/`、RIFE 在 `frame_interpolation/`，正确直链见 `DL_RECOMMEND_SPECS`；502 还可能来自失效的 `HTTP_PROXY`，`dl_open()` 已改为直连优先。 |
| 改了代码没生效 | 本地要重启 `python server.py`；远端 8189 需覆盖最新 `server.py`+`index.html` 并重启服务。 |
| 跳转 ComfyUI 工作流点不开 / `setGraph` 报错 | `wf_api/*.api.json` 不能混进 ComfyUI 的 `user/default/workflows`（前端只能读界面格式）；`popover-helper.js` 钩子被 Manager 覆盖时，重启面板会自动补回。 |
| 图片选择里看不到 output 目录 | 本机 output 目录会完整扫描；远程 ComfyUI 的 output 无法整目录列举，只能列生成记录里出现过的 + 下拉底部「✎ 手动填 output 文件名…」。 |

更细的排障见 [docs/开发文档.md](docs/开发文档.md) §9。
