"""TallyTodo：把「这段时间内我要做完」做成有到期时刻的承诺。

本包在「第 0 步（口径冻结）」阶段只有包声明，尚无实现。
设计文档见仓库根目录 docs/DESIGN.md。

分层约定（依赖单向，禁止反向 import）：
    cli  ->  store  ->  core
    core 不 import 任何上层，也不直接调用 datetime.now()（时钟必须注入）。
"""

__version__ = "0.1.0"
