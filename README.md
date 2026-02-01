# moBaiDe

Python 笔试题项目：基于 Cursor 对话记录导出的脚本与文档。

## 项目结构

- `mobaide.txt` - 笔试题说明
- `interview/` - 面试/笔试相关
  - `read_cursor_chat.py` - Cursor 对话记录导出脚本
  - `设计思路和研发过程文档.md` - 设计思路与研发过程
  - `cursor_chat_exports/` - 导出的对话记录 Markdown

## 环境

- Python 3.8+
- 仅使用 Python 标准库，见 `interview/requirements.txt`

## 使用

在 `interview/` 目录下运行脚本读取 Cursor 对话数据库并导出为 Markdown。
