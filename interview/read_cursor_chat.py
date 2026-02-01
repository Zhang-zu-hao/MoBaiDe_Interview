#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cursor 对话记录导出脚本
功能：读取 Cursor 原生对话记录数据库，导出为 Markdown 格式文档

依赖库：Python 标准库 (sqlite3, json, os, datetime, collections)
Python 版本：3.8+

安装命令：无需额外安装，仅使用 Python 标准库
"""

import sqlite3
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict


def get_cursor_db_path():
    """
    获取 Cursor 对话记录数据库路径（跨平台适配）
    Windows: %APPDATA%\\Cursor\\User\\globalStorage\\state.vscdb
    macOS/Linux: ~/Library/Application Support/Cursor/User/globalStorage/state.vscdb
    注意：原脚本中的 stata.vscdb 为拼写错误，正确为 state.vscdb
    """
    if os.name == 'nt':  # Windows
        appdata = os.environ.get('APPDATA', os.path.expanduser('~') + r'\AppData\Roaming')
        db_path = os.path.join(appdata, 'Cursor', 'User', 'globalStorage', 'state.vscdb')
    else:  # macOS/Linux
        cursor_dir = Path.home() / 'Library/Application Support/Cursor'
        db_path = cursor_dir / 'User/globalStorage/state.vscdb'
        db_path = str(db_path)
    return db_path


def get_workspace_storage_path():
    """获取 workspaceStorage 路径，用于读取各工作区的对话"""
    if os.name == 'nt':
        appdata = os.environ.get('APPDATA', os.path.expanduser('~') + r'\AppData\Roaming')
        base = os.path.join(appdata, 'Cursor', 'User', 'workspaceStorage')
    else:
        base = str(Path.home() / 'Library/Application Support/Cursor/User/workspaceStorage')
    return base


def format_timestamp(timestamp):
    """格式化时间戳为可读格式"""
    if timestamp is None:
        return None
    try:
        ts = float(timestamp)
        if ts > 1e12:  # 毫秒级时间戳
            ts = ts / 1000
        return datetime.fromtimestamp(ts)
    except (ValueError, TypeError, OSError):
        return None


def decode_value(val):
    """解码数据库中的值，支持 bytes 和 str"""
    if val is None:
        return None
    if isinstance(val, bytes):
        try:
            return val.decode('utf-8')
        except UnicodeDecodeError:
            return val.decode('latin-1', errors='replace')
    return val


def extract_text_from_bubble(bdata):
    """从 bubble 数据中提取文本内容"""
    if not isinstance(bdata, dict):
        return str(bdata) if bdata else ''
    text = bdata.get('text') or bdata.get('content') or bdata.get('message')
    if text is None:
        return ''
    if isinstance(text, list):
        parts = []
        for item in text:
            if isinstance(item, dict):
                parts.append(item.get('text', item.get('content', str(item))))
            else:
                parts.append(str(item))
        return ''.join(parts)
    return str(text).strip()


def get_bubble_content(cur, composer_id, bubble_id, server_bubble_id=None):
    """从 cursorDiskKV 中获取 bubble 的文本内容"""
    # Cursor 存储的 key 格式: bubbleId:composerId:bubbleId 或 bubbleId:composerId:serverBubbleId
    patterns = [
        f'bubbleId:{composer_id}:{bubble_id}',
        f'bubbleId:{bubble_id}:{composer_id}',
        f'bubbleId:{bubble_id}',
    ]
    if server_bubble_id:
        patterns.insert(0, f'bubbleId:{composer_id}:{server_bubble_id}')
        patterns.insert(1, f'bubbleId:{server_bubble_id}:{composer_id}')
    for pat in patterns:
        cur.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (pat,))
        row = cur.fetchone()
        if row and row[0]:
            try:
                val = decode_value(row[0])
                data = json.loads(val)
                return extract_text_from_bubble(data)
            except (json.JSONDecodeError, TypeError):
                return str(row[0])[:500] if row[0] else ''
    # 模糊匹配
    cur.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE ? AND length(key) < 120", (f'%{bubble_id}%',))
    for k, v in cur.fetchall():
        if v:
            try:
                val = decode_value(v)
                data = json.loads(val)
                text = extract_text_from_bubble(data)
                if text and len(text) > 1:
                    return text
            except (json.JSONDecodeError, TypeError):
                pass
    return ''


def read_from_global_storage(conn, days_limit=30):
    """
    从 globalStorage/state.vscdb 的 composerData 和 cursorDiskKV 中提取对话
    Cursor 新版本结构：composerData 包含 fullConversationHeadersOnly（消息头列表），
    实际内容存储在 cursorDiskKV 的 bubbleId 条目中
    """
    cur = conn.cursor()
    cutoff_time = (datetime.now() - timedelta(days=days_limit)).timestamp() * 1000
    chat_topics = defaultdict(list)

    try:
        cur.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'")
    except sqlite3.OperationalError:
        return chat_topics

    for key, val in cur.fetchall():
        try:
            val_str = decode_value(val)
            if not val_str:
                continue
            data = json.loads(val_str)
        except (json.JSONDecodeError, TypeError):
            continue

        composer_id = data.get('composerId') or ''
        headers = data.get('fullConversationHeadersOnly', [])
        created_at = data.get('createdAt', 0) or 0

        if not headers or len(headers) < 1:
            continue

        # 过滤过旧的对话
        if created_at and created_at < cutoff_time:
            continue

        # 使用 composerId 和创建时间作为主题标识
        ts_str = format_timestamp(created_at)
        topic_name = f"对话_{ts_str.strftime('%Y%m%d_%H%M') if ts_str else composer_id[:8] or 'unknown'}"

        for h in headers:
            bubble_id = h.get('bubbleId')
            server_bubble_id = h.get('serverBubbleId')
            msg_type = h.get('type', 1)
            role = 'user' if msg_type == 1 else 'assistant'

            content = get_bubble_content(cur, composer_id or '', bubble_id or '', server_bubble_id)
            if not content or len(content.strip()) < 2:
                continue

            msg_time = h.get('timestamp') or h.get('createdAt') or created_at
            formatted_time = format_timestamp(msg_time)

            chat_topics[topic_name].append({
                'time': formatted_time,
                'role': role,
                'content': content,
                'topic': topic_name,
                'raw_timestamp': msg_time
            })

    return chat_topics


def read_from_item_table(conn, days_limit=30):
    """
    从 ItemTable 和 cursorDiskKV 中提取可能存在的旧格式对话
    兼容原脚本中提到的 messages 数组等结构
    """
    cur = conn.cursor()
    cutoff = datetime.now() - timedelta(days=days_limit)
    chat_topics = defaultdict(list)

    def extract_messages(obj, topic=None, parent_ts=None):
        if not isinstance(obj, dict):
            return
        current_ts = None
        for tk in ['timestamp', 'messageTime', 'createdAt', 'created_at', 'time']:
            if tk in obj and obj[tk]:
                current_ts = obj[tk]
                break
        current_ts = current_ts or parent_ts
        topic = topic or obj.get('topic') or obj.get('title') or obj.get('name') or '未分类对话'

        if 'messages' in obj and isinstance(obj['messages'], list):
            for msg in obj['messages']:
                if isinstance(msg, dict):
                    try:
                        msg_time = msg.get('timestamp', current_ts)
                        ft = format_timestamp(msg_time)
                        if ft and ft >= cutoff:
                            role = msg.get('role', 'user' if 'user' in str(msg.get('text', '')).lower() else 'assistant')
                            text = (msg.get('text') or msg.get('content') or '').strip()
                            if text:
                                chat_topics[topic].append({
                                    'time': ft, 'role': role, 'content': text,
                                    'topic': topic, 'raw_timestamp': msg_time
                                })
                    except Exception:
                        pass

        if 'text' in obj and obj['text']:
            ft = format_timestamp(current_ts)
            if ft and ft >= cutoff:
                role = obj.get('role', 'user')
                text = str(obj['text']).strip()
                if text:
                    chat_topics[topic].append({
                        'time': ft, 'role': role, 'content': text,
                        'topic': topic, 'raw_timestamp': current_ts
                    })

        for k, v in obj.items():
            if k != 'messages' and isinstance(v, (dict, list)):
                try:
                    if isinstance(v, dict):
                        extract_messages(v, topic, current_ts)
                    else:
                        for item in v:
                            if isinstance(item, dict):
                                extract_messages(item, topic, current_ts)
                except Exception:
                    pass

    for table in ['ItemTable', 'cursorDiskKV']:
        try:
            cur.execute(f"SELECT key, value FROM {table}")
            for key, val in cur.fetchall():
                try:
                    val_str = decode_value(val)
                    if val_str and (val_str.startswith('{') or val_str.startswith('[')):
                        data = json.loads(val_str)
                        extract_messages(data) if isinstance(data, dict) else None
                except json.JSONDecodeError:
                    continue
        except sqlite3.OperationalError:
            continue

    return chat_topics


def read_from_workspace_storage(ws_base_path, days_limit=30):
    """从各 workspace 的 state.vscdb 中读取 aiService.prompts 等"""
    chat_topics = defaultdict(list)
    cutoff = datetime.now() - timedelta(days=days_limit)

    if not os.path.isdir(ws_base_path):
        return chat_topics

    for ws_id in os.listdir(ws_base_path)[:20]:  # 限制扫描数量
        db_path = os.path.join(ws_base_path, ws_id, 'state.vscdb')
        if not os.path.isfile(db_path):
            continue
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT key, value FROM ItemTable WHERE key IN ('aiService.prompts', 'workbench.panel.aichat.view.aichat.chatdata')")
            for key, val in cur.fetchall():
                try:
                    val_str = decode_value(val)
                    data = json.loads(val_str)
                    topic = f"工作区_{ws_id[:8]}"
                    if isinstance(data, list):
                        for i, item in enumerate(data):
                            if isinstance(item, dict):
                                text = item.get('text', '').strip()
                                if text:
                                    ts = item.get('timestamp', item.get('createdAt'))
                                    ft = format_timestamp(ts) if ts else datetime.now()
                                    if ft >= cutoff:
                                        chat_topics[topic].append({
                                            'time': ft, 'role': 'user',
                                            'content': text, 'topic': topic,
                                            'raw_timestamp': ts or 0
                                        })
                except (json.JSONDecodeError, TypeError):
                    pass
            conn.close()
        except Exception:
            pass

    return chat_topics


def merge_and_sort_topics(*topic_dicts):
    """合并多个来源的 chat_topics，并按时间排序"""
    merged = defaultdict(list)
    for d in topic_dicts:
        for topic, msgs in d.items():
            merged[topic].extend(msgs)

    for topic in merged:
        msgs = merged[topic]
        merged[topic] = sorted(msgs, key=lambda m: (
            m['time'] if m['time'] else datetime.min,
            m.get('raw_timestamp') or 0
        ))

    return merged


def export_to_markdown(chat_topics, output_dir="cursor_chat_exports", min_messages=15):
    """
    将对话记录导出为 Markdown 格式
    格式要求：
    - 每个对话主题作为一级标题（# 主题名）
    - 每条消息的时间+角色作为二级标题（## 时间 - 角色）
    - 消息内容直接写在二级标题下方
    - 每条消息之间用"---"分隔
    """
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f'cursor_chat_history_{datetime.now().strftime("%Y%m%d_%H%M%S")}.md')

    lines = ["# Cursor AI 对话记录导出\n", f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"]
    total_count = 0

    # 优先导出包含用户和AI对话的主题，再按消息数量排序
    def topic_priority(item):
        topic, msgs = item
        has_user = any(m.get('role') == 'user' for m in msgs)
        has_ai = any(m.get('role') == 'assistant' for m in msgs)
        # 同时包含用户和AI的主题优先
        score = (10 if (has_user and has_ai) else 0) - len(msgs)  # 负号使数量多的靠前
        return (-(10 if (has_user and has_ai) else 0), -len(msgs))
    sorted_topics = sorted(chat_topics.items(), key=topic_priority)

    for topic, messages in sorted_topics:
        if not messages:
            continue
        if total_count >= min_messages * 10:  # 限制最多导出 150 条左右，防止文件过大
            break
        lines.append(f"\n# {topic}\n\n")
        for msg in messages:
            ft = msg['time']
            time_str = ft.strftime('%Y-%m-%d %H:%M:%S') if ft else '未知时间'
            role_cn = '用户' if msg['role'] == 'user' else 'AI'
            lines.append(f"## {time_str} - {role_cn}\n\n")
            content = (msg.get('content') or '').replace('\r\n', '\n').strip()
            lines.append(content + "\n\n---\n\n")
            total_count += 1

    with open(output_file, 'w', encoding='utf-8') as f:
        f.writelines(lines)

    return output_file, total_count


def read_cursor_chat(days_limit=30, output_dir="cursor_chat_exports"):
    """主函数：读取 Cursor 对话并导出为 Markdown"""
    db_path = get_cursor_db_path()
    conn = None

    if not os.path.isfile(db_path):
        print(f"错误：未找到 Cursor 数据库文件: {db_path}")
        print("请确认已安装 Cursor 并有对话记录。")
        return None

    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as e:
        print(f"数据库连接错误: {e}")
        return None

    try:
        topics1 = read_from_global_storage(conn, days_limit)
        topics2 = read_from_item_table(conn, days_limit)
        conn.close()

        ws_path = get_workspace_storage_path()
        topics3 = read_from_workspace_storage(ws_path, days_limit)

        merged = merge_and_sort_topics(topics1, topics2, topics3)
        output_file, count = export_to_markdown(merged, output_dir)

        print(f"导出成功！共导出 {count} 条消息到: {output_file}")
        return output_file

    except sqlite3.Error as e:
        print(f"数据库错误: {e}")
        return None
    except Exception as e:
        print(f"程序执行出错: {e}")
        import traceback
        traceback.print_exc()
        return None
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    # 输出目录默认在脚本所在目录下
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(script_dir, "cursor_chat_exports")
    read_cursor_chat(days_limit=90, output_dir=output_dir)  # 放宽到 90 天以获取足够记录
