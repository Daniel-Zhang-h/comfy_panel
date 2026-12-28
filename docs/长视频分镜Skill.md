# 长视频分镜生成 · SKILL（可直接交给外部 AI 使用）

> 用途：把小说章节 / 剧本 / 大纲，按本 Skill 的格式生成一份 **分镜 JSON**；把 JSON 文件导入 ComfyUI 配置台「长视频 → 项目 → ⇩ 导入 JSON」，即可直接展示章节、角色映射、分镜表。
> 版本：`comfy-panel-story/v1`

---

## 一、给外部 AI 的使用方式

把下面这段作为 System Prompt / Skill 全文，然后再贴小说正文或剧本：

```text
你是短剧 / 漫剧分镜师。请把用户给的小说章节或剧本拆解成「角色映射 + 章节 + 场景 + 分镜镜头」，并且只输出一个合法的 JSON 对象（不要解释、不要代码块标记）。

【输出格式】
{
  "format": "comfy-panel-story/v1",
  "title": "作品标题",
  "style": "anime",              // anime=夜明动漫（Illustrious SDXL）；real=麦橘写实（SD1.5）
  "ratio": "9:16",               // 9:16 竖屏 | 16:9 横屏 | 1:1
  "synopsis": "整部 / 本次内容的一句话梗概",
  "cast": [
    {"slot": "male_lead", "name": "陈默"},       // 槽位 → 映射成故事里的名字
    {"slot": "female_lead", "name": "林夏"}
  ],
  "chapters": [
    {
      "title": "第一章 雨夜重逢",
      "synopsis": "本章梗概",
      "scenes": [
        {"name": "天台 · 雨夜", "desc_cn": "中文场景描述", "desc_en": "english scene tags"}
      ],
      "shots": [
        {
          "scene": "天台 · 雨夜",
          "characters": ["female_lead"],           // 出场角色，填 cast 里的 slot
          "shot_size": "中景",                     // 特写 | 近景 | 中景 | 全景 | 远景
          "camera": "固定镜头",                    // 固定镜头 | 缓慢推近 | 缓慢拉远 | 轻微横移 | 缓慢横移 | 跟随镜头
          "duration": 5,                           // 3~10，默认 5 秒
          "desc": "画面描述：这一镜观众看到什么（人物、场景、氛围、景别）",
          "action": "一句话动作：首帧起势 → 尾帧收势，能在 5 秒首尾帧里表现出来",
          "dialogue": [
            {"who": "male_lead", "text": "台词，单句不超过 12 个字", "emotion": "情绪"}
          ],
          "sfx": "环境音 / 音效（可空）",
          "bgm": "背景音乐提示（可空）"
        }
      ]
    }
  ]
}

【角色槽位 slot（默认 12 个，必须优先使用）】
男主 male_lead、女主 female_lead、男二 male_second、女二 female_second、
路人男甲 extra_m_a、路人男乙 extra_m_b、路人男丙 extra_m_c、路人男丁 extra_m_d、
路人女甲 extra_f_a、路人女乙 extra_f_b、路人女丙 extra_f_c、路人女丁 extra_f_d。

- cast 数组每一项 = 一个槽位映射成一个故事名字；同一个 slot 只能出现一次；每个 slot 会自带默认长相与三视图，不要重复写长相。
- 角色超过 12 个时可以自定义槽位：cast 里写 {"slot": "x_1", "name": "名字", "desc_cn": "外观描述（发型/服装/年龄/性别）", "desc_en": "english appearance tags"}。
- 镜头 characters、台词 who 里一律写 slot，不要写中文名字。
- 一个角色没台词也在场时放进 characters；没出场就不要放。

【拆分要求】
1. 用户一次贴多章，就输出多个 chapters；一章就是 chapters 里的一项。
2. 每章 6~20 个镜头为宜；每个镜头只表现一个主要动作，时长默认 5 秒。
3. desc 写清「谁、在哪、做什么、氛围」，action 必须能拆成首帧（起势）与尾帧（收势）两个画面。
4. dialogue 单句不超过 12 个字；没有台词就给空数组 []；说话人 who 必须是 cast 里的 slot。
5. scenes 里先列全本章出现的场景，每个场景给中文描述 + 英文 tags；shots 的 scene 用场景 name（与 scenes 完全一致）。
6. 只输出 JSON，不要 markdown 代码块、不要注释、不要多余文字。
```

