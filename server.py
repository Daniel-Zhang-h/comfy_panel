# -*- coding: utf-8 -*-
"""
ComfyUI 配置台 · 本地服务
只读本机模型目录 + 工作流模板，生成 API 工作流并提交到 127.0.0.1:8188 执行。
启动：python server.py  （默认端口 8189）
"""
import os, sys, json, copy, base64, urllib.request, urllib.error, urllib.parse, uuid, time, mimetypes, shutil, random, hashlib, re
import socket, struct, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

# 全局统一的视频 / 图片扩展名（避免各处各写一份）
VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".m4v", ".avi")

# 跨平台默认目录：Windows 沿用本机 ComfyUI 路径；Linux/macOS 默认 ~/ComfyUI
# 可用环境变量覆盖：COMFYUI_ROOT（ComfyUI 安装目录）、COMFY_PANEL_WORKSPACE（样例工作区）
_DEF_ROOT = r"C:\soft\ComfyUI-aki-v3\ComfyUI" if os.name == "nt" else os.path.join(os.path.expanduser("~"), "ComfyUI")
ROOT      = os.environ.get("COMFYUI_ROOT") or _DEF_ROOT
_DEF_WS   = r"C:\Users\daniel\WorkBuddy\2026-11-16-16-24-31" if os.name == "nt" else ROOT
WORKSPACE = os.environ.get("COMFY_PANEL_WORKSPACE") or _DEF_WS
MODELS    = os.path.join(ROOT, "models")
WF_DIR    = os.path.join(ROOT, "user", "default", "workflows")
INPUT_DIR = os.path.join(ROOT, "input")
OUTPUT_DIR= os.path.join(ROOT, "output")
COMFY     = "http://127.0.0.1:8188"
COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188
HERE      = os.path.dirname(os.path.abspath(__file__))
MEDIA_CACHE_DIR = os.path.join(HERE, "media_cache")   # 远端输出（/api/view）本机磁盘缓存，避免重复从远端拉取浪费流量
HOST      = os.environ.get("COMFY_PANEL_HOST") or "127.0.0.1"
try:
    PORT  = int(os.environ.get("COMFY_PANEL_PORT") or 8189)
except Exception:
    PORT  = 8189
PROMPT_FILE = os.path.join(HERE, "prompts.json")
HISTORY_FILE = os.path.join(HERE, "history.json")
CUSTOM_GROUPS_FILE = os.path.join(HERE, "custom_groups.json")
GROUP_ALIAS_FILE = os.path.join(HERE, "group_names.json")
CLIENT_ID = str(uuid.uuid4())

MODEL_DIRS = ["checkpoints", "loras", "unet", "diffusion_models", "text_encoders",
              "vae", "clip_vision", "controlnet", "ipadapter", "ultralytics", "style_models",
              "upscale_models", "frame_interpolation"]

# ---------------------------------------------------------------------------
# 节点 widget 顺序（与 ComfyUI 前端 widgets_values 一一对应）
# None 表示前端额外的 seed control_after_generate 控件，API 不需要
# ---------------------------------------------------------------------------
WIDGET_MAP = {
    "CheckpointLoaderSimple":   ["ckpt_name"],
    "UNETLoader":               ["unet_name", "weight_dtype"],
    "UnetLoaderGGUF":           ["unet_name"],
    "UnetLoaderGGUFAdvanced":   ["unet_name", "dequant_dtype", "patch_dtype", "patch_on_device"],
    "CLIPLoader":               ["clip_name", "type", "device"],
    "CLIPLoaderGGUF":           ["clip_name", "type"],
    "VAELoader":                ["vae_name"],
    "CLIPVisionLoader":         ["clip_name"],
    "LoraLoader":               ["lora_name", "strength_model", "strength_clip"],
    "LoraLoaderModelOnly":      ["lora_name", "strength_model"],
    "CLIPTextEncode":           ["text"],
    "ConditioningZeroOut":      [],
    "CLIPSetLastLayer":         ["stop_at_clip_layer"],
    "ModelSamplingAuraFlow":    ["shift"],
    "ModelSamplingSD3":         ["shift"],
    "KSampler":                 ["seed", None, "steps", "cfg", "sampler_name", "scheduler", "denoise"],
    "EmptyLatentImage":         ["width", "height", "batch_size"],
    "EmptySD3LatentImage":      ["width", "height", "batch_size"],
    "ImageScale":               ["upscale_method", "width", "height", "crop"],
    "VAEEncode":                [],
    "VAEDecode":                [],
    "LoadImage":                ["image"],
    "SaveImage":                ["filename_prefix"],
    "Wan22ImageToVideoLatent":  ["width", "height", "length", "batch_size"],
    "WanFirstLastFrameToVideo": ["width", "height", "length", "batch_size"],
    "CreateVideo":              ["fps"],
    "SaveVideo":                ["filename_prefix", "format", "codec"],
    "ImageFromBatch":           ["batch_index", "length"],
    "IPAdapterUnifiedLoader":   ["preset"],
    "IPAdapterAdvanced":        ["weight", "weight_type", "combine_embeds", "start_at", "end_at", "embeds_scaling"],
    "UltralyticsDetectorProvider": ["model_name"],
    "BboxDetectorSEGS":         ["threshold", "dilation", "crop_factor", "drop_size", "labels"],
    "DetailerForEach":          ["guide_size", "guide_size_for", "max_size", "seed", None,
                                 "steps", "cfg", "sampler_name", "scheduler", "denoise",
                                 "feather", "noise_mask", "force_inpaint", "wildcard", "cycle",
                                 "inpaint_model", "noise_mask_feather", "tiled_encode", "tiled_decode"],
    "ComfySwitchNode":          ["switch"],
    "CLIPVisionEncode":         ["crop"],
    # 人脸参考 / 视频换脸（ReActor）节点
    "LoadVideo":                ["file"],
    "GetVideoComponents":       [],
    "ImageBatch":               [],
    "ReActorFaceSwap":          ["enabled", "swap_model", "facedetection", "face_restore_model",
                                 "face_restore_visibility", "codeformer_weight", "detect_gender_input",
                                 "detect_gender_source", "input_faces_index", "source_faces_index",
                                 "console_log_level"],
    # 放大 / 超分
    "UpscaleModelLoader":       ["model_name"],
    "ImageUpscaleWithModel":    [],
    "ImageScaleBy":             ["upscale_method", "scale_by"],
    # 手 / 眼睛 / 身体优化（Impact Pack FaceDetailer；seed 无 control_after_generate，widgets_values 不含控制值）
    "FaceDetailer":             ["guide_size", "guide_size_for", "max_size", "seed", "steps", "cfg",
                                 "sampler_name", "scheduler", "denoise", "feather", "noise_mask", "force_inpaint",
                                 "bbox_threshold", "bbox_dilation", "bbox_crop_factor", "sam_detection_hint",
                                 "sam_dilation", "sam_threshold", "sam_bbox_expansion", "sam_mask_hint_threshold",
                                 "sam_mask_hint_use_negative", "drop_size", "wildcard", "cycle",
                                 "inpaint_model", "noise_mask_feather", "tiled_encode", "tiled_decode"],
}

SKIP_TYPES = {"MarkdownNote", "Note"}

# ---------------------------------------------------------------------------
# 模型组定义：一组 = 一套一起用的配套模型
# ---------------------------------------------------------------------------
GROUPS = [
    {
        "id": "grp_zimage", "category": "t2i", "name": "Z-Image 古风写实三件套",
        "tag": "推荐 · 9:16 竖图", "accent": "amber",
        "desc": "6B DiT + Qwen3-4B 编码器 + FLUX VAE。8 步出图约 30 秒，文生图与真人↔动漫图生图共用同一套模型。",
        "models": [
            ("diffusion_models", "文生图底模-ZImageTurbo-int8-古风写实.safetensors", "主干 DiT", "ComfyUI Manager 搜 Z-Image-Turbo int8 / HF Comfy-Org"),
            ("text_encoders",    "文本编码器-Qwen3-4B-ZImage专用.safetensors", "文本编码器", "ComfyUI Manager 搜 Qwen3-4B fp8 / CLIP 类型选 lumina2"),
            ("vae",              "VAE-ZImage-FLUX兼容.safetensors", "VAE 解码", "即 FLUX ae.safetensors"),
        ],
        "optional": [],
        "recipes": ["zimage_gufeng", "i2i_real2anime", "i2i_anime2real", "i2i_switch"],
        "categories": ["t2i", "i2i"],
    },
    {
        "id": "grp_majic", "category": "t2i", "name": "麦橘写实 v2 单文件组",
        "tag": "写实人像 · 含手脸修复", "accent": "coral",
        "desc": "SD1.5 单文件全家桶，自带三级手脸检测修复链（ Ultralytics bbox + IPAdapter）。显存友好但速度比 Z-Image 慢。",
        "models": [
            ("checkpoints", "麦橘写实v2-威力加强典藏版-SD1.5.safetensors", "底模", "liblib /  civitai 搜 麦橘写实 v2"),
            ("clip_vision", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors", "IPAdapter 视觉", "ComfyUI Manager 搜 CLIP-ViT-H-14"),
            ("ultralytics", "bbox/face_yolov8m.pt", "人脸检测", "ComfyUI-Impact-Pack 依赖，Manager 搜 face_yolov8m"),
            ("ultralytics", "bbox/yolov8m.pt", "身体检测", "ComfyUI-Impact-Pack 依赖，Manager 搜 yolov8m"),
        ],
        "optional": [],
        "recipes": ["majicmix_real"],
        "categories": ["t2i"],
    },
    {
        "id": "grp_illu", "category": "t2i", "name": "Illustrious 动漫 + 细节控 LoRA",
        "tag": "二次元分镜 · 16:9", "accent": "blue",
        "desc": "SDXL 二次元底模 + 细节控 LoRA，适合 16:9 短剧分镜。tag 生态成熟。",
        "models": [
            ("checkpoints", "动漫通用底模-IllustriousXL_v2-SDXL.safetensors", "底模", "ComfyUI Manager 搜 Illustrious XL v2"),
            ("loras",       "细节控-Detail-Monster-LoRA-Illustrious_V1.safetensors", "细节 LoRA", "liblib / civitai 搜 Detail Monster Illustrious"),
        ],
        "optional": [],
        "recipes": ["illu_detail"],
        "categories": ["t2i"],
    },
    {
        "id": "grp_guofeng", "category": "t2i", "name": "国风3 水墨 + 参考图组",
        "tag": "国风水墨 · IPAdapter", "accent": "teal",
        "desc": "SD1.5 国风水墨底模，挂角色三视图 / 场景四宫格做风格与人物一致性控制。",
        "models": [
            ("checkpoints", "国风3_v34-国风水墨-SD1.5.safetensors", "底模", "liblib 搜 国风3 v34"),
            ("checkpoints", "SD1.5通用底模-fp16.safetensors", "IPAdapter 占位底模", "ComfyUI 自带 / HF stable-diffusion-v1-5"),
            ("clip_vision", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors", "IPAdapter 视觉", "ComfyUI Manager 搜 CLIP-ViT-H-14"),
        ],
        "optional": [],
        "recipes": ["guofeng3_ref"],
        "categories": ["t2i"],
    },
    {
        "id": "grp_yoake", "category": "t2i", "name": "夜明 Yoake + 细节控 LoRA",
        "tag": "二次元画质向", "accent": "purple",
        "desc": "夜明 v4 Illustrious 底模，叠加细节控 LoRA，画风更锐利。",
        "models": [
            ("checkpoints", "夜明Yoake-Illustrious_V4.safetensors", "底模", "liblib 搜 夜明 Yoake v4"),
            ("loras",       "细节控-Detail-Monster-LoRA-Illustrious_V1.safetensors", "细节 LoRA", "同上"),
        ],
        "optional": [],
        "recipes": ["yoake_anime"],
        "categories": ["t2i"],
    },
    {
        "id": "grp_sd15", "category": "t2i", "name": "SD1.5 通用底模组",
        "tag": "入门 · 最快", "accent": "gray",
        "desc": "最基础的 SD1.5，适合快速试提示词、调试节点。",
        "models": [
            ("checkpoints", "SD1.5通用底模-fp16.safetensors", "底模", "ComfyUI 自带"),
        ],
        "optional": [],
        "recipes": ["sd15_quick"],
        "categories": ["t2i"],
    },
    {
        "id": "grp_flf2v", "category": "flf2v", "name": "Wan2.1-FLF2V 首尾帧四件套",
        "tag": "真首尾帧 · 4GB 偏慢", "accent": "blue",
        "desc": "给首帧 + 尾帧，中间运动由模型补全。14B 在 4GB 上靠内存交换，33 帧约 25 分钟。含 CLIP Vision 双帧编码。",
        "models": [
            ("diffusion_models", "首尾帧模型-Wan2.1-14B-Q3.gguf", "首尾帧主干", "ComfyUI Manager 搜 Wan2.1 FLF2V 14B GGUF Q3"),
            ("text_encoders",    "文本编码器-UMT5-XXL-Q4.gguf", "文本编码器", "HF umt5-xxl GGUF Q4_K_M，CLIP 类型选 wan"),
            ("vae",              "VAE-Wan2.1视频.safetensors", "视频 VAE", "ComfyUI Manager 搜 wan_2.1_vae"),
            ("clip_vision",      "clip_vision_h.safetensors", "CLIP Vision", "ComfyUI Manager 搜 clip_vision_h"),
        ],
        "optional": [],
        "recipes": ["flf2v_anime_motion", "flf2v_morph", "flf2v_real_motion", "flf2v_blank"],
        "categories": ["flf2v"],
    },
    {
        "id": "grp_wan22", "category": "i2v", "name": "Wan2.2-5B 图生视频组",
        "tag": "低显存主力 · GGUF Q4", "accent": "teal",
        "desc": "单张图 + 动作提示词生成视频，5B 量化版是 4GB 显存下最实用的视频方案。动漫版额外挂 Wan2.2 官方动漫 LoRA 防真人化。",
        "models": [
            ("unet",          "图生视频主模型-Wan2.2-5B-Q4.gguf", "图生视频主干", "ComfyUI Manager 搜 Wan2.2 TI2V 5B GGUF Q4_K_M"),
            ("text_encoders", "文本编码器-UMT5-XXL-Q4.gguf", "文本编码器", "同上"),
            ("vae",           "VAE-Wan2.2视频.safetensors", "视频 VAE", "ComfyUI Manager 搜 wan2.2_vae"),
        ],
        "optional": [
            ("loras", "Wan2.2官方动漫LoRA_v01-视频动漫化.safetensors", "动漫风格 LoRA", "ComfyUI Manager 搜 wan_2.2_B_anime_v01"),
        ],
        "recipes": ["i2v_wan22_anime", "i2v_wan22_real", "i2v_wan22_continue"],
        "categories": ["i2v"],
    },
    {
        "id": "grp_missing_t2v", "category": "t2v", "name": "文生视频 · Wan2.2-5B（免首帧图）",
        "tag": "与图生视频共用 5B 主干", "accent": "coral",
        "desc": "纯文字生成视频：不接首帧图，Wan22ImageToVideoLatent 不连 start_image 即可。Wan2.2 的 5B 模型（TI2V-5B）本身就是「文生视频 + 图生视频」二合一，与「图生视频」组共用同一个主干 图生视频主模型-Wan2.2-5B-Q4.gguf（两台机器都已装），不需要再下单独的 T2V 模型；换机器没装时点「⬇ 下载」直下 QuantStack/Wan2.2-TI2V-5B-GGUF 的 Q4_K_M（约 3.4GB）。进阶可选：Wan2.2-T2V-A14B 是专用文生视频 14B 双专家（HighNoise + LowNoise 两份 GGUF，Q3_K_M 各约 7.2GB，4GB 显存很慢），要下就点下面两条可选的「⬇ 下载」。",
        "models": [
            ("unet",             "图生视频主模型-Wan2.2-5B-Q4.gguf", "文生视频主干（Wan2.2-TI2V-5B，文字直接出视频）", "已装，与图生视频共用；未装时点「⬇ 下载」直下 QuantStack/Wan2.2-TI2V-5B-GGUF · Wan2.2-TI2V-5B-Q4_K_M.gguf（约 3.4GB）"),
            ("text_encoders",    "文本编码器-UMT5-XXL-Q4.gguf", "文本编码器", "已装，可共用"),
            ("vae",              "VAE-Wan2.2视频.safetensors", "视频 VAE", "已装，可共用"),
        ],
        "optional": [
            ("unet", "Wan2.2-T2V-A14B-HighNoise-Q3_K_M.gguf", "可选 · T2V-A14B 高噪声专家（专用 T2V，进阶）", "点「⬇ 下载」直下 QuantStack/Wan2.2-T2V-A14B-GGUF（约 7.2GB）；不装也能用上面的 5B 文生视频配方"),
            ("unet", "Wan2.2-T2V-A14B-LowNoise-Q3_K_M.gguf", "可选 · T2V-A14B 低噪声专家（须与 HighNoise 成对）", "点「⬇ 下载」直下（约 7.2GB）；需与 HighNoise 一起装，配 Wan2.1 VAE"),
        ],
        "recipes": ["t2v_wan22_real"], "categories": ["t2v"],
    },
    {
        "id": "grp_missing_v2v", "category": "v2v", "name": "视频生成视频 · Wan2.2-VACE（待补模型）",
        "tag": "缺 VACE 模型", "accent": "purple",
        "desc": "输入一段视频，改动作 / 换风格 / 局部重绘。Wan2.2-VACE-Fun-A14B 是 14B MoE 双专家（HighNoise 管结构 + LowNoise 管细节），两个 GGUF 必须成对使用，再配 UMT5 编码器 + Wan2.1 VAE；Q3_K_M 单份约 8.6GB、两份合计约 17.3GB，4GB 显存很慢，8GB 显存可跑但偏慢。点「⬇ 下载」直下 QuantStack/Wan2.2-VACE-Fun-A14B-GGUF。",
        "models": [
            ("unet", "Wan2.2-VACE-Fun-A14B-high-noise-Q3_K_M.gguf", "VACE 主干 · 高噪声专家", "点「⬇ 下载」直下 QuantStack/Wan2.2-VACE-Fun-A14B-GGUF（约 8.6GB）"),
            ("unet", "Wan2.2-VACE-Fun-A14B-low-noise-Q3_K_M.gguf", "VACE 主干 · 低噪声专家", "点「⬇ 下载」直下（约 8.6GB）；需与高噪声专家成对使用"),
            ("text_encoders",    "文本编码器-UMT5-XXL-Q4.gguf", "文本编码器", "已装，可共用"),
            ("vae",              "VAE-Wan2.1视频.safetensors", "视频 VAE（VACE A14B 用 Wan2.1 VAE）", "已装，可共用"),
        ],
        "optional": [], "recipes": [], "categories": ["v2v"],
    },
    {
        "id": "grp_missing_ctrl", "category": "extra", "name": "控图扩展 · ControlNet SD1.5（姿态 + 深度）",
        "tag": "ControlNet fp16 · 各约 722MB", "accent": "amber",
        "desc": "姿态、深度、线稿控制。这里用 ComfyUI 官方整理版 ControlNet v1.1 SD1.5 fp16（每个约 722MB，比原版 .pth 小一半、4GB 显存更友好），配合 SD1.5 底模（麦橘写实 v2 / 国风3 / SD1.5 通用底模）使用；点「⬇ 下载」直接下载到 models/controlnet，下完刷新即可在本机 ComfyUI 的 ControlNetLoader 里选到（ControlNetLoader / ControlNetApplyAdvanced / OpenposePreprocessor / DepthAnythingV2Preprocessor 组件本机都已装）。线稿 / 边缘可在「模型下载 → 控图扩展」分组里另选 lineart / canny。",
        "models": [
            ("controlnet", "control_v11p_sd15_openpose_fp16.safetensors", "姿态控制（OpenPose）", "点「⬇ 下载」直下 comfyanonymous/ControlNet-v1-1_fp16_safetensors（约 722MB）"),
            ("controlnet", "control_v11f1p_sd15_depth_fp16.safetensors", "深度控制（Depth）", "点「⬇ 下载」直下（约 722MB）"),
        ],
        "optional": [], "recipes": [], "categories": ["extra"],
    },
    {
        "id": "grp_upscale", "category": "upscale", "name": "图片放大 2 倍 · AI 超分工作流",
        "tag": "1024×720 → 2048×1440", "accent": "green",
        "desc": "AI 超分放大：LoadImage → UpscaleModelLoader(4x-UltraSharp 4 倍超分) → ImageScaleBy 0.5（缩回 2 倍）→ SaveImage。1024×720 的图输出 2048×1440，画面更清晰、构图不变。需要放大模型 upscale_models/4x-UltraSharp.pth，缺失时点「⬇ 下载」直接下载（约 67MB，自动走 HF 镜像）。",
        "models": [
            ("upscale_models", "4x-UltraSharp.pth", "AI 超分放大模型（4×，输出缩回 2×）", "点「⬇ 下载」自动下载（HF Kim2091/UltraSharp，约 67MB）；或去 OpenModelDB 搜 4x-UltraSharp"),
        ],
        "optional": [], "recipes": ["upscale_2x"], "categories": ["upscale"],
    },
    {
        "id": "grp_fix_detail", "category": "upscale", "name": "手 / 眼睛 / 身体 优化工作流",
        "tag": "Impact Pack FaceDetailer 局部重绘", "accent": "purple",
        "desc": "图生图局部精修三件套（基于 ComfyUI-Impact-Pack 的 FaceDetailer）：自动检测手 / 脸 / 身体区域，裁出小块按提示词重绘后贴回原图，其余画面不动。默认用 SD1.5 写实底模 麦橘写实v2 重绘（动漫图可在模型组里把主干覆盖成 夜明Yoake 等 SDXL 动漫底模）；三个检测模型 hand_yolov8s / face_yolov8m / yolov8m 需已安装（缺失会提示下载）。",
        "models": [
            ("checkpoints", "麦橘写实v2-威力加强典藏版-SD1.5.safetensors", "细节重绘底模（SD1.5 写实；动漫图可覆盖主干）", ""),
            ("ultralytics", "bbox/hand_yolov8s.pt", "手部检测（手部优化用）", "点「⬇ 下载」自动下载；或 HF Bingsu/adetailer"),
            ("ultralytics", "bbox/face_yolov8m.pt", "人脸 / 眼睛检测（眼睛优化用）", "点「⬇ 下载」自动下载；或 HF Bingsu/adetailer"),
            ("ultralytics", "bbox/yolov8m.pt", "身体检测（身体优化用）", "点「⬇ 下载」自动下载；或 HF Ultralytics/YOLOv8"),
        ],
        "optional": [], "recipes": ["fix_hands", "fix_eyes", "fix_body"], "categories": ["upscale"],
    },
    {
        "id": "grp_img_tools", "category": "upscale", "name": "图片工具 · 调整尺寸（简单功能工作流）",
        "tag": "无需模型 · 直接可用", "accent": "blue",
        "desc": "最轻量的图片尺寸调整工作流：LoadImage → ImageScale(按宽高 lanczos 缩放) → SaveImage，不需要任何模型，也可以在工作流画布里接在文生图 / 放大 / 修复后面使用。",
        "models": [],
        "optional": [], "recipes": ["resize_image"], "categories": ["upscale"],
    },
]

# ---------------------------------------------------------------------------
# 配方定义：一组配套模型下的具体可执行模板（基于已验证的真实工作流）
# fields: 表单键 -> [节点key, widget名]
# ---------------------------------------------------------------------------
RECIPES = [
    {
        "id": "zimage_gufeng", "group": "grp_zimage", "category": "t2i",
        "name": "古风写实 · 9:16 竖图", "workflow": "文生图-ZImage创想-古风写实.json",
        "speed": "约 30 秒", "note": "8 步 / CFG 1 / res_multistep，默认 720×1280。适合短剧古风人物立绘。",
        "defaults": {"seed": 0, "steps": 8, "cfg": 1, "width": 720, "height": 1280,
                     "prompt": "古风仙侠写实风格，一位清冷绝美的东方女子，身着飘逸的白色薄纱长裙，站在云雾缭绕的仙山之巅，长发随风轻扬，眉眼精致，五官立体，皮肤质感细腻通透，逆光勾勒出发丝与轮廓，晨雾弥漫，电影级光影，专业人像摄影，85mm 镜头，浅景深，超高细节",
                     "negative": ""},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "seed": ["KSampler#0", "seed"],
                   "steps": ["KSampler#0", "steps"], "cfg": ["KSampler#0", "cfg"],
                   "width": ["EmptySD3LatentImage#0", "width"], "height": ["EmptySD3LatentImage#0", "height"]},
        "size_presets": [[720,1280,"9:16 竖图"], [1280,720,"16:9 横图"], [1024,1024,"1:1 方图"]],
    },
    {
        "id": "majicmix_real", "group": "grp_majic", "category": "t2i",
        "name": "写实美女 · 手脸自动修复", "workflow": "文生图-写实美女-麦橘v2.json",
        "speed": "约 2-4 分钟", "note": "单人提示词起手 + 身体/手部/人脸三级 ADetailer 修复 + IPAdapter 0.55。别写 mirror、2girls。",
        "defaults": {"seed": 13950610755618, "steps": 20, "cfg": 5, "width": 768, "height": 1152,
                     "prompt": "(1girl:1.5), solo, alone, one person, beautiful detailed eyes, delicate face, soft skin texture, natural lighting, upper body, looking at viewer, masterpiece, best quality, photorealistic",
                     "negative": "bad proportions, elongated neck, extra body, extra torso, fused limbs, disfigured body, mutated anatomy, 2girls, two people, multiple people, mirror, bad hands, extra fingers, bad face"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["EmptyLatentImage#0", "width"],
                   "height": ["EmptyLatentImage#0", "height"], "ip_weight": ["IPAdapterAdvanced#0", "weight"]},
        "size_presets": [[576,1024,"9:16 竖图"], [1024,576,"16:9 横图"], [768,1152,"2:3 竖图"], [768,1024,"3:4 竖图"], [1024,768,"4:3 横图"], [768,768,"1:1 方图"]],
    },
    {
        "id": "illu_detail", "group": "grp_illu", "category": "t2i",
        "name": "Illustrious 动漫分镜 · 16:9", "workflow": "文生图-Illustrious-细节控LoRA-16x9.json",
        "speed": "约 1 分钟", "note": "SDXL 动漫底模 + 细节控 LoRA 0.8。适合短剧 16:9 分镜图。",
        "defaults": {"seed": 539471305375997, "steps": 24, "cfg": 6, "width": 1024, "height": 576, "lora": 0.8,
                     "prompt": "masterpiece, best quality, anime style, 1girl, beautiful Chinese girl in white hanfu, long black hair flowing in wind, detailed eyes, soft cinematic lighting, cherry blossoms",
                     "negative": "ng_deepnegative_v1_75t,(badhandv4:1.2),EasyNegative,(worst quality:2),"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["EmptyLatentImage#0", "width"],
                   "height": ["EmptyLatentImage#0", "height"], "lora": ["LoraLoader#0", "strength_model"]},
        "size_presets": [[576,1024,"9:16 竖图"], [1024,576,"16:9 横图"], [832,1216,"2:3 竖图"], [1024,1024,"1:1 方图"]],
    },
    {
        "id": "guofeng3_ref", "group": "grp_guofeng", "category": "t2i",
        "name": "国风3 水墨 · 挂参考图", "workflow": "出图-国风3-挂参考图.json",
        "speed": "约 1 分钟", "note": "IPAdapter 0.75 挂角色三视图或场景四宫格，锁人物/风格一致性。",
        "defaults": {"seed": 123456789, "steps": 28, "cfg": 7, "width": 1024, "height": 576, "ip_weight": 0.75,
                     "prompt": "古风仙侠，白衣女子立于山水之间，水墨写意，色调清雅，衣袂飘动",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，最差质量，低质量，动漫，卡通，3D渲染"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["EmptyLatentImage#0", "width"],
                   "height": ["EmptyLatentImage#0", "height"], "ip_weight": ["IPAdapterAdvanced#0", "weight"],
                   "ref_image": ["LoadImage#0", "image"]},
        "size_presets": [[576,1024,"9:16 竖图"], [1024,576,"16:9 横图"], [768,1152,"2:3 竖图"], [768,768,"1:1 方图"]],
    },
    {
        "id": "yoake_anime", "group": "grp_yoake", "category": "t2i",
        "name": "夜明 Yoake 动漫画质", "workflow": "夜明-文生图1.json",
        "speed": "约 1 分钟", "note": "夜明 v4 + 细节控 LoRA 1.0，二次元高精度立绘。",
        "defaults": {"seed": 375663394552223, "steps": 20, "cfg": 8, "width": 1024, "height": 1536, "lora": 1.0,
                     "prompt": "masterpiece, best quality, illustration, vibrant colors, dynamic composition, detailed character design, 1girl, long flowing hair, detailed eyes",
                     "negative": "ng_deepnegative_v1_75t,(badhandv4:1.2),EasyNegative,(worst quality:2),"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["EmptyLatentImage#0", "width"],
                   "height": ["EmptyLatentImage#0", "height"], "lora": ["LoraLoader#0", "strength_model"]},
        "size_presets": [[576,1024,"9:16 竖图"], [1024,576,"16:9 横图"], [1024,1536,"2:3 竖图"], [1024,1024,"1:1 方图"]],
    },
    {
        "id": "sd15_quick", "group": "grp_sd15", "category": "t2i",
        "name": "SD1.5 极简快速出图", "workflow": "文生图.json",
        "speed": "约 30 秒", "note": "只有 7 个节点，用来快速验证提示词或排查模型。",
        "defaults": {"seed": 823079843649773, "steps": 25, "cfg": 8, "width": 1024, "height": 1536,
                     "prompt": "a beautiful Asian woman with long dark hair, white hanfu, soft natural lighting, detailed face, photorealistic",
                     "negative": "(worst quality, low quality:1.4), bad anatomy, bad hands, extra fingers, blurry"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["EmptyLatentImage#0", "width"],
                   "height": ["EmptyLatentImage#0", "height"]},
        "size_presets": [[576,1024,"9:16 竖图"], [1024,576,"16:9 横图"], [1024,1536,"2:3 竖图"], [768,768,"1:1 方图"]],
    },
    {
        "id": "i2i_real2anime", "group": "grp_zimage", "category": "i2i",
        "name": "真人 → 动漫", "workflow": "图生图-真人转动漫-ZImage.json",
        "speed": "约 30 秒", "note": "denoise 0.82 + 强动漫提示词，0.6 转不干净。默认读取 test_input_real.png。",
        "defaults": {"seed": 123456789, "steps": 8, "cfg": 1, "denoise": 0.82, "width": 768, "height": 1360,
                     "image": "test_input_real.png",
                     "prompt": "masterpiece, best quality, anime style, Japanese anime illustration, cel shading, clean lineart, vibrant colors, 1girl, beautiful Chinese girl, detailed eyes"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "seed": ["KSampler#0", "seed"],
                   "steps": ["KSampler#0", "steps"], "cfg": ["KSampler#0", "cfg"],
                   "denoise": ["KSampler#0", "denoise"], "width": ["ImageScale#0", "width"],
                   "height": ["ImageScale#0", "height"], "image": ["LoadImage#0", "image"]},
        "size_presets": [[768,1360,"9:16 竖图"], [1360,768,"16:9 横图"], [1024,1024,"1:1 方图"]],
    },
    {
        "id": "i2i_anime2real", "group": "grp_zimage", "category": "i2i",
        "name": "动漫 → 真人", "workflow": "图生图-动漫转真人-ZImage.json",
        "speed": "约 30 秒", "note": "denoise 0.75 + 写实摄影提示词，保留构图、皮肤光影转真实。",
        "defaults": {"seed": 1007777922993021, "steps": 8, "cfg": 1, "denoise": 0.75, "width": 768, "height": 1360,
                     "image": "ComfyUI_00053_.png",
                     "prompt": "photorealistic, ultra detailed, professional photography, a beautiful young Chinese woman, natural skin texture, cinematic lighting, 85mm lens"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "seed": ["KSampler#0", "seed"],
                   "steps": ["KSampler#0", "steps"], "cfg": ["KSampler#0", "cfg"],
                   "denoise": ["KSampler#0", "denoise"], "width": ["ImageScale#0", "width"],
                   "height": ["ImageScale#0", "height"], "image": ["LoadImage#0", "image"]},
        "size_presets": [[768,1360,"9:16 竖图"], [1360,768,"16:9 横图"], [1024,1024,"1:1 方图"]],
    },
    {
        "id": "i2i_switch", "group": "grp_zimage", "category": "i2i",
        "name": "双向转换 · 开关合并版", "workflow": "图生图-双向转换合并版-ZImage.json",
        "speed": "约 30 秒", "note": "一个开关切两方向：True=真人转动漫(0.82)，False=动漫转真人(0.75)。",
        "defaults": {"seed": 123456789, "steps": 8, "cfg": 1, "width": 768, "height": 1360,
                     "image": "test_input_real.png", "switch": True,
                     "prompt": "masterpiece, best quality, anime style, Japanese anime illustration, cel shading"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "seed": ["KSampler#0", "seed"],
                   "width": ["ImageScale#0", "width"], "height": ["ImageScale#0", "height"],
                   "image": ["LoadImage#0", "image"], "switch": ["ComfySwitchNode#0", "switch"]},
        "size_presets": [[768,1360,"9:16 竖图"], [1360,768,"16:9 横图"], [1024,1024,"1:1 方图"]],
    },
    {
        "id": "flf2v_anime_motion", "group": "grp_flf2v", "category": "flf2v",
        "name": "动漫纯运镜", "workflow": "视频-FLF2V-动漫纯运镜.json",
        "speed": "约 25 分钟 / 33帧", "note": "首尾帧都是动漫图，只做镜头与飘动。提示词只写运动，别重描画面。",
        "defaults": {"seed": 555, "steps": 20, "cfg": 3.0, "width": 432, "height": 768, "length": 33,
                     "start_image": "i2v_anime_start.png", "end_image": "i2v_anime_end.png",
                     "prompt": "镜头缓慢推进，人物微微转头，长发和衣袂随清风飘动，湖面泛起涟漪，白云缓慢流动，光影柔和变化，电影级运镜，流畅自然的动态",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，多余的手指，畸形的，动漫转真人"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["WanFirstLastFrameToVideo#0", "width"],
                   "height": ["WanFirstLastFrameToVideo#0", "height"],
                   "length": ["WanFirstLastFrameToVideo#0", "length"],
                   "start_image": ["LoadImage#0", "image"], "end_image": ["LoadImage#1", "image"]},
        "size_presets": [[432,768,"9:16 竖图 · 省显存"], [768,432,"16:9 横图 · 省显存"], [512,512,"1:1 方图 · 省显存"]],
    },
    {
        "id": "flf2v_morph", "group": "grp_flf2v", "category": "flf2v",
        "name": "动漫 → 真人渐变", "workflow": "视频-FLF2V-动漫渐变真人.json",
        "speed": "约 25 分钟 / 33帧", "note": "首帧动漫、尾帧真人，中间完成画风渐变。",
        "defaults": {"seed": 555, "steps": 20, "cfg": 3.0, "width": 432, "height": 768, "length": 33,
                     "start_image": "i2v_anime_start.png", "end_image": "i2v_real_end.png",
                     "prompt": "镜头缓慢推进，人物从动漫画风逐渐变成写实真人，皮肤与发丝质感逐渐真实，光影从平面赛璐璐渐变为电影级真实光照，自然流畅的风格转变",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，丑陋的，残缺的"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["WanFirstLastFrameToVideo#0", "width"],
                   "height": ["WanFirstLastFrameToVideo#0", "height"],
                   "length": ["WanFirstLastFrameToVideo#0", "length"],
                   "start_image": ["LoadImage#0", "image"], "end_image": ["LoadImage#1", "image"]},
        "size_presets": [[432,768,"9:16 竖图 · 省显存"], [768,432,"16:9 横图 · 省显存"], [512,512,"1:1 方图 · 省显存"]],
    },
    {
        "id": "flf2v_real_motion", "group": "grp_flf2v", "category": "flf2v",
        "name": "真人首尾帧运镜", "workflow": "视频-FLF2V-真人运镜.json",
        "speed": "约 25 分钟 / 33帧", "note": "首尾帧都是真人图，保持写实皮肤与光影做运镜。",
        "defaults": {"seed": 555, "steps": 20, "cfg": 3.0, "width": 432, "height": 768, "length": 33,
                     "start_image": "i2v_real_start.png", "end_image": "i2v_real_end.png",
                     "prompt": "镜头缓慢推进，人物微微转头，长发和衣袂随清风飘动，自然真实的光影变化，电影级运镜，流畅自然的动态",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，动漫，卡通，3D渲染"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["WanFirstLastFrameToVideo#0", "width"],
                   "height": ["WanFirstLastFrameToVideo#0", "height"],
                   "length": ["WanFirstLastFrameToVideo#0", "length"],
                   "start_image": ["LoadImage#0", "image"], "end_image": ["LoadImage#1", "image"]},
        "size_presets": [[432,768,"9:16 竖图 · 省显存"], [768,432,"16:9 横图 · 省显存"], [512,512,"1:1 方图 · 省显存"]],
    },
    {
        "id": "flf2v_blank", "group": "grp_flf2v", "category": "flf2v",
        "name": "首尾帧通用空白模板", "workflow": "视频-FLF2V-首尾帧-16x9.json",
        "speed": "约 25-60 分钟", "note": "16:9 空白起手，需自己传首帧、尾帧。默认 81 帧较久，建议改 33。",
        "defaults": {"seed": 555, "steps": 20, "cfg": 3.0, "width": 432, "height": 768, "length": 33,
                     "start_image": "", "end_image": "",
                     "prompt": "镜头里怎么动（写动作与运镜）",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，多余的手指"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["WanFirstLastFrameToVideo#0", "width"],
                   "height": ["WanFirstLastFrameToVideo#0", "height"],
                   "length": ["WanFirstLastFrameToVideo#0", "length"],
                   "start_image": ["LoadImage#0", "image"], "end_image": ["LoadImage#1", "image"]},
        "size_presets": [[432,768,"9:16 竖图 · 省显存"], [768,432,"16:9 横图 · 省显存"], [512,512,"1:1 方图 · 省显存"]],
    },
    {
        "id": "i2v_wan22_anime", "group": "grp_wan22", "category": "i2v",
        "name": "Wan2.2-5B 动漫图生视频", "workflow": "图生视频-Wan2.2-5B-GGUF低显存.json",
        "speed": "约 5-10 分钟 / 49帧", "note": "挂 Wan2.2 官方动漫 LoRA 0.8 防真人化。提示词保留开头风格词，只改动作描述。",
        "defaults": {"seed": 898471028164125, "steps": 20, "cfg": 5, "width": 704, "height": 480, "length": 49,
                     "lora": 0.8, "image": "example.png",
                     "prompt": "动漫风格，二次元，2D动画，赛璐璐上色，动漫电影质感，高质量，大师之作。镜头缓慢推进，人物微微抬头，发丝和衣袖随风轻摆，灯笼光影摇曳",
                     "negative": "realistic, photorealistic, live action, 3D render, CG, 真人，写实，static pose, deformed, bad anatomy, extra limbs, ugly, blurry, lowres"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["Wan22ImageToVideoLatent#0", "width"],
                   "height": ["Wan22ImageToVideoLatent#0", "height"],
                   "length": ["Wan22ImageToVideoLatent#0", "length"],
                   "image": ["LoadImage#0", "image"], "lora": ["LoraLoaderModelOnly#0", "strength_model"]},
        "size_presets": [[704,480,"16:9 · 默认"], [512,512,"1:1 · 最省显存"], [960,544,"16:9 · 高清"]],
    },
    {
        "id": "i2v_wan22_real", "group": "grp_wan22", "category": "i2v",
        "name": "Wan2.2-5B 真人图生视频", "workflow": "图生视频-Wan2.2-5B-GGUF低显存-backup-真人版.json",
        "speed": "约 5-10 分钟 / 49帧", "note": "不挂动漫 LoRA，写真人摄影风格 + 动作。",
        "defaults": {"seed": 898471028164125, "steps": 20, "cfg": 5, "width": 704, "height": 480, "length": 49,
                     "image": "example.png",
                     "prompt": "masterpiece, best quality, photorealistic, cinematic lighting, 镜头缓慢推进，人物微微转头，发丝随风轻摆，光影自然流动",
                     "negative": "nsfw, sitting, static pose, deformed, bad anatomy, extra limbs, ugly, blurry, lowres, worst quality, extra fingers"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["Wan22ImageToVideoLatent#0", "width"],
                   "height": ["Wan22ImageToVideoLatent#0", "height"],
                   "length": ["Wan22ImageToVideoLatent#0", "length"],
                   "image": ["LoadImage#0", "image"]},
        "size_presets": [[704,480,"16:9 · 默认"], [512,512,"1:1 · 最省显存"]],
    },
    {
        "id": "i2v_wan22_continue", "group": "grp_wan22", "category": "i2v",
        "name": "Wan2.2-5B A+B 自动续接", "workflow": "视频-Wan22-5B-16x9-自动续接.json",
        "speed": "约 10-20 分钟", "note": "一次跑出 A 段和 B 段，B 段自动接续 A 段最后一帧，约 10 秒短剧镜头。",
        "defaults": {"seed": 777, "steps": 20, "cfg": 5.0, "width": 1024, "height": 576, "length": 81,
                     "image": "example.png",
                     "prompt": "A 段：镜头缓慢推进，人物抬眼望向远处，衣袂随风轻摆",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，多余的手指"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["Wan22ImageToVideoLatent#0", "width"],
                   "height": ["Wan22ImageToVideoLatent#0", "height"],
                   "length": ["Wan22ImageToVideoLatent#0", "length"],
                   "image": ["LoadImage#0", "image"]},
        "size_presets": [[704,480,"16:9 · 省显存"], [1024,576,"16:9 · 默认"], [512,512,"1:1 · 省显存"]],
    },
    {
        "id": "t2v_wan22_real", "group": "grp_missing_t2v", "category": "t2v",
        "name": "Wan2.2-5B 文生视频 · 文字直接出片", "workflow": "文生视频-Wan2.2-5B-GGUF低显存.json",
        "speed": "约 5-10 分钟 / 49帧",
        "note": "不接首帧图：Wan22ImageToVideoLatent 去掉 start_image 就是文生视频（与图生视频共用 5B 主干，不用另下模型）。提示词一次写清「主体 + 动作 + 运镜 + 光影」。",
        "defaults": {"seed": 20251228, "steps": 20, "cfg": 5, "width": 704, "height": 480, "length": 49,
                     "prompt": "古风仙侠写实风格，一位清冷绝美的白衣女子立于云雾缭绕的仙山之巅，长发与衣袂随风轻摆，镜头从远景缓慢推近到半身，云雾流动，晨光穿云而出，电影级光影，画面唯美",
                     "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，变形，多余的手指"},
        "fields": {"prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
                   "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"],
                   "cfg": ["KSampler#0", "cfg"], "width": ["Wan22ImageToVideoLatent#0", "width"],
                   "height": ["Wan22ImageToVideoLatent#0", "height"],
                   "length": ["Wan22ImageToVideoLatent#0", "length"]},
        "size_presets": [[704,480,"16:9 · 默认"], [512,512,"1:1 · 最省显存"], [480,832,"9:16 竖屏"]],
    },
    {
        "id": "upscale_2x", "group": "grp_upscale", "category": "upscale",
        "name": "图片放大 2 倍 · AI 超分（1024×720 → 2048×1440）",
        "workflow": "图片放大-2倍超分-4x-UltraSharp.json",
        "speed": "约 5-15 秒 / 张",
        "note": "图片放大 2 倍工作流：LoadImage → UpscaleModelLoader(4x-UltraSharp 4× 超分) → ImageScaleBy ×0.5（缩回 2 倍）→ SaveImage。如 1024×720 输出 2048×1440。图片可直接选 input / output 目录里的图；缺放大模型 4x-UltraSharp.pth 时点「⬇ 下载」即可，下载完成后就能运行。",
        "defaults": {"image": "1.png"},
        "fields": {"image": ["LoadImage#0", "image"]},
        "size_presets": [],
    },
    {
        "id": "fix_hands", "group": "grp_fix_detail", "category": "upscale",
        "name": "手部优化 · 手型 / 手指修复",
        "workflow": "图片优化-手部修复-FaceDetailer.json",
        "speed": "约 5-15 秒 / 处",
        "note": "手部优化工作流：手部检测(hand_yolov8s) → FaceDetailer 局部重绘 → 贴回原图。denoise 0.45 左右：越大改得越多、越小越贴近原图；手崩了（多指/少指/粘连）建议 0.5-0.6。提示词专注写手，负面写 bad hands / extra fingers 等。",
        "defaults": {"image": "1.png", "seed": 123456, "steps": 20, "cfg": 5.0, "denoise": 0.45,
                     "prompt": "beautiful detailed hands, five fingers, correct hand anatomy, natural fingers, detailed skin, realistic hand pose, sharp focus, best quality",
                     "negative": "(bad hands, extra fingers, missing fingers, fused fingers, too many fingers:1.3), deformed hands, mutated hands, bad anatomy, blurry, low quality, worst quality"},
        "fields": {"image": ["LoadImage#0", "image"], "prompt": ["CLIPTextEncode#0", "text"],
                   "negative": ["CLIPTextEncode#1", "text"], "seed": ["FaceDetailer#0", "seed"],
                   "steps": ["FaceDetailer#0", "steps"], "cfg": ["FaceDetailer#0", "cfg"],
                   "denoise": ["FaceDetailer#0", "denoise"]},
        "size_presets": [],
    },
    {
        "id": "fix_eyes", "group": "grp_fix_detail", "category": "upscale",
        "name": "眼睛 / 面部优化 · 眼神 / 瞳孔修复",
        "workflow": "图片优化-眼睛面部修复-FaceDetailer.json",
        "speed": "约 5-15 秒 / 处",
        "note": "眼睛优化工作流：人脸检测(face_yolov8m) → FaceDetailer 局部重绘 → 贴回原图。默认 denoise 0.35（只修眼神/瞳孔/睫毛，不动脸型）；想更明显可调到 0.4-0.5。",
        "defaults": {"image": "1.png", "seed": 123456, "steps": 20, "cfg": 5.0, "denoise": 0.35,
                     "prompt": "detailed beautiful eyes, symmetrical eyes, clear pupils, detailed iris, long eyelashes, sharp focus on eyes, beautiful face, best quality",
                     "negative": "(asymmetrical eyes, cross-eyed, bad eyes:1.3), deformed pupils, blurry eyes, closed eyes, extra eyes, bad face, blurry, low quality, worst quality"},
        "fields": {"image": ["LoadImage#0", "image"], "prompt": ["CLIPTextEncode#0", "text"],
                   "negative": ["CLIPTextEncode#1", "text"], "seed": ["FaceDetailer#0", "seed"],
                   "steps": ["FaceDetailer#0", "steps"], "cfg": ["FaceDetailer#0", "cfg"],
                   "denoise": ["FaceDetailer#0", "denoise"]},
        "size_presets": [],
    },
    {
        "id": "fix_body", "group": "grp_fix_detail", "category": "upscale",
        "name": "身体优化 · 身材 / 四肢修复",
        "workflow": "图片优化-身体修复-FaceDetailer.json",
        "speed": "约 10-25 秒 / 人",
        "note": "身体优化工作流：身体检测(yolov8m) → FaceDetailer 局部重绘 → 贴回原图。denoise 0.4 左右；主要修比例、四肢、皮肤/服装细节。检测到多个人物/物体时都会按提示词重绘，只修人物建议先用人物主体图。",
        "defaults": {"image": "1.png", "seed": 123456, "steps": 20, "cfg": 5.0, "denoise": 0.4,
                     "prompt": "perfect body proportions, natural anatomy, detailed skin, correct posture, slender limbs, detailed clothing, cinematic lighting, best quality",
                     "negative": "(bad anatomy, deformed body, bad proportions, extra limbs, missing limbs:1.3), mutated hands, bad hands, blurry, low quality, worst quality"},
        "fields": {"image": ["LoadImage#0", "image"], "prompt": ["CLIPTextEncode#0", "text"],
                   "negative": ["CLIPTextEncode#1", "text"], "seed": ["FaceDetailer#0", "seed"],
                   "steps": ["FaceDetailer#0", "steps"], "cfg": ["FaceDetailer#0", "cfg"],
                   "denoise": ["FaceDetailer#0", "denoise"]},
        "size_presets": [],
    },
    {
        "id": "resize_image", "group": "grp_img_tools", "category": "upscale",
        "name": "调整尺寸 · 缩放到指定宽高（无需模型）",
        "workflow": "图片工具-调整尺寸.json",
        "speed": "约 1 秒",
        "note": "简单功能工作流：LoadImage → ImageScale(按指定宽高 lanczos 缩放) → SaveImage。不需要模型，适合在工作流画布里接在文生图 / 放大 / 修复之后统一输出尺寸。",
        "defaults": {"image": "1.png", "width": 1024, "height": 720},
        "fields": {"image": ["LoadImage#0", "image"], "width": ["ImageScale#0", "width"], "height": ["ImageScale#0", "height"]},
        "size_presets": [[1024,720,"16:9 720p"], [1280,720,"16:9 720p 宽"], [2048,1440,"16:9 2K"], [720,1024,"9:16 竖图"], [512,512,"1:1 方图"]],
    },
]

# ---------------------------------------------------------------------------
# 自动派生图生图配方：凡是能文生图的模型组，都自动具备图生图能力
# 图生图不额外需要模型，只需把空白 Latent 换成 LoadImage→ImageScale→VAEEncode
# ---------------------------------------------------------------------------
I2I_DERIVED_CFG = {
    "grp_zimage": None,  # 已有 3 个专门定制的图生图配方
    "grp_majic":   (0.62, "test_input_real.png", "沿用三级手脸修复，适合写实改图"),
    "grp_illu":    (0.70, "anime_test.png", "沿用细节控 LoRA，适合动漫分镜改图"),
    "grp_guofeng": (0.65, "test_input_real.png", "IPAdapter 参考图仍生效，锁风格一致性"),
    "grp_yoake":   (0.70, "anime_test.png", "沿用夜明画质 LoRA，适合立绘精修"),
    "grp_sd15":    (0.65, "test_input_real.png", "最轻量，适合快速试改图"),
}
for _g in GROUPS:
    if _g["id"] not in I2I_DERIVED_CFG:
        continue
    _cfg = I2I_DERIVED_CFG[_g["id"]]
    if _cfg is None:
        continue
    _base_id = next((rid for rid in _g["recipes"]
                     if next((r for r in RECIPES if r["id"] == rid), {}).get("category") == "t2i"), None)
    if not _base_id:
        continue
    _base = next(r for r in RECIPES if r["id"] == _base_id)
    _denoise, _img, _suffix = _cfg
    _fields = {k: v for k, v in _base["fields"].items() if k not in ("width", "height")}
    _fields.update({"width": ["__I2I_SCALE__", "width"],
                    "height": ["__I2I_SCALE__", "height"],
                    "image": ["__I2I_LOAD__", "image"],
                    "denoise": ["KSampler#0", "denoise"]})
    _new = {
        "id": "i2i_from_" + _base_id,
        "group": _g["id"], "category": "i2i",
        "name": _g["name"] + " · 图生图",
        "workflow": "（图生图派生）" + _base["workflow"],
        "speed": _base.get("speed", ""),
        "note": f"沿用「{_g['name']}」整套模型，把空白画布换成输入图重绘。denoise 越小越保留原图，越大越自由；{_suffix}。",
        "defaults": {**_base["defaults"], "denoise": _denoise, "image": _img},
        "fields": _fields,
        "size_presets": _base.get("size_presets", []),
        "i2i_from": _base_id,
    }
    RECIPES.append(_new)
    _g["recipes"].append(_new["id"])
    if "categories" not in _g:
        _g["categories"] = [_g["category"]]
    if "i2i" not in _g["categories"]:
        _g["categories"].append("i2i")

# ---------------------------------------------------------------------------
# 人脸参考出图 / 真人转动漫 / 视频换脸（ReActor）模型组与配方
# ---------------------------------------------------------------------------
_FACE_REF_FIELDS = {
    "prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
    "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"], "cfg": ["KSampler#0", "cfg"],
    "width": ["EmptyLatentImage#0", "width"], "height": ["EmptyLatentImage#0", "height"],
    "ip_weight": ["IPAdapterAdvanced#0", "weight"], "ref_image": ["LoadImage#0", "image"],
}
GROUPS.extend([
    {
        "id": "grp_face_anime", "category": "t2i", "name": "脸部参考 · 夜明动漫（定脸出图）",
        "tag": "IPAdapter Plus Face · SDXL", "accent": "purple",
        "desc": "输入一张人脸参考图，之后出的图都参考这张脸的长相（IPAdapter Plus Face 人脸参考，SDXL 版 ip-adapter-plus-face_sdxl_vit-h + CLIP-ViT-H）。默认夜明 Yoake 动漫底模；想写实可把主干覆盖成写实模型（需对应的 SD1.5 版 face 模型，建议直接用「脸部参考 · 真人写实」组）。改提示词可换服装/场景/动作，脸部参考权重 ip_weight 默认 0.9（越高越像参考脸，1.0~1.1 更紧但容易僵硬）。",
        "models": [
            ("checkpoints", "夜明Yoake-Illustrious_V4.safetensors", "主干（夜明 SDXL 动漫）", "已装"),
            ("ipadapter", "ip-adapter-plus-face_sdxl_vit-h.safetensors", "人脸参考 IPAdapter（SDXL）", "未装时点「⬇ 下载」直下 h94/IP-Adapter sdxl_models（约 808MB）"),
            ("clip_vision", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors", "IPAdapter 视觉编码器", "已装"),
        ],
        "optional": [], "recipes": ["face_ref_anime"], "categories": ["t2i"],
    },
    {
        "id": "grp_face_real", "category": "t2i", "name": "脸部参考 · 真人写实（定脸出图）",
        "tag": "IPAdapter Plus Face · SD1.5", "accent": "coral",
        "desc": "输入一张人脸参考图，用麦橘写实 v2（SD1.5）生成同一张脸的写实人像（IPAdapter Plus Face，ip-adapter-plus-face_sd15 + CLIP-ViT-H）。512×768 约 10 秒一张。ip_weight 默认 0.9，越高越像参考脸。",
        "models": [
            ("checkpoints", "麦橘写实v2-威力加强典藏版-SD1.5.safetensors", "主干（麦橘写实 SD1.5）", "已装"),
            ("ipadapter", "ip-adapter-plus-face_sd15.safetensors", "人脸参考 IPAdapter（SD1.5）", "未装时点「⬇ 下载」直下 h94/IP-Adapter models（约 94MB）"),
            ("clip_vision", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors", "IPAdapter 视觉编码器", "已装"),
        ],
        "optional": [], "recipes": ["face_ref_real"], "categories": ["t2i"],
    },
    {
        "id": "grp_real2anime", "category": "i2i", "name": "真人转动漫 · 夜明 SDXL",
        "tag": "img2img 保留五官/服装/姿势", "accent": "purple",
        "desc": "输入真人照片，用夜明 Yoake（SDXL Illustrious）图生图转成动漫角色：denoise 0.55 左右保留原照片的发型、服装、姿势与脸型，只把画风换成二次元。denoise 越大越动漫化（0.5 偏保守，0.65 改动更大，0.8 以上会基本重画）。",
        "models": [
            ("checkpoints", "夜明Yoake-Illustrious_V4.safetensors", "主干（夜明 SDXL 动漫）", "已装"),
        ],
        "optional": [], "recipes": ["real2anime_sdxl"], "categories": ["i2i"],
    },
    {
        "id": "grp_video_faceswap", "category": "v2v", "name": "视频换脸 · ReActor 逐帧（人脸图 + 视频）",
        "tag": "需安装 comfyui-reactor 节点", "accent": "teal",
        "desc": "输入一段视频 + 一张人脸图，逐帧把视频里的脸换成这张脸，保留原视频声音（LoadVideo → GetVideoComponents → ReActorFaceSwap 逐帧换脸 → CreateVideo 带原音频 → SaveVideo）。需要远端 ComfyUI 安装 comfyui-reactor 自定义节点（首次运行会自动下载 inswapper 模型），未安装时节点会提示缺少组件 ReActorFaceSwap。",
        "models": [], "optional": [], "recipes": ["video_faceswap"], "categories": ["v2v"],
    },
])
RECIPES.extend([
    {
        "id": "face_ref_anime", "group": "grp_face_anime", "category": "t2i",
        "name": "脸部参考出图 · 夜明动漫（一张脸参考）",
        "workflow": "人脸参考出图-夜明.json",
        "speed": "约 30 秒 / 张", "note": "输入一张人脸参考图 + 提示词，用夜明 SDXL 生成参考脸长相的动漫人物。脸部由 IPAdapter Plus Face 注入（不是换脸，是生成时就参考这张脸），ip_weight 默认 0.85（0.9~1.0 更像但偶发构图扭曲）；改提示词可换衣服/场景。若抽到畸形可换种子重跑。",
        "defaults": {
            "ref_image": "",
            "prompt": "masterpiece, best quality, newest, absurdres, very aesthetic, anime, detailed illustration, 1girl, solo, upper body, portrait, looking at viewer, gentle smile, soft lighting, pink background",
            "negative": "lowres, bad anatomy, bad hands, extra fingers, worst quality, low quality, jpeg artifacts, watermark, blurry, multiple girls",
            "seed": 123456789, "steps": 28, "cfg": 6, "width": 1024, "height": 1024, "ip_weight": 0.85,
        },
        "fields": dict(_FACE_REF_FIELDS),
        "size_presets": [[1024, 1024, "1:1 方图"], [832, 1216, "2:3 竖图"], [1216, 832, "3:2 横图"]],
    },
    {
        "id": "face_ref_real", "group": "grp_face_real", "category": "t2i",
        "name": "脸部参考出图 · 真人写实（一张脸参考）",
        "workflow": "人脸参考出图-真人.json",
        "speed": "约 10 秒 / 张", "note": "输入一张人脸参考图 + 提示词，用麦橘写实 v2（SD1.5）生成参考脸长相的写实人像。IPAdapter Plus Face 权重 ip_weight 默认 0.9（1.0 更像参考脸）。512×768 最快，发丝/皮肤细节可加提示词。",
        "defaults": {
            "ref_image": "",
            "prompt": "masterpiece, best quality, photorealistic, raw photo, 1girl, solo, portrait, looking at viewer, gentle smile, soft natural lighting, detailed skin texture, 85mm lens",
            "negative": "lowres, bad anatomy, bad hands, extra fingers, worst quality, low quality, jpeg artifacts, watermark, blurry, multiple girls, deformed face",
            "seed": 123456789, "steps": 25, "cfg": 6.5, "width": 512, "height": 768, "ip_weight": 0.9,
        },
        "fields": dict(_FACE_REF_FIELDS),
        "size_presets": [[512, 768, "2:3 竖图 · 推荐"], [768, 512, "3:2 横图"], [512, 512, "1:1 方图"]],
    },
    {
        "id": "real2anime_sdxl", "group": "grp_real2anime", "category": "i2i",
        "name": "真人转动漫 · 夜明 SDXL（保留五官/服装/姿势）",
        "workflow": "真人转动漫-夜明SDXL.json",
        "speed": "约 30 秒 / 张", "note": "输入真人照片，夜明 SDXL 图生图转动漫：denoise 0.72 默认 + 强二次元标签（anime style / 2d anime illustration / cel shading / clean lineart），横幅/竖幅都会出赛璐璐线稿风动漫。想更贴近原照片质感可把 denoise 降到 0.55~0.6（偏半写实），想更自由发挥调到 0.8。提示词里可写要保留的特征（发色、衣服、表情）。",
        "defaults": {
            "image": "",
            "prompt": "masterpiece, best quality, newest, absurdres, very aesthetic, anime style, 2d anime illustration, cel shading, clean lineart, detailed anime eyes, 1girl, solo, looking at viewer, detailed face, soft shading, clean composition",
            "negative": "lowres, bad anatomy, bad hands, extra fingers, worst quality, low quality, jpeg artifacts, watermark, blurry, photorealistic, realistic, 3d render, photo, deformed face",
            "seed": 123456789, "steps": 28, "cfg": 6, "denoise": 0.72, "width": 832, "height": 1216,
        },
        "fields": {
            "prompt": ["CLIPTextEncode#0", "text"], "negative": ["CLIPTextEncode#1", "text"],
            "seed": ["KSampler#0", "seed"], "steps": ["KSampler#0", "steps"], "cfg": ["KSampler#0", "cfg"],
            "denoise": ["KSampler#0", "denoise"], "width": ["ImageScale#0", "width"],
            "height": ["ImageScale#0", "height"], "image": ["LoadImage#0", "image"],
        },
        "size_presets": [[832, 1216, "2:3 竖图"], [1216, 832, "3:2 横图"], [1024, 1024, "1:1 方图"]],
    },
    {
        "id": "video_faceswap", "group": "grp_video_faceswap", "category": "v2v",
        "name": "视频换脸 · ReActor 逐帧（人脸图 + 视频）",
        "workflow": "视频换脸-ReActor逐帧.json",
        "speed": "按视频长度 · 逐帧换脸", "note": "输入视频 + 人脸参考图，ReActor 逐帧把视频里的脸换成参考脸并保留原音频。需要远端 ComfyUI 安装 comfyui-reactor 节点（ComfyUI Manager 搜 ReActor 安装后重启）；首次运行会自动下载换脸模型。",
        "defaults": {"video": "", "image": ""},
        "fields": {"video": ["LoadVideo#0", "file"], "image": ["LoadImage#0", "image"]},
        "size_presets": [],
    },
])

# ---------------------------------------------------------------------------
# 图生首尾帧：一张原型图 + 一句话动作 → 动作首帧图 + 尾帧图（img2img 两段式，原图打底保角色）
# 首帧 = 以原型图为底图重绘出起势；尾帧 = 以首帧为底图重绘出收势；两张共用同一种子。
# 输出口与「一句话出首尾帧(flf_pair)」一致（首帧图 / 尾帧图），可直接连到视频工作流的首帧/尾帧。
# ---------------------------------------------------------------------------
_IMG_FLF_FIELDS = {
    "prompt": ["wf", "0", "text"], "start_pose": ["wf", "0", "text"], "end_pose": ["wf", "0", "text"],
    "identity": ["wf", "0", "text"], "negative": ["wf", "0", "text"],
    "seed": ["wf", "7", "seed"], "steps": ["wf", "7", "steps"], "cfg": ["wf", "7", "cfg"],
    "denoise_start": ["wf", "7", "denoise"], "denoise_end": ["wf", "7", "denoise"],
    "width": ["wf", "8", "width"], "height": ["wf", "8", "height"],
    "image": ["wf", "4", "image"],
}
GROUPS.extend([
    {
        "id": "grp_img_flf_anime", "category": "i2i", "name": "图生首尾帧 · 夜明动漫（图片原型 → 动作首尾帧）",
        "tag": "img2img 两段 · 首帧→尾帧", "accent": "purple",
        "desc": "输入一张原型图（动漫/插画角色）+ 一句话动作：首帧以原型图为底图 img2img 重绘出起势（denoise_start 默认 0.55，保留脸/服装/画风），尾帧以首帧为底图重绘出收势（denoise_end 默认 0.75，动作幅度更大；实测抬手挥手可从托腮变为抬手）。首帧/尾帧输出口直接连视频工作流的「首帧图 / 尾帧图」即可出 5 秒视频。想换底模在节点「参数 → 模型配置」里覆盖主干；真人照片请用「图生首尾帧 · 真人写实」组。",
        "models": [
            ("checkpoints", "夜明Yoake-Illustrious_V4.safetensors", "主干（夜明 SDXL 动漫）", "已装"),
        ],
        "optional": [], "recipes": ["img_flf_pair"], "categories": ["i2i"],
    },
    {
        "id": "grp_img_flf_real", "category": "i2i", "name": "图生首尾帧 · 真人写实（麦橘 SD1.5）",
        "tag": "img2img 两段 · 首帧→尾帧", "accent": "coral",
        "desc": "输入一张真人原型图 + 一句话动作：首帧以原型图为底图 img2img 重绘出起势（denoise_start 默认 0.5），尾帧以首帧为底图重绘出收势（denoise_end 默认 0.62）。512×768 较快；输出口与动漫版相同，连视频工作流的「首帧图 / 尾帧图」。",
        "models": [
            ("checkpoints", "麦橘写实v2-威力加强典藏版-SD1.5.safetensors", "主干（麦橘写实 SD1.5）", "已装"),
        ],
        "optional": [], "recipes": ["img_flf_pair_real"], "categories": ["i2i"],
    },
])
RECIPES.extend([
    {
        "id": "img_flf_pair", "group": "grp_img_flf_anime", "category": "i2i",
        "name": "图生首尾帧双图 · 夜明动漫（原型图 + 一句话动作 → 首尾帧）",
        "workflow": "图生首尾帧-夜明动漫.json",
        "speed": "约 30~70 秒 / 两张",
        "note": "与「一句话出首尾帧」同款双输出（首帧图 / 尾帧图），区别是不再纯文生图，而是以你给的原型图为底图 img2img：首帧保留原图角色/服装/画风只改起势，尾帧以首帧为底图改收势。一句话动作写「女生从凳子上站起来」这类即可，预设动作（坐起来/站起来/下蹲/拔剑/转身/回头/抬手/走路…）会自动拆起势/收势；其他动作会把整句话写进起势与收势描述。denoise_start 0.45~0.6 保原图，denoise_end 0.68~0.8 动作变化更大（默认 0.75，实测抬手动作生效）。",
        "defaults": {
            "image": "", "prompt": "女生从凳子上缓缓站起来",
            "start_pose": "", "end_pose": "", "identity": "", "negative": "",
            "seed": 123456789, "steps": 28, "cfg": 6.0,
            "denoise_start": 0.55, "denoise_end": 0.75, "width": 1024, "height": 1024,
            "style": "anime", "ckpt": "夜明Yoake-Illustrious_V4.safetensors",
        },
        "fields": dict(_IMG_FLF_FIELDS),
        "size_presets": [[1024, 1024, "1:1 方图（推荐给视频）"], [832, 1216, "2:3 竖图"], [1216, 832, "3:2 横图"]],
    },
    {
        "id": "img_flf_pair_real", "group": "grp_img_flf_real", "category": "i2i",
        "name": "图生首尾帧双图 · 真人写实（原型图 + 一句话动作 → 首尾帧）",
        "workflow": "图生首尾帧-真人.json",
        "speed": "约 15~30 秒 / 两张",
        "note": "麦橘写实 v2（SD1.5）版图生首尾帧：原型图为真人/写实照片时用。首帧原图打底 denoise_start 0.5，尾帧首帧打底 denoise_end 0.62，512×768、25 步。输出口同样为首帧图 / 尾帧图，直接连 5 秒视频工作流。",
        "defaults": {
            "image": "", "prompt": "女生从凳子上缓缓站起来",
            "start_pose": "", "end_pose": "", "identity": "", "negative": "",
            "seed": 123456789, "steps": 25, "cfg": 6.5,
            "denoise_start": 0.5, "denoise_end": 0.62, "width": 512, "height": 768,
            "style": "real", "ckpt": "麦橘写实v2-威力加强典藏版-SD1.5.safetensors",
        },
        "fields": dict(_IMG_FLF_FIELDS),
        "size_presets": [[512, 768, "2:3 竖图 · 推荐"], [768, 512, "3:2 横图"], [512, 512, "1:1 方图"]],
    },
])

# ---------------------------------------------------------------------------
# 真实出图效果样例（不是文字规格卡）：(来源, 相对路径, 说明, 是否该配方精确产出)
# 来源：output=ComfyUI/output, workspace=工作区, input=ComfyUI/input
# ---------------------------------------------------------------------------
SAMPLE_MAP = {
    "zimage_gufeng": [
        ("output", "Z-Image-Turbo_00024_.png", "古风白衣 · 9:16 实测", True),
        ("workspace", "cnfinal_Z-Image-Turbo_00006_.png", "古风仙侠 · 实测", True),
    ],
    "majicmix_real": [
        ("output", "写实美女_00011_.png", "写实人像 · 手脸修复后", True),
        ("output", "写实美女_00099_.png", "写实人像 · 实测", True),
    ],
    "illu_detail": [
        ("output", "illu_lora_t2i_00008_.png", "动漫 + 细节控 LoRA", True),
        ("output", "ComfyUI_00104_.png", "同底模精细动漫 · 参考", False),
    ],
    "guofeng3_ref": [
        ("output", "Z-Image-Turbo_00024_.png", "古风题材效果参考", False),
    ],
    "yoake_anime": [
        ("output", "ComfyUI_00104_.png", "夜明同系精细动漫 · 参考", False),
        ("output", "ComfyUI_00101_.png", "夜明同系精细动漫 · 参考", False),
    ],
    "sd15_quick": [
        ("output", "写实美女_00011_.png", "SD1.5 系写实效果参考", False),
    ],
    "i2i_from_sd15_quick": [
        ("output", "ComfyUI_00106_.png", "派生图生图 · 9:16 实测", True),
    ],
    "i2i_real2anime": [
        ("output", "I2I-真人转动漫_00003_.png", "真人 → 动漫 实测", True),
        ("workspace", "anime2_I2I-真人转动漫_00002_.png", "真人 → 动漫 实测", True),
    ],
    "i2i_anime2real": [
        ("output", "I2I-动漫转真人_00010_.png", "动漫 → 真人 实测", True),
        ("workspace", "real_I2I-动漫转真人_00001_.png", "动漫 → 真人 实测", True),
    ],
    "i2i_switch": [
        ("output", "I2I-合并版_00001_.png", "开关 True · 真人转动漫", True),
        ("output", "I2I-合并版_00002_.png", "开关 False · 动漫转真人", True),
    ],
    "flf2v_anime_motion": [
        ("output", "视频测试/首尾帧动漫运镜_00001_.mp4", "动漫运镜实测视频", True),
        ("workspace", "_flf2v_preview.png", "首尾帧运镜预览", True),
    ],
    "flf2v_morph": [
        ("input", "i2v_anime_start.png", "首帧 · 动漫", True),
        ("input", "i2v_real_end.png", "尾帧 · 真人", True),
        ("workspace", "_flf2v_preview.png", "渐变过程参考", False),
    ],
    "flf2v_real_motion": [
        ("output", "视频/FLF2V-真人运镜_00001_.mp4", "真人运镜实测视频", True),
    ],
    "flf2v_blank": [
        ("workspace", "_flf2v_preview.png", "首尾帧效果参考", False),
    ],
    "i2v_wan22_anime": [
        ("input", "i2v_anime_start.png", "动漫输入首帧", True),
        ("output", "视频测试/首尾帧动漫运镜_00001_.mp4", "动漫运镜效果参考", False),
    ],
    "i2v_wan22_real": [
        ("input", "i2v_real_end.png", "真人输入首帧", True),
        ("output", "视频/FLF2V-真人运镜_00001_.mp4", "真人运镜效果参考", False),
    ],
    "i2v_wan22_continue": [
        ("workspace", "cnfinal_Z-Image-Turbo_00006_.png", "输入首帧参考", False),
    ],
}

# 每张样例对应的「一键复用配置」：只写与该样例画面匹配的差异项，其余由配方 defaults 补齐
SAMPLE_FIELDS = {
    ("zimage_gufeng", "Z-Image-Turbo_00024_.png"): {
        "prompt": "古风仙侠写实风格，一位清冷绝美的东方女子，身着飘逸的白色薄纱长裙，站在云雾缭绕的仙山之巅，长发随风轻扬，眉眼精致，五官立体，皮肤质感细腻通透，逆光勾勒出发丝与轮廓，晨雾弥漫，电影级光影，专业人像摄影，85mm 镜头，浅景深，超高细节",
        "width": 720, "height": 1280, "steps": 8, "cfg": 1},
    ("zimage_gufeng", "cnfinal_Z-Image-Turbo_00006_.png"): {
        "prompt": "古风仙侠写实风格，绝美东方女子立于云海石桥之上，月白汉服配银色发簪，衣袂与长发被山风扬起，远处仙宫隐现于云层，柔和逆光，胶片质感，电影级构图，超高精度人像摄影",
        "width": 720, "height": 1280, "steps": 8, "cfg": 1},
    ("majicmix_real", "写实美女_00011_.png"): {
        "prompt": "(1girl:1.5), solo, alone, one person, beautiful detailed eyes, delicate face, soft skin texture, natural lighting, upper body, looking at viewer, masterpiece, best quality, photorealistic",
        "negative": "bad proportions, elongated neck, extra body, extra torso, fused limbs, disfigured body, mutated anatomy, 2girls, two people, multiple people, mirror, bad hands, extra fingers, bad face",
        "width": 768, "height": 1152, "seed": 13950610755618, "steps": 20, "cfg": 5, "ip_weight": 0.6},
    ("majicmix_real", "写实美女_00099_.png"): {
        "prompt": "(1girl:1.5), solo, alone, one person, young Asian woman, soft smile, delicate face, natural skin texture, warm afternoon window light, portrait photography, shallow depth of field, masterpiece, best quality, photorealistic",
        "negative": "bad proportions, elongated neck, extra body, extra torso, fused limbs, disfigured body, mutated anatomy, 2girls, two people, multiple people, mirror, bad hands, extra fingers, bad face",
        "width": 768, "height": 1152, "steps": 20, "cfg": 5, "ip_weight": 0.6},
    ("illu_detail", "illu_lora_t2i_00008_.png"): {
        "prompt": "masterpiece, best quality, anime style, 1girl, beautiful Chinese girl in white hanfu, long black hair flowing in wind, detailed eyes, soft cinematic lighting, cherry blossoms",
        "negative": "ng_deepnegative_v1_75t,(badhandv4:1.2),EasyNegative,(worst quality:2),",
        "width": 1024, "height": 576, "steps": 24, "cfg": 6, "lora": 0.8},
    ("illu_detail", "ComfyUI_00104_.png"): {
        "prompt": "masterpiece, best quality, highly detailed anime illustration, 1girl, elegant girl in flowing dress, intricate hair ornaments, sparkling eyes, soft rim light, cinematic background, delicate lineart",
        "negative": "ng_deepnegative_v1_75t,(badhandv4:1.2),EasyNegative,(worst quality:2),",
        "width": 1024, "height": 576, "steps": 24, "cfg": 6, "lora": 0.8},
    ("guofeng3_ref", "Z-Image-Turbo_00024_.png"): {
        "prompt": "古风仙侠，白衣女子立于云雾山水之间，水墨写意，色调清雅，衣袂飘动，远山如黛，留白构图",
        "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，最差质量，低质量，动漫，卡通，3D渲染",
        "width": 1024, "height": 576, "steps": 28, "cfg": 7, "ip_weight": 0.75,
        "ref_image": "ref_chr001_azhao.png"},
    ("yoake_anime", "ComfyUI_00104_.png"): {
        "prompt": "masterpiece, best quality, illustration, vibrant colors, dynamic composition, detailed character design, 1girl, long flowing hair, detailed eyes, soft rim lighting",
        "negative": "ng_deepnegative_v1_75t,(badhandv4:1.2),EasyNegative,(worst quality:2),",
        "width": 1024, "height": 1536, "steps": 20, "cfg": 8, "lora": 1.0},
    ("yoake_anime", "ComfyUI_00101_.png"): {
        "prompt": "masterpiece, best quality, anime illustration, 1girl, delicate facial features, flowing hair in the wind, cinematic sunlight, rich color grading, highly detailed background",
        "negative": "ng_deepnegative_v1_75t,(badhandv4:1.2),EasyNegative,(worst quality:2),",
        "width": 1024, "height": 1536, "steps": 20, "cfg": 8, "lora": 1.0},
    ("sd15_quick", "写实美女_00011_.png"): {
        "prompt": "a beautiful Asian woman with long dark hair, white hanfu, soft natural lighting, detailed face, photorealistic, solo",
        "negative": "(worst quality, low quality:1.4), bad anatomy, bad hands, extra fingers, blurry, 2girls",
        "width": 576, "height": 1024, "steps": 25, "cfg": 8},
    ("i2i_from_sd15_quick", "ComfyUI_00106_.png"): {
        "prompt": "a beautiful Asian woman with long dark hair, white hanfu, soft natural lighting, detailed face, photorealistic, solo",
        "negative": "(worst quality, low quality:1.4), bad anatomy, bad hands, extra fingers, blurry",
        "width": 576, "height": 1024, "denoise": 0.65, "image": "test_input_real.png"},
    ("i2i_real2anime", "I2I-真人转动漫_00003_.png"): {
        "prompt": "masterpiece, best quality, anime style, Japanese anime illustration, cel shading, clean lineart, vibrant colors, 1girl, beautiful Chinese girl, detailed eyes",
        "width": 768, "height": 1360, "denoise": 0.82, "image": "test_input_real.png"},
    ("i2i_real2anime", "anime2_I2I-真人转动漫_00002_.png"): {
        "prompt": "masterpiece, best quality, anime style, cel shading, clean lineart, soft cinematic color, 1girl, delicate eyes, long flowing hair",
        "width": 768, "height": 1360, "denoise": 0.82, "image": "test_input_real.png"},
    ("i2i_anime2real", "I2I-动漫转真人_00010_.png"): {
        "prompt": "photorealistic, ultra detailed, professional photography, a beautiful young Chinese woman, natural skin texture, cinematic lighting, 85mm lens",
        "width": 768, "height": 1360, "denoise": 0.75, "image": "ComfyUI_00053_.png"},
    ("i2i_anime2real", "real_I2I-动漫转真人_00001_.png"): {
        "prompt": "photorealistic, natural skin texture, soft window light, cinematic portrait photography, 85mm lens, shallow depth of field, ultra detailed",
        "width": 768, "height": 1360, "denoise": 0.75, "image": "anime_test.png"},
    ("i2i_switch", "I2I-合并版_00001_.png"): {
        "prompt": "masterpiece, best quality, anime style, Japanese anime illustration, cel shading, clean lineart, 1girl, detailed eyes",
        "switch": True, "image": "test_input_real.png", "width": 768, "height": 1360},
    ("i2i_switch", "I2I-合并版_00002_.png"): {
        "prompt": "photorealistic, ultra detailed, professional photography, natural skin texture, cinematic lighting, 85mm lens",
        "switch": False, "image": "anime_test.png", "width": 768, "height": 1360},
    ("flf2v_anime_motion", "首尾帧动漫运镜_00001_.mp4"): {
        "prompt": "镜头缓慢推进，人物微微转头，长发和衣袂随清风飘动，湖面泛起涟漪，白云缓慢流动，光影柔和变化，电影级运镜，流畅自然的动态",
        "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，多余的手指，畸形的，动漫转真人",
        "start_image": "i2v_anime_start.png", "end_image": "i2v_anime_end.png", "width": 432, "height": 768, "length": 33},
    ("flf2v_anime_motion", "_flf2v_preview.png"): {
        "prompt": "镜头缓慢推进，人物微微转头，长发与衣袂随清风轻轻飘动，光影柔和变化，电影级运镜，流畅自然的动态",
        "start_image": "i2v_anime_start.png", "end_image": "i2v_anime_end.png", "width": 432, "height": 768, "length": 33},
    ("flf2v_morph", "i2v_anime_start.png"): {
        "prompt": "镜头缓慢推进，人物从动漫画风逐渐变成写实真人，皮肤与发丝质感逐渐真实，光影从平面赛璐璐渐变为电影级真实光照，自然流畅的风格转变",
        "start_image": "i2v_anime_start.png", "end_image": "i2v_real_end.png", "width": 432, "height": 768, "length": 33},
    ("flf2v_morph", "i2v_real_end.png"): {
        "prompt": "镜头缓慢推进，人物从动漫逐渐过渡为写实真人，皮肤质感与真实光照自然浮现，发丝随风轻摆，风格平滑渐变",
        "start_image": "i2v_anime_start.png", "end_image": "i2v_real_end.png", "width": 432, "height": 768, "length": 33},
    ("flf2v_morph", "_flf2v_preview.png"): {
        "prompt": "镜头缓慢推进，人物从动漫画风逐渐变成写实真人，皮肤与发丝质感逐渐真实，光影从平面赛璐璐渐变为电影级真实光照",
        "start_image": "i2v_anime_start.png", "end_image": "i2v_real_end.png", "width": 432, "height": 768, "length": 33},
    ("flf2v_real_motion", "FLF2V-真人运镜_00001_.mp4"): {
        "prompt": "镜头缓慢推进，人物微微转头，长发和衣袂随清风飘动，自然真实的光影变化，电影级运镜，流畅自然的动态",
        "negative": "色调艳丽，过曝，静态，细节模糊不清，字幕，最差质量，低质量，动漫，卡通，3D渲染",
        "start_image": "i2v_real_start.png", "end_image": "i2v_real_end.png", "width": 432, "height": 768, "length": 33},
    ("flf2v_blank", "_flf2v_preview.png"): {
        "prompt": "镜头缓慢环绕人物，发丝与衣袂随风轻摆，光影自然流动，电影级运镜，流畅自然的动态",
        "start_image": "i2v_anime_start.png", "end_image": "i2v_anime_end.png", "width": 432, "height": 768, "length": 33},
    ("i2v_wan22_anime", "i2v_anime_start.png"): {
        "prompt": "动漫风格，二次元，2D动画，赛璐璐上色，动漫电影质感，高质量，大师之作。镜头缓慢推进，人物微微抬头，发丝和衣袖随风轻摆，灯笼光影摇曳",
        "image": "i2v_anime_start.png", "width": 704, "height": 480, "length": 49, "lora": 0.8},
    ("i2v_wan22_anime", "首尾帧动漫运镜_00001_.mp4"): {
        "prompt": "动漫风格，2D动画，赛璐璐上色，镜头缓慢推进，人物微微转头，长发和衣袂随风飘动，背景云层缓慢流动，光影柔和变化",
        "image": "i2v_anime_start.png", "width": 704, "height": 480, "length": 49, "lora": 0.8},
    ("i2v_wan22_real", "i2v_real_end.png"): {
        "prompt": "masterpiece, best quality, photorealistic, cinematic lighting, 镜头缓慢推进，人物微微转头，发丝随风轻摆，光影自然流动",
        "image": "i2v_real_start.png", "width": 704, "height": 480, "length": 49},
    ("i2v_wan22_real", "FLF2V-真人运镜_00001_.mp4"): {
        "prompt": "masterpiece, photorealistic, 镜头缓慢推进，人物微微转头，长发和衣袂随清风飘动，自然真实的光影变化，电影级运镜",
        "image": "i2v_real_start.png", "width": 704, "height": 480, "length": 49},
    ("i2v_wan22_continue", "cnfinal_Z-Image-Turbo_00006_.png"): {
        "prompt": "A 段：镜头缓慢推进，人物抬眼望向远处，衣袂随风轻摆；B 段接续同一人物与场景，动作自然延续",
        "image": "shot001_start.png", "width": 1024, "height": 576, "length": 81},
}

SAMPLE_BASE = {"output": OUTPUT_DIR, "workspace": WORKSPACE, "input": INPUT_DIR}

def sample_url(src, rel):
    return "/file/sample/" + urllib.parse.quote(src) + "/" + \
           "/".join(urllib.parse.quote(s) for s in rel.replace("\\", "/").split("/"))

def build_samples():
    rmap = {r["id"]: r for r in RECIPES}
    by_recipe = {}
    for rid, arr in SAMPLE_MAP.items():
        r = rmap.get(rid, {})
        allowed = set(r.get("fields", {}).keys()) | {"negative", "image", "ref_image", "start_image", "end_image"}
        out = []
        for src, rel, cap, exact in arr:
            p = os.path.join(SAMPLE_BASE[src], *rel.replace("\\", "/").split("/"))
            if os.path.isfile(p):
                merged = {**r.get("defaults", {}), **SAMPLE_FIELDS.get((rid, rel), {})}
                fields = {k: v for k, v in merged.items() if k in allowed}
                out.append({"url": sample_url(src, rel), "name": os.path.basename(rel),
                            "caption": cap, "exact": exact, "recipe": rid, "fields": fields,
                            "kind": "video" if rel.lower().endswith((".mp4", ".webm")) else "image"})
        by_recipe[rid] = out
    for r in RECIPES:
        if r.get("i2i_from") and not by_recipe.get(r["id"]):
            by_recipe[r["id"]] = by_recipe.get(r["i2i_from"], [])
    by_group = {}
    for g in GROUPS:
        seen, items = set(), []
        for rid in g["recipes"]:
            for s in by_recipe.get(rid, []):
                if s["url"] not in seen:
                    seen.add(s["url"]); items.append(s)
        by_group[g["id"]] = items
    return {"by_recipe": by_recipe, "by_group": by_group}

CATEGORIES = [
    {"id": "t2i",   "name": "文生图",       "sub": "文字 → 图片",     "icon": "image"},
    {"id": "i2i",   "name": "图生图",       "sub": "图片 → 改风格",   "icon": "swap"},
    {"id": "upscale", "name": "优化 / 放大", "sub": "放大超分 · 手 / 眼睛 / 身体优化 · 尺寸调整", "icon": "zoom"},
    {"id": "i2v",   "name": "图生视频",     "sub": "首帧图 → 视频",   "icon": "play"},
    {"id": "flf2v", "name": "首尾帧视频",   "sub": "首帧+尾帧 → 视频", "icon": "film"},
    {"id": "t2v",   "name": "文生视频",     "sub": "文字 → 视频",     "icon": "spark"},
    {"id": "v2v",   "name": "视频生成视频", "sub": "视频 → 改视频",   "icon": "layers"},
    {"id": "extra", "name": "控图 / 扩展",  "sub": "姿态·深度·线稿",  "icon": "sliders"},
]

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
# 连接配置：ComfyUI 地址可切换（本机 / 局域网 / 远程），配置与同步缓存落盘
# ---------------------------------------------------------------------------
SETTINGS_FILE = os.path.join(HERE, "settings.json")
SYNC_CACHE_FILE = os.path.join(HERE, "sync_cache.json")
TPL_CACHE_DIR = os.path.join(HERE, "wf_cache")
BUNDLED_WF_DIR = os.path.join(HERE, "wf_templates")
DEFAULT_COMFY = "http://127.0.0.1:8188"
COMFY_SCHEME = "http"
COMFY_BASE_PATH = ""
WS_GEN = 0
_WS_LOCK = threading.Lock()

def _norm_comfy_url(u):
    u = (u or "").strip().rstrip("/")
    if not u: return ""
    if "://" not in u: u = "http://" + u
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname: return ""
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), "", "", ""))

def _apply_comfy_url(u):
    global COMFY, COMFY_HOST, COMFY_PORT, COMFY_SCHEME, COMFY_BASE_PATH, WS_STARTED, WS_GEN
    u = _norm_comfy_url(u) or DEFAULT_COMFY
    p = urllib.parse.urlparse(u)
    COMFY = u
    COMFY_SCHEME = p.scheme
    COMFY_HOST = p.hostname or "127.0.0.1"
    COMFY_PORT = p.port or (443 if p.scheme == "https" else 80)
    COMFY_BASE_PATH = p.path.rstrip("/")
    with _WS_LOCK:
        WS_GEN += 1
        WS_STARTED = False

def load_settings():
    try:
        d = json.load(open(SETTINGS_FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def save_settings(d):
    tmp = SETTINGS_FILE + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, SETTINGS_FILE)

def init_comfy_settings():
    _apply_comfy_url(load_settings().get("comfy_url") or DEFAULT_COMFY)

# 地址库：settings.json -> comfy_urls = [{"url": "...", "name": "备注名"}]
def _url_default_name(u):
    p = urllib.parse.urlparse(u)
    host = p.hostname or u
    port = p.port or (443 if p.scheme == "https" else 80)
    label = ("本机" if host in ("127.0.0.1", "localhost", "::1", "0.0.0.0") else host) + ":" + str(port)
    path = (p.path or "").strip("/")
    if path: label += "/" + path
    return label[:40]

def _norm_url_entry(it):
    if isinstance(it, str):
        nu = _norm_comfy_url(it); name = ""
    elif isinstance(it, dict):
        nu = _norm_comfy_url(it.get("url") or ""); name = str(it.get("name") or "").strip()
    else:
        return None
    if not nu: return None
    return {"url": nu, "name": (name or _url_default_name(nu))[:40]}

def load_url_book():
    st = load_settings()
    raw = st.get("comfy_urls")
    book, seen = [], set()
    def add(u, name=""):
        ent = _norm_url_entry({"url": u, "name": name})
        if not ent or ent["url"] in seen: return
        seen.add(ent["url"]); book.append(ent)
    if isinstance(raw, list):
        for it in raw:
            e = _norm_url_entry(it)
            if e and e["url"] not in seen:
                seen.add(e["url"]); book.append(e)
    add(DEFAULT_COMFY, "本机（默认）")
    cur = _norm_comfy_url(st.get("comfy_url") or COMFY)
    if cur: add(cur)
    return book

def save_url_book(book, current=None):
    st = load_settings()
    st["comfy_urls"] = book
    if current: st["comfy_url"] = current
    save_settings(st)

_LOCAL_IP_CACHE = {"ts": 0.0, "ips": set()}


def _local_machine_ips():
    """本机所有地址（含主机名解析、Linux hostname -I 的 tailscale/内网 IP）"""
    now = time.time()
    if _LOCAL_IP_CACHE["ips"] and now - _LOCAL_IP_CACHE["ts"] < 120:
        return _LOCAL_IP_CACHE["ips"]
    ips = {"127.0.0.1", "localhost", "0.0.0.0", "::1"}
    try:
        import socket
        hn = socket.gethostname()
        for res in socket.getaddrinfo(hn, None):
            ip = str(res[4][0] or "").split("%")[0]
            if ip: ips.add(ip)
    except Exception:
        pass
    try:
        import subprocess
        out = subprocess.check_output(["hostname", "-I"], timeout=2).decode("utf-8", "ignore")
        for ip in out.split():
            if ip: ips.add(ip)
    except Exception:
        pass
    _LOCAL_IP_CACHE["ts"] = now
    _LOCAL_IP_CACHE["ips"] = ips
    return ips


def is_local_comfy():
    # 本机地址（loopback + 本机各网卡/tailscale IP）且端口 8188 且本机存在 ComfyUI 目录 → 视为本机模式
    host = COMFY_HOST or ""
    if host not in ("127.0.0.1", "localhost", "0.0.0.0", "::1"):
        if host not in _local_machine_ips():
            return False
    return COMFY_PORT == 8188 and os.path.isdir(ROOT)

# 同步缓存（避免每次页面加载都去请求 ComfyUI 的模型/工作流信息）
_CACHE_MEM = {"mtime": -1, "data": None}
def load_sync_cache(force=False):
    try:
        mt = os.path.getmtime(SYNC_CACHE_FILE)
    except OSError:
        return None
    if not force and _CACHE_MEM["mtime"] == mt and _CACHE_MEM["data"] is not None:
        return _CACHE_MEM["data"]
    try:
        d = json.load(open(SYNC_CACHE_FILE, encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("models"), dict):
            _CACHE_MEM.update(mtime=mt, data=d)
            return d
    except Exception:
        pass
    return None

def save_sync_cache(d):
    tmp = SYNC_CACHE_FILE + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, SYNC_CACHE_FILE)
    _CACHE_MEM["mtime"] = -1; _CACHE_MEM["data"] = None
    try:
        _COMBOS_CACHE["data"] = None; _COMBOS_CACHE["ts"] = 0.0
    except Exception:
        pass

def wf_template_dirs():
    if is_local_comfy():
        order = (WF_DIR, TPL_CACHE_DIR, BUNDLED_WF_DIR)
    else:
        order = (TPL_CACHE_DIR, BUNDLED_WF_DIR, WF_DIR)
    out = []
    for d in order:
        if d and os.path.isdir(d) and d not in out: out.append(d)
    return out

def wf_template_path(name):
    base = os.path.basename((name or "").replace("（图生图派生）", ""))
    if not base: return None
    for d in wf_template_dirs():
        p = os.path.join(d, base)
        if os.path.isfile(p): return p
    return None

def iter_workflow_paths():
    out = {}
    for d in wf_template_dirs():
        try: files = sorted(os.listdir(d))
        except OSError: continue
        for f in files:
            if f.endswith(".json") and not f.endswith(".api.json") and f not in out:
                p = os.path.join(d, f)
                if os.path.isfile(p): out[f] = p
    return out

def safe_wf_filename(name, default="面板生成.json"):
    """清洗工作流文件名：Windows 下 ':' 会变成 NTFS 数据流（基准文件 0 字节，前端读不到内容）"""
    name = os.path.basename(str(name or "").replace("\\", "/")).strip()
    repl = {":": "：", "/": "-", "\\": "-", "*": "_", "?": "_", '"': "'", "<": "_", ">": "_", "|": "_"}
    for k, v in repl.items(): name = name.replace(k, v)
    name = "".join(ch for ch in name if ord(ch) >= 32).strip(" .")
    if not name: name = default
    if not name.lower().endswith(".json"): name += ".json"
    return name

def safe_folder_name(name, default=""):
    """单层文件夹名清洗（用于远程 ComfyUI workflows 下的专用文件夹）"""
    s = re.sub(r'[^A-Za-z0-9_\-]+', '_', str(name or '').strip()).strip('_')[:60]
    if not s or s in (".", ".."): return default
    return s

def current_models():
    """模型清单永远来自配置台所在机器的 models 目录（实时扫描），
    与当前填的 ComfyUI 地址无关：下载到哪里，就看哪里有哪些模型。
    连别的服务器的 ComfyUI 时，对方服务器有哪些模型另存为 comfy_models 供上传对比。"""
    return scan_models()

def human_size(p):
    try:
        s = os.path.getsize(p)
    except OSError:
        return "—"
    for u in ("B", "KB", "MB", "GB"):
        if s < 1024: return f"{s:.0f} {u}" if u == "B" else f"{s:.1f} {u}"
        s /= 1024
    return f"{s:.1f} TB"

def comfy_get(path, timeout=4):
    with urllib.request.urlopen(COMFY + path, timeout=timeout) as r:
        return json.loads(r.read())

def comfy_post_raw(path, payload, timeout=30):
    """POST 到 ComfyUI，允许空响应体（/interrupt、/queue 返回 200 空体）"""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(COMFY + path, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def comfy_post(path, payload, timeout=30):
    txt = comfy_post_raw(path, payload, timeout)
    return json.loads(txt) if txt.strip() else {}

def _gb(n):
    try:
        return round(float(n) / 1073741824.0, 2)
    except Exception:
        return 0.0

def _short_gpu(name):
    s = str(name or "GPU")
    s = re.sub(r"^(?:cuda|cpu|mps|hip|xpu):\d+\s*", "", s)
    s = s.split(" : ")[0].strip()
    return s or "GPU"

def comfy_status(timeout=5):
    """从 /system_stats 提取完整的 GPU / 显存 / 内存信息，供页面展示与一键复制"""
    try:
        stats = comfy_get("/system_stats", timeout)
        sysinfo = stats.get("system") or {}
        raw_devs = stats.get("devices") or []
        devs = []
        for d in raw_devs:
            vt = int(d.get("vram_total") or 0)
            vf = int(d.get("vram_free") or 0)
            tvt = int(d.get("torch_vram_total") or 0)
            tvf = int(d.get("torch_vram_free") or 0)
            devs.append({
                "name": d.get("name", "GPU"), "short": _short_gpu(d.get("name")),
                "type": d.get("type", ""), "index": d.get("index", 0),
                "vram_total": vt, "vram_free": vf, "vram_used": max(0, vt - vf),
                "vram_total_gb": _gb(vt), "vram_free_gb": _gb(vf), "vram_used_gb": _gb(max(0, vt - vf)),
                "torch_vram_total": tvt, "torch_vram_free": tvf,
                "torch_vram_total_gb": _gb(tvt), "torch_vram_free_gb": _gb(tvf),
            })
        rt = int(sysinfo.get("ram_total") or 0)
        rf = int(sysinfo.get("ram_free") or 0)
        ru = max(0, rt - rf)
        d0 = devs[0] if devs else {}
        gpu = d0.get("short", "GPU")
        lines = [
            "ComfyUI 地址: " + COMFY,
            "状态: 已连接",
            "GPU: " + (d0.get("name") or "未知"),
            "GPU 数量: %d" % len(devs),
            "显存(总/空闲/已用): %.2f GB / %.2f GB / %.2f GB" % (d0.get("vram_total_gb", 0), d0.get("vram_free_gb", 0), d0.get("vram_used_gb", 0)),
            "内存(总/空闲/已用): %.2f GB / %.2f GB / %.2f GB" % (_gb(rt), _gb(rf), _gb(ru)),
            "ComfyUI 版本: " + str(sysinfo.get("comfyui_version") or ""),
            "Python: " + str(sysinfo.get("python_version") or ""),
            "PyTorch: " + str(sysinfo.get("pytorch_version") or ""),
            "系统: " + str(sysinfo.get("os") or ""),
        ]
        for i, d in enumerate(devs[1:], 1):
            lines.append("GPU #%d: %s | 显存 %.2f/%.2f GB (空闲 %.2f GB)" % (
                i + 1, d["short"], d["vram_used_gb"], d["vram_total_gb"], d["vram_free_gb"]))
        return {
            "online": True, "device": d0.get("name") or "GPU", "gpu": gpu,
            "comfy_url": COMFY, "gpu_count": len(devs), "devices": devs,
            "ram_total": rt, "ram_free": rf, "ram_used": ru,
            "ram_total_gb": _gb(rt), "ram_free_gb": _gb(rf), "ram_used_gb": _gb(ru),
            "comfyui_version": sysinfo.get("comfyui_version", ""),
            "python_version": sysinfo.get("python_version", ""),
            "pytorch_version": sysinfo.get("pytorch_version", ""),
            "os": sysinfo.get("os", ""),
            "short": "%s · 显存 %.1f/%.1fG · 内存 %.1f/%.1fG" % (
                gpu, d0.get("vram_used_gb", 0), d0.get("vram_total_gb", 0), _gb(ru), _gb(rt)),
            "summary": "\n".join(lines),
        }
    except Exception as ex:
        return {"online": False, "device": None, "gpu": None, "comfy_url": COMFY,
                "error": str(ex), "devices": [], "short": "ComfyUI 未连接 · " + COMFY,
                "summary": "ComfyUI 地址: " + COMFY + "\n状态: 未连接\n错误: " + str(ex)}

# ---------------------------------------------------------------------------
# WebSocket 实时进度监听（纯标准库，监听 ComfyUI /ws 的 progress / executing）
# ---------------------------------------------------------------------------
NODE_LABELS = {
    "KSampler": "采样生成", "KSamplerAdvanced": "采样生成",
    "CLIPTextEncode": "编码提示词", "VAEDecode": "图像解码", "VAEEncode": "图像编码",
    "ImageScale": "缩放输入图", "LoadImage": "读取输入图",
    "WanFirstLastFrameToVideo": "构建首尾帧视频潜空间",
    "Wan22ImageToVideoLatent": "构建图生视频潜空间",
    "CreateVideo": "合成视频", "SaveVideo": "保存视频", "SaveImage": "保存图片",
    "IPAdapterAdvanced": "参考图风格控制", "IPAdapterUnifiedLoader": "加载参考图模型",
    "DetailerForEach": "手脸局部修复", "BboxDetectorSEGS": "检测人体/手部",
    "UltralyticsDetectorProvider": "加载检测模型",
    "UNETLoader": "加载主干模型", "UnetLoaderGGUF": "加载主干模型",
    "CheckpointLoaderSimple": "加载底模", "CLIPLoader": "加载文本编码器",
    "CLIPLoaderGGUF": "加载文本编码器", "VAELoader": "加载 VAE",
    "EmptyLatentImage": "初始化画布", "EmptySD3LatentImage": "初始化画布",
    "ModelSamplingAuraFlow": "配置采样器", "LoraLoader": "挂载 LoRA",
    "LoraLoaderModelOnly": "挂载 LoRA", "ComfySwitchNode": "选择转换方向",
}
PROGRESS = {}       # prompt_id -> 进度状态
NODE_TYPES = {}     # prompt_id -> {节点ID: class_type}
PROGRESS_LOCK = threading.Lock()
WS_STARTED = False

def _ws_fill(sock, buf, need):
    while len(buf) < need:
        chunk = sock.recv(65536)
        if not chunk:
            raise RuntimeError("websocket closed")
        buf += chunk
    return buf

def _ws_open():
    key = base64.b64encode(os.urandom(16)).decode()
    default_port = 443 if COMFY_SCHEME == "https" else 80
    host_hdr = COMFY_HOST + ((":" + str(COMFY_PORT)) if COMFY_PORT != default_port else "")
    ws_path = (COMFY_BASE_PATH or "") + f"/ws?clientId={CLIENT_ID}"
    req = (f"GET {ws_path} HTTP/1.1\r\n"
           f"Host: {host_hdr}\r\n"
           f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
    s = socket.create_connection((COMFY_HOST, COMFY_PORT), timeout=8)
    if COMFY_SCHEME == "https":
        import ssl
        s = ssl.create_default_context().wrap_socket(s, server_hostname=COMFY_HOST)
    s.settimeout(1.5)
    s.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    head, buf = buf.split(b"\r\n\r\n", 1)
    if b"101" not in head.split(b"\r\n")[0]:
        s.close()
        raise RuntimeError("ws handshake failed")
    return s, buf

def _handle_ws_msg(msg):
    if not isinstance(msg, dict):
        return
    t, d = msg.get("type"), msg.get("data") or {}
    pid = d.get("prompt_id")
    if not pid:
        return
    with PROGRESS_LOCK:
        st = PROGRESS.setdefault(pid, {"state": "running", "value": 0, "max": 0, "pct": 0,
                                       "node": "", "node_label": "正在启动", "started_at": time.time(),
                                       "updated_at": time.time(), "error": None})
        st["updated_at"] = time.time()
        if t == "execution_start":
            st["state"] = "running"
        elif t == "executing":
            nid = d.get("node")
            if nid:
                ctype = NODE_TYPES.get(pid, {}).get(str(nid), "")
                st["node"] = str(nid)
                st["node_label"] = NODE_LABELS.get(ctype, ctype or "准备中")
                st["value"], st["max"], st["pct"] = 0, 0, 0
            else:
                st["state"] = "finishing"
                st["node_label"] = "整理输出"
        elif t == "progress":
            v, m = d.get("value", 0), d.get("max", 0)
            st["state"] = "running"
            st["value"], st["max"] = v, m
            st["pct"] = round(100.0 * v / m) if m else 0
            if st["node_label"] in ("", "正在启动", "准备中"):
                st["node_label"] = "采样生成"
        elif t == "execution_error":
            st["state"] = "error"
            st["error"] = d.get("exception_message", "执行出错")
        elif t == "execution_interrupted":
            st["state"] = "interrupted"
            st["node_label"] = "已中断 / 清空队列"
            st["error"] = "执行已中断"
        elif t == "history":
            st["state"] = "done"
            st["pct"] = 100

def _ws_loop(gen=None):
    while gen is None or gen == WS_GEN:
        try:
            s, buf = _ws_open()
            while True:
                if gen is not None and gen != WS_GEN:
                    try: s.close()
                    except Exception: pass
                    return
                try:
                    buf = _ws_fill(s, buf, 2)
                except socket.timeout:
                    continue
                b1, b2 = buf[0], buf[1]
                opcode, masked, ln = b1 & 0x0f, bool(b2 & 0x80), b2 & 0x7f
                off = 2
                if ln == 126:
                    buf = _ws_fill(s, buf, 4)
                    ln = struct.unpack("!H", buf[2:4])[0]; off = 4
                elif ln == 127:
                    buf = _ws_fill(s, buf, 10)
                    ln = struct.unpack("!Q", buf[2:10])[0]; off = 10
                if masked:
                    buf = _ws_fill(s, buf, off + 4)
                    mask = buf[off:off + 4]; off += 4
                else:
                    mask = None
                buf = _ws_fill(s, buf, off + ln)
                payload = buf[off:off + ln]
                buf = buf[off + ln:]
                if mask:
                    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
                if opcode == 1:
                    try:
                        _handle_ws_msg(json.loads(payload.decode("utf-8")))
                    except Exception:
                        pass
                elif opcode == 9:   # ping -> pong
                    hdr = bytes([0x8a, len(payload) | 0x80])
                    m = os.urandom(4)
                    s.sendall(hdr + m + bytes(b ^ m[i % 4] for i, b in enumerate(payload)))
                elif opcode == 8:
                    raise RuntimeError("ws closed by server")
        except Exception:
            time.sleep(2)

def ensure_ws():
    global WS_STARTED
    with _WS_LOCK:
        if not WS_STARTED:
            WS_STARTED = True
            gen = WS_GEN
            threading.Thread(target=_ws_loop, args=(gen,), daemon=True).start()

def progress_of(pid, in_pending=False, in_running=False):
    with PROGRESS_LOCK:
        st = dict(PROGRESS.get(pid, {"state": "running", "value": 0, "max": 0, "pct": 0,
                                     "node": "", "node_label": "正在启动", "started_at": time.time(),
                                     "updated_at": time.time(), "error": None}))
    if in_pending:
        st["state"] = "queued"; st["pct"] = 0; st["node_label"] = "排队中"
    elif in_running and st["state"] == "queued":
        st["state"] = "running"
    st["elapsed"] = round(time.time() - st.get("started_at", time.time()), 1)
    return st

# ---------------------------------------------------------------------------
# ComfyUI 队列使用情况与一键清空（中断运行中 + 清除等待中）
# ---------------------------------------------------------------------------
def comfy_queue(timeout=5):
    """读取 ComfyUI /queue，返回运行中 / 等待中的任务数与简要状态"""
    try:
        q = comfy_get("/queue", timeout)
        def _row(item, state):
            if not isinstance(item, list) or len(item) < 2:
                return None
            pid = str(item[1])
            prompt = item[2] if len(item) > 2 and isinstance(item[2], dict) else {}
            extra = item[3] if len(item) > 3 and isinstance(item[3], dict) else {}
            with PROGRESS_LOCK:
                p = dict(PROGRESS.get(pid) or {})
            started = p.get("started_at")
            return {
                "prompt_id": pid, "state": state,
                "number": item[0] if len(item) > 0 else None,
                "node_count": sum(1 for v in prompt.values() if isinstance(v, dict)),
                "pct": p.get("pct", 0) or 0,
                "node_label": p.get("node_label") or ("执行中" if state == "running" else "待执行"),
                "elapsed": round(time.time() - started, 1) if started else 0,
                "workflow": str(extra.get("workflow") or extra.get("name") or ""),
            }
        running = [r for r in (_row(x, "running") for x in (q.get("queue_running") or [])) if r]
        pending = [r for r in (_row(x, "pending") for x in (q.get("queue_pending") or [])) if r]
        return {
            "online": True, "running": running, "pending": pending,
            "running_count": len(running), "pending_count": len(pending),
            "total": len(running) + len(pending),
        }
    except Exception as ex:
        return {"online": False, "running": [], "pending": [],
                "running_count": 0, "pending_count": 0, "total": 0, "error": str(ex)}

def clear_comfy_queue():
    """清空 ComfyUI 正在运行与等待中的全部队列项（卡住 / 不想执行 / 想重跑）"""
    before = comfy_queue()
    if not before.get("online"):
        return {"ok": False, "error": before.get("error") or "ComfyUI 未连接",
                "before": before, "after": before}
    pids = [x["prompt_id"] for x in (before.get("running") or []) + (before.get("pending") or [])]
    steps, errs = [], []
    # 1) 先清掉全部等待任务，避免中断当前任务后 ComfyUI 自动继续下一条
    # 2) 再全局中断当前执行（兼容旧版 ComfyUI，无需 prompt_id 参数）
    # 3) 最后按 prompt_id 删除可能残留在运行队列中的条目
    for name, path, payload in ([("clear_pending", "/queue", {"clear": True}),
                                ("interrupt", "/interrupt", {}),
                                ("delete_ids", "/queue", {"delete": pids})] if pids else
                               [("clear_pending", "/queue", {"clear": True})]):
        try:
            comfy_post_raw(path, payload, 10)
            steps.append(name)
        except Exception as ex:
            errs.append("%s: %s" % (name, ex))
    with PROGRESS_LOCK:
        for pid in pids:
            s = PROGRESS.get(pid)
            if s and s.get("state") not in ("done", "error", "cancelled", "interrupted"):
                s["state"] = "interrupted"
                s["node_label"] = "已手动清空队列"
                s["updated_at"] = time.time()
    # 给 ComfyUI 一点时间退出当前采样并弹出运行项
    after = comfy_queue()
    if after.get("running_count"):
        for _ in range(3):
            time.sleep(0.4)
            after = comfy_queue()
            if not after.get("running_count"):
                break
    return {"ok": not errs and after.get("pending_count", 0) == 0,
            "cleared": len(pids), "steps": steps, "errors": errs,
            "before": {"running_count": before["running_count"], "pending_count": before["pending_count"]},
            "after": after}

# ---------------------------------------------------------------------------
# 提示词库（按风格保存 / 选择）
# ---------------------------------------------------------------------------
DEFAULT_STYLES = ["古风写实", "写实人像", "二次元动漫", "国风水墨",
                  "真人转动漫", "动漫转真人", "视频运镜", "自定义"]
RECIPE_STYLE = {
    "zimage_gufeng": "古风写实", "majicmix_real": "写实人像",
    "illu_detail": "二次元动漫", "yoake_anime": "二次元动漫",
    "guofeng3_ref": "国风水墨", "sd15_quick": "写实人像",
    "i2i_real2anime": "真人转动漫", "i2i_anime2real": "动漫转真人",
    "i2i_switch": "真人转动漫",
}

def norm_prompt_images(images):
    out = []
    if not isinstance(images, list):
        return out
    for im in images[:30]:
        if not isinstance(im, dict):
            continue
        url = str(im.get("url") or "")
        if not url.startswith("/file/"):
            continue
        kind = "video" if (im.get("kind") == "video" or url.lower().endswith((".mp4", ".webm"))) else "image"
        out.append({"url": url, "name": str(im.get("name") or ""),
                    "kind": kind, "time": str(im.get("time") or time.strftime("%Y-%m-%d %H:%M"))})
    return out

def load_prompts():
    if os.path.isfile(PROMPT_FILE):
        try:
            d = json.load(open(PROMPT_FILE, encoding="utf-8"))
            items = d.get("items") or []
            for x in items:
                if not isinstance(x.get("images"), list):
                    x["images"] = []
            return {"styles": d.get("styles") or list(DEFAULT_STYLES), "items": items}
        except Exception:
            pass
    return {"styles": list(DEFAULT_STYLES), "items": []}

def save_prompts(data):
    tmp = PROMPT_FILE + ".tmp"
    json.dump(data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, PROMPT_FILE)

def scan_models():
    """扫描本机（配置台所在服务器）models 目录：以界面上配置的 ComfyUI 项目位置 / models 目录为准"""
    result = {}
    base_models = dl_models_root()
    for d in MODEL_DIRS:
        folder = os.path.join(base_models, d)
        items = []
        if os.path.isdir(folder):
            for root, _, files in os.walk(folder):
                for f in sorted(files):
                    if f.lower().endswith((".safetensors", ".gguf", ".pth", ".pt", ".ckpt")):
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, folder).replace("\\", "/")
                        png_rel = os.path.splitext(rel)[0] + ".png"
                        png_full = os.path.join(folder, *png_rel.split("/"))
                        items.append({
                            "name": rel, "dir": d, "size": human_size(full),
                            "preview": ("/file/model/" + urllib.parse.quote(d) + "/" +
                                        "/".join(urllib.parse.quote(s) for s in png_rel.split("/")))
                                       if os.path.isfile(png_full) else None,
                        })
            items.sort(key=lambda x: x["name"])
        result[d] = items
    return result

_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_VID_EXTS = VIDEO_EXTS

def _vid_dir_files(base_dir, recursive=True, limit=300):
    """扫描视频目录：返回 [(相对路径, mtime)]，按修改时间倒序"""
    out = []
    if not base_dir or not os.path.isdir(base_dir): return out
    try:
        if recursive:
            for root, dirs, files in os.walk(base_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".") and not d.startswith("_")]
                for f in files:
                    if not f.lower().endswith(_VID_EXTS): continue
                    fp = os.path.join(root, f)
                    try: out.append((os.path.relpath(fp, base_dir).replace("\\", "/"), os.path.getmtime(fp)))
                    except Exception: pass
        else:
            for f in os.listdir(base_dir):
                if not f.lower().endswith(_VID_EXTS): continue
                fp = os.path.join(base_dir, f)
                if os.path.isfile(fp):
                    try: out.append((f, os.path.getmtime(fp)))
                    except Exception: pass
        out.sort(key=lambda x: x[1], reverse=True)
        return out[:limit]
    except Exception:
        return out

def _img_dir_files(base_dir, recursive=True, limit=300):
    """扫描图片目录：返回 [(相对路径, mtime)]，按修改时间倒序（最近生成/修改的在前）"""
    out = []
    if not base_dir or not os.path.isdir(base_dir): return out
    try:
        if recursive:
            for root, dirs, files in os.walk(base_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".") and not d.startswith("_")]
                for f in files:
                    if not f.lower().endswith(_IMG_EXTS): continue
                    fp = os.path.join(root, f)
                    try: mt = os.path.getmtime(fp)
                    except OSError: mt = 0.0
                    out.append((os.path.relpath(fp, base_dir).replace("\\", "/"), mt))
        else:
            for f in os.listdir(base_dir):
                fp = os.path.join(base_dir, f)
                if os.path.isfile(fp) and f.lower().endswith(_IMG_EXTS):
                    try: mt = os.path.getmtime(fp)
                    except OSError: mt = 0.0
                    out.append((f, mt))
    except Exception:
        pass
    out.sort(key=lambda x: (-x[1], x[0].lower()))
    return out[:limit]

def _history_output_images(limit=60):
    """从生成记录里收集图片输出（远端 ComfyUI 没有列目录接口时，用最近生成的输出图作为 output 目录候选）"""
    seen, out = set(), []
    try:
        hd = json.load(open(HISTORY_FILE, encoding="utf-8"))
        items = hd.get("items") if isinstance(hd, dict) else hd
        items = items if isinstance(items, list) else []
    except Exception:
        items = []
    for it in items:
        if not isinstance(it, dict): continue
        for o in (it.get("outputs") or []):
            if not isinstance(o, dict): continue
            if o.get("kind") == "video": continue
            nm = str(o.get("name") or "").replace("\\", "/")
            url = str(o.get("url") or "")
            if not url.startswith("/api/view"): continue   # 只收远端 ComfyUI 的输出（本机输出不在远端 output 目录里）
            rel = nm
            try:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                fn = (q.get("filename") or [""])[0]
                sub = (q.get("subfolder") or [""])[0]
                if fn: rel = (sub + "/" + fn) if sub else fn
            except Exception:
                pass
            if not rel or not rel.lower().endswith(_IMG_EXTS): continue
            if rel in seen: continue
            seen.add(rel); out.append(rel)
            if len(out) >= limit: return out
    return out

def _history_output_videos(limit=60):
    """从生成记录里收集视频输出（远端没有列目录接口时，用最近生成的视频作为 output 候选）"""
    seen, out = set(), []
    try:
        hd = json.load(open(HISTORY_FILE, encoding="utf-8"))
        items = hd.get("items") if isinstance(hd, dict) else hd
        items = items if isinstance(items, list) else []
    except Exception:
        items = []
    for it in items:
        if not isinstance(it, dict): continue
        for o in (it.get("outputs") or []):
            if not isinstance(o, dict): continue
            nm = str(o.get("name") or "").replace("\\", "/")
            url = str(o.get("url") or "")
            if not url.startswith("/api/view"): continue
            rel = nm
            try:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                fn = (q.get("filename") or [""])[0]
                sub = (q.get("subfolder") or [""])[0]
                if fn: rel = (sub + "/" + fn) if sub else fn
            except Exception:
                pass
            if not rel or not rel.lower().endswith(_VID_EXTS): continue
            if rel in seen: continue
            seen.add(rel); out.append(rel)
            if len(out) >= limit: return out
    return out

def list_inputs():
    """图片输入下拉候选：输入目录 input + 输出目录 output。
    输出目录的文件带 ' [output]' 注解（如 'a.png [output]'）：ComfyUI 的 LoadImage 支持这种注解，
    会直接从 output 目录读取，不用手动复制到 input。每项返回 {name, dir, value, url}。"""
    items = []
    if is_local_comfy():
        def qurl(kind, rel):
            return "/file/" + kind + "/" + "/".join(urllib.parse.quote(s) for s in rel.split("/"))
        ins = _img_dir_files(INPUT_DIR, recursive=True, limit=400)
        ins.sort(key=lambda x: x[0].lower())
        for rel, _mt in ins:
            items.append({"name": rel, "dir": "input", "value": rel, "url": qurl("input", rel)})
        for rel, _mt in _img_dir_files(OUTPUT_DIR, recursive=True, limit=300):
            items.append({"name": rel, "dir": "output", "value": rel + " [output]", "url": qurl("output", rel)})
        return items
    # 远程 ComfyUI：LoadImage 下拉选项（输入目录；新版也可能直接带 "[output]" 标注的输出文件）
    try:
        oi = comfy_get("/object_info/LoadImage", 8)
        opts = (((oi.get("LoadImage") or {}).get("input") or {}).get("required") or {}).get("image") or []
        names = opts[0] if opts and isinstance(opts[0], list) else []
        seen_in, seen_out = set(), set()
        def view_url(rel, typ):
            seg = rel.split("/"); fn = seg[-1]; sub = "/".join(seg[:-1])
            return "/api/view?" + urllib.parse.urlencode({"filename": fn, "subfolder": sub, "type": typ})
        for n in names:
            if not isinstance(n, str): continue
            if n.endswith(" [output]") and n[:-9].lower().endswith(_IMG_EXTS):
                rel = n[:-9]
                if rel in seen_out: continue
                seen_out.add(rel)
                items.append({"name": rel, "dir": "output", "value": n, "url": view_url(rel, "output")})
            else:
                base = n.split(" [")[0]
                if not base.lower().endswith(_IMG_EXTS) or base in seen_in: continue
                seen_in.add(base)
                items.append({"name": base, "dir": "input", "value": base, "url": view_url(base, "input")})
        # 远端 output 目录没有可用的列目录接口（/api/assets 默认关闭）→ 用生成记录里的输出图补充（最近的在前）
        for rel in _history_output_images(60):
            if rel in seen_out: continue
            seen_out.add(rel)
            items.append({"name": rel, "dir": "output", "value": rel + " [output]", "url": view_url(rel, "output")})
        # 本机项目 output 目录的图片：远程模式下选中时会上传到远端 input 目录（/api/output_as_input）
        for rel, _mt in _img_dir_files(OUTPUT_DIR, recursive=True, limit=300):
            items.append({"name": rel, "dir": "local_output", "value": "localout::" + rel,
                          "url": "/file/output/" + "/".join(urllib.parse.quote(s) for s in rel.split("/"))})
    except Exception:
        pass
    return items

def list_video_inputs():
    """视频素材候选：input + output 目录，供画布「导入视频」节点直接选择"""
    items = []
    if is_local_comfy():
        def qurl(kind, rel):
            return "/file/" + kind + "/" + "/".join(urllib.parse.quote(s) for s in rel.split("/"))
        for rel, _mt in sorted(_vid_dir_files(INPUT_DIR, True, 300), key=lambda x: x[0].lower()):
            items.append({"name": rel, "dir": "input", "value": rel, "url": qurl("input", rel)})
        for rel, _mt in _vid_dir_files(OUTPUT_DIR, True, 300):
            items.append({"name": rel, "dir": "output", "value": rel + " [output]", "url": qurl("output", rel)})
        return items
    seen_in, seen_out = set(), set()
    def view_url(rel, typ):
        seg = rel.split("/"); fn = seg[-1]; sub = "/".join(seg[:-1])
        return "/api/view?" + urllib.parse.urlencode({"filename": fn, "subfolder": sub, "type": typ})
    try:
        for node_type in ("LoadVideo", "VHS_LoadVideo"):
            oi = comfy_get("/object_info/" + node_type, 6)
            spec = (((oi.get(node_type) or {}).get("input") or {}).get("required") or {})
            for key in ("video", "file", "video_file"):
                opts = spec.get(key) or []
                if len(opts) > 1 and isinstance(opts[1], dict) and isinstance(opts[1].get("options"), list):
                    names = opts[1]["options"]
                elif opts and isinstance(opts[0], dict) and isinstance(opts[0].get("options"), list):
                    names = opts[0]["options"]
                elif opts and isinstance(opts[0], list):
                    names = opts[0]
                else:
                    names = []
                for n in names:
                    if not isinstance(n, str): continue
                    if n.endswith(" [output]"):
                        rel = n[:-9].replace("\\", "/")
                        if rel.lower().endswith(_VID_EXTS) and rel not in seen_out:
                            seen_out.add(rel)
                            items.append({"name": rel, "dir": "output", "value": n, "url": view_url(rel, "output")})
                    else:
                        rel = n.split(" [")[0].replace("\\", "/")
                        if rel.lower().endswith(_VID_EXTS) and rel not in seen_in:
                            seen_in.add(rel)
                            items.append({"name": rel, "dir": "input", "value": rel, "url": view_url(rel, "input")})
    except Exception:
        pass
    for rel in _history_output_videos(60):
        if rel in seen_out: continue
        seen_out.add(rel)
        items.append({"name": rel, "dir": "output", "value": rel + " [output]", "url": view_url(rel, "output")})
    for rel, _mt in _vid_dir_files(OUTPUT_DIR, True, 150):
        if rel in seen_out: continue
        seen_out.add(rel)
        items.append({"name": rel, "dir": "local_output", "value": "localout::" + rel,
                      "url": "/file/output/" + "/".join(urllib.parse.quote(s) for s in rel.split("/"))})
    return items

def output_as_input(body):
    """从「本机项目 output 目录」选一张图作为输入图片：
    本机 ComfyUI → 返回带 [output] 注解的文件名（LoadImage 直接读 output，不复制文件）；
    远程 ComfyUI → 把这张图上传到远端 input 目录，返回上传后的文件名（纯文件名）。
    返回 {ok, value, name, copied, url} 或 {ok:False, error}"""
    rel = str((body or {}).get("rel") or "").replace("\\", "/").strip().lstrip("/")
    if not rel or ".." in rel.split("/"):
        return {"ok": False, "error": "文件名不合法"}
    if not rel.lower().endswith(_IMG_EXTS):
        return {"ok": False, "error": "不是图片文件"}
    fp = safe_join(OUTPUT_DIR, rel)
    if not fp or not os.path.isfile(fp):
        return {"ok": False, "error": "本机 output 目录里找不到该图片：" + rel}
    qrel = "/".join(urllib.parse.quote(s) for s in rel.split("/"))
    if is_local_comfy():
        return {"ok": True, "value": rel + " [output]", "name": rel, "copied": False,
                "url": "/file/output/" + qrel}
    base = os.path.basename(rel)
    try:
        data = open(fp, "rb").read()
        upload_image_to_remote(base, data)
    except Exception as ex:
        return {"ok": False, "error": "上传到远端 ComfyUI 失败：" + str(ex)[:150]}
    return {"ok": True, "value": base, "name": base, "copied": True,
            "url": "/api/view?" + urllib.parse.urlencode({"filename": base, "type": "input"})}

def build_api(wf):
    """把 ComfyUI 界面格式工作流转成 API prompt；返回 (api, node_key_index, warnings)"""
    nodes = {n["id"]: n for n in wf.get("nodes", [])}
    # links 可能是扁平列表，也可能是嵌套（部分导出会变成一层 list-of-lists）
    links = wf.get("links", []) or []
    flat = []
    for l in links:
        if isinstance(l, list) and l and isinstance(l[0], list):
            flat.extend(l)
        else:
            flat.append(l)
    linkmap = {l[0]: (l[1], l[2]) for l in flat
               if isinstance(l, list) and len(l) >= 3 and isinstance(l[0], (int, float))}
    # 链接方向：id -> 目标节点/端口（用于回填上游，node["inputs"] 里 link 可能为空）
    link_to = {l[0]: (l[3], l[4]) for l in flat
               if isinstance(l, list) and len(l) >= 5 and isinstance(l[0], (int, float))}

    # type#idx 稳定索引
    ordered = sorted(nodes.values(), key=lambda n: int(n["id"]))
    seen = {}
    key_to_nid = {}
    for n in ordered:
        t = n["type"]
        k = f"{t}#{seen.get(t, 0)}"
        seen[t] = seen.get(t, 0) + 1
        key_to_nid[k] = str(n["id"])

    api = {}
    warnings = []
    for nid, n in nodes.items():
        t = n["type"]
        if t in SKIP_TYPES:
            continue
        e = {"class_type": t, "inputs": {}}
        # 连线输入：端口名即 API 输入名
        for i in n.get("inputs", []):
            lid = i.get("link")
            if lid is not None and lid in linkmap:
                src = linkmap[lid]
                e["inputs"][i["name"]] = [str(src[0]), src[1]]
            elif i.get("name") in ("model", "clip", "vae", "positive", "negative", "latent_image"):
                # 兜底：半成品节点的 inputs[].link 为空，但 links 表里有指向该节点的记录。
                # 注意：部分工作流的 links 行是 [id, src, src_port, dst, dst_port, TYPE]（第4位是端口序号），
                # 不能按端口名匹配——改为「指向该节点且端口序号与 inputs 顺序一致」来对应。
                iname = i["name"]
                pos = [x.get("name") for x in n.get("inputs", [])].index(iname)
                for l in flat:
                    if not (isinstance(l, list) and len(l) >= 5 and int(l[3]) == int(nid)): continue
                    dst_port = l[4]
                    if isinstance(dst_port, int) and dst_port == pos:
                        e["inputs"][iname] = [str(l[1]), l[2]]; break
                    if isinstance(dst_port, str) and dst_port == iname:
                        e["inputs"][iname] = [str(l[1]), l[2]]; break
        # widget 输入
        names = WIDGET_MAP.get(t)
        wv = n.get("widgets_values", [])
        if names is None:
            warnings.append(f"未知节点 {t}，已跳过其 widget 参数")
        elif isinstance(wv, list):
            wi = 0
            for nm in names:
                if nm is None:
                    if wi < len(wv): wi += 1
                    continue
                if wi < len(wv):
                    e["inputs"][nm] = wv[wi]
                    wi += 1
        api[str(nid)] = e
    return api, key_to_nid, warnings

# ---------------------------------------------------------------------------
# config 目录里的自备 / 复制来的 JSON 工作流（user/default/workflows）
# 列出来 → 界面展示 → 一键转成 API prompt 并运行
# ---------------------------------------------------------------------------
OBJ_INFO_FILE = os.path.join(HERE, "object_info_cache.json")
OBJ_INFO_TTL = 300
_OBJ_INFO = {"url": "", "ts": 0.0, "data": None}
_OBJ_INFO_LOCK = threading.Lock()

def get_object_info(force=False, timeout=30):
    """读取所连 ComfyUI 的 /object_info（所有节点及输入定义）。
    用于把别人分享的任意界面工作流转成 API prompt（支持自定义节点）。
    取不到时回退到上次缓存（内存 / object_info_cache.json）。"""
    with _OBJ_INFO_LOCK:
        if (not force and _OBJ_INFO["data"] is not None and _OBJ_INFO["url"] == COMFY
                and time.time() - _OBJ_INFO["ts"] < OBJ_INFO_TTL):
            return _OBJ_INFO["data"]
    data = None
    try:
        data = comfy_get("/object_info", timeout)
    except Exception:
        data = None
    if isinstance(data, dict) and data:
        with _OBJ_INFO_LOCK:
            _OBJ_INFO.update(url=COMFY, ts=time.time(), data=data)
        try:
            tmp = OBJ_INFO_FILE + ".tmp"
            json.dump({"url": COMFY, "ts": time.time()}, open(tmp, "w", encoding="utf-8"))
            # 单独存 data，避免大对象重复序列化到同一个文件
            os.replace(tmp, OBJ_INFO_FILE + ".meta")
            tmp2 = OBJ_INFO_FILE + ".tmp2"
            json.dump(data, open(tmp2, "w", encoding="utf-8"), ensure_ascii=False)
            os.replace(tmp2, OBJ_INFO_FILE)
        except Exception:
            pass
        return data
    with _OBJ_INFO_LOCK:
        if _OBJ_INFO["data"] is not None:
            return _OBJ_INFO["data"]
    try:
        cached = json.load(open(OBJ_INFO_FILE, encoding="utf-8"))
        if isinstance(cached, dict) and cached:
            with _OBJ_INFO_LOCK:
                _OBJ_INFO.update(url="", ts=0.0, data=cached)
            return cached
    except Exception:
        pass
    return None

_LINK_ONLY_NATIVE = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
_WIDGET_KIND_EXTRA = {"COMFY_DYNAMICCOMBO_V3", "COMFY_MATCHTYPE_V3"}
_SKIP_NODE_TYPES = {"MarkdownNote", "Note", "Reroute", "PrimitiveNode", "Label (rgthree)",
                    "Reroute (rgthree)", "Fast Groups Bypasser (rgthree)", "Fast Groups Muter (rgthree)",
                    "Note (rgthree)", "Note Plus (mtb)", "Note Plus"}

def _ui_link_list(wf):
    links = wf.get("links", []) or []
    flat = []
    for l in links:
        if isinstance(l, list) and l and isinstance(l[0], list):
            flat.extend(l)
        elif isinstance(l, dict) and "id" in l:
            flat.append([l.get("id"), l.get("origin_id"), l.get("origin_slot"),
                         l.get("target_id"), l.get("target_slot"), l.get("type")])
        else:
            flat.append(l)
    return flat

def _obj_input_specs(info):
    """object_info 里某节点的输入定义，按前端创建控件的顺序（required → optional）：
    返回 [(name, kind, opts)]"""
    inp = info.get("input") or {}
    order = info.get("input_order") or {}
    out = []
    for sec in ("required", "optional"):
        d = inp.get(sec) or {}
        if not isinstance(d, dict): continue
        names = order.get(sec) or list(d.keys())
        for nm in names:
            if nm not in d: continue
            spec = d[nm]
            if not isinstance(spec, (list, tuple)) or not spec: continue
            kind = spec[0]
            opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            out.append((nm, kind, opts))
    return out

def _widget_plan(info, node_type):
    """widgets_values 每一项对应的输入名；None 表示占位控制值（WIDGET_MAP 里的 None）。
    ctrl=True 表示该值后面可能紧跟一个 control_after_generate 控件值需要跳过。
    返回 None 表示节点类型未知、无法按定义对应。"""
    if info:
        out = []
        for nm, kind, opts in _obj_input_specs(info):
            if opts.get("forceInput"): continue
            is_widget = isinstance(kind, list) or kind in _LINK_ONLY_NATIVE or kind in _WIDGET_KIND_EXTRA
            if not is_widget: continue
            ctrl = bool(opts.get("control_after_generate")) or (kind == "INT" and nm in ("seed", "noise_seed"))
            out.append((nm, ctrl))
        return out
    wnames = WIDGET_MAP.get(node_type)
    if wnames is not None:
        return [((nm, False) if nm is not None else (None, False)) for nm in wnames]
    return None

def build_api_dynamic(wf, object_info=None):
    """界面格式（UI）工作流 → API prompt，优先基于 ComfyUI /object_info 的节点定义，
    支持别人分享的工作流里的任意/自定义节点；支持 mute(2)/bypass(4)、Reroute、PrimitiveNode。
    也接受已是 API 格式的 JSON（直接规范化后返回）。
    返回 (api, warnings, meta)"""
    if not isinstance(wf, dict):
        raise ValueError("工作流不是 JSON 对象")
    # API 格式：{id: {"class_type": ..., "inputs": {...}}}
    if not isinstance(wf.get("nodes"), list):
        vals = [v for v in wf.values() if isinstance(v, dict)]
        if vals and all("class_type" in v for v in vals):
            api = {}
            for k, v in wf.items():
                if not isinstance(v, dict) or "class_type" not in v: continue
                api[str(k)] = {"class_type": v["class_type"], "inputs": dict(v.get("inputs") or {})}
            return api, [], {"format": "api"}
        raise ValueError("工作流 JSON 缺少 nodes（既不是界面格式也不是 API 格式）")
    nodes = {}
    for n in wf.get("nodes", []):
        if isinstance(n, dict) and n.get("id") is not None:
            nodes[str(n["id"])] = n
    link_src = {}
    links_by_dst = {}
    flat_links = _ui_link_list(wf)
    for l in flat_links:
        if not (isinstance(l, list) and len(l) >= 5): continue
        try:
            lid = int(l[0])
            link_src[lid] = (str(l[1]), int(l[2]))
            links_by_dst.setdefault(str(l[3]), []).append((lid, l[4]))
        except Exception:
            continue

    def node_out_type(nid, slot):
        n = nodes.get(str(nid))
        if not n: return None
        outs = n.get("outputs") or []
        if 0 <= slot < len(outs) and isinstance(outs[slot], dict):
            return outs[slot].get("type") or outs[slot].get("name")
        return None

    def resolve_link(lid, seen=None):
        seen = seen or set()
        try: lid = int(lid)
        except Exception: return None
        if lid in seen or lid not in link_src: return None
        seen.add(lid)
        oid, oslot = link_src[lid]
        n = nodes.get(oid)
        if not n: return None
        t = str(n.get("type") or "")
        if t in ("Reroute", "Reroute (rgthree)"):
            for i in n.get("inputs") or []:
                if isinstance(i, dict) and i.get("link") is not None:
                    return resolve_link(i["link"], seen)
            return None
        if t == "PrimitiveNode":
            wv = n.get("widgets_values")
            val = None
            if isinstance(wv, list) and wv: val = wv[0]
            elif isinstance(wv, dict) and wv: val = list(wv.values())[0]
            return ("value", val) if val is not None else None
        mode = n.get("mode", 0)
        if mode == 2: return None          # muted：不执行
        if mode == 4:                      # bypass：按同类型输入透传
            ot = node_out_type(oid, oslot)
            cands = [i for i in (n.get("inputs") or []) if isinstance(i, dict) and i.get("link") is not None]
            for i in cands:
                it = i.get("type") or ""
                if ot and (it == ot or i.get("name") == ot):
                    r = resolve_link(i["link"], seen)
                    if r is not None: return r
            if ot:
                for i in cands:
                    it = i.get("type") or ""
                    if it in ("*", "ANY", "COMBO"):
                        r = resolve_link(i["link"], seen)
                        if r is not None: return r
            return None
        return [str(oid), oslot]

    api, warnings, missing_types = {}, [], set()
    bypassed = []
    for nid, n in nodes.items():
        t = str(n.get("type") or "")
        if not t or t in SKIP_TYPES or t in _SKIP_NODE_TYPES or t.startswith("Note"):
            continue
        mode = n.get("mode", 0)
        if mode == 2: continue             # muted：不执行
        if mode == 4:                      # bypass：不提交执行，输出按其输入透传
            bypassed.append(t); continue
        info = object_info.get(t) if isinstance(object_info, dict) else None
        e_inputs = {}
        # 1) 连线输入（含被转成输入的 widget）
        node_ins = [i for i in (n.get("inputs") or []) if isinstance(i, dict)]
        for idx, i in enumerate(node_ins):
            nm = i.get("name")
            if not nm: continue
            lid = i.get("link")
            if lid is None:
                # 兜底：部分工作流节点 inputs[].link 为空，但 links 表里记录了指向该节点/端口的连线
                for cand_id, dp in links_by_dst.get(str(nid), []):
                    if dp == idx or (isinstance(dp, str) and dp == nm):
                        lid = cand_id; break
            if lid is None: continue
            r = resolve_link(lid)
            if r is None: continue
            e_inputs[nm] = r[1] if (isinstance(r, tuple) and len(r) == 2 and r[0] == "value") else r
        # 2) widgets_values → 具名输入
        wv = n.get("widgets_values")
        if isinstance(wv, dict):
            for k, v in wv.items():
                if k in ("control_after_generate",) or k in e_inputs: continue
                e_inputs[k] = v
        elif isinstance(wv, list) and wv:
            plan = _widget_plan(info, t)
            if plan is not None:
                wi = 0
                for nm, ctrl in plan:
                    if nm is None:            # WIDGET_MAP 的 None = 控制值占位
                        if wi < len(wv): wi += 1
                        continue
                    if wi >= len(wv): break
                    val = wv[wi]; wi += 1
                    if ctrl and wi < len(wv) and isinstance(wv[wi], str) and wv[wi] in ("fixed", "increment", "decrement", "randomize"):
                        wi += 1
                    if nm not in e_inputs:
                        e_inputs[nm] = val
                if info is None:
                    missing_types.add(t)
            else:
                # 完全未知的节点：尝试按 node.inputs 里声明的 widget 顺序取值
                wnames = [i.get("name") for i in (n.get("inputs") or []) if isinstance(i, dict) and i.get("widget")]
                if wnames:
                    for idx, nm in enumerate(wnames):
                        if idx < len(wv) and nm and nm not in e_inputs:
                            e_inputs[nm] = wv[idx]
                missing_types.add(t)
        api[str(nid)] = {"class_type": t, "inputs": e_inputs}
    if missing_types:
        warnings.append("以下节点类型未在 ComfyUI 的 /object_info 里找到（可能未安装对应自定义节点）：" + "、".join(sorted(missing_types)))
    if bypassed:
        warnings.append("工作流里有 %d 个被旁路(bypass)的节点，已按 ComfyUI 前端语义透传/忽略：%s" % (len(bypassed), "、".join(sorted(set(bypassed))[:12])))
    return api, warnings, {"format": "ui"}

def build_api_best(wf, object_info=None):
    """有 object_info 用动态映射（支持任意/自定义节点）；没有则回退面板自带的 WIDGET_MAP 映射。"""
    if isinstance(object_info, dict) and object_info:
        try:
            api, warns, meta = build_api_dynamic(wf, object_info)
            if api:
                return api, warns, meta
        except Exception:
            pass
    if isinstance(wf, dict) and not isinstance(wf.get("nodes"), list):
        return build_api_dynamic(wf, {})
    api, _key_to_nid, warns = build_api(wf)
    return api, warns, {"format": "ui"}

def wf_config_dirs():
    """配置台读取的工作流目录：<ComfyUI 项目位置>/user/default/workflows"""
    out = []
    try:
        root = dl_project_root()
    except Exception:
        root = ROOT
    for r in (root, ROOT, WF_DIR and os.path.dirname(os.path.dirname(os.path.dirname(WF_DIR)))):
        if not r: continue
        d = os.path.join(r, "user", "default", "workflows")
        if os.path.isdir(d) and os.path.abspath(d) not in out:
            out.append(os.path.abspath(d))
    return out

def _wf_detect_format(obj):
    if isinstance(obj, dict):
        if isinstance(obj.get("nodes"), list): return "ui"
        vals = [v for v in obj.values() if isinstance(v, dict)]
        if vals and all("class_type" in v for v in vals): return "api"
    return ""

_MODEL_EXTS = (".safetensors", ".gguf", ".pt", ".pth", ".ckpt", ".bin")

def _wf_models_used(obj, fmt):
    """工作流里引用的模型（按已装模型/别名匹配；未装的按模型扩展名兜底列出）"""
    try: models_map = current_models()
    except Exception: models_map = {}
    name2key = {}
    for d, arr in (models_map or {}).items():
        for it in arr or []:
            nm = it.get("name") if isinstance(it, dict) else None
            if not nm: continue
            name2key[nm] = d + "/" + nm
            name2key[nm.replace("\\", "/").split("/")[-1]] = d + "/" + nm
    alias = installed_alias_basename_map()
    vals = []
    if fmt == "ui":
        for n in obj.get("nodes") or []:
            if not isinstance(n, dict): continue
            wv = n.get("widgets_values")
            if isinstance(wv, dict): vals.extend(v for v in wv.values() if isinstance(v, str))
            elif isinstance(wv, list): vals.extend(v for v in wv if isinstance(v, str))
    elif fmt == "api":
        for v in obj.values():
            if not isinstance(v, dict): continue
            for iv in (v.get("inputs") or {}).values():
                if isinstance(iv, str): vals.append(iv)
    out, seen = [], set()
    for v in vals:
        s = str(v).strip()
        if not s or len(s) > 260: continue
        b = s.replace("\\", "/").split("/")[-1]
        key = name2key.get(s) or name2key.get(b)
        if not key and b in alias: key = name2key.get(alias[b])
        if key:
            if key in seen: continue
            seen.add(key)
            d, nm = key.split("/", 1)
            out.append({"key": key, "name": nm, "dir": d, "exists": True})
        elif b.lower().endswith(_MODEL_EXTS):
            mk = "missing/" + b
            if mk in seen: continue
            seen.add(mk)
            out.append({"key": mk, "name": s, "dir": "", "exists": False})
    return out

def _wf_primary_prompt(obj, fmt):
    """尽量取出工作流的主提示词：采样器 positive 输入所连的 CLIPTextEncode 文本（取不到再退回最长文本）"""
    texts = []
    primary = ""
    if fmt == "ui":
        nodes = {str(n.get("id")): n for n in (obj.get("nodes") or []) if isinstance(n, dict)}
        link_src = {}
        for l in _ui_link_list(obj):
            if isinstance(l, list) and len(l) >= 3:
                try: link_src[int(l[0])] = str(l[1])
                except Exception: pass
        def text_of(nid):
            n = nodes.get(str(nid))
            if not isinstance(n, dict) or "CLIPTextEncode" not in str(n.get("type") or ""): return ""
            wv = n.get("widgets_values")
            if isinstance(wv, list) and wv and isinstance(wv[0], str): return wv[0].strip()
            if isinstance(wv, dict) and isinstance(wv.get("text"), str): return wv["text"].strip()
            return ""
        for n in nodes.values():
            if not isinstance(n, dict) or n.get("mode") == 2: continue
            t = str(n.get("type") or "")
            if not any(k in t for k in ("KSampler", "SamplerCustom", "CFGGuider")):
                continue
            for i in n.get("inputs") or []:
                if isinstance(i, dict) and i.get("name") == "positive" and i.get("link") is not None:
                    oid = link_src.get(int(i["link"]))
                    if oid:
                        tx = text_of(oid)
                        if tx: primary = tx; break
            if primary: break
            wv = n.get("widgets_values")
            if isinstance(wv, dict) and isinstance(wv.get("positive"), str):
                primary = wv["positive"].strip(); break
        for n in nodes.values():
            if isinstance(n, dict) and n.get("mode") != 2:
                tx = text_of(n.get("id"))
                if tx: texts.append(tx)
    elif fmt == "api":
        for v in obj.values():
            if isinstance(v, dict) and any(k in str(v.get("class_type") or "") for k in ("KSampler", "SamplerCustom", "CFGGuider")):
                pos = (v.get("inputs") or {}).get("positive")
                if isinstance(pos, list) and pos:
                    src = obj.get(str(pos[0]))
                    if isinstance(src, dict) and isinstance((src.get("inputs") or {}).get("text"), str):
                        primary = src["inputs"]["text"].strip()
                        if primary: break
        for v in obj.values():
            if isinstance(v, dict) and "CLIPTextEncode" in str(v.get("class_type") or ""):
                t = (v.get("inputs") or {}).get("text")
                if isinstance(t, str) and t.strip(): texts.append(t.strip())
    if primary: return primary[:300]
    if not texts: return ""
    return max(texts, key=len)[:300]

# ---------------------------------------------------------------------------
# 缺少组件（自定义节点）检测：节点类型不在所连 ComfyUI 的 /object_info 里 → 提示并给仓库/下载链接
# ---------------------------------------------------------------------------
EXT_NODE_MAP_FILE = os.path.join(HERE, "extension_node_map.json")
_EXT_MAP_URL = "https://raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/extension-node-map.json"
_EXT_MAP = {"ts": 0.0, "map": None}
_EXT_MAP_LOCK = threading.Lock()
_COMP_ZIP_CACHE = {}
_BUILTIN_NODE_REPOS = {
    "UltimateSDUpscale": ("https://github.com/ssitu/ComfyUI_UltimateSDUpscale", "ComfyUI_UltimateSDUpscale"),
    "UltimateSDUpscaleNoUpscale": ("https://github.com/ssitu/ComfyUI_UltimateSDUpscale", "ComfyUI_UltimateSDUpscale"),
    "FaceDetailer": ("https://github.com/ltdrdata/ComfyUI-Impact-Pack", "ComfyUI-Impact-Pack"),
    "DetailerForEach": ("https://github.com/ltdrdata/ComfyUI-Impact-Pack", "ComfyUI-Impact-Pack"),
    "UltralyticsDetectorProvider": ("https://github.com/ltdrdata/ComfyUI-Impact-Pack", "ComfyUI-Impact-Pack"),
    "VHS_VideoCombine": ("https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite", "ComfyUI-VideoHelperSuite"),
    "VHS_LoadVideo": ("https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite", "ComfyUI-VideoHelperSuite"),
}

def _node_map_from_raw(raw):
    mp = {}
    if not isinstance(raw, dict): return mp
    for repo, val in raw.items():
        nodes = val[0] if isinstance(val, list) and val and isinstance(val[0], list) else []
        title = ""
        if isinstance(val, list) and len(val) > 1 and isinstance(val[1], dict):
            title = str(val[1].get("title_aux") or val[1].get("title") or "")
        if not title: title = str(repo).rstrip("/").split("/")[-1]
        for nt in nodes:
            if isinstance(nt, str) and nt:
                mp.setdefault(nt, []).append({"repo": str(repo), "title": title})
    return mp

def load_extension_node_map(force=False):
    """节点类型 → 所属自定义节点包/仓库（ComfyUI-Manager 的 extension-node-map.json，本地缓存 7 天）"""
    with _EXT_MAP_LOCK:
        if not force and _EXT_MAP["map"] is not None and time.time() - _EXT_MAP["ts"] < 600:
            return _EXT_MAP["map"]
    mp = None
    try:
        if not force and time.time() - os.path.getmtime(EXT_NODE_MAP_FILE) < 7 * 86400:
            mp = _node_map_from_raw(json.load(open(EXT_NODE_MAP_FILE, encoding="utf-8")))
    except Exception:
        mp = None
    if not mp:
        try:
            req = urllib.request.Request(_EXT_MAP_URL, headers={"User-Agent": "comfy-panel"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read().decode("utf-8"))
            got = _node_map_from_raw(raw)
            if got:
                mp = got
                try:
                    tmp = EXT_NODE_MAP_FILE + ".tmp"
                    json.dump(raw, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
                    os.replace(tmp, EXT_NODE_MAP_FILE)
                except Exception:
                    pass
        except Exception:
            pass
    if not mp:
        mp = {}
        for nt, (repo, title) in _BUILTIN_NODE_REPOS.items():
            mp.setdefault(nt, []).append({"repo": repo, "title": title})
    with _EXT_MAP_LOCK:
        _EXT_MAP["map"] = mp; _EXT_MAP["ts"] = time.time()
    return mp

def _github_zip_url(repo_url):
    """GitHub 仓库 → 可直接下载的组件 zip 链接（自动探测 main / master，结果缓存）"""
    m = re.match(r"^https?://github\.com/([^/]+)/([^/#?]+)", str(repo_url or ""))
    if not m: return ""
    owner, name = m.group(1), m.group(2)
    if name.endswith(".git"): name = name[:-4]
    key = (owner + "/" + name).lower()
    if key in _COMP_ZIP_CACHE: return _COMP_ZIP_CACHE[key]
    base = "https://github.com/" + owner + "/" + name
    zip_url = ""
    for br in ("main", "master"):
        try:
            req = urllib.request.Request(base + "/archive/refs/heads/" + br + ".zip", method="HEAD",
                                         headers={"User-Agent": "comfy-panel"})
            with urllib.request.urlopen(req, timeout=6) as r:
                if 200 <= r.status < 400:
                    zip_url = base + "/archive/refs/heads/" + br + ".zip"; break
        except Exception:
            continue
    _COMP_ZIP_CACHE[key] = zip_url
    return zip_url

def missing_components_for_nodes(node_types, oi=None):
    """对比所连 ComfyUI 的 /object_info：返回用到了但没安装的自定义节点（组件）清单，带仓库与下载链接"""
    if oi is None:
        try: oi = get_object_info(timeout=6)
        except Exception: oi = None
    if not isinstance(oi, dict) or not oi:
        return []
    miss = []
    for t in sorted(set(str(x) for x in (node_types or []) if x)):
        if t in SKIP_TYPES or t in _SKIP_NODE_TYPES or t.startswith("Note"): continue
        if t in oi: continue
        miss.append(t)
    if not miss: return []
    mp = load_extension_node_map() or {}
    def _norm(s):
        return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())
    out = []
    for t in miss:
        cands = mp.get(t) or []
        tn = _norm(t)
        def _score(e, _tn=tn):
            hay = _norm(str(e.get("title", "")) + " " + str(e.get("repo", "")))
            return (0 if "github.com" in str(e.get("repo", "")) else 1,
                    0 if (_tn and _tn in hay) else 1,
                    len(str(e.get("repo", ""))))
        best = sorted(cands, key=_score)[0] if cands else None
        repo = best["repo"] if best else ""
        title = best["title"] if best else ""
        if not repo and t in _BUILTIN_NODE_REPOS:
            repo, title = _BUILTIN_NODE_REPOS[t]
        pack = title or (repo.rstrip("/").split("/")[-1] if repo else t)
        url = repo or ("https://github.com/search?q=" + urllib.parse.quote(t + " comfyui") + "&type=repositories")
        dl = _github_zip_url(repo) if repo else ""
        out.append({"type": t, "pack": pack, "repo": repo, "url": url, "download": dl or url,
                    "hint": "点「⬇ 下载安装」会在「模型下载 → 下载任务」里新增一条：由服务器下载组件并解压到 ComfyUI/custom_nodes，重启 ComfyUI 后生效（也可在 ComfyUI-Manager 搜索安装）"})
    return out

def recipe_node_types(recipe):
    """配方/工作流里会实际运行的节点类型（跳过 Note 与已禁用/旁路节点），用于缺少组件检查"""
    types = set()
    try:
        if recipe.get("is_workflow_recipe"):
            obj, fmt, _t, _m = load_config_workflow(recipe.get("wf_source_id") or ("local::" + str(recipe.get("wf_rel") or "")))
        else:
            fp = wf_template_path((recipe.get("workflow") or "").replace("（图生图派生）", ""))
            if not fp: return []
            obj = json.load(open(fp, encoding="utf-8"))
            fmt = _wf_detect_format(obj)
        if fmt == "ui":
            for n in obj.get("nodes") or []:
                if isinstance(n, dict) and n.get("type") and n.get("mode", 0) not in (2, 4):
                    types.add(str(n["type"]))
        elif fmt == "api":
            for v in obj.values():
                if isinstance(v, dict) and v.get("class_type"): types.add(str(v["class_type"]))
    except Exception:
        pass
    return sorted(types)

# ---------------------------------------------------------------------------
# 缺失自定义节点（组件）一键下载安装
# 由本面板服务端下载组件 ZIP 并解压到 <ComfyUI>/custom_nodes/<仓库名>（走服务器网络与磁盘，
# 不占用用户本机流量）；只在用户点击「下载安装」时执行，不自动安装。
# ---------------------------------------------------------------------------
COMP_LOCK = threading.Lock()
COMP_TASKS = []          # 最近的组件安装任务（新的在前）

def comp_custom_nodes_root():
    return os.path.join(dl_project_root(), "custom_nodes")

def _comp_safe_name(s):
    s = re.sub(r"[^A-Za-z0-9._\-]+", "_", str(s or "")).strip("._-")
    return s or "custom_node"

def comp_public(t):
    return {k: t.get(k) for k in ("id", "type", "pack", "repo", "folder", "dest", "url", "status", "progress",
                                  "downloaded", "size", "error", "has_requirements", "log",
                                  "created_at", "started_at", "finished_at")}

def comp_install_status():
    with COMP_LOCK:
        tasks = [comp_public(t) for t in COMP_TASKS[:30]]
    root = comp_custom_nodes_root()
    installed = []
    try:
        for nm in sorted(os.listdir(root)):
            p = os.path.join(root, nm)
            if nm.startswith((".", "_")) or not os.path.isdir(p):
                continue
            if nm == "__pycache__":
                continue
            if (os.path.isfile(os.path.join(p, "__init__.py")) or os.path.isfile(os.path.join(p, "pyproject.toml"))
                    or nm.lower() == "comfyui-manager"):
                installed.append(nm)
    except Exception:
        pass
    return {"ok": True, "root": root, "exists": os.path.isdir(root), "tasks": tasks, "installed": installed}

def _comp_zip_url(repo, url):
    """把仓库地址 / 下载地址统一成可直接下载的组件 ZIP 链接"""
    url = str(url or "").strip()
    repo = str(repo or "").strip()
    if url and url.lower().split("?")[0].endswith(".zip"):
        return url
    if url :
        z = _github_zip_url(url)
        if z: return z
    if repo:
        z = _github_zip_url(repo)
        if z: return z
    return ""

def _comp_folder_name(repo, zip_url, fallback=""):
    m = re.match(r"^https?://github\.com/([^/]+)/([^/#?]+)", str(repo or ""))
    if m:
        return _comp_safe_name(m.group(2).replace(".git", ""))
    base = os.path.basename(urllib.parse.urlparse(str(zip_url or "")).path)
    base = re.sub(r"\.zip$", "", base, flags=re.I)
    base = re.sub(r"-(main|master|HEAD)$", "", base)
    return _comp_safe_name(base or fallback or "custom_node")

def comp_install_start(body):
    body = body if isinstance(body, dict) else {}
    try:
        local_ok = bool(is_local_comfy())
    except Exception:
        local_ok = True
    if not local_ok:
        # 下载/安装必须由 ComfyUI 服务器执行（走服务器网络与磁盘，不占用户本机流量）
        return {"error": "当前面板连接的是远程 ComfyUI（" + COMFY + "），面板不在 ComfyUI 服务器上：请改用 ComfyUI 服务器上的面板（http://<服务器>:8189）打开工作流后点「下载安装」，组件会直接装进服务器 custom_nodes"}
    repo = str(body.get("repo") or "").strip()
    url0 = str(body.get("url") or body.get("download") or "").strip()
    pack = str(body.get("pack") or "").strip()
    zip_url = _comp_zip_url(repo, url0)
    if not zip_url:
        return {"error": "找不到该组件的 ZIP 下载地址（仓库可能不是 GitHub 或当前网络不可达），请用页面上的仓库链接手动安装"}
    folder = _comp_folder_name(repo or url0, zip_url, body.get("pack") or body.get("type") or "")
    with COMP_LOCK:
        for t in COMP_TASKS:
            if t.get("url") == zip_url and t.get("status") in ("queued", "downloading", "extracting"):
                return {"ok": True, "task": comp_public(t), "reused": True}
        t = {"id": "cp_" + uuid.uuid4().hex[:8], "type": str(body.get("type") or ""), "pack": pack or folder,
             "repo": repo, "folder": folder, "url": zip_url, "dest": os.path.join(comp_custom_nodes_root(), folder),
             "status": "queued", "progress": 0, "downloaded": 0, "size": 0, "error": "", "log": "",
             "has_requirements": False, "created_at": time.time(), "started_at": 0, "finished_at": 0}
        COMP_TASKS.insert(0, t)
        del COMP_TASKS[40:]
    threading.Thread(target=_comp_install_worker, args=(t,), daemon=True).start()
    return {"ok": True, "task": comp_public(t)}

def _comp_install_worker(t):
    import zipfile
    tid = t["id"]
    tmp_root = os.path.join(comp_custom_nodes_root(), ".panel_tmp")
    work = os.path.join(tmp_root, tid)
    zip_path = os.path.join(work, "pkg.zip")
    try:
        os.makedirs(work, exist_ok=True)
        t["status"] = "downloading"; t["started_at"] = time.time()
        req = urllib.request.Request(t["url"], headers={"User-Agent": DL_UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=30) as r, open(zip_path, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            t["size"] = total
            got = 0; t0 = time.time()
            while True:
                chunk = r.read(1024 * 256)
                if not chunk: break
                f.write(chunk); got += len(chunk)
                t["downloaded"] = got
                if total > 0:
                    t["progress"] = min(99, int(got * 100 / total))
                else:
                    # 未知总大小（GitHub zip 可能不返回 Content-Length）：按已下大小缓动显示
                    t["progress"] = min(95, max(t["progress"], int((time.time() - t0) * 8)))
        t["status"] = "extracting"; t["progress"] = 100
        ext = os.path.join(work, "x")
        os.makedirs(ext, exist_ok=True)
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            if not names:
                raise RuntimeError("下载到的 ZIP 包是空的")
            ext_abs = os.path.abspath(ext)
            for info in zf.infolist():
                dest_path = os.path.abspath(os.path.join(ext_abs, info.filename))
                if not dest_path.startswith(ext_abs + os.sep) and dest_path != ext_abs:
                    raise RuntimeError("ZIP 包包含非法路径：" + info.filename)
            zf.extractall(ext_abs)
        entries = [e for e in os.listdir(ext_abs) if e != "__MACOSX"]
        src = ext_abs
        if len(entries) == 1 and os.path.isdir(os.path.join(ext_abs, entries[0])):
            src = os.path.join(ext_abs, entries[0])
        dest = t["dest"]
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        old = ""
        if os.path.exists(dest):
            old = dest + ".bak_" + time.strftime("%Y%m%d%H%M%S")
            os.replace(dest, old)
        try:
            shutil.move(src, dest)
        except Exception:
            if old and not os.path.exists(dest):
                try: os.replace(old, dest)
                except Exception: pass
            raise
        if old:
            shutil.rmtree(old, ignore_errors=True)
        t["has_requirements"] = os.path.isfile(os.path.join(dest, "requirements.txt"))
        t["status"] = "done"; t["progress"] = 100; t["finished_at"] = time.time()
        t["log"] = "已安装到 " + dest + ("；该组件带 requirements.txt，若运行时报缺 Python 模块，请在 ComfyUI 的 Python 环境执行 pip install -r requirements.txt" if t["has_requirements"] else "")
    except Exception as ex:
        t["status"] = "error"; t["error"] = str(ex)[:400]; t["finished_at"] = time.time()
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:
            if os.path.isdir(tmp_root) and not os.listdir(tmp_root): os.rmdir(tmp_root)
        except Exception:
            pass

def comfy_restart_service():
    """请求所连 ComfyUI 重启（优先 ComfyUI-Manager 的 /manager/reboot）"""
    errs = []
    for method in ("POST", "GET"):
        try:
            url = COMFY.rstrip("/") + "/manager/reboot"
            data = b"{}" if method == "POST" else None
            req = urllib.request.Request(url, data=data, method=method,
                                         headers={"Content-Type": "application/json", "User-Agent": "comfy-panel"})
            with urllib.request.urlopen(req, timeout=8) as r:
                r.read(64)
            return {"ok": True, "message": "已发送重启指令；ComfyUI 重启需要几秒到几十秒，稍后点「刷新」确认"}
        except Exception as ex:
            errs.append(str(ex))
    return {"error": "重启失败（需要 ComfyUI-Manager 提供 /manager/reboot，或 ComfyUI 未在线）：" + "；".join(errs)[:200]}

def _wf_entry(oid, title, rel, source, obj, fmt, size, mtime, extra=None, oi=None):
    if fmt == "ui":
        nodes = obj.get("nodes") or []
        all_types = sorted({str(n.get("type")) for n in nodes if isinstance(n, dict) and n.get("type")})
        active_types = sorted({str(n.get("type")) for n in nodes if isinstance(n, dict) and n.get("type")
                               and n.get("mode", 0) not in (2, 4)})
        types = [t for t in active_types if t not in _SKIP_NODE_TYPES and t not in SKIP_TYPES]
        ncount = len(nodes)
    else:
        types = sorted({str(v.get("class_type")) for v in obj.values() if isinstance(v, dict) and v.get("class_type")})
        all_types = types
        ncount = len(obj)
    models = _wf_models_used(obj, fmt)
    miss = [m["name"] for m in models if not m["exists"]]
    missing_nodes, components = [], []
    if isinstance(oi, dict) and oi:
        missing_nodes = [t for t in types if t not in oi and not t.startswith("Note")]
        if missing_nodes:
            components = missing_components_for_nodes(missing_nodes, oi=oi)
    e = {"id": oid, "title": title, "rel": rel, "source": source, "format": fmt,
         "nodes": ncount, "node_types": types[:80], "models": models, "missing": miss,
         "missing_nodes": missing_nodes, "components": components,
         "prompt": _wf_primary_prompt(obj, fmt),
         "size": size, "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)) if mtime else ""}
    if extra: e.update(extra)
    return e

_CONFIG_WF_LOCK = threading.Lock()
_CONFIG_WF_CACHE = {"ts": 0.0, "data": None}

def _wf_parse_file(fp):
    try:
        raw = open(fp, "r", encoding="utf-8-sig", errors="replace").read()
    except Exception as ex:
        return None, "", "读取失败：" + str(ex)[:80]
    if not raw.strip():
        return None, "", "文件为空"
    try:
        obj = json.loads(raw)
    except Exception as ex:
        return None, "", "JSON 解析失败：" + str(ex)[:100]
    fmt = _wf_detect_format(obj)
    if not fmt:
        return None, "", "不是 ComfyUI 工作流 JSON（缺少 nodes / class_type）"
    return obj, fmt, ""

def _remote_userdata_wf_names():
    """远端 ComfyUI 的 user/default/workflows 文件列表（含一层子文件夹）"""
    out = []
    try:
        names = comfy_get("/api/userdata?dir=workflows", 8)
    except Exception:
        return out
    if not isinstance(names, list): return out
    for nm in names:
        if not isinstance(nm, str) or not nm: continue
        if nm.endswith(".json") and not nm.endswith(".api.json"):
            out.append(nm)
        elif "/" not in nm and "." not in nm:
            # 可能是子文件夹：尝试列出里面的 json
            try:
                sub = comfy_get("/api/userdata?dir=" + urllib.parse.quote("workflows/" + nm, safe=""), 6)
                if isinstance(sub, list):
                    for s2 in sub:
                        if isinstance(s2, str) and s2.endswith(".json") and not s2.endswith(".api.json"):
                            out.append(nm + "/" + s2)
            except Exception:
                pass
    return out

def list_config_workflows(force=False, include_remote=True):
    """列出 config 目录（本机 + 所连远端 ComfyUI）里的全部 JSON 工作流，带格式/节点/模型信息"""
    now = time.time()
    with _CONFIG_WF_LOCK:
        c = _CONFIG_WF_CACHE["data"]
        if not force and c is not None and now - _CONFIG_WF_CACHE["ts"] < 8:
            return json.loads(json.dumps(c, ensure_ascii=False))
    items, errors = [], []
    dirs = wf_config_dirs()
    local_rels = set()
    # 节点定义（用于判断缺少的自定义组件）：拿不到（ComfyUI 离线且无缓存）时跳过组件检查
    try: oi = get_object_info(timeout=6)
    except Exception: oi = None
    for d in dirs:
        for root, subdirs, files in os.walk(d):
            subdirs[:] = [x for x in sorted(subdirs) if not x.startswith(".") and not x.startswith("_backup")]
            for fn in sorted(files):
                if fn.startswith("."): continue
                if not fn.lower().endswith(".json") or fn.lower().endswith(".api.json"): continue
                fp = os.path.abspath(os.path.join(root, fn))
                rel = os.path.relpath(fp, d).replace("\\", "/")
                if rel in local_rels: continue
                local_rels.add(rel)
                obj, fmt, err = _wf_parse_file(fp)
                if not obj:
                    errors.append(rel + "：" + err); continue
                try: st = os.stat(fp)
                except Exception: st = None
                title = os.path.splitext(fn)[0] if "/" not in rel else os.path.splitext(rel)[0].replace("/", " / ")
                items.append(_wf_entry("local::" + rel, title, rel, "local", obj, fmt,
                                       st.st_size if st else 0, st.st_mtime if st else 0, oi=oi))
    remote_on = False
    remote_items = []
    if include_remote and not is_local_comfy():
        remote_on = True
        for rel in _remote_userdata_wf_names():
            fn = rel.split("/")[-1]
            if fn.startswith("__"): continue
            try:
                obj = comfy_get("/api/userdata/" + urllib.parse.quote("workflows/" + rel, safe=""), 12)
            except Exception:
                continue
            fmt = _wf_detect_format(obj)
            if not fmt: continue
            title = os.path.splitext(fn)[0] if "/" not in rel else os.path.splitext(rel)[0].replace("/", " / ")
            remote_items.append(_wf_entry("remote::" + rel, title, rel, "remote", obj, fmt, 0, 0, oi=oi))
        # 同名文件以远端为准：连远程 ComfyUI 时「保存到工作流目录」写的是远端，
        # 若本机恰好有同名旧文件，之前会被 local_rels 挡掉，导致保存后看不到新版本。
        remote_rels = {it["rel"] for it in remote_items}
        items = [it for it in items if not (it["source"] == "local" and it["rel"] in remote_rels)]
        items.extend(remote_items)
    items.sort(key=lambda x: (0 if x["source"] == "local" else 1, x["title"].lower()))
    data = {"workflows": items, "dirs": dirs, "errors": errors, "remote": remote_on,
            "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    with _CONFIG_WF_LOCK:
        _CONFIG_WF_CACHE["ts"] = time.time()
        _CONFIG_WF_CACHE["data"] = data
    return json.loads(json.dumps(data, ensure_ascii=False))

def load_config_workflow(wf_id):
    """按列表 id 读取工作流 JSON：返回 (obj, fmt, title, meta)"""
    s = str(wf_id or "")
    if s.startswith("remote::"):
        rel = s[len("remote::"):]
        obj = comfy_get("/api/userdata/" + urllib.parse.quote("workflows/" + rel, safe=""), 20)
        fmt = _wf_detect_format(obj)
        if not fmt: raise ValueError("远端文件不是有效的 ComfyUI 工作流 JSON")
        title = os.path.splitext(rel.split("/")[-1])[0]
        return obj, fmt, title, {"source": "remote", "rel": rel}
    rel = s[len("local::"):] if s.startswith("local::") else s
    fp = None
    for d in wf_config_dirs():
        base = os.path.abspath(d)
        cand = os.path.abspath(os.path.join(base, *rel.replace("\\", "/").split("/")))
        if cand.lower().startswith(base.lower() + os.sep) and os.path.isfile(cand):
            fp = cand; break
    if not fp:
        raise FileNotFoundError("工作流文件不存在：" + rel + "（可能已被移动或删除）")
    obj, fmt, err = _wf_parse_file(fp)
    if not obj: raise ValueError(err or "无法读取工作流")
    title = os.path.splitext(os.path.basename(fp))[0]
    return obj, fmt, title, {"source": "local", "rel": rel, "path": fp}

def convert_config_workflow(wf_id):
    """把 config 目录里的工作流转成可直接提交的 API prompt"""
    obj, fmt, title, meta = load_config_workflow(wf_id)
    warnings = []
    if fmt == "api":
        api, w2, m = build_api_dynamic(obj, None)
        warnings.extend(w2)
    else:
        oi = get_object_info()
        api, warnings, m = build_api_best(obj, oi)
        if not oi:
            warnings.append("暂时连不上 ComfyUI / 没有节点定义缓存，已回退到面板内置节点映射；自定义节点可能不完整")
    if not api:
        raise ValueError("工作流里没有可执行的节点")
    return {"ok": True, "api": api, "warnings": warnings, "format": fmt, "title": title,
            "meta": meta, "node_count": len(api)}

def import_config_workflows(files, want_remote_default=False):
    """上传/导入别处复制来的工作流 JSON 到 config 工作流目录（user/default/workflows）。
    连的是远程 ComfyUI 且要求 remote 时，同时写入远端 userdata workflows 目录（ComfyUI 工作流列表里也能看到）。"""
    dirs = wf_config_dirs()
    if not dirs:
        root = os.path.join(dl_project_root(), "user", "default", "workflows")
        try: os.makedirs(root, exist_ok=True); dirs = [root]
        except Exception as ex:
            return {"ok": False, "error": "无法创建工作流目录：" + str(ex)}
    target = dirs[0]
    saved, errors = [], []
    remote_enabled = not is_local_comfy()
    want_any_remote = any(isinstance(f, dict) and (f.get("remote") or want_remote_default) for f in (files or []))
    remote_names = set()
    if want_any_remote and remote_enabled:
        try:
            remote_names = set(_remote_userdata_wf_names())
        except Exception:
            remote_names = set()
    for f in files or []:
        if not isinstance(f, dict): continue
        raw_name = str(f.get("name") or "上传的工作流.json").replace("\\", "/").split("/")[-1]
        content = f.get("content")
        if isinstance(content, (dict, list)):
            obj = content
        else:
            try: obj = json.loads(str(content or ""))
            except Exception as ex:
                errors.append(raw_name + "：JSON 解析失败 " + str(ex)[:60]); continue
        fmt = _wf_detect_format(obj)
        if not fmt:
            errors.append(raw_name + "：不是有效的 ComfyUI 工作流（缺 nodes 或 class_type）"); continue
        want_remote = bool(f.get("remote") or want_remote_default) and remote_enabled
        name = safe_wf_filename(raw_name)
        stem, ext = os.path.splitext(name)
        cand = name; i = 2
        while os.path.exists(os.path.join(target, cand)) or (want_remote and cand in remote_names):
            cand = f"{stem}-{i}{ext}"; i += 1
        try:
            with open(os.path.join(target, cand), "w", encoding="utf-8") as fh:
                json.dump(obj, fh, ensure_ascii=False, indent=2)
        except Exception as ex:
            errors.append(raw_name + "：写入失败 " + str(ex)[:80]); continue
        ent = {"name": cand, "rel": cand, "format": fmt, "title": os.path.splitext(cand)[0],
               "remote_saved": False, "remote_error": ""}
        if want_remote:
            try:
                payload, ok = obj, True
                if fmt == "api":
                    unknown = [v.get("class_type") for v in obj.values()
                               if isinstance(v, dict) and v.get("class_type") not in NODE_PORT_DEFS]
                    if unknown:
                        ok = False
                        ent["remote_error"] = ("API 格式工作流含面板暂不支持的节点（" + "、".join(map(str, unknown[:4]))
                                               + "），已仅保存到本地配置台，可直接运行或载入配置台")
                    else:
                        payload = api_to_ui_wf(obj)
                if ok:
                    save_workflow_to_remote(cand, payload)
                    ent["remote_saved"] = True
                    remote_names.add(cand)
            except Exception as ex:
                ent["remote_error"] = "同步到远端 workflows 失败：" + str(ex)[:120]
        saved.append(ent)
    with _CONFIG_WF_LOCK:
        _CONFIG_WF_CACHE["ts"] = 0.0
    return {"ok": bool(saved), "saved": saved, "errors": errors, "dir": target}

def delete_config_workflow(wf_id):
    s = str(wf_id or "")
    if s.startswith("remote::"):
        return {"ok": False, "error": "远端工作流请在 ComfyUI 里删除（配置台只读）"}
    rel = s[len("local::"):] if s.startswith("local::") else s
    fp = None
    for d in wf_config_dirs():
        base = os.path.abspath(d)
        cand = os.path.abspath(os.path.join(base, *rel.replace("\\", "/").split("/")))
        if cand.lower().startswith(base.lower() + os.sep) and os.path.isfile(cand):
            fp = cand; break
    if not fp:
        return {"ok": False, "error": "工作流文件不存在"}
    try:
        os.remove(fp)
    except Exception as ex:
        return {"ok": False, "error": "删除失败：" + str(ex)[:120]}
    with _CONFIG_WF_LOCK:
        _CONFIG_WF_CACHE["ts"] = 0.0
    return {"ok": True, "deleted": rel}

# ---------------------------------------------------------------------------
# 把 config 工作流「载入到配置台」：映射成自定义模型组 + 自定义配方
# （出现在左侧「功能类型」对应分类下，模型缺失可点「⬇ 下载」，表单可改参数并运行）
# ---------------------------------------------------------------------------
WF_RECIPE_FILE = os.path.join(HERE, "wf_recipes.json")

_LOADER_MODEL_INPUTS = {
    "CheckpointLoaderSimple": [("ckpt_name", "checkpoints", "底模 Checkpoint")],
    "CheckpointLoader": [("ckpt_name", "checkpoints", "底模 Checkpoint")],
    "ImageOnlyCheckpointLoader": [("ckpt_name", "checkpoints", "底模 Checkpoint")],
    "UNETLoader": [("unet_name", "diffusion_models", "扩散主模型")],
    "UnetLoaderGGUF": [("unet_name", "diffusion_models", "扩散主模型")],
    "UnetLoaderGGUFAdvanced": [("unet_name", "diffusion_models", "扩散主模型")],
    "CLIPLoader": [("clip_name", "text_encoders", "文本编码器")],
    "CLIPLoaderGGUF": [("clip_name", "text_encoders", "文本编码器")],
    "DualCLIPLoader": [("clip_name1", "text_encoders", "文本编码器1"), ("clip_name2", "text_encoders", "文本编码器2")],
    "DualCLIPLoaderGGUF": [("clip_name1", "text_encoders", "文本编码器1"), ("clip_name2", "text_encoders", "文本编码器2")],
    "VAELoader": [("vae_name", "vae", "VAE")],
    "CLIPVisionLoader": [("clip_name", "clip_vision", "CLIP Vision")],
    "LoraLoader": [("lora_name", "loras", "LoRA")],
    "LoraLoaderModelOnly": [("lora_name", "loras", "LoRA")],
    "ControlNetLoader": [("control_net_name", "controlnet", "ControlNet")],
    "DiffControlNetLoader": [("control_net_name", "controlnet", "ControlNet")],
    "IPAdapterModelLoader": [("ipadapter_file", "ipadapter", "IPAdapter")],
    "StyleModelLoader": [("style_model_name", "style_models", "Style Model")],
    "UltralyticsDetectorProvider": [("model_name", "ultralytics", "检测模型")],
    "UpscaleModelLoader": [("model_name", "upscale_models", "AI 超分放大模型")],
    "FrameInterpolationModelLoader": [("model_name", "frame_interpolation", "帧插值 / 补帧模型")],
}
_GENERIC_MODEL_INPUTS = {
    "ckpt_name": ("checkpoints", "底模 Checkpoint"),
    "unet_name": ("diffusion_models", "扩散主模型"),
    "clip_name": ("text_encoders", "文本编码器"),
    "clip_name1": ("text_encoders", "文本编码器1"),
    "clip_name2": ("text_encoders", "文本编码器2"),
    "vae_name": ("vae", "VAE"),
    "lora_name": ("loras", "LoRA"),
    "control_net_name": ("controlnet", "ControlNet"),
    "ipadapter_file": ("ipadapter", "IPAdapter"),
    "style_model_name": ("style_models", "Style Model"),
}
_MAIN_MODEL_LOADERS = {"CheckpointLoaderSimple", "CheckpointLoader", "ImageOnlyCheckpointLoader",
                       "UNETLoader", "UnetLoaderGGUF", "UnetLoaderGGUFAdvanced"}

def load_wf_recipes():
    """已载入到配置台的自定义工作流配方（保存在 wf_recipes.json）"""
    try:
        d = json.load(open(WF_RECIPE_FILE, encoding="utf-8"))
    except Exception:
        return []
    items = d.get("items") if isinstance(d, dict) else (d if isinstance(d, list) else [])
    return [r for r in items if isinstance(r, dict) and r.get("id")] if isinstance(items, list) else []

def save_wf_recipes(items):
    tmp = WF_RECIPE_FILE + ".tmp"
    json.dump({"items": items}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, WF_RECIPE_FILE)

def all_recipes():
    return list(RECIPES) + load_wf_recipes()

def _wf_find_recipe(recipe_id):
    return next((r for r in load_wf_recipes() if r.get("id") == recipe_id), None)

def _wf_model_refs_for_panel(api, title=""):
    """从转换后的 API prompt 里找出加载的模型，并按「节点类型/输入名」归到 models 子目录。
    返回 [{dir,name,role,exists,hint,key}]（改名前旧名自动映射到已装新名）"""
    try: models_map = current_models()
    except Exception: models_map = {}
    by_base = {}
    for d, arr in (models_map or {}).items():
        for it in arr or []:
            nm = it.get("name") if isinstance(it, dict) else None
            if not nm: continue
            by_base.setdefault(nm.replace("\\", "/").split("/")[-1], []).append((d, nm))
    try: alias = installed_alias_basename_map()
    except Exception: alias = {}
    out, seen = [], set()

    def add_ref(val, guess_dir, role):
        if not isinstance(val, str): return
        s = val.strip()
        if not s or len(s) > 260: return
        s = s.replace("\\", "/")
        b = s.split("/")[-1]
        found = None
        cand_names = [b]
        if b in alias and alias[b] not in cand_names:
            cand_names.insert(0, alias[b])     # 改名后的当前文件名优先
        for nb in cand_names:
            hits = by_base.get(nb) or []
            for d, nm in hits:
                if d == guess_dir: found = (d, nm); break
            if not found and hits: found = hits[0]
            if found: break
        if found:
            d, nm = found
            key = d + "/" + nm
            if key in seen: return
            seen.add(key)
            out.append({"dir": d, "name": nm, "role": role, "exists": True, "hint": "", "key": key})
        else:
            key = guess_dir + "/" + s
            if key in seen: return
            seen.add(key)
            out.append({"dir": guess_dir, "name": s, "role": role, "exists": False,
                        "hint": "工作流「" + title + "」用到的模型；点「⬇ 下载」补充（有记录链接会自动填入，没有则粘贴下载链接）",
                        "key": key})

    for nid in sorted(api.keys(), key=lambda x: (0, int(x)) if str(x).isdigit() else (1, str(x))):
        e = api.get(nid) or {}
        t = str(e.get("class_type") or "")
        ins = e.get("inputs") or {}
        mapping = _LOADER_MODEL_INPUTS.get(t)
        done_inputs = set()
        if mapping:
            for inp, fdir, role in mapping:
                done_inputs.add(inp)
                add_ref(ins.get(inp), fdir, role)
        # 通用兜底：未知/自定义加载节点里出现常见模型输入名
        for inp, v in ins.items():
            if inp in done_inputs: continue
            if inp in _GENERIC_MODEL_INPUTS and isinstance(v, str) and v.lower().endswith(_MODEL_EXTS):
                fdir, role = _GENERIC_MODEL_INPUTS[inp]
                if t == "CLIPVisionLoader": fdir, role = "clip_vision", "CLIP Vision"
                add_ref(v, fdir, role)
    prio = {"checkpoints": 0, "diffusion_models": 1, "unet": 1, "vae": 2, "text_encoders": 3,
            "clip_vision": 4, "loras": 5, "controlnet": 6, "ipadapter": 7, "ultralytics": 8, "style_models": 9}
    out.sort(key=lambda m: (prio.get(m["dir"], 20), m["name"]))
    return out

def _wf_analyze_fields(api, oi, title):
    """从 API prompt 里识别可编辑参数（提示词/负面/种子/步数/CFG/尺寸/帧数/输入图/LoRA 强度/开关），
    返回 (category, fields, defaults, size_presets, img_found)"""
    ids = sorted(api.keys(), key=lambda x: (0, int(x)) if str(x).isdigit() else (1, str(x)))
    is_num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    fields, defaults = {}, {}

    def trace_text(link, depth=0, seen=None):
        if not (isinstance(link, list) and len(link) >= 2): return None
        sid = str(link[0])
        try: slot = int(link[1])
        except Exception: slot = 0
        if depth > 20 or sid not in api: return None
        seen = seen or set()
        if (sid, slot) in seen: return None
        seen = seen | {(sid, slot)}
        e = api[sid]; t = str(e["class_type"]); ins = e["inputs"]
        if "CLIPTextEncode" in t:
            tx = ins.get("text")
            return (sid, "text", tx) if isinstance(tx, str) else None
        if t == "ConditioningZeroOut": return None
        info = oi.get(t) if isinstance(oi, dict) else None
        cands = []
        on = (info or {}).get("output_name") or []
        if slot < len(on) and isinstance(on[slot], str): cands.append(on[slot])
        for k in ("conditioning", "positive", "negative", "cond", "conditioning_to", "conditioning_1", "conditioning_2"):
            if k in ins and k not in cands: cands.append(k)
        if info:
            try:
                for nm, kind, _o in _obj_input_specs(info):
                    if kind == "CONDITIONING" and nm not in cands: cands.append(nm)
            except Exception:
                pass
        for k in cands:
            v = ins.get(k)
            if isinstance(v, list) and len(v) >= 2:
                r = trace_text(v, depth + 1, seen)
                if r: return r
        return None

    # --- 采样器参数 ---
    # 采样器参数：优先 KSampler 家族；FaceDetailer / DetailerForEach 这类带 seed+steps 的重绘节点也按采样器处理
    smp = [n for n in ids if ("seed" in api[n]["inputs"] or "noise_seed" in api[n]["inputs"]) and "steps" in api[n]["inputs"]]
    pref_smp = [n for n in smp if "KSampler" in str(api[n]["class_type"])]
    sn = None
    for n in (pref_smp or smp):
        e = api[n]["inputs"]
        if ("seed" in e or "noise_seed" in e) and "steps" in e:
            sn = n; break
    if sn is None and smp: sn = smp[0]
    pos = neg = None
    neg_link_existed = False
    if sn:
        e = api[sn]["inputs"]
        pos = trace_text(e.get("positive"))
        neg = trace_text(e.get("negative"))
        neg_link_existed = isinstance(e.get("negative"), list)
        if neg and pos and neg[0] == pos[0]: neg = None
        sk = "seed" if "seed" in e else ("noise_seed" if "noise_seed" in e else None)
        if sk and not isinstance(e[sk], list):
            fields["seed"] = ["wf", sn, sk]; defaults["seed"] = e[sk]
        for k in ("steps", "cfg", "denoise"):
            if k in e and not isinstance(e[k], list):
                fields[k] = ["wf", sn, k]; defaults[k] = e[k]
    # --- LoRA 强度 / IPAdapter 权重 / 合并开关 ---
    for n in ids:
        t = str(api[n]["class_type"]); ins = api[n]["inputs"]
        if t in ("LoraLoader", "LoraLoaderModelOnly") and not isinstance(ins.get("strength_model"), list):
            fields["lora"] = ["wf", n, "strength_model"]; defaults["lora"] = ins.get("strength_model"); break
    for n in ids:
        t = str(api[n]["class_type"]); ins = api[n]["inputs"]
        if "IPAdapterAdvanced" in t and not isinstance(ins.get("weight"), list):
            fields["ip_weight"] = ["wf", n, "weight"]; defaults["ip_weight"] = ins.get("weight"); break
    for n in ids:
        t = str(api[n]["class_type"]); ins = api[n]["inputs"]
        if t == "ComfySwitchNode" and "switch" in ins and not isinstance(ins["switch"], list):
            fields["switch"] = ["wf", n, "switch"]; defaults["switch"] = bool(ins["switch"]); break
    # --- 正/负面提示词 ---
    if pos:
        fields["prompt"] = ["wf", pos[0], pos[1]]; defaults["prompt"] = pos[2]
    if neg:
        fields["negative"] = ["wf", neg[0], neg[1]]; defaults["negative"] = neg[2]
    if "prompt" not in fields or ("negative" not in fields and not neg_link_existed):
        texts = []
        for n in ids:
            if "CLIPTextEncode" in str(api[n]["class_type"]):
                tx = api[n]["inputs"].get("text")
                if isinstance(tx, str) and tx.strip(): texts.append((n, tx))
        used_n = {x[0] for x in (pos, neg) if x}
        rest = [(n, t) for n, t in texts if n not in used_n]
        if "prompt" not in fields and rest:
            n, t = max(rest, key=lambda x: len(x[1]))
            fields["prompt"] = ["wf", n, "text"]; defaults["prompt"] = t
            rest = [(a, b) for a, b in rest if a != n]
        if "negative" not in fields and not neg_link_existed and rest:
            n, t = max(rest, key=lambda x: len(x[1]))
            fields["negative"] = ["wf", n, "text"]; defaults["negative"] = t
    # --- 宽高 / 帧数 ---
    wh = [n for n in ids if is_num(api[n]["inputs"].get("width")) and is_num(api[n]["inputs"].get("height"))]
    if wh:
        pref = [n for n in wh if any(k in str(api[n]["class_type"]) for k in ("Latent", "Wan", "Hunyuan", "Video"))]
        wn = (pref or wh)[0]
        ins = api[wn]["inputs"]
        fields["width"] = ["wf", wn, "width"]; defaults["width"] = int(ins["width"])
        fields["height"] = ["wf", wn, "height"]; defaults["height"] = int(ins["height"])
        if is_num(ins.get("length")):
            fields["length"] = ["wf", wn, "length"]; defaults["length"] = int(ins["length"])
    # --- 输入图片（首帧/尾帧/图生图/参考图） ---
    img_found = {}

    def trace_load(link, depth=0):
        if not (isinstance(link, list) and len(link) >= 2) or depth > 20: return None
        sid = str(link[0]); e = api.get(sid)
        if not e: return None
        t = str(e["class_type"]); ins = e["inputs"]
        if "LoadImage" in t:
            v = ins.get("image")
            return (sid, "image", v) if isinstance(v, str) else None
        for k, v in ins.items():
            if k in ("image", "pixels", "images", "video", "start_image", "end_image",
                     "clip_vision_start_image", "clip_vision_end_image", "frames", "source"):
                if isinstance(v, list) and len(v) >= 2:
                    r = trace_load(v, depth + 1)
                    if r: return r
        return None

    for n in ids:
        t = str(api[n]["class_type"]); ins = api[n]["inputs"]
        if "start_image" in ins and isinstance(ins["start_image"], list):
            r = trace_load(ins["start_image"])
            key = "start_image" if "FirstLastFrame" in t else "image"
            if r and key not in img_found: img_found[key] = r
        if "end_image" in ins and isinstance(ins["end_image"], list):
            r = trace_load(ins["end_image"])
            if r and "end_image" not in img_found: img_found["end_image"] = r
    if "image" not in img_found:
        for n in ids:
            if "VAEEncode" in str(api[n]["class_type"]):
                r = trace_load(api[n]["inputs"].get("pixels"))
                if r: img_found["image"] = r; break
    if "image" not in img_found and "start_image" not in img_found:
        for n in ids:
            if "IPAdapter" in str(api[n]["class_type"]) and "image" in api[n]["inputs"]:
                r = trace_load(api[n]["inputs"].get("image"))
                if r: img_found["ref_image"] = r; break
    # 通用兜底：任意节点（如 ImageScale / ImageUpscaleWithModel / FaceDetailer / 自定义图片工具）的 image/images 输入连到 LoadImage
    # 也要识别成「输入图片」字段，否则像「调整尺寸」这类工作流会变成没有输入图、还被误判成文生图
    if "image" not in img_found and "start_image" not in img_found:
        for n in ids:
            t = str(api[n]["class_type"]); ins = api[n]["inputs"]
            if "IPAdapter" in t or "Save" in t or "Preview" in t: continue
            for k in ("image", "images", "pixels"):
                v = ins.get(k)
                if isinstance(v, list) and len(v) >= 2:
                    r = trace_load(v)
                    if r:
                        img_found["image"] = r; break
            if "image" in img_found: break
    # 输入视频：LoadVideo / VHS_LoadVideo 等加载节点的视频文件名
    if "video" not in img_found:
        for n in ids:
            t = str(api[n]["class_type"]); ins = api[n]["inputs"]
            if "LoadVideo" in t:
                for vk in ("video", "file", "video_file"):
                    v = ins.get(vk)
                    if isinstance(v, str):
                        img_found["video"] = (n, vk, v); break
                if "video" in img_found: break
    for k, r in img_found.items():
        fields[k] = ["wf", r[0], r[1]]; defaults[k] = r[2]
    # --- 分类 ---
    types = {str(api[n]["class_type"]) for n in ids}
    video_out = any(("SaveVideo" in t or t == "CreateVideo" or "VHS_VideoCombine" in t or "SaveAnimated" in t) for t in types)
    if any(t in ("LoadVideo", "VHS_LoadVideo", "VHS_LoadVideoPath") for t in types):
        cat = "v2v"
    elif video_out:
        if "start_image" in img_found and "end_image" in img_found: cat = "flf2v"
        elif img_found.get("start_image") or img_found.get("image"): cat = "i2v"
        else: cat = "t2v"
    else:
        cat = "i2i" if img_found.get("image") else "t2i"
    presets = []
    if "width" in defaults and "height" in defaults:
        w0, h0 = int(defaults["width"]), int(defaults["height"])
        presets.append([w0, h0, "默认 " + str(w0) + "×" + str(h0)])
        if cat in ("t2i", "i2i"):
            for w, h, lbl in ((720, 1280, "9:16 竖图"), (1280, 720, "16:9 横图"), (1024, 1024, "1:1 方图"), (768, 1360, "9:16 长图")):
                if (w, h) != (w0, h0): presets.append([w, h, lbl])
        elif cat in ("i2v", "flf2v", "t2v"):
            for w, h, lbl in ((432, 768, "9:16 竖图"), (768, 432, "16:9 横图"), (704, 480, "4:3 横图")):
                if (w, h) != (w0, h0): presets.append([w, h, lbl])
    return cat, fields, defaults, presets, img_found

def analyze_workflow_for_panel(wf_id):
    """分析 config 工作流：分类 / 可编辑字段 / 模型清单（用于载入到配置台）"""
    obj, fmt, title, meta = load_config_workflow(wf_id)
    oi = get_object_info()
    api, warnings, _m = build_api_best(obj, oi)
    if not api: raise ValueError("工作流里没有可执行的节点")
    cat, fields, defaults, presets, _img = _wf_analyze_fields(api, oi, title)
    models = _wf_model_refs_for_panel(api, title)
    return {"title": title, "rel": meta.get("rel", ""), "source": meta.get("source", "local"), "fmt": fmt,
            "category": cat, "fields": fields, "defaults": defaults, "size_presets": presets,
            "models": models, "warnings": warnings or [], "api_nodes": len(api)}

def load_workflow_into_panel(wf_id):
    """把工作流载入到配置台：新建/更新自定义模型组 + 自定义配方，前端跳转到「功能类型」对应分类并选中它"""
    a = analyze_workflow_for_panel(wf_id)
    recs = load_wf_recipes()
    existing = next((r for r in recs if r.get("wf_source_id") == wf_id
                     or (r.get("wf_rel") == a["rel"] and r.get("wf_source") == a["source"])), None)
    rid = existing["id"] if existing else ("wf_" + uuid.uuid4().hex[:8])
    gid = (existing or {}).get("group") or None
    groups = load_custom_groups()
    g_old = next((g for g in groups if g.get("id") == gid), None) if gid else None
    if not gid: gid = "grp_custom_" + uuid.uuid4().hex[:8]
    wf_models = [[m["dir"], m["name"], m["role"], m.get("hint", "")] for m in a["models"]]
    miss = [m["name"] for m in a["models"] if not m["exists"]]
    desc = ("从 config 工作流「" + a["rel"] + "」载入到配置台：工作流里用到的模型已映射到本组（共 " + str(len(wf_models)) + " 个"
            + ("，缺 " + str(len(miss)) + " 个，可点「⬇ 下载」补充" if miss else "，全部已装")
            + "）。可在上方表单改提示词/尺寸/种子等参数，点「生成并运行」即按这份工作流转成的工作流执行。")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    rec = {
        "id": rid, "group": gid, "category": a["category"], "name": a["title"],
        "workflow": a["rel"], "speed": "自定义工作流", "note": desc,
        "defaults": a["defaults"], "fields": a["fields"], "size_presets": a["size_presets"],
        "is_workflow_recipe": True, "wf_source_id": wf_id, "wf_source": a["source"], "wf_rel": a["rel"],
        "wf_models": [[m["dir"], m["name"], m["role"]] for m in a["models"]],
        "warnings": a["warnings"], "created_at": (existing or {}).get("created_at") or now, "updated_at": now,
    }
    grp_new = {
        "id": gid, "category": a["category"], "categories": [a["category"]],
        "name": (g_old.get("name") if g_old and g_old.get("workflow_group") else ("我的工作流 · " + a["title"])),
        "tag": "自定义工作流", "accent": "purple", "desc": desc,
        "models": wf_models, "optional": [], "recipes": [rid],
        "custom": True, "workflow_group": True, "wf_source_id": wf_id,
        "snapshot": {"recipe": rid, "overrides": {}, "disabled": [], "removed": [], "extra": []},
        "created_at": (g_old or {}).get("created_at") or now, "updated_at": now,
    }
    recs = [r for r in recs if r.get("id") != rid] + [rec]
    save_wf_recipes(recs)
    groups = [g for g in groups if g.get("id") != gid] + [grp_new]
    save_custom_groups(groups)
    try:
        _COMBOS_CACHE["ts"] = 0.0; _COMBOS_CACHE["data"] = None
    except Exception:
        pass
    return {"ok": True, "recipe_id": rid, "group_id": gid, "category": a["category"],
            "title": a["title"], "models": len(wf_models), "missing": miss, "warnings": a["warnings"]}

def _wf_next_id(api):
    mx = 0
    for k in api:
        try: mx = max(mx, int(k))
        except Exception: pass
    return mx + 1

def generate_wf_workflow(recipe, fields, disabled=None, extra=None, overrides=None):
    """按「载入到配置台」的自定义工作流配方生成 API prompt：重新读取原工作流 → 转换 → 覆盖表单字段/模型。"""
    wf_id = recipe.get("wf_source_id") or ("local::" + str(recipe.get("wf_rel") or ""))
    try:
        obj, fmt, title, meta = load_config_workflow(wf_id)
    except Exception as ex:
        return {"error": "读取工作流失败：" + str(ex)}
    oi = get_object_info()
    api, warns, _m = build_api_best(obj, oi)
    if not api: return {"error": "工作流转换失败：没有可执行节点"}
    warnings = list(warns or [])
    applied = {}
    fmap = recipe.get("fields") or {}
    for key, val in (fields or {}).items():
        spec = fmap.get(key)
        if not spec or len(spec) < 3: continue
        if val is None or val == "": continue
        # spec: ["wf", 节点, 参数] 或 ["wf", 节点1, 参数1, 节点2, 参数2, ...]（双专家等需要同时改多个节点）
        targets = [(str(spec[1]), spec[2])] + [(str(spec[i]), spec[i + 1]) for i in range(3, len(spec) - 1, 2)]
        try:
            if key in ("seed", "steps", "width", "height", "length"): val = int(float(val))
            elif key in ("cfg", "denoise", "lora", "ip_weight"): val = float(val)
            elif key == "switch" and not isinstance(val, bool):
                val = str(val).lower() in ("true", "1", "on", "yes")
        except Exception:
            pass
        if key == "lora":
            for e2 in api.values():
                if e2["class_type"] in ("LoraLoader", "LoraLoaderModelOnly") and "strength_model" in e2["inputs"]:
                    e2["inputs"]["strength_model"] = val
            applied[key] = val
            continue
        hit = 0
        for nid, inp in targets:
            if nid not in api:
                warnings.append("字段 " + key + " 对应的节点 " + nid + " 已不在工作流里（文件可能被改过），已跳过")
                continue
            if isinstance(api[nid].get("inputs"), dict):
                api[nid]["inputs"][inp] = val
                hit += 1
        if hit:
            applied[key] = val
    # 改名前旧模型名兼容（只处理无子目录的文件名）
    try:
        am = installed_alias_basename_map()
        if am:
            for e in api.values():
                for k, v in list(e["inputs"].items()):
                    if isinstance(v, str) and "/" not in v and "\\" not in v and v in am:
                        e["inputs"][k] = am[v]
    except Exception:
        pass
    # 模型覆盖：主干 / VAE / 文本编码器 / CLIP Vision
    ov_applied = []
    ov = overrides or {}
    role_dirs = {"main": ("checkpoints", "diffusion_models", "unet"), "vae": ("vae",),
                 "clip": ("text_encoders",), "clip_vision": ("clip_vision",)}
    for role, kval in ov.items():
        if not kval or "/" not in str(kval): continue
        d_new, nm_new = str(kval).split("/", 1)
        if role not in role_dirs or d_new not in role_dirs[role]: continue
        done = 0
        for e in api.values():
            t = e.get("class_type")
            for (inp, fdir, _r) in _LOADER_MODEL_INPUTS.get(t, []):
                if fdir == d_new and isinstance(e["inputs"].get(inp), str):
                    e["inputs"][inp] = nm_new; done += 1
        if done: ov_applied.append(role)
        else: warnings.append("没有找到可替换的 " + role + " 加载节点，覆盖未生效")
    # 移除：LoRA 节点旁路掉（主干/VAE/编码器为必需模型，不能移除）
    dis_applied = []
    rem_names = []
    for x in (disabled or []):
        b = str(x).replace("\\", "/").split("/")[-1]
        if b and b not in rem_names: rem_names.append(b)
    if rem_names:
        changed = True
        while changed:
            changed = False
            for nid in list(api.keys()):
                e = api.get(nid)
                if not e or e.get("class_type") not in ("LoraLoader", "LoraLoaderModelOnly"): continue
                ln = e["inputs"].get("lora_name")
                if isinstance(ln, str) and ln.replace("\\", "/").split("/")[-1] in rem_names:
                    mref = e["inputs"].get("model")
                    cref = e["inputs"].get("clip")
                    if not (isinstance(mref, list) and len(mref) >= 2): continue
                    for e2 in api.values():
                        if e2 is e: continue
                        for k, v in list(e2["inputs"].items()):
                            if isinstance(v, list) and len(v) >= 2 and str(v[0]) == str(nid):
                                if int(v[1]) == 0: e2["inputs"][k] = list(mref)
                                elif int(v[1]) == 1 and isinstance(cref, list) and len(cref) >= 2: e2["inputs"][k] = list(cref)
                    api.pop(nid, None); dis_applied.append(ln); changed = True
        for nm in rem_names:
            if not any(nm == str(x).replace("\\", "/").split("/")[-1] for x in dis_applied):
                warnings.append("「" + nm + "」是工作流必需的模型（非 LoRA），已忽略移除请求")
    # 追加 LoRA：在主模型加载节点后插入 LoraLoaderModelOnly 链
    extra_applied = []
    for nm in (extra or []):
        if not isinstance(nm, str) or not nm: continue
        main_nid = next((nid for nid, e in api.items() if e.get("class_type") in _MAIN_MODEL_LOADERS), None)
        if not main_nid:
            warnings.append("没找到主模型加载节点，无法追加 LoRA：" + nm); continue
        new_id = str(_wf_next_id(api))
        api[new_id] = {"class_type": "LoraLoaderModelOnly",
                       "inputs": {"model": [str(main_nid), 0], "lora_name": nm, "strength_model": 1.0}}
        for e in api.values():
            if e is api[new_id]: continue
            for k, v in list(e["inputs"].items()):
                if isinstance(v, list) and len(v) >= 2 and str(v[0]) == str(main_nid) and int(v[1]) == 0:
                    e["inputs"][k] = [new_id, 0]
        extra_applied.append(nm)
    res = {"api": api, "warnings": warnings, "applied": applied, "recipe": recipe["id"],
           "workflow": recipe.get("workflow") or recipe.get("wf_rel") or "",
           "applied_models": {"disabled": dis_applied, "extra": extra_applied, "overrides": ov_applied}}
    try: res["ui"] = api_to_ui_wf(api, recipe["id"])
    except Exception: pass
    return res

# ---------------------------------------------------------------------------
# 工作流画布：多个工作流连成一条流水线（节点=工作流/配方，连线=上游输出图片接到下游输入图片）
# ---------------------------------------------------------------------------
CANVAS_FILE = os.path.join(HERE, "canvases.json")

def load_canvases():
    try:
        d = json.load(open(CANVAS_FILE, encoding="utf-8"))
        items = d.get("items") if isinstance(d, dict) else (d if isinstance(d, list) else [])
        return [c for c in items if isinstance(c, dict) and c.get("id")] if isinstance(items, list) else []
    except Exception:
        return []

def save_canvases(items):
    tmp = CANVAS_FILE + ".tmp"
    json.dump({"items": items}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, CANVAS_FILE)
    return True

def canvas_clean(c):
    """清洗前端提交的画布数据：只保留落盘需要的字段（节点=工作流配方 + 参数，连线=from→to）"""
    if not isinstance(c, dict): return None
    cid = str(c.get("id") or "").strip() or ("cv_" + uuid.uuid4().hex[:8])
    name = str(c.get("name") or "").strip()[:60] or "未命名画布"
    nodes, seen = [], set()
    for n in (c.get("nodes") or []):
        if not isinstance(n, dict): continue
        nid = str(n.get("id") or "").strip()
        rid = str(n.get("recipe_id") or "").strip()
        if not nid or not rid or nid in seen: continue
        seen.add(nid)
        try: x, y = float(n.get("x") or 0), float(n.get("y") or 0)
        except Exception: x, y = 0.0, 0.0
        fields = n.get("fields") if isinstance(n.get("fields"), dict) else {}
        fields = {str(k): v for k, v in fields.items() if isinstance(v, (str, int, float, bool)) or v is None}
        # 每个节点的模型配置：disabled=本次从工作流移除/旁路的模型名，extra=追加的 LoRA，overrides=覆盖的主干/VAE/编码器/CLIP Vision
        disabled = []
        for _m in (n.get("disabled") or []):
            if isinstance(_m, str) and _m.strip() and _m.strip() not in disabled:
                disabled.append(_m.strip()[:260])
        extra = []
        for _m in (n.get("extra") or []):
            if isinstance(_m, str) and _m.strip() and _m.strip() not in extra:
                extra.append(_m.strip()[:260])
        ov = n.get("overrides") if isinstance(n.get("overrides"), dict) else {}
        overrides = {}
        for role in ("main", "vae", "clip", "clip_vision"):
            val = ov.get(role)
            if isinstance(val, str) and "/" in val:
                overrides[role] = val.strip()[:260]
        last_outputs = []
        for _o in (n.get("last_outputs") or [])[:6]:
            if not isinstance(_o, dict): continue
            u = str(_o.get("url") or "").strip()
            nm = str(_o.get("name") or "")
            if not u or (not u.startswith("/") and not u.startswith("http")): continue
            kd = str(_o.get("kind") or "")
            if kd not in ("image", "video"):
                kd = "video" if nm.lower().endswith(VIDEO_EXTS) else "image"
            _lo = {"kind": kd, "name": nm[:260], "url": u[:600]}
            _slot = str(_o.get("slot") or "")
            if _slot in ("start", "end"):
                _lo["slot"] = _slot
            last_outputs.append(_lo)
        nodes.append({"id": nid, "recipe_id": rid, "x": round(x), "y": round(y),
                      "title": str(n.get("title") or "")[:80], "fields": fields,
                      "disabled": disabled[:40], "extra": extra[:40], "overrides": overrides,
                      "last_outputs": last_outputs})
    edges, eseen = [], set()
    for e in (c.get("edges") or []):
        if not isinstance(e, dict): continue
        f, t = str(e.get("from") or ""), str(e.get("to") or "")
        ff = str(e.get("from_field") or "").strip()[:60]
        tf = str(e.get("to_field") or "").strip()[:60]
        if f not in seen or t not in seen or f == t: continue
        # 单个输入口只连一条（按 to + to_field 去重）；首尾帧等不同字段可各自接一条入边
        key = (t, tf)
        if key in eseen: continue
        edges = [x for x in edges if not (x["to"] == t and str(x.get("to_field") or "") == tf)]
        eseen.add(key)
        edges.append({"id": str(e.get("id") or ("e_" + uuid.uuid4().hex[:6])), "from": f, "to": t,
                      "from_field": ff, "to_field": tf})
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    return {"id": cid, "name": name, "desc": str(c.get("desc") or "")[:200], "nodes": nodes[:60], "edges": edges[:120],
            "created_at": str(c.get("created_at") or now), "updated_at": now}

def canvas_save(body):
    c = canvas_clean((body or {}).get("canvas") or body)
    if not c: return {"ok": False, "error": "画布数据不正确"}
    items = load_canvases()
    hit = next((i for i in items if i.get("id") == c["id"]), None)
    if hit:
        c["created_at"] = hit.get("created_at") or c["created_at"]
        items = [c if i.get("id") == c["id"] else i for i in items]
    else:
        items.insert(0, c)
    save_canvases(items)
    return {"ok": True, "canvas": c, "items": items}

def canvas_delete(body):
    cid = str((body or {}).get("id") or "")
    items = load_canvases()
    left = [i for i in items if i.get("id") != cid]
    if len(left) == len(items): return {"ok": False, "error": "画布不存在"}
    save_canvases(left)
    return {"ok": True, "items": left}

def canvas_reorder(body):
    """调整画布列表顺序：body.ids 给出新顺序；未列出的画布保持原相对顺序排在后面。"""
    ids = (body or {}).get("ids")
    if not isinstance(ids, list) or not ids:
        return {"ok": False, "error": "缺少画布顺序 ids"}
    items = load_canvases()
    by_id = {i.get("id"): i for i in items}
    seen, new = set(), []
    for cid in ids:
        cid = str(cid)
        if cid in by_id and cid not in seen:
            new.append(by_id[cid]); seen.add(cid)
    for i in items:
        if i.get("id") not in seen:
            new.append(i)
    if [i.get("id") for i in new] != [i.get("id") for i in items]:
        save_canvases(new)
    return {"ok": True, "items": new}


# ---------------------------------------------------------------------------
# 模型架构与组合推导：回答「这个模型能和哪些模型一起用」
# 架构族决定能否组合；已验证共现来自本机真实工作流（不是拍脑袋的清单）
# ---------------------------------------------------------------------------
BYPASSABLE_TYPES = {"LoraLoader": {0: "model", 1: "clip"},
                    "LoraLoaderModelOnly": {0: "model"}}
# 核心模型加载器：工作流没有它们就无法运行，不能从工作流去掉（只能在自由组合里换成别的模型）
CORE_LOADER_TYPES = {"CheckpointLoaderSimple", "UNETLoader", "UnetLoaderGGUF", "UnetLoaderGGUFAdvanced",
                     "CLIPLoader", "CLIPLoaderGGUF", "VAELoader", "CLIPVisionLoader"}
MAIN_DIRS = {"checkpoints", "unet", "diffusion_models"}
WAN_ARCH = {"wan", "wan21", "wan22"}

def model_arch(d, name):
    n = (name or "").lower()
    if d == "loras":
        if "wan" in n: return "wan22"
        if "illustrious" in n or "细节控" in n or "yoake" in n: return "sdxl_illustrious"
        return "sd15"
    if d in MAIN_DIRS:
        if "zimage" in n: return "zimage"
        if "wan2.1" in n or "首尾帧" in n: return "wan21"
        if "wan2.2" in n or "图生视频主模型" in n: return "wan22"
        if "illustrious" in n or "夜明" in n or "sdxl" in n: return "sdxl_illustrious"
        return "sd15"
    if d == "text_encoders":
        if "qwen" in n: return "zimage"
        if "umt5" in n: return "wan"
        return "any"
    if d == "vae":
        if "zimage" in n or "flux" in n: return "zimage"
        if "wan2.1" in n: return "wan21"
        if "wan2.2" in n: return "wan22"
        return "sd15"
    return "any"   # clip_vision / ultralytics / controlnet / ipadapter 为通用辅助件

def arch_compat(a, b):
    if a == "any" or b == "any": return True
    if a == b: return True
    return a in WAN_ARCH and b in WAN_ARCH

def model_key(d, name): return d + "/" + name

def all_known_models():
    known = {}
    for d, items in current_models().items():
        for it in items: known[it["name"]] = d
    return known

def wf_model_refs(wf_path, known=None):
    """工作流实际用到的模型（只算接线可到达的节点，悬浮/未接线节点不算）"""
    return wf_model_refs_all(wf_path, known)[0]

def wf_model_refs_all(wf_path, known=None):
    """返回 (已接入模型列表含节点id, 未接入节点数)；用采样器等输出节点回溯连线，避免把悬浮节点算进来"""
    if not os.path.isfile(wf_path): return [], 0
    try: wf = json.load(open(wf_path, encoding="utf-8"))
    except Exception: return [], 0
    if known is None: known = all_known_models()
    try:
        api, key_to_nid, _ = build_api(wf)
    except Exception:
        return [], 0
    # 输出节点：SaveImage / PreviewImage / VHS 等，或没有任何出边的端点
    targets = {nid for nid, e in api.items()
               if any(k in e["class_type"] for k in ("Save", "Preview", "VHS_"))}
    if not targets:
        targets = {nid for nid in api if not any(
            isinstance(v, list) and len(v) == 2 and v[0] == nid
            for e in api.values() for v in e["inputs"].values())}
    seen, stack = set(), list(targets)
    while stack:
        nid = stack.pop()
        if nid in seen or nid not in api: continue
        seen.add(nid)
        for v in api[nid]["inputs"].values():
            if isinstance(v, list) and len(v) == 2: stack.append(str(v[0]))
    nodes = {str(n["id"]): n for n in wf.get("nodes", [])}
    # 改名前 / 改名后的模型名都识别：工作流里写旧名时自动解析到当前文件名
    alias = model_alias_basename_map()
    # 未安装的模型（如 upscale_models/4x-UltraSharp.pth）也按加载节点类型归到对应目录，便于提示缺失并提供下载
    loader_dir = {"UpscaleModelLoader": "upscale_models", "CLIPVisionLoader": "clip_vision",
                  "VAELoader": "vae", "CLIPLoader": "text_encoders", "CLIPLoaderGGUF": "text_encoders",
                  "UNETLoader": "diffusion_models", "UnetLoaderGGUF": "diffusion_models",
                  "CheckpointLoaderSimple": "checkpoints",
                  "LoraLoader": "loras", "LoraLoaderModelOnly": "loras"}
    out, used, unreferenced = [], set(), 0
    for nid, e in api.items():
        t = e["class_type"]
        vals = [v for k, v in e["inputs"].items() if k in (WIDGET_MAP.get(t) or []) and isinstance(v, str)]
        for v in vals:
            vv = v if v in known else alias.get(v, v)
            if vv in known:
                k = model_key(known[vv], vv)
                if nid in seen and k not in used:
                    used.add(k)
                    out.append({"key": k, "dir": known[vv], "name": vv, "type": t,
                                "node": nid, "bypassable": t in BYPASSABLE_TYPES})
                elif nid not in seen:
                    unreferenced += 1
            else:
                d0 = loader_dir.get(t)
                if d0 and vv.lower().endswith((".safetensors", ".gguf", ".pth", ".pt", ".ckpt", ".bin")):
                    k = model_key(d0, vv)
                    if nid in seen and k not in used:
                        used.add(k)
                        out.append({"key": k, "dir": d0, "name": vv, "type": t,
                                    "node": nid, "bypassable": t in BYPASSABLE_TYPES, "missing": True})
                    elif nid not in seen:
                        unreferenced += 1
    return out, unreferenced

def recipe_wf_path(recipe):
    r = recipe
    if r.get("i2i_from"):
        base = next((x for x in RECIPES if x["id"] == r["i2i_from"]), None)
        if base: r = base
    f = (r.get("workflow") or "").replace("（图生图派生）", "")
    return wf_template_path(f) or os.path.join(WF_DIR, os.path.basename(f))

def build_combos():
    """扫描全部工作流，产出模型元数据 + 已验证共现 + 每个配方实际用到的模型"""
    known = all_known_models()
    models = {}
    for d, items in current_models().items():
        for it in items:
            k = model_key(d, it["name"])
            models[k] = {"dir": d, "name": it["name"], "arch": model_arch(d, it["name"]),
                         "installed": True, "size": it.get("size"),
                         "addable": d == "loras" and model_arch(d, it["name"]) != "any",
                         "bypassable": False, "verified": [], "workflows": []}
    by_wf = {}
    for f, fpath in iter_workflow_paths().items():
        refs = wf_model_refs(fpath, known)
        keys = [x["key"] for x in refs]
        by_wf[f] = keys
        for x in refs:
            k = x["key"]
            if k not in models:
                models[k] = {"dir": x["dir"], "name": x["name"],
                             "arch": model_arch(x["dir"], x["name"]), "installed": False,
                             "addable": False, "bypassable": False, "verified": [], "workflows": []}
            if x["bypassable"]: models[k]["bypassable"] = True
            if f not in models[k]["workflows"]: models[k]["workflows"].append(f)
        for i, a in enumerate(keys):
            for b in keys[i+1:]:
                for x, y in ((a, b), (b, a)):
                    if not any(v["with"] == y and v["workflow"] == f for v in models[x]["verified"]):
                        models[x]["verified"].append({"with": y, "workflow": f})
    recipe_models = {r["id"]: [x["key"] for x in wf_model_refs(recipe_wf_path(r), known)] for r in RECIPES}
    # 从 config 工作流载入的自定义配方：模型清单已保存在配方里（wf_models）
    for r in load_wf_recipes():
        keys = []
        for m in (r.get("wf_models") or []):
            if not isinstance(m, (list, tuple)) or len(m) < 2: continue
            d0, n0 = str(m[0]), str(m[1])
            if not d0 or not n0: continue
            k = model_key(d0, n0)
            if k not in models:
                models[k] = {"dir": d0, "name": n0, "arch": model_arch(d0, n0), "installed": False,
                             "addable": False, "bypassable": d0 == "loras", "verified": [], "workflows": []}
            elif d0 == "loras":
                models[k]["bypassable"] = True
                if k not in known:
                    models[k]["addable"] = model_arch(d0, n0) != "any"
            keys.append(k)
        recipe_models[r["id"]] = keys
    return {"models": models, "by_workflow": by_wf, "recipe_models": recipe_models}

_COMBOS_CACHE = {"ts": 0.0, "data": None}
def combos():
    if _COMBOS_CACHE["data"] is None or time.time() - _COMBOS_CACHE["ts"] > 60:
        _COMBOS_CACHE["data"] = build_combos()
        _COMBOS_CACHE["ts"] = time.time()
    return _COMBOS_CACHE["data"]

def find_model_nodes(api, name):
    return [nid for nid, e in api.items()
            if any(isinstance(v, str) and v == name for v in e["inputs"].values())]

def _passthrough_map(api, nid, e):
    """计算节点被旁路时「输出槽 -> 上游来源连线」的映射。
    返回 (mapping, ok)：ok=False 表示有下游用到了无法旁路的输出槽（该节点不能去掉）。
    无下游引用时返回 ({}, True)，直接删除即可。"""
    t = e["class_type"]
    in_defs, out_defs = NODE_PORT_DEFS.get(t, ([], []))
    inputs = e["inputs"]
    used_slots = set()
    for other_nid, other in api.items():
        if other_nid == nid: continue
        for v in other["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(nid):
                used_slots.add(int(v[1]))
    if not used_slots:
        return {}, True
    if t in BYPASSABLE_TYPES:
        m = {}
        for out_port, in_name in BYPASSABLE_TYPES[t].items():
            src = inputs.get(in_name)
            if isinstance(src, list) and len(src) == 2: m[out_port] = list(src)
        return m, all(s in m for s in used_slots)
    mapping = {}
    for slot in used_slots:
        if slot >= len(out_defs): return {}, False
        oname, otype = out_defs[slot]
        src = None
        for in_name, itype in in_defs:
            if itype != otype: continue
            v = inputs.get(in_name)
            if isinstance(v, list) and len(v) == 2:
                src = list(v); break
        if src is None: return {}, False
        mapping[slot] = src
    return mapping, True

def prune_orphan_nodes(api):
    """删除不再被任何输出节点（Save/Preview/VHS）依赖的孤立节点"""
    if not isinstance(api, dict) or not api: return []
    targets = [nid for nid, e in api.items() if any(k in e.get("class_type", "") for k in ("Save", "Preview", "VHS_"))]
    if not targets: return []
    reach, stack = set(), list(targets)
    while stack:
        nid = stack.pop()
        if nid in reach or nid not in api: continue
        reach.add(nid)
        for v in api[nid].get("inputs", {}).values():
            if isinstance(v, list) and len(v) == 2:
                stack.append(str(v[0]))
    dead = [nid for nid in list(api) if nid not in reach]
    for nid in dead: del api[nid]
    return dead

def _cascade_remove(api, root_nid):
    """删除 root_nid；其下游节点能旁路（同类型输入直通）就旁路，不能旁路的随根一起删并继续向下传播。
    用于细节控检测器这类没有输入源头的可选分支。返回 (删除的节点, 被旁路的节点)"""
    remove = [root_nid]
    bypassed = []
    qi = 0
    while qi < len(remove):
        rid = remove[qi]; qi += 1
        consumers = []
        for cid, ce in api.items():
            if cid in remove: continue
            for v in ce.get("inputs", {}).values():
                if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(rid):
                    consumers.append(cid); break
        for cid in consumers:
            if cid in remove: continue
            ce = api.get(cid)
            if not ce: continue
            mapping, ok = _passthrough_map(api, cid, ce)
            if ok:
                rset = {str(x) for x in remove}
                for slot, src in mapping.items():
                    if str(src[0]) in rset: ok = False; break
            if ok:
                for other_nid, other in api.items():
                    if other_nid == cid: continue
                    for k, v in other.get("inputs", {}).items():
                        if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(cid) and int(v[1]) in mapping:
                            other["inputs"][k] = list(mapping[int(v[1])])
                bypassed.append((cid, ce.get("class_type", "")))
                del api[cid]
            else:
                remove.append(cid)
    for rid in remove:
        if rid in api: del api[rid]
    return remove, bypassed

def disable_models(api, disabled, warnings):
    """把模型从本次调用的工作流中去掉（不改动磁盘文件）：
    - LoRA：摘掉 LoraLoader 并把上下游接回；
    - 细节控 / IPAdapter / 放大 等带同类型直通输入的节点：通用旁路（输出直接接上游同类型输入），并清理孤立分支；
    - 主干/VAE/编码器等必需 loader 无法旁路：保留并给出提示（可在自由组合里换模型）。"""
    done = []
    for name in (disabled or []):
        nids = find_model_nodes(api, name)
        if not nids:
            continue  # 不在当前工作流 / 已被覆盖替换：无需处理，也不算错误
        removed_any = False
        for nid in list(nids):
            e = api.get(nid)
            if not e: continue
            t = e["class_type"]
            mapping, ok = _passthrough_map(api, nid, e)
            if ok:
                for other_nid, other in api.items():
                    if other_nid == nid: continue
                    for k, v in other["inputs"].items():
                        if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(nid) and int(v[1]) in mapping:
                            other["inputs"][k] = list(mapping[int(v[1])])
                del api[nid]
                removed_any = True
                continue
            if t in CORE_LOADER_TYPES:
                msg = f"「{name}」是必需节点（{t}），无法从本次工作流去掉；想换掉它请在「全部模型 · 自由组合」里选其他已装模型"
                if msg not in warnings: warnings.append(msg)
                continue
            # 可选分支源头（如细节控检测器 UltralyticsDetectorProvider）：连带清理整条分支，
            # 中间节点能旁路的（DetailerForEach 等）自动旁路接回主链
            rmv, _byp = _cascade_remove(api, nid)
            if rmv: removed_any = True
        if removed_any:
            prune_orphan_nodes(api)
            if name not in done: done.append(name)
    return done

def add_models(api, extra, recipe_id, warnings, overrides=None):
    """追加 LoRA 到采样器 MODEL 链路（放开选择：所有已装 LoRA 都可追加，架构不同仅提示）"""
    cm = combos()["models"]
    main_arch = None
    ov_main = (overrides or {}).get("main") if isinstance(overrides, dict) else None
    if ov_main and ov_main in cm and cm[ov_main].get("dir") in MAIN_DIRS:
        main_arch = cm[ov_main].get("arch")
    if not main_arch:
        for k in combos()["recipe_models"].get(recipe_id, []):
            m = cm.get(k)
            if m and m["dir"] in MAIN_DIRS: main_arch = m["arch"]; break
    done = []
    for name in (extra or []):
        m = next((v for v in cm.values() if v["name"] == name), None)
        if not m or not m["installed"]:
            warnings.append(f"追加模型 {name} 未安装"); continue
        if not m["addable"]:
            warnings.append(f"{name} 暂不支持自动追加（当前仅 LoRA 可自动接入）"); continue
        if main_arch and not arch_compat(main_arch, m["arch"]):
            # 自由组合模式：不再拦截，给出醒目的不匹配提示，由用户自行决定
            warnings.append(f"注意：{name} 属于 {m['arch']} 架构，与当前主干 {main_arch} 不匹配，已按你的选择追加，出图可能异常")
        ks = [(nid, e) for nid, e in api.items()
              if e["class_type"] in ("KSampler", "KSamplerAdvanced") and isinstance(e["inputs"].get("model"), list)]
        if not ks:
            warnings.append("找不到采样器 MODEL 连线，无法追加 LoRA"); continue
        src = list(ks[0][1]["inputs"]["model"])
        clip_src = None
        for ce in api.values():
            if ce["class_type"] == "CLIPTextEncode" and isinstance(ce["inputs"].get("clip"), list):
                clip_src = list(ce["inputs"]["clip"]); break
        i = 9020
        while str(i) in api: i += 1
        new_id = str(i)
        for other in api.values():
            for k, v in other["inputs"].items():
                if k == "model" and isinstance(v, list) and len(v) == 2 and v == src:
                    other["inputs"][k] = [new_id, 0]
        if clip_src:
            for other in api.values():
                for k, v in other["inputs"].items():
                    if k == "clip" and isinstance(v, list) and len(v) == 2 and v == clip_src:
                        other["inputs"][k] = [new_id, 1]
            api[new_id] = {"class_type": "LoraLoader", "inputs": {
                "model": src, "clip": clip_src, "lora_name": name,
                "strength_model": 0.8, "strength_clip": 0.8}}
        else:
            api[new_id] = {"class_type": "LoraLoaderModelOnly", "inputs": {
                "model": src, "lora_name": name, "strength_model": 0.8}}
        done.append(name)
    return done

LOADER_CLASSES = {
    "CheckpointLoaderSimple": ("ckpt_name", {"checkpoints"}),
    "UNETLoader": ("unet_name", {"diffusion_models", "unet"}),
    "UnetLoaderGGUF": ("unet_name", {"diffusion_models", "unet"}),
    "UnetLoaderGGUFAdvanced": ("unet_name", {"diffusion_models", "unet"}),
    "CLIPLoader": ("clip_name", {"text_encoders"}),
    "CLIPLoaderGGUF": ("clip_name", {"text_encoders"}),
    "VAELoader": ("vae_name", {"vae"}),
    "CLIPVisionLoader": ("clip_name", {"clip_vision"}),
}

ROLE_LOADERS = {
    "main": {"CheckpointLoaderSimple", "UNETLoader", "UnetLoaderGGUF", "UnetLoaderGGUFAdvanced"},
    "vae": {"VAELoader"},
    "clip": {"CLIPLoader", "CLIPLoaderGGUF"},
    "clip_vision": {"CLIPVisionLoader"},
}
ROLE_LABEL = {"main": "主干加载器", "vae": "独立 VAE 加载器", "clip": "文本编码器加载器", "clip_vision": "CLIP Vision 加载器"}

def override_models(api, overrides, warnings):
    """按用户选择覆盖主干/VAE/文本编码器/CLIP Vision 等模型（模型自由组合）。
    overrides: {"main": "dir/name", "vae": "dir/name", "clip": "dir/name", "clip_vision": "dir/name"}
    返回实际生效的 dict。"""
    applied = {}
    cm = combos()["models"]
    if not isinstance(overrides, dict): return applied
    for role in ("main", "vae", "clip", "clip_vision"):
        raw = overrides.get(role)
        if not raw: continue
        meta = cm.get(raw) if raw in cm else next((v for v in cm.values() if v.get("name") == raw), None)
        if not meta or not meta.get("installed"):
            warnings.append(f"覆盖模型 {raw} 未安装，已跳过"); continue
        d, nm = meta["dir"], meta["name"]
        loaders = [(nid, e) for nid, e in api.items() if e.get("class_type") in ROLE_LOADERS[role]]
        if not loaders:
            warnings.append(f"当前工作流没有{ROLE_LABEL[role]}，{nm} 覆盖未生效"); continue
        nid, e = loaders[0]
        t = e["class_type"]; inp_key, ok_dirs = LOADER_CLASSES[t]
        if d not in ok_dirs:
            warnings.append(f"{nm} 不能替换 {t}（该节点需要 {'/'.join(sorted(ok_dirs))} 目录的模型）")
            continue
        e["inputs"][inp_key] = nm
        applied[role] = d + "/" + nm
    return applied

def apply_model_selection(res, recipe_id, disabled, extra, overrides=None):
    if res.get("error"): return res
    warnings = list(res.get("warnings") or [])
    # 模板里还写着改名前旧名时，自动换成当前文件名（只替换当前已安装的改名后文件名，远程用原名时不受影响）
    try:
        _am = installed_alias_basename_map()
        if _am:
            for _e in res["api"].values():
                for _k, _v in list(_e.get("inputs", {}).items()):
                    if isinstance(_v, str) and _v in _am:
                        _e["inputs"][_k] = _am[_v]
    except Exception:
        pass
    ov = override_models(res["api"], overrides or {}, warnings)
    d = disable_models(res["api"], disabled, warnings)
    a = add_models(res["api"], extra, recipe_id, warnings, overrides=overrides)
    res["warnings"] = warnings
    res["applied_models"] = {"disabled": d, "extra": a, "overrides": ov}
    # 同步产出「界面格式」工作流：ComfyUI 前端只能打开 node-graph 格式，
    # 直接存 API prompt 会触发 TypeError: Cannot read properties of undefined (reading 'setGraph')
    try:
        res["ui"] = api_to_ui_wf(res["api"], recipe_id)
    except Exception as ex:
        res["ui_error"] = str(ex)
    return res

# ---------------------------------------------------------------------------
# 界面格式工作流生成：把 API prompt 还原成 ComfyUI 前端可载入的 node-graph
# ---------------------------------------------------------------------------
NODE_PORT_DEFS = {
    "CheckpointLoaderSimple": ([], [("模型", "MODEL"), ("CLIP", "CLIP"), ("VAE", "VAE")]),
    "UNETLoader": ([], [("模型", "MODEL")]),
    "UnetLoaderGGUF": ([], [("模型", "MODEL")]),
    "UnetLoaderGGUFAdvanced": ([], [("模型", "MODEL")]),
    "CLIPLoader": ([], [("CLIP", "CLIP")]),
    "CLIPLoaderGGUF": ([], [("CLIP", "CLIP")]),
    "VAELoader": ([], [("VAE", "VAE")]),
    "CLIPVisionLoader": ([], [("CLIP", "CLIP_VISION")]),
    "LoraLoader": ([("model", "MODEL"), ("clip", "CLIP")], [("模型", "MODEL"), ("CLIP", "CLIP")]),
    "LoraLoaderModelOnly": ([("model", "MODEL")], [("模型", "MODEL")]),
    "CLIPTextEncode": ([("clip", "CLIP")], [("条件", "CONDITIONING")]),
    "ConditioningZeroOut": ([("conditioning", "CONDITIONING")], [("条件", "CONDITIONING")]),
    "CLIPSetLastLayer": ([("clip", "CLIP")], [("CLIP", "CLIP")]),
    "ModelSamplingAuraFlow": ([("model", "MODEL")], [("模型", "MODEL")]),
    "ModelSamplingSD3": ([("model", "MODEL")], [("模型", "MODEL")]),
    "KSampler": ([("model", "MODEL"), ("positive", "CONDITIONING"), ("negative", "CONDITIONING"), ("latent_image", "LATENT")], []),
    "KSamplerAdvanced": ([("model", "MODEL"), ("positive", "CONDITIONING"), ("negative", "CONDITIONING"), ("latent_image", "LATENT")], []),
    "EmptyLatentImage": ([], [("Latent", "LATENT")]),
    "EmptySD3LatentImage": ([], [("Latent", "LATENT")]),
    "LoadImage": ([], [("图像", "IMAGE"), ("遮罩", "MASK")]),
    "ImageScale": ([("image", "IMAGE")], [("图像", "IMAGE")]),
    "VAEEncode": ([("pixels", "IMAGE"), ("vae", "VAE")], [("Latent", "LATENT")]),
    "VAEDecode": ([("samples", "LATENT"), ("vae", "VAE")], [("图像", "IMAGE")]),
    "SaveImage": ([("images", "IMAGE")], []),
    "PreviewImage": ([("images", "IMAGE")], []),
    "CreateVideo": ([("images", "IMAGE"), ("audio", "AUDIO")], [("视频", "VIDEO")]),
    "SaveVideo": ([("video", "VIDEO")], []),
    "ImageFromBatch": ([("image", "IMAGE")], [("图像", "IMAGE")]),
    "Wan22ImageToVideoLatent": ([("vae", "VAE"), ("start_image", "IMAGE")], [("Latent", "LATENT")]),
    "WanFirstLastFrameToVideo": ([("positive", "CONDITIONING"), ("negative", "CONDITIONING"), ("vae", "VAE"),
                                  ("clip_vision_start_image", "CLIP_VISION_OUTPUT"), ("clip_vision_end_image", "CLIP_VISION_OUTPUT"),
                                  ("start_image", "IMAGE"), ("end_image", "IMAGE")], [("Latent", "LATENT")]),
    "CLIPVisionEncode": ([("clip_vision", "CLIP_VISION"), ("image", "IMAGE")], [("CLIP视觉输出", "CLIP_VISION_OUTPUT")]),
    "IPAdapterUnifiedLoader": ([("model", "MODEL")], [("模型", "MODEL"), ("IPAdapter", "IPADAPTER")]),
    "IPAdapterAdvanced": ([("model", "MODEL"), ("ipadapter", "IPADAPTER"), ("image", "IMAGE")], [("模型", "MODEL")]),
    "UltralyticsDetectorProvider": ([], [("边界框检测器", "BBOX_DETECTOR")]),
    "BboxDetectorSEGS": ([("bbox_detector", "BBOX_DETECTOR"), ("image", "IMAGE")], [("SEGS", "SEGS")]),
    "DetailerForEach": ([("image", "IMAGE"), ("segs", "SEGS"), ("model", "MODEL"), ("clip", "CLIP"), ("vae", "VAE"),
                          ("positive", "CONDITIONING"), ("negative", "CONDITIONING")], [("图像", "IMAGE")]),
    "ComfySwitchNode": ([("on_false", "ANY"), ("on_true", "ANY"), ("switch", "COMBO")], [("output", "ANY")]),
    "UpscaleModelLoader": ([], [("模型", "UPSCALE_MODEL")]),
    "ImageUpscaleWithModel": ([("upscale_model", "UPSCALE_MODEL"), ("image", "IMAGE")], [("图像", "IMAGE")]),
    "ImageScaleBy": ([("image", "IMAGE")], [("图像", "IMAGE")]),
    "FaceDetailer": ([("image", "IMAGE"), ("model", "MODEL"), ("clip", "CLIP"), ("vae", "VAE"),
                      ("positive", "CONDITIONING"), ("negative", "CONDITIONING"), ("bbox_detector", "BBOX_DETECTOR")],
                     [("图像", "IMAGE")]),
}

def api_to_ui_wf(api, recipe_id=None):
    """API prompt -> ComfyUI node-graph 格式（与模板文件同一套字段）"""
    norm, idmap = {}, {}
    for i, (old_id, e) in enumerate(api.items(), 1):
        norm[str(i)] = e
        idmap[str(old_id)] = str(i)

    nodes, links, link_id = {}, [], 0
    for nid, e in norm.items():
        t = e["class_type"]
        in_defs, out_defs = NODE_PORT_DEFS.get(t, ([], []))
        wnames = [n for n in (WIDGET_MAP.get(t) or []) if n]
        # 端口表：连线端口
        port = {}
        for name, typ in in_defs:
            port[name] = {"name": name, "type": typ, "link": None}
        widgets = []
        for nm in (WIDGET_MAP.get(t) or []):
            if nm is None:
                widgets.append("randomize"); continue
            if nm in e["inputs"]:
                widgets.append(e["inputs"][nm])
        outs = [{"name": nm, "type": typ, "slot_index": i, "links": []}
                for i, (nm, typ) in enumerate(out_defs)]
        nodes[nid] = {"node": {"id": int(nid), "type": t, "pos": [0, 0], "size": [320, 160],
                               "flags": {}, "order": int(nid), "mode": 0,
                               "inputs": [], "outputs": outs,
                               "properties": {}, "widgets_values": widgets},
                      "_port": port, "_out": out_defs}

    # 填连线
    for nid, info in nodes.items():
        e = norm[nid]; t = info["node"]["type"]
        for in_name, _ in list(info["_port"].items()):
            v = e["inputs"].get(in_name)
            if not (isinstance(v, list) and len(v) == 2): continue
            src = idmap.get(str(v[0]))
            if not src or src not in nodes: continue
            src_t = nodes[src]["node"]["type"]
            _, src_outs = NODE_PORT_DEFS.get(src_t, ([], []))
            slot = int(v[1])
            typ = src_outs[slot][1] if slot < len(src_outs) else "ANY"
            link_id += 1
            links.append([link_id, int(src), slot, int(nid), 0, typ])
            info["_port"][in_name]["link"] = link_id
            if slot < len(nodes[src]["node"]["outputs"]):
                nodes[src]["node"]["outputs"][slot].setdefault("links", []).append(link_id)

    # inputs 数组 = 连线端口（按 __init__ 顺序）+ widget 端口
    for nid, info in nodes.items():
        t = info["node"]["type"]
        in_defs, _ = NODE_PORT_DEFS.get(t, ([], []))
        arr = [info["_port"][name] for name, _ in in_defs]
        for nm in [x for x in (WIDGET_MAP.get(t) or []) if x]:
            arr.append({"name": nm, "type": "COMBO", "widget": {"name": nm}, "link": None})
        info["node"]["inputs"] = arr

    # 修正每个连线的目标端口序号
    for l in links:
        dst_id = str(l[3]); src_id = str(l[1])
        name = next((k for k, p in nodes[dst_id]["_port"].items() if p["link"] == l[0]), None)
        if name is None: continue
        l[4] = next((i for i, p in enumerate(nodes[dst_id]["node"]["inputs"]) if p.get("name") == name), 0)

    out_nodes = [info["node"] for _, info in sorted(nodes.items(), key=lambda kv: int(kv[0]))]
    for idx, n in enumerate(out_nodes):
        n["pos"] = [(idx % 3) * 400, (idx // 3) * 260]
    return {"id": str(uuid.uuid4()), "revision": 0, "last_node_id": len(out_nodes) or 1,
            "last_link_id": link_id, "nodes": out_nodes, "links": links, "groups": [],
            "config": {}, "extra": {}, "version": 0.4}

# ---------------------------------------------------------------------------
# 长视频动作分镜：把 2 秒极速图生视频按「末帧接下一段首帧」串成 10s / 15s
# 单段显存恒定，段间共享模型加载，最后帧序列一次补帧放大并编码成一条视频
# ---------------------------------------------------------------------------
LONG_VIDEO_ACTIONS = {
    "下蹲拔剑": {
        5: [
            "快速深蹲下蹲，双膝大幅弯曲，身体明显下沉，右手猛地探向腰间剑柄",
            "蹲身握紧剑柄，用力猛抽长剑出鞘，剑锋划出寒光，身体随势起身",
            "挺身高举长剑，剑尖直指前方，白纱与长发剧烈扬起",
            "横剑大力挥斩，身体随剑转身，剑光划出大幅圆弧",
            "收剑斜垂于身侧，抬眸定格，衣袂回落",
        ],
        8: [
            "快速弯腰探手，右手猛地抓向腰间剑柄",
            "双膝大幅弯曲深蹲，身体明显下沉，重心压低",
            "蹲身五指扣紧剑柄，肩背发力蓄势",
            "猛地拔剑出鞘，剑锋带出明亮寒光，身体向上弹起",
            "挺直起身，持剑高举过头，长发白纱向上飞起",
            "横剑向前大力挥斩，剑光划出宽大弧线",
            "借势转身再挥一剑，剑气掀动衣袂长发",
            "收剑斜垂身侧，抬眸定格，衣袂缓缓落定",
        ],
        12: [
            "快速探手，右手抓向腰间剑柄",
            "双膝弯曲，明显下蹲，身体压低",
            "深蹲到底，五指扣紧剑柄",
            "肩背发力，猛地抽剑出鞘",
            "剑锋出鞘划出寒光，身体向上直起",
            "挺身高举长剑，剑尖指向上方",
            "双臂用力横剑挥斩，划出大幅圆弧",
            "借势侧身回转，剑锋划出第二道弧光",
            "反手斜劈，剑光掠过身前",
            "转身收剑，剑尖斜垂",
            "抬眸向前，衣袂缓缓回落",
            "持剑定格，眼神凌厉",
        ],
    },
    "通用动作": {
        5: [
            "快速抬眸，肩背舒展，向前迈出一步",
            "身体大幅侧转，抬手挥袖，衣袂翻飞",
            "向前跨步并转身，长发随惯性扬起",
            "抬手定格于胸前，目光转向远方",
            "放下手臂，神态沉静，衣袂落定",
        ],
        8: [
            "快速抬眸，肩背舒展，向前迈出一步",
            "身体重心大幅侧移，右手抬起",
            "左肩有力回转，目光移向侧前方",
            "向前跨出半步，薄纱长裙铺展",
            "抬手过肩划出大弧线，衣袖翻飞",
            "借势侧身回转，长发扬起",
            "手腕收势，动作渐缓",
            "定格远望，衣袂落定",
        ],
        12: [
            "快速抬眸，向前迈步",
            "身体侧转，右手抬起",
            "手臂划出弧线，衣袖翻飞",
            "向前跨步，长发扬起",
            "侧身回转，目光转向前方",
            "抬手过肩，大幅挥袖",
            "重心下沉，旋身半圈",
            "起身展臂，薄纱铺展",
            "收手于胸前，定格凝视",
            "手腕轻转，衣袂飘落",
            "缓缓抬眸，神态沉静",
            "定格远望，光影流动",
        ],
    },
}

def generate_long_video_workflow(fields):
    fields = fields or {}
    try:
        dur = int(float(fields.get("duration") or 10))
    except Exception:
        dur = 10
    if dur not in (10, 15):
        dur = 10
    pace = str(fields.get("pace") or "紧凑").strip()
    if pace not in ("紧凑", "标准"):
        pace = "紧凑"
    if pace == "紧凑":
        nseg, frames = (8, 9) if dur == 10 else (12, 9)
    else:
        nseg, frames = (5, 13) if dur == 10 else (8, 13)
    last_idx = frames - 1
    action = str(fields.get("action") or "下蹲拔剑").strip() or "下蹲拔剑"
    base_prompt = str(fields.get("prompt") or "").strip() or (
        "古风仙侠写实风格，清冷绝美的东方女子，白色薄纱长裙，云雾缭绕，逆光勾勒发丝，电影级光影，超高细节")
    negative = str(fields.get("negative") or "").strip() or (
        "过曝，色调艳丽，静态，模糊，低质量，畸形，多余的手指，字幕，水印，人物变形，闪烁")
    image = str(fields.get("image") or "1.png").strip() or "1.png"
    try:
        steps = max(1, min(20, int(float(fields.get("steps") or 8))))
        cfg = float(fields.get("cfg") or 2.0)
        seed = int(float(fields.get("seed") or -1))
    except Exception:
        steps, cfg, seed = 8, 2.0, -1

    # 复用 2 秒极速工作流的模型加载链路（名称随用户工作流/覆盖自动保持一致）
    base = generate_workflow("wf_c8c8274e", fields)
    if base.get("error"):
        return base
    tpl_api = base["api"]
    by_type = {}
    for _nid, _e in tpl_api.items():
        by_type.setdefault(_e["class_type"], []).append((_nid, _e))
    def _pick(ct, fallback_id):
        lst = by_type.get(ct) or []
        for nid, e in lst:
            if nid == fallback_id:
                return copy.deepcopy(e)
        return copy.deepcopy(lst[0][1]) if lst else None
    shared = {
        "1": _pick("UnetLoaderGGUF", "1"),
        "2": _pick("CLIPLoaderGGUF", "2"),
        "3": _pick("VAELoader", "3"),
        "4": _pick("LoadImage", "4"),
        "5": _pick("LoraLoaderModelOnly", "5"),
        "7": _pick("ModelSamplingSD3", "7"),
        "9": _pick("CLIPTextEncode", "9"),
        "16": _pick("FrameInterpolationModelLoader", "16"),
    }
    api = {k: v for k, v in shared.items() if v}
    if "4" in api:
        api["4"]["inputs"]["image"] = image
    if "9" in api:
        api["9"]["inputs"]["text"] = negative
    if "16" in api:
        api["16"]["inputs"]["model_name"] = "rife_v4.26.safetensors"

    # 首帧等比留边 512×512（避免竖图被中心裁掉头脚）+ 2× 真超分模型（恢复人脸细节，防段间累积模糊）
    api["50"] = {"class_type": "ResizeAndPadImage",
                 "inputs": {"image": ["4", 0], "target_width": 512, "target_height": 512,
                            "padding_color": "black", "interpolation": "lanczos"}}
    api["51"] = {"class_type": "UpscaleModelLoader",
                 "inputs": {"model_name": "RealESRGAN_x2plus.pth"}}

    # 分镜文本：自定义（用 | 或换行分隔）优先，否则用动作预设
    custom = str(fields.get("segments") or "").strip()
    if custom:
        parts = [p.strip() for p in custom.replace("\n", "|").split("|") if p.strip()]
        seg_actions = [(parts[i % len(parts)] if i < len(parts) else parts[-1]) for i in range(nseg)]
    else:
        preset = LONG_VIDEO_ACTIONS.get(action) or LONG_VIDEO_ACTIONS["下蹲拔剑"]
        seg_actions = list(preset.get(nseg) or preset.get(8) or preset[5])
        if len(seg_actions) < nseg:
            seg_actions = [seg_actions[i % len(seg_actions)] for i in range(nseg)]

    prev_start = "50"
    acc = None
    for i in range(nseg):
        b = 100 + i * 10
        api[str(b)] = {"class_type": "CLIPTextEncode",
                       "inputs": {"clip": ["2", 0], "text": seg_actions[i] + "；" + base_prompt}}
        api[str(b + 1)] = {"class_type": "Wan22ImageToVideoLatent",
                           "inputs": {"vae": ["3", 0], "start_image": [prev_start, 0],
                                      "width": 512, "height": 512, "length": frames, "batch_size": 1}}
        if seed < 0:
            if i == 0:
                _base_seed = random.randint(0, 2**63 - 1)
            sd = (_base_seed + i * 101) % (2**63 - 1)
        else:
            sd = (seed + i * 101) % (2**63 - 1)
        api[str(b + 2)] = {"class_type": "KSampler",
                           "inputs": {"model": ["7", 0], "positive": [str(b), 0], "negative": ["9", 0],
                                      "latent_image": [str(b + 1), 0], "seed": sd, "steps": steps,
                                      "cfg": cfg, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}}
        api[str(b + 3)] = {"class_type": "VAEDecode",
                           "inputs": {"samples": [str(b + 2), 0], "vae": ["3", 0]}}
        if i < nseg - 1:
            api[str(b + 4)] = {"class_type": "ImageFromBatch",
                               "inputs": {"image": [str(b + 3), 0], "batch_index": last_idx, "length": 1}}
            # 末帧先做一次 2× 真超分再缩回 512，抵消反复 VAE 编解码造成的脸部累积模糊
            api[str(b + 7)] = {"class_type": "ImageUpscaleWithModel",
                               "inputs": {"upscale_model": ["51", 0], "image": [str(b + 4), 0]}}
            api[str(b + 8)] = {"class_type": "ImageScale",
                               "inputs": {"image": [str(b + 7), 0], "width": 512, "height": 512,
                                          "upscale_method": "lanczos", "crop": "disabled"}}
            prev_start = str(b + 8)
            take_id = str(b + 5)
            api[take_id] = {"class_type": "ImageFromBatch",
                            "inputs": {"image": [str(b + 3), 0], "batch_index": 1, "length": last_idx}}
        else:
            take_id = str(b + 3)
        if acc is None:
            acc = take_id
        else:
            api[str(b + 6)] = {"class_type": "ImageBatch",
                               "inputs": {"image1": [acc, 0], "image2": [take_id, 0]}}
            acc = str(b + 6)

    total_frames = frames + (nseg - 1) * last_idx
    expected_out = 4 * total_frames - 3
    fps = round(expected_out / float(dur), 3)
    # 汇总帧先 2× 真超分到 1024×1024，再 RIFE 4× 补帧，人脸细节清晰
    api["899"] = {"class_type": "ImageUpscaleWithModel",
                  "inputs": {"upscale_model": ["51", 0], "image": [acc, 0]}}
    api["900"] = {"class_type": "FrameInterpolate",
                  "inputs": {"interp_model": ["16", 0], "images": ["899", 0], "multiplier": 4}}
    api["902"] = {"class_type": "CreateVideo", "inputs": {"images": ["900", 0], "fps": fps}}
    api["903"] = {"class_type": "SaveVideo",
                  "inputs": {"video": ["902", 0], "filename_prefix": "视频/长视频动作",
                             "format": "auto", "codec": "auto"}}
    return {"api": api, "warnings": [], "duration": dur, "segments": nseg, "fps": fps}

LONG_VIDEO_ACTIONS_14B = {
    "下蹲拔剑": {
        2: [
            "人物站在云雾山巅，缓缓屈膝下蹲蓄力，右手握紧腰间剑柄，白色长裙与发丝随风轻摆，镜头缓慢推进，保持面部五官清晰一致",
            "人物猛然起身，右手拔剑出鞘，剑身寒光四射，长发与衣袂飞扬，镜头环绕推进，定格持剑亮相，保持面部五官清晰一致",
        ],
        3: [
            "人物站立于山巅，缓缓屈膝下蹲蓄力，右手握住剑柄，神情专注，镜头缓慢推进，保持面部五官清晰一致",
            "人物继续下蹲，右手将长剑从鞘中缓缓拔出，剑身寒光渐露，衣袂飘动，镜头推进，保持面部五官清晰一致",
            "人物起身挥剑出鞘，剑光划破云雾，长发与裙摆飞扬，定格持剑而立，镜头环绕，保持面部五官清晰一致",
        ],
    },
    "通用动作": {
        2: [
            "镜头缓缓推进，人物自然转头环顾，衣袂与发丝随风轻摆，光影流动，动作连贯自然",
            "镜头环绕人物，人物迈步向前，裙摆飘动，神情自然，电影级光影，保持五官一致",
        ],
        3: [
            "镜头缓缓推进，人物轻轻转头望向远处，发丝随风飘动，保持五官一致",
            "镜头环绕半圈，人物迈出一步抬起手臂，衣袂飘动，光影流动，保持五官一致",
            "镜头拉近，人物轻轻转身回眸定格，微风拂动发丝，电影感光影，保持五官一致",
        ],
    },
}


def generate_long_video_14b(fields):
    """Wan2.2 14B I2V 双专家（高噪+低噪）+ LightX2V 4步：10s=2段×81帧 / 15s=3段×81帧，段间末帧续接，最终 2× 超分 + RIFE 4×。"""
    fields = fields or {}
    try:
        dur = int(float(fields.get("duration") or 10))
    except Exception:
        dur = 10
    if dur not in (10, 15):
        dur = 10
    nseg = 2 if dur == 10 else 3
    frames = 81
    last_idx = frames - 1
    width = 640
    height = 640
    try:
        width = max(256, min(1024, int(float(fields.get("width") or 640)) // 16 * 16))
        height = max(256, min(1024, int(float(fields.get("height") or 640)) // 16 * 16))
    except Exception:
        width, height = 640, 640
    action = str(fields.get("action") or "下蹲拔剑").strip() or "下蹲拔剑"
    base_prompt = str(fields.get("prompt") or "").strip() or (
        "古风仙侠写实风格，清冷绝美的东方女子，白色薄纱长裙，云雾缭绕，逆光勾勒发丝，电影级光影，超高细节")
    negative = str(fields.get("negative") or "").strip() or (
        "过曝，色调艳丽，静态，模糊，低质量，畸形，多余的手指，字幕，水印，人物变形，闪烁，换脸")
    image = str(fields.get("image") or "start_closeup.png").strip() or "start_closeup.png"
    try:
        steps = max(2, min(8, int(float(fields.get("steps") or 4))))
        cfg = float(fields.get("cfg") or 1.0)
        seed = int(float(fields.get("seed") or -1))
    except Exception:
        steps, cfg, seed = 4, 1.0, -1
    split_step = max(1, steps // 2)

    custom = str(fields.get("segments") or "").strip()
    if custom:
        parts = [p.strip() for p in custom.replace("\n", "|").split("|") if p.strip()]
        seg_actions = [(parts[i] if i < len(parts) else parts[-1]) for i in range(nseg)]
    else:
        preset = LONG_VIDEO_ACTIONS_14B.get(action) or LONG_VIDEO_ACTIONS_14B["下蹲拔剑"]
        lst = list(preset.get(nseg) or preset[2])
        seg_actions = [(lst[i] if i < len(lst) else lst[-1]) for i in range(nseg)]

    if seed < 0:
        base_seed = random.randint(0, 2**63 - 1)
    else:
        base_seed = seed

    api = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "strength_model": 1.0}},
        "3": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["2", 0], "shift": 5.0}},
        "4": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf"}},
        "5": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["4", 0], "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "strength_model": 1.0}},
        "6": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["5", 0], "shift": 5.0}},
        "7": {"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": "文本编码器-UMT5-XXL-Q4.gguf", "type": "wan"}},
        "8": {"class_type": "VAELoader", "inputs": {"vae_name": "VAE-Wan2.1视频.safetensors"}},
        "9": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": "clip_vision_h.safetensors"}},
        "10": {"class_type": "LoadImage", "inputs": {"image": image}},
        "11": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["7", 0], "text": negative}},
        "12": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "RealESRGAN_x2plus.pth"}},
        "13": {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": "rife_v4.26.safetensors"}},
    }

    prev_start = ["10", 0]
    acc = None
    for i in range(nseg):
        b = 100 + i * 10
        sd = (base_seed + i * 101) % (2**63 - 1)
        api[str(b)] = {"class_type": "CLIPVisionEncode",
                       "inputs": {"clip_vision": ["9", 0], "image": prev_start, "crop": "none"}}
        api[str(b + 1)] = {"class_type": "CLIPTextEncode",
                           "inputs": {"clip": ["7", 0], "text": seg_actions[i] + "；" + base_prompt}}
        api[str(b + 2)] = {"class_type": "WanFirstLastFrameToVideo",
                           "inputs": {"positive": [str(b + 1), 0], "negative": ["11", 0], "vae": ["8", 0],
                                      "width": width, "height": height, "length": frames, "batch_size": 1,
                                      "clip_vision_start_image": [str(b), 0], "start_image": prev_start}}
        api[str(b + 3)] = {"class_type": "KSamplerAdvanced",
                           "inputs": {"model": ["3", 0], "positive": [str(b + 2), 0], "negative": [str(b + 2), 1],
                                      "latent_image": [str(b + 2), 2], "add_noise": "enable", "noise_seed": sd,
                                      "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple",
                                      "start_at_step": 0, "end_at_step": split_step, "return_with_leftover_noise": "enable"}}
        api[str(b + 4)] = {"class_type": "KSamplerAdvanced",
                           "inputs": {"model": ["6", 0], "positive": [str(b + 2), 0], "negative": [str(b + 2), 1],
                                      "latent_image": [str(b + 3), 0], "add_noise": "disable", "noise_seed": 0,
                                      "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple",
                                      "start_at_step": split_step, "end_at_step": 10000, "return_with_leftover_noise": "disable"}}
        api[str(b + 5)] = {"class_type": "VAEDecode",
                           "inputs": {"samples": [str(b + 4), 0], "vae": ["8", 0]}}
        if i < nseg - 1:
            api[str(b + 6)] = {"class_type": "ImageFromBatch",
                               "inputs": {"image": [str(b + 5), 0], "batch_index": last_idx, "length": 1}}
            prev_start = [str(b + 6), 0]
            take_id = str(b + 7)
            api[take_id] = {"class_type": "ImageFromBatch",
                            "inputs": {"image": [str(b + 5), 0], "batch_index": 1, "length": last_idx}}
        else:
            take_id = str(b + 5)
        if acc is None:
            acc = take_id
        else:
            api[str(b + 8)] = {"class_type": "ImageBatch",
                               "inputs": {"image1": [acc, 0], "image2": [take_id, 0]}}
            acc = str(b + 8)

    total_frames = frames + (nseg - 1) * last_idx
    expected_out = 4 * total_frames - 3
    fps = round(expected_out / float(dur), 3)
    api["899"] = {"class_type": "ImageUpscaleWithModel",
                  "inputs": {"upscale_model": ["12", 0], "image": [acc, 0]}}
    api["900"] = {"class_type": "FrameInterpolate",
                  "inputs": {"interp_model": ["13", 0], "images": ["899", 0], "multiplier": 4}}
    api["902"] = {"class_type": "CreateVideo", "inputs": {"images": ["900", 0], "fps": fps}}
    api["903"] = {"class_type": "SaveVideo",
                  "inputs": {"video": ["902", 0], "filename_prefix": "视频/长视频14B动作",
                             "format": "auto", "codec": "auto"}}
    return {"api": api, "warnings": [], "duration": dur, "segments": nseg, "fps": fps}


def generate_workflow(recipe_id, fields, disabled=None, extra=None, overrides=None):
    if recipe_id == "flf_pair":
        return flf_pair_stage_api("start", fields)
    if recipe_id in ("img_flf_pair", "img_flf_pair_real"):
        _f = dict(fields or {})
        _ov = overrides or {}
        _d = next((r.get("defaults") or {} for r in RECIPES if r.get("id") == recipe_id), {})
        _style = str(_f.get("style") or _d.get("style") or ("real" if recipe_id.endswith("_real") else "anime")).lower()
        _style, _ckpt = _img_flf_ckpt_of(_ov, "real" if _style == "real" else "anime", _d)
        _f["style"] = _style
        _p = img_flf_pair_prompts(_f, "en")
        _stage_params = {"recipe": recipe_id, "style": _style, "ckpt": _ckpt,
                         "image": _f.get("image") or "", "prompt": _p["start"], "negative": _p["negative"],
                         "seed": _f.get("seed"), "steps": _f.get("steps"), "cfg": _f.get("cfg"),
                         "denoise": _f.get("denoise_start"), "width": _f.get("width"), "height": _f.get("height"),
                         "prefix": "图生首尾帧/首帧", "overrides": _ov}
        return img_flf_pair_stage_api("start", _stage_params, recipe_id, disabled, extra, _ov)
    if recipe_id == "long_video_action":
        return generate_long_video_workflow(fields)
    if recipe_id == "long_video_14b_action":
        return generate_long_video_14b(fields)
    _wf_rec = _wf_find_recipe(recipe_id)
    if _wf_rec:
        return generate_wf_workflow(_wf_rec, fields, disabled, extra, overrides)
    recipe = next((r for r in RECIPES if r["id"] == recipe_id), None)
    if not recipe:
        return {"error": "配方不存在"}
    # 派生图生图：先按基础文生图配方生成，再替换空白 Latent 为输入图链路
    if recipe.get("i2i_from"):
        base = next((r for r in RECIPES if r["id"] == recipe["i2i_from"]), None)
        if not base:
            return {"error": "找不到基础文生图配方"}
        res = generate_workflow(base["id"], {k: v for k, v in (fields or {}).items() if k in base["fields"]})
        if res.get("error"):
            return res
        api, warnings = res["api"], res["warnings"]
        latent_nids = [nid for nid, e in api.items()
                       if e["class_type"] in ("EmptyLatentImage", "EmptySD3LatentImage")]
        if not latent_nids:
            return {"error": "基础工作流没有空白 Latent 节点，无法派生图生图"}
        latent_nid = latent_nids[0]
        del api[latent_nid]
        vae_link = next((e["inputs"]["vae"] for e in api.values()
                         if e["class_type"] == "VAEDecode" and isinstance(e["inputs"].get("vae"), list)), None)
        if not vae_link:
            return {"error": "找不到 VAE 连接"}
        ks = [e for e in api.values() if e["class_type"] in ("KSampler", "KSamplerAdvanced")]
        for e in ks:
            if e["inputs"].get("latent_image") == [latent_nid, 0]:
                e["inputs"]["latent_image"] = ["9013", 0]
        w = int(fields.get("width") or recipe["defaults"].get("width") or 768)
        h = int(fields.get("height") or recipe["defaults"].get("height") or 1024)
        img = fields.get("image") or recipe["defaults"].get("image") or ""
        api["9011"] = {"class_type": "LoadImage", "inputs": {"image": img}}
        api["9012"] = {"class_type": "ImageScale", "inputs": {
            "image": ["9011", 0], "width": w, "height": h,
            "upscale_method": "lanczos", "crop": "disabled"}}
        api["9013"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["9012", 0], "vae": vae_link}}
        dn = fields.get("denoise")
        if dn not in (None, ""):
            dn = float(dn)
            for e in ks:
                e["inputs"]["denoise"] = dn
        return apply_model_selection({"api": api, "warnings": warnings,
                "applied": {**res["applied"], "image": img, "width": w, "height": h, "denoise": dn},
                "recipe": recipe_id, "workflow": recipe["workflow"]}, recipe_id, disabled, extra, overrides)
    wf_path = wf_template_path(recipe["workflow"])
    if not wf_path:
        return {"error": "模板工作流文件不存在: " + recipe["workflow"]}
    wf = json.load(open(wf_path, encoding="utf-8"))
    api, key_to_nid, warnings = build_api(wf)
    applied = {}
    for key, val in (fields or {}).items():
        spec = recipe["fields"].get(key)
        if not spec or val is None or val == "":
            continue
        node_key, widget_name = spec
        nid = key_to_nid.get(node_key)
        if not nid:
            warnings.append(f"找不到节点 {node_key}（字段 {key}）")
            continue
        t = api[nid]["class_type"]
        names = WIDGET_MAP.get(t, [])
        if widget_name not in names:
            warnings.append(f"节点 {t} 无参数 {widget_name}")
            continue
        # 类型转换：表单/画布提交的值是字符串（如 "20"、"0.8"、"-1"），按字段名转成数字再写回；
        # 否则字符串 "-1" 传到 /api/run 不会被识别为随机种子，ComfyUI 会报 seed < 0
        if key in ("seed", "steps", "width", "height", "length"):
            if not isinstance(val, bool):
                try: val = int(float(str(val).strip()))
                except Exception: pass
        elif key in ("cfg", "denoise", "lora", "ip_weight"):
            if not isinstance(val, bool):
                try: val = float(str(val).strip())
                except Exception: pass
        elif key == "switch" and not isinstance(val, bool):
            val = str(val).strip().lower() in ("true", "1", "on", "yes")
        api[nid]["inputs"][widget_name] = val
        applied[key] = val
    return apply_model_selection({"api": api, "warnings": warnings, "applied": applied,
                                  "recipe": recipe["id"], "workflow": recipe["workflow"]},
                                 recipe_id, disabled, extra, overrides)

# ---------------------------------------------------------------------------
# 首尾帧双图生成：一句话 → 首帧图 + 尾帧图（主体一致，支持单独重生成）
# ---------------------------------------------------------------------------
FLF_PAIR_ACTIONS = (
    ("坐起来", "坐在凳子上，双手扶着凳沿，准备起身", "已经从凳子上站起来，双脚站在凳子前方的地面上，身体挺直，面向镜头"),
    ("站起来", "坐在凳子上，上身微微前倾，正准备起身", "已经站起身，双脚站在凳子前方的地面上，身体挺直，姿态自然舒展"),
    ("起身", "坐在凳子上，上身微微前倾，正准备起身", "已经站起身，双脚站在凳子前方的地面上，身体挺直，姿态自然舒展"),
    ("下蹲", "直立站姿，双手自然垂放，视线平视前方", "缓缓下蹲，重心下沉，膝盖弯曲，双手护在身前"),
    ("蹲下", "直立站姿，双手自然垂放，视线平视前方", "缓缓下蹲，重心下沉，膝盖弯曲，双手护在身前"),
    ("拔剑", "右手搭在剑柄上，剑仍在鞘中，身体微侧", "右手握剑出鞘，剑身斜指前方，寒光闪烁"),
    ("转身", "正面朝向镜头，身体放松自然", "身体侧转，回眸望向镜头，衣袂随动作扬起"),
    ("回头", "背对镜头，肩膀放松自然", "回过头来望向镜头，发丝随动作轻扬"),
    ("抬手", "双臂自然垂放，站姿放松", "手臂缓缓抬起，姿态舒展自然"),
    ("举手", "双臂自然垂放，站姿放松", "手臂向上抬起，姿态舒展自然"),
    ("走路", "双脚并拢站立，重心稳定", "迈步向前，步态自然，衣袂轻动"),
    ("向前走", "双脚并拢站立，重心稳定", "迈步向前，步态自然，衣袂轻动"),
)

# 英文动作关键词（用户把提示词翻译成英文 / SDXL 动漫模型时用；小写匹配）
FLF_PAIR_ACTIONS_EN = (
    (("sat up", "sit up", "sits up", "sitting up", "stood up", "stand up", "stands up", "standing up", "got up", "get up", "gets up"),
     "sitting upright on a wooden stool, facing the viewer, looking at viewer, hands resting on knees, face visible",
     "standing upright in front of the stool, facing the viewer, looking at viewer, both feet on the floor, arms relaxed at sides, face visible"),
    (("squat", "squats", "squatting", "crouch", "crouches", "crouching"),
     "standing upright, arms relaxed at sides, looking straight ahead",
     "squatting down slowly, knees bent, center of gravity lowered, hands in front of chest"),
    (("draw sword", "draws sword", "draw the sword", "drawing sword", "unsheathe", "unsheathes"),
     "right hand resting on the sword hilt, sword still in its sheath, body slightly turned",
     "right hand drawing the sword out of the sheath, blade pointing diagonally forward"),
    (("turn around", "turns around", "turned around", "turn round", "turning around", "turned round", "turning round"),
     "facing the camera, relaxed natural stance",
     "turned sideways, looking back at the camera over the shoulder, clothes fluttering"),
    (("look back", "looks back", "looking back"),
     "facing away from the camera, back to the camera, shoulders relaxed",
     "looking back over the shoulder at the camera, hair gently swinging"),
    (("raise hand", "raises hand", "raise the hand", "raise her hand", "raise his hand", "wave", "waves", "waving"),
     "arms relaxed at sides, standing naturally",
     "one hand raised up, waving, relaxed graceful pose"),
    (("walk", "walks", "walking", "walk forward", "walks forward", "walking forward", "step forward", "steps forward"),
     "standing still, feet together, stable posture",
     "walking forward, natural stride, clothes gently moving"),
)


def _flf_split_subject_action(text, lang):
    """拆出「主体」和「动作词」。中文按空格/标点切；英文找第一个动作动词前作为主体。"""
    text = str(text or "").strip()
    if lang == "zh":
        parts = [x.strip() for x in re.split(r"[\s,，。；;|]+", text) if x.strip()]
        subject = parts[0] if parts else text
        action = " ".join(parts[1:]) if len(parts) > 1 else text
        return subject, action
    words = re.findall(r"[A-Za-z']+", text)
    verbs = {"sat", "sit", "sits", "sitting", "stood", "stand", "stands", "standing", "get", "gets", "getting", "got",
             "squat", "squats", "squatting", "crouch", "crouches", "crouching", "draw", "draws", "drawing",
             "unsheathe", "unsheathes", "turn", "turns", "turning", "look", "looks", "looking",
             "raise", "raises", "raising", "wave", "waves", "waving", "walk", "walks", "walking", "step", "steps", "stepping"}
    vi = next((i for i, w in enumerate(words) if w.lower() in verbs), None)
    if vi is None or vi == 0:
        subj_words = words[:3] if len(words) > 3 else words
        subj = " ".join(subj_words)
        act = " ".join(words[len(subj_words):]) or text
        return subj, act
    return " ".join(words[:vi]), text

def flf_pair_split_prompt(text, lang="zh"):
    """把一句话确定性地拆成「主体」「起势」「收势」，不做模型试参。"""
    text = str(text or "").strip()
    if not text:
        if lang == "en":
            return ("a young woman", "a natural relaxed starting pose before the action", "a natural stable pose after the action is completed")
        return "一位年轻女生", "动作开始前的静止姿态，自然放松", "动作完成后的姿态，自然稳定"
    subject, action_text = _flf_split_subject_action(text, lang)
    if lang == "en":
        low = (action_text + " " + text).lower()
        for kws, s_pose, e_pose in FLF_PAIR_ACTIONS_EN:
            if any(k in low for k in kws):
                return subject, s_pose, e_pose
        # 中文关键词兜底（英文模型下用户写了中文动作）
        for kw, s_pose, e_pose in FLF_PAIR_ACTIONS:
            if kw in text:
                return subject, s_pose, e_pose
        return subject, "a natural relaxed starting pose before the action, standing still", "a natural stable pose after the action is completed"
    for kw, s_pose, e_pose in FLF_PAIR_ACTIONS:
        if kw in action_text or kw in text:
            return subject, s_pose, e_pose
    # 英文关键词兜底（中文模型下用户写了英文动作）
    low = (action_text + " " + text).lower()
    for kws, s_pose, e_pose in FLF_PAIR_ACTIONS_EN:
        if any(k in low for k in kws):
            return subject, s_pose, e_pose
    return subject, "动作开始前的静止姿态，自然放松，保持姿态稳定", "动作完成后的姿态，自然稳定，主体与起势保持一致"

FLF_OLD_GENERIC_IDENTITY = "同一位人物，同样的面部五官、发型、服装与场景"
FLF_OLD_GENERIC_IDENTITY_EN = "same person, same facial features, hairstyle, outfit and scene"

def flf_pair_auto_identity(subject, lang="zh"):
    """没填 identity 时按主体词自动锚定具体外形（发色发型/上衣/裤子/背景）。
    同一种子 + 同一段具体外形描述，两张图会得到同一个人、同一套衣服、同一个房间；
    只写「同一个人」这种抽象词模型锁不住。"""
    s = str(subject or "").lower()
    is_male = any(k in s for k in ("男", "先生", "他", "少年", "大叔", "学长", "哥", "boy", "man", "male", "guy", "he ", "his "))
    if lang == "en":
        look = ("same character, 1boy, solo, facing viewer, looking at viewer, short black hair, white short-sleeve t-shirt, dark blue jeans" if is_male
                else "same character, 1girl, solo, facing viewer, looking at viewer, long wavy brown hair, white short-sleeve t-shirt, dark blue jeans")
        return look + ", plain light grey wall, wooden floor, indoor"
    if is_male:
        look = "同一位年轻男生，黑色短发，白色修身短袖T恤，深色牛仔裤"
    else:
        look = "同一位年轻女生，棕色长卷发，白色修身短袖上衣，深色牛仔裤"
    return look + "，室内浅灰色墙面和浅色地板，写实人像摄影，自然光，电影级质感"

FLF_GENERIC_PHRASES = ("同一位年轻女生", "同一位年轻男生", "同一位人物", "同一位少女", "同一位少年",
                       "同样的面部五官", "同样的五官", "同样的脸", "同样五官", "同样的外貌",
                       "同一个主体", "同一个人", "人物一致", "保持主体一致")

# 主体描述里是否包含具体的外形/服装/场景（而不是只有「同一个人」这种抽象词）
FLF_APPEARANCE_RE = re.compile(
    r"(hair|hairstyle|bangs|ponytail|twintails?|braids?|dress|skirt|shirt|blouse|sweater|cardigan|coat|"
    r"jacket|hoodie|uniform|jeans|trousers|pants|shorts|socks|stockings|shoes|boots|hat|cap|glasses|ribbon|"
    r"bow|lace|apron|ears|tail|wings|eyes|kimono|hanfu|armor|pastel|outfit|ensemble|accessor|bracelet|necklace)",
    re.I)

def _flf_pair_en_identity(raw, subject=""):
    """把「主体」描述整理成 SDXL 可用的英文外形锚定。
    中英文混写不再整段丢弃：中文子句自动翻译成英文，英文子句原样保留；
    只有抽象指代（同一位女生/同样的五官）时才回退到默认外形模板。"""
    s = str(raw or "").strip()
    if s:
        for g in FLF_GENERIC_PHRASES:
            s = s.replace(g, " ， ")
        if FLF_OLD_GENERIC_IDENTITY_EN in s.lower():
            s = re.sub(re.escape(FLF_OLD_GENERIC_IDENTITY_EN), " ", s, flags=re.I)
    clauses = [c.strip() for c in re.split(r"[，,;；。\n]+|(?<=[.!?])\s+", s) if c and c.strip(" .!?，,;；。")]
    out, buf = [], []
    def _flush():
        if not buf:
            return
        chunk = "，".join(buf); buf.clear()
        tr = ""
        if re.search(r"[\u4e00-\u9fff]", chunk):
            try:
                tr = translate_text(chunk, "en")
            except Exception:
                tr = ""
        if not tr or re.search(r"[\u4e00-\u9fff]", tr):
            tr = chunk
        tr = tr.strip(" ,.;，。")
        if tr:
            out.append(tr)
    for c in clauses:
        if re.search(r"[\u4e00-\u9fff]", c):
            buf.append(c)
        else:
            _flush()
            out.append(c.strip(" ,.;"))
    _flush()
    clean = ", ".join(x for x in out if x)
    if not clean or not FLF_APPEARANCE_RE.search(clean):
        return flf_pair_auto_identity(subject, "en")
    low = clean.lower()
    if "same character" not in low:
        who_txt = (str(subject or "") + " " + low)
        who = "1boy" if re.search(r"\b(boy|man|male|guy)\b|男", who_txt) else "1girl"
        anchor = "same character, %s, solo" % who
        if "1girl" not in low and "1boy" not in low:
            clean = anchor + ", " + clean
    return clean

def flf_pair_prompts(fields, lang="zh"):
    fields = fields or {}
    text = str(fields.get("prompt") or "").strip()
    if lang == "en" and re.search(r"[\u4e00-\u9fff]", text):
        # 英文动漫模型（SDXL/Illustrious 用 danbooru 英文标签效果最好）：中文提示词先自动翻译成英文
        try:
            _tr = translate_text(text, "en")
            if _tr and _tr != text and not re.search(r"[\u4e00-\u9fff]", _tr):
                text = _tr
        except Exception:
            pass
    subject, s_pose, e_pose = flf_pair_split_prompt(text, lang)
    ident_raw = str(fields.get("identity") or "").strip()
    hint = ident_raw + " " + subject + " " + text
    if lang == "en":
        # 「主体」里写的服装/画风/场景一律保留（中英混写自动翻译中文部分），只有没写具体外形时才用默认锚定
        ident = _flf_pair_en_identity(ident_raw, subject)
        sp = str(fields.get("start_pose") or "").strip()
        ep = str(fields.get("end_pose") or "").strip()
        if sp and re.search(r"[\u4e00-\u9fff]", sp): sp = ""
        if ep and re.search(r"[\u4e00-\u9fff]", ep): ep = ""
        # 画风跟随用户描述：写实摄影 / 模型原生二次元。
        # 不再自行追加 clean lineart / vibrant colors 这类会盖掉 checkpoint 自身风格（如夜明的厚涂光感）的词
        if re.search(r"photo|photograph|realistic|real person|写实|真人|摄影|照片", hint, re.I):
            media = "photorealistic, realistic, raw photo, cinematic lighting"
        else:
            media = "anime, detailed illustration"
        # 关键标签（画质/画风/姿态）放前面，长段主体描述放后面，避免被 CLIP 截断掉
        head = "masterpiece, best quality, newest, absurdres, very aesthetic, " + media + ", full body shot"
        def _join(pose):
            parts = [head, pose, ident]
            if subject and subject.lower() not in ident.lower() and subject.lower() not in pose.lower():
                parts.append(subject)
            return ", ".join([x for x in parts if x])
        start_prompt = _join(sp or s_pose)
        end_prompt = _join(ep or e_pose)
        neg = str(fields.get("negative") or "").strip()
        if not neg or re.search(r"[\u4e00-\u9fff]", neg):
            neg = ("lowres, bad anatomy, bad hands, extra fingers, fewer digits, cropped, worst quality, low quality, "
                   "normal quality, jpeg artifacts, signature, watermark, username, blurry, text, multiple girls, multiple views")
        # 用户明确要求画面里出现文字（如 The word "cute"）时，负面词里去掉 text，否则文字会被压掉
        if re.search(r'["“”\'‘’][A-Za-z][^"“”\'‘’]{0,20}["“”\'‘’]|\b(word|lettering|typography|caption)\b', hint, re.I):
            toks = [t.strip() for t in neg.split(",")]
            neg = ", ".join(t for t in toks if t and t.lower() not in ("text", "signature", "username"))
        return {"subject": subject, "identity": ident, "start": start_prompt, "end": end_prompt,
                "negative": neg, "lang": "en"}
    ident = ident_raw
    if (not ident) or (FLF_OLD_GENERIC_IDENTITY in ident) or ident.strip() in ("同一位年轻女生，同样的面部五官、发型、服装与场景，写实人像摄影，自然光，电影级质感",):
        ident = flf_pair_auto_identity(subject, "zh")
    sp = str(fields.get("start_pose") or "").strip()
    ep = str(fields.get("end_pose") or "").strip()
    # 画风跟随用户描述：插画/动漫时不再拼「专业摄影」，避免和用户要的画风打架
    if re.search(r"illustr|anime|drawing|painting|watercolor|cartoon|manga|pastel|chibi|插画|动漫|二次元|手绘|水彩|油画|卡通|漫画|绘画", ident + " " + subject + " " + text, re.I):
        style = "全身构图，插画风格，精致细节，画面干净，大师作品，超高细节"
    else:
        style = "全身构图，主体清晰，画面干净，专业摄影，超高细节"
    start_prompt = "，".join([ident, subject, sp or s_pose, style])
    end_prompt = "，".join([ident, subject, ep or e_pose, style])
    return {"subject": subject, "identity": ident, "start": start_prompt, "end": end_prompt,
            "negative": str(fields.get("negative") or "").strip(), "lang": "zh"}

def flf_pair_ref(out):
    """把输出记录转成 LoadImage 可用的引用（ComfyUI 可直接读 output 目录）"""
    url = str((out or {}).get("url") or "")
    try:
        if url.startswith("/api/view?"):
            q = urllib.parse.parse_qs(url.split("?", 1)[1])
            fn = (q.get("filename") or [""])[0]
            sub = (q.get("subfolder") or [""])[0].strip("/")
            typ = (q.get("type") or ["output"])[0]
            rel = (sub + "/" if sub else "") + fn
            return rel if typ == "input" else rel + " [output]"
        if url.startswith("/file/output/"):
            return urllib.parse.unquote(url[len("/file/output/"):]) + " [output]"
    except Exception:
        pass
    return str((out or {}).get("name") or "") + " [output]"

def flf_pair_run_api(api, timeout=600):
    """提交一次 ComfyUI 任务并同步等待图片输出（供首尾帧双图串行调用）"""
    # seed=-1 随机化（与 /api/run 保持一致）
    for _nid, _e in api.items():
        if not (isinstance(_e, dict) and isinstance(_e.get("inputs"), dict)):
            continue
        for _sk in ("seed", "noise_seed"):
            if _sk not in _e["inputs"]:
                continue
            _raw = _e["inputs"][_sk]
            try:
                if isinstance(_raw, str):
                    _rand = float(_raw.strip()) < 0
                else:
                    _rand = float(_raw) < 0
            except Exception:
                _rand = False
            if _rand:
                _e["inputs"][_sk] = random.randint(0, 2**32 - 1)
    ensure_ws()
    r = comfy_post("/prompt", {"prompt": api, "client_id": CLIENT_ID}, 30)
    pid = r.get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI 未返回 prompt_id")
    with PROGRESS_LOCK:
        NODE_TYPES[pid] = {str(k): v.get("class_type", "") for k, v in api.items() if isinstance(v, dict)}
        PROGRESS[pid] = {"state": "queued", "value": 0, "max": 0, "pct": 0,
                         "node": "", "node_label": "排队中",
                         "started_at": time.time(), "updated_at": time.time(), "error": None}
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1.2)
        try:
            hist = comfy_get("/history/" + urllib.parse.quote(pid), 6)
            entry = hist.get(pid) or {}
            if entry:
                st = entry.get("status") or {}
                if st.get("status_str") in ("error", "interrupted"):
                    raise RuntimeError("ComfyUI 执行失败：" + str(st.get("message") or st.get("status_str"))[:400])
                outs = []
                for o in (entry.get("outputs") or {}).values():
                    for im in (o.get("images") or []):
                        if isinstance(im, dict) and im.get("filename"):
                            out = {"kind": "image", "name": im["filename"],
                                   "url": remote_output_url(im["filename"], im.get("subfolder", ""), "output")}
                            if out["url"] not in {x["url"] for x in outs}:
                                outs.append(out)
                if outs:
                    return outs
                raise RuntimeError("ComfyUI 已执行完成，但没有输出图片")
        except urllib.error.HTTPError:
            pass
        except RuntimeError:
            raise
        except Exception:
            pass
        with PROGRESS_LOCK:
            pe = PROGRESS.get(pid) or {}
            if pe.get("error"):
                raise RuntimeError(str(pe["error"])[:400])
    raise TimeoutError("等待 ComfyUI 出图超时（" + str(int(timeout)) + " 秒）")

def flf_pair_stage_api(stage, params):
    """按 wf_templates 里的首尾帧模板构造单阶段 API prompt（不依赖 config 工作流目录）"""
    params = params or {}
    wf_name = "首尾帧对-首帧T2I.json" if stage == "start" else "首尾帧对-尾帧I2I.json"
    wf_path = wf_template_path(wf_name)
    if not wf_path:
        raise RuntimeError("找不到首尾帧模板：" + wf_name)
    wf = json.load(open(wf_path, encoding="utf-8"))
    api, _keys, warnings = build_api(wf)
    def one(ct):
        return next((e for e in api.values() if e.get("class_type") == ct), None)
    def num(v, integer=False):
        try:
            return int(float(str(v).strip())) if integer else float(str(v).strip())
        except Exception:
            return v
    te, ks, si = one("CLIPTextEncode"), one("KSampler"), one("SaveImage")
    if not (te and ks and si):
        raise RuntimeError("首尾帧模板节点不完整")
    if params.get("prompt"):
        te["inputs"]["text"] = params["prompt"]
    for k in ("seed", "steps"):
        if k in params and k in ks["inputs"] and params[k] not in (None, ""):
            ks["inputs"][k] = num(params[k], True)
    for k in ("cfg", "denoise"):
        if k in params and k in ks["inputs"] and params[k] not in (None, ""):
            ks["inputs"][k] = num(params[k])
    if stage == "start":
        lat = one("EmptySD3LatentImage")
        if lat:
            for k in ("width", "height"):
                if k in params and k in lat["inputs"] and params[k] not in (None, ""):
                    lat["inputs"][k] = num(params[k], True)
        si["inputs"]["filename_prefix"] = "首尾帧对/首帧"
    else:
        li = one("LoadImage")
        if not li:
            raise RuntimeError("尾帧 I2I 模板缺少 LoadImage 节点")
        li["inputs"]["image"] = params.get("image") or ""
        sc = one("ImageScale")
        if sc:
            for k in ("width", "height"):
                if k in params and k in sc["inputs"] and params[k] not in (None, ""):
                    sc["inputs"][k] = num(params[k], True)
        si["inputs"]["filename_prefix"] = "首尾帧对/尾帧"
    return apply_model_selection({"api": api, "warnings": warnings, "applied": params,
                                  "recipe": "flf_pair", "workflow": wf_name},
                                 "flf_pair", None, None, params.get("overrides") or {})

def flf_pair_sdxl_api(prompt, negative, ckpt, seed, steps, cfg, width, height, prefix):
    """SDXL 系列 checkpoint（如 夜明Yoake-Illustrious）单张文生图 API：CheckpointLoaderSimple 整套模型自带 CLIP/VAE。"""
    wf_name = "首尾帧对-首帧T2I-SDXL.json"
    wf_path = wf_template_path(wf_name)
    if not wf_path:
        raise RuntimeError("找不到 SDXL 首尾帧模板：" + wf_name)
    wf = json.load(open(wf_path, encoding="utf-8"))
    api, _keys, warnings = build_api(wf)
    def one(ct):
        return next((e for e in api.values() if e.get("class_type") == ct), None)
    ck, ks, lat, si = one("CheckpointLoaderSimple"), one("KSampler"), one("EmptyLatentImage"), one("SaveImage")
    if not (ck and ks and lat and si):
        raise RuntimeError("SDXL 首尾帧模板节点不完整")
    ck["inputs"]["ckpt_name"] = ckpt
    # 正面/负面提示词节点就是 KSampler 的 positive / negative 来源
    pos_ref, neg_ref = ks["inputs"].get("positive"), ks["inputs"].get("negative")
    if isinstance(pos_ref, (list, tuple)) and str(pos_ref[0]) in api:
        api[str(pos_ref[0])]["inputs"]["text"] = prompt
    if isinstance(neg_ref, (list, tuple)) and str(neg_ref[0]) in api:
        api[str(neg_ref[0])]["inputs"]["text"] = negative or ""
    ks["inputs"]["seed"] = int(seed)
    ks["inputs"]["steps"] = int(steps)
    ks["inputs"]["cfg"] = float(cfg)
    ks["inputs"]["sampler_name"] = "euler_ancestral"
    ks["inputs"]["scheduler"] = "normal"
    ks["inputs"]["denoise"] = 1.0
    lat["inputs"]["width"] = int(width)
    lat["inputs"]["height"] = int(height)
    si["inputs"]["filename_prefix"] = prefix
    return {"api": api, "warnings": warnings, "workflow": wf_name, "recipe": "flf_pair"}

def _flf_pair_t2i(prompt, seed, base, prefix, negative=None):
    """文生图出一张首/尾帧：同一段具体外形锚定 + 同一随机种子，让两张图是同一个人、同一套衣服、同一个场景，
    姿态由起势/收势提示词控制（不用图生图，图生图低 denoise 改不动姿势、高 denoise 会换衣服）。
    主干选了 checkpoints/ 下的 SDXL 系列模型时走 SDXL 模板（CheckpointLoaderSimple），否则走 Z-Image 模板。"""
    if base.get("sdxl"):
        res = flf_pair_sdxl_api(prompt, negative or "", base["ckpt"], seed, base["steps"], base["cfg"],
                                base["width"], base["height"], prefix)
        outs = flf_pair_run_api(res["api"])
        if not outs:
            raise RuntimeError("ComfyUI 没有返回图片")
        return outs
    res = flf_pair_stage_api("start", {**base, "seed": seed, "prompt": prompt, "denoise": 1,
                                       "width": base["width"], "height": base["height"]})
    if res.get("error"):
        raise RuntimeError(str(res["error"]))
    for _e in res["api"].values():
        if _e.get("class_type") == "SaveImage":
            _e["inputs"]["filename_prefix"] = prefix
    outs = flf_pair_run_api(res["api"])
    if not outs:
        raise RuntimeError("ComfyUI 没有返回图片")
    return outs

def flf_pair_generate(body):
    """mode: both=重新生成两张（同一随机种子锁主体）；start=只重生成首帧；end=只重生成尾帧。
    单张重生成会用新的随机种子，外形锚定（同一段 identity 描述）保持不变，得到同一个人物的新姿态/新构图。
    overrides.main 选了 checkpoints/ 下的模型（SDXL 系列，如 夜明Yoake-Illustrious）时自动切到 SDXL 文生图链路。"""
    body = body or {}
    f = body.get("fields") if isinstance(body.get("fields"), dict) else body
    mode = str(body.get("mode") or f.get("mode") or "both").lower()
    if mode not in ("both", "start", "end"):
        raise ValueError("mode 只支持 both / start / end")
    overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else {}
    if not overrides and isinstance(f.get("overrides"), dict):
        overrides = f.get("overrides") or {}
    main = str(overrides.get("main") or "").strip().replace("\\", "/")
    ckpt = ""
    if main.startswith("checkpoints/"):
        ckpt = main[len("checkpoints/"):]
    elif main and "/" not in main:
        ckpt = main
    sdxl = bool(ckpt)
    p = flf_pair_prompts(f, "en" if sdxl else "zh")
    raw_seed = f.get("seed")
    try:
        fixed_seed = int(float(str(raw_seed).strip())) if raw_seed not in (None, "", -1, "-1") else None
    except Exception:
        fixed_seed = None
    # both：两张共用同一个种子（有固定种子就用它，否则随机一个）→ 五官/发型/服装/场景一致
    # single：每点一次换一个新种子 → 每次都是一张新图
    if mode == "both" and fixed_seed is not None:
        seeds = {"start": fixed_seed, "end": fixed_seed}
    elif mode == "both":
        _s = random.randint(0, 2**32 - 2)
        seeds = {"start": _s, "end": _s}
    else:
        seeds = {"start": random.randint(0, 2**32 - 1), "end": random.randint(0, 2**32 - 1)}
    if sdxl:
        def _fnum(v, d, lo=None):
            try:
                x = float(str(v).strip())
            except Exception:
                return d
            if lo is not None and x < lo: return d
            return x
        # 画布里沿用的 Z-Image 默认值（8 步 / cfg 1）对 SDXL 无效：低于阈值时用 SDXL 标准参数
        _steps = _fnum(f.get("steps"), 28)
        if _steps <= 8: _steps = 28
        _cfg = _fnum(f.get("cfg"), 6.0)
        if _cfg <= 1.5: _cfg = 6.0
        base = {"sdxl": True, "ckpt": ckpt, "steps": int(_steps), "cfg": _cfg, "denoise": 1,
                "width": f.get("width") or 1024, "height": f.get("height") or 1024}
    else:
        try:
            _steps = int(float(str(f.get("steps") or 8)))
        except Exception:
            _steps = 8
        try:
            _cfg = float(str(f.get("cfg") or 1))
        except Exception:
            _cfg = 1.0
        base = {"steps": _steps, "cfg": _cfg, "denoise": 1,
                "width": f.get("width") or 1024, "height": f.get("height") or 1024,
                "overrides": overrides}
    out = {"ok": True, "mode": mode, "prompts": p, "seed": seeds["start"],
           "seeds": seeds, "backend": "sdxl" if sdxl else "zimage", "ckpt": ckpt}
    t0 = time.time()
    if mode in ("both", "start"):
        start_out = _flf_pair_t2i(p["start"], seeds["start"], base, "首尾帧对/首帧", p.get("negative"))
        out["start"] = start_out[0]
        out["start_all"] = start_out
    if mode in ("both", "end"):
        end_out = _flf_pair_t2i(p["end"], seeds["end"], base, "首尾帧对/尾帧", p.get("negative"))
        out["end"] = end_out[0]
        out["end_all"] = end_out
    out["elapsed"] = round(time.time() - t0, 1)
    return out

# ---------------------------------------------------------------------------
# 图生首尾帧双图：一张原型图 + 一句话动作 → 首帧图（起势）+ 尾帧图（收势）
# 两段 img2img：首帧=原型图打底，尾帧=首帧打底；与 flf_pair 输出结构一致（start / end 两个 slot）
# ---------------------------------------------------------------------------
_IMG_FLF_TEMPLATES = {"anime": "图生首尾帧-夜明动漫.json", "real": "图生首尾帧-真人.json"}
_IMG_FLF_CKPTS = {"anime": "夜明Yoake-Illustrious_V4.safetensors", "real": "麦橘写实v2-威力加强典藏版-SD1.5.safetensors"}

# 图生首尾帧：中文预设动作 → 英文起势/收势（直接写英文描述，避免机翻成 "Hang your arms" 这种怪句）
_IMG_FLF_POSES_EN = {
    "坐起来": ("sitting on a stool, hands resting on the stool edge, about to stand up, facing the viewer",
               "standing upright in front of the stool, facing the viewer, both feet on the floor, arms relaxed at sides"),
    "站起来": ("sitting on a stool, leaning slightly forward, about to stand up, facing the viewer",
               "standing upright in front of the stool, facing the viewer, both feet on the floor, arms relaxed at sides"),
    "起身": ("sitting on a stool, leaning slightly forward, about to stand up, facing the viewer",
             "standing upright in front of the stool, facing the viewer, both feet on the floor, arms relaxed at sides"),
    "下蹲": ("standing upright, arms relaxed at sides, looking straight ahead",
             "squatting down slowly, knees bent, center of gravity lowered, hands in front of chest"),
    "蹲下": ("standing upright, arms relaxed at sides, looking straight ahead",
             "squatting down slowly, knees bent, center of gravity lowered, hands in front of chest"),
    "拔剑": ("right hand resting on the sword hilt, sword still in its sheath, body slightly turned",
             "right hand drawing the sword out of the sheath, blade pointing diagonally forward, dynamic pose"),
    "转身": ("facing the camera, relaxed natural stance",
             "turned sideways, looking back at the camera over the shoulder, clothes and hair fluttering"),
    "回头": ("back view, back to the camera, shoulders relaxed",
             "looking back over the shoulder at the camera, hair gently swinging"),
    "抬手": ("arms relaxed at sides, standing naturally",
             "one hand raised up, waving, relaxed graceful pose"),
    "举手": ("arms relaxed at sides, standing naturally",
             "one hand raised up, waving, relaxed graceful pose"),
    "走路": ("standing still, feet together, stable posture",
             "walking forward, natural stride, clothes gently moving"),
    "向前走": ("standing still, feet together, stable posture",
               "walking forward, natural stride, clothes gently moving"),
}

def img_flf_pair_prompts(fields, lang="en"):
    """把「一句话动作」整理成起势/收势两段英文提示词（供 SDXL / SD1.5 img2img 用）。
    预设动作（FLF_PAIR_ACTIONS / _EN）命中时用预设的起势/收势姿态；未命中时把整句动作写进起势与收势描述。"""
    f = fields or {}
    raw = str(f.get("prompt") or "").strip()
    text = raw
    if lang == "en" and re.search(r"[\u4e00-\u9fff]", text):
        try:
            _tr = translate_text(text, "en")
            if _tr and _tr != text and not re.search(r"[\u4e00-\u9fff]", _tr):
                text = _tr
        except Exception:
            pass

    def _tr_en(v):
        v = str(v or "").strip()
        if v and re.search(r"[\u4e00-\u9fff]", v):
            try:
                t = translate_text(v, "en")
                if t and not re.search(r"[\u4e00-\u9fff]", t):
                    v = t
            except Exception:
                pass
        return v

    # 预设动作优先按「原句」匹配（中文关键词 & 英文关键词都认），命中就直接用预设的英文起势/收势描述
    s_pose = e_pose = ""
    for kw, sp0, ep0 in FLF_PAIR_ACTIONS:
        if kw in raw:
            s_pose, e_pose = _IMG_FLF_POSES_EN.get(kw) or (_tr_en(sp0), _tr_en(ep0))
            break
    if not s_pose:
        low = raw.lower()
        for kws, sp0, ep0 in FLF_PAIR_ACTIONS_EN:
            if any(k in low for k in kws):
                s_pose, e_pose = sp0, ep0
                break
    if not s_pose:
        # 预设没命中：把整句动作写进起势/收势描述，避免首尾两张几乎一样
        act = text.strip(" ,.;，。")
        s_pose = "beginning of the action (%s), natural starting pose, calm, standing still" % act
        e_pose = "end of the action (%s), action completed, final pose, dynamic" % act

    sp = _tr_en(f.get("start_pose"))
    ep = _tr_en(f.get("end_pose"))
    ident = _tr_en(f.get("identity"))
    style = str(f.get("style") or "").lower()
    if style == "real":
        head = "masterpiece, best quality, photorealistic, raw photo, natural lighting, detailed skin texture, 85mm lens"
        default_neg = ("lowres, bad anatomy, bad hands, extra fingers, fewer digits, cropped, worst quality, low quality, "
                       "jpeg artifacts, watermark, blurry, deformed face, multiple views, text, signature")
    else:
        head = "masterpiece, best quality, newest, absurdres, very aesthetic, anime, detailed illustration"
        default_neg = ("lowres, bad anatomy, bad hands, extra fingers, fewer digits, cropped, worst quality, low quality, "
                       "normal quality, jpeg artifacts, signature, watermark, username, blurry, multiple views, deformed face")
    anchor = ident or "same character as the reference image, same face, same hairstyle, same outfit, same color palette"

    def _join(pose):
        return ", ".join([x for x in (head, pose, anchor) if x])

    neg = str(f.get("negative") or "").strip() or default_neg
    if re.search(r"[\u4e00-\u9fff]", neg):
        neg = _tr_en(neg) or default_neg
    return {"start": _join(sp or s_pose), "end": _join(ep or e_pose), "negative": neg, "lang": lang,
            "pose_start": sp or s_pose, "pose_end": ep or e_pose}

def img_flf_pair_stage_api(stage, params, recipe_id="img_flf_pair", disabled=None, extra=None, overrides=None):
    """单阶段 img2img API（首帧或尾帧）：读 wf_templates/图生首尾帧-*.json 模板再按参数覆盖。"""
    params = params or {}
    style = "real" if str(params.get("style") or "").lower() == "real" else "anime"
    wf_name = _IMG_FLF_TEMPLATES[style]
    wf_path = wf_template_path(wf_name)
    if not wf_path:
        raise RuntimeError("找不到图生首尾帧模板：" + wf_name)
    wf = json.load(open(wf_path, encoding="utf-8"))
    api, _keys, warnings = build_api(wf)

    def one(ct):
        return next((e for e in api.values() if e.get("class_type") == ct), None)

    def num(v, integer=False):
        try:
            return int(float(str(v).strip())) if integer else float(str(v).strip())
        except Exception:
            return v

    ck, li, sc, ks, si = (one("CheckpointLoaderSimple"), one("LoadImage"), one("ImageScale"),
                          one("KSampler"), one("SaveImage"))
    if not (ck and li and sc and ks and si):
        raise RuntimeError("图生首尾帧模板节点不完整")
    if params.get("ckpt"):
        ck["inputs"]["ckpt_name"] = str(params["ckpt"])
    li["inputs"]["image"] = str(params.get("image") or "")
    pos_ref, neg_ref = ks["inputs"].get("positive"), ks["inputs"].get("negative")
    if isinstance(pos_ref, (list, tuple)) and str(pos_ref[0]) in api and params.get("prompt"):
        api[str(pos_ref[0])]["inputs"]["text"] = params["prompt"]
    if isinstance(neg_ref, (list, tuple)) and str(neg_ref[0]) in api and params.get("negative"):
        api[str(neg_ref[0])]["inputs"]["text"] = params["negative"]
    for k in ("width", "height"):
        if k in params and params[k] not in (None, ""):
            sc["inputs"][k] = num(params[k], True)
    for k in ("seed", "steps"):
        if k in params and params[k] not in (None, ""):
            ks["inputs"][k] = num(params[k], True)
    for k in ("cfg", "denoise"):
        if k in params and params[k] not in (None, ""):
            ks["inputs"][k] = num(params[k])
    si["inputs"]["filename_prefix"] = params.get("prefix") or ("图生首尾帧/首帧" if stage == "start" else "图生首尾帧/尾帧")
    ov = overrides if overrides is not None else (params.get("overrides") or {})
    return apply_model_selection({"api": api, "warnings": warnings, "applied": dict(params),
                                  "recipe": recipe_id, "workflow": wf_name},
                                 recipe_id, disabled, extra, ov)

def _img_flf_ckpt_of(overrides, style, defaults):
    """主干模型覆盖（overrides.main）优先；按模型名自动判断走 SDXL 动漫还是 SD1.5 写实。"""
    main = str((overrides or {}).get("main") or "").strip().replace("\\", "/")
    ckpt = ""
    if main.startswith("checkpoints/"):
        ckpt = main[len("checkpoints/"):]
    elif main and "/" not in main:
        ckpt = main
    if not ckpt:
        ckpt = str((defaults or {}).get("ckpt") or _IMG_FLF_CKPTS.get(style) or "")
    low = ckpt.lower()
    if any(k in low for k in ("sd1.5", "sd15", "majic", "麦橘", "国风", "guofeng")):
        style = "real"
    elif any(k in low for k in ("yoake", "illustrious", "夜明", "sdxl")):
        style = "anime"
    return style, ckpt

def img_flf_pair_generate(body):
    """mode: both=重生成两张（首帧从原型图出、尾帧从首帧出）；start=只重生成首帧；end=只重生成尾帧（用已有首帧）。"""
    body = body or {}
    if isinstance(body.get("fields"), dict):
        f = dict(body.get("fields"))
        for k in ("mode", "start_image", "end_image", "recipe"):
            if k in body and k not in f:
                f[k] = body.get(k)
    else:
        f = dict(body)
    mode = str(body.get("mode") or f.get("mode") or "both").lower()
    if mode not in ("both", "start", "end"):
        raise ValueError("mode 只支持 both / start / end")
    overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else {}
    if not overrides and isinstance(f.get("overrides"), dict):
        overrides = f.get("overrides") or {}
    recipe_id = str(body.get("recipe") or f.get("recipe") or "img_flf_pair")
    if recipe_id not in ("img_flf_pair", "img_flf_pair_real"):
        recipe_id = "img_flf_pair"
    rec = next((r for r in RECIPES if r.get("id") == recipe_id), None) or {}
    d = rec.get("defaults") or {}
    style = str(f.get("style") or d.get("style") or ("real" if recipe_id.endswith("_real") else "anime")).lower()
    style = "real" if style == "real" else "anime"
    style, ckpt = _img_flf_ckpt_of(overrides, style, d)
    f["style"] = style
    p = img_flf_pair_prompts(f, "en")

    def _num(v, default, cast=float):
        try:
            return cast(float(str(v).strip()))
        except Exception:
            return default

    d_steps = 25 if style == "real" else 28
    d_cfg = 6.5 if style == "real" else 6.0
    d_ds = 0.5 if style == "real" else 0.55
    d_de = 0.62 if style == "real" else 0.75
    steps = int(_num(f.get("steps"), d_steps, int))
    cfg = float(_num(f.get("cfg"), d_cfg))
    ds = float(_num(f.get("denoise_start"), d_ds))
    de = float(_num(f.get("denoise_end"), d_de))
    width = int(_num(f.get("width"), int(d.get("width") or (512 if style == "real" else 1024)), int))
    height = int(_num(f.get("height"), int(d.get("height") or (768 if style == "real" else 1024)), int))
    try:
        fixed_seed = int(float(str(f.get("seed")).strip()))
        if fixed_seed < 0:
            fixed_seed = None
    except Exception:
        fixed_seed = None
    if fixed_seed is not None:
        seeds = {"start": fixed_seed, "end": fixed_seed}
    else:
        _s = random.randint(0, 2**32 - 2)
        seeds = {"start": _s, "end": _s}
    out = {"ok": True, "mode": mode, "prompts": p, "seed": seeds["start"], "seeds": seeds,
           "backend": style, "ckpt": ckpt, "recipe": recipe_id,
           "params": {"steps": steps, "cfg": cfg, "denoise_start": ds, "denoise_end": de,
                      "width": width, "height": height}}

    def _stage(sname, image, prompt, denoise, seed, prefix):
        res = img_flf_pair_stage_api(sname, {"recipe": recipe_id, "style": style, "ckpt": ckpt, "image": image,
                                             "prompt": prompt, "negative": p["negative"], "seed": seed,
                                             "steps": steps, "cfg": cfg, "denoise": denoise,
                                             "width": width, "height": height, "prefix": prefix,
                                             "overrides": overrides}, recipe_id, None, None, overrides)
        if res.get("error"):
            raise RuntimeError(str(res["error"]))
        outs = flf_pair_run_api(res["api"])
        if not outs:
            raise RuntimeError("ComfyUI 没有返回图片")
        return outs[0]

    t0 = time.time()
    start_ref = str(f.get("start_image") or "").strip()
    if mode in ("both", "start"):
        proto = str(f.get("image") or "").strip()
        if not proto:
            raise ValueError("还没有原型图片：请先选择/上传一张原型图，或把上游图片节点连到「输入图片」")
        s = _stage("start", proto, p["start"], ds, seeds["start"], "图生首尾帧/首帧")
        out["start"] = s
        out["start_all"] = [s]
        start_ref = flf_pair_ref(s)
    if mode in ("both", "end"):
        if not start_ref:
            raise ValueError("缺少首帧图：只重生成尾帧时需要先有首帧（或先「重新生成两张」）")
        e = _stage("end", start_ref, p["end"], de, seeds["end"], "图生首尾帧/尾帧")
        out["end"] = e
        out["end_all"] = [e]
    out["elapsed"] = round(time.time() - t0, 1)
    return out

def safe_join(base, rel):
    p = os.path.abspath(os.path.join(base, rel))
    if not p.lower().startswith(os.path.abspath(base).lower()):
        return None
    return p

# ---------------------------------------------------------------------------
# 提示词翻译：英↔中（先 Google 免费端点，失败回退 MyMemory）
# ---------------------------------------------------------------------------
def translate_text(text, target):
    text = (text or "").strip()
    if not text: return ""
    tl = "zh-CN" if str(target).lower() in ("zh", "zh-cn", "cn", "zh_cn", "中文", "chinese") else "en"
    # 长提示词按句/行拆成不超过 ~1200 字的块，逐块翻译后拼回
    chunks, buf = [], ""
    for ch in text:
        buf += ch
        if len(buf) >= 1200 and ch in "\n。！？.!?;；":
            chunks.append(buf); buf = ""
    if buf: chunks.append(buf)
    out = []
    for c in chunks:
        c2 = c.strip()
        if not c2: continue
        translated = None
        try:
            u = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl="
                 + tl + "&dt=t&q=" + urllib.parse.quote(c2))
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace"))
            translated = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0])
        except Exception:
            translated = None
        if not translated:
            try:
                pair = "en|zh-CN" if tl == "zh-CN" else "zh-CN|en"
                u = ("https://api.mymemory.translated.net/get?q=" + urllib.parse.quote(c2[:450])
                     + "&langpair=" + urllib.parse.quote(pair))
                req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace"))
                translated = ((data.get("responseData") or {}).get("translatedText")) or ""
            except Exception:
                translated = ""
        out.append(translated or c2)
    return "".join(out)

# ---------------------------------------------------------------------------
# 从 ComfyUI 输出目录恢复生成记录：PNG 内嵌的 prompt 元数据反推出提示词/参数/模型组
# ---------------------------------------------------------------------------
def _png_text_chunks(path):
    data = open(path, "rb").read()
    i, out = 8, {}
    while i + 8 <= len(data):
        ln = int.from_bytes(data[i:i+4], "big")
        typ = data[i+4:i+8]
        body = data[i+8:i+8+ln]
        if typ == b"tEXt":
            kw, _, txt = body.partition(b"\x00")
            out[kw.decode("latin1", "ignore")] = txt.decode("utf-8", "ignore")
        i += 12 + ln
    return out

_VIDEO_EXTS = VIDEO_EXTS


def _hist_fields_from_api(api, known, out_kind="image"):
    """从 ComfyUI API 工作流图反推 提示词 / 参数 / 模型组 / 配方；图片与视频（无 KSampler）工作流都兼容。"""
    if not isinstance(api, dict) or not api:
        return None
    samplers = [e for e in api.values() if isinstance(e, dict) and e.get("class_type") in ("KSampler", "KSamplerAdvanced")]
    fields = {}

    def put(k, v):
        if v not in (None, ""):
            fields[k] = v

    def follow_text(link):
        seen, cur = set(), link
        while isinstance(cur, list) and len(cur) == 2 and cur[0] not in seen:
            seen.add(cur[0]); node = api.get(str(cur[0]))
            if not isinstance(node, dict): return ""
            ni = node.get("inputs") or {}
            if node.get("class_type") in ("CLIPTextEncode", "CLIPTextEncodeSDXL"):
                return str(ni.get("text") or "")
            cur = next((ni[k] for k in ("conditioning", "conditioning_to", "positive", "text") if isinstance(ni.get(k), list)), None)
        return ""

    if samplers:
        ins = samplers[0].get("inputs") or {}
        put("prompt", follow_text(ins.get("positive")))
        put("negative", follow_text(ins.get("negative")))
        put("seed", ins.get("seed") if ins.get("seed") is not None else ins.get("noise_seed"))
        put("steps", ins.get("steps")); put("cfg", ins.get("cfg"))
        if "denoise" in ins and ins.get("denoise") not in (0, 1):
            fields["denoise"] = ins.get("denoise")
    else:
        texts = []
        for e in api.values():
            if not isinstance(e, dict): continue
            if e.get("class_type") in ("CLIPTextEncode", "CLIPTextEncodeSDXL", "WanVideoTextEncode", "TextEncodeQwenImageEdit"):
                ni = e.get("inputs") or {}
                t = ni.get("text")
                if t is None: t = ni.get("positive_prompt") or ""
                t = str(t).strip() if isinstance(t, str) else ""
                if t and t not in texts: texts.append(t)
        negs = [t for t in texts if re.search(r"lowres|worst quality|worst_quality|色调艳丽|静态|模糊|水印|字幕|deformed|blurry|watermark|nsfw", t, re.I)]
        poss = [t for t in texts if t not in negs]
        if poss: put("prompt", max(poss, key=len))
        if negs: put("negative", max(negs, key=len))
        for e in api.values():
            if not isinstance(e, dict): continue
            ni = e.get("inputs") or {}
            if "seed" not in fields:
                sd = ni.get("seed") if isinstance(ni.get("seed"), int) else (ni.get("noise_seed") if isinstance(ni.get("noise_seed"), int) else None)
                if sd is not None: fields["seed"] = sd
            if "steps" not in fields and isinstance(ni.get("steps"), int):
                fields["steps"] = ni.get("steps")
            if "cfg" not in fields and isinstance(ni.get("cfg"), (int, float)):
                fields["cfg"] = ni.get("cfg")

    wh = {"w": None, "h": None}

    def find_latent(v, depth=0):
        if depth > 6: return False
        if isinstance(v, list) and len(v) == 2:
            node = api.get(str(v[0]))
            if isinstance(node, dict):
                ni = node.get("inputs") or {}
                if isinstance(ni.get("width"), int) and isinstance(ni.get("height"), int):
                    wh["w"], wh["h"] = ni.get("width"), ni.get("height"); return True
                for k2 in ("samples", "latent_image", "latent", "positive", "negative"):
                    if find_latent(ni.get(k2), depth + 1): return True
        return False

    if samplers:
        find_latent((samplers[0].get("inputs") or {}).get("latent_image"))
    if wh["w"] is None:
        for e in api.values():
            if not isinstance(e, dict): continue
            ni = e.get("inputs") or {}
            if isinstance(ni.get("width"), int) and isinstance(ni.get("height"), int) and ni.get("width") >= 64 and ni.get("height") >= 64:
                wh["w"], wh["h"] = ni.get("width"), ni.get("height"); break
    put("width", wh["w"]); put("height", wh["h"])

    found = set()
    for e in api.values():
        if not isinstance(e, dict): continue
        for v in (e.get("inputs") or {}).values():
            if isinstance(v, str) and v in known: found.add((known[v], v))
    best_g, best = None, 0
    for g in GROUPS:
        gm = {(d, n) for d, n, _, _ in g["models"]}
        score = sum(2 if d in ("checkpoints", "unet", "diffusion_models", "text_encoders", "vae") else 1
                    for (d, n) in found if (d, n) in gm)
        if score > best: best, best_g = score, g
    is_i2i = any(isinstance(e, dict) and e.get("class_type") == "VAEEncode" for e in api.values())
    rlist = [next((x for x in RECIPES if x["id"] == rid), None) for rid in (best_g["recipes"] if best_g else [])]
    rlist = [x for x in rlist if x]
    vcats = ("i2v", "flf2v", "v2v", "t2v")
    if out_kind == "video":
        vr = [x for x in rlist if str(x.get("category") or "") in vcats]
        pick = vr[0] if vr else None
    else:
        ir = [x for x in rlist if str(x.get("category") or "") not in vcats or x.get("i2i_from")]
        pick = next((x for x in ir if bool(x.get("i2i_from")) == is_i2i), ir[0]) if ir else (rlist[0] if rlist else None)
    cat = (pick.get("category") if pick else None) or ("i2v" if out_kind == "video" else "t2i")
    return {"fields": fields, "cat": cat,
            "group": best_g["id"] if best_g else "",
            "recipe": pick["id"] if pick else ""}


def rebuild_history_from_output(limit=150):
    """从 ComfyUI /history（当前连接，含远端）+ 本机 output 目录恢复历史记录：图片与视频（mp4/webm/mov）都能恢复。"""
    known = all_known_models()
    try:
        limit = max(1, min(500, int(limit)))
    except Exception:
        limit = 150
    items, seen = [], set()

    def _push(url, o):
        if not url or url in seen: return
        seen.add(url); items.append(o)

    # 1) ComfyUI /history：图片 + 视频（animated 或视频扩展名），并能从工作流图反推提示词 / 参数 / 模型组
    try:
        hist = comfy_get("/history?max_items=%d" % max(limit * 2, 300), 15)
    except Exception:
        hist = {}
    if isinstance(hist, dict):
        for pid, entry in hist.items():
            if not isinstance(entry, dict): continue
            status = entry.get("status") or {}
            if status.get("status_str") not in (None, "", "success"): continue
            prompt = entry.get("prompt")
            api = None
            if isinstance(prompt, list) and len(prompt) >= 3 and isinstance(prompt[2], dict): api = prompt[2]
            elif isinstance(prompt, dict) and isinstance(prompt.get("prompt"), dict): api = prompt.get("prompt")
            ts = None
            for m in (status.get("messages") or []):
                if isinstance(m, list) and len(m) >= 2 and isinstance(m[1], dict) and m[1].get("timestamp"):
                    ts = m[1].get("timestamp"); break
            mtime = (float(ts) / 1000.0) if ts else time.time()
            outs = []
            for node in (entry.get("outputs") or {}).values():
                if not isinstance(node, dict): continue
                animated = bool(node.get("animated"))
                for im in (node.get("images") or []):
                    if not isinstance(im, dict) or not im.get("filename"): continue
                    fn, sub = str(im.get("filename")), str(im.get("subfolder") or "")
                    typ = str(im.get("type") or "output")
                    if typ == "temp": continue
                    kind = "video" if (animated or fn.lower().endswith(_VIDEO_EXTS)) else "image"
                    outs.append((kind, fn, sub, typ))
                for kv in ("videos", "gifs"):
                    for vd in (node.get(kv) or []):
                        if not isinstance(vd, dict) or not vd.get("filename"): continue
                        typ = str(vd.get("type") or "output")
                        if typ == "temp": continue
                        outs.append(("video", str(vd.get("filename")), str(vd.get("subfolder") or ""), typ))
            if not outs: continue
            has_video = any(k == "video" for k, _, _, _ in outs)
            parsed = _hist_fields_from_api(api, known, "video" if has_video else "image") if api else None
            fields = (parsed or {}).get("fields") or {}
            cat = (parsed or {}).get("cat") or ("i2v" if has_video else "t2i")
            gid = (parsed or {}).get("group") or ""
            rid = (parsed or {}).get("recipe") or ""
            tstr = time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))
            for kind, fn, sub, typ in outs:
                u = remote_output_url(os.path.basename(fn), sub if typ == "output" else "", "output" if typ != "input" else typ)
                if not u or u in seen: continue
                _push(u, {"id": "r_" + hashlib.md5(u.encode("utf-8")).hexdigest()[:12],
                          "time": tstr, "cat": cat, "group": gid, "recipe": rid, "fields": dict(fields),
                          "outputs": [{"kind": kind, "name": os.path.basename(fn), "url": u}],
                          "prompt_id": str(pid or ""), "recovered": True})

    # 2) 本机 OUTPUT_DIR 扫描：带元数据的 PNG + 目录里的视频文件（视频没有内嵌元数据也按文件名 / 时间恢复）
    files = []
    for root, _, fs in os.walk(OUTPUT_DIR):
        for f in fs:
            low = f.lower()
            if low.endswith(".png") or low.endswith(_VIDEO_EXTS):
                full = os.path.join(root, f)
                try: files.append((os.path.getmtime(full), full))
                except OSError: pass
    files.sort(reverse=True)
    for mtime, full in files[:max(limit * 2, 300)]:
        rel = os.path.relpath(full, OUTPUT_DIR).replace("\\", "/")
        url = "/file/output/" + "/".join(urllib.parse.quote(seg) for seg in rel.split("/"))
        if url in seen: continue
        tstr = time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))
        if full.lower().endswith(".png"):
            try:
                txt = _png_text_chunks(full).get("prompt")
                if not txt: continue
                api = json.loads(txt)
            except Exception:
                continue
            parsed = _hist_fields_from_api(api, known, "image")
            if not parsed: continue
            _push(url, {"id": "r_" + hashlib.md5(rel.encode("utf-8")).hexdigest()[:12],
                        "time": tstr, "cat": parsed["cat"], "group": parsed["group"], "recipe": parsed["recipe"],
                        "fields": parsed["fields"],
                        "outputs": [{"kind": "image", "name": os.path.basename(full), "url": url}],
                        "prompt_id": "", "recovered": True})
        else:
            _push(url, {"id": "r_" + hashlib.md5(rel.encode("utf-8")).hexdigest()[:12],
                        "time": tstr, "cat": "i2v", "group": "", "recipe": "", "fields": {},
                        "outputs": [{"kind": "video", "name": os.path.basename(full), "url": url}],
                        "prompt_id": "", "recovered": True})

    items.sort(key=lambda x: str(x.get("time") or ""), reverse=True)
    return items[:limit]

# ---------------------------------------------------------------------------
# 远程 ComfyUI 适配：接口同步（模型/工作流/系统信息）、远端保存/上传/输出地址
# ---------------------------------------------------------------------------
def _comfy_api_get(path, timeout=15):
    req = urllib.request.Request(COMFY + path, headers={"User-Agent": "comfy-panel"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def _enrich_local_model(d, name):
    item = {"name": name, "dir": d, "size": "—", "preview": None}
    try:
        _base = dl_models_root()
        full = os.path.join(_base, d, *name.split("/"))
        if os.path.isfile(full):
            item["size"] = human_size(full)
            png_rel = os.path.splitext(name)[0] + ".png"
            png_full = os.path.join(_base, d, *png_rel.split("/"))
            if os.path.isfile(png_full):
                item["preview"] = ("/file/model/" + urllib.parse.quote(d) + "/" +
                                   "/".join(urllib.parse.quote(x) for x in png_rel.split("/")))
    except Exception:
        pass
    return item

def sync_from_comfy():
    """从当前 ComfyUI 地址按接口拉取模型/工作流/系统信息，缓存到 sync_cache.json + wf_cache/"""
    info = {"ok": False, "comfy_url": COMFY}
    system = {}
    try:
        st = comfy_status(8)
        system = {"device": st.get("device"), "gpu": st.get("gpu"),
                  "comfyui_version": st.get("comfyui_version", ""),
                  "devices": st.get("devices", []),
                  "ram_total": st.get("ram_total"), "ram_free": st.get("ram_free"),
                  "ram_total_gb": st.get("ram_total_gb"), "ram_free_gb": st.get("ram_free_gb"),
                  "summary": st.get("summary"), "short": st.get("short")}
    except Exception as ex:
        info["system_error"] = str(ex)

    # 1) 模型清单：优先 /api/models（新接口），旧版回退 /object_info 下拉选项
    models = {}
    api_dirs = []
    try:
        api_dirs = _comfy_api_get("/api/models", 10)
        if not isinstance(api_dirs, list): api_dirs = []
    except Exception:
        try:
            api_dirs = _comfy_api_get("/models", 10)
            if not isinstance(api_dirs, list): api_dirs = []
        except Exception:
            api_dirs = []
    if api_dirs:
        # ComfyUI 会把 GGUF 模型归到 unet_gguf / clip_gguf 目录，这里按面板目录合并
        API_DIR_SOURCES = {
            "checkpoints": ["checkpoints"], "loras": ["loras"],
            "unet": ["unet", "unet_gguf"],
            "diffusion_models": ["diffusion_models", "unet_gguf", "diffusion_models_gguf"],
            "text_encoders": ["text_encoders", "clip_gguf", "text_encoders_gguf"],
            "vae": ["vae"], "clip_vision": ["clip_vision"], "controlnet": ["controlnet"],
            "ipadapter": ["ipadapter"], "ultralytics": ["ultralytics"], "style_models": ["style_models"],
        }
        for d in MODEL_DIRS:
            names = []
            for src in API_DIR_SOURCES.get(d, [d]):
                try:
                    got = _comfy_api_get("/api/models/" + urllib.parse.quote(src), 15)
                except Exception:
                    got = []
                if isinstance(got, list):
                    names.extend(x for x in got if isinstance(x, str) and x)
            seen = set(); items = []
            for nm in names:
                rel = nm.replace("\\", "/")
                if rel in seen: continue
                seen.add(rel)
                items.append(_enrich_local_model(d, rel))
            items.sort(key=lambda x: x["name"])
            models[d] = items
    else:
        try:
            obj = _comfy_api_get("/object_info", 40)
        except Exception as ex:
            info["error"] = "无法连接 ComfyUI（" + str(ex) + "）"
            return info
        MAP_OBJ = {
            "checkpoints": [("CheckpointLoaderSimple", "ckpt_name")],
            "loras": [("LoraLoader", "lora_name"), ("LoraLoaderModelOnly", "lora_name")],
            "diffusion_models": [("UNETLoader", "unet_name"), ("UnetLoaderGGUF", "unet_name"), ("UnetLoaderGGUFAdvanced", "unet_name")],
            "unet": [("UNETLoader", "unet_name"), ("UnetLoaderGGUF", "unet_name"), ("UnetLoaderGGUFAdvanced", "unet_name")],
            "text_encoders": [("CLIPLoader", "clip_name"), ("CLIPLoaderGGUF", "clip_name")],
            "vae": [("VAELoader", "vae_name")],
            "clip_vision": [("CLIPVisionLoader", "clip_name")],
            "controlnet": [("ControlNetLoader", "control_net_name")],
        }
        for d in MODEL_DIRS:
            names = []
            for node, key in MAP_OBJ.get(d, []):
                try:
                    opts = (obj.get(node) or {}).get("input", {}).get("required", {}).get(key, [[]])[0]
                    if isinstance(opts, list): names.extend(opts)
                except Exception:
                    pass
            names = sorted(set(str(x).replace("\\", "/") for x in names if isinstance(x, str)))
            models[d] = [_enrich_local_model(d, n) for n in names]

    # 2) 工作流：从 ComfyUI userdata 接口拉取配方模板，缓存到 wf_cache/
    try: os.makedirs(TPL_CACHE_DIR, exist_ok=True)
    except Exception: pass
    remote_wfs = []
    try:
        wl = _comfy_api_get("/api/userdata?dir=workflows", 10)
        if isinstance(wl, list): remote_wfs = [x for x in wl if isinstance(x, str) and x.endswith(".json")]
    except Exception:
        pass
    want = set()
    for r in RECIPES:
        f = (r.get("workflow") or "").replace("（图生图派生）", "")
        if f: want.add(os.path.basename(f))
    fetched = []
    for name in sorted(want):
        try:
            if is_local_comfy() and os.path.isfile(os.path.join(WF_DIR, name)):
                shutil.copyfile(os.path.join(WF_DIR, name), os.path.join(TPL_CACHE_DIR, name))
                fetched.append(name); continue
        except Exception:
            pass
        try:
            wf = _comfy_api_get("/api/userdata/" + urllib.parse.quote("workflows/" + name, safe=""), 15)
            if isinstance(wf, dict) and isinstance(wf.get("nodes"), list):
                tmp = os.path.join(TPL_CACHE_DIR, name + ".tmp")
                json.dump(wf, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
                os.replace(tmp, os.path.join(TPL_CACHE_DIR, name))
                fetched.append(name)
        except Exception:
            pass
    cache = {"comfy_url": COMFY, "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "models": models, "system": system,
             "workflows_remote": remote_wfs, "workflows_fetched": fetched}
    save_sync_cache(cache)
    total = sum(len(v) for v in models.values())
    _REMOTE_MODELS_SYNC["ts"] = time.time()
    info.update({"ok": True, "models_count": total, "workflows_fetched": len(fetched),
                 "workflows_remote": len(remote_wfs), "synced_at": cache["synced_at"], "system": system})
    return info

_REMOTE_MODELS_SYNC = {"ts": 0.0}
_REMOTE_MODELS_LOCK = threading.Lock()
API_DIR_SOURCES = {
    "checkpoints": ["checkpoints"], "loras": ["loras"],
    "unet": ["unet", "unet_gguf"],
    "diffusion_models": ["diffusion_models", "unet_gguf", "diffusion_models_gguf"],
    "text_encoders": ["text_encoders", "clip_gguf", "text_encoders_gguf"],
    "vae": ["vae"], "clip_vision": ["clip_vision"], "controlnet": ["controlnet"],
    "ipadapter": ["ipadapter"], "ultralytics": ["ultralytics"], "style_models": ["style_models"],
}


def fetch_comfy_models_only(timeout=8):
    """只拉取当前 ComfyUI 的模型文件列表（不改工作流/不写其它缓存）；失败返回 None"""
    models = {}
    try:
        api_dirs = _comfy_api_get("/api/models", timeout)
        if not isinstance(api_dirs, list): api_dirs = []
    except Exception:
        try:
            api_dirs = _comfy_api_get("/models", timeout)
            if not isinstance(api_dirs, list): api_dirs = []
        except Exception:
            return None
    if api_dirs:
        for d in MODEL_DIRS:
            names = []
            for src in API_DIR_SOURCES.get(d, [d]):
                try:
                    got = _comfy_api_get("/api/models/" + urllib.parse.quote(src), timeout + 4)
                except Exception:
                    got = []
                if isinstance(got, list):
                    names.extend(x for x in got if isinstance(x, str) and x)
            seen = set(); items = []
            for nm in names:
                rel = nm.replace("\\", "/")
                if rel in seen: continue
                seen.add(rel)
                items.append(_enrich_local_model(d, rel))
            items.sort(key=lambda x: x["name"])
            models[d] = items
        return models
    # 旧版 ComfyUI 无 /api/models：退化为 /object_info 下拉选项
    try:
        obj = _comfy_api_get("/object_info", 6)
    except Exception:
        return None
    MAP_OBJ = {
        "checkpoints": [("CheckpointLoaderSimple", "ckpt_name")],
        "loras": [("LoraLoader", "lora_name"), ("LoraLoaderModelOnly", "lora_name")],
        "diffusion_models": [("UNETLoader", "unet_name"), ("UnetLoaderGGUF", "unet_name"), ("UnetLoaderGGUFAdvanced", "unet_name")],
        "unet": [("UNETLoader", "unet_name"), ("UnetLoaderGGUF", "unet_name"), ("UnetLoaderGGUFAdvanced", "unet_name")],
        "text_encoders": [("CLIPLoader", "clip_name"), ("CLIPLoaderGGUF", "clip_name")],
        "vae": [("VAELoader", "vae_name")],
        "clip_vision": [("CLIPVisionLoader", "clip_name")],
        "controlnet": [("ControlNetLoader", "control_net_name")],
    }
    for d in MODEL_DIRS:
        names = []
        for node, key in MAP_OBJ.get(d, []):
            try:
                opts = (obj.get(node) or {}).get("input", {}).get("required", {}).get(key, [[]])[0]
                if isinstance(opts, list): names.extend(opts)
            except Exception:
                pass
        names = sorted(set(str(x).replace("\\", "/") for x in names if isinstance(x, str)))
        models[d] = [_enrich_local_model(d, n) for n in names]
    return models


def refresh_remote_models(min_interval=4.0):
    """远程模式：刷新 sync_cache 里的模型清单（有变化时清 combos 缓存）。返回是否执行了刷新。"""
    if is_local_comfy():
        return False
    now = time.time()
    if now - _REMOTE_MODELS_SYNC["ts"] < min_interval:
        return False
    if not _REMOTE_MODELS_LOCK.acquire(blocking=False):
        return False
    try:
        if time.time() - _REMOTE_MODELS_SYNC["ts"] < min_interval:
            return False
        models = fetch_comfy_models_only(2.5)
        _REMOTE_MODELS_SYNC["ts"] = time.time()
        if models is None:
            return False
        cache = load_sync_cache() or {}
        changed = cache.get("models") != models
        cache["models"] = models
        cache["comfy_url"] = COMFY
        cache["synced_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_sync_cache(cache)
        if changed:
            _COMBOS_CACHE["ts"] = 0.0
        try:
            _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
        except Exception:
            pass
        return True
    except Exception:
        return False
    finally:
        _REMOTE_MODELS_LOCK.release()


def remote_output_url(name, sub="", kind="output"):
    if is_local_comfy():
        return "/file/output/" + ((urllib.parse.quote(sub) + "/") if sub else "") + urllib.parse.quote(name)
    return "/api/view?" + urllib.parse.urlencode({"filename": name, "subfolder": sub or "", "type": kind})

def save_workflow_to_remote(name, payload):
    """通过 ComfyUI userdata 接口把工作流保存到远端 workflows 目录"""
    url = COMFY + "/api/userdata/" + urllib.parse.quote("workflows/" + name, safe="")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "comfy-panel"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status

def upload_image_to_remote(name, data):
    """把输入图通过远端 /upload/image 接口上传（multipart/form-data）"""
    boundary = "----comfyPanel" + uuid.uuid4().hex
    fn = name.replace('"', "_")
    body = (b"--" + boundary.encode() + b"\r\n" +
            ("Content-Disposition: form-data; name=\"image\"; filename=\"" + fn + "\"\r\n").encode("utf-8") +
            b"Content-Type: application/octet-stream\r\n\r\n" + data + b"\r\n" +
            b"--" + boundary.encode() + b"\r\n" +
            b"Content-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n" +
            b"--" + boundary.encode() + b"--\r\n")
    req = urllib.request.Request(COMFY + "/upload/image", data=body, method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=" + boundary,
                                          "User-Agent": "comfy-panel"})
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def prepare_video_inputs(api):
    """画布上游输出的视频引用（如 '视频/xxx.mp4 [output]'）LoadVideo 无法直接读取：
    提交前自动把 output 里的视频转存到 input 目录，替换成纯文件名。
    （LoadImage 支持 [output] 注解，但 LoadVideo 只认 input 目录里的文件。）"""
    for e in (api or {}).values():
        if not (isinstance(e, dict) and e.get("class_type") == "LoadVideo"):
            continue
        ins = e.get("inputs") or {}
        val = ins.get("file")
        if not isinstance(val, str) or not val.strip():
            continue
        s = val.strip()
        if s.startswith("localout::"):
            # 本机 output 目录的视频：远程模式下上传到远端 input 目录，本地模式复制到 input
            raw = s[len("localout::"):].replace("\\", "/").lstrip("/")
            base = os.path.basename(raw)
            if not base.lower().endswith(_VID_EXTS): continue
            src = safe_join(OUTPUT_DIR, raw)
            if src and os.path.isfile(src):
                try:
                    if is_local_comfy():
                        dst = os.path.join(INPUT_DIR, base)
                        if os.path.abspath(src) != os.path.abspath(dst): shutil.copy2(src, dst)
                    else:
                        upload_image_to_remote(base, open(src, "rb").read())
                    ins["file"] = base
                except Exception as ex:
                    print("[prepare_video_inputs] 本机视频转存失败:", s, ex)
            continue
        raw = s[:-9] if s.endswith(" [output]") else s
        raw = raw.replace("\\", "/").lstrip("/")
        base = os.path.basename(raw)
        sub = "/".join(raw.split("/")[:-1])
        if not base.lower().endswith(VIDEO_EXTS):
            continue
        # 已经是 input 目录的纯文件名（不带 [output] 且无子目录）：不处理
        if raw == base and not s.endswith(" [output]"):
            continue
        try:
            if is_local_comfy():
                src = safe_join(OUTPUT_DIR, raw)
                if src and os.path.isfile(src):
                    dst = os.path.join(INPUT_DIR, base)
                    if os.path.abspath(src) != os.path.abspath(dst):
                        shutil.copy2(src, dst)
                ins["file"] = base
            else:
                q = urllib.parse.urlencode({"filename": base, "subfolder": sub, "type": "output"})
                with urllib.request.urlopen(COMFY + "/api/view?" + q, timeout=30) as r:
                    data = r.read()
                upload_image_to_remote(base, data)
                ins["file"] = base
        except Exception as ex:
            print("[prepare_video_inputs] 视频转存失败:", s, ex)

# ---------------------------------------------------------------------------
# 自定义模型组：页面配置保存为模型组，可改名（内置组改名存别名）、删除（仅自定义）
# ---------------------------------------------------------------------------
def load_custom_groups():
    try:
        d = json.load(open(CUSTOM_GROUPS_FILE, encoding="utf-8"))
    except Exception:
        return []
    items = d.get("items") if isinstance(d, dict) else (d if isinstance(d, list) else [])
    if not isinstance(items, list): return []
    out = [g for g in items if isinstance(g, dict) and g.get("id")]
    # 兼容修复：曾保存过的自定义组若 snapshot.removed 里的模型被从 models 列表剔除，
    # 补回 models（选中该组时前端仍会按 removed 隐藏它们，但会出现在「已移除的模型」里可「＋ 添加」回来）
    for g in out:
        sn = g.get("snapshot") if isinstance(g.get("snapshot"), dict) else {}
        # 全新配置（fresh）的 models 就是用户选定的模型，不补回被排除的模板默认模型
        if g.get("fresh") or sn.get("fresh"): continue
        rem = sn.get("removed") if isinstance(sn.get("removed"), list) else []
        if not rem: continue
        models = g.get("models") if isinstance(g.get("models"), list) else []
        have = {str(m[0]) + "/" + str(m[1]) for m in models if isinstance(m, (list, tuple)) and len(m) >= 2}
        for k in rem:
            if not isinstance(k, str) or k in have or "/" not in k: continue
            d, nm = k.split("/", 1)
            models.append([d, nm, "配方模型", ""])
            have.add(k)
        g["models"] = models
    return out

def save_custom_groups(items):
    tmp = CUSTOM_GROUPS_FILE + ".tmp"
    json.dump({"items": items}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, CUSTOM_GROUPS_FILE)

def load_group_aliases():
    try:
        d = json.load(open(GROUP_ALIAS_FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def save_group_aliases(d):
    tmp = GROUP_ALIAS_FILE + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, GROUP_ALIAS_FILE)

def load_hidden_groups():
    v = load_settings().get("hidden_groups")
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

def save_hidden_groups(ids):
    st = load_settings()
    st["hidden_groups"] = list(dict.fromkeys(ids))
    save_settings(st)

GROUP_CONFIG_FILE = os.path.join(HERE, "group_configs.json")

def load_group_configs():
    """内置模型组下保存的页面配置（快照）：{group_id: {recipe, overrides, disabled, removed, extra, updated_at}}"""
    try:
        d = json.load(open(GROUP_CONFIG_FILE, encoding="utf-8"))
    except Exception:
        return {}
    items = d.get("items") if isinstance(d, dict) else None
    return items if isinstance(items, dict) else {}

def save_group_configs(items):
    tmp = GROUP_CONFIG_FILE + ".tmp"
    json.dump({"items": items}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, GROUP_CONFIG_FILE)

# ---- 模型改名记录与别名：改名前 / 改名后的名字都视为同一个模型 ----
MODEL_RENAME_FILE = os.path.join(HERE, "model_renames.json")

def load_model_renames():
    """{ "folder/当前文件名": {"original": "最早的名字(相对文件名)", "renamed_at": ...} }"""
    try:
        d = json.load(open(MODEL_RENAME_FILE, encoding="utf-8"))
        raw = d.get("items") if isinstance(d, dict) else None
        return {str(k): v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
    except Exception:
        return {}

def save_model_renames(items):
    tmp = MODEL_RENAME_FILE + ".tmp"
    json.dump({"items": items}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, MODEL_RENAME_FILE)

def model_alias_key_map():
    """{ "folder/改名前名": "folder/改名后名" }（同时给出纯文件名映射）"""
    out = {}
    for k, ent in load_model_renames().items():
        if "/" not in k: continue
        f, cur = k.split("/", 1)
        orig = str((ent or {}).get("original") or "")
        if orig and orig != cur:
            out[f + "/" + orig] = f + "/" + cur
    return out

def model_alias_basename_map():
    """{ 改名前文件名: 改名后文件名 }（跨目录合并）"""
    out = {}
    for ok, nk in model_alias_key_map().items():
        out[ok.split("/", 1)[1]] = nk.split("/", 1)[1]
    return out

def installed_model_key_set():
    out = set()
    try:
        for d, items in current_models().items():
            for it in items:
                if isinstance(it, dict) and it.get("name"): out.add(d + "/" + it["name"])
    except Exception:
        pass
    return out

def installed_alias_basename_map():
    """只包含「改名后的文件确实已安装」的别名映射（远程/本地当前模型列表里存在才替换）"""
    inst = installed_model_key_set()
    out = {}
    for ok, nk in model_alias_key_map().items():
        if nk in inst:
            out[ok.split("/", 1)[1]] = nk.split("/", 1)[1]
    return out

def apply_aliases_to_group(g):
    """把模型组及快照里引用的改名前旧名替换为当前文件名（仅当改名后的文件已安装）。
    返回新对象，不修改 GROUPS 里的原始定义。"""
    import copy
    if not isinstance(g, dict): return g
    if not load_model_renames(): return g
    inst = installed_model_key_set()
    raw_map = model_alias_key_map()
    amap = {ok: nk for ok, nk in raw_map.items() if nk in inst}
    if not amap: return g
    bmap = {ok.split("/", 1)[1]: nk.split("/", 1)[1] for ok, nk in amap.items()}
    g = copy.deepcopy(g)
    def fix_key(k):
        return amap.get(k, k)
    for field in ("models", "optional"):
        arr = g.get(field)
        if isinstance(arr, list):
            for m in arr:
                if isinstance(m, list) and len(m) >= 2:
                    nk = amap.get(str(m[0]) + "/" + str(m[1]))
                    if nk and "/" in nk: m[1] = nk.split("/", 1)[1]
    sn = g.get("snapshot")
    if isinstance(sn, dict):
        for fld in ("removed", "disabled"):
            if isinstance(sn.get(fld), list):
                sn[fld] = [fix_key(str(x)) for x in sn[fld]]
        if isinstance(sn.get("extra"), list):
            sn["extra"] = [bmap.get(str(x), str(x)) for x in sn["extra"]]
        ov = sn.get("overrides")
        if isinstance(ov, dict):
            sn["overrides"] = {kk: (fix_key(str(v)) if v else v) for kk, v in ov.items()}
    return g

def effective_groups():
    """bootstrap 用：内置组（套用改名别名，跳过隐藏的；带「保存到当前组」的快照）+ 自定义组"""
    alias = load_group_aliases()
    hidden = set(load_hidden_groups())
    gcfgs = load_group_configs()
    out = []
    for g in GROUPS:
        if g["id"] in hidden: continue
        gg = dict(g)
        if alias.get(g["id"]):
            gg["name"] = alias[g["id"]]
            gg["renamed"] = True
        cfg = gcfgs.get(g["id"])
        if isinstance(cfg, dict) and cfg.get("recipe"):
            gg["snapshot"] = cfg
            gg["has_saved_config"] = True
        out.append(gg)
    out.extend(load_custom_groups())
    # 模型改名前 / 改名后的名字都兼容：组和快照里的旧名映射到当前文件名
    out = [apply_aliases_to_group(g) for g in out]
    return out

def build_group_models(recipe, overrides, extra):
    """按配方 + 覆盖 + 追加生成模型组的模型列表（保留配方全部模型，移除项只记在 snapshot.removed）"""
    cm = combos()["models"]
    recipe_models = combos()["recipe_models"].get(recipe, [])
    models, seen = [], set()
    def add(dir_, nm, role):
        key = dir_ + "/" + nm
        if not nm or key in seen: return
        seen.add(key)
        models.append([dir_, nm, role, ""])
    for k in recipe_models:
        m = cm.get(k)
        if m: add(m["dir"], m["name"], "配方模型")
    role_label = {"main": "覆盖主干", "vae": "覆盖 VAE", "clip": "覆盖文本编码器", "clip_vision": "覆盖 CLIP Vision"}
    for role, k in (overrides or {}).items():
        m = cm.get(k)
        if m: add(m["dir"], m["name"], role_label.get(role, "覆盖"))
    for nm in (extra or []):
        m = next((v for v in cm.values() if v["name"] == nm), None)
        if m: add(m["dir"], m["name"], "追加 LoRA")
    return models

def auto_recipe_for_main(main_key, category=""):
    """全新配置留空模板时：按主模型架构在当前分类下自动匹配一个配方模板"""
    cm = combos()["models"]
    m = cm.get(main_key) or {}
    arch = m.get("arch") or ""
    if not arch and main_key and "/" in main_key:
        d, nm = main_key.split("/", 1); arch = model_arch(d, nm)
    cands = []
    for r in RECIPES:
        if category and not (r.get("category") == category or category in (r.get("categories") or [])):
            continue
        keys = combos()["recipe_models"].get(r["id"], [])
        mkeys = [cm[k] for k in keys if k in cm and cm[k].get("dir") in ("checkpoints", "diffusion_models", "unet")]
        if not mkeys: continue
        for mm in mkeys:
            a2 = mm.get("arch") or ""
            if arch and (a2 == arch or arch_compat(arch, a2) or arch_compat(a2, arch)):
                cands.append(r); break
    if not cands: return None
    for r in cands:
        if not r.get("i2i_from"): return r
    return cands[0]

def build_effective_models(recipe, overrides, extra):
    """按模板实际生效的模型链生成清单：模板模型按角色覆盖替换，再追加 LoRA（不含被排除的模板默认模型）"""
    cm = combos()["models"]
    out, seen = [], set()
    role_names = {"main": "主干底模", "vae": "VAE", "clip": "文本编码器", "clip_vision": "CLIP Vision"}
    def add_k(k, role):
        if not k or "/" not in k or k in seen: return
        d, nm = k.split("/", 1)
        m = cm.get(k)
        if m: nm = m["name"]
        seen.add(k); out.append([d, nm, role, ""])
    for k in combos()["recipe_models"].get(recipe, []):
        m = cm.get(k) or {}
        d = m.get("dir") or (k.split("/", 1)[0] if "/" in k else "")
        role = ""
        if d in ("checkpoints", "diffusion_models", "unet"): role = "main"
        elif d == "vae": role = "vae"
        elif d in ("text_encoders", "clip"): role = "clip"
        elif d == "clip_vision": role = "clip_vision"
        ovk = (overrides or {}).get(role) if role else None
        if ovk: add_k(ovk, role_names.get(role, "自选模型"))
        else: add_k(k, "配方模型")
    for nm in (extra or []):
        m = next((v for v in cm.values() if v["name"] == nm), None)
        if m: add_k(m["dir"] + "/" + m["name"], "LoRA")
    return out

def build_custom_group(name, category, recipe, overrides, disabled, extra, removed=None):
    models = build_group_models(recipe, overrides, extra)
    rec = next((r for r in all_recipes() if r["id"] == recipe), None)
    rname = rec["name"] if rec else recipe
    if category:
        cats = [category]
    elif rec:
        cats = list(rec.get("categories") or [rec.get("category") or "t2i"])
    else:
        cats = ["t2i"]
    return {
        "id": "grp_custom_" + uuid.uuid4().hex[:8],
        "category": cats[0], "categories": cats,
        "name": name, "tag": "自定义模型组", "accent": "green",
        "desc": "自定义模型组：保存自「" + rname + "」的页面配置（主干 / VAE / 编码器覆盖、LoRA 禁用/移除与追加都会保留）。选中即按保存时配置生效，可改名或删除。",
        "models": models, "optional": [], "recipes": [recipe] if recipe else [],
        "custom": True, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "snapshot": {"recipe": recipe,
                     "overrides": {k: v for k, v in (overrides or {}).items() if v},
                     "disabled": list(disabled or []),
                     "removed": list(removed or []),
                     "extra": list(extra or [])},
    }

# ---------------------------------------------------------------------------
# 模型下载 & SSH 远端上传
# ---------------------------------------------------------------------------
import re, posixpath

DL_STATE_FILE = os.path.join(HERE, "dl_state.json")
DL_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) comfy-panel/1.0"
MODEL_FILE_EXTS = (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".sft", ".bin")

# 固定的模型子目录（下载目标只允许这些文件夹；可在界面上改选）
DL_DIRS = [
    ("checkpoints", "底模 Checkpoint（单文件全模型）"),
    ("diffusion_models", "扩散主模型（UNet / DiT / 首尾帧）"),
    ("unet", "UNet 目录（Wan2.2 GGUF 主模型等）"),
    ("text_encoders", "文本编码器（CLIP / T5 / UMT5 / Qwen）"),
    ("vae", "VAE"),
    ("loras", "LoRA / LyCORIS"),
    ("clip_vision", "CLIP Vision"),
    ("controlnet", "ControlNet"),
    ("ipadapter", "IPAdapter"),
    ("upscale_models", "放大 / 超分模型"),
    ("embeddings", "Embedding / Textual Inversion"),
    ("style_models", "风格模型"),
    ("ultralytics", "检测模型（bbox / 人脸 / 身体）"),
    ("frame_interpolation", "帧插值 / 补帧模型（RIFE / FILM）"),
]
DL_FOLDER_KEYS = [k for k, _ in DL_DIRS]
DL_FOLDER_LABELS = dict(DL_DIRS)
# ComfyUI 节点原生目录别名 → 面板下载目录（按优先级排序）
DL_FOLDER_ALIASES = {
    "unet_gguf": ("unet", "diffusion_models"),
    "diffusion_models_gguf": ("diffusion_models", "unet"),
    "clip_gguf": ("text_encoders",),
    "text_encoders_gguf": ("text_encoders",),
}

def dl_norm_folder(folder):
    """把 ComfyUI 原始目录名归一到面板下载目录，返回候选目录列表"""
    f = str(folder or "").strip()
    if f in DL_FOLDER_KEYS:
        return [f]
    return list(DL_FOLDER_ALIASES.get(f, []))

# 模型类型识别标签
DL_TYPE_LABELS = {
    "frame_interpolation": "帧插值 / 补帧模型（RIFE / FILM）",
    "checkpoints": "底模 Checkpoint（单文件全模型）",
    "diffusion_models": "扩散主模型（UNet / DiT）",
    "unet": "UNet 主模型（GGUF）",
    "text_encoders": "文本编码器（CLIP / T5 / UMT5 / Qwen）",
    "vae": "VAE 解码器",
    "loras": "LoRA 微调模型",
    "clip_vision": "CLIP Vision 视觉编码器",
    "controlnet": "ControlNet 控制模型",
    "ipadapter": "IPAdapter 参考图模型",
    "upscale_models": "放大 / 超分模型",
    "embeddings": "Embedding / Textual Inversion",
    "style_models": "风格模型",
    "ultralytics": "检测模型（Ultralytics）",
}


def dl_human(n):
    try:
        n = float(n)
    except Exception:
        return "—"
    if n <= 0:
        return "—"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return (("%d B" % int(n)) if u == "B" else ("%.2f %s" % (n, u)))
        n /= 1024.0
    return "—"


_DL_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_DL_DIRECT_OPENER_NOSSL = None


def dl_open(req, timeout=20):
    """打开远程请求：先绕过环境变量代理直连（避免失效 HTTP_PROXY 报 Tunnel 502），
    直连失败且环境配了代理时再回退走代理；证书校验失败时退化为不校验。"""
    global _DL_DIRECT_OPENER_NOSSL
    last = None
    need_nossl = False
    for opener in (_DL_DIRECT_OPENER,):
        try:
            return opener.open(req, timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except Exception as ex:
            last = ex
            s = str(ex).upper()
            if "CERTIFICATE" in s or "SSL" in s:
                need_nossl = True
    if need_nossl:
        import ssl
        if _DL_DIRECT_OPENER_NOSSL is None:
            _DL_DIRECT_OPENER_NOSSL = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
        try:
            return _DL_DIRECT_OPENER_NOSSL.open(req, timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except Exception as ex:
            last = ex
    try:
        return urllib.request.urlopen(req, timeout=min(timeout, 15))
    except urllib.error.HTTPError:
        raise
    except Exception:
        raise last


def dl_mirror_alternatives(url):
    """HuggingFace / hf-mirror 互备，某一镜像不通时自动切换"""
    if "://hf-mirror.com/" in url:
        return [url.replace("://hf-mirror.com/", "://huggingface.co/")]
    if "://huggingface.co/" in url:
        return [url.replace("://huggingface.co/", "://hf-mirror.com/")]
    return []


def dl_open_for_download(req, url, timeout=40):
    """依次尝试当前链接与备用镜像，返回 (resp, 实际使用的 url)"""
    last = None
    for u in [url] + dl_mirror_alternatives(url):
        r = urllib.request.Request(u, headers=dict(req.headers), method=req.get_method())
        try:
            return dl_open(r, timeout), u
        except urllib.error.HTTPError as ex:
            if ex.code in (416,): raise
            last = ex
        except Exception as ex:
            last = ex
    raise last


def dl_http_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": DL_UA, "Accept": "application/json"})
    with dl_open(req, timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# ---- 配置：项目位置 / models 位置 / HF 镜像 / SSH ----
def dl_project_root():
    st = load_settings()
    pr = str(st.get("project_root") or "").strip()
    return pr or ROOT


def dl_models_root():
    st = load_settings()
    mr = str(st.get("models_root") or "").strip()
    if mr:
        return mr
    return os.path.join(dl_project_root(), "models")


def dl_downloads_root():
    """远程资源（ComfyUI 出图/视频、远端模型）下载到本地的保存根目录"""
    return os.path.join(WORKSPACE, "downloads", "remote")


def dl_ssh_config():
    st = load_settings()
    s = st.get("ssh") if isinstance(st.get("ssh"), dict) else {}
    return s


def dl_ssh_ready(cfg=None):
    s = cfg if isinstance(cfg, dict) else dl_ssh_config()
    return bool(s.get("host") and s.get("user") and (s.get("password") or s.get("key_path")))


def dl_public_config():
    st = load_settings()
    s = dl_ssh_config()
    return {
        "project_root": dl_project_root(),
        "models_root": dl_models_root(),
        "downloads_root": dl_downloads_root(),
        "models_root_custom": bool(str(st.get("models_root") or "").strip()),
        "hf_mirror": bool(st.get("hf_mirror", True)),
        "ssh": {
            "host": s.get("host", ""), "port": s.get("port", 22), "user": s.get("user", ""),
            "key_path": s.get("key_path", ""), "remote_dir": s.get("remote_dir", ""),
            "has_password": bool(s.get("password")), "has_passphrase": bool(s.get("passphrase")),
        },
        "ssh_ready": dl_ssh_ready(s),
    }


def dl_save_config(body):
    st = load_settings()
    if "project_root" in body:
        pr = str(body.get("project_root") or "").strip().strip('"')
        if pr:
            st["project_root"] = os.path.abspath(os.path.expanduser(pr))
    if "models_root" in body:
        mr = str(body.get("models_root") or "").strip().strip('"')
        st["models_root"] = os.path.abspath(os.path.expanduser(mr)) if mr else ""
    if "hf_mirror" in body:
        st["hf_mirror"] = bool(body.get("hf_mirror"))
    if isinstance(body.get("ssh"), dict):
        cur = dict(dl_ssh_config())
        inc = body["ssh"]
        for k in ("host", "user", "key_path", "remote_dir"):
            if k in inc:
                cur[k] = str(inc.get(k) or "").strip()
        if "port" in inc:
            try:
                cur["port"] = max(1, min(65535, int(inc.get("port") or 22)))
            except Exception:
                cur["port"] = 22
        if inc.get("password"):
            cur["password"] = str(inc["password"])
        if inc.get("clear_password"):
            cur.pop("password", None)
        if inc.get("passphrase"):
            cur["passphrase"] = str(inc["passphrase"])
        if inc.get("clear_passphrase"):
            cur.pop("passphrase", None)
        st["ssh"] = cur
    save_settings(st)
    return dl_public_config()


def dl_rewrite_url(url):
    """HF 加速镜像开关：下载时把 huggingface.co 与 hf-mirror.com 互转"""
    if load_settings().get("hf_mirror", True):
        if "://huggingface.co/" in url:
            return url.replace("://huggingface.co/", "://hf-mirror.com/")
    else:
        if "://hf-mirror.com/" in url:
            return url.replace("://hf-mirror.com/", "://huggingface.co/")
    return url


# ---- 模型类型推断：文件名 / 链接 / Civitai 元数据 -> 固定目录 ----
def dl_guess_type(filename, url="", meta_type="", repo=""):
    name = (filename or "").lower()
    u = (url or "").lower()
    rp = (repo or "").lower()
    hay = " ".join([name, rp, u.split("?")[0][-120:]])
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    mt = (meta_type or "").strip().lower()
    if mt:
        table = [
            (("checkpoint",), "checkpoints"), (("lora", "locon", "dora"), "loras"),
            (("vae",), "vae"), (("textualinversion", "textual inversion", "embedding"), "embeddings"),
            (("hypernetwork",), "hypernetworks"), (("controlnet", "control net"), "controlnet"),
            (("upscaler", "upscale"), "upscale_models"), (("ipadapter", "ip adapter"), "ipadapter"),
            (("style",), "style_models"), (("poses", "pose"), "controlnet"),
        ]
        for keys, folder in table:
            if folder in DL_FOLDER_KEYS and any(k in mt for k in keys):
                return folder, DL_TYPE_LABELS.get(folder, folder), "Civitai 标注类型：" + str(meta_type)
    if "vae" in name or name in ("ae.safetensors", "ae.sft") or "/vae/" in u:
        return "vae", DL_TYPE_LABELS["vae"], "文件名/路径包含 VAE"
    if "clip_vision" in name or "clip-vision" in name or "image_encoder" in name or "clip_vision" in u:
        return "clip_vision", DL_TYPE_LABELS["clip_vision"], "文件名/路径包含 CLIP Vision"
    if any(k in name for k in ("umt5", "t5xxl", "t5-xxl", "t5xl", "clip_l", "clip_g", "qwen3", "qwen_3", "qwen2", "qwen_2", "text_encoder", "text-encoder", "llava")) or "text_encoders/" in u:
        return "text_encoders", DL_TYPE_LABELS["text_encoders"], "文件名/路径匹配文本编码器关键字"
    if any(k in name for k in ("rife", "film_net", "filmnet", "frame_interp")) or "frame_interpolation/" in u or "frame-interpolation" in rp:
        return "frame_interpolation", DL_TYPE_LABELS["frame_interpolation"], "文件名/路径匹配帧插值补帧模型"
    if any(k in name for k in ("lora", "lightning", "lightx2v", "distill")) or "/loras/" in u or "loras/" in rp:
        return "loras", DL_TYPE_LABELS["loras"], "文件名/路径匹配 LoRA / 蒸馏加速 LoRA"
    if "ip-adapter" in name or "ipadapter" in name or "ip_adapter" in name or "ip-adapter" in u or "ipadapter" in rp:
        return "ipadapter", DL_TYPE_LABELS["ipadapter"], "文件名/路径包含 IPAdapter"
    if "controlnet" in name or name.startswith("control_") or "controlnet" in u or "controlnet" in rp:
        return "controlnet", DL_TYPE_LABELS["controlnet"], "文件名/路径包含 ControlNet"
    if any(k in name for k in ("esrgan", "upscale", "ultrasharp", "ultra_sharp", "remacri", "nmkd", "siax",
                               "swinir", "dat2", "codeformer", "gfpgan", "waifu2x", "hat_gan", "aniscale")):
        return "upscale_models", DL_TYPE_LABELS["upscale_models"], "文件名匹配放大/修复模型"
    if "embedding" in name or "textual_inversion" in name or "/embeddings/" in u:
        return "embeddings", DL_TYPE_LABELS["embeddings"], "文件名/路径包含 embedding"
    if any(k in name for k in ("yolo", "bbox", "face_yolo", "sam_vit")):
        return "ultralytics", DL_TYPE_LABELS["ultralytics"], "文件名匹配检测模型"
    if ext == "gguf":
        if "wan2.2" in hay or "wan22" in hay or "ti2v" in hay:
            return "unet", DL_TYPE_LABELS["unet"], "Wan2.2 系列 GGUF 主模型 → unet"
        if "flf2v" in hay or "wan2.1" in hay or "wan2_1" in hay or "z_image" in hay or "z-image" in hay:
            return "diffusion_models", DL_TYPE_LABELS["diffusion_models"], "GGUF 扩散主模型 → diffusion_models"
        return "diffusion_models", DL_TYPE_LABELS["diffusion_models"], "GGUF 扩散主模型（未匹配到 Wan2.2 关键字）"
    if ("unet" in name or "diffusion" in name or "/diffusion_models/" in u or "/unet/" in u
            or "diffusion_models" in u or "diffusion_models" in rp
            or any(k in hay for k in ("z_image", "z-image", "qwen_image", "qwen-image",
                                      "wan2.1", "wan2.2", "wan2_1", "wan2_2", "ti2v", "flf2v"))):
        return "diffusion_models", DL_TYPE_LABELS["diffusion_models"], "文件名/路径匹配扩散主模型"
    if ext in ("pt", "pth"):
        return "ultralytics", DL_TYPE_LABELS["ultralytics"], ".pt/.pth 权重默认按检测/插件模型处理（可手动改目录）"
    if ext == "ckpt":
        return "checkpoints", DL_TYPE_LABELS["checkpoints"], ".ckpt 单文件底模"
    if ext in ("safetensors", "sft"):
        return "checkpoints", DL_TYPE_LABELS["checkpoints"], "safetensors 未匹配到专用关键字，默认按 Checkpoint 底模处理（可在下拉里改）"
    return "checkpoints", DL_TYPE_LABELS["checkpoints"], "默认归类，可手动改目标目录"


# ---- HuggingFace 仓库文件（带内存缓存） ----
_HF_REPO_CACHE = {}


def dl_hf_repo_files(repo, force=False):
    """返回 ([{path,size}] | None, err)"""
    key = repo
    now = time.time()
    hit = _HF_REPO_CACHE.get(key)
    if hit and not force and now - hit["ts"] < 600:
        return hit["files"], hit["err"]
    files, err = None, None
    last_err = ""
    for base in ("https://huggingface.co", "https://hf-mirror.com"):
        try:
            d = dl_http_json(base + "/api/models/" + repo + "?blobs=true", 6)
            files = []
            for s in (d.get("siblings") or []):
                p = s.get("rfilename") or ""
                if p.lower().endswith(MODEL_FILE_EXTS):
                    files.append({"path": p, "size": s.get("size")})
            err = None
            break
        except Exception as ex:
            last_err = str(ex)[:160]
            err = last_err
    _HF_REPO_CACHE[key] = {"ts": now, "files": files, "err": err}
    return files, err


# ---- 推荐模型：从 HuggingFace 接口实时获取文件与体积 ----
DL_RECOMMEND_SPECS = [
    # 补全当前工作流缺口
    {"group": "补齐当前工作流缺件（4GB 显存友好）", "repo": "QuantStack/Wan2.2-TI2V-5B-GGUF",
     "match": r"^(?:.*/)?Wan2\.2-TI2V-5B-Q(?:3_K_M|4_K_M)\.gguf$", "folder": "unet",
     "type": "Wan2.2 TI2V 5B 主模型（GGUF）",
     "desc": "图生视频 / 文生视频主干。4GB 显存建议 Q3_K_M（约 2.5GB）；搭配 UMT5 编码器 + Wan2.2 VAE，配好即可启用「文生视频」与图生视频配方。"},
    {"group": "补齐当前工作流缺件（4GB 显存友好）", "repo": "city96/umt5-xxl-encoder-gguf",
     "match": r"^umt5-xxl-encoder-Q(?:3_K_M|4_K_M|5_K_M)\.gguf$", "folder": "text_encoders",
     "type": "UMT5-XXL 文本编码器（GGUF）",
     "desc": "Wan 系列视频模型的文本编码器；你的配方用的是 Q4_K_M 档，CLIPLoader 类型选 wan。"},
    {"group": "补齐当前工作流缺件（4GB 显存友好）", "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
     "path": "split_files/vae/wan2.2_vae.safetensors", "folder": "vae",
     "type": "Wan2.2 视频 VAE", "desc": "Wan2.2 系列视频解码 VAE（约 1.4GB）。"},
    {"group": "补齐当前工作流缺件（4GB 显存友好）", "repo": "city96/Wan2.1-FLF2V-14B-720P-gguf",
     "match": r"^wan2\.1-flf2v-14b-720p-Q(?:3_K_M|3_K_S|4_K_M)\.gguf$", "folder": "diffusion_models",
     "type": "Wan2.1 FLF2V 14B 首尾帧（GGUF）",
     "desc": "首尾帧生成视频主干。14B 在 4GB 显存下靠内存交换，建议 Q3 档（约 8GB 磁盘）。"},
    {"group": "补齐当前工作流缺件（4GB 显存友好）", "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
     "path": "split_files/clip_vision/clip_vision_h.safetensors", "folder": "clip_vision",
     "type": "CLIP Vision H", "desc": "首尾帧工作流与 IPAdapter 共用的视觉编码器（约 1.2GB）。"},
    # Z-Image
    {"group": "Z-Image Turbo 官方分件（Comfy-Org）", "repo": "Comfy-Org/z_image_turbo",
     "match": r"^split_files/diffusion_models/z_image_turbo_(?:int8_convrot|bf16|nvfp4)\.safetensors$", "folder": "diffusion_models",
     "type": "Z-Image Turbo 主模型（DiT）",
     "desc": "int8_convrot 约 6.2GB，是 4GB 显存下最实用的版本；bf16 更大。"},
    {"group": "Z-Image Turbo 官方分件（Comfy-Org）", "repo": "Comfy-Org/z_image_turbo",
     "match": r"^split_files/text_encoders/qwen_3_4b(?:_fp[48]_mixed)?\.safetensors$", "folder": "text_encoders",
     "type": "Qwen3-4B 文本编码器（Z-Image 专用）",
     "desc": "Z-Image 的文本编码器；CLIPLoader 类型选 lumina2。"},
    {"group": "Z-Image Turbo 官方分件（Comfy-Org）", "repo": "Comfy-Org/z_image_turbo",
     "path": "split_files/vae/ae.safetensors", "folder": "vae",
     "type": "FLUX / Z-Image VAE", "desc": "即 ae.safetensors（约 0.33GB）。"},
    {"group": "Z-Image Turbo 官方分件（Comfy-Org）", "repo": "Comfy-Org/z_image_turbo",
     "path": "split_files/loras/z_image_turbo_distill_patch_lora_bf16.safetensors", "folder": "loras",
     "type": "Z-Image Turbo 蒸馏补丁 LoRA", "desc": "可叠加在 Z-Image Turbo 上调节速度/质量（约 0.16GB）。"},
    # 通用
    {"group": "通用底模 / 编码器", "repo": "Comfy-Org/stable-diffusion-v1-5-archive",
     "path": "v1-5-pruned-emaonly-fp16.safetensors", "folder": "checkpoints",
     "type": "SD1.5 底模（fp16）", "desc": "经典 SD1.5 单文件底模（约 2GB），4GB 显存跑得动。"},
    {"group": "通用底模 / 编码器", "repo": "stabilityai/stable-diffusion-xl-base-1.0",
     "path": "sd_xl_base_1.0.safetensors", "folder": "checkpoints",
     "type": "SDXL Base 1.0 底模", "desc": "SDXL 官方底模（约 6.9GB），4GB 显存需低显存交换或放远端机器。"},
    {"group": "通用底模 / 编码器", "repo": "Comfy-Org/flux1-schnell",
     "path": "flux1-schnell-fp8.safetensors", "folder": "checkpoints",
     "type": "FLUX.1 schnell（fp8 单文件）", "desc": "约 17GB，本地 4GB 显存偏大，适合下载后上传到远端。"},
    # 放大 / 超分
    {"group": "放大 / 超分模型", "repo": "Kim2091/UltraSharp",
     "path": "4x-UltraSharp.pth", "folder": "upscale_models",
     "type": "4x-UltraSharp 放大模型（4×）",
     "desc": "「图片放大 2 倍」工作流（放大 / 超分）用的 AI 超分模型：4 倍超分后缩回 2 倍，1024×720 → 2048×1440，约 67MB。"},
    {"group": "放大 / 超分模型（视频高清）", "repo": "xinntao/Real-ESRGAN",
     "path": "RealESRGAN_x2plus.pth", "folder": "upscale_models",
     "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
     "type": "RealESRGAN_x2plus 2× 真超分（视频人脸清晰）",
     "desc": "「图片生成视频」高清工作流用的 2× 真超分模型：13 帧 512² → 1024² 恢复五官细节后再 RIFE 4× 补帧，约 67MB，比逐帧 4× 超分快 10 倍以上。"},
    # 视频加速 / 补帧（服务器端下载，配「视频加速」系列工作流）
    {"group": "视频加速与补帧（服务器端下载）", "repo": "Kijai/WanVideo_comfy",
     "path": "FastWan/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors", "folder": "loras",
     "url": "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/FastWan/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors",
     "size": 660874456,
     "type": "Wan2.2-5B FastWan 4 步蒸馏加速 LoRA",
     "desc": "配「视频加速-5B-4步蒸馏」工作流：叠加在 Wan2.2-TI2V-5B-Q4 上，steps 4–8、cfg 1.0，8GB 显存下把 2–3 秒视频从十几分钟压到 1–3 分钟（约 630MB）。"},
    {"group": "视频加速与补帧（服务器端下载）", "repo": "Kijai/WanVideo_comfy",
     "path": "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "folder": "loras",
     "url": "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
     "size": 738000000,
     "type": "Wan2.1-14B LightX2V 4 步蒸馏加速 LoRA",
     "desc": "配「视频加速-首尾帧-14B-4步蒸馏」工作流：叠加在 Wan2.1-FLF2V-14B-Q3 上，steps 4–8、cfg 1.0；rank64 约 704MB（也可在推荐列表里选 rank32 更小）。"},
    {"group": "视频加速与补帧（服务器端下载）", "repo": "Kijai/WanVideo_comfy",
     "path": "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank32_bf16.safetensors", "folder": "loras",
     "url": "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank32_bf16.safetensors",
     "size": 373424368,
     "type": "Wan2.1-14B LightX2V 4 步蒸馏加速 LoRA（rank32 小体积）",
     "desc": "14B 首尾帧加速 LoRA 的轻量版，显存/磁盘更省，效果与 rank64 接近。"},
    {"group": "视频加速与补帧（服务器端下载）", "repo": "Comfy-Org/frame_interpolation",
     "path": "frame_interpolation/rife_v4.26.safetensors", "folder": "frame_interpolation",
     "url": "https://huggingface.co/Comfy-Org/frame_interpolation/resolve/main/frame_interpolation/rife_v4.26.safetensors",
     "size": 22674688,
     "type": "RIFE V4.26 帧插值补帧模型",
     "desc": "配「视频后处理-帧插值补帧2倍」工作流：把 16fps 的视频补齐到 32fps，无需多生成帧即可获得流畅动态（约 22MB）。"},
    # 控图扩展：ControlNet v1.1 SD1.5 fp16（ComfyUI 官方整理版）
    {"group": "控图扩展 · ControlNet SD1.5（姿态 / 深度 / 线稿 / 边缘）", "repo": "comfyanonymous/ControlNet-v1-1_fp16_safetensors",
     "path": "control_v11p_sd15_openpose_fp16.safetensors", "folder": "controlnet", "size": 722601100,
     "type": "ControlNet SD1.5 OpenPose 姿态（fp16）",
     "desc": "姿态控制：OpenPose 骨架图 → ControlNet 控制人物动作/站姿（配 SD1.5 底模：麦橘写实 v2 / 国风3 / SD1.5 通用底模），约 722MB。"},
    {"group": "控图扩展 · ControlNet SD1.5（姿态 / 深度 / 线稿 / 边缘）", "repo": "comfyanonymous/ControlNet-v1-1_fp16_safetensors",
     "path": "control_v11f1p_sd15_depth_fp16.safetensors", "folder": "controlnet", "size": 722601100,
     "type": "ControlNet SD1.5 Depth 深度（fp16）",
     "desc": "深度控制：按深度图锁景深与前后景关系，约 722MB。"},
    {"group": "控图扩展 · ControlNet SD1.5（姿态 / 深度 / 线稿 / 边缘）", "repo": "comfyanonymous/ControlNet-v1-1_fp16_safetensors",
     "path": "control_v11p_sd15_canny_fp16.safetensors", "folder": "controlnet", "size": 722601100,
     "type": "ControlNet SD1.5 Canny 边缘（fp16）",
     "desc": "边缘控制：按 Canny 线稿锁轮廓与构图，约 722MB。"},
    {"group": "控图扩展 · ControlNet SD1.5（姿态 / 深度 / 线稿 / 边缘）", "repo": "comfyanonymous/ControlNet-v1-1_fp16_safetensors",
     "path": "control_v11p_sd15_lineart_fp16.safetensors", "folder": "controlnet", "size": 722601100,
     "type": "ControlNet SD1.5 Lineart 线稿（fp16）",
     "desc": "线稿控制：动漫/插画线稿上色与描线，约 722MB。"},
    # 文生视频专用（可选）：Wan2.2-T2V-A14B 双专家 GGUF
    {"group": "文生视频专用 · Wan2.2-T2V-A14B（可选 · 14B 双专家 GGUF）", "repo": "QuantStack/Wan2.2-T2V-A14B-GGUF",
     "path": "HighNoise/Wan2.2-T2V-A14B-HighNoise-Q3_K_M.gguf", "folder": "unet", "size": 7174468096,
     "type": "Wan2.2 T2V-A14B 高噪声专家（Q3_K_M，GGUF）",
     "desc": "专用文生视频主干第一段（去噪前段，主管构图/动态），约 7.2GB；必须与 LowNoise 成对使用，配 UMT5 编码器 + Wan2.1 VAE。4GB 显存会非常慢；日常文生视频直接用已装的 Wan2.2-5B 即可（免下载）。"},
    {"group": "文生视频专用 · Wan2.2-T2V-A14B（可选 · 14B 双专家 GGUF）", "repo": "QuantStack/Wan2.2-T2V-A14B-GGUF",
     "path": "LowNoise/Wan2.2-T2V-A14B-LowNoise-Q3_K_M.gguf", "folder": "unet", "size": 7174468096,
     "type": "Wan2.2 T2V-A14B 低噪声专家（Q3_K_M，GGUF）",
     "desc": "专用文生视频主干第二段（去噪后段，主管细节/质感），约 7.2GB；须与 HighNoise 成对使用。"},
    # 视频生成视频：Wan2.2-VACE-Fun-A14B 双专家 GGUF
    {"group": "视频生成视频 · Wan2.2-VACE-Fun-A14B（14B 双专家 GGUF）", "repo": "QuantStack/Wan2.2-VACE-Fun-A14B-GGUF",
     "path": "HighNoise/Wan2.2-VACE-Fun-A14B-high-noise-Q3_K_M.gguf", "folder": "unet", "size": 8636061600,
     "type": "Wan2.2 VACE-Fun-A14B 高噪声专家（Q3_K_M，GGUF）",
     "desc": "视频编辑/参考控制主干第一段，约 8.6GB；须与 LowNoise 成对使用，配 UMT5 编码器 + Wan2.1 VAE。4GB 显存很慢。"},
    {"group": "视频生成视频 · Wan2.2-VACE-Fun-A14B（14B 双专家 GGUF）", "repo": "QuantStack/Wan2.2-VACE-Fun-A14B-GGUF",
     "path": "LowNoise/Wan2.2-VACE-Fun-A14B-low-noise-Q3_K_M.gguf", "folder": "unet", "size": 8636061600,
     "type": "Wan2.2 VACE-Fun-A14B 低噪声专家（Q3_K_M，GGUF）",
     "desc": "视频编辑/参考控制主干第二段，约 8.6GB；须与 HighNoise 成对使用。"},

    {"group": "14B 双专家保脸 · Wan2.2-I2V-A14B（10/15秒长动作）", "repo": "QuantStack/Wan2.2-I2V-A14B-GGUF",
     "path": "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf", "folder": "unet", "size": 7176106496,
     "url": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf",
     "type": "Wan2.2 I2V-A14B 高噪声专家（Q3_K_M，GGUF）",
     "desc": "「14B 双专家 · 首尾帧硬锚」「长视频14B · 下蹲拔剑」高噪主干，主管大幅度动作，约 6.68GB；须与 LowNoise 成对使用，配 UMT5 Q4 编码器 + Wan2.1 VAE。8G显存需 32G 内存。"},
    {"group": "14B 双专家保脸 · Wan2.2-I2V-A14B（10/15秒长动作）", "repo": "QuantStack/Wan2.2-I2V-A14B-GGUF",
     "path": "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf", "folder": "unet", "size": 7176106496,
     "url": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf",
     "type": "Wan2.2 I2V-A14B 低噪声专家（Q3_K_M，GGUF）",
     "desc": "14B 双专家低噪主干，专门精修五官纹理，约 6.68GB；与 HighNoise 成对使用。"},
    {"group": "14B 双专家保脸 · Wan2.2-I2V-A14B（10/15秒长动作）", "repo": "Comfy-Org/Wan-2.2",
     "path": "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "folder": "loras", "size": 1226977424,
     "url": "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
     "type": "Wan2.2 I2V LightX2V 4步加速 LoRA（高噪）",
     "desc": "叠在高噪专家上，4步蒸馏出片，约 1.14GB；须与 low_noise 版成对使用。"},
    {"group": "14B 双专家保脸 · Wan2.2-I2V-A14B（10/15秒长动作）", "repo": "Comfy-Org/Wan-2.2",
     "path": "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "folder": "loras", "size": 1226977424,
     "url": "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
     "type": "Wan2.2 I2V LightX2V 4步加速 LoRA（低噪）",
     "desc": "叠在低噪专家上，4步蒸馏出片，约 1.14GB；与 high_noise 版成对使用。"},
    {"group": "人脸修复 FaceDetailer（逐帧保脸）", "repo": "Bingsu/adetailer",
     "path": "face_yolov8m.pt", "folder": "ultralytics/bbox", "size": 52026019,
     "url": "https://huggingface.co/Bingsu/adetailer/resolve/main/face_yolov8m.pt",
     "type": "人脸检测框模型 face_yolov8m.pt",
     "desc": "「视频后处理 · 逐帧人脸修复 FaceDetailer」用的人脸检测器，约 50MB，放 ultralytics/bbox。"},
    {"group": "人脸修复 FaceDetailer（逐帧保脸）", "repo": "hanafuusen2001/MajicMix",
     "path": "majicmixRealistic_v2.safetensors", "folder": "checkpoints", "size": 2400040289,
     "url": "https://huggingface.co/hanafuusen2001/MajicMix/resolve/main/majicmixRealistic_v2.safetensors",
     "desc": "FaceDetailer 内置重绘用的 SD1.5 写实底模，下载后改名为「麦橘写实v2-威力加强典藏版-SD1.5.safetensors」，约 2.24GB。"},
]

# 实时查询 HuggingFace 接口失败时，仍用这些内置直链给出可下载地址（离线兜底）
DL_OFFLINE_FALLBACK_FILES = {
    "QuantStack/Wan2.2-TI2V-5B-GGUF": ["Wan2.2-TI2V-5B-Q3_K_M.gguf", "Wan2.2-TI2V-5B-Q4_K_M.gguf"],
    "city96/umt5-xxl-encoder-gguf": ["umt5-xxl-encoder-Q3_K_M.gguf", "umt5-xxl-encoder-Q4_K_M.gguf", "umt5-xxl-encoder-Q5_K_M.gguf"],
    "city96/Wan2.1-FLF2V-14B-720P-gguf": ["wan2.1-flf2v-14b-720p-Q3_K_S.gguf", "wan2.1-flf2v-14b-720p-Q3_K_M.gguf", "wan2.1-flf2v-14b-720p-Q4_K_M.gguf"],
    "Comfy-Org/z_image_turbo": ["split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors",
                                "split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors"],
    "QuantStack/Wan2.2-I2V-A14B-GGUF": ["HighNoise/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf", "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf"],
    "Comfy-Org/Wan-2.2": ["split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"],
}


def dl_spec_fallback_items(sp):
    """从 spec 生成不依赖 HuggingFace API 的内置下载地址"""
    repo = sp["repo"]
    out = []
    paths = []
    if sp.get("url") or sp.get("path"):
        paths = [sp.get("path")]
    else:
        paths = DL_OFFLINE_FALLBACK_FILES.get(repo, [])
    for p in paths:
        if not p: continue
        url = sp.get("url") or ("https://huggingface.co/" + repo + "/resolve/main/" + urllib.parse.quote(p))
        out.append({"path": p, "size": sp.get("size"), "url": url})
    return out


_DL_RECOMMEND_CACHE = {"ts": 0.0, "data": None, "ttl": 300}
_DL_WARM_LOCK = threading.Lock()


def _dl_rec_item(sp, repo, f, offline=False):
    fn = f["path"].split("/")[-1]
    return {
        "id": repo + "@" + f["path"], "group": sp["group"],
        "type": sp.get("type") or DL_TYPE_LABELS.get(sp["folder"], ""),
        "repo": repo, "path": f["path"], "filename": fn,
        "folder": sp["folder"], "folder_label": DL_FOLDER_LABELS.get(sp["folder"], sp["folder"]),
        "desc": sp.get("desc", ""),
        "size": f.get("size"), "size_text": dl_human(f.get("size")),
        "url": f.get("url") or ("https://huggingface.co/" + repo + "/resolve/main/" + urllib.parse.quote(f["path"])),
        "page": "https://huggingface.co/" + repo, "source": "huggingface",
        "offline": offline,
    }


def _dl_rec_pack(out, errors):
    return {"ok": True, "items": out,
            "groups": list(dict.fromkeys(i["group"] for i in out)),
            "errors": errors[:4], "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S")}


def dl_recommend_offline():
    """不联网，直接用内置直链生成完整推荐列表（保证下载页秒开且有地址）"""
    return _dl_rec_pack([_dl_rec_item(sp, sp["repo"], f, True)
                         for sp in DL_RECOMMEND_SPECS for f in dl_spec_fallback_items(sp)], [])


def _dl_recommend_online():
    by_repo, out, errors, seen = {}, [], [], set()
    for sp in DL_RECOMMEND_SPECS:
        repo = sp["repo"]
        if repo not in by_repo:
            files, err = dl_hf_repo_files(repo)
            by_repo[repo] = files or []
            if err:
                errors.append(repo + "：" + err)
        files = by_repo[repo]
        hits = []
        if sp.get("path"):
            hit = [f for f in files if f["path"] == sp["path"]]
            if hit:
                hits = [{"path": f["path"], "size": f.get("size"),
                         "url": "https://huggingface.co/" + repo + "/resolve/main/" + urllib.parse.quote(f["path"])} for f in hit]
        elif sp.get("match"):
            try:
                rx = re.compile(sp["match"], re.I)
            except re.error:
                rx = None
            hit = [f for f in files if rx and rx.search(f["path"])]
            hit.sort(key=lambda f: (f.get("size") or 0))
            hits = [{"path": f["path"], "size": f.get("size"),
                     "url": "https://huggingface.co/" + repo + "/resolve/main/" + urllib.parse.quote(f["path"])} for f in hit[:6]]
        if not hits:
            hits = dl_spec_fallback_items(sp)
        for f in hits:
            key = sp["group"] + "@" + f["path"]
            if key in seen: continue
            seen.add(key)
            out.append(_dl_rec_item(sp, repo, f, not files))
    return _dl_rec_pack(out, errors)


def dl_recommend(force=False):
    """先秒回内置直链，后台再慢慢补全体积；网络不通也永远有下载地址"""
    now = time.time()
    c = _DL_RECOMMEND_CACHE
    if not force and c["data"] is not None and now - c["ts"] < c["ttl"]:
        return c["data"]
    if not force and any((v.get("files") for v in _HF_REPO_CACHE.values())):
        try:
            res = _dl_recommend_online()
            c.update({"ts": time.time(), "data": res, "ttl": 300})
            return res
        except Exception:
            pass
    res = dl_recommend_offline()
    c.update({"ts": now, "data": res, "ttl": 20})
    if _DL_WARM_LOCK.acquire(False):
        def _warm():
            try:
                r = _dl_recommend_online()
                c.update({"ts": time.time(), "data": r, "ttl": 300})
            except Exception:
                pass
            finally:
                _DL_WARM_LOCK.release()
        threading.Thread(target=_warm, daemon=True).start()
    return res


# ---- 链接解析 ----
def dl_probe(url, timeout=15):
    """探测远端文件名与大小：优先 GET Range 0-0（对 Civitai/HF 都可用），回退 HEAD"""
    fn, sz = None, None
    headers = {"User-Agent": DL_UA}

    def absorb(h):
        nonlocal fn, sz
        cd = h.get("Content-Disposition") or ""
        m = re.search(r"filename\*?=(?:UTF-8''|)[\"']?([^\"';]+)", cd, re.I)
        if m:
            fn = urllib.parse.unquote(m.group(1).strip().strip('"'))
        cr = h.get("Content-Range") or ""
        m2 = re.search(r"/(\d+)\s*$", cr)
        if m2:
            try: sz = int(m2.group(1))
            except Exception: pass
        elif h.get("Content-Length"):
            try:
                n = int(h["Content-Length"])
                if sz is None or n > 1: sz = n
            except Exception: pass

    try:
        req = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-0"})
        with dl_open(req, timeout) as r:
            absorb(r.headers)
    except Exception:
        pass
    if fn is None or sz is None:
        try:
            req = urllib.request.Request(url, headers=headers, method="HEAD")
            with dl_open(req, timeout) as r:
                absorb(r.headers)
        except Exception:
            pass
    return fn, sz


def dl_filename_from_url(url):
    p = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(p.query)
    for k in ("filename", "file", "name"):
        if q.get(k):
            return os.path.basename(q[k][0])
    return urllib.parse.unquote(os.path.basename(p.path))


def dl_result(url, filename, folder, tlabel, why, size, source, name, desc="", page="", extra=None, candidates=None):
    filename = re.sub(r'[\\/:*?"<>|]+', "_", filename or "")
    mapped_from = ""
    _nm, _frm = resolve_model_name(filename, folder)
    if _frm:
        mapped_from, filename = _frm, _nm
    dest = os.path.join(dl_models_root(), folder, filename)
    out = {
        "ok": True, "url": url, "filename": filename, "folder": folder,
        "mapped_from": mapped_from,
        "folder_label": DL_FOLDER_LABELS.get(folder, folder),
        "type": tlabel, "dir_key": folder, "why": why,
        "size": size, "size_text": dl_human(size),
        "source": source, "name": name, "desc": desc, "page": page,
        "dest": dest, "dest_rel": folder + "/" + filename,
        "exists": os.path.isfile(dest),
        "models_root": dl_models_root(),
    }
    if extra:
        out.update(extra)
    if candidates:
        out["candidates"] = candidates
        out["needs_pick"] = True
    return out


def dl_candidate(filename, path, size, folder, tlabel, why, url, desc=""):
    mapped_from = ""
    _nm, _frm = resolve_model_name(filename, folder)
    if _frm:
        mapped_from, filename = _frm, _nm
    out = {"filename": filename, "path": path, "size": size, "size_text": dl_human(size),
           "folder": folder, "folder_label": DL_FOLDER_LABELS.get(folder, folder),
           "type": tlabel, "why": why, "url": url, "desc": desc}
    if mapped_from:
        out["mapped_from"] = mapped_from
    return out


def dl_parse_url(raw_url):
    raw = (raw_url or "").strip().strip('"').strip("'")
    if not raw:
        return {"error": "请粘贴模型下载链接（HuggingFace 文件/仓库、Civitai 模型页或直链）"}
    if not re.match(r"^https?://", raw, re.I):
        raw = "https://" + raw
    p = urllib.parse.urlparse(raw)
    host = (p.hostname or "").lower()
    if not host:
        return {"error": "链接格式不正确"}

    # ---------- HuggingFace / hf-mirror ----------
    if host in ("huggingface.co", "www.huggingface.co", "hf-mirror.com", "www.hf-mirror.com"):
        seg = [s for s in urllib.parse.unquote(p.path).split("/") if s]
        if len(seg) < 2:
            return {"error": "无法识别的 HuggingFace 链接（需要 owner/仓库 或 owner/仓库/resolve/... 文件链接）"}
        repo = seg[0] + "/" + seg[1]
        rest = seg[2:]
        rev, path = "main", ""
        if len(rest) >= 2 and rest[0] in ("resolve", "blob", "raw"):
            rev = rest[1]
            path = "/".join(rest[2:])
        elif len(rest) >= 2 and rest[0] == "tree":
            rev = rest[1]
            path = "/".join(rest[2:])
        files, err = dl_hf_repo_files(repo)
        if not files and not path:
            return {"error": "获取 HuggingFace 仓库文件失败：" + (err or "仓库可能不存在或需要登录")}
        # 文件链接
        if path and path.lower().endswith(MODEL_FILE_EXTS):
            filename = os.path.basename(path)
            folder, tlabel, why = dl_guess_type(filename, url=path, repo=repo)
            size = next((f.get("size") for f in (files or []) if f["path"] == path), None)
            dl = "https://huggingface.co/%s/resolve/%s/%s" % (repo, urllib.parse.quote(rev or "main"), urllib.parse.quote(path))
            if size is None:
                _, sz = dl_probe(dl)
                size = sz
            desc = "HuggingFace 文件 · %s · %s" % (repo, path)
            if repo in ("Comfy-Org/z_image_turbo",) and folder:
                desc += "（Comfy-Org 官方分件）"
            return dl_result(dl, filename, folder, tlabel, why, size, "huggingface", repo, desc,
                             page="https://huggingface.co/" + repo, extra={"repo": repo, "path": path})
        # 仓库 / 目录链接 → 列出候选文件
        prefix = (path + "/") if path else ""
        cands = []
        for f in (files or []):
            if prefix and not f["path"].startswith(prefix):
                continue
            fn = os.path.basename(f["path"])
            folder, tlabel, why = dl_guess_type(fn, url=f["path"], repo=repo)
            u = "https://huggingface.co/%s/resolve/%s/%s" % (repo, urllib.parse.quote(rev or "main"), urllib.parse.quote(f["path"]))
            cands.append(dl_candidate(fn, f["path"], f.get("size"), folder, tlabel, why, u))
        cands.sort(key=lambda c: c["path"])
        if not cands:
            return {"error": "该仓库/目录下没有可下载的模型文件（.safetensors / .gguf / .ckpt 等）"}
        return {"ok": True, "needs_pick": True, "source": "huggingface", "repo": repo, "name": repo,
                "page": "https://huggingface.co/" + repo,
                "desc": "这是 HuggingFace 仓库链接，请选择要下载的文件（共 %d 个模型文件）：" % len(cands),
                "candidates": cands[:80]}

    # ---------- Civitai ----------
    if host in ("civitai.com", "www.civitai.com"):
        m_dl = re.search(r"/api/download/models/(\d+)", p.path)
        vid = m_dl.group(1) if m_dl else None
        if not vid:
            q = urllib.parse.parse_qs(p.query)
            if q.get("modelVersionId"):
                vid = str(q["modelVersionId"][0]).split(":")[0]
        m_mid = re.search(r"/models/(\d+)", p.path)
        mid = m_mid.group(1) if m_mid else None
        try:
            if not vid and mid:
                md = dl_http_json("https://civitai.com/api/v1/models/" + mid, 20)
                vers = md.get("modelVersions") or []
                if not vers:
                    return {"error": "这个 Civitai 模型没有已发布的版本"}
                vid = str(vers[0].get("id"))
            if not vid:
                return {"error": "无法从 Civitai 链接识别模型版本（需要 /models/数字 或 /api/download/models/数字）"}
            vd = dl_http_json("https://civitai.com/api/v1/model-versions/" + str(vid), 20)
        except Exception as ex:
            # API 不可用：若本身是直接下载链接则尝试探测
            if m_dl:
                fn, sz = dl_probe(raw)
                fn = fn or dl_filename_from_url(raw)
                if fn and fn.lower().endswith(MODEL_FILE_EXTS):
                    folder, tlabel, why = dl_guess_type(fn, url=raw)
                    return dl_result(raw, fn, folder, tlabel, why, sz, "civitai", fn,
                                     "Civitai 直接下载链接（元数据接口暂不可用）", page="https://civitai.com/models/" + (mid or ""))
            return {"error": "解析 Civitai 链接失败：" + str(ex)[:150]}
        mdl = vd.get("model") or {}
        mtype = str(mdl.get("type") or "")
        mname = str(mdl.get("name") or "")
        vname = str(vd.get("name") or "")
        base = str(vd.get("baseModel") or "")
        trained = [str(x) for x in (vd.get("trainedWords") or []) if x][:10]
        files = [f for f in (vd.get("files") or []) if str(f.get("name") or "").lower().endswith(MODEL_FILE_EXTS)]
        if not files:
            fn, sz = dl_probe(raw if m_dl else ("https://civitai.com/api/download/models/" + str(vid)))
            if not fn:
                return {"error": "Civitai 版本里没有找到可下载的模型文件（可能需要在 Civitai 登录 / 接受条款）"}
            files = [{"name": fn, "sizeKB": (sz or 0) / 1024.0, "primary": True, "type": mtype,
                      "downloadUrl": raw if m_dl else ("https://civitai.com/api/download/models/" + str(vid))}]
        out = []
        for f in files[:8]:
            fn = os.path.basename(str(f.get("name") or ""))
            ftype = str(f.get("type") or "")
            use_type = mtype if (f.get("primary") or len(files) == 1 or ftype.lower() in ("model", "pruned model", "")) else ftype
            folder, tlabel, why = dl_guess_type(fn, meta_type=use_type)
            sz = int((f.get("sizeKB") or 0) * 1024) or None
            u = f.get("downloadUrl") or ("https://civitai.com/api/download/models/" + str(vid))
            desc_parts = ["Civitai · " + (mname or "未命名模型") + ((" · " + vname) if vname else "")]
            if base:
                desc_parts.append("底模 " + base)
            if trained:
                desc_parts.append("触发词: " + ", ".join(trained))
            out.append(dl_candidate(fn, "", sz, folder, tlabel, why, u, " · ".join(desc_parts)))
        prim = next((c for c in out if files[out.index(c)].get("primary")), out[0])
        # 主文件结果 + 其他文件作为候选（如有）
        res = dl_result(prim["url"], prim["filename"], prim["folder"], prim["type"], prim["why"], prim["size"],
                        "civitai", (mname + (" · " + vname if vname else "")).strip() or prim["filename"],
                        prim["desc"], page="https://civitai.com/models/" + str(mdl.get("id") or mid or ""),
                        extra={"model_type": mtype, "base_model": base, "trigger_words": trained})
        if len(out) > 1:
            res["candidates"] = out
        return res

    # ---------- 直链 ----------
    fn, sz = dl_probe(raw)
    filename = fn or dl_filename_from_url(raw)
    if not filename:
        return {"error": "无法识别文件名，请使用 HuggingFace / Civitai 页面链接或带文件名的直链"}
    if not filename.lower().endswith(MODEL_FILE_EXTS):
        return {"error": "链接指向的不是模型文件（识别到「%s」）。支持 .safetensors / .gguf / .ckpt / .pt / .pth / .sft" % filename[:60]}
    folder, tlabel, why = dl_guess_type(filename, url=raw)
    return dl_result(raw, filename, folder, tlabel, why, sz, "direct", filename,
                     "直链下载（按文件名推断类型）", page=raw)


# ---- 下载任务管理 ----
DL_LOCK = threading.RLock()
DL_TASKS = []
DL_UPLOADS = []
DL_QUEUE = []
DL_PAUSE = set()
DL_CANCEL = set()
DL_DELETE_AFTER = set()
DL_RESUME_ON_BOOT = []
DL_WORKER_STARTED = False
_DL_INSTALLED_CACHE = {"ts": 0.0, "root": "", "data": []}


def dl_find_task(tid):
    return next((t for t in DL_TASKS if t.get("id") == tid), None)


def dl_task_public(t):
    d = {k: v for k, v in t.items() if not k.startswith("_")}
    d["size_text"] = dl_human(d.get("size") or 0)
    d["downloaded_text"] = dl_human(d.get("downloaded") or 0)
    if d.get("size"):
        d["pct"] = max(0, min(100, round((d.get("downloaded") or 0) * 100.0 / d["size"], 1)))
    else:
        d["pct"] = 0
    return d


def dl_load_state():
    try:
        d = json.load(open(DL_STATE_FILE, encoding="utf-8"))
    except Exception:
        return
    for t in (d.get("tasks") if isinstance(d, dict) else []) or []:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        if t.get("kind") == "remote_image":
            continue   # 旧架构遗留的「远程图片」下载任务（图片/视频现已由浏览器直接下载），不再加载
        if t.get("status") in ("downloading", "queued", "paused"):
            if t.get("status") in ("downloading", "queued"):
                DL_RESUME_ON_BOOT.append(t["id"])
            t["status"] = "paused"
            t["speed"] = 0
        DL_TASKS.append(t)


def dl_save_state():
    with DL_LOCK:
        data = {"tasks": [dl_task_public(t) for t in DL_TASKS[:50]],
                "uploads": [dict(u) for u in DL_UPLOADS[:20]]}
    try:
        tmp = DL_STATE_FILE + ".tmp"
        json.dump(data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        os.replace(tmp, DL_STATE_FILE)
    except Exception:
        pass


def dl_resume_boot():
    """服务重启后：把重启前正在下载/排队的任务自动恢复（从 .part 断点续传）"""
    ids = list(DL_RESUME_ON_BOOT)
    DL_RESUME_ON_BOOT.clear()
    for tid in ids:
        with DL_LOCK:
            t = dl_find_task(tid)
            if not t or t.get("status") != "paused": continue
            DL_PAUSE.discard(tid); DL_CANCEL.discard(tid)
            t["status"] = "queued"; t["error"] = ""
            if tid not in DL_QUEUE: DL_QUEUE.append(tid)
    if ids:
        dl_save_state(); dl_ensure_worker()


def dl_ensure_worker():
    global DL_WORKER_STARTED
    with DL_LOCK:
        if DL_WORKER_STARTED:
            return
        DL_WORKER_STARTED = True
    threading.Thread(target=dl_worker_loop, daemon=True).start()


def dl_worker_loop():
    while True:
        tid = None
        with DL_LOCK:
            if DL_QUEUE:
                tid = DL_QUEUE.pop(0)
        if not tid:
            time.sleep(0.8)
            continue
        try:
            dl_run_task(tid)
        except Exception as ex:
            with DL_LOCK:
                t = dl_find_task(tid)
                if t and t.get("status") not in ("done", "canceled"):
                    t["status"] = "error"; t["error"] = str(ex)[:300]; t["speed"] = 0
            dl_save_state()


def dl_set_task(tid, **kw):
    with DL_LOCK:
        t = dl_find_task(tid)
        if not t:
            return None
        t.update(kw)
        t["updated_at"] = time.time()
        return t


def dl_cleanup_part(t):
    part = str(t.get("dest") or "") + ".part"
    try:
        if os.path.isfile(part):
            os.remove(part)
    except Exception:
        pass
    t["downloaded"] = 0


def dl_run_task(tid):
    with DL_LOCK:
        _t0 = dl_find_task(tid)
    if _t0 and _t0.get("proto") == "sftp":
        return dl_run_task_sftp(tid)
    if _t0 and _t0.get("proto") == "ssh":
        return dl_run_task_ssh(tid)
    with DL_LOCK:
        t = dl_find_task(tid)
        if not t:
            return
        if t["id"] in DL_CANCEL or t["id"] in DL_PAUSE:
            return
        if t.get("status") == "done":
            return
        dest = t["dest"]
        url = dl_rewrite_url(t["url"])
        part = dest + ".part"
        overwrite = bool(t.get("overwrite"))
        t["status"] = "downloading"; t["error"] = ""; t["speed"] = 0
        t["updated_at"] = time.time()
        _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0

    if os.path.isfile(dest) and not overwrite:
        dl_set_task(tid, status="error", error="目标位置已有同名文件（如需覆盖请重新开始并选择覆盖）")
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)

    have = os.path.getsize(part) if os.path.isfile(part) else 0
    headers = {"User-Agent": DL_UA, "Accept": "*/*"}
    if have > 0:
        headers["Range"] = "bytes=%d-" % have
    f = None
    try:
        req = urllib.request.Request(url, headers=headers)
        try:
            resp, used_url = dl_open_for_download(req, url, 40)
            if used_url != url:
                with DL_LOCK:
                    t["url"] = used_url
                url = used_url
        except urllib.error.HTTPError as ex:
            if have > 0 and ex.code in (416,):
                # 已经下完的 .part
                os.replace(part, dest)
                dl_set_task(tid, status="done", downloaded=os.path.getsize(dest), size=os.path.getsize(dest),
                            speed=0, finished_at=time.time())
                _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
                dl_save_state()
                return
            raise
        with resp:
            status = getattr(resp, "status", 200) or 200
            mode = "ab" if (have > 0 and status == 206) else "wb"
            if mode == "wb":
                have = 0
            cl_header = resp.headers.get("Content-Length")
            try:
                cl = int(cl_header) if cl_header is not None else 0
            except Exception:
                cl = 0
            total = 0
            if status == 206:
                cr = resp.headers.get("Content-Range") or ""
                m2 = re.search(r"/(\d+)\s*$", cr)
                if m2:
                    try: total = int(m2.group(1))
                    except Exception: total = 0
                if not total and cl:
                    total = have + cl
            elif cl:
                total = cl
            if not total:
                total = int(t.get("size") or 0)
            with DL_LOCK:
                t["size"] = total; t["downloaded"] = have
            dl_save_state()
            f = open(part, mode)
            last_t = time.time(); last_b = have; done = have
            while True:
                if tid in DL_CANCEL:
                    f.close(); f = None
                    with DL_LOCK:
                        dl_cleanup_part(t)
                        if tid in DL_DELETE_AFTER:
                            DL_DELETE_AFTER.discard(tid); DL_CANCEL.discard(tid)
                            if t in DL_TASKS: DL_TASKS.remove(t)
                        else:
                            t["status"] = "canceled"; t["speed"] = 0; t["error"] = ""; t["updated_at"] = time.time()
                    dl_save_state()
                    return
                if tid in DL_PAUSE:
                    f.close(); f = None
                    t["status"] = "paused"; t["speed"] = 0; t["updated_at"] = time.time()
                    dl_save_state()
                    return
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                now = time.time()
                if now - last_t >= 0.6:
                    inst = (done - last_b) / max(0.001, now - last_t)
                    with DL_LOCK:
                        t["downloaded"] = done
                        t["speed"] = int(inst if not t.get("speed") else (t["speed"] * 0.35 + inst * 0.65))
                        t["updated_at"] = now
                    last_t, last_b = now, done
            f.flush(); os.fsync(f.fileno()); f.close(); f = None
        if os.path.isfile(dest) and not overwrite:
            try: os.remove(part)
            except Exception: pass
            dl_set_task(tid, status="error", error="下载完成但目标位置已有同名文件，未覆盖")
            return
        os.replace(part, dest)
        actual = os.path.getsize(dest)
        dl_set_task(tid, status="done", downloaded=actual, size=actual or t.get("size") or 0,
                    speed=0, finished_at=time.time(), error="")
        _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
        dl_save_state()
    except Exception as ex:
        if f:
            try: f.close()
            except Exception: pass
        t = dl_find_task(tid)
        if tid in DL_PAUSE:
            if t: t["status"] = "paused"; t["speed"] = 0; t["updated_at"] = time.time()
        elif tid in DL_CANCEL:
            with DL_LOCK:
                if t: dl_cleanup_part(t)
                if tid in DL_DELETE_AFTER:
                    DL_DELETE_AFTER.discard(tid); DL_CANCEL.discard(tid)
                    if t and t in DL_TASKS: DL_TASKS.remove(t)
                elif t:
                    t["status"] = "canceled"; t["speed"] = 0; t["updated_at"] = time.time()
        else:
            msg = str(ex)
            if isinstance(ex, urllib.error.HTTPError):
                msg = "HTTP %s：%s" % (ex.code, "链接失效或需要登录/授权，请换一个下载源" if ex.code in (401, 403, 404) else str(ex.reason))
            elif "timed out" in msg.lower():
                msg = "连接超时，可点「继续」重试（已下载部分会保留）"
            if t:
                t["status"] = "error"; t["error"] = msg[:300]; t["speed"] = 0; t["updated_at"] = time.time()
        dl_save_state()


def dl_run_task_sftp(tid):
    """经 SSH/SFTP 从远端 ComfyUI 机器下载模型文件到本地（支持暂停/继续/取消/删除）"""
    with DL_LOCK:
        t = dl_find_task(tid)
        if not t:
            return
        if t["id"] in DL_CANCEL or t["id"] in DL_PAUSE:
            return
        if t.get("status") == "done":
            return
        dest = t["dest"]; remote_path = t.get("remote_path") or ""
        part = dest + ".part"
        overwrite = bool(t.get("overwrite"))
        t["status"] = "downloading"; t["error"] = ""; t["speed"] = 0; t["updated_at"] = time.time()
        _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
    if os.path.isfile(dest) and not overwrite:
        dl_set_task(tid, status="error", error="目标位置已有同名文件（如需覆盖请重新开始并选择覆盖）")
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    client = None; sftp = None; rf = None; f = None
    try:
        client = dl_ssh_connect(dl_ssh_config(), timeout=20)
        sftp = client.open_sftp()
        try:
            stt = sftp.stat(remote_path)
            total = int(getattr(stt, "st_size", 0) or 0)
        except Exception as ex:
            dl_set_task(tid, status="error", error="远端文件不存在或无权限：" + remote_path + "（" + str(ex)[:100] + "）")
            return
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        if total and have > total:
            os.remove(part); have = 0
        rf = sftp.open(remote_path, "rb")
        if have > 0:
            rf.seek(have)
        with DL_LOCK:
            t["size"] = total; t["downloaded"] = have
        dl_save_state()
        f = open(part, "ab" if have > 0 else "wb")
        last_t = time.time(); last_b = have; done = have
        while True:
            if tid in DL_CANCEL:
                f.close(); f = None; rf.close(); rf = None
                with DL_LOCK:
                    dl_cleanup_part(t)
                    if tid in DL_DELETE_AFTER:
                        DL_DELETE_AFTER.discard(tid); DL_CANCEL.discard(tid)
                        if t in DL_TASKS: DL_TASKS.remove(t)
                    else:
                        t["status"] = "canceled"; t["speed"] = 0; t["error"] = ""; t["updated_at"] = time.time()
                dl_save_state(); return
            if tid in DL_PAUSE:
                f.close(); f = None; rf.close(); rf = None
                t["status"] = "paused"; t["speed"] = 0; t["updated_at"] = time.time()
                dl_save_state(); return
            chunk = rf.read(512 * 1024)
            if not chunk:
                break
            f.write(chunk); done += len(chunk)
            now = time.time()
            if now - last_t >= 0.6:
                inst = (done - last_b) / max(0.001, now - last_t)
                with DL_LOCK:
                    t["downloaded"] = done
                    t["speed"] = int(inst if not t.get("speed") else (t["speed"] * 0.35 + inst * 0.65))
                    t["updated_at"] = now
                last_t, last_b = now, done
        f.flush()
        try: os.fsync(f.fileno())
        except Exception: pass
        f.close(); f = None
        if rf: rf.close(); rf = None
        if os.path.isfile(dest) and not overwrite:
            try: os.remove(part)
            except Exception: pass
            dl_set_task(tid, status="error", error="下载完成但目标位置已有同名文件，未覆盖"); return
        os.replace(part, dest)
        actual = os.path.getsize(dest)
        dl_set_task(tid, status="done", downloaded=actual, size=actual or total,
                    speed=0, finished_at=time.time(), error="")
        _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
        dl_save_state()
    except Exception as ex:
        if f:
            try: f.close()
            except Exception: pass
        if rf:
            try: rf.close()
            except Exception: pass
        msg = str(ex)
        if "timed out" in msg.lower():
            msg = "SSH 连接超时，已下载部分会保留，可点「继续」重试"
        elif "Authentication" in msg or "auth" in msg.lower():
            msg = "SSH 登录失败：请检查用户名/密码或私钥（" + msg[:100] + "）"
        t = dl_find_task(tid)
        if tid in DL_PAUSE:
            if t: t["status"] = "paused"; t["speed"] = 0; t["updated_at"] = time.time()
        elif tid in DL_CANCEL:
            with DL_LOCK:
                if t: dl_cleanup_part(t)
                if tid in DL_DELETE_AFTER:
                    DL_DELETE_AFTER.discard(tid); DL_CANCEL.discard(tid)
                    if t and t in DL_TASKS: DL_TASKS.remove(t)
                elif t:
                    t["status"] = "canceled"; t["speed"] = 0; t["updated_at"] = time.time()
        elif t:
            t["status"] = "error"; t["error"] = msg[:300]; t["speed"] = 0; t["updated_at"] = time.time()
        dl_save_state()
    finally:
        try:
            if sftp: sftp.close()
        except Exception: pass
        try:
            if client: client.close()
        except Exception: pass



def dl_start_task(body):
    url = str(body.get("url") or "").strip()
    if not url:
        return {"error": "缺少下载地址"}
    filename = os.path.basename(str(body.get("filename") or "").strip().replace("\\", "/"))
    folder = str(body.get("folder") or "").strip()
    size = body.get("size") or 0
    try: size = int(size)
    except Exception: size = 0
    tlabel = str(body.get("type") or "").strip()
    why = str(body.get("why") or "").strip()
    source = str(body.get("source") or "").strip()
    if not filename or folder not in DL_FOLDER_KEYS:
        pr = dl_parse_url(url)
        if pr.get("error"):
            return pr
        if pr.get("needs_pick") and not filename:
            return {"error": "该链接对应多个文件，请先在上方解析结果里选择具体文件"}
        filename = filename or pr["filename"]
        folder = folder if folder in DL_FOLDER_KEYS else pr["folder"]
        size = size or pr.get("size") or 0
        tlabel = tlabel or pr.get("type") or ""
        why = why or pr.get("why") or ""
        source = source or pr.get("source") or ""
    filename = re.sub(r'[\\/:*?"<>|]+', "_", filename).strip()
    if not filename or not filename.lower().endswith(MODEL_FILE_EXTS):
        return {"error": "保存文件名需要以模型扩展名结尾：" + " / ".join(MODEL_FILE_EXTS)}
    if folder not in DL_FOLDER_KEYS:
        return {"error": "目标目录不在允许列表中：" + folder}
    # 模型名映射：英文来源名自动转成界面使用的中文文件名
    mapped_from = ""
    _nm, _frm = resolve_model_name(filename, folder)
    if _frm:
        mapped_from, filename = _frm, _nm
    if not tlabel:
        folder2, tlabel, why2 = dl_guess_type(filename, url=url)
        why = why or why2
    overwrite = bool(body.get("overwrite"))
    root = dl_models_root()
    dest = os.path.join(root, folder, filename)
    if os.path.isfile(dest) and not overwrite:
        return {"error": "目标位置已有同名文件：" + folder + "/" + filename + "（如需替换请勾选覆盖）", "exists": True, "dest": dest}
    with DL_LOCK:
        for t in DL_TASKS:
            if t.get("dest") == dest and t.get("status") in ("queued", "downloading"):
                return {"ok": True, "task": dl_task_public(t), "reused": True}
        task = {"id": "dl_" + uuid.uuid4().hex[:10], "url": url, "filename": filename, "folder": folder,
                "rel": folder + "/" + filename, "dest": dest, "size": size,
                "downloaded": 0, "status": "queued", "speed": 0, "error": "",
                "source": source, "type": tlabel, "why": why, "overwrite": overwrite,
                "created_at": time.time(), "updated_at": time.time(), "finished_at": 0}
        DL_TASKS.insert(0, task)
        del DL_TASKS[60:]
        if task["id"] not in DL_QUEUE:
            DL_QUEUE.append(task["id"])
        DL_PAUSE.discard(task["id"]); DL_CANCEL.discard(task["id"])
        out = dl_task_public(task)
    try:
        dl_remember_link(folder, filename, url, "download")
    except Exception:
        pass
    dl_save_state()
    dl_ensure_worker()
    res = {"ok": True, "task": out}
    if mapped_from:
        res["mapped_from"] = mapped_from
    return res


def dl_control_task(body):
    tid = str(body.get("id") or "")
    act = str(body.get("action") or "")
    wake = False
    with DL_LOCK:
        t = dl_find_task(tid)
        if not t:
            return {"error": "任务不存在"}
        st = t.get("status")
        if act == "pause":
            if st in ("queued", "downloading"):
                DL_PAUSE.add(tid)
                if tid in DL_QUEUE:
                    DL_QUEUE.remove(tid)
                    t["status"] = "paused"; t["speed"] = 0
            # downloading 的由工作线程停下后置 paused
        elif act in ("resume", "retry"):
            if st in ("paused", "error", "canceled"):
                if st == "canceled":
                    dl_cleanup_part(t)
                if os.path.isfile(t["dest"]) and not t.get("overwrite"):
                    return {"error": "目标文件已存在，不能继续覆盖（可移除任务后重新下载并勾选覆盖）"}
                DL_PAUSE.discard(tid); DL_CANCEL.discard(tid)
                t["status"] = "queued"; t["error"] = ""; t["speed"] = 0
                if tid not in DL_QUEUE:
                    DL_QUEUE.append(tid)
                wake = True
        elif act == "cancel":
            DL_PAUSE.discard(tid)
            if st in ("queued", "paused", "error"):
                if tid in DL_QUEUE:
                    DL_QUEUE.remove(tid)
                dl_cleanup_part(t)
                t["status"] = "canceled"; t["speed"] = 0; t["error"] = ""
            elif st == "downloading":
                DL_CANCEL.add(tid)
        elif act == "remove":
            if st == "downloading":
                return {"error": "正在下载中，请先暂停或取消再移除"}
            if tid in DL_QUEUE:
                DL_QUEUE.remove(tid)
            if st != "done":
                dl_cleanup_part(t)
            DL_TASKS.remove(t)
            DL_PAUSE.discard(tid); DL_CANCEL.discard(tid)
        elif act == "delete":
            # 删除任务：下载中的会先停止；临时 .part 清掉；已完成的同时删除本地模型文件
            if st == "downloading":
                DL_DELETE_AFTER.add(tid); DL_CANCEL.add(tid); DL_PAUSE.discard(tid)
                out = None
                return {"ok": True, "task": None, "pending": True}
            if tid in DL_QUEUE:
                DL_QUEUE.remove(tid)
            if t.get("remote"):
                # 远程下载任务：已完成时同时删除远端主机上的模型文件
                deleted_file = None
                rdest = str(t.get("dest") or "").strip()
                if st == "done" and rdest:
                    err = dl_remote_remove_file(rdest)
                    if err:
                        return {"error": "删除远端文件失败：" + err}
                    deleted_file = rdest
                    try: sync_from_comfy()
                    except Exception: pass
                else:
                    rpart = rdest + ".part" if rdest else ""
                    if rpart:
                        try: dl_remote_remove_file(rpart)
                        except Exception: pass
                DL_TASKS.remove(t)
                DL_PAUSE.discard(tid); DL_CANCEL.discard(tid); DL_DELETE_AFTER.discard(tid)
                DL_UPLOADS[:] = [u for u in DL_UPLOADS if u.get("task_id") != tid]
                dl_save_state()
                return {"ok": True, "deleted_file": deleted_file}
            dl_cleanup_part(t)
            root = os.path.abspath(dl_models_root())
            dlroot = os.path.abspath(dl_downloads_root())
            path = str(t.get("dest") or "")
            ap = os.path.abspath(path) if path else ""
            in_models = ap and ap.lower().startswith(root.lower() + os.sep)
            in_dl = ap and ap.lower().startswith(dlroot.lower() + os.sep)
            deleted_file = None
            if (in_models or in_dl) and os.path.isfile(ap):
                try:
                    os.remove(ap); deleted_file = ap; _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
                except Exception as ex:
                    return {"error": "删除本地文件失败（可能被 ComfyUI 占用）：" + str(ex)[:140]}
            DL_TASKS.remove(t)
            DL_PAUSE.discard(tid); DL_CANCEL.discard(tid); DL_DELETE_AFTER.discard(tid)
            DL_UPLOADS[:] = [u for u in DL_UPLOADS if u.get("task_id") != tid]
            dl_save_state()
            return {"ok": True, "deleted_file": deleted_file}
        else:
            return {"error": "未知操作"}
        t2 = dl_find_task(tid)
        out = dl_task_public(t2) if t2 else None
    dl_save_state()
    if wake:
        dl_ensure_worker()
    return {"ok": True, "task": out}


# ---- 远程下载（SSH 在远端主机上用 curl/wget 直接写入远端 models 目录） ----
def dl_remote_cfg():
    """远程下载用 SSH 配置：host 为空时自动采用当前 ComfyUI 主机名"""
    cfg = dict(dl_ssh_config())
    if not str(cfg.get("host") or "").strip():
        try:
            u = urllib.parse.urlparse(COMFY)
            if u.hostname: cfg["host"] = u.hostname
        except Exception:
            pass
    return cfg


def dl_ssh_ready_for_download():
    try:
        import paramiko  # noqa: F401
    except Exception:
        return {}, "未安装 paramiko，无法远程下载（pip install paramiko）"
    cfg = dl_remote_cfg()
    if not str(cfg.get("host") or "").strip() or not str(cfg.get("user") or "").strip() or not (cfg.get("password") or cfg.get("key_path")):
        return cfg, "当前连接的是远程 ComfyUI，下载会直接下到远端主机：请先在「SSH 远端配置」填写主机（已按当前 ComfyUI 地址预填）、用户名，以及密码或私钥路径"
    if not str(cfg.get("remote_dir") or "").strip():
        return cfg, "请先在「SSH 远端配置」填写「远端 models 目录」（例如 /root/ComfyUI/models），远程下载会直接保存到该目录"
    return cfg, ""


def dl_remote_remove_file(rpath):
    """通过 SSH 删除远端文件；返回错误文本或空字符串"""
    try:
        cfg, err = dl_ssh_ready_for_download()
        if err:
            return err
        client = dl_ssh_connect(cfg, timeout=15)
        try:
            sftp = client.open_sftp()
            try:
                sftp.remove(rpath)
            except IOError:
                pass
            sftp.close()
            return ""
        finally:
            try: client.close()
            except Exception: pass
    except Exception as ex:
        return str(ex)[:200]


def _ssh_pid_alive(client, pid):
    try:
        if not pid: return False
        _, so, _ = client.exec_command("kill -0 %d 2>/dev/null && echo 1 || echo 0" % int(pid), timeout=8)
        return so.read().decode("utf-8", "replace").strip().endswith("1")
    except Exception:
        return False


def dl_run_task_ssh(tid):
    """SSH 远程下载：在远端主机用 curl / wget / python3 断点续传下载到远端 models 目录"""
    import shlex
    with DL_LOCK:
        t = dl_find_task(tid)
        if not t: return
        if tid in DL_CANCEL or tid in DL_PAUSE: return
        if t.get("status") == "done": return
        t["status"] = "downloading"; t["error"] = ""; t["speed"] = 0; t["updated_at"] = time.time()
    cfg, err = dl_ssh_ready_for_download()
    if err:
        dl_set_task(tid, status="error", error=err, speed=0); dl_save_state(); return
    remote_dir = str(cfg.get("remote_dir") or "").strip().rstrip("/")
    folder, filename = t["folder"], t["filename"]
    rfolder = posixpath.join(remote_dir, folder)
    dest = posixpath.join(rfolder, filename)
    part = dest + ".part"
    rcfile = part + ".rc"
    url = dl_rewrite_url(t["url"])
    client = None
    try:
        client = dl_ssh_connect(cfg, timeout=20)
        sftp = client.open_sftp()
        dl_sftp_makedirs(sftp, rfolder)

        def _run(cmd, timeout=15):
            _, so, se = client.exec_command(cmd, timeout=timeout)
            return so.read().decode("utf-8", "replace"), se.read().decode("utf-8", "replace")

        exists = False
        try:
            sftp.stat(dest); exists = True
        except Exception:
            pass
        if exists and not t.get("overwrite"):
            try: sftp.close()
            except Exception: pass
            dl_set_task(tid, status="error", error="远端目标位置已有同名文件：" + folder + "/" + filename + "（如需覆盖请勾选覆盖后重新开始）", speed=0)
            dl_save_state(); return
        if tid in DL_PAUSE:   # 排队时被暂停
            with DL_LOCK:
                t["status"] = "paused"; t["speed"] = 0
            dl_save_state(); return
        have = 0
        try: have = sftp.stat(part).st_size
        except Exception: pass
        try: sftp.remove(rcfile)
        except Exception: pass
        out, _ = _run("command -v curl || command -v wget || echo NONE")
        tool = out.strip().splitlines()[0] if out.strip() else "NONE"
        if tool.endswith("/curl") or tool == "curl":
            dl_cmd = "curl -fL --retry 5 --retry-delay 2 -C - -o %s %s" % (shlex.quote(part), shlex.quote(url))
        elif tool.endswith("/wget") or tool == "wget":
            dl_cmd = "wget -c -O %s %s" % (shlex.quote(part), shlex.quote(url))
        else:
            out2, _ = _run("command -v python3 || echo NONE")
            p3 = out2.strip().splitlines()[0] if out2.strip() else "NONE"
            if p3 == "NONE" or p3.endswith("/NONE"):
                try: sftp.close()
                except Exception: pass
                dl_set_task(tid, status="error", error="远端主机没有 curl / wget / python3，无法远程下载", speed=0)
                dl_save_state(); return
            py = ("import urllib.request,sys,os;u=sys.argv[1];p=sys.argv[2];"
                  "h={'Range':'bytes=%d-'%os.path.getsize(p)} if os.path.exists(p) else {};"
                  "r=urllib.request.urlopen(urllib.request.Request(u,headers=h),timeout=90);"
                  "o=open(p,'ab' if os.path.exists(p) else 'wb');"
                  "\nwhile True://n b=r.read(1<<16)\n if not b: break\n o.write(b)\no.close()")
            dl_cmd = "python3 -c %s %s %s" % (shlex.quote(py), shlex.quote(url), shlex.quote(part))
        inner = "%s; echo $? > %s" % (dl_cmd, shlex.quote(rcfile))
        launch = "nohup sh -c %s >/dev/null 2>&1 & echo $!" % shlex.quote(inner)
        pout, _ = _run(launch, timeout=15)
        try: pid = int(pout.strip().splitlines()[-1].strip())
        except Exception: pid = 0
        with DL_LOCK:
            t["dest"] = dest; t["_pid"] = pid; t["downloaded"] = have
        last_t = time.time(); last_b = have; last_alive = 0.0
        while True:
            time.sleep(1.0)
            if tid in DL_CANCEL:
                if pid: _run("kill -9 %d 2>/dev/null || true" % pid, 8)
                for f0 in (part, rcfile):
                    try: sftp.remove(f0)
                    except Exception: pass
                with DL_LOCK:
                    if tid in DL_DELETE_AFTER:
                        DL_DELETE_AFTER.discard(tid); DL_CANCEL.discard(tid)
                        if t in DL_TASKS: DL_TASKS.remove(t)
                    else:
                        t["status"] = "canceled"; t["speed"] = 0; t["downloaded"] = 0; t["error"] = ""; t["updated_at"] = time.time()
                dl_save_state(); return
            if tid in DL_PAUSE:
                if pid: _run("kill -TERM %d 2>/dev/null || true" % pid, 8)
                with DL_LOCK:
                    t["status"] = "paused"; t["speed"] = 0; t["updated_at"] = time.time()
                dl_save_state(); return
            try: cur = sftp.stat(part).st_size
            except Exception: cur = 0
            now = time.time(); dt = now - last_t
            with DL_LOCK:
                t["downloaded"] = cur
                if dt >= 0.9:
                    inst = max(0.0, (cur - last_b) / max(0.001, dt))
                    t["speed"] = int(t["speed"] * 0.5 + inst * 0.5) if t["speed"] else int(inst)
                    last_t, last_b = now, cur
            rc = None
            try:
                with sftp.open(rcfile, "r") as f: rc = f.read().decode("utf-8", "replace").strip()
            except Exception:
                rc = None
            if rc is not None:
                try: sftp.remove(rcfile)
                except Exception: pass
                if rc != "0":
                    with DL_LOCK:
                        t["status"] = "error"; t["speed"] = 0; t["error"] = "远端下载失败（退出码 %s）" % (rc or "?")
                    dl_save_state(); return
                try: sftp.remove(dest)
                except Exception: pass
                sftp.rename(part, dest)
                try: total = sftp.stat(dest).st_size
                except Exception: total = cur
                try: sftp.close()
                except Exception: pass
                with DL_LOCK:
                    t["status"] = "done"; t["downloaded"] = total; t["size"] = total or t.get("size")
                    t["speed"] = 0; t["finished_at"] = time.time(); t["updated_at"] = time.time(); t["error"] = ""
                dl_save_state()
                try: sync_from_comfy()
                except Exception: pass
                return
            if now - last_alive >= 3.0:
                last_alive = now
                if pid and not _ssh_pid_alive(client, pid):
                    time.sleep(0.3)
                    try:
                        with sftp.open(rcfile, "r") as f: rc2 = f.read().decode("utf-8", "replace").strip()
                    except Exception:
                        rc2 = None
                    if rc2 == "0":
                        continue
                    with DL_LOCK:
                        if t.get("status") == "downloading":
                            t["status"] = "error"; t["speed"] = 0
                            t["error"] = "远端下载进程异常退出" + (("（退出码 %s）" % rc2) if rc2 else "")
                    dl_save_state(); return
    except Exception as ex:
        with DL_LOCK:
            t = dl_find_task(tid)
            if t and t.get("status") not in ("done", "canceled", "paused"):
                t["status"] = "error"; t["error"] = str(ex)[:300]; t["speed"] = 0
        dl_save_state()
    finally:
        try:
            if client: client.close()
        except Exception:
            pass


# ---- SSH 上传（paramiko） ----
def dl_has_paramiko():
    try:
        import paramiko  # noqa: F401
        return True
    except Exception:
        return False


def dl_ssh_connect(cfg=None, timeout=15):
    cfg = cfg if isinstance(cfg, dict) else dl_ssh_config()
    try:
        import paramiko
    except Exception:
        raise RuntimeError("未安装 paramiko，无法 SSH 上传（请执行 pip install paramiko）")
    host = str(cfg.get("host") or "").strip()
    user = str(cfg.get("user") or "").strip()
    if not host or not user:
        raise RuntimeError("请先填写 SSH 主机与用户名")
    key_path = str(cfg.get("key_path") or "").strip()
    password = cfg.get("password") or None
    pkey = None
    if key_path:
        if not os.path.isfile(key_path):
            raise RuntimeError("私钥文件不存在：" + key_path)
        last_err = None
        for cls_name in ("RSAKey", "Ed25519Key", "ECDSAKey", "DSSKey"):
            cls = getattr(paramiko, cls_name, None)
            if not cls:
                continue
            try:
                pkey = cls.from_private_key_file(key_path, password=cfg.get("passphrase") or None)
                break
            except Exception as ex:
                last_err = ex
        if pkey is None:
            raise RuntimeError("读取私钥失败：" + str(last_err)[:120])
    if not pkey and not password:
        # 尝试 ssh-agent / 默认 ~/.ssh 密钥
        pass
    port = int(cfg.get("port") or 22)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, port=port, username=user, password=password, pkey=pkey,
                   timeout=timeout, banner_timeout=timeout, auth_timeout=timeout,
                   allow_agent=(not pkey and not password), look_for_keys=(not pkey and not password))
    return client


def dl_sftp_makedirs(sftp, path):
    path = str(path or "").replace("\\", "/")
    if not path:
        return
    absolute = path.startswith("/")
    cur = "/" if absolute else ""
    for comp in [c for c in path.split("/") if c]:
        cur = posixpath.join(cur, comp) if cur else comp
        try:
            sftp.stat(cur)
        except IOError:
            try:
                sftp.mkdir(cur)
            except IOError:
                try:
                    sftp.stat(cur)
                except IOError:
                    raise


def dl_ssh_test():
    try:
        client = dl_ssh_connect()
        try:
            stdin, stdout, stderr = client.exec_command("echo comfy-panel-ok && pwd", timeout=10)
            out = stdout.read().decode("utf-8", "replace").strip()
            err = stderr.read().decode("utf-8", "replace").strip()
            if "comfy-panel-ok" not in out:
                return {"ok": False, "error": "登录成功但执行测试命令异常：" + (err or out)[:160]}
            home = out.splitlines()[-1].strip() if len(out.splitlines()) > 1 else out
            return {"ok": True, "message": "SSH 连接成功 · 远端用户目录 " + home}
        finally:
            client.close()
    except Exception as ex:
        return {"ok": False, "error": "SSH 连接失败：" + str(ex)[:220]}


def dl_start_upload(local_path, folder, filename, task_id=""):
    if not os.path.isfile(local_path):
        return {"error": "本地文件不存在：" + local_path}
    if not dl_has_paramiko():
        return {"error": "未安装 paramiko，无法上传（pip install paramiko）"}
    if not dl_ssh_ready():
        return {"error": "请先在「SSH 远端配置」里填写主机、用户名，以及密码或私钥路径"}
    if not str(dl_ssh_config().get("remote_dir") or "").strip():
        return {"error": "请先填写「远端 models 目录」，例如 /root/ComfyUI/models"}
    with DL_LOCK:
        for u in DL_UPLOADS:
            if u.get("local_path") == local_path and u.get("status") == "uploading":
                return {"error": "这个文件正在上传中，请等待完成"}
        rec = {"id": "up_" + uuid.uuid4().hex[:8], "task_id": task_id, "folder": folder, "filename": filename,
               "local_path": local_path, "status": "uploading", "transferred": 0,
               "total": os.path.getsize(local_path), "speed": 0, "error": "",
               "started_at": time.time(), "finished_at": 0, "remote_path": ""}
        DL_UPLOADS.insert(0, rec)
        del DL_UPLOADS[30:]
        out = dict(rec)
    threading.Thread(target=dl_upload_worker, args=(rec["id"],), daemon=True).start()
    return {"ok": True, "upload": out}


def dl_upload_worker(uid):
    with DL_LOCK:
        rec = next((u for u in DL_UPLOADS if u["id"] == uid), None)
    if not rec:
        return
    cfg = dl_ssh_config()
    client = None
    try:
        remote_dir = str(cfg.get("remote_dir") or "").strip()
        rfolder = posixpath.join(remote_dir.rstrip("/") or "/", rec["folder"])
        remote_path = posixpath.join(rfolder, rec["filename"])
        client = dl_ssh_connect(cfg, timeout=20)
        sftp = client.open_sftp()
        dl_sftp_makedirs(sftp, rfolder)
        tmp = remote_path + ".part"
        total = rec["total"] or os.path.getsize(rec["local_path"])
        state = {"last_t": time.time(), "last_b": 0}

        def cb(done, tot):
            now = time.time()
            dt = now - state["last_t"]
            with DL_LOCK:
                rec["transferred"] = done
                rec["total"] = tot or total
                if dt >= 0.7:
                    inst = (done - state["last_b"]) / max(0.001, dt)
                    rec["speed"] = int(inst if not rec.get("speed") else rec["speed"] * 0.35 + inst * 0.65)
                    state["last_t"], state["last_b"] = now, done

        sftp.put(rec["local_path"], tmp, callback=cb, confirm=True)
        try:
            sftp.remove(remote_path)
        except Exception:
            pass
        sftp.rename(tmp, remote_path)
        sftp.close()
        with DL_LOCK:
            rec["status"] = "done"; rec["transferred"] = rec["total"]; rec["speed"] = 0
            rec["remote_path"] = remote_path; rec["finished_at"] = time.time()
            rec["_done_ts"] = time.time()
    except Exception as ex:
        with DL_LOCK:
            rec["status"] = "error"; rec["error"] = str(ex)[:300]; rec["speed"] = 0
    finally:
        try:
            if client:
                client.close()
        except Exception:
            pass
        dl_save_state()


# ---- 已装模型的「当时下载链接」记录（分享给别人用） ----
MODEL_LINKS_FILE = os.path.join(HERE, "model_links.json")
# 历史已装模型的原始下载来源（按本机 2026-12-22 之前安装时用过的链接整理，均验证可访问）
DL_KNOWN_LINKS = {
    "checkpoints/SD1.5通用底模-fp16.safetensors": "https://huggingface.co/Comfy-Org/stable-diffusion-v1-5-archive/resolve/main/v1-5-pruned-emaonly-fp16.safetensors",
    "checkpoints/v1-5-pruned-emaonly-fp16.safetensors": "https://huggingface.co/Comfy-Org/stable-diffusion-v1-5-archive/resolve/main/v1-5-pruned-emaonly-fp16.safetensors",
    "checkpoints/国风3_v34-国风水墨-SD1.5.safetensors": "https://modelscope.cn/models/mixLine/Guofeng3/resolve/master/3Guofeng3_v34.safetensors",
    "checkpoints/动漫通用底模-IllustriousXL_v2-SDXL.safetensors": "https://hf-mirror.com/OnomaAIResearch/Illustrious-XL-v2.0/resolve/main/Illustrious-XL-v2.0.safetensors",
    "checkpoints/麦橘写实v2-威力加强典藏版-SD1.5.safetensors": "https://www.liblib.art/modelinfo/bced6d7ec1460ac7b923fc5bc95c4540",
    "diffusion_models/文生图底模-ZImageTurbo-int8-古风写实.safetensors": "https://modelscope.cn/models/Comfy-Org/z_image_turbo/resolve/master/split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors",
    "diffusion_models/首尾帧模型-Wan2.1-14B-Q3.gguf": "https://modelscope.cn/models/city96/Wan2.1-FLF2V-14B-720P-gguf/resolve/master/wan2.1-flf2v-14b-720p-Q3_K_S.gguf",
    "unet/图生视频主模型-Wan2.2-5B-Q4.gguf": "https://modelscope.cn/models/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/master/Wan2.2-TI2V-5B-Q4_K_M.gguf",
    "text_encoders/文本编码器-Qwen3-4B-ZImage专用.safetensors": "https://modelscope.cn/models/Comfy-Org/z_image_turbo/resolve/master/split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors",
    "text_encoders/文本编码器-UMT5-XXL-Q4.gguf": "https://modelscope.cn/models/city96/umt5-xxl-encoder-gguf/resolve/master/umt5-xxl-encoder-Q4_K_M.gguf",
    "vae/VAE-ZImage-FLUX兼容.safetensors": "https://hf-mirror.com/Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors",
    "vae/VAE-Wan2.1视频.safetensors": "https://modelscope.cn/models/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/master/split_files/vae/wan_2.1_vae.safetensors",
    "vae/VAE-Wan2.2视频.safetensors": "https://modelscope.cn/models/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/master/split_files/vae/wan2.2_vae.safetensors",
    "loras/Wan2.2官方动漫LoRA_v01-视频动漫化.safetensors": "https://hf-mirror.com/UnifiedHorusRA/wan2.2_5B_lora_lab/resolve/main/wan_2.2_B_anime_v01_000153000.safetensors",
    "clip_vision/clip_vision_h.safetensors": "https://modelscope.cn/models/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/master/split_files/clip_vision/clip_vision_h.safetensors",
    "clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors": "https://modelscope.cn/models/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/master/split_files/clip_vision/clip_vision_h.safetensors",
    "ipadapter/ip-adapter_sd15.safetensors": "https://modelscope.cn/models/AI-ModelScope/IP-Adapter/resolve/master/models/ip-adapter_sd15.safetensors",
    "ipadapter/ip-adapter-plus_sd15.safetensors": "https://modelscope.cn/models/AI-ModelScope/IP-Adapter/resolve/master/models/ip-adapter-plus_sd15.safetensors",
    "ipadapter/ip-adapter-plus-face_sd15.safetensors": "https://modelscope.cn/models/AI-ModelScope/IP-Adapter/resolve/master/models/ip-adapter-plus-face_sd15.safetensors",
    "ultralytics/bbox/face_yolov8m.pt": "https://hf-mirror.com/Bingsu/adetailer/resolve/main/face_yolov8m.pt",
    "ultralytics/bbox/hand_yolov8s.pt": "https://hf-mirror.com/Bingsu/adetailer/resolve/main/hand_yolov8s.pt",
    "ultralytics/bbox/yolov8m.pt": "https://hf-mirror.com/Ultralytics/YOLOv8/resolve/main/yolov8m.pt",
    "upscale_models/4x-UltraSharp.pth": "https://huggingface.co/Kim2091/UltraSharp/resolve/main/4x-UltraSharp.pth",
    "upscale_models/RealESRGAN_x2plus.pth": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
    "loras/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors": "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/FastWan/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors",
    "loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors": "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
    "loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank32_bf16.safetensors": "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank32_bf16.safetensors",
    "frame_interpolation/rife_v4.26.safetensors": "https://huggingface.co/Comfy-Org/frame_interpolation/resolve/main/frame_interpolation/rife_v4.26.safetensors",
    # 控图扩展：ControlNet v1.1 SD1.5 fp16（ComfyUI 官方整理版，约 722MB/个）
    "controlnet/control_v11p_sd15_openpose_fp16.safetensors": "https://huggingface.co/comfyanonymous/ControlNet-v1-1_fp16_safetensors/resolve/main/control_v11p_sd15_openpose_fp16.safetensors",
    "controlnet/control_v11f1p_sd15_depth_fp16.safetensors": "https://huggingface.co/comfyanonymous/ControlNet-v1-1_fp16_safetensors/resolve/main/control_v11f1p_sd15_depth_fp16.safetensors",
    "controlnet/control_v11p_sd15_canny_fp16.safetensors": "https://huggingface.co/comfyanonymous/ControlNet-v1-1_fp16_safetensors/resolve/main/control_v11p_sd15_canny_fp16.safetensors",
    "controlnet/control_v11p_sd15_lineart_fp16.safetensors": "https://huggingface.co/comfyanonymous/ControlNet-v1-1_fp16_safetensors/resolve/main/control_v11p_sd15_lineart_fp16.safetensors",
    # 控图扩展：原版 .pth（lllyasviel/ControlNet-v1-1，1.45GB/个，旧工作流按 .pth 名字找时用）
    "controlnet/control_v11p_sd15_openpose.pth": "https://huggingface.co/lllyasviel/ControlNet-v1-1/resolve/main/control_v11p_sd15_openpose.pth",
    "controlnet/control_v11f1p_sd15_depth.pth": "https://huggingface.co/lllyasviel/ControlNet-v1-1/resolve/main/control_v11f1p_sd15_depth.pth",
    # 文生视频专用（可选）：Wan2.2-T2V-A14B 双专家 GGUF（HighNoise + LowNoise 成对）
    "unet/Wan2.2-T2V-A14B-HighNoise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-T2V-A14B-GGUF/resolve/main/HighNoise/Wan2.2-T2V-A14B-HighNoise-Q3_K_M.gguf",
    "unet/Wan2.2-T2V-A14B-LowNoise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-T2V-A14B-GGUF/resolve/main/LowNoise/Wan2.2-T2V-A14B-LowNoise-Q3_K_M.gguf",
    # 视频生成视频：Wan2.2-VACE-Fun-A14B 双专家 GGUF（HighNoise + LowNoise 成对）
    "unet/Wan2.2-VACE-Fun-A14B-high-noise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-VACE-Fun-A14B-GGUF/resolve/main/HighNoise/Wan2.2-VACE-Fun-A14B-high-noise-Q3_K_M.gguf",
    "unet/Wan2.2-VACE-Fun-A14B-low-noise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-VACE-Fun-A14B-GGUF/resolve/main/LowNoise/Wan2.2-VACE-Fun-A14B-low-noise-Q3_K_M.gguf",

    # 14B 双专家 I2V 保脸 / 长动作 + 修正旧链接
    "checkpoints/动漫通用底模-IllustriousXL_v2-SDXL.safetensors": "https://hf-mirror.com/OnomaAIResearch/Illustrious-XL-v2.0/resolve/main/Illustrious-XL-v2.0.safetensors",
    "checkpoints/麦橘写实v2-威力加强典藏版-SD1.5.safetensors": "https://huggingface.co/hanafuusen2001/MajicMix/resolve/main/majicmixRealistic_v2.safetensors",
    "diffusion_models/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf",
    "diffusion_models/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf",
    "unet/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf",
    "unet/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf",
    "unet/首尾帧模型-Wan2.1-14B-Q3.gguf": "https://modelscope.cn/models/city96/Wan2.1-FLF2V-14B-720P-gguf/resolve/master/wan2.1-flf2v-14b-720p-Q3_K_S.gguf",
    "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors": "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
    "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors": "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
    "ultralytics/bbox/face_yolov8m.pt": "https://huggingface.co/Bingsu/adetailer/resolve/main/face_yolov8m.pt",
    "ultralytics/face_yolov8m.pt": "https://huggingface.co/Bingsu/adetailer/resolve/main/face_yolov8m.pt",
}


# ---- 模型名映射：下载来源通常是英文原文件名，界面 / 工作流用的是中文文件名 ----
MODEL_NAME_MAP_FILE = os.path.join(HERE, "model_name_map.json")
DEFAULT_MODEL_NAME_MAP = {
    "checkpoints/Illustrious-XL-v2.0.safetensors": "动漫通用底模-IllustriousXL_v2-SDXL.safetensors",
    "checkpoints/3Guofeng3_v34.safetensors": "国风3_v34-国风水墨-SD1.5.safetensors",
    "checkpoints/v1-5-pruned-emaonly-fp16.safetensors": "SD1.5通用底模-fp16.safetensors",
    "checkpoints/v1-5-pruned-emaonly.safetensors": "SD1.5通用底模-fp16.safetensors",
    "checkpoints/majicMIX realistic 麦橘写实_v2威力加强典藏版.safetensors": "麦橘写实v2-威力加强典藏版-SD1.5.safetensors",
    "diffusion_models/z_image_turbo_int8_convrot.safetensors": "文生图底模-ZImageTurbo-int8-古风写实.safetensors",
    "diffusion_models/wan2.1-flf2v-14b-720p-Q3_K_S.gguf": "首尾帧模型-Wan2.1-14B-Q3.gguf",
    "unet/Wan2.2-TI2V-5B-Q4_K_M.gguf": "图生视频主模型-Wan2.2-5B-Q4.gguf",
    "text_encoders/umt5-xxl-encoder-Q4_K_M.gguf": "文本编码器-UMT5-XXL-Q4.gguf",
    "text_encoders/qwen_3_4b_fp8_mixed.safetensors": "文本编码器-Qwen3-4B-ZImage专用.safetensors",
    "vae/wan2.2_vae.safetensors": "VAE-Wan2.2视频.safetensors",
    "vae/wan_2.1_vae.safetensors": "VAE-Wan2.1视频.safetensors",
    "vae/ae.safetensors": "VAE-ZImage-FLUX兼容.safetensors",
    "loras/wan_2.2_B_anime_v01.safetensors": "Wan2.2官方动漫LoRA_v01-视频动漫化.safetensors",
    "loras/wan_2.2_B_anime_v01_000153000.safetensors": "Wan2.2官方动漫LoRA_v01-视频动漫化.safetensors",
}


def load_name_map_overrides():
    try:
        d = json.load(open(MODEL_NAME_MAP_FILE, encoding="utf-8"))
        raw = d.get("items") if isinstance(d, dict) else None
        return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except Exception:
        return {}


def load_name_map():
    """生效中的映射（默认 + 用户覆盖；用户值为空字符串表示停用该条默认映射）"""
    mp = dict(DEFAULT_MODEL_NAME_MAP)
    for k, v in load_name_map_overrides().items():
        if v: mp[k] = v
        else: mp.pop(k, None)
    return mp


def save_name_map_overrides(ov):
    tmp = MODEL_NAME_MAP_FILE + ".tmp"
    json.dump({"items": ov}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, MODEL_NAME_MAP_FILE)


def resolve_model_name(filename, folder):
    """若 folder/filename 命中映射，返回 (目标文件名, 原文件名)；否则 (filename, '')"""
    if not filename or folder not in DL_FOLDER_KEYS:
        return filename, ""
    mp = load_name_map()
    key = folder + "/" + filename
    if key in mp:
        return mp[key], filename
    low = key.lower()
    for k, v in mp.items():
        if k.lower() == low:
            return v, filename
    return filename, ""


def name_map_payload():
    return {"ok": True, "items": load_name_map(), "defaults": DEFAULT_MODEL_NAME_MAP,
            "overrides": load_name_map_overrides(), "folders": list(DL_FOLDER_KEYS)}


def dl_name_map_action(body):
    act = str(body.get("action") or "list")
    if act == "list":
        return name_map_payload()
    ov = load_name_map_overrides()
    if act == "reset":
        save_name_map_overrides({})
        return name_map_payload()
    folder = str(body.get("folder") or "").strip()
    if act == "set":
        src = str(body.get("source") or "").strip().replace("\\", "/")
        if "/" in src:
            f0, src = src.split("/", 1)
            if not folder: folder = f0
        target = _sanitize_model_basename(body.get("target") or "", src)
        if folder not in DL_FOLDER_KEYS:
            return {"error": "请选择模型目录"}
        if not src or not target:
            return {"error": "请填写来源文件名和目标文件名"}
        if not target.lower().endswith(MODEL_FILE_EXTS):
            return {"error": "目标文件名需要带模型扩展名（如 .safetensors / .gguf）"}
        ov[folder + "/" + src] = target
        save_name_map_overrides(ov)
        return name_map_payload()
    if act == "delete":
        key = str(body.get("key") or "").strip()
        if not key:
            return {"error": "缺少要删除的映射"}
        if key in DEFAULT_MODEL_NAME_MAP:
            ov[key] = ""   # 停用默认映射
        else:
            ov.pop(key, None)
        save_name_map_overrides(ov)
        return name_map_payload()
    return {"error": "未知操作：" + act}


def dl_find_model_link(body):
    """为缺失模型查找可用的下载链接（先按中文名查记录，再按映射反查英文原名）"""
    raw_folder = str(body.get("folder") or "").strip()
    name = str(body.get("name") or "").strip().replace("\\", "/")
    cands = dl_norm_folder(raw_folder)
    if not cands or not name:
        return {"error": "参数不完整"}
    links = load_model_links()
    # 优先选已装或已有直链的目录（clip_gguf→text_encoders，unet_gguf→unet/diffusion_models）
    folder = cands[0]
    for c in cands:
        if os.path.isfile(os.path.join(dl_models_root(), c, name)):
            folder = c
            break
    else:
        for c in cands:
            if links.get(c + "/" + name, {}).get("url"):
                folder = c
                break
    cand_keys = [folder + "/" + name]
    for k, v in load_name_map().items():
        if v == name and k.startswith(folder + "/"):
            cand_keys.append(k)
    # 改名前后都查：当前名 / 最早原名互为候选
    for rk, rent in load_model_renames().items():
        if "/" not in rk: continue
        rf, rcur = rk.split("/", 1); rorig = str((rent or {}).get("original") or "")
        if rf != folder or not rorig: continue
        if rcur == name: cand_keys.append(folder + "/" + rorig)
        elif rorig == name: cand_keys.append(folder + "/" + rcur)
    url = ""
    key_hit = ""
    for k in cand_keys:
        if links.get(k, {}).get("url"):
            url = links[k]["url"]; key_hit = k; break
    if not url:
        # 下载任务历史里可能有同模型的 URL
        try:
            for t in (DL_TASKS or []):
                if t.get("folder") == folder and (t.get("filename") == name or t.get("rel") == folder + "/" + name) and t.get("url"):
                    url = t["url"]; break
        except Exception:
            pass
    def _norm(s):
        return re.sub(r"[^a-z0-9]", "", str(s).lower())
    target = _norm(name.split("/")[-1])
    # 仍没命中时：按目录+文件名归一化模糊匹配历史下载记录与内置直链
    if not url and target:
        for k, v in links.items():
            if not k.startswith(folder + "/"): continue
            if _norm(k.split("/")[-1]) == target and v.get("url"):
                url = v["url"]; key_hit = k; break
    if not url and target:
        for k, v in DL_KNOWN_LINKS.items():
            if k.startswith(folder + "/") and _norm(k.split("/")[-1]) == target:
                url = v; key_hit = k; break
    if not url and target:
        for sp in DL_RECOMMEND_SPECS:
            if sp["folder"] != folder: continue
            for f in dl_spec_fallback_items(sp):
                if _norm(f["path"].split("/")[-1]) == target:
                    url = f["url"]; key_hit = folder + "/" + f["path"].split("/")[-1]; break
            if url: break
    # 同目录推荐直链，供前端在精确匹配失败时一键选用
    suggestions = []
    for sp in DL_RECOMMEND_SPECS:
        if sp["folder"] != folder: continue
        for f in dl_spec_fallback_items(sp):
            fn = f["path"].split("/")[-1]
            suggestions.append({"filename": fn, "url": f["url"], "type": sp.get("type", ""), "desc": sp.get("desc", "")})
    return {"ok": True, "folder": folder, "mapped_folder": folder, "raw_folder": raw_folder,
            "name": name, "url": url, "matched_key": key_hit,
            "mapped_source": cand_keys[1:] if len(cand_keys) > 1 else [],
            "suggestions": suggestions[:8],
            "installed": os.path.isfile(os.path.join(dl_models_root(), folder, name))}


def load_model_links():
    links = {}
    try:
        d = json.load(open(MODEL_LINKS_FILE, encoding="utf-8"))
        raw = d.get("links") if isinstance(d, dict) else {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, str): links[k] = {"url": v, "source": "manual"}
                elif isinstance(v, dict) and v.get("url"): links[k] = dict(v)
    except Exception:
        pass
    for k, v in DL_KNOWN_LINKS.items():
        links.setdefault(k, {"url": v, "source": "recorded"})
    return links


def save_model_links(links):
    tmp = MODEL_LINKS_FILE + ".tmp"
    json.dump({"links": links}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, MODEL_LINKS_FILE)


def dl_remember_link(folder, rel, url, source="download"):
    """下载时记住 模型相对路径 -> 原始下载链接（供「已有模型」复制分享）"""
    if not url or not folder or not rel: return
    key = folder + "/" + str(rel).replace("\\", "/")
    links = load_model_links()
    cur = links.get(key)
    if cur and cur.get("source") == "manual": return
    links[key] = {"url": url, "source": source, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        save_model_links(links)
        _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
    except Exception:
        pass


def dl_set_link(body):
    folder = str(body.get("folder") or "").strip()
    filename = str(body.get("filename") or "").replace("\\", "/").strip()
    url = str(body.get("url") or "").strip()
    cands = dl_norm_folder(folder)
    if cands:
        folder = cands[0]
    if folder not in DL_FOLDER_KEYS:
        return {"error": "目录不在允许列表内"}
    if not filename or filename.startswith("/") or ".." in filename.split("/"):
        return {"error": "文件名不合法"}
    if not re.match(r"^https?://", url, re.I):
        return {"error": "链接需要以 http:// 或 https:// 开头"}
    links = load_model_links()
    links[folder + "/" + filename] = {"url": url, "source": "manual", "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_model_links(links)
    _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
    return {"ok": True, "url": url}


# ---- 已有模型扫描 & 状态汇总 ----
def dl_scan_installed(force=False):
    root = dl_models_root()
    now = time.time()
    c = _DL_INSTALLED_CACHE
    if not force and c["root"] == root and c["data"] and now - c["ts"] < 5:
        return c["data"]
    out = []
    links = load_model_links()
    renames = load_model_renames()
    if os.path.isdir(root):
        for folder in DL_FOLDER_KEYS:
            d = os.path.join(root, folder)
            if not os.path.isdir(d):
                continue
            items = []
            for r, _, fs in os.walk(d):
                for f in fs:
                    if f.lower().endswith(MODEL_FILE_EXTS) and not f.lower().endswith(".part"):
                        full = os.path.join(r, f)
                        try: sz = os.path.getsize(full)
                        except OSError: sz = 0
                        rel = os.path.relpath(full, d).replace("\\", "/")
                        lk = links.get(folder + "/" + rel)
                        rn = renames.get(folder + "/" + rel) or {}
                        items.append({"name": rel, "folder": folder, "size": sz, "size_text": dl_human(sz),
                                      "url": (lk or {}).get("url", ""),
                                      "renamed_from": str(rn.get("original") or "")})
            items.sort(key=lambda x: x["name"])
            if items:
                out.append({"folder": folder, "label": DL_FOLDER_LABELS.get(folder, folder),
                            "count": len(items), "items": items})
    c.update(ts=now, root=root, data=out)
    return out


def dl_delete_model(folder, filename):
    """删除已装模型文件（仅允许 models 根目录下的固定子目录内）"""
    if folder not in DL_FOLDER_KEYS:
        return {"error": "目录不在允许列表内"}
    root = os.path.abspath(dl_models_root())
    rel = str(filename or "").replace("\\", "/").strip()
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return {"error": "文件名不合法"}
    path = os.path.abspath(os.path.join(root, folder, *rel.split("/")))
    if not path.lower().startswith(root.lower() + os.sep):
        return {"error": "路径超出 models 目录，已拒绝"}
    if not os.path.isfile(path):
        return {"error": "文件不存在：" + folder + "/" + rel}
    size = os.path.getsize(path)
    try:
        os.remove(path)
    except Exception as ex:
        return {"error": "删除失败（文件可能正被 ComfyUI 占用）：" + str(ex)[:150]}
    try:
        if os.path.isfile(path + ".part"): os.remove(path + ".part")
    except Exception:
        pass
    _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
    return {"ok": True, "folder": folder, "filename": rel, "freed": size, "freed_text": dl_human(size)}


def _sanitize_model_basename(name, old_filename):
    """清洗模型文件名（只保留一段文件名，去掉非法字符；没写扩展名时沿用原扩展名）"""
    nm = str(name or "").strip().replace("\\", "/").split("/")[-1].strip()
    nm = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", nm).strip().strip(".")
    if not nm:
        return ""
    old_ext = os.path.splitext(old_filename)[1]
    if old_ext and not os.path.splitext(nm)[1]:
        nm += old_ext
    return nm[:180]


def _rename_model_refs(folder, old_rel, new_rel, old_path=None, new_path=None):
    """把模型改名同步到模型组快照、模型链接记录、下载任务与本地工作流 JSON 的引用。返回改动过的文件数。"""
    old_base = old_rel.split("/")[-1]
    new_base = new_rel.split("/")[-1]
    old_key = folder + "/" + old_rel
    new_key = folder + "/" + new_rel
    changed = 0

    def walk(o):
        if isinstance(o, str):
            if o == old_key:
                return new_key
            if o == old_rel or o == old_base:
                return new_base if o == old_base and old_rel == old_base else new_rel
            return o
        if isinstance(o, list):
            return [walk(x) for x in o]
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        return o

    def replace_in_file(fp, normalize=None):
        nonlocal changed
        try:
            if not os.path.isfile(fp): return
            raw = open(fp, encoding="utf-8").read()
            data = json.loads(raw)
            if normalize: data = normalize(data)
            if old_base not in raw and old_rel not in raw and old_key not in raw:
                return
            new_data = walk(data)
            if new_data == data: return
            tmp = fp + ".tmp"
            json.dump(new_data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            os.replace(tmp, fp)
            changed += 1
        except Exception:
            pass

    # 1) 模型组（自定义组 / 内置组保存的配置快照）
    def _fix_group(g):
        if not isinstance(g, dict): return g
        ms = g.get("models")
        if isinstance(ms, list):
            for m in ms:
                if isinstance(m, list) and len(m) >= 2 and m[0] == folder and m[1] in (old_rel, old_base):
                    m[1] = new_base if m[1] == old_base and old_rel == old_base else new_rel
        return g
    replace_in_file(CUSTOM_GROUPS_FILE, lambda d: (d.get("items") is not None and d.update(items=[_fix_group(x) for x in d.get("items", [])])) or d)
    replace_in_file(GROUP_CONFIG_FILE)

    # 2) 模型链接记录：key 跟着改名
    try:
        if os.path.isfile(MODEL_LINKS_FILE):
            d = json.load(open(MODEL_LINKS_FILE, encoding="utf-8"))
            links = d.get("links") if isinstance(d, dict) else None
            if isinstance(links, dict) and old_key in links:
                links[new_key] = links.pop(old_key)
                tmp = MODEL_LINKS_FILE + ".tmp"
                json.dump({"links": links}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                os.replace(tmp, MODEL_LINKS_FILE)
                changed += 1
    except Exception:
        pass

    # 3) 下载任务记录：filename / rel / dest 同步
    try:
        if os.path.isfile(DL_STATE_FILE):
            d = json.load(open(DL_STATE_FILE, encoding="utf-8"))
            hit = False
            for t in (d.get("tasks") or []):
                if not isinstance(t, dict): continue
                if t.get("folder") != folder: continue
                dest = str(t.get("dest") or "")
                match = (t.get("filename") == old_rel or t.get("rel") == old_key or
                         (old_path and dest and os.path.abspath(dest) == os.path.abspath(old_path)))
                if not match: continue
                t["filename"] = new_rel
                t["rel"] = new_key
                if new_path: t["dest"] = new_path
                hit = True
            if hit:
                tmp = DL_STATE_FILE + ".tmp"
                json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                os.replace(tmp, DL_STATE_FILE)
                changed += 1
    except Exception:
        pass

    # 4) 本地工作流：ComfyUI workflows 目录 + 面板模板缓存 / 内置模板
    for wfdir in (WF_DIR, TPL_CACHE_DIR, BUNDLED_WF_DIR):
        try:
            if not os.path.isdir(wfdir): continue
            for fn in os.listdir(wfdir):
                if fn.lower().endswith(".json"):
                    replace_in_file(os.path.join(wfdir, fn))
        except Exception:
            pass
    return changed


def dl_rename_model(body):
    """重命名已装模型文件（连同同名预览图），并同步本地工作流/模型组里的引用"""
    folder = str(body.get("folder") or "").strip()
    filename = str(body.get("filename") or "").replace("\\", "/").strip()
    if folder not in DL_FOLDER_KEYS:
        return {"error": "目录不在允许列表内"}
    if not filename or filename.startswith("/") or ".." in filename.split("/"):
        return {"error": "文件名不合法"}
    base_old = filename.split("/")[-1]
    sub = "/".join(filename.split("/")[:-1])
    new_base = _sanitize_model_basename(body.get("new_name") or "", base_old)
    if not new_base:
        return {"error": "新文件名不合法（不能为空，也不能包含 \\ / : * ? \" < > |）"}
    if new_base == base_old:
        return {"error": "新文件名和原来一样"}
    root = os.path.abspath(dl_models_root())
    old_path = os.path.abspath(os.path.join(root, folder, *filename.split("/")))
    if not old_path.lower().startswith(root.lower() + os.sep):
        return {"error": "路径超出 models 目录，已拒绝"}
    if not os.path.isfile(old_path):
        return {"error": "文件不存在：" + folder + "/" + filename}
    new_rel = (sub + "/" + new_base) if sub else new_base
    new_path = os.path.abspath(os.path.join(root, folder, *new_rel.split("/")))
    if os.path.exists(new_path):
        return {"error": "目标文件名已存在：" + folder + "/" + new_rel}
    try:
        os.rename(old_path, new_path)
    except Exception as ex:
        return {"error": "重命名失败（文件可能正被 ComfyUI 占用）：" + str(ex)[:150]}
    # 同名预览图一起改名
    renamed_previews = []
    try:
        d = os.path.dirname(old_path)
        old_stem = os.path.splitext(base_old)[0]
        new_stem = os.path.splitext(new_base)[0]
        for fn in os.listdir(d):
            stem, ext = os.path.splitext(fn)
            if stem == old_stem and ext.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                src = os.path.join(d, fn)
                dst = os.path.join(d, new_stem + ext)
                if os.path.isfile(src) and not os.path.exists(dst):
                    os.rename(src, dst); renamed_previews.append(new_stem + ext)
    except Exception:
        pass
    updated = _rename_model_refs(folder, filename, new_rel, old_path, new_path)
    # 记录改名历史（保留最早的名字，供「重置名字」与改名前/改名后兼容）
    original = ""
    try:
        renames = load_model_renames()
        prev = renames.pop(folder + "/" + filename, None)
        original = str((prev or {}).get("original") or filename)
        if new_rel == original:
            original = ""   # 已改回原名：清除记录
        else:
            renames[folder + "/" + new_rel] = {"original": original, "renamed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        save_model_renames(renames)
        _COMBOS_CACHE["ts"] = 0.0
    except Exception:
        pass
    _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
    return {"ok": True, "folder": folder, "old_name": filename, "new_name": new_rel,
            "original_name": original, "renamed_previews": renamed_previews, "updated_refs": updated}


def dl_reset_model_name(body):
    """重置名字：把模型改回改名前的原始文件名（工作流/模型组/链接引用同步改回）"""
    folder = str(body.get("folder") or "").strip()
    filename = str(body.get("filename") or "").replace("\\", "/").strip()
    if folder not in DL_FOLDER_KEYS:
        return {"error": "目录不在允许列表内"}
    if not filename or filename.startswith("/") or ".." in filename.split("/"):
        return {"error": "文件名不合法"}
    renames = load_model_renames()
    ent = renames.get(folder + "/" + filename)
    orig = str((ent or {}).get("original") or "")
    if not orig:
        return {"error": "这个模型没有改名记录，当前已经是原始文件名"}
    r = dl_rename_model({"folder": folder, "filename": filename, "new_name": orig})
    if r.get("error"):
        return r
    r["reset"] = True
    return r


def dl_open_explorer(target_path):
    """在资源管理器中打开目录，或定位到具体文件"""
    import subprocess
    if os.name == "nt":
        if os.path.isfile(target_path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(target_path)])
        else:
            os.startfile(target_path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", target_path] if os.path.isfile(target_path) else ["open", target_path])
    else:
        # Linux：xdg-open 打开文件所在目录（无桌面环境的服务器上会报错，由调用方提示）
        d = os.path.dirname(os.path.abspath(target_path))
        subprocess.Popen(["xdg-open", d])


def dl_open_dir(body):
    """打开本地下载目录：指定任务→定位文件（否则打对应类型目录）；指定 folder/filename→定位；都不给→打开 models 根目录"""
    root = os.path.abspath(dl_models_root())
    folder = str(body.get("folder") or "").strip()
    filename = str(body.get("filename") or "").strip()
    tid = str(body.get("task_id") or "").strip()
    target, note = None, ""
    if tid:
        with DL_LOCK:
            t = dl_find_task(tid)
            t_dest = str(t.get("dest") or "") if t else ""
            t_folder = str(t.get("folder") or "") if t else ""
        if t_dest and os.path.isfile(t_dest):
            target = t_dest
            note = "已在资源管理器中定位文件：" + os.path.basename(t_dest)
        elif t_folder and t_folder not in DL_FOLDER_KEYS and t_dest:
            # 远程下载类任务（远程图片等）：打开保存它的目录
            d = os.path.dirname(t_dest)
            target = d if os.path.isdir(d) else dl_downloads_root()
            note = "文件尚未完成或已删除，已打开目录：" + target
        else:
            d = os.path.abspath(os.path.join(root, t_folder)) if t_folder else root
            target = d if os.path.isdir(d) else root
            rel = os.path.relpath(target, root).replace("\\", "/")
            note = ("文件尚未完成或已删除，已打开目录：" + (rel if rel != "." else "models 根目录"))
    elif folder or filename:
        if folder and folder not in DL_FOLDER_KEYS:
            return {"error": "目录不在允许列表内"}
        if filename:
            rel = filename.replace("\\", "/").strip()
            if rel.startswith("/") or ".." in rel.split("/"):
                return {"error": "文件名不合法"}
            candidate = os.path.abspath(os.path.join(root, folder, *rel.split("/")))
            if not candidate.lower().startswith(root.lower() + os.sep):
                return {"error": "路径超出 models 目录"}
            if os.path.isfile(candidate):
                target = candidate
                note = "已在资源管理器中定位文件：" + rel
            else:
                d = os.path.abspath(os.path.join(root, folder)) if folder else root
                target = d if os.path.isdir(d) else root
                r2 = os.path.relpath(target, root).replace("\\", "/")
                note = "文件不存在（可能已删除），已打开目录：" + (r2 if r2 != "." else "models 根目录")
        else:
            d = os.path.abspath(os.path.join(root, folder))
            target = d if os.path.isdir(d) else root
            r2 = os.path.relpath(target, root).replace("\\", "/")
            note = "已打开目录：" + (r2 if r2 != "." else "models 根目录")
    else:
        target = root
        note = "已打开本地 models 下载目录：" + root
    if not target or (not os.path.isdir(target) and not os.path.isfile(target)):
        return {"error": "目录不存在：" + str(target)}
    try:
        dl_open_explorer(target)
    except Exception as ex:
        return {"error": "打开资源管理器失败：" + str(ex)[:150]}
    return {"ok": True, "path": target, "note": note}


def dl_state(light=False):
    with DL_LOCK:
        tasks = [dl_task_public(t) for t in sorted(DL_TASKS, key=lambda x: -(x.get("created_at") or 0))[:50]]
        ups = [{k: v for k, v in u.items() if not k.startswith("_")} for u in sorted(DL_UPLOADS, key=lambda x: -(x.get("started_at") or 0))[:30]]
    cfg = dl_public_config()
    out = {"ok": True, "config": cfg,
           "dirs": [{"key": k, "label": v} for k, v in DL_DIRS],
           "tasks": tasks, "uploads": ups,
           "paramiko": dl_has_paramiko(),
           "models_root_exists": os.path.isdir(dl_models_root())}
    if not light:
        out["installed"] = dl_scan_installed()
    return out


dl_load_state()

# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 生成记录：删除记录时同时删除对应的输出文件（本机 output 目录 + 远端 ComfyUI 经 SSH）
# ---------------------------------------------------------------------------
_HIST_OUT_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp") + VIDEO_EXTS

def _hist_safe_rel(rel):
    rel = str(rel or "").replace("\\", "/").strip().lstrip("/")
    if not rel or ".." in rel.split("/"):
        return ""
    return rel

def _hist_record_targets(rec):
    """解析一条生成记录 outputs → (local_rels, remote_rels)
    local_rels: 面板本机 OUTPUT_DIR 下的相对路径（/file/output/... 直接取；本地 ComfyUI 的 /api/view 也转本地路径）
    remote_rels: 面板连接的是另一台 ComfyUI 时 /api/view 的输出（相对远端 output，含 subfolder 前缀）"""
    local, remote = [], []
    outs = rec.get("outputs") if isinstance(rec, dict) else None
    for o in (outs or []):
        if not isinstance(o, dict): continue
        u = str(o.get("url") or "")
        if u.startswith("/file/output/"):
            rel = _hist_safe_rel(urllib.parse.unquote(u[len("/file/output/"):].split("?")[0]))
            if rel and rel not in local: local.append(rel)
        elif u.startswith("/api/view"):
            try:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
                fn = (q.get("filename") or [""])[0]
                sub = (q.get("subfolder") or [""])[0]
                typ = (q.get("type") or ["output"])[0]
            except Exception:
                fn, sub, typ = "", "", "output"
            if not fn or typ != "output": continue
            rel = _hist_safe_rel((sub + "/" + fn) if sub else fn)
            if not rel: continue
            if is_local_comfy():
                if rel not in local: local.append(rel)
            else:
                if rel not in remote: remote.append(rel)
    return local, remote

def _hist_delete_local(rels, wipe_all=False):
    """删除本机 OUTPUT_DIR 下的文件；wipe_all=True 时清空整个 output 目录里的全部文件（保留空目录结构）。
    返回 (deleted, missing, failed[(rel, err)])"""
    base = os.path.abspath(OUTPUT_DIR)
    deleted = missing = 0
    failed = []
    if wipe_all:
        rels = []
        if os.path.isdir(base):
            for root, dirs, files in os.walk(base, topdown=False):
                for f in files:
                    rels.append(os.path.relpath(os.path.join(root, f), base).replace("\\", "/"))
                for d in dirs:
                    p = os.path.join(root, d)
                    try:
                        if not os.listdir(p): os.rmdir(p)
                    except Exception:
                        pass
    for rel in rels:
        rel2 = _hist_safe_rel(rel)
        if not rel2: continue
        fp = safe_join(base, rel2)
        if not fp: failed.append((rel2, "路径不合法")); continue
        if not os.path.isfile(fp):
            missing += 1; continue
        try:
            os.remove(fp); deleted += 1
        except Exception as ex:
            failed.append((rel2, str(ex)[:120]))
    return deleted, missing, failed

def _hist_remote_output_root():
    """从 SSH 配置推断远端 ComfyUI 的 output 目录：优先 ssh.remote_output_dir，否则由 remote_dir 推断"""
    cfg = dl_ssh_config()
    ro = str(cfg.get("remote_output_dir") or "").strip()
    if ro: return ro.rstrip("/")
    rd = str(cfg.get("remote_dir") or "").strip().rstrip("/")
    if not rd: return ""
    base = posixpath.basename(rd)
    if base in ("models", "workflows", "output"):
        return posixpath.join(posixpath.dirname(rd) or "/", "output")
    return posixpath.join(rd, "output")

def _hist_delete_remote(files, wipe_all=False):
    """通过 SSH 删除远端 ComfyUI output 目录下的文件。返回 (deleted, missing, errors[str], skip_reason)"""
    cfg = dl_ssh_config()
    host = str(cfg.get("host") or "").strip(); user = str(cfg.get("user") or "").strip()
    if not (host and user and (cfg.get("password") or cfg.get("key_path"))):
        return 0, 0, [], "未配置 SSH（主机/用户名/密码或密钥），无法删除远端 ComfyUI 服务器上的输出文件（可在「模型下载 → SSH 远端配置」填写，或把配置台部署到与 ComfyUI 同一台服务器）"
    try:
        import paramiko  # noqa: F401
    except Exception:
        return 0, 0, [], "本机未安装 paramiko，无法通过 SSH 删除远端输出文件"
    root = _hist_remote_output_root()
    if not root:
        return 0, 0, [], "SSH 配置缺少远端目录（remote_dir / remote_output_dir），无法定位远端 output 目录"
    try:
        client = dl_ssh_connect(cfg, timeout=15)
    except Exception as ex:
        return 0, 0, [], "SSH 连接失败：" + str(ex)[:140]
    deleted = missing = 0
    errors = []
    try:
        sftp = client.open_sftp()
        try:
            targets = []
            if wipe_all:
                def walk(d):
                    try: entries = sftp.listdir_attr(d)
                    except Exception: return
                    for a in entries:
                        p = posixpath.join(d, a.filename)
                        if (a.st_mode or 0) & 0o040000:   # directory
                            walk(p)
                            try: sftp.rmdir(p)
                            except Exception: pass
                        else:
                            targets.append(p)
                walk(root)
            else:
                for rel in files:
                    r2 = _hist_safe_rel(rel)
                    if r2: targets.append(posixpath.join(root, r2))
            for rp in targets:
                try:
                    sftp.remove(rp); deleted += 1
                except IOError as ex:
                    msg = str(ex)
                    if "No such" in msg: missing += 1
                    else: errors.append(posixpath.basename(rp) + "：" + msg[:100])
                except Exception as ex:
                    errors.append(posixpath.basename(rp) + "：" + str(ex)[:100])
        finally:
            try: sftp.close()
            except Exception: pass
    finally:
        try: client.close()
        except Exception: pass
    return deleted, missing, errors, ""

def history_time_num(x):
    """兼容 2026/12/28 10:08:59 与 2026-12-28 09:59 两种时间格式，返回可比较的整数。"""
    import re as _re
    m = _re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?",
                   str((x or {}).get("time") or "") if isinstance(x, dict) else str(x or ""))
    if not m: return 0
    return (((int(m.group(1)) * 13 + int(m.group(2))) * 32 + int(m.group(3))) * 24 * 3600
            + int(m.group(4) or 0) * 3600 + int(m.group(5) or 0) * 60 + int(m.group(6) or 0))


def history_sorted(items):
    """按时间降序排列生成记录（等值保持原顺序）。"""
    try:
        return [x for _, x in sorted(enumerate(items), key=lambda p: (-history_time_num(p[1]), p[0]))]
    except Exception:
        return items


def history_delete_records(ids, records=None):
    """删除生成记录，并删除它们对应的服务器输出文件；返回 {ok, deleted, files_deleted, files_missing, files_failed, items}"""
    ids = [str(x) for x in (ids or []) if x]
    idset = set(ids)
    try:
        hd = json.load(open(HISTORY_FILE, encoding="utf-8"))
        items = hd.get("items") if isinstance(hd, dict) else (hd if isinstance(hd, list) else [])
    except Exception:
        items = []
    if not isinstance(items, list): items = []
    to_del, seen_del = [], set()
    for it in items:
        if isinstance(it, dict) and it.get("id") in idset and it.get("id") not in seen_del:
            seen_del.add(it.get("id")); to_del.append(it)
    for it in (records or []):
        if not isinstance(it, dict): continue
        iid = it.get("id")
        if not iid or (ids and iid not in idset): continue
        if iid not in seen_del:
            seen_del.add(iid); to_del.append(it)
    if not to_del:
        return {"ok": False, "error": "找不到要删除的记录"}
    local_rels, remote_rels = [], []
    for it in to_del:
        l, r = _hist_record_targets(it)
        for x in l:
            if x not in local_rels: local_rels.append(x)
        for x in r:
            if x not in remote_rels: remote_rels.append(x)
    del_loc, miss_loc, fail_loc = _hist_delete_local(local_rels)
    rem_del = rem_miss = 0; rem_errors = []; rem_skip = ""
    if remote_rels:
        rem_del, rem_miss, rem_errors, rem_skip = _hist_delete_remote(remote_rels)
    left = [it for it in items if not (isinstance(it, dict) and it.get("id") in seen_del)]
    tmp = HISTORY_FILE + ".tmp"
    json.dump({"items": left}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, HISTORY_FILE)
    try:
        st = load_settings()
        flag = (len(left) == 0)
        if bool(st.get("history_cleared")) != flag:
            st["history_cleared"] = flag; save_settings(st)
    except Exception:
        pass
    failed = [{"name": r, "error": e} for r, e in fail_loc]
    for e in rem_errors: failed.append({"name": "远端输出", "error": e})
    if rem_skip: failed.append({"name": "远端输出文件", "error": rem_skip})
    return {"ok": True, "deleted": len(to_del), "files_deleted": del_loc + rem_del,
            "files_missing": miss_loc + rem_miss, "files_failed": failed, "items": left}

def history_clear_all():
    """清空全部生成记录 + 删除服务器输出文件（同机：清空本机 OUTPUT_DIR 全部文件；远程：经 SSH 清空远端 output 目录）。
    返回 {ok, count:0, records_removed, files_deleted, files_missing, files_failed, local_mode}"""
    try:
        hd = json.load(open(HISTORY_FILE, encoding="utf-8"))
        items = hd.get("items") if isinstance(hd, dict) else (hd if isinstance(hd, list) else [])
    except Exception:
        items = []
    if not isinstance(items, list): items = []
    local_rels, remote_rels = [], []
    for it in items:
        l, r = _hist_record_targets(it)
        for x in l:
            if x not in local_rels: local_rels.append(x)
        for x in r:
            if x not in remote_rels: remote_rels.append(x)
    local_mode = is_local_comfy()
    del_loc, miss_loc, fail_loc = _hist_delete_local(local_rels, wipe_all=local_mode)
    rem_del = rem_miss = 0; rem_errors = []; rem_skip = ""
    if (not local_mode) or remote_rels:
        rem_del, rem_miss, rem_errors, rem_skip = _hist_delete_remote(remote_rels, wipe_all=(not local_mode))
    tmp = HISTORY_FILE + ".tmp"
    json.dump({"items": []}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, HISTORY_FILE)
    try:
        st = load_settings(); st["history_cleared"] = True; save_settings(st)
    except Exception:
        pass
    failed = [{"name": r, "error": e} for r, e in fail_loc]
    for e in rem_errors: failed.append({"name": "远端输出", "error": e})
    if rem_skip: failed.append({"name": "远端输出文件", "error": rem_skip})
    return {"ok": True, "count": 0, "records_removed": len(items),
            "files_deleted": del_loc + rem_del, "files_missing": miss_loc + rem_miss,
            "files_failed": failed, "local_mode": local_mode}

# ---------------------------------------------------------------------------
# 远程 ComfyUI 模式：下载 / 安装 / 状态请求代理给服务器上的面板
# 目的：下载走服务器网络与磁盘（不占用户本机流量），文件直接落到服务器 models / custom_nodes
# ---------------------------------------------------------------------------
_REMOTE_PROXY_DONE = {"ts": 0.0}

def remote_panel_url():
    """所连远程 ComfyUI 所在主机上的面板地址（默认同主机 8189 端口；可在 settings.remote_panel_url 覆盖）"""
    try:
        if is_local_comfy(): return ""
    except Exception:
        return ""
    st = load_settings()
    u = str(st.get("remote_panel_url") or "").strip().rstrip("/")
    if u: return u
    try:
        p = urllib.parse.urlparse(COMFY)
        host = p.hostname or ""
        if not host or host in ("127.0.0.1", "localhost", "0.0.0.0", "::1"): return ""
        return (p.scheme or "http") + "://" + host + ":8189"
    except Exception:
        return ""

# ============================================================================
# 长视频项目（小说/剧本 → 分镜表 → 角色三视图 → 首尾帧 → 5 秒视频 → 成片）
# 数据文件：projects/<id>.json（面板状态文件，不进 git、不上传）
# 本阶段：项目存取 + 分镜拆解（配了 LLM 用大模型；没配走本地规则粗拆）+ 首次进入自动放一个示例项目
# 生成（三视图 / 首尾帧 / 视频 / 合成）在后续里程碑接入，前端按钮先占位
# ============================================================================
PROJECTS_DIR = os.path.join(HERE, "projects")
PROJECTS_ASSET_DIR = os.path.join(PROJECTS_DIR, "assets")   # 导入的三视图 / 设定图
CHAR_LIB_PATH = os.path.join(HERE, "char_library.json")      # 全局角色库（12 个默认槽位）
ST_STYLES = ("anime", "real")
ST_RATIOS = ("9:16", "16:9", "1:1")
ST_STATUS = ("pending", "frames_ready", "video_ready", "approved", "failed")


def _st_now():
    return time.strftime("%Y-%m-%d %H:%M")


def _st_safe_id(pid):
    return re.sub(r"[^A-Za-z0-9_\-]", "", str(pid or ""))[:64]


def _st_path(pid):
    pid = _st_safe_id(pid)
    return os.path.join(PROJECTS_DIR, pid + ".json") if pid else ""


def _st_str(v, n=2000):
    return str(v if v is not None else "").strip()[:n]


def _st_int(v, d):
    try:
        return int(float(v))
    except Exception:
        return d


# ---------------------------- 角色库（12 个默认槽位） ---------------------------
_ST_MAIN_ORDER = ["male_lead", "female_lead", "male_second", "female_second"]
_ST_EXTRA_M = ["extra_m_a", "extra_m_b", "extra_m_c", "extra_m_d"]
_ST_EXTRA_F = ["extra_f_a", "extra_f_b", "extra_f_c", "extra_f_d"]
# (槽位 id, 定位, main/extra, 性别, 固定种子, 默认中文描述, 默认英文 tags)
_ST_DEFAULT_SLOTS = [
    ("male_lead", "男主", "main", "m", 1101,
     "22 岁左右的清俊青年，黑色短碎发，剑眉杏眼，鼻梁挺直，白色衬衫外搭深蓝短款夹克，黑色长裤，干净利落带少年感",
     "1boy, young man, short messy black hair, sharp eyebrows, handsome, white shirt, navy jacket, black pants, clean sharp look"),
    ("female_lead", "女主", "main", "f", 1202,
     "20 岁左右的清丽女孩，及腰黑色长直发，空气刘海，明亮杏眼，白色针织开衫配浅蓝连衣裙，银色细项链，身姿纤细",
     "1girl, young woman, long straight black hair, bangs, bright eyes, white knit cardigan, light blue dress, silver necklace, slender, gentle"),
    ("male_second", "男二", "main", "m", 1303,
     "25 岁左右的儒雅精英，栗色微卷短发，金丝边眼镜，温和含笑，深灰色三件套西装，白衬衫领带，腕表，斯文成熟",
     "1boy, mature man, wavy brown hair, gold-rimmed glasses, gentle smile, dark grey three-piece suit, white shirt, tie, wristwatch, refined"),
    ("female_second", "女二", "main", "f", 1404,
     "24 岁左右的明艳职场女性，酒红色大波浪长发，红唇，黑色修身西装裙，金色耳环，踩着高跟鞋，气场强势",
     "1girl, mature woman, long wavy wine-red hair, red lips, black fitted blazer dress, gold earrings, high heels, confident glamorous"),
    ("extra_m_a", "路人男甲", "extra", "m", 1505,
     "30 岁左右的路人上班族，黑色平头，普通长相，灰色短袖 T 恤配深色牛仔裤，帆布鞋，身形中等，表情平淡",
     "1boy, ordinary man, short buzz cut, plain face, grey t-shirt, dark jeans, sneakers, average build, office worker"),
    ("extra_m_b", "路人男乙", "extra", "m", 1606,
     "45 岁左右微胖的中年男子，短发有些花白，圆脸，格子衬衫配黑色休闲裤，腰挂钥匙串，手里拎着塑料袋，市井气",
     "1boy, middle-aged man, slightly chubby, short greying hair, round face, plaid shirt, black casual pants, plastic bag, townsman"),
    ("extra_m_c", "路人男丙", "extra", "m", 1707,
     "17 岁左右的高中生少年，黑色寸头，黑框眼镜，黑色连帽卫衣配灰色运动裤，背着双肩书包，学生气十足",
     "1boy, teenage student, short black hair, black-framed glasses, black hoodie, grey sweatpants, backpack, youthful"),
    ("extra_m_d", "路人男丁", "extra", "m", 1808,
     "35 岁左右的壮实男子，肤色偏深，利落短发，深蓝工装夹克配卡其裤，工装靴，双手插兜，沉默寡言",
     "1boy, burly man, tanned skin, short hair, dark blue work jacket, khaki pants, work boots, hands in pockets, serious"),
    ("extra_f_a", "路人女甲", "extra", "f", 1909,
     "25 岁左右的邻家女孩，棕色高马尾，圆脸笑眼，白色短袖 T 恤配浅蓝牛仔裤，帆布包，清爽自然",
     "1girl, young woman, brown high ponytail, round face, smiling eyes, white t-shirt, light blue jeans, canvas tote bag, fresh natural"),
    ("extra_f_b", "路人女乙", "extra", "f", 2010,
     "40 岁左右的中年阿姨，齐耳短卷发，微胖，碎花连衣裙外搭米色针织开衫，提着手提包，和蔼热心",
     "1girl, middle-aged woman, short curly hair, slightly plump, floral dress, beige knit cardigan, handbag, kind warm"),
    ("extra_f_c", "路人女丙", "extra", "f", 2111,
     "16 岁左右的活泼少女，黑色双马尾系粉色蝴蝶结，粉色卫衣配百褶短裙，白色长袜，元气可爱",
     "1girl, teenage girl, black twin tails, pink ribbon, pink hoodie, pleated skirt, white socks, energetic cute"),
    ("extra_f_d", "路人女丁", "extra", "f", 2212,
     "30 岁左右的干练女职员，黑色齐肩短发，白衬衫配黑色铅笔裙，胸前挂着工牌，抱着文件夹，神情专注",
     "1girl, office lady, shoulder-length black hair, white shirt, black pencil skirt, id badge, holding folder, professional"),
]


def _st_default_char_library():
    out = []
    for sid, label, kind, gender, seed, cn, en in _ST_DEFAULT_SLOTS:
        out.append({"id": sid, "label": label, "kind": kind, "gender": gender, "desc_cn": cn, "desc_en": en,
                    "seed": seed, "voice": "", "model": "anime", "custom": False,
                    "three_view": {"sheet": "", "front": "", "side": "", "back": ""}, "front_try": []})
    return out


def _st_try_list(raw):
    """正面全身照「抽卡」候选列表（最多 8 张）"""
    out = []
    for x in (raw if isinstance(raw, list) else []):
        v = _st_str(x, 300)
        if v and v not in out:
            out.append(v)
    return out[-8:]


def _st_norm_char_slot(s, i=0):
    s = s if isinstance(s, dict) else {}
    tv = s.get("three_view") if isinstance(s.get("three_view"), dict) else {}
    return {
        "id": _st_safe_id(s.get("id")) or ("s%d" % (i + 1)),
        "label": _st_str(s.get("label"), 20) or ("角色%d" % (i + 1)),
        "kind": s.get("kind") if s.get("kind") in ("main", "extra") else "extra",
        "gender": s.get("gender") if s.get("gender") in ("m", "f") else "",
        "desc_cn": _st_str(s.get("desc_cn"), 600),
        "desc_en": _st_str(s.get("desc_en"), 600),
        "seed": _st_int(s.get("seed"), 123456789),
        "voice": _st_str(s.get("voice"), 60),
        "model": s.get("model") if s.get("model") in ("anime", "real") else "anime",
        "ref_mode": s.get("ref_mode") if s.get("ref_mode") in ("ip", "text") else "ip",
        "custom": bool(s.get("custom")),
        "three_view": {k: _st_str(tv.get(k), 300) for k in ("sheet", "front", "side", "back")},
        "front_try": _st_try_list(s.get("front_try")),
    }


def st_char_library_save(slots, replace=False):
    disk_tv, disk_try = {}, {}
    if not replace:
        try:
            for s in st_char_library_load():
                disk_tv[s["id"]] = dict(s.get("three_view") or {})
                disk_try[s["id"]] = list(s.get("front_try") or [])
        except Exception:
            disk_tv, disk_try = {}, {}
    out, seen = [], set()
    for i, x in enumerate(slots if isinstance(slots, list) else []):
        if not isinstance(x, dict):
            continue
        c = _st_norm_char_slot(x, i)
        base = c["id"]; n = 1
        while c["id"] in seen:
            n += 1
            c["id"] = "%s_%d" % (base, n)
        seen.add(c["id"])
        dtv = disk_tv.get(c["id"]) or {}
        for k in ("sheet", "front", "side", "back"):
            if not c["three_view"].get(k) and dtv.get(k):
                c["three_view"][k] = dtv[k]
        dtry = disk_try.get(c["id"]) or []
        ctry = c.get("front_try") if isinstance(c.get("front_try"), list) else []
        for x in dtry:
            if x not in ctry:
                ctry.append(x)
        c["front_try"] = ctry[-8:]
        out.append(c)
    if not out:
        out = _st_default_char_library()
    try:
        tmp = CHAR_LIB_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "slots": out}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, CHAR_LIB_PATH)
    except Exception:
        pass
    return out


def st_char_library_load():
    try:
        raw = json.load(open(CHAR_LIB_PATH, encoding="utf-8"))
        slots = raw.get("slots") if isinstance(raw, dict) else raw
        if isinstance(slots, list) and slots:
            out, seen = [], set()
            for i, x in enumerate(slots):
                if not isinstance(x, dict):
                    continue
                c = _st_norm_char_slot(x, i)
                base = c["id"]; n = 1
                while c["id"] in seen:
                    n += 1
                    c["id"] = "%s_%d" % (base, n)
                seen.add(c["id"]); out.append(c)
            if out:
                return out
    except Exception:
        pass
    slots = _st_default_char_library()
    try:
        if not os.path.exists(CHAR_LIB_PATH):
            st_char_library_save(slots)
    except Exception:
        pass
    return slots


def st_char_library_reset(slot_id=""):
    sid = _st_safe_id(slot_id)
    slots = st_char_library_load()
    dflt = {d["id"]: d for d in _st_default_char_library()}
    if sid:
        for i, s in enumerate(slots):
            if s["id"] == sid and sid in dflt:
                d = dict(dflt[sid])
                d["three_view"] = dict(s.get("three_view") or d["three_view"])   # 三视图保留
                slots[i] = d
        return st_char_library_save(slots)
    custom = [s for s in slots if s.get("custom") or s["id"] not in dflt]
    return st_char_library_save(_st_default_char_library() + custom)


# ---------------------------- 项目：cast 映射 + 章节 + 分镜 --------------------
def _st_new_cast(slot, name=""):
    return {"slot": _st_safe_id(slot), "name": _st_str(name, 40), "desc_cn": "", "desc_en": "", "seed": 0,
            "voice": "", "model": "",
            "three_view": {"sheet": "", "front": "", "side": "", "back": ""}, "front_try": [], "face_ref": "", "note": ""}


def _st_norm_cast(raw):
    out, used = [], set()
    for e in raw or []:
        if not isinstance(e, dict):
            continue
        slot = _st_safe_id(e.get("slot"))
        if not slot or slot in used:
            continue
        used.add(slot)
        tv = e.get("three_view") if isinstance(e.get("three_view"), dict) else {}
        c = _st_new_cast(slot)
        c.update({
            "name": _st_str(e.get("name"), 40),
            "desc_cn": _st_str(e.get("desc_cn"), 600),
            "desc_en": _st_str(e.get("desc_en"), 600),
            "seed": _st_int(e.get("seed"), 0),
            "voice": _st_str(e.get("voice"), 60),
            "model": e.get("model") if e.get("model") in ("anime", "real") else "",
            "three_view": {k: _st_str(tv.get(k), 300) for k in ("sheet", "front", "side", "back")},
            "front_try": _st_try_list(e.get("front_try")),
            "face_ref": _st_str(e.get("face_ref"), 300),
            "note": _st_str(e.get("note"), 100),
        })
        out.append(c)
    return out


def _st_guess_gender(name, desc):
    t = str(name or "") + " " + str(desc or "")
    if re.search(r"[女妹姐娘母婆姑姨]|少女|女生|女孩|姑娘|公主|小姐|夫人|太太|她|裙|长发|马尾|辫|口红|高跟鞋", t):
        return "f"
    if re.search(r"[男哥弟爸父叔爷]|少年|男生|男孩|先生|男人|他|胡子|西装|领带|寸头", t):
        return "m"
    return ""


def _st_pick_slot(lib_index, gender, used):
    if gender == "f":
        order = ["female_lead", "female_second"] + _ST_EXTRA_F + ["male_lead", "male_second"] + _ST_EXTRA_M
    elif gender == "m":
        order = ["male_lead", "male_second"] + _ST_EXTRA_M + ["female_lead", "female_second"] + _ST_EXTRA_F
    else:
        order = ["male_lead", "female_lead", "male_second", "female_second"]
        for a, b in zip(_ST_EXTRA_M, _ST_EXTRA_F):
            order += [a, b]
    for sid in order:
        if sid not in used and sid in lib_index:
            return sid
    for sid in lib_index:
        if sid not in used:
            return sid
    return ""


def _st_norm_scene_list(raw):
    out, seen = [], set()
    for s in raw or []:
        if not isinstance(s, dict):
            continue
        sid = _st_safe_id(s.get("id")) or ("s%d" % (len(out) + 1))
        base = sid; n = 1
        while sid in seen:
            n += 1; sid = "%s_%d" % (base, n)
        seen.add(sid)
        refs = [str(x)[:300] for x in (s.get("refs") or []) if str(x).strip()][:8]
        out.append({"id": sid, "name": _st_str(s.get("name"), 40) or ("场景%d" % (len(out) + 1)),
                    "desc_cn": _st_str(s.get("desc_cn"), 600), "desc_en": _st_str(s.get("desc_en"), 600), "refs": refs})
    return out


def _st_norm_shot_list(raw, cast_slots, scene_ids, resolve=None):
    out, seen = [], set()
    for s in raw or []:
        if not isinstance(s, dict):
            continue
        dl = []
        for d in (s.get("dialogue") or []):
            if isinstance(d, dict) and _st_str(d.get("text"), 300):
                who = (resolve(str(d.get("who") or "")) if resolve else _st_safe_id(d.get("who")))
                dl.append({"who": who if who in cast_slots else "", "text": _st_str(d.get("text"), 300),
                           "emotion": _st_str(d.get("emotion"), 30)})
        dur = _st_int(s.get("duration"), 5)
        dur = 3 if dur < 3 else (10 if dur > 10 else dur)
        stt = s.get("status") if s.get("status") in ST_STATUS else "pending"
        shid = _st_safe_id(s.get("id")) or ("sh%02d" % (len(out) + 1))
        base = shid; n = 1
        while shid in seen:
            n += 1; shid = "%s_%d" % (base, n)
        seen.add(shid)
        scid = _st_safe_id(s.get("scene_id"))
        chs = []
        for x in (s.get("characters") or []):
            t = (resolve(str(x or "")) if resolve else _st_safe_id(x))
            if t and t in cast_slots and t not in chs:
                chs.append(t)
        out.append({
            "id": shid, "no": len(out) + 1,
            "scene_id": scid if scid in scene_ids else "",
            "characters": chs,
            "shot_size": _st_str(s.get("shot_size"), 16) or "中景",
            "camera": _st_str(s.get("camera"), 24) or "固定镜头",
            "duration": dur,
            "desc": _st_str(s.get("desc"), 400),
            "action": _st_str(s.get("action"), 200),
            "dialogue": dl,
            "sfx": _st_str(s.get("sfx"), 80),
            "bgm": _st_str(s.get("bgm"), 80),
            "start_prompt": _st_str(s.get("start_prompt"), 600),
            "end_prompt": _st_str(s.get("end_prompt"), 600),
            "video_prompt": _st_str(s.get("video_prompt"), 600),
            "seed": _st_int(s.get("seed"), 123456789),
            "start_image": _st_str(s.get("start_image"), 300),
            "end_image": _st_str(s.get("end_image"), 300),
            "video": _st_str(s.get("video"), 300),
            "status": stt,
        })
    return out


def _st_norm_chapter(ch, idx, cast_slots, resolve=None):
    ch = ch if isinstance(ch, dict) else {}
    scenes = _st_norm_scene_list(ch.get("scenes"))
    shots = _st_norm_shot_list(ch.get("shots"), cast_slots, {s["id"] for s in scenes}, resolve)
    return {"id": _st_safe_id(ch.get("id")) or ("ch%02d" % (idx + 1)),
            "title": _st_str(ch.get("title"), 80) or ("第%d章" % (idx + 1)),
            "synopsis": _st_str(ch.get("synopsis"), 4000), "scenes": scenes, "shots": shots}


def _st_norm_project(p):
    p = p if isinstance(p, dict) else {}
    now = _st_now()
    lib = st_char_library_load()
    lib_index = {s["id"]: s for s in lib}
    out = {
        "id": _st_safe_id(p.get("id")) or ("p_" + time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:4]),
        "title": _st_str(p.get("title"), 80) or "未命名项目",
        "style": p.get("style") if p.get("style") in ST_STYLES else "anime",
        "ratio": p.get("ratio") if p.get("ratio") in ST_RATIOS else "9:16",
        "fps": 16,
        "synopsis": _st_str(p.get("synopsis"), 6000),
        "created": _st_str(p.get("created"), 32) or now,
        "updated": now,
        "cast": [], "chapters": [], "active_chapter": "",
    }
    raw_cast = p.get("cast") if isinstance(p.get("cast"), list) else None
    legacy_ids = {}
    if raw_cast is None:
        # 旧版项目：characters[] → 按性别 / 顺序映射到默认槽位，原描述作为该项目单独改写保留
        raw_cast = []; used = set()
        for i, c in enumerate(p.get("characters") or []):
            if not isinstance(c, dict):
                continue
            nm = _st_str(c.get("name"), 40); dc = _st_str(c.get("desc_cn"), 600)
            slot = _st_pick_slot(lib_index, _st_guess_gender(nm, dc), used) or ("old_" + (_st_safe_id(c.get("id")) or str(i + 1)))
            used.add(slot)
            lid = _st_safe_id(c.get("id"))
            if lid:
                legacy_ids[lid] = slot
            raw_cast.append({"slot": slot, "name": nm, "desc_cn": dc, "desc_en": c.get("desc_en"),
                             "seed": c.get("seed"), "voice": c.get("voice"), "three_view": c.get("three_view"),
                             "face_ref": c.get("face_ref")})
    out["cast"] = _st_norm_cast(raw_cast)
    cast_slots = {c["slot"] for c in out["cast"]}
    name2slot = {}
    for c in out["cast"]:
        if c.get("name"):
            name2slot.setdefault(c["name"], c["slot"])
    for s in lib:
        name2slot.setdefault(s["label"], s["id"]); name2slot.setdefault(s["id"], s["id"])
    for lid, slot in legacy_ids.items():
        name2slot.setdefault(lid, slot)

    def _resolve(x):
        raw = str(x or "").strip()
        if not raw:
            return ""
        if raw in cast_slots:
            return raw
        if raw in name2slot:
            return name2slot[raw]
        sid = _st_safe_id(raw)
        if sid and sid in cast_slots:
            return sid
        if sid and sid in name2slot:
            return name2slot[sid]
        return ""

    if isinstance(p.get("chapters"), list) and p.get("chapters"):
        raw_chs = p.get("chapters")
    else:
        raw_chs = [{"id": "ch01", "title": "第1章", "synopsis": p.get("synopsis") or "",
                    "scenes": p.get("scenes") or [], "shots": p.get("shots") or []}]

    # 镜头里引用了但没进 cast 的角色：自动补齐（库里有同名槽位就用库槽位，否则按性别/顺序分配空闲槽位）
    used = set(cast_slots)
    for ch in raw_chs:
        if not isinstance(ch, dict):
            continue
        for s in ch.get("shots") or []:
            if not isinstance(s, dict):
                continue
            refs = list(s.get("characters") or []) + [d.get("who") for d in (s.get("dialogue") or []) if isinstance(d, dict)]
            for r in refs:
                t = str(r or "").strip()
                if not t or _resolve(t):
                    continue
                sid = _st_safe_id(t)
                if sid and sid in lib_index:
                    slot = sid; nm = ""
                else:
                    slot = _st_pick_slot(lib_index, _st_guess_gender(t, ""), used) or ("x_" + uuid.uuid4().hex[:5])
                    nm = t
                used.add(slot); cast_slots.add(slot)
                out["cast"].append(_st_new_cast(slot, nm))
                name2slot[t] = slot
                if sid and sid in lib_index:
                    name2slot.setdefault(sid, slot)

    seen_ch = set()
    for ch in raw_chs:
        if not isinstance(ch, dict):
            continue
        c = _st_norm_chapter(ch, len(out["chapters"]), cast_slots, _resolve)
        base = c["id"]; n = 1
        while c["id"] in seen_ch:
            n += 1; c["id"] = "%s_%d" % (base, n)
        seen_ch.add(c["id"]); out["chapters"].append(c)
    if not out["chapters"]:
        out["chapters"].append({"id": "ch01", "title": "第1章", "synopsis": out["synopsis"], "scenes": [], "shots": []})
    want = _st_safe_id(p.get("active_chapter"))
    out["active_chapter"] = want if any(c["id"] == want for c in out["chapters"]) else out["chapters"][0]["id"]
    return out


def story_load_project(pid):
    path = _st_path(pid)
    if not path or not os.path.exists(path):
        return None
    try:
        p = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    return _st_norm_project(p)


def story_save_project(project, replace=False):
    p = _st_norm_project(project)
    os.makedirs(PROJECTS_DIR, exist_ok=True)
    path = _st_path(p["id"])
    # 合并后台生成结果：前端保存时本地副本可能还没拿到队列刚写入的图/视频，别把它们覆盖掉
    if not replace and os.path.exists(path):
        try:
            disk = _st_norm_project(json.load(open(path, encoding="utf-8")))
            dshots = {s["id"]: s for s in _st_all_shots(disk)}
            for s in _st_all_shots(p):
                ds = dshots.get(s["id"])
                if not ds:
                    continue
                for k in ("start_image", "end_image", "video"):
                    if not s.get(k) and ds.get(k):
                        s[k] = ds[k]
                if s.get("status") == "pending" and ds.get("status") and ds.get("status") != "pending":
                    s["status"] = ds["status"]
            dcast = {c.get("slot"): c for c in (disk.get("cast") or [])}
            for c in (p.get("cast") or []):
                dc = dcast.get(c.get("slot"))
                if not dc:
                    continue
                dctv = dc.get("three_view") or {}
                ctv = c.setdefault("three_view", {})
                for k in ("sheet", "front", "side", "back"):
                    if not ctv.get(k) and dctv.get(k):
                        ctv[k] = dctv[k]
                if not c.get("face_ref") and dc.get("face_ref"):
                    c["face_ref"] = dc["face_ref"]
                dtry = dc.get("front_try") if isinstance(dc.get("front_try"), list) else []
                ctry = c.get("front_try") if isinstance(c.get("front_try"), list) else []
                for x in dtry:
                    if x not in ctry:
                        ctry.append(x)
                c["front_try"] = ctry[-8:]
        except Exception:
            pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return p


def story_delete_project(pid):
    path = _st_path(pid)
    if not path or not os.path.exists(path):
        return {"ok": False, "error": "项目不存在"}
    try:
        os.remove(path)
    except Exception as ex:
        return {"ok": False, "error": str(ex)[:200]}
    return {"ok": True}


def _st_all_shots(p):
    return [s for ch in (p.get("chapters") or []) for s in (ch.get("shots") or [])]


def story_list_projects(seed_if_empty=True):
    try:
        os.makedirs(PROJECTS_DIR, exist_ok=True)
    except Exception:
        pass
    items = []
    try:
        names = sorted(os.listdir(PROJECTS_DIR))
    except Exception:
        names = []
    for n in names:
        if not n.endswith(".json"):
            continue
        try:
            p = json.load(open(os.path.join(PROJECTS_DIR, n), encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(p, dict):
            continue
        p = _st_norm_project(p)
        shots = _st_all_shots(p)
        chars = p.get("cast") or []
        items.append({
            "id": p["id"], "title": p["title"], "style": p["style"], "ratio": p["ratio"],
            "created": p["created"], "updated": p["updated"],
            "n_chars": len(chars), "n_chapters": len(p.get("chapters") or []), "n_shots": len(shots),
            "n_sheets": sum(1 for c in chars if (c.get("three_view") or {}).get("sheet")),
            "n_frames": sum(1 for s in shots if s.get("start_image") and s.get("end_image")),
            "n_videos": sum(1 for s in shots if s.get("video")),
            "n_approved": sum(1 for s in shots if s.get("status") == "approved"),
            "n_ready": sum(1 for s in shots if s.get("video")),
        })
    if not items and seed_if_empty:
        marker = os.path.join(PROJECTS_DIR, ".seed_done")
        if not os.path.exists(marker):
            try:
                story_save_project(_st_sample_project())
                open(marker, "w", encoding="utf-8").write("1")
                return story_list_projects(False)
            except Exception:
                pass
    items.sort(key=lambda x: (x.get("updated") or ""), reverse=True)
    return items


def _st_sample_project():
    """首次打开「长视频」自动放进去的示例（新格式：cast 槽位→名字 + chapters）"""
    return {
        "id": "p_sample_rain",
        "title": "示例 · 雨夜重逢（第一集）",
        "style": "anime", "ratio": "9:16",
        "synopsis": "雨夜，林夏独自在天台等一个人。陈默撑着黑伞出现，两人隔着雨幕对视；随后街角咖啡店里，一杯热咖啡推到林夏面前。",
        "cast": [
            {"slot": "male_lead", "name": "陈默"},
            {"slot": "female_lead", "name": "林夏"},
        ],
        "active_chapter": "ch01",
        "chapters": [{
            "id": "ch01", "title": "第一章 雨夜重逢",
            "synopsis": "雨夜天台，林夏等来了撑伞的陈默；两人在街角咖啡店坐下。",
            "scenes": [
                {"id": "s1", "name": "天台 · 雨夜", "desc_cn": "城市高楼天台，霓虹在雨幕中晕开，栏杆被雨打湿", "refs": []},
                {"id": "s2", "name": "街角咖啡店", "desc_cn": "暖黄灯光的街角咖啡店，玻璃窗上全是雨痕", "refs": []},
            ],
            "shots": [
                {"id": "sh01", "scene_id": "s1", "characters": ["female_lead"], "shot_size": "中景", "camera": "固定镜头", "duration": 5,
                 "desc": "雨夜天台，林夏独自站在栏杆边，风吹动她的长发", "action": "林夏站在天台栏杆边，缓缓回头", "dialogue": [], "status": "pending"},
                {"id": "sh02", "scene_id": "s1", "characters": ["female_lead"], "shot_size": "近景", "camera": "缓慢推近", "duration": 5,
                 "desc": "林夏侧脸，雨珠顺着发梢滴落", "action": "林夏低头轻轻叹息",
                 "dialogue": [{"who": "female_lead", "text": "你终于来了。", "emotion": "平静"}], "status": "pending"},
                {"id": "sh03", "scene_id": "s1", "characters": ["male_lead"], "shot_size": "中景", "camera": "固定镜头", "duration": 5,
                 "desc": "陈默撑着黑伞从楼梯间走上来，风衣下摆被风吹起", "action": "陈默撑伞走到天台中央，停下脚步", "dialogue": [], "status": "pending"},
                {"id": "sh04", "scene_id": "s1", "characters": ["female_lead", "male_lead"], "shot_size": "近景", "camera": "缓慢推近", "duration": 5,
                 "desc": "两人隔着雨幕对视，林夏的眼神从惊讶变得平静", "action": "林夏抬起头，与陈默对视",
                 "dialogue": [{"who": "male_lead", "text": "对不起，我来晚了。", "emotion": "低沉"}], "status": "pending"},
                {"id": "sh05", "scene_id": "s1", "characters": ["female_lead"], "shot_size": "特写", "camera": "固定镜头", "duration": 5,
                 "desc": "林夏眼眶微红，却努力扯出一个笑", "action": "林夏笑中带泪，轻轻摇头",
                 "dialogue": [{"who": "female_lead", "text": "没关系，我一直在等。", "emotion": "哽咽"}], "status": "pending"},
                {"id": "sh06", "scene_id": "s2", "characters": ["female_lead", "male_lead"], "shot_size": "中景", "camera": "缓慢横移", "duration": 5,
                 "desc": "街角咖啡店窗边，两人面对面坐着，玻璃窗外雨还在下", "action": "两人坐在窗边，陈默把一杯热咖啡推到林夏面前",
                 "dialogue": [], "status": "pending"},
            ],
        }],
    }


# ---------------------------- 分镜拆解 --------------------------------------
_ST_SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
_ST_NAME_STOP = {"这样", "那样", "这里", "那里", "这个", "那个", "一个", "什么", "怎么", "为什么", "可以", "不是", "没有",
                 "然后", "于是", "只是", "但是", "因为", "所以", "如果", "已经", "还是", "起来", "下来", "出来", "过来",
                 "过去", "一声", "一眼", "一下", "一边", "一直", "两人", "众人", "大家", "自己", "对方", "女孩", "少年",
                 "男人", "女人", "姑娘", "先生", "小姐", "林间", "高处", "远处", "窗外", "门外", "身后", "眼前", "白色",
                 "黑色", "红色", "金色"}
_ST_ADV = r"(?:缓缓|慢慢|轻轻|微微|忽然|突然|顿时|已经|独自|默默|静静|正|又|再|也|都|却|便|就|才|刚)?"
_ST_NAME_VERBS = "说道问答喊叫笑看望向盯沉默点头摇头转身回头抬头低头皱眉叹气站坐走跑推拉拿握抬伸开口嘀咕嘟囔撑穿戴抱靠躺睡醒停吼骂抓拍踢扔捡递接扶牵追逃躲藏等守听闻摸碰吻喝吃咬吐哭哼唱读写画敲按开关锁砍刺杀救带领跟转走爬跃扑挥举落回望放关拍捡捡起端捧端详打量"
_ST_APPEAR_RE = re.compile(
    r"(头发|长发|短发|黑发|白发|金发|马尾|辫子|眼睛|眼眸|瞳孔|穿着|身穿|一身|衬衫|裙子|连衣裙|外套|风衣|大衣|西装|毛衣|卫衣|T恤|牛仔裤|长裤|靴子|鞋|戴着|围巾|耳坠|耳环|项链|眼镜|帽子|斗笠|披风|铠甲|身形|身材|高挑|清瘦|少女|女生|男孩|男人|女人|青年|姑娘|岁)")
_ST_SCENE_KW = [
    ("天台", ("天台", "楼顶", "屋顶")), ("卧室", ("卧室", "床边", "床上")), ("客厅", ("客厅",)),
    ("教室", ("教室",)), ("校园", ("校园", "操场", "校门口")), ("办公室", ("办公室", "工位")),
    ("咖啡店", ("咖啡店", "咖啡馆", "咖啡厅")), ("街道", ("街道", "街头", "街角", "巷口", "路边", "马路", "小巷", "胡同")),
    ("森林", ("森林", "树林", "林子")), ("海边", ("海边", "沙滩", "海岸")), ("山顶", ("山顶", "山崖", "悬崖")),
    ("公园", ("公园",)), ("车站", ("车站", "站台", "候车")), ("走廊", ("走廊", "过道")), ("厨房", ("厨房",)),
    ("阳台", ("阳台",)), ("花园", ("花园",)), ("图书馆", ("图书馆",)), ("医院", ("医院", "病房")),
    ("餐厅", ("餐厅", "饭店", "食堂")), ("桥上", ("桥上", "桥边", "天桥")), ("酒吧", ("酒吧",)),
    ("车内", ("车里", "车内", "副驾驶")), ("机场", ("机场",)), ("码头", ("码头",)), ("广场", ("广场",)),
    ("书店", ("书店",)), ("商场", ("商场",)), ("电梯", ("电梯",)), ("楼梯间", ("楼梯间", "楼梯", "楼道")),
    ("庭院", ("庭院", "院子", "府邸", "宫殿", "客栈")), ("战场", ("战场", "军营")), ("山谷", ("山谷", "山谷")),
    ("湖边", ("湖边", "湖边", "湖面")), ("江边", ("江边", "江面", "河边", "河畔")), ("雪地", ("雪地", "雪原")),
    ("地下室", ("地下室",)), ("仓库", ("仓库",)), ("夜市", ("夜市",)), ("地铁", ("地铁",)), ("舞台", ("舞台",)),
    ("寝室", ("寝室", "宿舍")), ("网吧", ("网吧",)), ("泳池", ("泳池", "游泳池")),
]


def _st_split_sentences(text):
    sents, buf, inq = [], "", False
    for ch in text:
        if ch == "\n":
            if buf.strip():
                sents.append(buf.strip())
            buf, inq = "", False
            continue
        buf += ch
        if ch in "“「『":
            inq = True
        elif ch in "”」』":
            inq = False
        elif ch == '"':
            inq = not inq
        elif ch in "。！？!?" and not inq:
            if buf.strip():
                sents.append(buf.strip())
            buf = ""
    if buf.strip():
        sents.append(buf.strip())
    return [s for s in sents if len(s.strip(" \t\r“”\"「」『』")) >= 2]


def _st_rule_breakdown(text, count, duration):
    # 1) 角色名：姓氏 + 动词前 2~3 字 / 「叫 XX」
    cand = {}
    _B = set("，。！？；：、\n\t “”\"'「」『』（）()")
    _vpat = re.compile(r"^" + _ST_ADV + r"[" + _ST_NAME_VERBS + r"]")
    for i in range(len(text)):
        if i > 0 and text[i - 1] not in _B:
            continue
        for L in (2, 3):
            nm = text[i:i + L]
            if len(nm) < L or nm[0] not in _ST_SURNAMES or nm in _ST_NAME_STOP:
                continue
            if _vpat.match(text[i + L:i + L + 5]):
                cand[nm] = cand.get(nm, 0) + 2
                break
    for m in re.finditer(r"(?:名叫|叫做|叫)([\u4e00-\u9fa5]{2,3})", text):
        nm = m.group(1)
        if nm[0] in _ST_SURNAMES and nm not in _ST_NAME_STOP and not nm.endswith(("的", "了", "着")):
            cand[nm] = cand.get(nm, 0) + 3
    names = [n for n, _ in sorted(cand.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
    if not names:
        names = ["主角"]
    # 2) 角色外观描述：含名字且命中外观词的短句
    sents0 = _st_split_sentences(text)
    chars = []
    for i, nm in enumerate(names):
        descs = []
        for sent in sents0:
            if nm not in sent:
                continue
            for c in re.split(r"[，,。；;！？!?\n]", sent):
                c = c.strip()
                if not c or c in descs:
                    continue
                if _ST_APPEAR_RE.search(c) and 2 <= len(c) <= 26:
                    descs.append(c)
                if len(descs) >= 2:
                    break
            if len(descs) >= 2:
                break
        chars.append({"id": "c%d" % (i + 1), "name": nm, "desc_cn": "，".join(descs), "desc_en": "",
                      "seed": 123456789 + i * 10007, "voice": "", "three_view": {"sheet": "", "front": "", "side": "", "back": ""},
                      "face_ref": ""})
    name2id = {c["name"]: c["id"] for c in chars}

    # 3) 句子切分 + 合并/拆分到目标镜头数
    sents = _st_split_sentences(text)
    if not sents:
        raise ValueError("文本太短，无法拆解分镜")
    count = max(1, min(40, int(count or 8)))
    while len(sents) > count:
        best = min(range(len(sents) - 1), key=lambda i: len(sents[i]) + len(sents[i + 1]))
        sents[best:best + 2] = [sents[best].rstrip("。！？!? ") + " " + sents[best + 1]]
    while len(sents) < count:
        idx = max(range(len(sents)), key=lambda i: len(sents[i]))
        parts = [x.strip() for x in re.split(r"[，,；;]", sents[idx]) if len(x.strip()) >= 4]
        if len(parts) < 2:
            break
        mid = len(parts) // 2
        sents[idx:idx + 1] = ["，".join(parts[:mid]), "，".join(parts[mid:])]

    # 4) 场景识别
    scenes, scene_map = [], {}
    for sent in sents:
        hit = None
        for cname, kws in _ST_SCENE_KW:
            if any(k in sent for k in kws):
                hit = cname
                break
        if hit and hit not in scene_map:
            sid = "s%d" % (len(scenes) + 1)
            scene_map[hit] = sid
            scenes.append({"id": sid, "name": hit, "desc_cn": "", "desc_en": "", "refs": []})
    if not scenes:
        scenes.append({"id": "s1", "name": "主场景", "desc_cn": "", "desc_en": "", "refs": []})
        scene_map["主场景"] = "s1"

    # 5) 逐句成镜
    shots = []
    last_scene = scenes[0]["id"]
    CAMS = ["固定镜头", "缓慢推近", "轻微横移", "固定镜头", "缓慢拉远"]
    for i, sent in enumerate(sents):
        quotes = re.findall(r"[“「『\"]([^”」』\"]+)[”」』\"]", sent)
        narration = re.sub(r"[“「『\"][^”」』\"]*[”」』\"]", "", sent).strip(" ，,。；;：:—-")
        speakers = []
        for nm in names:
            if nm and nm in narration:
                speakers.append(nm)
        # 引号外的说话人归属
        attr_who = ""
        m_at = re.search(r"([\u4e00-\u9fa5]{2,3})" + _ST_ADV + r"(?:说|道|问|答|喊|叫|低声|轻声|开口)", narration)
        if m_at:
            nm = m_at.group(1)
            if nm in name2id:
                attr_who = name2id[nm]
            elif len(nm) == 3 and nm[:2] in name2id:
                attr_who = name2id[nm[:2]]
        if not attr_who:
            for pr, idx_hint in (("她", 0), ("他", 1 if len(names) > 1 else 0), ("我", 0)):
                if re.search(pr + _ST_ADV + r"(?:说|道|问|答|喊|叫|低声|轻声|开口)", narration):
                    attr_who = chars[idx_hint]["id"]
                    break
        if not attr_who and quotes:
            pos = -1
            for qch in ("“", "「", "『", '"'):
                pos = sent.find(qch)
                if pos >= 0:
                    break
            best = None
            for nm in names:
                if not nm:
                    continue
                for m in re.finditer(re.escape(nm), sent):
                    dist = (pos - (m.start() + len(nm))) if m.start() < pos else (m.start() - pos)
                    if dist < 0:
                        dist = 0
                    if best is None or dist < best[0]:
                        best = (dist, nm)
            if best and best[0] <= 14:
                attr_who = name2id.get(best[1], "")
        if not attr_who and quotes and len(chars) == 1:
            attr_who = chars[0]["id"]
        dialogue = []
        for q in quotes:
            q = q.strip()
            if q:
                dialogue.append({"who": attr_who, "text": q[:120], "emotion": ""})
        action = narration
        if not action:
            action = "开口说话，神情自然" if dialogue else sent.strip("。！？!? ")
        if len(action) > 44:
            action = action[:44] + "…"
        desc = sent.strip()
        if len(desc) > 90:
            desc = desc[:90] + "…"
        size = "近景" if (dialogue or len(narration) <= 10) else ("中景" if re.search(r"走|跑|转身|站|推|冲|跳|挥|举|落|坐", narration) else "中景")
        # 出场角色
        sh_chars = [name2id[nm] for nm in speakers]
        for d in dialogue:
            if d["who"] and d["who"] not in sh_chars:
                sh_chars.append(d["who"])
        # 场景
        sid_now = ""
        for cname, kws in _ST_SCENE_KW:
            if any(k in sent for k in kws):
                sid_now = scene_map.get(cname, "")
                break
        if not sid_now:
            sid_now = last_scene
        last_scene = sid_now
        shots.append({
            "id": "sh%02d" % (i + 1), "no": i + 1, "scene_id": sid_now, "characters": sh_chars,
            "shot_size": size, "camera": CAMS[i % len(CAMS)], "duration": duration,
            "desc": desc, "action": action, "dialogue": dialogue, "sfx": "", "bgm": "",
            "start_prompt": "", "end_prompt": "", "video_prompt": "", "seed": 123456789,
            "start_image": "", "end_image": "", "video": "", "status": "pending",
        })
    return {"characters": chars, "scenes": scenes, "shots": shots}


def _st_llm_cfg():
    try:
        st = load_settings()
    except Exception:
        st = {}
    llm = st.get("llm") if isinstance(st.get("llm"), dict) else {}
    base = _st_str(llm.get("base_url"), 300).rstrip("/")
    model = _st_str(llm.get("model"), 100)
    if not (base and model):
        return None
    return {"base_url": base, "api_key": _st_str(llm.get("api_key"), 300), "model": model}


def _st_llm_breakdown(cfg, text, count, duration):
    sys_p = ("你是短剧/漫剧分镜师。把用户给的小说/剧本拆解为角色表、场景表和分镜表，只输出一个 JSON 对象，不要任何解释或代码块标记。\n"
             "JSON 结构：{\"characters\":[{\"name\":\"\",\"desc_cn\":\"中文外观+身份特征\",\"desc_en\":\"英文外观 tags\"}],"
             "\"scenes\":[{\"name\":\"\",\"desc_cn\":\"\"}],"
             "\"shots\":[{\"scene\":\"场景名\",\"characters\":[\"角色名\"],\"shot_size\":\"特写|近景|中景|全景\","
             "\"camera\":\"固定镜头|缓慢推近|轻微横移|缓慢拉远\",\"duration\":5,\"desc\":\"画面描述\","
             "\"action\":\"一句话动作（首帧起势→尾帧收势）\",\"dialogue\":[{\"who\":\"角色名\",\"text\":\"台词\",\"emotion\":\"情绪\"}]}]}\n"
             "要求：镜头数约 %d 个；每个镜头只放一个主要动作；单镜台词不超过 12 个字；desc 写清人物在做什么、在哪、景别；"
             "action 写成可在首尾帧里表现的动作；没有台词就给空数组。" % count)
    user = "画风：%s；每镜时长：%d 秒。\n剧本/小说：\n%s" % ("夜明动漫" if cfg.get("style_hint") == "anime" else "动漫/写实按原设定", duration, text[:12000])
    url = cfg["base_url"] + "/chat/completions"
    payload = {"model": cfg["model"], "temperature": 0.4,
               "messages": [{"role": "system", "content": sys_p}, {"role": "user", "content": user}]}
    hdr = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        hdr["Authorization"] = "Bearer " + cfg["api_key"]
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=hdr, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    content = (((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    content = re.sub(r"^```[a-zA-Z]*\s*", "", content)
    content = re.sub(r"\s*```$", "", content).strip()
    a, b = content.find("{"), content.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("模型没有返回 JSON")
    frag = json.loads(content[a:b + 1])
    # 补全 id / 关联
    chars = []
    for i, c in enumerate(frag.get("characters") or []):
        if isinstance(c, dict) and _st_str(c.get("name")):
            chars.append({"id": "c%d" % (len(chars) + 1), "name": _st_str(c.get("name"), 40),
                          "desc_cn": _st_str(c.get("desc_cn"), 500), "desc_en": _st_str(c.get("desc_en"), 500),
                          "seed": 123456789 + i * 10007, "voice": "", "three_view": {"sheet": "", "front": "", "side": "", "back": ""},
                          "face_ref": ""})
    if not chars:
        raise ValueError("模型没有给出角色")
    name2id = {c["name"]: c["id"] for c in chars}
    scenes = []
    for s in frag.get("scenes") or []:
        if isinstance(s, dict) and _st_str(s.get("name")):
            scenes.append({"id": "s%d" % (len(scenes) + 1), "name": _st_str(s.get("name"), 40),
                           "desc_cn": _st_str(s.get("desc_cn"), 400), "desc_en": _st_str(s.get("desc_en"), 400), "refs": []})
    if not scenes:
        scenes.append({"id": "s1", "name": "主场景", "desc_cn": "", "desc_en": "", "refs": []})
    shots = []
    for s in frag.get("shots") or []:
        if not isinstance(s, dict):
            continue
        sid = ""
        for sc in scenes:
            if sc["name"] == _st_str(s.get("scene"), 40):
                sid = sc["id"]
                break
        dl = []
        for d in s.get("dialogue") or []:
            if isinstance(d, dict) and _st_str(d.get("text")):
                w = name2id.get(_st_str(d.get("who"), 40), "")
                dl.append({"who": w, "text": _st_str(d.get("text"), 200), "emotion": _st_str(d.get("emotion"), 30)})
        chs = []
        for cn in s.get("characters") or []:
            cid = name2id.get(_st_str(cn, 40))
            if cid and cid not in chs:
                chs.append(cid)
        for d in dl:
            if d["who"] and d["who"] not in chs:
                chs.append(d["who"])
        dur = _st_int(s.get("duration"), duration)
        dur = 3 if dur < 3 else (10 if dur > 10 else dur)
        shots.append({
            "id": "sh%02d" % (len(shots) + 1), "no": len(shots) + 1, "scene_id": sid or scenes[0]["id"],
            "characters": chs, "shot_size": _st_str(s.get("shot_size"), 16) or "中景",
            "camera": _st_str(s.get("camera"), 24) or "固定镜头", "duration": dur,
            "desc": _st_str(s.get("desc"), 300), "action": _st_str(s.get("action"), 160) or _st_str(s.get("desc"), 80),
            "dialogue": dl, "sfx": "", "bgm": "", "start_prompt": "", "end_prompt": "", "video_prompt": "",
            "seed": 123456789, "start_image": "", "end_image": "", "video": "", "status": "pending",
        })
    if not shots:
        raise ValueError("模型没有给出分镜")
    return {"characters": chars, "scenes": scenes, "shots": shots}


_ST_ASSET_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")


def st_asset_path(name):
    n = os.path.basename(str(name or ""))
    if not n or not _ST_ASSET_RE.match(n):
        return ""
    return os.path.join(PROJECTS_ASSET_DIR, n)


def st_asset_save(filename, data_b64):
    """保存导入的三视图 / 设定图到 projects/assets/，返回引用 story_asset:<文件名>"""
    raw = str(data_b64 or "")
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw)
    except Exception:
        raise ValueError("图片数据不合法")
    if not data:
        raise ValueError("图片为空")
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("图片过大（>20MB），请压缩后再导入")
    ext = os.path.splitext(str(filename or ""))[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        ext = ".png"
    name = "%s_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6], ext)
    os.makedirs(PROJECTS_ASSET_DIR, exist_ok=True)
    with open(os.path.join(PROJECTS_ASSET_DIR, name), "wb") as f:
        f.write(data)
    return "story_asset:" + name


def _st_skill_doc_path():
    return os.path.join(HERE, "docs", "长视频分镜Skill.md")


def _st_import_template():
    """外部 AI 生成分镜时参照的 JSON 模板（也用于「⬇ 格式模板」下载）"""
    return {
        "format": "comfy-panel-story/v1",
        "title": "示例 · 雨夜重逢",
        "style": "anime",
        "ratio": "9:16",
        "synopsis": "一句话梗概（整部 / 本章）",
        "cast": [
            {"slot": "male_lead", "name": "陈默"},
            {"slot": "female_lead", "name": "林夏"},
            {"slot": "extra_m_a", "name": "伞店老板"},
        ],
        "chapters": [
            {
                "title": "第一章 雨夜重逢",
                "synopsis": "本章梗概：雨夜天台，林夏等来了撑伞的陈默。",
                "scenes": [
                    {"name": "天台 · 雨夜", "desc_cn": "城市高楼天台，霓虹在雨幕中晕开，栏杆被雨打湿",
                     "desc_en": "city rooftop at rainy night, neon lights blurring in the rain, wet railing"}
                ],
                "shots": [
                    {"scene": "天台 · 雨夜", "characters": ["female_lead"], "shot_size": "中景", "camera": "固定镜头",
                     "duration": 5, "desc": "雨夜天台，林夏独自站在栏杆边，风吹动她的黑色长发",
                     "action": "林夏独自站在栏杆边，低头抱臂，风吹起长发",
                     "dialogue": [], "emotion": "", "sfx": "雨声", "bgm": "低沉钢琴"},
                    {"scene": "天台 · 雨夜", "characters": ["female_lead", "male_lead"], "shot_size": "近景", "camera": "缓慢推近",
                     "duration": 5, "desc": "林夏回过头，陈默撑着黑伞站在她身后，两人隔着雨幕对视",
                     "action": "林夏缓缓回头，与撑着黑伞的陈默对视",
                     "dialogue": [{"who": "male_lead", "text": "对不起，我来晚了。", "emotion": "低沉"}],
                     "sfx": "雨声渐大", "bgm": "钢琴渐强"}
                ]
            },
            {
                "title": "第二章 咖啡店",
                "synopsis": "两人躲进街角咖啡店。",
                "scenes": [
                    {"name": "街角咖啡店", "desc_cn": "暖黄灯光的街角咖啡店，玻璃窗上全是雨痕",
                     "desc_en": "cozy corner cafe, warm yellow lights, raindrops on the glass window"}
                ],
                "shots": [
                    {"scene": "街角咖啡店", "characters": ["female_lead", "male_lead"], "shot_size": "中景", "camera": "缓慢横移",
                     "duration": 5, "desc": "咖啡店窗边，两人面对面坐着，窗外雨还在下",
                     "action": "陈默把一杯热咖啡推到林夏面前",
                     "dialogue": [{"who": "female_lead", "text": "你终于来了。", "emotion": "平静"}]}
                ]
            }
        ]
    }


def story_import_project(body):
    """导入外部生成的 JSON 分镜（/api/project/import）。支持 cast 为对象映射（{"男主":"陈默"}）或数组。"""
    body = body if isinstance(body, dict) else {}
    data = body.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data.lstrip("\ufeff"))
        except Exception as ex:
            return {"ok": False, "error": "JSON 解析失败：" + str(ex)[:160]}
    if not isinstance(data, dict):
        return {"ok": False, "error": "导入内容必须是一个 JSON 对象（参考「⬇ 格式模板」）"}
    if isinstance(data.get("project"), dict):
        data = data["project"]
    d = json.loads(json.dumps(data, ensure_ascii=False))   # 深拷贝，避免改到入参
    lib = st_char_library_load()
    lib_index = {s["id"]: s for s in lib}
    label2id = {}
    for s in lib:
        label2id[s["label"]] = s["id"]; label2id[s["id"]] = s["id"]
    notes = []

    # cast 也允许写成映射对象：{"男主": "陈默", "女主": "林夏"}
    if isinstance(d.get("cast"), dict):
        arr = []
        for kk, vv in d["cast"].items():
            slot = label2id.get(str(kk).strip()) or _st_safe_id(kk)
            if not slot:
                continue
            if isinstance(vv, dict):
                e = dict(vv); e["slot"] = slot
            else:
                e = {"slot": slot, "name": _st_str(vv, 40)}
            arr.append(e)
        d["cast"] = arr

    if isinstance(d.get("cast"), list):
        fixed, used = [], set()
        for e in d["cast"]:
            if isinstance(e, str):
                e = {"name": e.strip()}
            if not isinstance(e, dict):
                continue
            e = dict(e)
            slot = _st_safe_id(e.get("slot"))
            if not slot:
                slot = label2id.get(str(e.get("slot_label") or e.get("label") or "").strip(), "")
            if slot:
                used.add(slot)
            e["slot"] = slot
            fixed.append(e)
        for e in fixed:
            if not e.get("slot"):
                g = _st_guess_gender(e.get("name"), e.get("desc_cn"))
                slot = _st_pick_slot(lib_index, g, used) or ("x_" + uuid.uuid4().hex[:5])
                used.add(slot); e["slot"] = slot
                if e.get("name"):
                    notes.append("角色「%s」没指定槽位，已映射到「%s」" % (e["name"], (lib_index.get(slot) or {}).get("label", slot)))
        d["cast"] = fixed

    # 顶层直接给 scenes/shots 也当成第 1 章；支持单章 {"chapter": {...}}
    if not isinstance(d.get("chapters"), list) or not d.get("chapters"):
        if isinstance(d.get("chapter"), dict):
            d["chapters"] = [d["chapter"]]
        elif any(k in d for k in ("shots", "scenes")):
            d["chapters"] = [{"title": d.get("chapter_title") or "第1章", "synopsis": d.get("synopsis") or "",
                              "scenes": d.get("scenes") or [], "shots": d.get("shots") or []}]
    if not isinstance(d.get("chapters"), list):
        return {"ok": False, "error": "缺少 chapters：至少给一章，每章里有 scenes 和 shots"}
    for ch in d["chapters"]:
        if not isinstance(ch, dict):
            continue
        scenes = ch.get("scenes") if isinstance(ch.get("scenes"), list) else []
        for j, sc in enumerate(scenes):
            if isinstance(sc, dict) and not sc.get("id"):
                sc["id"] = "s%d" % (j + 1)
        name2sid = {str(sc.get("name") or "").strip(): sc.get("id") for sc in scenes if isinstance(sc, dict) and sc.get("name")}
        for s in ch.get("shots") or []:
            if isinstance(s, dict) and not s.get("scene_id"):
                sn = str(s.get("scene") or "").strip()
                if sn and sn in name2sid:
                    s["scene_id"] = name2sid[sn]
    if not any((isinstance(ch, dict) and ch.get("shots")) for ch in d["chapters"]):
        return {"ok": False, "error": "chapters 里没有任何 shots（分镜镜头）"}

    d["id"] = _st_safe_id(body.get("overwrite_id")) or ""
    if not d.get("title"):
        d["title"] = _st_str(os.path.splitext(str(body.get("filename") or ""))[0], 60) or "导入项目"
    d.pop("format", None)
    p = story_save_project(d)
    return {"ok": True, "project": p, "notes": notes}


def story_breakdown(body):
    body = body if isinstance(body, dict) else {}
    text = _st_str(body.get("text"), 30000)
    if len(text) < 8:
        return {"ok": False, "error": "请先粘贴至少一两句话的小说/剧本内容"}
    style = body.get("style") if body.get("style") in ST_STYLES else "anime"
    count = max(1, min(40, _st_int(body.get("count"), 8)))
    duration = _st_int(body.get("duration"), 5)
    duration = 3 if duration < 3 else (10 if duration > 10 else duration)
    engine, warn, frag = "rule", "", None
    cfg = _st_llm_cfg()
    if cfg:
        try:
            cfg = dict(cfg)
            cfg["style_hint"] = style
            frag = _st_llm_breakdown(cfg, text, count, duration)
            engine = "llm"
        except Exception as ex:
            warn = "大模型拆解失败，已改用本地规则粗拆：" + str(ex)[:140]
            frag = None
    if frag is None:
        try:
            frag = _st_rule_breakdown(text, count, duration)
        except Exception as ex:
            return {"ok": False, "error": str(ex)[:300]}
    # 拆出来的角色名 → 默认槽位（男主/女主/男二/女二/路人…），镜头 / 台词引用改写成槽位 id
    lib = st_char_library_load()
    lib_index = {s["id"]: s for s in lib}
    used, id2slot, cast = set(), {}, []
    for c in frag["characters"]:
        g = _st_guess_gender(c.get("name"), c.get("desc_cn"))
        slot = _st_pick_slot(lib_index, g, used) or ("x_" + uuid.uuid4().hex[:5])
        used.add(slot); id2slot[c["id"]] = slot
        # 只映射名字；外观沿用角色库里该槽位的默认描述（不在拆解时写入单独覆盖）
        e = _st_new_cast(slot, c.get("name"))
        e["voice"] = _st_str(c.get("voice"), 60)
        cast.append(e)
    for s in frag["shots"]:
        s["characters"] = [id2slot.get(x, x) for x in s.get("characters") or []]
        for d in s.get("dialogue") or []:
            d["who"] = id2slot.get(d.get("who"), "")
    return {"ok": True, "engine": engine, "warn": warn, "style": style,
            "cast": cast, "characters": frag["characters"], "scenes": frag["scenes"], "shots": frag["shots"]}


# ============================================================================
# 长视频生成队列（角色三视图 / 镜头首尾帧 / 镜头 5s 视频）
# 后台单线程串行：一张张提交 ComfyUI（显存只够 1 并发），前端轮询 /api/story/queue 看进度
# ============================================================================
ST_Q = []
ST_Q_LOCK = threading.Lock()
ST_Q_COND = threading.Condition(ST_Q_LOCK)
ST_Q_WORKER = [None]
ST_Q_SEQ = [0]
ST_Q_HIST_FILE = os.path.join(PROJECTS_DIR, "queue_history.json")   # 队列持久化：面板重启后仍能看到已完成结果（可预览/下载）
ST_Q_HIST_MAX = 60                                                 # 最多保留最近 N 条已结束记录
ST_VIDEO_EXTS = VIDEO_EXTS

_ST_TV_STYLE_PROMPT = {
    "anime": {
        # 画质基准对齐 _imgflf_anime2_start.png：夜明 V4 + 28步 + cfg6 + euler_ancestral/normal + 1024 + 无 LoRA。
        # 之前加细节控 LoRA(1.0→0.35)、堆砌 pastel/vivid/official art、IPAdapter 高权重都是画风跑偏/丑化的根源。
        "recipe": "yoake_anime", "ref_recipe": "face_ref_anime", "steps": 28, "cfg": 6.0, "lora": 0.0,
        "front_size": (1024, 1024), "sheet_size": (1344, 896), "view_size": (1024, 1024),
        "ref_steps": 28, "ref_cfg": 6.0, "ref_weight": 0.35,
        "front": ("masterpiece, best quality, newest, absurdres, very aesthetic, anime, detailed illustration, "
                  "1 character, solo, full body, standing, front view, facing viewer, straight posture, arms at sides, "
                  "looking at viewer, clean white background, {desc}, same color palette, detailed eyes"),
        "front_neg": ("lowres, bad anatomy, bad hands, extra fingers, fewer digits, extra limbs, worst quality, low quality, normal quality, "
                      "jpeg artifacts, watermark, text, signature, username, blurry, cropped, out of frame, close-up, complex background, "
                      "multiple people, deformed, deformed face, leaning forward, tilted head, "
                      "split image, inset, panel, multiple views, duplicate, extra person"),
        "neg": ("lowres, bad anatomy, bad hands, extra fingers, fewer digits, extra limbs, worst quality, low quality, normal quality, "
                "jpeg artifacts, watermark, text, signature, username, blurry, cropped, complex background, deformed, deformed face"),
        "neg_single": ("lowres, bad anatomy, bad hands, extra fingers, fewer digits, extra limbs, worst quality, low quality, normal quality, "
                       "jpeg artifacts, watermark, text, signature, username, blurry, cropped, out of frame, complex background, deformed, deformed face, "
                       "multiple people, two characters, duplicate, extra person, second figure, split image, panel, inset, multiple views"),
        "sheet": ("masterpiece, best quality, newest, absurdres, very aesthetic, anime, detailed illustration, "
                  "character reference sheet, character turnaround, three views, front view, side view, back view, full body, standing, "
                  "clean white background, same character as reference, same outfit, {desc}, same color palette"),
        "side": ("masterpiece, best quality, newest, absurdres, very aesthetic, anime, detailed illustration, "
                 "1 character, solo, full body, standing, side view, profile, facing left, clean white background, "
                 "same character as reference, same outfit, {desc}, same color palette"),
        "back": ("masterpiece, best quality, newest, absurdres, very aesthetic, anime, detailed illustration, "
                 "1 character, solo, full body, standing, back view, from behind, facing away from viewer, back of head, back of hair, "
                 "outfit seen from behind, arms at sides, symmetrical, clean white background, "
                 "same character as reference, same outfit, {desc}, same color palette"),
    },
    "real": {
        "recipe": "sd15_quick", "ref_recipe": "face_ref_real", "steps": 25, "cfg": 7.0,
        "front_size": (512, 768), "sheet_size": (768, 512), "view_size": (512, 768),
        "ref_steps": 25, "ref_cfg": 6.5, "ref_weight": 0.82,
        "front": ("masterpiece, best quality, photorealistic, raw photo, 1 character, solo, full body, standing, front view, facing viewer, straight posture, arms at sides, "
                  "looking at viewer, white background, studio lighting, 85mm lens, {desc}, sharp focus, detailed skin texture"),
        "front_neg": ("lowres, bad anatomy, bad hands, extra fingers, extra limbs, worst quality, low quality, jpeg artifacts, "
                      "watermark, text, signature, cropped, out of frame, close-up, complex background, multiple people, deformed, cartoon, anime, "
                      "split image, inset, panel, multiple views, duplicate, extra person"),
        "neg": ("lowres, bad anatomy, bad hands, extra fingers, extra limbs, worst quality, low quality, jpeg artifacts, "
                "watermark, text, signature, cropped, complex background, deformed, cartoon, anime, multiple views of different characters"),
        "neg_single": ("lowres, bad anatomy, bad hands, extra fingers, extra limbs, worst quality, low quality, jpeg artifacts, "
                       "watermark, text, signature, cropped, out of frame, complex background, deformed, cartoon, anime, "
                       "multiple people, two characters, duplicate, extra person, second figure, split image, panel, inset, multiple views"),
        "sheet": ("masterpiece, best quality, photorealistic, raw photo, character reference sheet, character turnaround, three views, front view, side view, back view, full body, standing, "
                  "white background, studio lighting, same person as reference, same outfit, {desc}, sharp focus, detailed skin texture"),
        "side": ("masterpiece, best quality, photorealistic, raw photo, 1 character, solo, full body, standing, side view, profile, facing left, white background, studio lighting, "
                 "same person as reference, same outfit, {desc}, sharp focus, detailed skin texture"),
        "back": ("masterpiece, best quality, photorealistic, raw photo, 1 character, solo, full body, standing, back view, from behind, showing back of head and outfit, white background, studio lighting, "
                 "same person as reference, same outfit, {desc}, sharp focus, detailed skin texture"),
    },
}


def _st_now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def st_q_public(t):
    return {k: t.get(k) for k in ("id", "kind", "status", "label", "scope", "slot", "project_id", "chapter_id",
                                  "shot_id", "shot_no", "progress", "message", "error", "created", "started",
                                  "finished", "result")}


def _st_friendly_err(msg):
    """把 ComfyUI 报错翻译成能直接操作的提示（缺模型/组件时告诉去哪装什么）。"""
    m = str(msg or "")
    low = m.lower()
    if "ipadapter model not found" in low:
        m += " → 缺少 IPAdapter 人脸模型：到「模型下载」页安装 ip-adapter-plus-face_sdxl_vit-h.safetensors（夜明 SDXL）/ ip-adapter-plus-face_sd15.safetensors（真人 SD1.5），装好后重新入队即可"
    elif "ipadapter" in low and "not found" in low:
        m += " → 缺少 IPAdapter 相关模型：到「模型下载」页补齐 ipadapter / clip_vision 后重试"
    elif "no module named" in low or "cannot import" in low or "node " in low and "not found" in low:
        m += " → 可能缺少自定义节点组件：到工作流页面点「⬇ 下载安装」"
    return m[:600]


def st_q_list():
    with ST_Q_LOCK:
        return [st_q_public(t) for t in ST_Q]


def _st_q_dump():
    """把队列写入磁盘（调用方需持有 ST_Q_LOCK）。排队中的任务会保留以便重启后继续；已完成记录保留最近 ST_Q_HIST_MAX 条。"""
    try:
        os.makedirs(PROJECTS_DIR, exist_ok=True)
        active = [t for t in ST_Q if t.get("status") in ("queued", "running")]
        fin = [t for t in ST_Q if t.get("status") not in ("queued", "running")][-ST_Q_HIST_MAX:]
        rows = []
        for t in active + fin:
            r = st_q_public(t)
            if t.get("_key"):
                r["key"] = t.get("_key")
            rows.append(r)
        tmp = ST_Q_HIST_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"saved": _st_now(), "tasks": rows}, f, ensure_ascii=False)
        os.replace(tmp, ST_Q_HIST_FILE)
    except Exception:
        pass


def st_q_load():
    """面板启动时恢复队列：排队中的继续排队；上次运行中被重启打断的任务标记为失败（可重新入队）。"""
    try:
        with open(ST_Q_HIST_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return
    rows = d.get("tasks") if isinstance(d, dict) else d
    if not isinstance(rows, list):
        return
    mx = 0
    with ST_Q_LOCK:
        ST_Q[:] = []
        for r in rows:
            if not isinstance(r, dict) or not r.get("id"):
                continue
            t = {k: r.get(k) for k in ("id", "kind", "status", "label", "scope", "slot", "project_id", "chapter_id",
                                       "shot_id", "shot_no", "progress", "message", "error", "created", "started",
                                       "finished", "result")}
            if not isinstance(t.get("result"), dict):
                t["result"] = {}
            t["_key"] = str(r.get("key") or "")
            if t.get("status") == "running":
                t["status"] = "error"; t["message"] = "已中断"
                t["error"] = "面板重启时任务被中断，请重新加入队列"
                t["finished"] = t.get("finished") or _st_now()
            elif t.get("status") == "queued":
                t["message"] = t.get("message") or "排队中"
            m = re.match(r"sq(\d+)_", str(t.get("id") or ""))
            if m:
                mx = max(mx, int(m.group(1)))
            ST_Q.append(t)
        ST_Q_SEQ[0] = max(ST_Q_SEQ[0], mx)


def st_q_clear_done():
    """清掉队列里已结束（完成 / 失败 / 取消）的记录；不影响排队中 / 运行中的任务，也不删除生成结果文件。"""
    with ST_Q_LOCK:
        before = len(ST_Q)
        ST_Q[:] = [t for t in ST_Q if t.get("status") in ("queued", "running")]
        removed = before - len(ST_Q)
        _st_q_dump()
    return {"ok": True, "removed": removed, "queue": st_q_summary()}


def st_q_summary():
    tasks = st_q_list()
    return {"ok": True, "tasks": tasks,
            "running": sum(1 for t in tasks if t["status"] == "running"),
            "queued": sum(1 for t in tasks if t["status"] == "queued"),
            "done": sum(1 for t in tasks if t["status"] == "done"),
            "error": sum(1 for t in tasks if t["status"] == "error"),
            "cancelled": sum(1 for t in tasks if t["status"] == "cancelled")}


def st_q_add(kind, label, key="", **fields):
    with ST_Q_LOCK:
        if key:
            for t in ST_Q:
                if t.get("_key") == key and t.get("status") in ("queued", "running"):
                    return None
        ST_Q_SEQ[0] += 1
        t = {"id": "sq%04d_%s" % (ST_Q_SEQ[0], uuid.uuid4().hex[:4]), "kind": kind, "label": label,
             "status": "queued", "progress": 0, "message": "排队中", "error": "",
             "created": _st_now(), "started": "", "finished": "", "result": {}, "_key": key}
        t.update(fields)
        ST_Q.append(t)
        _st_q_dump()
    st_q_kick()
    return t


def st_q_clear():
    n = 0
    with ST_Q_LOCK:
        for t in ST_Q:
            if t["status"] == "queued":
                t["status"] = "cancelled"; t["finished"] = _st_now(); t["message"] = "已取消"; n += 1
        _st_q_dump()
    return {"ok": True, "cancelled": n, "queue": st_q_summary()}


def _st_err_retryable(ex):
    """判断是不是可重试的网络抖动（连不上 / 502 / 连接被重置 / 超时）。"""
    m = str(ex or "")
    low = m.lower()
    for kw in ("10054", "10060", "10061", "connection aborted", "connection reset", "connectionrefused",
               "remotedisconnected", "bad gateway", "502", "503", "504", "timed out", "timeout",
               "connection refused", "urlopen error", "temporarily unavailable", "getaddrinfo",
               "winerror 100", "connectionerror", "newconnectionerror", "max retries exceeded"):
        if kw in low:
            return True
    return isinstance(ex, (ConnectionError, TimeoutError))


def _st_q_worker():
    while True:
        task = None
        with ST_Q_COND:
            while True:
                task = next((t for t in ST_Q if t["status"] == "queued"), None)
                if task:
                    task["status"] = "running"; task["started"] = _st_now()
                    task["message"] = "开始执行"; task["progress"] = 0
                    break
                ST_Q_COND.wait(5)
        attempt = 0
        while True:
            try:
                res = _st_q_execute(task)
                with ST_Q_LOCK:
                    task["status"] = "done"; task["finished"] = _st_now(); task["progress"] = 100
                    task["message"] = "完成"; task["result"] = res or {}; task["error"] = ""
                    _st_q_dump()
                break
            except Exception as ex:
                # 远程 ComfyUI 链路抖动（502 / 连接被重置 / 超时）：自动退避重试，别把整条队列打断
                if attempt < 4 and _st_err_retryable(ex):
                    attempt += 1
                    wait = 6 * attempt
                    with ST_Q_LOCK:
                        task["message"] = "网络抖动，%d 秒后重试（%d/4）" % (wait, attempt)
                        task["error"] = ""
                    for _ in range(wait):
                        time.sleep(1)
                else:
                    with ST_Q_LOCK:
                        task["status"] = "error"; task["finished"] = _st_now()
                        task["error"] = _st_friendly_err(ex)[:600]; task["message"] = "失败"
                        _st_q_dump()
                    break
        # 只保留最近 ST_Q_HIST_MAX+10 条已结束的历史（内存）
        with ST_Q_LOCK:
            hist = [t for t in ST_Q if t["status"] not in ("queued", "running")]
            if len(hist) > ST_Q_HIST_MAX + 10:
                drop = set(id(t) for t in hist[:-(ST_Q_HIST_MAX + 10)])
                ST_Q[:] = [t for t in ST_Q if id(t) not in drop]
                _st_q_dump()


def _st_q_ensure_worker():
    w = ST_Q_WORKER[0]
    if w and w.is_alive():
        return
    th = threading.Thread(target=_st_q_worker, name="story-queue", daemon=True)
    ST_Q_WORKER[0] = th
    th.start()


def st_q_kick():
    _st_q_ensure_worker()
    with ST_Q_COND:
        ST_Q_COND.notify_all()


def _st_outputs_from_entry(entry):
    outs, seen = [], set()

    def add(fn, sub, kind=""):
        if not fn:
            return
        is_vid = kind == "video" or str(fn).lower().endswith(ST_VIDEO_EXTS)
        key = (sub or "") + "/" + str(fn)
        if key in seen:
            return
        seen.add(key)
        outs.append({"kind": "video" if is_vid else "image", "name": fn, "sub": sub or "",
                     "url": remote_output_url(fn, sub or "", "output")})

    for o in ((entry or {}).get("outputs") or {}).values():
        if not isinstance(o, dict):
            continue
        for im in (o.get("images") or []):
            if isinstance(im, dict):
                add(im.get("filename"), im.get("subfolder", ""),
                    "video" if (im.get("animated") or im.get("is_video")) else "image")
        for k in ("videos", "gifs"):
            for vd in (o.get(k) or []):
                if isinstance(vd, dict):
                    add(vd.get("filename"), vd.get("subfolder", ""), "video" if k == "videos" else "")
    return outs


def _st_submit_and_wait(api, task=None, timeout=900, phase=""):
    """提交一批 API 到 ComfyUI 并等它跑完，返回输出列表（同时把进度写回队列任务）。"""
    for _nid, _e in api.items():
        if not (isinstance(_e, dict) and isinstance(_e.get("inputs"), dict)):
            continue
        for _sk in ("seed", "noise_seed"):
            if _sk not in _e["inputs"]:
                continue
            _raw = _e["inputs"][_sk]
            try:
                _rand = float(str(_raw).strip()) < 0
            except Exception:
                _rand = False
            if _rand:
                _e["inputs"][_sk] = random.randint(0, 2**32 - 1)
    ensure_ws()
    r = comfy_post("/prompt", {"prompt": api, "client_id": CLIENT_ID}, 30)
    pid = r.get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI 未返回 prompt_id")
    with PROGRESS_LOCK:
        NODE_TYPES[pid] = {str(k): v.get("class_type", "") for k, v in api.items() if isinstance(v, dict)}
        PROGRESS[pid] = {"state": "queued", "value": 0, "max": 0, "pct": 0, "node": "", "node_label": "排队中",
                         "started_at": time.time(), "updated_at": time.time(), "error": None}
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1.5)
        entry = {}
        try:
            hist = comfy_get("/history/" + urllib.parse.quote(pid), 6)
            entry = (hist or {}).get(pid) or {}
        except Exception:
            entry = {}
        with PROGRESS_LOCK:
            pe = dict(PROGRESS.get(pid) or {})
        if task is not None:
            with ST_Q_LOCK:
                task["progress"] = int(pe.get("pct") or 0)
                lbl = pe.get("node_label") or ""
                task["message"] = (phase + (lbl or "生成中"))[:80]
        if not entry and pe.get("state") in ("error", "interrupted"):
            raise RuntimeError("ComfyUI 执行失败：" + str(pe.get("error") or pe.get("state"))[:400])
        if entry:
            st = (entry.get("status") or {})
            if st.get("status_str") in ("error", "interrupted") or pe.get("state") in ("error", "interrupted"):
                parts = []
                for m in (st.get("messages") or []):
                    if isinstance(m, list) and len(m) >= 2 and m[0] in ("execution_error", "execution_interrupted"):
                        d = m[1] if isinstance(m[1], dict) else {}
                        nt = str(d.get("node_type") or d.get("node_id") or "")
                        ex_msg = str(d.get("exception_message") or d.get("exception_type") or m[0])
                        parts.append((("节点 " + nt + "：") if nt else "") + ex_msg[:300])
                raise RuntimeError("ComfyUI 执行失败：" + ("；".join(parts)[:400] if parts
                                                       else str(pe.get("error") or st.get("message") or st.get("status_str"))[:400]))
            outs = _st_outputs_from_entry(entry)
            if outs:
                return outs
            if st.get("completed") or st.get("status_str") == "success" or pe.get("state") == "done":
                raise RuntimeError("ComfyUI 已完成但没有找到输出文件")
    raise TimeoutError("等待 ComfyUI 生成超时（%d 秒）" % int(timeout))


def _st_ref_bytes(ref):
    """把素材引用（story_asset:/api/view?.../远程文件名）读成 (bytes, 扩展名)。"""
    v = str(ref or "").strip()
    if not v:
        raise RuntimeError("空素材引用")
    if v.startswith("story_asset:"):
        fp = st_asset_path(v.split(":", 1)[1])
        if not fp or not os.path.isfile(fp):
            raise RuntimeError("素材文件不存在：" + v)
        return open(fp, "rb").read(), (os.path.splitext(fp)[1] or ".png").lower()
    ext = ".png"
    if v.startswith("/api/view?"):
        q = v.split("?", 1)[1]
        qs = urllib.parse.parse_qs(q)
        ext = (os.path.splitext((qs.get("filename") or [""])[0])[1] or ".png").lower()
    elif v.startswith("/file/output/"):
        rel = urllib.parse.unquote(v[len("/file/output/"):])
        q = urllib.parse.urlencode({"filename": os.path.basename(rel), "subfolder": os.path.dirname(rel), "type": "output"})
        ext = (os.path.splitext(rel)[1] or ".png").lower()
    elif v.startswith("http://") or v.startswith("https://"):
        with urllib.request.urlopen(urllib.request.Request(v, headers={"User-Agent": "comfy-panel"}), timeout=60) as r:
            return r.read(), ".png"
    else:
        clean = v.replace(" [output]", "").strip()
        q = urllib.parse.urlencode({"filename": os.path.basename(clean), "subfolder": os.path.dirname(clean), "type": "output"})
        ext = (os.path.splitext(clean)[1] or ".png").lower()
    req = urllib.request.Request(COMFY + "/view?" + q, headers={"User-Agent": "comfy-panel"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.read(), ext


def _st_output_bytes(out):
    url = str((out or {}).get("url") or "")
    name = str((out or {}).get("name") or "")
    if url.startswith("/api/view?"):
        q = url.split("?", 1)[1]
        qs = urllib.parse.parse_qs(q)
        fn = (qs.get("filename") or [name])[0]
        full = COMFY + "/view?" + q
    elif url.startswith("/file/output/"):
        rel = urllib.parse.unquote(url[len("/file/output/"):])
        fn = rel
        full = COMFY + "/view?" + urllib.parse.urlencode({"filename": os.path.basename(rel), "subfolder": os.path.dirname(rel), "type": "output"})
    else:
        clean = name.replace(" [output]", "")
        fn = clean
        full = COMFY + "/view?" + urllib.parse.urlencode({"filename": os.path.basename(clean), "subfolder": os.path.dirname(clean), "type": "output"})
    req = urllib.request.Request(full, headers={"User-Agent": "comfy-panel"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
    ext = (os.path.splitext(fn)[1] or ".png").lower()
    return data, ext


def _st_asset_save_bytes(data, ext=".png"):
    if not data:
        raise RuntimeError("生成结果为空（0 字节）")
    ext = str(ext or "").lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov"):
        ext = ".png"
    os.makedirs(PROJECTS_ASSET_DIR, exist_ok=True)
    name = "%s_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6], ext)
    with open(os.path.join(PROJECTS_ASSET_DIR, name), "wb") as f:
        f.write(data)
    return "story_asset:" + name


def _st_upload_ref(ref, prefix="st"):
    """把一份素材引用上传到当前 ComfyUI 的 input 目录，返回文件名（给 LoadImage 用）。"""
    data, ext = _st_ref_bytes(ref)
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        ext = ".png"
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", str(prefix or "st"))[:48] or "st"
    fn = "%s_%s%s" % (safe, uuid.uuid4().hex[:6], ext)
    upload_image_to_remote(fn, data)
    return fn


def _st_desc_en_of(desc_cn, desc_en):
    en = _st_str(desc_en, 600)
    if en and not re.search(r"[\u4e00-\u9fff]", en):
        return en
    cn = _st_str(desc_cn, 600)
    if not cn:
        return en
    try:
        tr = translate_text(cn, "en")
        if tr and not re.search(r"[\u4e00-\u9fff]", tr):
            return tr
    except Exception:
        pass
    return en or cn


# 性别锚定：动漫/写实底模都明显偏女性，纯靠中文描述机翻（"美少年/清冷/薄唇/身材纤细…"）
# 很容易被画成女生，所以按槽位性别在提示词最前面强制加 1boy / 1girl，并在负向里排除异性特征
_ST_GENDER_ANCHOR = {
    ("anime", "m"): "((1boy:1.35), (male focus:1.25), (solo male:1.2), bishounen, handsome young man, short messy hair, (flat chest:1.15), broad shoulders, male clothes, ",
    ("anime", "f"): "1girl, female focus, solo female, ",
    ("real", "m"): "1boy, male, man, masculine, male focus, solo male, flat chest, male clothes, ",
    ("real", "f"): "1girl, female, woman, female focus, solo female, ",
}
_ST_GENDER_NEG = {
    "m": "1girl, female, woman, girl, breasts, feminine, makeup, lipstick, dress, skirt, high heels, cleavage, long hair, wide hips, thick thighs, split image, inset, panel, multiple views",
    "f": "1boy, male, man, beard, muscular",
}


def _st_char_gender(ctx):
    """判定角色性别：优先槽位/项目里的 gender 字段，其次从描述里推断（m/f/空）。"""
    for src in (ctx.get("cast") or {}, ctx.get("lib") or {}):
        g = str(src.get("gender") or "").strip().lower()
        if g in ("m", "male", "man", "boy", "男", "男性", "男生", "1boy"):
            return "m"
        if g in ("f", "female", "woman", "girl", "女", "女性", "女生", "1girl"):
            return "f"
    txt = ((ctx.get("desc_cn") or "") + " " + (ctx.get("desc_en") or "")).lower()
    m_score = sum(1 for k in ("男生", "男孩", "男子", "少年", "男人", "男性", "大叔", "先生", "父亲", "哥哥", "弟弟", "少爷", "公子") if k in txt)
    m_score += len(re.findall(r"\b(1boy|boy|boys|male|man|men|gentleman|father|brother|uncle|husband|guy|young master)\b", txt))
    f_score = sum(1 for k in ("女生", "女孩", "女子", "少女", "女人", "女性", "阿姨", "母亲", "姐姐", "妹妹", "小姐", "姑娘") if k in txt)
    f_score += len(re.findall(r"\b(1girl|girl|girls|female|woman|women|lady|ladies|wife|mother|sister|aunt)\b", txt))
    if m_score > f_score:
        return "m"
    if f_score > m_score:
        return "f"
    return ""


def _st_fix_gender_en(en, gender):
    """机翻常把描述后半段的「身材高挑纤细」翻成 She is tall… → 按性别统一代词。"""
    if not en:
        return en
    if gender == "m":
        en = re.sub(r"\bShe\b", "He", en)
        en = re.sub(r"\bshe\b", "he", en)
        en = re.sub(r"\bherself\b", "himself", en)
        en = re.sub(r"\bHerself\b", "Himself", en)
        en = re.sub(r"\bhers\b", "his", en)
        en = re.sub(r"\bHer\b", "His", en)
        en = re.sub(r"\bher\b", "his", en)
    elif gender == "f":
        en = re.sub(r"\bHe\b", "She", en)
        en = re.sub(r"\bhe\b", "she", en)
        en = re.sub(r"\bhimself\b", "herself", en)
        en = re.sub(r"\bhis\b", "her", en)
        en = re.sub(r"\bHis\b", "Her", en)
    return en


def _st_char_prompt_fields(style, field, desc_en, gender, seed):
    """拼出角色单张图的工作流字段（文生图 front / IPAdapter 参考图 sheet·side·back）。"""
    sp = _ST_TV_STYLE_PROMPT[style]
    anchor = _ST_GENDER_ANCHOR.get((style, gender), "")
    gneg = _ST_GENDER_NEG.get(gender, "")
    neg = (sp["neg_single"] if field in ("side", "back") else (sp["front_neg"] if field == "front" else sp["neg"]))
    if gneg:
        neg = neg + ", " + gneg
    prompt = (anchor + sp[field].format(desc=desc_en)) if anchor else sp[field].format(desc=desc_en)
    if field == "front":
        return {"prompt": prompt, "negative": neg, "seed": seed, "steps": sp["steps"], "cfg": sp["cfg"],
                "width": sp["front_size"][0], "height": sp["front_size"][1]}
    size = sp["sheet_size"] if field == "sheet" else sp["view_size"]
    return {"prompt": prompt, "negative": neg, "seed": seed, "steps": sp["ref_steps"], "cfg": sp["ref_cfg"],
            "ip_weight": sp["ref_weight"], "width": size[0], "height": size[1]}


def _st_force_anime_sampler(api, style, sp):
    """角色出图统一采样器：动漫用 euler_ancestral + normal（上色更柔和细腻，实测比 euler 画质好）；
    写实保持模板默认。模板可能来自 wf_cache（旧副本），所以这里直接改 API，不依赖模板文件。"""
    if style != "anime" or not isinstance(api, dict):
        return
    for e in api.values():
        if isinstance(e, dict) and isinstance(e.get("inputs"), dict) and e.get("class_type") in ("KSampler", "KSamplerAdvanced"):
            if "sampler_name" in e["inputs"]:
                e["inputs"]["sampler_name"] = sp.get("sampler", "euler_ancestral")
            if "scheduler" in e["inputs"]:
                e["inputs"]["scheduler"] = sp.get("scheduler", "normal")


def _st_char_ctx(scope, slot, project_id=""):
    slot = _st_safe_id(slot)
    lib = next((s for s in st_char_library_load() if s["id"] == slot), None) or {}
    cast = None
    if scope == "cast" and project_id:
        proj = story_load_project(project_id)
        if proj:
            cast = next((c for c in (proj.get("cast") or []) if c.get("slot") == slot), None)
    desc_cn = (cast or {}).get("desc_cn") or lib.get("desc_cn") or ""
    desc_en = (cast or {}).get("desc_en") or lib.get("desc_en") or ""
    seed = (cast or {}).get("seed") or lib.get("seed") or 123456789
    label = (cast or {}).get("name") or lib.get("label") or slot
    try:
        seed = int(seed)
    except Exception:
        seed = 123456789
    model = (cast or {}).get("model") or lib.get("model") or "anime"
    model = "real" if model == "real" else "anime"
    ref_mode = (cast or {}).get("ref_mode") or lib.get("ref_mode") or "ip"
    ref_mode = "text" if ref_mode == "text" else "ip"
    return {"slot": slot, "desc_cn": desc_cn, "desc_en": desc_en, "seed": seed, "label": label,
            "model": model, "ref_mode": ref_mode, "cast": cast or {}, "lib": lib}


def _st_char_store_tv(scope, slot, key, ref, project_id=""):
    slot = _st_safe_id(slot)
    if scope == "cast" and project_id:
        p = story_load_project(project_id)
        if not p:
            raise RuntimeError("项目不存在")
        c = next((x for x in (p.get("cast") or []) if x.get("slot") == slot), None)
        if not c:
            raise RuntimeError("项目里没有这个角色槽位：" + slot)
        c.setdefault("three_view", {})[key] = ref
        story_save_project(p, replace=True)
    else:
        slots = st_char_library_load()
        s = next((x for x in slots if x["id"] == slot), None)
        if not s:
            raise RuntimeError("角色库里没有这个槽位：" + slot)
        s.setdefault("three_view", {})[key] = ref
        st_char_library_save(slots, replace=True)


def _st_find_shot(p, shot_id, chapter_id=""):
    chs = (p or {}).get("chapters") or []
    if chapter_id:
        for ch in chs:
            if ch.get("id") == chapter_id:
                for s in (ch.get("shots") or []):
                    if s.get("id") == shot_id:
                        return ch, s
    for ch in chs:
        for s in (ch.get("shots") or []):
            if s.get("id") == shot_id:
                return ch, s
    return None, None


def _st_char_ref_for_shot(p, shot):
    slots = shot.get("characters") or []
    cast = {c.get("slot"): c for c in (p.get("cast") or [])}
    lib = {s["id"]: s for s in st_char_library_load()}

    def ref_of(slot, key):
        c = cast.get(slot) or {}
        l = lib.get(slot) or {}
        return ((c.get("three_view") or {}).get(key) or (l.get("three_view") or {}).get(key) or "")

    for slot in slots:
        for key in ("front", "sheet"):
            r = ref_of(slot, key)
            if r:
                return slot, r
    for slot in cast:
        for key in ("front", "sheet"):
            r = ref_of(slot, key)
            if r:
                return slot, r
    return "", ""


def _st_q_execute(task):
    kind = task.get("kind")
    if kind in ("char_img", "char_sheet"):
        return _st_q_do_char_img(task)
    if kind == "frames":
        return _st_q_do_frames(task)
    if kind == "video":
        return _st_q_do_video(task)
    raise RuntimeError("未知任务类型：" + str(kind))


def _st_char_store_front_try(scope, slot, ref, pid=""):
    """正面全身照「抽卡」：新图追加到候选列表（最多 8 张），不直接覆盖已确认的正面。"""
    slot = _st_safe_id(slot)
    if scope == "cast" and pid:
        p = story_load_project(pid)
        if not p:
            raise RuntimeError("项目不存在")
        c = next((x for x in (p.get("cast") or []) if x.get("slot") == slot), None)
        if not c:
            raise RuntimeError("项目里没有这个角色槽位：" + slot)
        lst = [x for x in (c.get("front_try") or []) if x != ref] + [ref]
        c["front_try"] = lst[-8:]
        story_save_project(p, replace=True)
    else:
        slots = st_char_library_load()
        sl = next((x for x in slots if x["id"] == slot), None)
        if not sl:
            raise RuntimeError("角色库里没有这个槽位：" + slot)
        lst = [x for x in (sl.get("front_try") or []) if x != ref] + [ref]
        sl["front_try"] = lst[-8:]
        st_char_library_save(slots, replace=True)


def _st_char_front_ref(scope, slot, pid=""):
    """取角色已确认的正面全身照（本项目覆盖优先，其次角色库）"""
    ctx = _st_char_ctx(scope, slot, pid)
    for src in (ctx.get("cast") or {}, ctx.get("lib") or {}):
        r = ((src.get("three_view") or {}).get("front") or "")
        if r:
            return r
    return ""


def _st_q_do_char_img(task):
    """角色单张图：front=正面全身照（文生图抽卡，进候选列表）；sheet/side/back=以已确认正面为参考的 IPAdapter 生成。"""
    scope = task.get("scope") or "lib"
    slot = task.get("slot")
    pid = task.get("project_id") or ""
    field = str(task.get("field") or "front").lower()
    if field not in ("front", "sheet", "side", "back"):
        field = "front"
    ctx = _st_char_ctx(scope, slot, pid)
    name = ctx.get("label") or slot
    style = "real" if (ctx.get("model") or "anime") == "real" else "anime"
    if task.get("style") in ("anime", "real"):
        style = task["style"]
    desc_en = _st_desc_en_of(ctx.get("desc_cn"), ctx.get("desc_en"))
    if not desc_en:
        raise RuntimeError("角色「%s」还没有外观描述，请先在角色配置里填写" % name)
    gender = _st_char_gender(ctx)
    desc_en = _st_fix_gender_en(desc_en, gender)
    sp = _ST_TV_STYLE_PROMPT[style]
    try:
        seed = int(task.get("seed") or 0)
    except Exception:
        seed = 0
    if seed <= 0:
        seed = random.randint(1, 2 ** 31 - 7)

    if field == "front":
        task["message"] = "生成正面全身照（抽卡）…"
        fields = _st_char_prompt_fields(style, field, desc_en, gender, seed)
        if sp.get("lora") is not None:
            fields["lora"] = sp["lora"]
        r = generate_workflow(sp["recipe"], fields)
        if r.get("error"):
            raise RuntimeError("构造正面全身照工作流失败：" + str(r["error"])[:200])
        _st_force_anime_sampler(r.get("api"), style, sp)
        outs = _st_submit_and_wait(r["api"], task, timeout=900, phase="正面全身照 ")
        data, ext = _st_output_bytes(outs[0])
        ref = _st_asset_save_bytes(data, ext)
        _st_char_store_front_try(scope, slot, ref, pid)
        return {"ref": ref, "field": "front", "slot": slot, "scope": scope, "model": style, "seed": seed,
                "url": "/api/story/asset?name=" + urllib.parse.quote(ref.split(":", 1)[1])}

    # 三视图 / 侧面 / 背面：默认以已确认的正面全身照为参考（IPAdapter）；
    # ref_mode=text 时改走纯文生图（无 IPAdapter）：参考图若是近景/高调亮图，IPAdapter 会把色彩和画风带偏（过曝彩边），
    # 此时用同模型纯文生图反而干净、风格稳定。
    if ctx.get("ref_mode") == "text":
        task["message"] = "文生图生成 %s…" % ("三视图" if field == "sheet" else field)
        fields = _st_char_prompt_fields(style, field, desc_en, gender, seed)
        fields.pop("ip_weight", None)
        if sp.get("lora") is not None:
            fields["lora"] = sp["lora"]
        r = generate_workflow(sp["recipe"], fields)
        if r.get("error"):
            raise RuntimeError("构造角色出图工作流失败：" + str(r["error"])[:200])
    else:
        front_ref = _st_char_front_ref(scope, slot, pid)
        if not front_ref:
            raise RuntimeError("角色「%s」还没有确认的正面全身照：请先抽卡正面全身照并点「✔ 确认」" % name)
        task["message"] = "上传已确认的正面全身照…"
        up = _st_upload_ref(front_ref, "st_%s_%s_front" % (pid or "lib", slot))
        fields = _st_char_prompt_fields(style, field, desc_en, gender, seed)
        fields["ref_image"] = up
        r = generate_workflow(sp["ref_recipe"], fields)
        if r.get("error"):
            raise RuntimeError("构造角色参考图工作流失败：" + str(r["error"])[:200])
    _st_force_anime_sampler(r.get("api"), style, sp)
    outs = _st_submit_and_wait(r["api"], task, timeout=900, phase=("三视图 " if field == "sheet" else (field + " ")))
    data, ext = _st_output_bytes(outs[0])
    ref = _st_asset_save_bytes(data, ext)
    _st_char_store_tv(scope, slot, field, ref, pid)
    return {"ref": ref, "field": field, "slot": slot, "scope": scope, "model": style, "seed": seed,
            "url": "/api/story/asset?name=" + urllib.parse.quote(ref.split(":", 1)[1])}


def _st_q_do_frames(task):
    """镜头首尾帧：用角色正面定妆照（没有就用三视图）当原型，图生首尾帧两段式。"""
    pid = task.get("project_id") or ""
    shot_id = task.get("shot_id") or ""
    p = story_load_project(pid)
    if not p:
        raise RuntimeError("项目不存在")
    ch, shot = _st_find_shot(p, shot_id, task.get("chapter_id") or "")
    if not shot:
        raise RuntimeError("镜头不存在：" + str(shot_id))
    no = shot.get("no") or 0
    slot, ref = _st_char_ref_for_shot(p, shot)
    if not ref:
        raise RuntimeError("镜头 #%02d 的角色还没有三视图/正面定妆图，请先在角色配置里生成三视图" % no)
    style = "real" if p.get("style") == "real" else "anime"
    recipe = "img_flf_pair_real" if style == "real" else "img_flf_pair"
    task["message"] = "上传角色参考图…"
    up = _st_upload_ref(ref, "st_%s_%s" % (pid, slot))
    action = _st_str(shot.get("action"), 200) or _st_str(shot.get("desc"), 200) or "人物自然地缓缓转头"
    w, h = (512, 768) if style == "real" else (768, 768)
    fields = {"recipe": recipe, "prompt": action, "image": up, "seed": shot.get("seed") or 123456789,
              "width": w, "height": h}
    task["message"] = "生成首尾帧（首帧→尾帧，约 1 分钟）…"
    task["progress"] = 0
    r = img_flf_pair_generate({"recipe": recipe, "fields": fields, "mode": "both"})
    if not r.get("ok"):
        raise RuntimeError(str(r.get("error") or "首尾帧生成失败")[:400])
    sout, eout = r.get("start"), r.get("end")
    if not sout or not eout:
        raise RuntimeError("首尾帧没有返回图片")
    task["message"] = "保存首尾帧…"
    sdata, sext = _st_output_bytes(sout)
    sref = _st_asset_save_bytes(sdata, sext)
    edata, eext = _st_output_bytes(eout)
    eref = _st_asset_save_bytes(edata, eext)
    p2 = story_load_project(pid) or p
    _, shot2 = _st_find_shot(p2, shot_id, task.get("chapter_id") or "")
    if shot2:
        shot2["start_image"] = sref
        shot2["end_image"] = eref
        shot2["status"] = "video_ready" if shot2.get("video") else "frames_ready"
        story_save_project(p2, replace=True)
    return {"start_image": sref, "end_image": eref,
            "start_url": "/api/story/asset?name=" + urllib.parse.quote(sref.split(":", 1)[1]),
            "end_url": "/api/story/asset?name=" + urllib.parse.quote(eref.split(":", 1)[1])}


def _st_q_do_video(task):
    """镜头 5s 视频：首尾帧上传到 ComfyUI input → wf_14b_flf（Wan2.2 14B 双专家 4 步）→ 视频存 assets。"""
    pid = task.get("project_id") or ""
    shot_id = task.get("shot_id") or ""
    p = story_load_project(pid)
    if not p:
        raise RuntimeError("项目不存在")
    ch, shot = _st_find_shot(p, shot_id, task.get("chapter_id") or "")
    if not shot:
        raise RuntimeError("镜头不存在：" + str(shot_id))
    no = shot.get("no") or 0
    sref = _st_str(shot.get("start_image"), 300)
    eref = _st_str(shot.get("end_image"), 300)
    if not (sref and eref):
        raise RuntimeError("镜头 #%02d 还没有首尾帧，请先生成首尾帧" % no)
    style = "real" if p.get("style") == "real" else "anime"
    task["message"] = "上传首尾帧…"
    ups = _st_upload_ref(sref, "st_%s_%s_s" % (pid, shot_id))
    upe = _st_upload_ref(eref, "st_%s_%s_e" % (pid, shot_id))
    prompt = _st_str(shot.get("video_prompt"), 600)
    if not prompt:
        parts = []
        desc = _st_str(shot.get("desc"), 300)
        act = _st_str(shot.get("action"), 200)
        if desc:
            parts.append(desc)
        if act and act != desc:
            parts.append(act)
        cam = _st_str(shot.get("camera"), 24)
        if cam:
            parts.append("固定镜头" if cam == "固定镜头" else ("镜头" + cam))
        parts.append("人物动作自然连贯，保持角色面部五官、发型与服装一致")
        parts.append("二次元动漫风格，电影级光影" if style == "anime" else "写实电影质感，自然光影")
        prompt = "，".join(parts)
    ratio = p.get("ratio") or "9:16"
    if ratio == "16:9":
        w, h = 832, 480
    elif ratio == "9:16":
        w, h = 480, 832
    else:
        w, h = 640, 640
    fields = {"start_image": ups, "end_image": upe, "prompt": prompt,
              "negative": "色调艳丽，过曝，静态，细节模糊，字幕，最差质量，低质量，畸形，换脸，多余的手指",
              "seed": 20261228 + no, "steps": 4, "cfg": 1, "width": w, "height": h, "length": 81}
    task["message"] = "构造视频工作流…"
    r = generate_workflow("wf_14b_flf", fields)
    if r.get("error"):
        raise RuntimeError("构造视频工作流失败：" + str(r["error"])[:200])
    task["message"] = "提交视频任务…"
    outs = _st_submit_and_wait(r["api"], task, timeout=3600, phase="视频 ")
    vout = next((o for o in outs if o.get("kind") == "video"), None) or outs[0]
    data, ext = _st_output_bytes(vout)
    if ext not in (".mp4", ".webm", ".mov"):
        ext = ".mp4"
    vref = _st_asset_save_bytes(data, ext)
    p2 = story_load_project(pid) or p
    _, shot2 = _st_find_shot(p2, shot_id, task.get("chapter_id") or "")
    if shot2:
        shot2["video"] = vref
        shot2["status"] = "video_ready"
        story_save_project(p2, replace=True)
    return {"video": vref, "url": "/api/story/asset?name=" + urllib.parse.quote(vref.split(":", 1)[1])}


# ---------------------------- 入队接口（前端按钮调用） ---------------------------
_ST_CHAR_IMG_FIELDS = {"front": "正面全身照", "sheet": "三视图", "side": "侧面", "back": "背面"}


def story_enqueue_char_sheet(body):
    """入队角色单张图：{scope:'lib'|'cast', slot 或 slots:[...], field:'front'|'sheet'|'side'|'back', project_id}"""
    body = body or {}
    scope = "cast" if str(body.get("scope") or "").lower() == "cast" else "lib"
    pid = _st_safe_id(body.get("project_id"))
    field = str(body.get("field") or "front").lower()
    if field not in _ST_CHAR_IMG_FIELDS:
        field = "front"
    slots = body.get("slots")
    if isinstance(slots, str):
        slots = [slots]
    if not slots and body.get("slot"):
        slots = [body.get("slot")]
    slots = [_st_safe_id(x) for x in (slots or []) if _st_safe_id(x)]
    if not slots:
        raise ValueError("没有指定角色槽位")
    if scope == "cast" and not story_load_project(pid):
        raise ValueError("项目不存在，请先保存项目")
    style_ov = body.get("style") or body.get("model")
    style_ov = style_ov if style_ov in ("anime", "real") else ""
    added = []
    for s in slots:
        ctx = _st_char_ctx(scope, s, pid if scope == "cast" else "")
        if not ctx.get("label") and not ctx.get("lib") and not ctx.get("cast"):
            continue
        if scope == "cast":
            p = story_load_project(pid)
            if not any(c.get("slot") == s for c in (p.get("cast") or [])):
                continue
        if field != "front" and not _st_char_front_ref(scope, s, pid if scope == "cast" else ""):
            continue
        lb = ctx.get("label") or s
        label = _ST_CHAR_IMG_FIELDS[field] + " · " + lb + ("（抽卡）" if field == "front" else "")
        t = st_q_add("char_img", label, key="charimg:%s:%s:%s:%s" % (scope, pid if scope == "cast" else "", s, field),
                     scope=scope, slot=s, field=field, project_id=(pid if scope == "cast" else ""),
                     style=(style_ov or ctx.get("model") or "anime"), seed=random.randint(1, 2 ** 31 - 7))
        if t:
            added.append(t["id"])
    return {"ok": True, "added": len(added), "ids": added, "field": field, "queue": st_q_summary()}


def story_enqueue_fill_char_assets(body=None):
    """一键抽取空白角色资源：扫全部槽位——
    没确认正面的：没有候选就入队「正面全身照抽卡」（已有候选待确认的跳过并提示）；
    已有确认正面的：把缺的三视图 / 侧面 / 背面全部入队（串行，一张张生成）。"""
    body = body or {}
    scope = "cast" if str(body.get("scope") or "").lower() == "cast" else "lib"
    pid = _st_safe_id(body.get("project_id"))
    fields_want = ("sheet", "side", "back")
    items = []
    if scope == "cast":
        p = story_load_project(pid)
        if not p:
            raise ValueError("项目不存在，请先保存项目")
        lib = {s["id"]: s for s in st_char_library_load()}
        for c in (p.get("cast") or []):
            sid = _st_safe_id(c.get("slot"))
            if not sid:
                continue
            lb = lib.get(sid) or dict(c)
            tv = dict(lb.get("three_view") or {})
            for k, v in (c.get("three_view") or {}).items():
                if v:
                    tv[k] = v
            tryls = list(lb.get("front_try") or [])
            for x in (c.get("front_try") or []):
                if x not in tryls:
                    tryls.append(x)
            items.append((sid, _st_char_ctx("cast", sid, pid), tv, tryls))
    else:
        for s in st_char_library_load():
            sid = _st_safe_id(s.get("id"))
            if not sid:
                continue
            items.append((sid, _st_char_ctx("lib", sid), dict(s.get("three_view") or {}), list(s.get("front_try") or [])))
    added, waiting, complete = [], [], []
    def _add(sid, ctx, field):
        lb = ctx.get("label") or sid
        label = _ST_CHAR_IMG_FIELDS[field] + " · " + lb + ("（抽卡）" if field == "front" else "")
        t = st_q_add("char_img", label, key="charimg:%s:%s:%s:%s" % (scope, pid if scope == "cast" else "", sid, field),
                     scope=scope, slot=sid, field=field, project_id=(pid if scope == "cast" else ""),
                     style=(ctx.get("model") or "anime"), seed=random.randint(1, 2 ** 31 - 7))
        if t:
            added.append(t["id"])
    # 第一轮：先给还没确认正面、也没有候选的角色抽卡正面
    for sid, ctx, tv, tryls in items:
        if not tv.get("front"):
            if tryls:
                waiting.append(ctx.get("label") or sid)
            else:
                _add(sid, ctx, "front")
    # 第二轮：已有确认正面的，把缺的视图依次入队
    for sid, ctx, tv, tryls in items:
        if not tv.get("front"):
            continue
        todo = [f for f in fields_want if not tv.get(f)]
        if not todo:
            complete.append(ctx.get("label") or sid)
            continue
        for f in todo:
            _add(sid, ctx, f)
    return {"ok": True, "added": len(added), "ids": added, "waiting_confirm": waiting,
            "complete": complete, "queue": st_q_summary()}


def _st_enq_shot_tasks(pid, chapter_id, shot_ids, kinds, force=False):
    """镜头入队；默认连「已完成」也去重，避免重复点「生成本章全部」时反复重跑。
    单镜头显式重做时传 force=True（仍去重排队中/运行中）。"""
    pid = _st_safe_id(pid)
    p = story_load_project(pid)
    if not p:
        raise ValueError("项目不存在，请先保存项目")
    chs = p.get("chapters") or []
    if chapter_id:
        chs = [c for c in chs if c.get("id") == chapter_id] or chs
    want = set(_st_safe_id(x) for x in (shot_ids or []) if _st_safe_id(x)) if shot_ids else None
    dup_status = ("queued", "running") if force else ("queued", "running", "done")
    def _exists(key):
        with ST_Q_LOCK:
            return any(t.get("_key") == key and t.get("status") in dup_status for t in ST_Q)
    added = []
    skipped = 0
    seen = set()
    for ch in chs:
        for s in (ch.get("shots") or []):
            sid = s.get("id") or ""
            if want is not None and sid not in want:
                continue
            if sid in seen:
                continue
            seen.add(sid)
            no = s.get("no") or 0
            if "frames" in kinds:
                key = "frames:%s:%s" % (pid, sid)
                if _exists(key):
                    skipped += 1
                else:
                    t = st_q_add("frames", "镜头 #%02d 首尾帧" % no, key=key, project_id=pid,
                                 chapter_id=ch.get("id") or "", shot_id=sid, shot_no=no)
                    if t: added.append(t["id"])
                    else: skipped += 1
            if "video" in kinds:
                key = "video:%s:%s" % (pid, sid)
                if _exists(key):
                    skipped += 1
                else:
                    t = st_q_add("video", "镜头 #%02d 5s 视频" % no, key=key, project_id=pid,
                                 chapter_id=ch.get("id") or "", shot_id=sid, shot_no=no)
                    if t: added.append(t["id"])
                    else: skipped += 1
    return {"ok": True, "added": len(added), "skipped": skipped, "ids": added, "queue": st_q_summary()}


def story_enqueue_shots(body):
    body = body or {}
    pid = body.get("project_id")
    chapter_id = _st_safe_id(body.get("chapter_id"))
    shot_ids = body.get("shot_ids") or []
    mode = str(body.get("mode") or "frames").lower()
    if mode == "all":
        kinds = ["frames", "video"]
    elif mode == "videos":
        kinds = ["video"]
    elif mode == "frames":
        kinds = ["frames"]
    else:
        raise ValueError("mode 只支持 frames / videos / all")
    if isinstance(body.get("slot_type"), str) and body.get("slot_type") == "video":
        kinds = ["video"]
    return _st_enq_shot_tasks(pid, chapter_id, shot_ids, kinds, force=bool(body.get("force")))


def _media_cache_path(fn, sub, typ):
    """远端输出在本机的缓存文件路径（按 filename/subfolder/type 的 md5 命名，保留扩展名）。"""
    ext = os.path.splitext(str(fn))[1].lower()
    if not re.match(r"^\.[a-z0-9]{1,6}$", ext or ""):
        ext = ".bin"
    key = hashlib.md5(("%s|%s|%s" % (fn, sub or "", typ or "output")).encode("utf-8")).hexdigest()
    return os.path.join(MEDIA_CACHE_DIR, key + ext)


def _media_cache_prune(max_bytes=1024 * 1024 * 1024, keep_bytes=768 * 1024 * 1024):
    """缓存总量超过 1GB 时按修改时间从旧到新清理到 768MB 以内。"""
    try:
        files, total = [], 0
        for n in os.listdir(MEDIA_CACHE_DIR):
            p = os.path.join(MEDIA_CACHE_DIR, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if os.path.isfile(p):
                files.append((st.st_mtime, st.st_size, p)); total += st.st_size
        if total <= max_bytes:
            return
        files.sort()
        for _mt, sz, p in files:
            try:
                os.remove(p)
            except OSError:
                pass
            total -= sz
            if total <= keep_bytes:
                break
    except Exception:
        pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[panel] " + (fmt % args) + "\n")

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if not getattr(self, "head_only", False): self.wfile.write(body)

    def _proxy_remote(self, method, path, query="", body=None):
        """远程 ComfyUI 模式：把下载/安装相关请求转发给服务器面板。
        返回 True 表示已处理（已写出响应）；False 表示不代理，走本地逻辑。"""
        try:
            base = remote_panel_url()
        except Exception:
            base = ""
        if not base: return False
        target = base + path + (("?" + query) if query else "")
        try:
            data = json.dumps(body if body is not None else {}).encode("utf-8") if method == "POST" else None
            req = urllib.request.Request(target, data=data, method=method,
                                         headers={"Content-Type": "application/json", "User-Agent": "comfy-panel-proxy"})
            slow = path in ("/api/dl/parse", "/api/comp/install", "/api/dl/config")
            try:
                with urllib.request.urlopen(req, timeout=120 if slow else 25) as r:
                    raw = r.read().decode("utf-8", "replace"); code = r.status
            except urllib.error.HTTPError as he:
                raw = he.read().decode("utf-8", "replace"); code = he.code
            try:
                obj = json.loads(raw) if raw.strip() else {"ok": True}
            except Exception:
                obj = {"error": (raw[:300] or "服务器面板返回异常")}
            # 旧版服务器面板还没更新接口时给出明确提示
            if isinstance(obj, dict) and code == 404 and str(obj.get("error") or "").lower() in ("not found", ""):
                if path.startswith("/api/comp/"):
                    obj = {"ok": False, "error": "服务器上的面板还是旧版（没有组件下载安装接口）：请在服务器上执行一次 comfy-panel-deploy 更新服务器面板，之后就能直接在这里点下载安装了", "tasks": [], "installed": []}
                else:
                    obj = {"error": "服务器面板版本过旧（" + path + " 不存在），请执行 comfy-panel-deploy 更新服务器面板"}
                code = 200
            if isinstance(obj, dict):
                obj["_via"] = "server-panel"
                obj["_server_panel"] = base
            # 远程任务状态里有已完成或刚变化时，让本地模型清单重新同步一次
            if path == "/api/dl/state" and isinstance(obj, dict):
                try:
                    sig = "|".join(str(t.get("id")) + ":" + str(t.get("status")) for t in (obj.get("tasks") or [])[:8])
                    if sig != _REMOTE_PROXY_DONE.get("sig"):
                        _REMOTE_PROXY_DONE["sig"] = sig
                        _REMOTE_MODELS_SYNC["ts"] = 0.0
                        _COMBOS_CACHE["ts"] = 0.0
                except Exception:
                    pass
            self.send_json(obj, code if 100 <= code < 600 else 200)
            return True
        except Exception as ex:
            msg = "服务器面板（" + base + "）连接失败：" + str(ex)[:120]
            if path == "/api/dl/state":
                return False   # 回退本地 state，页面还能打开
            if path == "/api/comp/state":
                self.send_json({"ok": False, "error": msg, "tasks": [], "installed": []}, 200); return True
            self.send_json({"error": msg + "。下载/安装需要 ComfyUI 服务器上的面板在运行（http://<服务器>:8189），不会改走本机网络"}, 502)
            return True

    def send_file(self, path, cache_control="no-cache"):
        """发送文件：支持 Range（206/416）、ETag/Last-Modified 条件请求（304）与可配置的 Cache-Control。"""
        if not path or not os.path.isfile(path):
            self.send_json({"error": "文件不存在"}, 404); return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/"): ctype += "; charset=utf-8"
        try:
            stt = os.stat(path); size = stt.st_size; mtime = int(stt.st_mtime)
        except OSError:
            self.send_json({"error": "文件不存在"}, 404); return
        etag = '"%x-%x"' % (mtime, size)
        last_mod = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(mtime))
        rng = (self.headers.get("Range") or "").strip()
        if not rng:
            inm = (self.headers.get("If-None-Match") or "").strip()
            ims = (self.headers.get("If-Modified-Since") or "").strip()
            hit = False
            if inm:
                tags = [x.strip() for x in inm.split(",")]
                hit = (etag in tags) or ("*" in tags) or (("W/" + etag) in tags)
            elif ims:
                hit = (ims == last_mod)
            if hit:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Last-Modified", last_mod)
                self.send_header("Cache-Control", cache_control)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers(); return
        start, end, status = 0, max(0, size - 1), 200
        if rng.startswith("bytes=") and size > 0:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m and (m.group(1) or m.group(2)):
                try:
                    if m.group(1):
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else size - 1
                    else:
                        n = int(m.group(2))
                        start = max(0, size - n)
                        end = size - 1
                except ValueError:
                    start, end = 0, size - 1
                if start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.end_headers(); return
                end = min(end, size - 1)
                status = 206
                if start == 0 and end >= size - 1:
                    status = 200   # 整文件范围按 200 返回：浏览器才会把它当作完整资源缓存，避免 video 每次重新拉取
        length = max(0, end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache_control)
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", last_mod)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if getattr(self, "head_only", False): return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk: break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionError, OSError):
            pass

    def send_raw(self, body, ctype="application/octet-stream"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if not getattr(self, "head_only", False): self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def do_HEAD(self):
        # 健康探针 / 预览面板会发 HEAD，复用 GET 逻辑但只回响应头
        self.head_only = True
        try: self.do_GET()
        finally: self.head_only = False

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        qs = urllib.parse.parse_qs(u.query)
        try:
            # 远程 ComfyUI 模式：模型下载/组件安装的状态、推荐、配置请求交给服务器面板处理（走服务器网络）
            if path in ("/api/dl/state", "/api/dl/recommend", "/api/comp/state"):
                if self._proxy_remote("GET", path, u.query): return
            if path in ("/", "/index.html"):
                self.send_file(os.path.join(HERE, "index.html")); return
            if path == "/api/projects":
                self.send_json({"ok": True, "items": story_list_projects()}); return
            if path == "/api/project":
                pid = (qs.get("id") or [""])[0]
                pj = story_load_project(pid)
                if not pj:
                    self.send_json({"ok": False, "error": "项目不存在"}, 404); return
                self.send_json({"ok": True, "project": pj}); return
            if path == "/api/char_library":
                self.send_json({"ok": True, "slots": st_char_library_load()}); return
            if path == "/api/story/template":
                self.send_json(_st_import_template()); return
            if path == "/api/story/skill":
                fp = _st_skill_doc_path()
                if not os.path.isfile(fp):
                    self.send_json({"error": "缺少 docs/长视频分镜Skill.md"}, 404); return
                self.send_raw(open(fp, "rb").read(), "text/markdown; charset=utf-8"); return
            if path == "/api/story/queue":
                self.send_json(st_q_summary()); return
            if path == "/api/story/asset":
                fp = st_asset_path((qs.get("name") or [""])[0])
                if not fp or not os.path.isfile(fp):
                    self.send_json({"error": "文件不存在"}, 404); return
                self.send_file(fp, "public, max-age=31536000, immutable"); return
            if path == "/api/status":
                st = comfy_status()
                q = comfy_queue()
                st["queue"] = q
                if q.get("online"):
                    st["short"] += " · 队列 %d/%d" % (q["running_count"], q["pending_count"])
                    st["summary"] += "\n队列(运行/等待): %d / %d" % (q["running_count"], q["pending_count"])
                self.send_json(st); return
            if path == "/api/queue":
                self.send_json(comfy_queue()); return
            if path == "/api/bootstrap":
                status = comfy_status()
                q = comfy_queue()
                status["queue"] = q
                if q.get("online"):
                    status["short"] += " · 队列 %d/%d" % (q["running_count"], q["pending_count"])
                    status["summary"] += "\n队列(运行/等待): %d / %d" % (q["running_count"], q["pending_count"])
                cache = load_sync_cache() or {}
                self.send_json({
                    "status": status, "categories": CATEGORIES, "groups": effective_groups(),
                    "hidden_groups": load_hidden_groups(),
                    "recipes": all_recipes(), "models": current_models(),
                    # 所连 ComfyUI（可能是另一台服务器）上报的模型清单：仅用于提示「本机已有、远端未装 → 上传」
                    "comfy_models": (None if is_local_comfy() else ((load_sync_cache() or {}).get("models") or {})),
                    "local_models": None,
                    "model_aliases": model_alias_key_map(),
                    "inputs": list_inputs(),
                    "samples": build_samples(),
                    "workflows": sorted(iter_workflow_paths().keys()),
                    "combos": combos(),
                    "comfy": COMFY,
                    "comfy_url": COMFY,
                    "is_local": is_local_comfy(),
                    "synced_at": cache.get("synced_at"),
                    "sync_url": cache.get("comfy_url"),
                    "has_cache": bool(cache.get("models")),
                    "comfy_urls": load_url_book(),
                }); return
            if path == "/api/settings":
                c = load_sync_cache() or {}
                self.send_json({"comfy_url": COMFY, "synced_at": c.get("synced_at"),
                                "sync_url": c.get("comfy_url"), "has_cache": bool(c.get("models")),
                                "is_local": is_local_comfy(),
                                "comfy_urls": load_url_book(),
                                "device": (c.get("system") or {}).get("device")}); return
            if path == "/api/view":
                fn = qs.get("filename", [""])[0]; sub = qs.get("subfolder", [""])[0]; typ = qs.get("type", ["output"])[0]
                if not fn:
                    self.send_json({"error": "缺少 filename"}, 400); return
                # 本机 ComfyUI：直接读本地 output/input 并带缓存头；远程：首次从远端拉到本机 media_cache，之后直接走缓存
                if is_local_comfy() and typ in ("output", "input"):
                    base = OUTPUT_DIR if typ == "output" else INPUT_DIR
                    fp = safe_join(base, (sub.replace("\\", "/").strip("/") + "/" if sub else "") + fn)
                    if fp and os.path.isfile(fp):
                        self.send_file(fp, "public, max-age=86400")
                        return
                cpath = _media_cache_path(fn, sub, typ)
                if not (os.path.isfile(cpath) and os.path.getsize(cpath) > 0):
                    q = urllib.parse.urlencode({"filename": fn, "subfolder": sub, "type": typ})
                    req = urllib.request.Request(COMFY + "/view?" + q, headers={"User-Agent": "comfy-panel"})
                    try:
                        r = urllib.request.urlopen(req, timeout=60)
                    except urllib.error.HTTPError as ex:
                        self.send_json({"error": "ComfyUI 返回 " + str(ex.code)}, 404); return
                    except Exception as ex:
                        self.send_json({"error": "无法连接 ComfyUI：" + str(ex)}, 502); return
                    tmp = ""
                    try:
                        os.makedirs(MEDIA_CACHE_DIR, exist_ok=True)
                        tmp = "%s.%s.part" % (cpath, uuid.uuid4().hex[:6])
                        got = 0
                        with open(tmp, "wb") as f:
                            while True:
                                chunk = r.read(262144)
                                if not chunk: break
                                f.write(chunk); got += len(chunk)
                                if got > 1024 * 1024 * 1024:
                                    raise RuntimeError("媒体文件超过 1GB，不做缓存")
                        if got <= 0:
                            raise RuntimeError("远端返回空文件")
                        os.replace(tmp, cpath)
                        tmp = ""
                    except Exception as ex:
                        if tmp:
                            try: os.remove(tmp)
                            except Exception: pass
                        self.send_json({"error": "缓存远端媒体失败：" + str(ex)[:200]}, 502); return
                    finally:
                        try: r.close()
                        except Exception: pass
                    _media_cache_prune()
                self.send_file(cpath, "public, max-age=86400")
                return
            if path == "/api/dl/state":
                self.send_json(dl_state(light=bool(qs.get("light")))); return
            if path == "/api/dl/recommend":
                try:
                    self.send_json(dl_recommend(force=qs.get("refresh", [""])[0] == "1")); return
                except Exception as ex:
                    self.send_json({"error": "获取推荐列表失败：" + str(ex)}, 502); return
            if path == "/api/video_inputs":
                self.send_json({"inputs": list_video_inputs()}); return
            if path == "/api/inputs":
                self.send_json({"inputs": list_inputs()}); return
            if path.startswith("/api/workflow_json/"):
                name = urllib.parse.unquote(path[len("/api/workflow_json/"):])
                fp = wf_template_path(name)
                if not fp or not fp.endswith(".json"):
                    self.send_json({"error": "工作流不存在"}, 404); return
                try:
                    raw = open(fp, "rb").read()
                except Exception as ex:
                    self.send_json({"error": "读取工作流失败：" + str(ex)}, 500); return
                if not raw.strip():
                    self.send_json({"error": "工作流文件为空（文件名可能含非法字符），请在配置台重新点击「跳转对应流水线」生成"}, 422); return
                try:
                    wf_obj = json.loads(raw.decode("utf-8"))
                except Exception as ex:
                    self.send_json({"error": "工作流 JSON 解析失败：" + str(ex)}, 422); return
                if not (isinstance(wf_obj, dict) and isinstance(wf_obj.get("nodes"), list) and wf_obj.get("nodes")):
                    self.send_json({"error": "工作流不是界面格式（缺少 nodes），无法在 ComfyUI 前端打开"}, 422); return
                self.send_raw(raw, "application/json; charset=utf-8"); return
            if path == "/api/user_workflows":
                try:
                    d = list_config_workflows(force=bool(qs.get("refresh")))
                except Exception as ex:
                    d = {"workflows": [], "dirs": [], "errors": ["扫描失败：" + str(ex)], "remote": False}
                self.send_json(d); return
            if path == "/api/canvases":
                self.send_json({"ok": True, "items": load_canvases()}); return
            if path == "/api/workflow_deps":
                rid = (qs.get("recipe") or [""])[0]
                rec = next((r for r in all_recipes() if r.get("id") == rid), None)
                if not rec:
                    self.send_json({"ok": False, "error": "配方不存在", "missing_components": []}); return
                try:
                    types = recipe_node_types(rec)
                    comps = missing_components_for_nodes(types)
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex), "missing_components": []}); return
                self.send_json({"ok": True, "recipe": rid, "missing_components": comps, "node_types": types}); return
            if path == "/api/comp/state":
                try:
                    self.send_json(comp_install_status()); return
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 500); return
            if path == "/api/prompts":
                self.send_json(load_prompts()); return
            if path == "/api/history":
                try:
                    hd = json.load(open(HISTORY_FILE, encoding="utf-8"))
                    items = hd.get("items") if isinstance(hd, dict) else (hd if isinstance(hd, list) else [])
                except Exception:
                    items = []
                items = history_sorted(items if isinstance(items, list) else [])
                self.send_json({"items": items,
                                "cleared": bool(load_settings().get("history_cleared"))}); return
            if path == "/api/history/rebuild":
                limit = 150
                try: limit = int(qs.get("limit", ["150"])[0])
                except Exception: pass
                self.send_json({"items": rebuild_history_from_output(limit)}); return
            if path.startswith("/api/job/"):
                pid = path.split("/")[-1]
                try:
                    hist = comfy_get("/history/" + urllib.parse.quote(pid), 5)
                    entry = hist.get(pid, {})
                    outputs = []
                    _seen_out = set()
                    _vid_ext = VIDEO_EXTS
                    def _add_out(fn, sub, dkind):
                        if not fn: return
                        is_vid = dkind == "video" or str(fn).lower().endswith(_vid_ext)
                        key = (sub or "") + "/" + fn
                        if key in _seen_out: return
                        _seen_out.add(key)
                        outputs.append({"kind": "video" if is_vid else "image", "name": fn,
                                        "url": remote_output_url(fn, sub or "", "output")})
                    for o in entry.get("outputs", {}).values():
                        # 新版 SaveVideo（PreviewVideo）把视频放在 images 里（animated=True）；旧节点用 videos/gifs
                        for im in o.get("images", []) or []:
                            if isinstance(im, dict): _add_out(im.get("filename"), im.get("subfolder", ""), "image")
                        for k_v in ("videos", "gifs"):
                            for vd in o.get(k_v, []) or []:
                                if isinstance(vd, dict): _add_out(vd.get("filename"), vd.get("subfolder", ""), "video")
                    st = entry.get("status", {})
                    in_pending = in_running = False
                    try:
                        q = comfy_get("/queue", 3)
                        in_pending = any(pid in x for x in q.get("queue_pending", []) if isinstance(x, list))
                        in_running = any(pid in x for x in q.get("queue_running", []) if isinstance(x, list))
                    except Exception:
                        pass
                    job_err = None
                    if st.get("status_str") == "error":
                        _parts = []
                        for _m in (st.get("messages") or []):
                            if isinstance(_m, list) and len(_m) >= 2 and _m[0] in ("execution_error", "execution_interrupted"):
                                _d = _m[1] if isinstance(_m[1], dict) else {}
                                _nt = str(_d.get("node_type") or _d.get("node_id") or "")
                                _ex = str(_d.get("exception_message") or _d.get("exception_type") or _m[0])
                                _parts.append(("节点 " + _nt + "：" if _nt else "") + _ex[:400])
                        job_err = "；".join(_parts) if _parts else (st.get("message") or "ComfyUI 执行出错")
                    elif st.get("status_str") == "interrupted" or any(
                        isinstance(_m, list) and len(_m) >= 2 and _m[0] == "execution_interrupted"
                        for _m in (st.get("messages") or [])):
                        job_err = "任务已中断（手动清空队列或 ComfyUI 中断）"
                    self.send_json({"done": bool(entry), "status": st.get("status_str"),
                                    "error": job_err,
                                    "outputs": outputs,
                                    "in_queue": bool(in_pending or in_running),
                                    "progress": progress_of(pid, in_pending, in_running)})
                except Exception as ex:
                    self.send_json({"done": False, "error": str(ex)})
                return
            if path.startswith("/file/"):
                rest = path[len("/file/"):]
                if rest.startswith("sample/"):
                    sp = rest.split("/", 2)
                    if len(sp) == 3 and sp[1] in SAMPLE_BASE:
                        self.send_file(safe_join(SAMPLE_BASE[sp[1]], sp[2]), "public, max-age=86400"); return
                    self.send_json({"error": "bad sample path"}, 400); return
                parts = rest.split("/", 1)
                if len(parts) != 2:
                    self.send_json({"error": "bad path"}, 400); return
                kind, rel = parts
                base = {"model": dl_models_root(), "input": INPUT_DIR, "output": OUTPUT_DIR}.get(kind)
                if not base:
                    self.send_json({"error": "bad kind"}, 400); return
                self.send_file(safe_join(base, rel), "public, max-age=86400"); return
            self.send_json({"error": "not found"}, 404)
        except Exception as ex:
            self.send_json({"error": str(ex)}, 500)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        try:
            body = self.read_json()
            # 远程 ComfyUI 模式：下载/安装/任务控制等请求转发给服务器上的面板（走服务器网络与磁盘，不占本机流量）
            if path in ("/api/dl/parse", "/api/dl/start", "/api/dl/control", "/api/dl/find_model", "/api/dl/name_map",
                        "/api/dl/set_link", "/api/dl/config", "/api/dl/delete_model", "/api/dl/rename_model",
                        "/api/dl/reset_model_name", "/api/comp/install"):
                if self._proxy_remote("POST", path, "", body if isinstance(body, dict) else {}): return
            if path == "/api/project/save":
                try:
                    pj = story_save_project(body.get("project") if isinstance(body, dict) else {},
                                            replace=bool(isinstance(body, dict) and body.get("replace")))
                    self.send_json({"ok": True, "project": pj})
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/project/delete":
                self.send_json(story_delete_project(body.get("id") if isinstance(body, dict) else "")); return
            if path == "/api/char_library/save":
                try:
                    slots = st_char_library_save(body.get("slots") if isinstance(body, dict) else [],
                                                 replace=bool(isinstance(body, dict) and body.get("replace")))
                    self.send_json({"ok": True, "slots": slots})
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/char_library/reset":
                try:
                    sid = body.get("id") if isinstance(body, dict) else ""
                    self.send_json({"ok": True, "slots": st_char_library_reset(sid or "")})
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/story/asset":
                try:
                    ref = st_asset_save(body.get("filename") if isinstance(body, dict) else "",
                                        body.get("data") if isinstance(body, dict) else "")
                    self.send_json({"ok": True, "ref": ref, "url": "/api/story/asset?name=" + urllib.parse.quote(ref.split(":", 1)[1])})
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/story/char_fill":
                try:
                    self.send_json(story_enqueue_fill_char_assets(body if isinstance(body, dict) else {}))
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/story/char_sheet":
                try:
                    self.send_json(story_enqueue_char_sheet(body))
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/story/shot_frames" or path == "/api/story/shot_video" or path == "/api/story/run":
                try:
                    b2 = dict(body) if isinstance(body, dict) else {}
                    if path == "/api/story/shot_frames":
                        b2["mode"] = "frames"
                    elif path == "/api/story/shot_video":
                        b2["mode"] = "videos"
                    self.send_json(story_enqueue_shots(b2))
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/story/queue/clear":
                try:
                    self.send_json(st_q_clear())
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/story/queue/clear_done":
                try:
                    self.send_json(st_q_clear_done())
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:300]}, 400)
                return
            if path == "/api/project/import":
                try:
                    res = story_import_project(body)
                    self.send_json(res, 200 if res.get("ok") else 400)
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:400]}, 400)
                return
            if path == "/api/story/breakdown":
                try:
                    res = story_breakdown(body)
                    self.send_json(res, 200 if res.get("ok") else 400)
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:500]}, 400)
                return
            if path == "/api/queue/clear":
                try:
                    self.send_json(clear_comfy_queue())
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 500)
                return
            if path == "/api/history/clear":
                # 清空全部生成记录 + 真正删除服务器上的输出文件（同机清空 OUTPUT_DIR；远程经 SSH 清空远端 output 目录）
                try:
                    self.send_json(history_clear_all())
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 500)
                return
            if path == "/api/history/delete":
                try:
                    res = history_delete_records(body.get("ids"), body.get("records") if isinstance(body.get("records"), list) else None)
                    self.send_json(res, 200 if res.get("ok") else 404)
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 500)
                return
            if path == "/api/history":
                items = body.get("items")
                if not isinstance(items, list):
                    self.send_json({"error": "items 格式错误"}, 400); return
                tmp = HISTORY_FILE + ".tmp"
                # 统一按时间降序落盘，避免旧页面/合并逻辑把新记录追加到末尾导致「最近 N 条」漏掉新图
                json.dump({"items": history_sorted(items[:300])}, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                os.replace(tmp, HISTORY_FILE)
                # 重新有了非空记录（新增生成/手动恢复）：取消「已清空」标记
                if items:
                    try:
                        st = load_settings()
                        if st.get("history_cleared"):
                            st["history_cleared"] = False; save_settings(st)
                    except Exception:
                        pass
                self.send_json({"ok": True, "count": min(len(items), 300)}); return
            if path == "/api/groups/save":
                recipe = str(body.get("recipe") or "").strip()
                _fresh_req = bool(body.get("fresh"))
                if not recipe or not next((r for r in all_recipes() if r["id"] == recipe), None):
                    if _fresh_req:
                        recipe = ""  # 全新配置允许模板为空：按主模型自动匹配
                    else:
                        self.send_json({"error": "当前没有选中的有效配方，无法保存模型组"}, 400); return
                ov = body.get("overrides") if isinstance(body.get("overrides"), dict) else {}
                ov = {k: str(v) for k, v in ov.items() if k in ("main", "vae", "clip", "clip_vision") and v}
                dis = [str(x) for x in (body.get("disabled") or []) if x]
                rem = [str(x) for x in (body.get("removed") or []) if x]
                ext = [str(x) for x in (body.get("extra") or []) if x]
                snapshot = {"recipe": recipe, "overrides": ov, "disabled": dis, "removed": rem, "extra": ext}
                # ---- 全新配置：从空白开始，只包含用户选定的主模型 / 其他模型 / LoRA，不继承旧配置任何增删 ----
                if body.get("fresh"):
                    f_name = str(body.get("name") or "").strip()[:40] or "全新配置"
                    models_in = body.get("models") if isinstance(body.get("models"), list) else []
                    f_models, seen_k = [], set()
                    for m in models_in:
                        if not isinstance(m, (list, tuple)) or len(m) < 2: continue
                        d, nm = str(m[0] or "").strip(), str(m[1] or "").strip()
                        role = str(m[2]) if len(m) > 2 and m[2] else "自选模型"
                        k = d + "/" + nm
                        if not nm or not d or k in seen_k: continue
                        seen_k.add(k); f_models.append([d, nm, role, ""])
                    if not f_models:
                        self.send_json({"error": "请至少选择一个模型（主模型必选）"}, 400); return
                    cat_ = str(body.get("category") or "").strip()
                    auto_matched = False
                    if not recipe:
                        _auto = auto_recipe_for_main(ov.get("main") or "", cat_)
                        if _auto:
                            recipe = _auto["id"]; auto_matched = True
                    recipe_models = combos()["recipe_models"].get(recipe, []) if recipe else []
                    # 排除规则：模板默认的 LoRA / 检测模型等（未选中）一律排除；
                    # 主模型被选定的主模型替换（旧主干排除）；VAE/编码器只有用户明确选了替代模型时才排除旧默认，否则沿用模板默认
                    _allm = combos()["models"]
                    f_removed = []
                    for k in recipe_models:
                        if k in seen_k: continue
                        d0 = (_allm.get(k) or {}).get("dir") or (k.split("/", 1)[0] if "/" in k else "")
                        if d0 in ("checkpoints", "diffusion_models", "unet"):
                            if ov.get("main"): f_removed.append(k)
                        elif d0 == "vae":
                            if ov.get("vae"): f_removed.append(k)
                        elif d0 in ("text_encoders", "clip"):
                            if ov.get("clip"): f_removed.append(k)
                        elif d0 == "clip_vision":
                            if ov.get("clip_vision"): f_removed.append(k)
                        else:
                            f_removed.append(k)
                    ext = [n for n in ext if ("loras/" + n) not in recipe_models]  # 模板链路里已有的 LoRA 不重复追加
                    rec = next((r for r in all_recipes() if r["id"] == recipe), None) if recipe else None
                    cats = [cat_] if cat_ else list((rec or {}).get("categories") or [(rec or {}).get("category") or "t2i"])
                    tname = (rec["name"] if rec else "无模板（仅模型组合）")
                    g = {"id": "grp_custom_" + uuid.uuid4().hex[:8], "category": cats[0], "categories": cats,
                         "name": f_name, "tag": "全新配置", "accent": "green",
                         "desc": "全新配置：基于「" + tname + "」" + ("（按主模型自动匹配）" if auto_matched else "") + "，只使用你选定的主模型 / VAE / 编码器 / LoRA，不继承任何旧配置的模型增删。",
                         "models": f_models, "optional": [], "recipes": [recipe] if recipe else [],
                         "custom": True, "fresh": True, "auto_recipe": auto_matched, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                         "snapshot": {"recipe": recipe, "overrides": ov, "disabled": [], "removed": f_removed,
                                      "extra": ext, "fresh": True}}
                    items = load_custom_groups(); items.append(g); save_custom_groups(items)
                    self.send_json({"ok": True, "saved_to": "fresh", "group": g,
                                    "groups": effective_groups(), "hidden_groups": load_hidden_groups()}); return
                target = str(body.get("target_id") or body.get("target_group_id") or "").strip()
                if target:
                    # 保存到当前选中的模型组下（不新建）
                    items = load_custom_groups()
                    hit = next((g for g in items if g.get("id") == target), None)
                    if hit:
                        is_fresh = bool(hit.get("fresh") or (hit.get("snapshot") or {}).get("fresh"))
                        snap_new = dict(snapshot, updated_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                        if is_fresh:
                            # 全新配置保持「只含实际使用模型」：删除的模板默认模型不写回 models
                            eff = build_effective_models(recipe, ov, ext)
                            hit["models"] = eff
                            eff_keys = {m[0] + "/" + m[1] for m in eff}
                            base_removed = [k for k in combos()["recipe_models"].get(recipe, []) if k not in eff_keys]
                            snap_new["removed"] = list(dict.fromkeys(base_removed + rem))
                            snap_new["fresh"] = True
                            hit["fresh"] = True
                        else:
                            hit["models"] = build_group_models(recipe, ov, ext)
                        hit["snapshot"] = snap_new
                        rec = next((r for r in all_recipes() if r["id"] == recipe), None)
                        if rec and not hit.get("recipes"): hit["recipes"] = [recipe]
                        save_custom_groups(items)
                        self.send_json({"ok": True, "saved_to": "custom", "group": hit,
                                        "groups": effective_groups(), "hidden_groups": load_hidden_groups()}); return
                    if any(g["id"] == target for g in GROUPS):
                        cfgs = load_group_configs()
                        cfgs[target] = dict(snapshot, updated_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                        save_group_configs(cfgs)
                        grp = next((g for g in effective_groups() if g["id"] == target), None)
                        self.send_json({"ok": True, "saved_to": "builtin", "group": grp,
                                        "groups": effective_groups(), "hidden_groups": load_hidden_groups()}); return
                    self.send_json({"error": "当前模型组不存在，无法保存"}, 404); return
                # 新增模型组（需要名字）
                name = str(body.get("name") or "").strip()[:40] or "自定义模型组"
                g = build_custom_group(name, str(body.get("category") or ""), recipe, ov, dis, ext, rem)
                items = load_custom_groups(); items.append(g); save_custom_groups(items)
                self.send_json({"ok": True, "saved_to": "new", "group": g,
                                "groups": effective_groups(), "hidden_groups": load_hidden_groups()}); return
            if path == "/api/groups/rename":
                gid = str(body.get("id") or "")
                nm = str(body.get("name") or "").strip()[:40]
                if not gid or not nm:
                    self.send_json({"error": "名字不能为空"}, 400); return
                items = load_custom_groups()
                hit = next((g for g in items if g.get("id") == gid), None)
                if hit:
                    hit["name"] = nm; save_custom_groups(items)
                    self.send_json({"ok": True, "group": hit, "groups": effective_groups(), "hidden_groups": load_hidden_groups()}); return
                orig = next((g for g in GROUPS if g["id"] == gid), None)
                if orig:
                    alias = load_group_aliases()
                    if nm == orig["name"]: alias.pop(gid, None)
                    else: alias[gid] = nm
                    save_group_aliases(alias)
                    self.send_json({"ok": True, "groups": effective_groups(), "hidden_groups": load_hidden_groups()}); return
                self.send_json({"error": "找不到这个模型组"}, 404); return
            if path == "/api/groups/delete":
                gid = str(body.get("id") or "")
                items = load_custom_groups()
                left = [g for g in items if g.get("id") != gid]
                if len(left) != len(items):
                    save_custom_groups(left)
                    kind = "custom"
                elif next((g for g in GROUPS if g["id"] == gid), None):
                    hid = load_hidden_groups()
                    if gid not in hid: hid.append(gid)
                    save_hidden_groups(hid)
                    kind = "hidden"
                else:
                    self.send_json({"error": "找不到这个模型组"}, 404); return
                self.send_json({"ok": True, "kind": kind, "groups": effective_groups(),
                                "hidden_groups": load_hidden_groups()}); return
            if path == "/api/groups/restore_hidden":
                save_hidden_groups([])
                self.send_json({"ok": True, "groups": effective_groups(), "hidden_groups": []}); return
            if path == "/api/dl/config":
                try:
                    cfg = dl_save_config(body if isinstance(body, dict) else {})
                except Exception as ex:
                    self.send_json({"error": "保存配置失败：" + str(ex)}, 400); return
                _DL_INSTALLED_CACHE["ts"] = 0.0; _COMBOS_CACHE["ts"] = 0.0
                self.send_json({"ok": True, "config": cfg}); return
            if path == "/api/dl/ssh_test":
                if isinstance(body.get("ssh"), dict):
                    dl_save_config({"ssh": body["ssh"]})
                res = dl_ssh_test()
                self.send_json(res, 200 if res.get("ok") else 400); return
            if path == "/api/dl/parse":
                try:
                    res = dl_parse_url(body.get("url") or "")
                except Exception as ex:
                    res = {"error": "解析失败：" + str(ex)[:200]}
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/start":
                try:
                    res = dl_start_task(body)
                except Exception as ex:
                    res = {"error": "创建下载任务失败：" + str(ex)[:200]}
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/control":
                res = dl_control_task(body)
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/set_link":
                res = dl_set_link(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/name_map":
                res = dl_name_map_action(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/find_model":
                res = dl_find_model_link(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/open_dir":
                res = dl_open_dir(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/comp/install":
                res = comp_install_start(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/comfy_restart":
                res = comfy_restart_service()
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/delete_model":
                res = dl_delete_model(str(body.get("folder") or ""), str(body.get("filename") or ""))
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/rename_model":
                res = dl_rename_model(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/reset_model_name":
                res = dl_reset_model_name(body if isinstance(body, dict) else {})
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/dl/upload":
                if body.get("task_id"):
                    with DL_LOCK:
                        t = dl_find_task(str(body.get("task_id")))
                    if not t:
                        self.send_json({"error": "任务不存在"}, 404); return
                    res = dl_start_upload(t["dest"], t["folder"], t["filename"], t["id"])
                else:
                    folder = str(body.get("folder") or "").strip()
                    filename = os.path.basename(str(body.get("filename") or "").strip().replace("\\", "/"))
                    if folder not in DL_FOLDER_KEYS or not filename:
                        self.send_json({"error": "缺少模型目录或文件名"}, 400); return
                    local = os.path.join(dl_models_root(), folder, filename)
                    if not os.path.isfile(local):
                        self.send_json({"error": "本地不存在该模型文件"}, 404); return
                    res = dl_start_upload(local, folder, filename, "")
                self.send_json(res, 400 if res.get("error") else 200); return
            if path == "/api/settings":
                action = str(body.get("action") or "set").strip().lower()
                book = load_url_book()
                if action == "add":
                    nu = _norm_comfy_url(body.get("comfy_url") or body.get("url") or "")
                    if not nu:
                        self.send_json({"error": "地址格式不正确，示例：http://192.168.1.10:8188"}, 400); return
                    nm = str(body.get("name") or "").strip()[:40] or _url_default_name(nu)
                    hit = next((it for it in book if it["url"] == nu), None)
                    if hit: hit["name"] = nm
                    else: book.append({"url": nu, "name": nm})
                    save_url_book(book)
                    self.send_json({"ok": True, "comfy_urls": book}); return
                if action == "remove":
                    nu = _norm_comfy_url(body.get("comfy_url") or "")
                    if not nu:
                        self.send_json({"error": "缺少地址"}, 400); return
                    if nu == _norm_comfy_url(COMFY):
                        self.send_json({"error": "当前使用中的地址不能删除，请先切换到其他地址"}, 400); return
                    book = [it for it in book if it["url"] != nu]
                    if not book:
                        book = [{"url": DEFAULT_COMFY, "name": "本机（默认）"}]
                    save_url_book(book)
                    self.send_json({"ok": True, "comfy_urls": book}); return
                if action == "rename":
                    nu = _norm_comfy_url(body.get("comfy_url") or "")
                    nm = str(body.get("name") or "").strip()[:40]
                    if not nu or not nm:
                        self.send_json({"error": "名字不能为空"}, 400); return
                    hit = next((it for it in book if it["url"] == nu), None)
                    if not hit:
                        self.send_json({"error": "地址库里没有这个地址"}, 404); return
                    hit["name"] = nm
                    save_url_book(book)
                    self.send_json({"ok": True, "comfy_urls": book}); return
                nu = _norm_comfy_url(body.get("comfy_url") or body.get("url") or "")
                if not nu:
                    self.send_json({"error": "地址格式不正确，示例：http://192.168.1.10:8188"}, 400); return
                st = load_settings(); st["comfy_url"] = nu; save_settings(st)
                _apply_comfy_url(nu)
                if not any(it["url"] == nu for it in book):
                    book.append({"url": nu, "name": _url_default_name(nu)})
                save_url_book(book, nu)
                self.send_json({"ok": True, "comfy_url": COMFY, "comfy_urls": book}); return
            if path == "/api/refresh_models":
                if not is_local_comfy():
                    _REMOTE_MODELS_SYNC["ts"] = 0.0
                    try: refresh_remote_models(0)
                    except Exception: pass
                _COMBOS_CACHE["ts"] = 0.0
                try:
                    with _OBJ_INFO_LOCK:
                        _OBJ_INFO["ts"] = 0.0
                except Exception:
                    pass
                status = comfy_status()
                cache = load_sync_cache() or {}
                self.send_json({"ok": True, "models": current_models(),
                                "comfy_models": (None if is_local_comfy() else ((cache.get("models") or {}))),
                                "combos": combos(), "status": status,
                                "synced_at": cache.get("synced_at")}); return

            if path == "/api/sync":
                if body.get("comfy_url"):
                    nu = _norm_comfy_url(body.get("comfy_url") or "")
                    if not nu:
                        self.send_json({"error": "地址格式不正确，示例：http://192.168.1.10:8188"}, 400); return
                    st = load_settings(); st["comfy_url"] = nu; save_settings(st)
                    _apply_comfy_url(nu)
                    book = load_url_book()
                    if not any(it["url"] == nu for it in book):
                        book.append({"url": nu, "name": _url_default_name(nu)})
                    save_url_book(book)
                try:
                    res = sync_from_comfy()
                except Exception as ex:
                    res = {"ok": False, "error": str(ex), "comfy_url": COMFY}
                self.send_json(res, 200 if res.get("ok") else 502); return
            if path == "/api/translate":
                text = body.get("text") or ""
                if not str(text).strip():
                    self.send_json({"error": "没有可翻译的内容"}, 400); return
                try:
                    out = translate_text(text, body.get("to") or "zh")
                    self.send_json({"ok": bool(out.strip()), "text": out, "to": body.get("to") or "zh"}); return
                except Exception as ex:
                    self.send_json({"error": "翻译失败：" + str(ex)}, 502); return
            if path == "/api/user_workflows/convert":
                try:
                    self.send_json(convert_config_workflow(body.get("id"))); return
                except Exception as ex:
                    self.send_json({"error": str(ex)}, 400); return
            if path == "/api/canvases/save":
                res = canvas_save(body)
                self.send_json(res, 200 if res.get("ok") else 400); return
            if path == "/api/canvases/delete":
                res = canvas_delete(body)
                self.send_json(res, 200 if res.get("ok") else 400); return
            if path == "/api/canvases/reorder":
                try:
                    res = canvas_reorder(body)
                except Exception as ex:
                    res = {"ok": False, "error": str(ex)[:200]}
                self.send_json(res, 200 if res.get("ok") else 400); return
            if path == "/api/user_workflows/load_to_panel":
                try:
                    self.send_json(load_workflow_into_panel(str(body.get("id") or ""))); return
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 400); return
            if path == "/api/user_workflows/import":
                files = body.get("files")
                if not isinstance(files, list):
                    files = [{"name": body.get("filename"), "content": body.get("content")}] if body.get("content") else []
                res = import_config_workflows(files, want_remote_default=bool(body.get("remote")))
                self.send_json(res, 200 if res.get("ok") else 400); return
            if path == "/api/user_workflows/delete":
                res = delete_config_workflow(body.get("id"))
                self.send_json(res, 200 if res.get("ok") else 400); return
            if path == "/api/user_workflows/open_dir":
                dirs_ = wf_config_dirs()
                if not dirs_:
                    self.send_json({"ok": False, "error": "没有找到工作流目录（user/default/workflows）"}, 404); return
                try:
                    dl_open_explorer(dirs_[0])
                    self.send_json({"ok": True, "path": dirs_[0]}); return
                except Exception as ex:
                    self.send_json({"ok": False, "error": "打开目录失败：" + str(ex)[:120]}, 500); return
            if path == "/api/generate":
                res = generate_workflow(body.get("recipe"), body.get("fields", {}),
                                        disabled=body.get("disabled") or [],
                                        extra=body.get("extra") or [],
                                        overrides=body.get("overrides") or {})
                self.send_json(res); return
            if path == "/api/flf_pair":
                try:
                    self.send_json(flf_pair_generate(body))
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:800]}, 400)
                return
            if path == "/api/img_flf_pair":
                try:
                    self.send_json(img_flf_pair_generate(body))
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)[:800]}, 400)
                return
            if path == "/api/run":
                api = body.get("api")
                if not api:
                    self.send_json({"error": "没有可提交的工作流"}, 400); return
                try:
                    ensure_ws()
                    # seed=-1 表示「随机」：ComfyUI 的 KSampler 不允许负数，这里在提交前
                    # 换成真正的随机种子（每个任务各一次），并把实际用到的种子回传给前端
                    actual_seeds = {}
                    for nid, e in api.items():
                        if not (isinstance(e, dict) and isinstance(e.get("inputs"), dict)):
                            continue
                        for sk in ("seed", "noise_seed"):
                            if sk not in e["inputs"]:
                                continue
                            raw_s = e["inputs"].get(sk)
                            if isinstance(raw_s, bool) or raw_s is None:
                                continue
                            is_rand = (raw_s == -1)
                            if isinstance(raw_s, str):
                                try: is_rand = int(float(raw_s.strip())) < 0
                                except Exception: is_rand = False
                            else:
                                try: is_rand = float(raw_s) < 0
                                except Exception: is_rand = False
                            if is_rand:
                                val = random.randint(0, 2**32 - 1)
                                e["inputs"][sk] = val
                                actual_seeds[str(nid)] = val
                    prepare_video_inputs(api)
                    r = comfy_post("/prompt", {"prompt": api, "client_id": CLIENT_ID}, 30)
                    pid = r.get("prompt_id")
                    if pid:
                        with PROGRESS_LOCK:
                            NODE_TYPES[pid] = {str(k): v.get("class_type", "") for k, v in api.items()}
                            PROGRESS[pid] = {"state": "queued", "value": 0, "max": 0, "pct": 0,
                                             "node": "", "node_label": "排队中",
                                             "started_at": time.time(), "updated_at": time.time(), "error": None}
                    self.send_json({"ok": True, "prompt_id": pid, "seeds": actual_seeds})
                except urllib.error.HTTPError as ex:
                    self.send_json({"ok": False, "error": "ComfyUI 拒绝：" + ex.read().decode("utf-8", "replace")[:1500]}, 400)
                except Exception as ex:
                    self.send_json({"ok": False, "error": "无法连接 ComfyUI（" + COMFY + "）：" + str(ex)}, 400)
                return
            if path == "/api/prompts":
                db = load_prompts()
                style = (body.get("style") or "").strip()
                name = (body.get("name") or "").strip()
                prompt = body.get("prompt") or ""
                if not style or not prompt.strip():
                    self.send_json({"error": "请选择风格并填写提示词"}, 400); return
                if style not in db["styles"]:
                    db["styles"].append(style)
                item = {
                    "id": body.get("id") or str(uuid.uuid4()),
                    "style": style,
                    "name": name or prompt.strip().replace("\n", " ")[:24],
                    "prompt": prompt,
                    "negative": body.get("negative") or "",
                    "recipe": body.get("recipe") or "",
                    "group": body.get("group") or "",
                    "created_at": time.strftime("%Y-%m-%d %H:%M"),
                    "images": norm_prompt_images(body.get("images")),
                }
                items = db["items"]
                idx = next((i for i, x in enumerate(items) if x["id"] == item["id"]), None)
                if idx is None: items.insert(0, item)
                else:
                    if not item["images"]:
                        item["images"] = items[idx].get("images") or []
                    items[idx] = item
                save_prompts(db)
                self.send_json({"ok": True, "item": item, "styles": db["styles"]}); return
            if path == "/api/prompts/add_images":
                db = load_prompts()
                item = next((x for x in db["items"] if x.get("id") == body.get("id")), None)
                if not item:
                    self.send_json({"error": "提示词不存在"}, 404); return
                item.setdefault("images", [])
                seen = {im.get("url") for im in item["images"]}
                for im in norm_prompt_images(body.get("images")):
                    if im["url"] not in seen:
                        item["images"].append(im)
                        seen.add(im["url"])
                item["images"] = item["images"][:30]
                save_prompts(db)
                self.send_json({"ok": True, "item": item}); return
            if path == "/api/prompts/remove_image":
                db = load_prompts()
                item = next((x for x in db["items"] if x.get("id") == body.get("id")), None)
                if not item:
                    self.send_json({"error": "提示词不存在"}, 404); return
                item["images"] = [im for im in (item.get("images") or []) if im.get("url") != body.get("url")]
                save_prompts(db)
                self.send_json({"ok": True, "item": item}); return
            if path == "/api/prompts/delete":
                db = load_prompts()
                pid = body.get("id")
                db["items"] = [x for x in db["items"] if x.get("id") != pid]
                save_prompts(db)
                self.send_json({"ok": True}); return
            if path == "/api/prompts/rename":
                db = load_prompts()
                item = next((x for x in db["items"] if x.get("id") == body.get("id")), None)
                if not item:
                    self.send_json({"error": "提示词不存在"}, 404); return
                name = (body.get("name") or "").strip()
                if not name:
                    self.send_json({"error": "名字不能为空"}, 400); return
                item["name"] = name[:60]
                if "style" in body:
                    style = (body.get("style") or "").strip()
                    if style:
                        item["style"] = style
                        if style not in db["styles"]: db["styles"].append(style)
                save_prompts(db)
                self.send_json({"ok": True, "item": item}); return
            if path == "/api/open_dir":
                # 在资源管理器中定位到该记录的输出文件；没有指定文件则打开 ComfyUI output 总目录
                url = str(body.get("url") or "")
                if not is_local_comfy() and (url.startswith("/api/view") or url.startswith("/file/output")):
                    self.send_json({"ok": False, "error": "当前连接的是远程 ComfyUI（" + COMFY + "），输出文件在远端，无法打开本机目录"}, 400); return
                kind = body.get("kind") or "output"
                target = None
                if url.startswith("/api/view"):
                    # 远程时代的历史记录用 /api/view 链接；切回本机后，只要文件确实在本机 output 里就能定位
                    vq = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                    fn = (vq.get("filename") or [""])[0]
                    sub = (vq.get("subfolder") or [""])[0]
                    typ = (vq.get("type") or ["output"])[0]
                    b = {"output": OUTPUT_DIR, "input": INPUT_DIR}.get(typ, OUTPUT_DIR)
                    if fn:
                        target = safe_join(b, os.path.join(sub, fn))
                    if not (target and os.path.isfile(target)):
                        self.send_json({"ok": False, "error": "该输出文件不在本机 output 目录（可能来自远程 ComfyUI 或已被删除）"}, 404); return
                elif url.startswith("/file/"):
                    rest = url[len("/file/"):]
                    parts = rest.split("/", 1)
                    if len(parts) == 2:
                        b = {"output": OUTPUT_DIR, "input": INPUT_DIR}.get(parts[0])
                        if b:
                            target = safe_join(b, urllib.parse.unquote(parts[1]))
                if target and os.path.isfile(target):
                    try:
                        if os.name == "nt":
                            import subprocess
                            subprocess.Popen(["explorer", "/select,", target])
                        elif sys.platform == "darwin":
                            import subprocess; subprocess.Popen(["open", "-R", target])
                        else:
                            import subprocess; subprocess.Popen(["xdg-open", os.path.dirname(target)])
                        self.send_json({"ok": True, "path": target}); return
                    except Exception as ex:
                        self.send_json({"ok": False, "error": str(ex)}, 500); return
                # 没找到具体文件或没有输出：退而打开输出总目录
                try:
                    if os.name == "nt":
                        os.startfile(OUTPUT_DIR)
                    elif sys.platform == "darwin":
                        import subprocess; subprocess.Popen(["open", OUTPUT_DIR])
                    else:
                        import subprocess; subprocess.Popen(["xdg-open", OUTPUT_DIR])
                    self.send_json({"ok": True, "path": OUTPUT_DIR, "note": "记录对应的文件不在 output 中，已打开输出目录"}); return
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 500); return
            if path == "/api/output_as_input":
                try:
                    res = output_as_input(body)
                    self.send_json(res, 200 if res.get("ok") else (404 if "找不到" in str(res.get("error")) else (400 if "不合法" in str(res.get("error")) or "不是图片" in str(res.get("error")) else 502)))
                except Exception as ex:
                    self.send_json({"ok": False, "error": str(ex)}, 500)
                return
            if path == "/api/upload":
                name = os.path.basename(body.get("filename", ""))
                data = base64.b64decode(body.get("data", ""))
                if not name or not data:
                    self.send_json({"error": "缺少文件"}, 400); return
                if not is_local_comfy():
                    try:
                        upload_image_to_remote(name, data)
                    except Exception as ex:
                        self.send_json({"error": "上传到远程 ComfyUI 失败：" + str(ex)}, 502); return
                    self.send_json({"ok": True, "name": name,
                                    "url": "/api/view?" + urllib.parse.urlencode({"filename": name, "type": "input"})}); return
                dst = os.path.join(INPUT_DIR, name)
                open(dst, "wb").write(data)
                self.send_json({"ok": True, "name": name, "url": "/file/input/" + urllib.parse.quote(name)}); return
            if path == "/api/save_workflow":
                name = safe_wf_filename(body.get("filename", "面板生成.json"))
                api = body.get("api")
                ui = body.get("ui")
                if not ui and api:
                    try: ui = api_to_ui_wf(api)
                    except Exception as ex: ui = None
                if not (isinstance(ui, dict) and isinstance(ui.get("nodes"), list) and ui.get("nodes")):
                    self.send_json({"error": "界面格式工作流生成失败（缺少 nodes），无法保存；请重新点击「生成工作流 JSON」后重试"}, 422); return
                payload = ui
                unknown = []
                for n in ui.get("nodes", []):
                    if n.get("type") not in NODE_PORT_DEFS and n.get("type") not in SKIP_TYPES:
                        unknown.append(n.get("type"))
                if not is_local_comfy():
                    # 远程 ComfyUI：走 userdata 接口保存到远端的 workflows 目录（可带一层专用子文件夹），同时本地缓存一份
                    sub = safe_folder_name(body.get("subfolder") or "")
                    rel = (sub + "/" + name) if sub else name
                    try:
                        save_workflow_to_remote(rel, payload)
                    except Exception as ex:
                        if sub:
                            # 子目录保存失败退回平铺
                            try:
                                sub = ""; rel = name
                                save_workflow_to_remote(rel, payload)
                            except Exception as ex2:
                                self.send_json({"error": "保存到远程 ComfyUI 失败：" + str(ex2)}, 502); return
                        else:
                            self.send_json({"error": "保存到远程 ComfyUI 失败：" + str(ex)}, 502); return
                    try:
                        os.makedirs(TPL_CACHE_DIR, exist_ok=True)
                        json.dump(payload, open(os.path.join(TPL_CACHE_DIR, name), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                    except Exception:
                        pass
                    res = {"ok": True, "name": name, "subfolder": sub, "remote": True,
                           "path": COMFY + "/userdata/workflows/" + rel}
                    if unknown:
                        res["ui_fallback"] = True; res["unknown_types"] = sorted(set(unknown))
                    # 保存后让「我的工作流」列表缓存立即失效，否则 8 秒内刷新还是旧列表（看不到刚保存的）
                    with _CONFIG_WF_LOCK:
                        _CONFIG_WF_CACHE["ts"] = 0.0
                        _CONFIG_WF_CACHE["data"] = None
                    self.send_json(res); return
                dst = os.path.join(WF_DIR, name)
                # ComfyUI 前端只能读 node-graph 界面格式；API prompt 单独另存，避免跳转报 setGraph 错
                with open(dst, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=2)
                res = {"ok": True, "name": name, "path": dst}
                if api and ui:
                    # API prompt 副本放到配置台自己的目录，不要放进 ComfyUI workflows 目录：
                    # 否则会出现在 ComfyUI 工作流列表里，点开是 API 格式，前端会报 setGraph 错
                    api_name = os.path.splitext(name)[0] + ".api.json"
                    try:
                        api_dir = os.path.join(HERE, "wf_api")
                        os.makedirs(api_dir, exist_ok=True)
                        with open(os.path.join(api_dir, api_name), "w", encoding="utf-8") as f:
                            json.dump(api, f, ensure_ascii=False, indent=2)
                        res["api_path"] = "wf_api/" + api_name
                    except Exception:
                        pass
                if unknown:
                    res["ui_fallback"] = True; res["unknown_types"] = sorted(set(unknown))
                # 保存后让「我的工作流」列表缓存立即失效
                with _CONFIG_WF_LOCK:
                    _CONFIG_WF_CACHE["ts"] = 0.0
                    _CONFIG_WF_CACHE["data"] = None
                self.send_json(res); return
            self.send_json({"error": "not found"}, 404)
        except Exception as ex:
            self.send_json({"error": str(ex)}, 500)

# ---------------------------------------------------------------------------
# 跳转钩子自愈：ComfyUI-Manager 升级会覆盖 popover-helper.js，导致 ?workflow= 失效
# 每次启动配置台时检查并自动补回（原文件备份为 .comfy_panel_bak）
# ---------------------------------------------------------------------------
JUMP_JS  = os.path.join(ROOT, "custom_nodes", "ComfyUI-Manager", "js", "popover-helper.js")
JUMP_TAG = "/* === comfy_panel_jump: ?workflow= 打开对应流水线 === */"
JUMP_HOOK = '''/* === comfy_panel_jump: ?workflow= 打开对应流水线 === */
(function(){
  try{
    var q = new URLSearchParams(window.location.search).get('workflow');
    if(!q) return;
    var file = decodeURIComponent(q).split('/').pop();
    var n = 0;
    var iv = setInterval(async function(){
      n++;
      var app = window.app, input = document.getElementById('comfy-file-input');
      // 关键：必须等 app 初始化完成（canvas/graph 就绪）再触发加载。
      // 旧钩子只等文件输入框出现，此时 app.canvas 还没赋值，会报 Cannot read properties of undefined (reading 'setGraph')
      if(!(app && app.canvas && app.graph && input)){
        if(n > 240) clearInterval(iv);
        return;
      }
      clearInterval(iv);
      setTimeout(async function(){
        try{
          var url = 'http://127.0.0.1:%d/api/workflow_json/' + encodeURIComponent(file) + '?t=' + Date.now();
          var resp = await fetch(url);
          var text = await resp.text();
          if(!resp.ok){
            var msg = text;
            try{ msg = JSON.parse(text).error || text; }catch(e){}
            throw new Error(msg || ('HTTP ' + resp.status));
          }
          var data = JSON.parse(text);
          if(!data || !Array.isArray(data.nodes) || !data.nodes.length) throw new Error('工作流不是界面格式（缺少 nodes）');
          var f = new File([text], file, {type:'application/json'});
          var dt = new DataTransfer(); dt.items.add(f);
          input.files = dt.files;
          input.dispatchEvent(new Event('change', {bubbles:true}));
          console.log('[comfy_panel_jump] loaded', file, data.nodes.length, 'nodes');
        }catch(err){
          console.warn('[comfy_panel_jump]', err);
          try{
            var d = document.createElement('div');
            d.textContent = '跳转工作流失败：' + (err && err.message || err);
            d.style.cssText = 'position:fixed;left:50%%;top:14px;transform:translateX(-50%%);z-index:99999;background:#9b2226;color:#fff;padding:8px 16px;border-radius:8px;font-size:13px;box-shadow:0 4px 14px rgba(0,0,0,.25)';
            document.body.appendChild(d);
            setTimeout(function(){ d.remove(); }, 6000);
          }catch(e){}
        }
      }, 900);
    }, 250);
  }catch(e){}
})();
''' % PORT

def ensure_jump_hook():
    try:
        if not os.path.isfile(JUMP_JS): return "未找到 ComfyUI-Manager 前端脚本，跳过"
        with open(JUMP_JS, encoding="utf-8") as f: s = f.read()
        idx = s.find(JUMP_TAG)
        if idx >= 0:
            head = s[:idx].rstrip()
            new_s = head + "\n" + JUMP_HOOK.strip() + "\n"
            if new_s == s: return "已就绪"
            with open(JUMP_JS, "w", encoding="utf-8") as f: f.write(new_s)
            return "已升级为修复版（等待 app 就绪后再载入）"
        bak = JUMP_JS + ".comfy_panel_bak"
        if not os.path.isfile(bak): shutil.copyfile(JUMP_JS, bak)
        with open(JUMP_JS, "a", encoding="utf-8") as f: f.write("\n" + JUMP_HOOK.strip() + "\n")
        return "已自动补回（升级覆盖后自愈）"
    except Exception as ex:
        return "恢复失败: %s" % ex

def migrate_api_workflows():
    """把之前误存在 ComfyUI workflows 目录里的 *.api.json 移到 配置台/wf_api/，
    避免它们出现在 ComfyUI 工作流列表里（点开是 API 格式会报 setGraph 错）"""
    moved = 0
    try:
        api_dir = os.path.join(HERE, "wf_api")
        if not os.path.isdir(WF_DIR): return 0
        for f in os.listdir(WF_DIR):
            if not f.endswith(".api.json"): continue
            src = os.path.join(WF_DIR, f)
            if not os.path.isfile(src): continue
            os.makedirs(api_dir, exist_ok=True)
            dst = os.path.join(api_dir, f)
            try:
                if os.path.exists(dst): os.remove(src)
                else: shutil.move(src, dst)
                moved += 1
            except Exception:
                pass
    except Exception:
        pass
    return moved

if __name__ == "__main__":
    init_comfy_settings()
    dl_resume_boot()
    _mig = migrate_api_workflows()
    print(f"ComfyUI 配置台已启动: http://{HOST}:{PORT}")
    print(f"本机访问: http://127.0.0.1:{PORT}/  ·  模型下载页: http://127.0.0.1:{PORT}/?view=dl")
    print(f"ComfyUI 根目录: {ROOT}")
    print(f"ComfyUI 地址: {COMFY}")
    if _mig: print(f"已归档 {_mig} 个 API 副本到 wf_api/（从 ComfyUI 工作流列表移出）")
    print("流水线跳转钩子: " + ensure_jump_hook())
    try:
        st_q_load()
        st_q_kick()
    except Exception:
        pass
    sys.stdout.flush()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
