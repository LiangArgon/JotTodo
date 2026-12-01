"""核心逻辑层：纯逻辑，零 I/O，零 `datetime.now()`（时刻一律由调用方注入）。

依赖约定：本包不得 import store / cli，也不得 import 任何第三方库。
"""