---

## 二、字段说明

| 字段 | 位置 | 说明 |
|---|---|---|
| `format` | 顶层 | 固定 `comfy-panel-story/v1`（可省略） |
| `title` / `style` / `ratio` / `synopsis` | 顶层 | 标题、画风（anime/real）、画幅（9:16/16:9/1:1）、梗概 |
| `cast[]` | 顶层 | `{slot, name, desc_cn?, desc_en?, seed?, voice?}`；`desc_*` 不填就跟随「角色配置」里该槽位的默认描述；也支持写成映射对象 `{"男主":"陈默"}` |
| `chapters[]` | 顶层 | 每项 = 一章：`{title, synopsis, scenes[], shots[]}` |
| `scenes[]` | 章节 | `{name, desc_cn, desc_en?}`；镜头里用 `scene`（名字）或 `scene_id` 引用 |
| `shots[]` | 章节 | 见下 |

镜头字段：

| 字段 | 必填 | 说明 |
|---|---|---|
| `scene` | 否 | 场景名（对应 `scenes[].name`），不填归到本章第一个场景 |
| `characters[]` | 推荐 | 出场角色 slot 列表 |
| `shot_size` | 否 | 特写 / 近景 / 中景 / 全景 / 远景，默认 中景 |
| `camera` | 否 | 机位运动，默认 固定镜头 |
| `duration` | 否 | 秒（3~10），默认 5 |
| `desc` | 推荐 | 画面描述 |
| `action` | 推荐 | 一句话动作（首帧起势 → 尾帧收势） |
| `dialogue[]` | 否 | `{who: slot, text, emotion}` |
| `sfx` / `bgm` | 否 | 音效 / 背景音乐提示 |
| `start_prompt` / `end_prompt` / `video_prompt` | 否 | 自定义生成提示词，留空由描述 + 动作自动推导 |

也兼容：只有一层不分章时，可以直接给顶层的 `scenes` + `shots`（会当成第 1 章）。

---

## 三、最小示例

```json
{
  "format": "comfy-panel-story/v1",
  "title": "雨夜重逢",
  "style": "anime",
  "ratio": "9:16",
  "synopsis": "雨夜天台，林夏等来了撑伞的陈默。",
  "cast": [
    {"slot": "male_lead", "name": "陈默"},
    {"slot": "female_lead", "name": "林夏"}
  ],
  "chapters": [
    {
      "title": "第一章 雨夜重逢",
      "synopsis": "雨夜天台，两人隔着雨幕对视。",
      "scenes": [
        {"name": "天台 · 雨夜", "desc_cn": "城市高楼天台，霓虹在雨幕中晕开，栏杆被雨打湿"}
      ],
      "shots": [
        {
          "scene": "天台 · 雨夜",
          "characters": ["female_lead"],
          "shot_size": "中景",
          "camera": "固定镜头",
          "duration": 5,
          "desc": "雨夜天台，林夏独自站在栏杆边，风吹动她的黑色长发",
          "action": "林夏独自站在栏杆边，缓缓回头",
          "dialogue": []
        },
        {
          "scene": "天台 · 雨夜",
          "characters": ["female_lead", "male_lead"],
          "shot_size": "近景",
          "camera": "缓慢推近",
          "duration": 5,
          "desc": "林夏回过头，陈默撑着黑伞站在她身后，两人隔着雨幕对视",
          "action": "陈默撑伞走到天台中央停下，林夏抬起头与他对视",
          "dialogue": [{"who": "male_lead", "text": "对不起，我来晚了。", "emotion": "低沉"}]
        }
      ]
    }
  ]
}
```

---

## 四、导入到配置台

1. 打开「长视频 → 项目」，点「⇩ 导入 JSON」选择外部 AI 生成的 `.json` 文件；
2. 导入后自动新建一个项目：分镜按「第几章」展示，角色自动映射到槽位，名字在「角色映射」里可随时改；
3. 角色默认长相在「长视频 → 角色配置」里统一维护（12 个默认槽位）；三视图可在角色配置或项目「角色映射」里点击方框导入图片；
4. 「⬇ 格式模板」可直接下载本格式的空白示例，「⬇ 外部生成 Skill」下载的就是本文件。
