# 🎙️ 语音笔记速记助手

一键录音，自动转文字，AI 帮你整理成结构化笔记（摘要 + 待办事项 + 关键词）。

---

## ✨ 功能列表

| 功能 | 说明 |
|------|------|
| 🎤 语音录制 | 麦克风录音，静音检测自动停止，支持环境自适应灵敏度调节 |
| 📝 语音转文字 | 支持三种引擎：阿里云一句话识别（国内高速）、Google 在线、Whisper 离线 |
| 🤖 AI 整理笔记 | 调用 DeepSeek 大模型，自动提取摘要、待办事项、关键词；失败自动重试 |
| 🔄 LLM 失败保护 | 识别原文自动保留，一键重新生成笔记，无需重新录音 |
| ✍️ 手动输入 | 支持粘贴或手打文字，同样生成结构化笔记 |
| 💾 本地存储 | SQLite 数据库，随时查看和删除历史笔记 |
| 🎨 简洁界面 | 基于 Streamlit，录音灵敏度按场景一键切换（安静/一般/嘈杂） |

---

## 🛠️ 技术栈

- **语言**: Python 3.10+
- **界面**: Streamlit
- **语音识别**: `speech_recognition`（Google / Whisper）+ 阿里云 NLS FlashRecognizer
- **大模型**: DeepSeek（通过 OpenAI 兼容接口）
- **数据库**: SQLite
- **容错机制**: Token 缓存、指数退避重试、超时保护、音频质量校验

---

## 📦 安装步骤

```bash
# 1. 进入项目目录
cd voice-note-taker

# 2. 创建虚拟环境（推荐）
python3 -m venv venv
source venv/bin/activate  # macOS/Linux
# venv\Scripts\activate   # Windows

# 3. 安装依赖
pip install -r requirements.txt

# macOS 用户如果 pyaudio 安装失败，先执行：
# brew install portaudio
# pip install pyaudio
```

> 如需本地 Whisper 离线识别，额外执行：`pip install openai-whisper`（首次会自动下载约 140MB 模型）。

---

## 🔑 配置指南

在项目根目录创建 `.env` 文件：

```bash
# DeepSeek API Key（必填）
# 获取地址：https://platform.deepseek.com/
API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxx

# 阿里云语音识别（可选，国内用户推荐）
# 获取地址：https://nls-portal.console.aliyun.com/
ALIYUN_ACCESS_KEY_ID=LTAI5txxxxxxxxxxxx
ALIYUN_ACCESS_KEY_SECRET=xxxxxxxxxxxxxxxxxxxxxxxx
ALIYUN_APPKEY=5oy7xk6Vxxxxxx
```

### 如何获取各平台密钥？

| 平台 | 用途 | 获取地址 |
|------|------|---------|
| DeepSeek | AI 笔记整理（必填） | [platform.deepseek.com](https://platform.deepseek.com/) → API Keys |
| 阿里云 NLS | 语音识别（推荐） | [nls-portal.console.aliyun.com](https://nls-portal.console.aliyun.com/) → 创建项目 → 获取 Appkey |

---

## 🚀 运行方式

```bash
streamlit run app.py
```

浏览器打开 `http://localhost:8501`。侧边栏可切换语音识别引擎和录音灵敏度。

---

## 📖 使用流程

### 方式一：录音速记

1. 侧边栏选择录音环境（安静/一般/嘈杂），系统自动调好灵敏度
2. 确认 API Key 状态为绿色 ✅
3. 切换到「🎤 录音速记」Tab，点击「🔴 开始录音」
4. 说完话停顿后自动停止，系统依次：转写文字 → AI 整理
5. 查看生成的摘要、待办、关键词，点击「💾 保存」

> 如果 AI 整理失败，原文会自动保留在页面上，点击「🔄 重新生成」即可，不用重新录音。

### 方式二：文本速记

1. 切换到「✍️ 文本速记」Tab
2. 输入或粘贴文字 →「✨ 生成结构化笔记」→ 保存

---

## 🧠 语音识别引擎对比

| 引擎 | 网络要求 | 速度 | 准确率 | 费用 | 推荐场景 |
|------|---------|------|--------|------|---------|
| 阿里云 | 需联网 | 快 ⚡ | 高 | 免费额度 / 低付费 | **国内首选** |
| Google | 需翻墙 | 中 | 中 | 免费（有频率限制） | 海外用户 |
| Whisper | 离线 | 慢 🐢 | 中 | 免费 | 无网络环境 |

> 侧边栏可随时切换引擎。选阿里云时，缺少凭据会即时提示，不影响使用。

---

## 🛡️ 容错机制

| 环节 | 保护措施 |
|------|---------|
| 阿里云 Token | 缓存 50 分钟，避免重复请求；获取失败自动重试 3 次 |
| 语音识别 | 网络抖动/服务端 5xx 自动重试（指数退避：1s → 2s → 4s） |
| Google 识别 | 10 秒超时保护，避免国内网络环境永久卡死 |
| AI 笔记生成 | 失败自动重试 3 次；全部失败则保留原文 + 一键重试 |
| 录音质量 | 自动检测时长（< 0.5s 拦截）和音量（过低提醒重录） |
| 凭据校验 | 选阿里云引擎时即时检查密钥是否配齐，避免录音后才发现 |

---

## ❓ 常见问题

**Q: 录音没反应？**
A: 检查系统麦克风权限是否已授权给终端/IDE。

**Q: 识别不出来？**
A: 确保环境安静，说话清晰。国内用户建议切换为阿里云引擎（Google 在国内可能超时）。

**Q: 录音太灵敏/太迟钝？**
A: 侧边栏「录音设置」切换环境模式——安静环境选「安静」，嘈杂环境选「嘈杂」。

**Q: API 调用失败？**
A: 检查 `.env` 中 `API_KEY` 是否正确，DeepSeek 账户是否有余额。临时失败会自动重试。

**Q: 阿里云识别报错？**
A: 确认 `.env` 中三个阿里云配置项都已填写，且 Appkey 属于 NLS 语音识别服务（非其他阿里云产品）。

---

## 📁 项目结构

```
voice-note-taker/
├── app.py              # Streamlit 主界面
├── asr_engine.py       # 语音录制、VAD、三种识别引擎、Token 缓存、重试
├── note_processor.py   # DeepSeek LLM 笔记生成（含重试）
├── storage.py          # SQLite 数据存储
├── requirements.txt    # Python 依赖清单
├── .env.example        # 环境变量模板
├── .gitignore          # Git 忽略规则（保护密钥和数据库）
└── README.md           # 本文件
```
