"""
Streamlit 主界面 (app.py)
==========================
功能：
  - 🎤 录音速记：通过麦克风录音 → 语音识别 → 大模型整理 → 保存到数据库。
  - ✍️ 文本速记：手动输入文本 → 大模型整理 → 保存到数据库。
  - 📋 历史记录：查看、展开、删除已保存的笔记。

依赖：streamlit, 以及本项目的 asr_engine / note_processor / storage 模块
"""

import logging
import os
import time
from typing import Any

import streamlit as st

# ---- 导入本项目模块 ----
from asr_engine import check_audio_quality, record_audio, transcribe
from note_processor import generate_note
from storage import delete_note, get_all_notes, init_db, save_note

# ---- 日志配置 ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ============================================================
# 页面配置
# ============================================================
st.set_page_config(
    page_title="语音笔记速记助手",
    page_icon="🎙️",
    layout="wide",
)

# ============================================================
# 初始化
# ============================================================

# 数据库初始化（只执行一次）
init_db()

# 检查 API_KEY
api_key: str | None = os.getenv("API_KEY")
has_api_key: bool = bool(api_key)

# ---- 初始化 session_state（类似前端的状态管理）----
defaults: dict[str, Any] = {
    "recording_result": None,       # 录音识别后的原始文本
    "note_result": None,            # generate_note 返回的字典
    "text_input": "",               # 文本速记输入框内容（双向绑定用）
    "text_note_result": None,       # 文本速记的生成结果
    "history_notes": get_all_notes(),  # 历史笔记缓存
}
for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


# ---- 回调：刷新历史记录 ----
def refresh_history() -> None:
    """从数据库重新加载历史笔记列表。"""
    st.session_state["history_notes"] = get_all_notes()


# ---- 回调：删除笔记 ----
def handle_delete(note_id: int) -> None:
    """删除指定笔记并刷新列表。"""
    delete_note(note_id)
    refresh_history()
    st.toast(f"笔记 #{note_id} 已删除", icon="🗑️")


# ============================================================
# 侧边栏
# ============================================================
with st.sidebar:
    st.title("🎙️ 语音笔记速记助手")
    st.markdown("---")

    # ---- 使用说明 ----
    st.subheader("📖 使用说明")
    st.markdown("""
    1. **设置 API Key**（下方查看状态）。
    2. 选择 **🎤 录音速记** 或 **✍️ 文本速记**。
    3. 录音或输入文本后，系统自动生成结构化笔记。
    4. 点击 **保存** 将笔记存入本地数据库。
    """)

    st.markdown("---")

    # ---- API Key 状态 ----
    st.subheader("🔑 API Key 状态")
    if has_api_key:
        masked_key = api_key[:8] + "..." + api_key[-4:] if len(api_key) > 12 else "***"
        st.success(f"已设置（{masked_key}）")
    else:
        st.error("未设置 API_KEY！")
        st.caption("请在项目根目录创建 `.env` 文件并写入：")
        st.code("API_KEY=你的DeepSeek密钥", language="bash")

    st.markdown("---")

    # ---- 语音识别引擎选择 ----
    st.subheader("🎤 语音识别引擎")
    st.session_state["asr_engine"] = st.selectbox(
        "选择语音识别引擎",
        options=["google", "whisper", "aliyun"],
        index=0,
        help="google: 免费但需翻墙\nwhisper: 本地离线\n阿里云: 国内高速",
    )
    st.caption(f"当前引擎：**{st.session_state['asr_engine']}**")

    # ---- 引擎凭据校验（选 Aliyun 时检查密钥是否配齐）----
    if st.session_state["asr_engine"] == "aliyun":
        missing: list[str] = []
        if not os.getenv("ALIYUN_ACCESS_KEY_ID"):
            missing.append("ALIYUN_ACCESS_KEY_ID")
        if not os.getenv("ALIYUN_ACCESS_KEY_SECRET"):
            missing.append("ALIYUN_ACCESS_KEY_SECRET")
        if not os.getenv("ALIYUN_APPKEY"):
            missing.append("ALIYUN_APPKEY")
        if missing:
            st.error(f"⚠️ 缺少阿里云凭据：{', '.join(missing)}")
            st.caption("请在 `.env` 文件中补全上述配置。")

    st.markdown("---")

    # ---- 录音设置（通俗版）----
    st.subheader("🎛️ 录音设置")

    # 环境选择 → 自动映射 VAD 阈值
    env_options: dict[str, int] = {
        "🔇 安静（书房、卧室）": 180,
        "🏠 一般（办公室、客厅）": 300,
        "🔊 嘈杂（咖啡厅、路边）": 500,
    }
    env_label: str = st.radio(
        "你在什么环境录音？",
        options=list(env_options.keys()),
        index=1,  # 默认选「一般」
        help="我帮您自动调好麦克风灵敏度，选最接近的就行",
    )
    vad_threshold_value: int = env_options[env_label]
    st.session_state["vad_threshold"] = vad_threshold_value

    # 说完多久自动停止
    stop_options: dict[str, float] = {
        "短（0.5 秒，适合快速记录）": 0.5,
        "中（1.0 秒，适合正常说话）": 1.0,
        "长（2.0 秒，适合边想边说）": 2.0,
    }
    stop_label: str = st.radio(
        "说完话后多久自动停止？",
        options=list(stop_options.keys()),
        index=0,
        help="你说完话停顿多久后，自动结束录音",
    )
    st.session_state["silence_duration"] = stop_options[stop_label]

    # 显示当前生效的设置（用大白话）
    st.caption(f"当前：**{env_label.split('（')[0]}** 模式，停顿时长 **{stop_options[stop_label]:.1f} 秒**")

    st.markdown("---")

    # ---- 刷新历史按钮 ----
    if st.button("🔄 刷新历史记录", use_container_width=True):
        refresh_history()
        st.rerun()


