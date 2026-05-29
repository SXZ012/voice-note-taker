"""
笔记处理模块 (Note Processor)
==============================
功能：
  调用 DeepSeek 大模型（通过 OpenAI 兼容接口）将口述内容整理为结构化笔记。
  输出包含：摘要、待办事项列表、关键词列表。

依赖：openai, python-dotenv（用于加载 .env 中的 API_KEY）
"""

import json
import logging
import os
import time
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

# ---- 加载 .env 文件中的环境变量 ----
load_dotenv()

# ---- 日志配置 ----
logger = logging.getLogger(__name__)

# ---- DeepSeek 配置 ----
DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL: str = "deepseek-chat"  # 该别名始终指向 DeepSeek 最新版本

# ---- 系统提示词（角色设定）----
SYSTEM_PROMPT: str = (
    "你是一位专业的会议秘书。你的任务是将口述内容整理为结构化笔记。"
    "请严格按照 JSON 格式输出，不要包含任何其他解释。"
)

# ---- 用户提示词模板 ----
USER_PROMPT_TEMPLATE: str = (
    "请从以下口述内容中提取摘要、待办事项和关键词。输出格式示例：\n"
    "{{\n"
    '  "summary": "讨论了下季度市场计划。",\n'
    '  "todos": ["完成市场报告", "联系供应商A"],\n'
    '  "keywords": ["市场计划", "Q4", "供应商"]\n'
    "}}\n\n"
    "如果内容中没有明确的待办事项或关键词，请返回空数组。\n\n"
    "口述内容：\n"
    "{raw_text}"
)


def _get_client() -> OpenAI:
    """
    获取已配置好的 DeepSeek 客户端。

    返回:
        OpenAI: 指向 DeepSeek API 的客户端实例。

    异常:
        ValueError: 未设置 API_KEY 环境变量时抛出。
    """
    api_key: str | None = os.getenv("API_KEY")
    if not api_key:
        raise ValueError(
            "未找到 API_KEY 环境变量。"
            "请在 .env 文件中设置：API_KEY=你的DeepSeek密钥"
        )
    return OpenAI(base_url=DEEPSEEK_BASE_URL, api_key=api_key)


def generate_note(raw_text: str, max_retries: int = 2) -> dict[str, Any]:
    """
    调用 DeepSeek 大模型，将口述文本整理为结构化笔记（带重试）。

    参数:
        raw_text:    用户口述的原始文本（来自语音识别或手动输入）。
        max_retries: 最大重试次数（不含首次），总共最多尝试 1 + max_retries 次。

    返回:
        dict: 包含 "summary"、"todos"、"keywords" 键。
              失败时包含 {"error": "友好提示", "raw": ""}。
    """
    logger.info("开始调用 DeepSeek 生成笔记，原文长度 = %d 字", len(raw_text))

    # ---- 步骤 1：获取客户端 ----
    try:
        client = _get_client()
    except ValueError as e:
        logger.error("客户端初始化失败：%s", e)
        return {"error": "API 密钥未设置，请检查侧边栏的 API Key 状态", "raw": ""}

    # ---- 步骤 2：调用大模型（带指数退避重试）----
    last_error: str = ""
    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                temperature=0.3,
                max_tokens=1024,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": USER_PROMPT_TEMPLATE.format(raw_text=raw_text)},
                ],
            )
            break  # 成功，跳出重试循环
        except Exception as e:
            last_error = str(e)
            if attempt < max_retries:
                delay: float = 2 ** attempt  # 指数退避：1s → 2s
                logger.warning("DeepSeek API 调用失败（第 %d/%d 次）：%s，%.0f 秒后重试",
                               attempt + 1, max_retries + 1, e, delay)
                time.sleep(delay)
            else:
                logger.exception("DeepSeek API 调用失败，已用完所有重试次数")
                return {"error": "笔记生成失败，请稍后重试", "raw": ""}

    # ---- 步骤 3：提取返回内容 ----
    response_content: str = response.choices[0].message.content or "{}"
    logger.debug("模型原始返回：%s", response_content)

    # ---- 步骤 4：解析 JSON ----
    try:
        result: dict[str, Any] = json.loads(response_content)
        normalized: dict[str, Any] = {
            "summary": result.get("summary", ""),
            "todos": result.get("todos", []),
            "keywords": result.get("keywords", []),
        }
        logger.info("笔记生成成功：摘要=%d字, 待办=%d项, 关键词=%d个",
                     len(normalized["summary"]),
                     len(normalized["todos"]),
                     len(normalized["keywords"]))
        return normalized

    except json.JSONDecodeError:
        logger.error("JSON 解析失败，原始内容：%s", response_content[:200])
        return {"error": "笔记解析失败，请重新生成", "raw": response_content[:500]}
