"""双击就能开的图形界面入口。

为什么不用 jot-gui.cmd：
  .cmd 是批处理脚本，很多安全软件会拦它；而且双击时会先闪一个黑框。
  这个 .pyw 由 pythonw.exe 直接运行——不开控制台，也不需要设 PYTHONPATH，
  路径在脚本里自己算。

出错时不会「闪一下就没」：会弹一个系统对话框，把错误贴出来。
"""

from __future__ import annotations

import ctypes
import pathlib
import sys
import traceback

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))


def _alert(message: str) -> None:
    """没有控制台，就把错误弹出来，别让人一脸茫然。"""
    try:
        ctypes.windll.user32.MessageBoxW(0, message, "JotTodo 启动失败", 0x10)
    except Exception:  # noqa: BLE001 - 连对话框都弹不出来就算了
        pass


def main() -> int:
    try:
        from jot_todo.gui.app import main as gui_main
    except Exception:
        _alert(
            "找不到程序文件。\n\n"
            f"应该在：{SRC}\n\n"
            "请确认这个快捷方式指向的是 JotTodo 文件夹里的 jot-gui.pyw。\n\n"
            + traceback.format_exc(limit=4)
        )
        return 1

    try:
        return gui_main()
    except Exception:
        _alert("运行出错：\n\n" + traceback.format_exc(limit=8))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