# ============================================================
# 主界面
# ============================================================
st.title("🎙️ 语音笔记速记助手")
st.caption("说话或输入文字，一键生成结构化笔记 ✨")

# 创建两个 Tab
tab_record, tab_text = st.tabs(["🎤 录音速记", "✍️ 文本速记"])

# ============================================================
# Tab 1：录音速记
# ============================================================
with tab_record:

    st.subheader("🎤 点击按钮开始录音")

    # 提示用户检查 Key
    if not has_api_key:
        st.warning("⚠️ 请先在侧边栏按指引设置 API_KEY 后再使用。")

    # ---- 开始录音按钮 ----
    col_btn, col_status = st.columns([1, 3])
    with col_btn:
        start_pressed: bool = st.button(
            "🔴 开始录音",
            type="primary",
            use_container_width=True,
            disabled=not has_api_key,
        )
    with col_status:
        status_placeholder = st.empty()

    if start_pressed:
        # ---- 步骤 1：录音（使用侧边栏的 VAD 参数）----
        status_placeholder.info("🎧 正在聆听中...")
        with st.spinner("录音中，请说话..."):
            try:
                audio_bytes = record_audio(
                    energy_threshold=st.session_state.get("vad_threshold", 300),
                    silence_duration=st.session_state.get("silence_duration", 1.5),
                )
                audio_duration: float = len(audio_bytes) / (16000 * 2)  # 采样率 * 位宽（字节）
                status_placeholder.success(f"✅ 录音完成（{audio_duration:.1f} 秒）")
            except Exception as e:
                logger.exception("录音失败")
                st.error(f"录音失败：{e}")
                st.stop()

        # ---- 步骤 1.5：音频质量校验 ----
        # 录音太短（< 0.5 秒）或太小，提醒用户重新录
        if audio_duration < 0.5:
            st.warning(f"⚠️ 录音仅 {audio_duration:.1f} 秒，可能没有录到说话内容，请重新录音。")
            st.stop()
        if not check_audio_quality(audio_bytes):
            st.warning("⚠️ 检测到录音音量过低，可能未录到有效内容，请靠近麦克风或提高音量后重试。")
            st.stop()

        # ---- 步骤 2：语音识别 ----
        status_placeholder.info("📝 正在识别语音...")
        with st.spinner("语音转文字中..."):
            raw_text: str = transcribe(audio_bytes, engine=st.session_state.get("asr_engine", "google"))

        # 保存到 session_state
        st.session_state["recording_result"] = raw_text

        # ---- 步骤 3：大模型整理 ----
        if not raw_text.startswith("["):
            # 只有识别成功（不以 [错误]/[未识别] 开头）才调用 LLM
            status_placeholder.info("🤖 正在生成结构化笔记...")
            with st.spinner("大模型整理中..."):
                note = generate_note(raw_text)
            st.session_state["note_result"] = note
        else:
            st.session_state["note_result"] = None

        status_placeholder.empty()

    # ---- 展示结果 ----
    recording_result: str | None = st.session_state.get("recording_result")
    if recording_result:
        # 如果识别本身失败了（[错误]/[未识别] 开头），直接显示
        if recording_result.startswith("["):
            st.markdown("---")
            st.warning(recording_result)
        else:
            st.markdown("---")

            note_result: dict | None = st.session_state.get("note_result")
            if note_result is None:
                # LLM 还没调用（理论上不会进入这里，但保底）
                st.subheader("📝 识别文本")
                st.text_area("识别文本", value=recording_result, height=150, disabled=True)

            elif "error" in note_result:
                # ---- LLM 失败了：原文直接展示 + 重试按钮 ----
                st.warning(f"⚠️ 智能整理暂时失败：{note_result.get('error')}")
                st.info("💡 识别出的原文已保留，无需重新录音，点下方按钮重试即可")

                st.text_area("识别文本", value=recording_result, height=150, disabled=True)

                if st.button("🔄 重新生成结构化笔记", type="primary", key="retry_recording"):
                    with st.spinner("重新整理中..."):
                        retry_note = generate_note(recording_result)
                    st.session_state["note_result"] = retry_note
                    st.rerun()
            else:
                st.markdown("---")
                st.subheader("📋 结构化笔记")

                # 摘要
                summary: str = note_result.get("summary", "")
                if summary:
                    st.info(f"**摘要：** {summary}")

                # 待办事项（复选框列表）
                todos: list = note_result.get("todos", [])
                if todos:
                    st.markdown("**✅ 待办事项：**")
                    for i, todo in enumerate(todos):
                        st.checkbox(todo, key=f"todo_rec_{i}_{hash(todo) % 100000}")

                # 关键词（胶囊样式）
                keywords: list = note_result.get("keywords", [])
                if keywords:
                    st.markdown("**🏷️ 关键词：**")
                    # 用 Streamlit 的标签组件实现胶囊效果
                    cols = st.columns(min(len(keywords), 6))
                    for i, kw in enumerate(keywords):
                        with cols[i % len(cols)]:
                            st.markdown(
                                f"<span style='background:#e0e7ff;color:#3730a3;"
                                f"padding:4px 12px;border-radius:16px;font-size:14px;"
                                f"white-space:nowrap;'>{kw}</span>",
                                unsafe_allow_html=True,
                            )

                # ---- 保存按钮 ----
                st.markdown("---")
                if st.button("💾 保存此笔记", type="secondary", key="save_recording"):
                    try:
                        save_note(recording_result, note_result)
                        st.balloons()
                        st.success("笔记已保存到数据库！")
                        refresh_history()
                    except Exception as e:
                        logger.exception("保存笔记失败")
                        st.error(f"保存失败：{e}")

