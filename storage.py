"""
数据存储模块 (Storage)
=======================
功能：
  使用 SQLite 本地数据库持久化保存语音笔记。
  提供笔记的增、查、删操作。

依赖：sqlite3（Python 内置）
"""

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

# ---- 数据库文件路径（放在项目根目录）----
DB_PATH: Path = Path(__file__).parent / "notes.db"

# ---- 日志配置 ----
logger = logging.getLogger(__name__)


def init_db() -> None:
    """
    初始化数据库：创建 notes 表（如果尚不存在）。

    表结构：
        id         → INTEGER 主键，自增
        raw_text   → TEXT    原始口述文本
        summary    → TEXT    大模型生成的摘要
        todos      → TEXT    待办事项（JSON 数组字符串）
        keywords   → TEXT    关键词  （JSON 数组字符串）
        created_at → TEXT    创建时间戳
    """
    logger.info("初始化数据库：%s", DB_PATH)
    # connect 会自动创建文件
    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            raw_text   TEXT    NOT NULL DEFAULT '',
            summary    TEXT    NOT NULL DEFAULT '',
            todos      TEXT    NOT NULL DEFAULT '[]',
            keywords   TEXT    NOT NULL DEFAULT '[]',
            created_at TEXT    NOT NULL DEFAULT ''
        )
    """)

    conn.commit()
    conn.close()
    logger.info("数据库初始化完成。")


def save_note(raw_text: str, note_dict: dict[str, Any]) -> int:
    """
    保存一条笔记到数据库。

    参数:
        raw_text:  原始口述文本。
        note_dict: generate_note() 返回的字典，预期包含 summary / todos / keywords。

    返回:
        int: 新插入笔记的 ID。
    """
    # 确保数据库已初始化
    if not DB_PATH.exists():
        init_db()

    logger.info("保存新笔记，原文长度 = %d 字", len(raw_text))

    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()

    # 将列表字段序列化为 JSON 字符串存储
    cursor.execute(
        """
        INSERT INTO notes (raw_text, summary, todos, keywords, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            raw_text,
            note_dict.get("summary", ""),
            json.dumps(note_dict.get("todos", []), ensure_ascii=False),
            json.dumps(note_dict.get("keywords", []), ensure_ascii=False),
            time.strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )

    note_id: int = cursor.lastrowid or 0
    conn.commit()
    conn.close()
    logger.info("笔记已保存，ID = %d", note_id)
    return note_id


def get_all_notes(limit: int = 50) -> list[dict[str, Any]]:
    """
    查询最近的笔记列表。

    参数:
        limit: 最多返回多少条。默认 50。

    返回:
        list[dict]: 笔记字典列表，按 id 倒序排列（最新的在前）。
                    每个字典包含 id, raw_text, summary, todos, keywords, created_at。
    """
    if not DB_PATH.exists():
        init_db()

    conn = sqlite3.connect(str(DB_PATH))
    # 让查询结果能以字典形式访问列名
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute(
        "SELECT * FROM notes ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    rows = cursor.fetchall()
    conn.close()

    # 将 Row 对象转为普通字典，并反序列化 JSON 字段
    notes: list[dict[str, Any]] = []
    for row in rows:
        note = dict(row)
        # 把 JSON 字符串还原为 Python 列表
        try:
            note["todos"] = json.loads(note["todos"])
        except (json.JSONDecodeError, TypeError):
            note["todos"] = []
        try:
            note["keywords"] = json.loads(note["keywords"])
        except (json.JSONDecodeError, TypeError):
            note["keywords"] = []
        notes.append(note)

    logger.debug("查询到 %d 条笔记（limit=%d）", len(notes), limit)
    return notes


def delete_note(note_id: int) -> bool:
    """
    根据 ID 删除一条笔记。

    参数:
        note_id: 要删除的笔记 ID。

    返回:
        bool: 删除成功返回 True，未找到对应笔记返回 False。
    """
    if not DB_PATH.exists():
        logger.warning("数据库文件不存在，无需删除。")
        return False

    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()

    cursor.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    conn.commit()

    deleted_count: int = cursor.rowcount  # 受影响的行数
    conn.close()

    if deleted_count > 0:
        logger.info("已删除笔记 ID=%d", note_id)
        return True
    else:
        logger.warning("未找到 ID=%d 的笔记，删除失败。", note_id)
        return False
