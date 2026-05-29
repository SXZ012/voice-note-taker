# 🎙️ 语音笔记速记助手

一键录音，自动转文字，AI 帮你整理成结构化笔记（摘要 + 待办事项 + 关键词）。

---

## ✨ 功能列表

| 功能 | 说明 |
|------|------|
| 🎤 语音录制 | 通过麦克风录音，支持静音检测自动停止，也可设定固定时长 |
| 📝 语音转文字 | 支持 Google 在线识别（免费）和 Whisper 本地识别（离线） |
| 🤖 AI 整理笔记 | 调用 DeepSeek 大模型，自动提取摘要、待办事项、关键词 |
| ✍️ 手动输入 | 也支持粘贴或手打文字，同样生成结构化笔记 |
| 💾 本地存储 | 使用 SQLite 数据库保存所有笔记，随时查看和删除 |
| 🎨 简洁界面 | 基于 Streamlit 的 Web 界面，操作直观 |

---

## 🛠️ 技术栈

- **语言**: Python 3.10+
- **界面**: Streamlit
- **语音识别**: `speech_recognition`（Google 在线 / Whisper 离线）
- **大模型**: DeepSeek（通过 OpenAI 兼容接口）
- **数据库**: SQLite

---

## 📦 安装步骤

```bash
# 1. 克隆或进入项目目录
cd voice-note-taker

# 2. 安装依赖
pip install -r requirements.txt

# （可选）如需本地 Whisper 离线识别，再执行：
# pip install openai-whisper
```

> **注意**：`pyaudio` 在 Windows 上可能需要额外安装；macOS 通常直接可用。  
> 如果安装失败，请参考 [PyAudio 官方安装指南](https://people.csail.mit.edu/hubert/pyaudio/)。

---

## 🔑 配置指南

在项目根目录创建 `.env` 文件：

```bash
# DeepSeek API Key（必填）
API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxx
```

### 如何获取 DeepSeek API Key？

1. 访问 [DeepSeek 开放平台](https://platform.deepseek.com/)
2. 注册 / 登录账号
3. 在「API Keys」页面创建一个新 Key
4. 复制并粘贴到 `.env` 文件中

> 本项目的模型 ID 固定为 `deepseek-chat`，这是 DeepSeek 官方的别名，始终指向最新模型版本。

---

## 🚀 运行方式

```bash
streamlit run app.py
```

浏览器会自动打开 `http://localhost:8501`，就可以开始使用了。

---

## 📖 使用流程

### 方式一：录音速记

1. 确认侧边栏 API Key 状态为绿色 ✅
2. 切换到「🎤 录音速记」Tab
3. 点击「🔴 开始录音」，开始说话
4. 静音 1.5 秒后自动停止（或等固定时长）
5. 系统自动转写文字，调用 AI 整理
6. 查看生成的摘要、待办、关键词
7. 点击「💾 保存此笔记」

### 方式二：文本速记

1. 切换到「✍️ 文本速记」Tab
2. 输入或粘贴文字
3. 点击「✨ 生成结构化笔记」
4. 保存即可

---

## 🧠 语音识别引擎切换

在 `asr_engine.py` 中，`transcribe()` 函数的 `engine` 参数：

| 引擎 | 优点 | 缺点 |
|------|------|------|
| `google` | 免费、无需下载模型 | 需要联网，有频率限制 |
| `whisper` | 离线可用，隐私性好 | 首次需下载模型（~140MB），速度较慢 |

---

## ❓ 常见问题

**Q: 录音没反应？**
A: 检查系统麦克风权限是否已授权给终端/IDE。

**Q: 识别不出来？**
A: 确保环境安静，说话清晰、音量适中。中文方言口音可能影响 Google 识别准确率。

**Q: API 调用失败？**
A: 检查 `.env` 文件中 `API_KEY` 是否正确，以及 DeepSeek 账户是否有余额。

**Q: Whisper 下载太慢？**
A: 代码已自动设置 `HF_ENDPOINT=https://hf-mirror.com` 镜像加速。如果仍然慢，可手动设置代理。

---

## 📁 项目结构

```
voice-note-taker/
├── app.py              # Streamlit 主界面
├── asr_engine.py       # 语音录制 & 识别模块
├── note_processor.py   # LLM 笔记生成模块
├── storage.py          # SQLite 数据存储模块
├── requirements.txt    # Python 依赖清单
└── README.md           # 本文件
```