# ============================================================
# Tab 2：文本速记
# ============================================================
with tab_text:

    st.subheader("✍️ 输入或粘贴文本")
    st.caption("支持手动输入，也可以把其他地方的文字粘贴过来。")

    # 文本输入框
    text_input: str = st.text_area(
        "口述内容",
        placeholder="在此输入你要整理的文字内容...",
        height=200,
        key="text_input_area",
    )

    # ---- 生成按钮 ----
    col_t1, col_t2 = st.columns([1, 4])
    with col_t1:
        generate_pressed: bool = st.button(
            "✨ 生成结构化笔记",
            type="primary",
            use_container_width=True,
            disabled=(not has_api_key or not text_input.strip()),
        )
    with col_t2:
        if not has_api_key:
            st.warning("⚠️ 请先设置 API_KEY")

    if generate_pressed and text_input.strip():
        with st.spinner("大模型整理中..."):
            text_note = generate_note(text_input.strip())
        st.session_state["text_note_result"] = text_note

    # ---- 展示结果 ----
    text_note_result: dict | None = st.session_state.get("text_note_result")
    if text_note_result:
        st.markdown("---")
        st.subheader("📋 结构化笔记")

        if "error" in text_note_result:
            st.warning(f"⚠️ 智能整理暂时失败：{text_note_result.get('error')}")
            if st.button("🔄 重新生成", type="primary", key="retry_text"):
                with st.spinner("重新整理中..."):
                    retry = generate_note(text_input.strip())
                st.session_state["text_note_result"] = retry
                st.rerun()
        else:
            summary_t = text_note_result.get("summary", "")
            if summary_t:
                st.info(f"**摘要：** {summary_t}")

            todos_t: list = text_note_result.get("todos", [])
            if todos_t:
                st.markdown("**✅ 待办事项：**")
                for i, todo in enumerate(todos_t):
                    st.checkbox(todo, key=f"todo_text_{i}_{hash(todo) % 100000}")

            keywords_t: list = text_note_result.get("keywords", [])
            if keywords_t:
                st.markdown("**🏷️ 关键词：**")
                cols = st.columns(min(len(keywords_t), 6))
                for i, kw in enumerate(keywords_t):
                    with cols[i % len(cols)]:
                        st.markdown(
                            f"<span style='background:#e0e7ff;color:#3730a3;"
                            f"padding:4px 12px;border-radius:16px;font-size:14px;"
                            f"white-space:nowrap;'>{kw}</span>",
                            unsafe_allow_html=True,
                        )

            # ---- 保存按钮 ----
            st.markdown("---")
            if st.button("💾 保存此笔记", type="secondary", key="save_text"):
                try:
                    save_note(text_input.strip(), text_note_result)
                    st.balloons()
                    st.success("笔记已保存到数据库！")
                    refresh_history()
                except Exception as e:
                    logger.exception("保存笔记失败")
                    st.error(f"保存失败：{e}")


# ============================================================
# 历史记录区
# ============================================================
st.markdown("---")
st.header("📋 历史笔记")

history_notes: list[dict] = st.session_state.get("history_notes", [])

if not history_notes:
    st.info("还没有保存过笔记。试试录一段话吧！")
else:
    for note in history_notes:
        note_id: int = note["id"]
        with st.expander(
            f"📝 笔记 #{note_id} — {note.get('summary', '无摘要')[:50]}... "
            f"（{note.get('created_at', '')}）"
        ):
            # 原始文本
            st.caption(f"**原始文本：** {note.get('raw_text', '')}")

            # 摘要
            summary_h = note.get("summary", "")
            if summary_h:
                st.info(f"**摘要：** {summary_h}")

            # 待办
            todos_h = note.get("todos", [])
            if todos_h:
                st.markdown("**待办事项：**")
                for t in todos_h:
                    st.markdown(f"- {t}")

            # 关键词
            keywords_h = note.get("keywords", [])
            if keywords_h:
                st.markdown(f"**关键词：** {' · '.join(keywords_h)}")

            # 删除按钮
            col_del = st.columns([1, 1, 1, 1])[3]  # 右对齐
            with col_del:
                st.button(
                    "🗑️ 删除",
                    key=f"del_{note_id}",
                    on_click=handle_delete,
                    args=(note_id,),
                    use_container_width=True,
                )
