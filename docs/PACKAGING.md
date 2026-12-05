# 打包成 exe：让没装 Python 的人也能双击运行

> 目标：把项目打成一个 `JotTodo.exe`，拷到任何 Windows 电脑上双击就能用，不需要装 Python。
>
> 工具：[PyInstaller](https://pyinstaller.org/)。它会把解释器、标准库（含 tkinter）和本项目代码塞进一个可执行文件。

---

## 前提

| 项 | 要求 |
|---|---|
| 打包平台 | **必须在 Windows 上打包**（PyInstaller 不跨平台：在 Windows 上打的包只能在 Windows 跑） |
| 打包机 | 需要有 Python 3.10+ 和 tkinter（就是从 python.org 正常安装的那种） |
| 网络 | 第一次要联网装 PyInstaller（之后可离线打包） |

---

## 一、装 PyInstaller

在 PowerShell 里：

```powershell
cd "<项目文件夹>"
python -m pip install --upgrade pip
python -m pip install pyinstaller
pyinstaller --version
```

看到版本号（例如 `6.x`）就成功了。

> 这一步**不能**在受限环境里做（会连不上 pypi）。你自己的电脑能上 GitHub，一般也能装。

---

## 二、一条命令打包（推荐 `--onedir`）

```powershell
cd "<项目文件夹>"
pyinstaller --noconfirm --clean --onedir --windowed `
  --name JotTodo `
  --icon docs/jottodo.ico `
  --paths src `
  jot-gui.pyw
```

参数含义：

| 参数 | 作用 |
|---|---|
| `--onefile` | 只产出一个 exe（启动会略慢，因为要先解压到临时目录） |
| `--windowed` | 双击时不弹黑色控制台窗口（GUI 程序必须加） |
| `--name JotTodo` | 生成的 exe 就叫 `JotTodo.exe` |
| `--icon docs/jottodo.ico` | 用仓库里的图标 |
| `--paths src` | 让 PyInstaller 找到 `jot_todo` 包 |

**产物**：`dist\JotTodo.exe`（约 12–25 MB，取决于 Python 版本）。

---

## 关于 `--onefile` 的一个坑（本机实测）

先试过 `--onefile`（单文件），双击后**没有窗口**，只弹一个标题为 `Error` 的对话框：

```
Failed to extract VCRUNTIME140.dll: failed to open target file!
fopen: Permission denied
```

原因：`--onefile` 每次启动都要把自己解压到 `%TEMP%\_MEIxxxx`，
这一步被安全软件/权限策略挡住了。换 `--onedir`（文件夹形态）后**直接正常**，
而且启动更快、被杀软误报的概率也低。

结论：

| 形态 | 启动 | 体积 | 被拦风险 |
|---|---|---|---|
| `--onefile` | 每次解压，慢 1–2 秒 | 单文件 ~13 MB | 高（要写 %TEMP%） |
| `--onedir` | 直接加载 | 文件夹 ~27 MB（压成 zip 12.8 MB） | 低 |

发布时把 `dist\JotTodo\` 这个文件夹**整个压成 zip**：

```powershell
Compress-Archive -Path "dist\JotTodo\*" -DestinationPath "dist\JotTodo-v1.2.0-win64.zip"
```

用户解压后双击里面的 `JotTodo.exe` 即可，**不需要装 Python**。

## 三、验证

1. 双击 `dist\JotTodo.exe`，窗口应该直接打开；
2. 记一条待办、打个钩，确认能写数据；
3. 把这个 exe **拷到一台没装 Python 的电脑**上再双击一次——这才是真正的验收。

---

## 四、上传到 GitHub Release

1. 打开 `https://github.com/<你的用户名>/JotTodo/releases`
2. 找到 `v1.2.0` 那个 Release，点 **Edit**
3. 把 `dist\JotTodo.exe` 拖进 **Attach binaries** 区域
4. **Update release**

之后别人在发布页上就能直接下载 exe 了。

---

## 五、常见问题

| 现象 | 原因 / 解决 |
|---|---|
| 双击后一闪而过 | 去掉 `--windowed` 重新打包，用命令行运行看报错 |
| 弹出 `Error: Failed to extract VCRUNTIME140.dll ... Permission denied` | 用了 `--onefile` 且 %TEMP% 被拦；改用 `--onedir` |
| `ModuleNotFoundError: tkinter` | 打包机的 Python 没装 tkinter；重装 Python 时勾选 tcl/tk |
| 杀毒软件报毒 | PyInstaller 打的包常被误报（自解压结构）；加白名单，或改用 `--onedir` 并整体签名 |
| 启动慢 1–2 秒 | `--onefile` 的正常代价；想快就换 `--onedir`（产物是文件夹） |
| 窗口打开但没有图标 | 检查 `--icon` 路径；ico 必须含多种尺寸（仓库里的已包含 16–256） |
| 数据会丢吗 | 不会。exe 仍然读写 `C:\Users\<你>\.jottodo\` |

---

## 六、和源码版的关系

| 形态 | 适合谁 | 缺点 |
|---|---|---|
| 源码 + `jot-gui.pyw` | 有 Python 的人、评阅老师 | 要先装 Python |
| `JotTodo.exe` | 普通用户、发给同学 | 体积大、可能被误报、只能 Windows |
| `pip install -e .` | 开发者 | 需要 pip 与网络 |

建议**两种都留着**：Release 里同时挂 exe 和源码 zip。

---

## 七、可选：命令行版也打一个

```powershell
pyinstaller --noconfirm --clean --onefile --console --name jot --paths src jot.cmd
```

> 注意：`jot.cmd` 是批处理，PyInstaller 不能直接打包它。
> 正确做法是给命令行入口写一个 `.py`：

```python
# jot_cli_entry.py
import sys
from jot_todo.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
```

再打包：

```powershell
pyinstaller --noconfirm --clean --onefile --console --name jot --paths src jot_cli_entry.py
```

---

## 八、SmartScreen 提示怎么处理

未签名的 exe 在别人电脑上首次运行，会弹「Windows 已保护你的电脑 / 发布者未知」。

| 情况 | 处理 |
|---|---|
| 从浏览器下载的 zip 解压出来的 | 在解压目录执行 `Get-ChildItem -Recurse | Unblock-File`，去掉 Mark-of-the-Web |
| 仍提示 | 点「更多信息」→「仍要运行」 |
| 自己本地打包的 exe | 本来就没有 MOTW，属性里也没有「解除锁定」；只能点「仍要运行」，或关闭「检查应用和文件」 |
| 想彻底不提示 | 只有代码签名证书（EV，约千元/年）；自签名没用 |

关掉 SmartScreen 的应用检查：设置 → 隐私和安全性 → Windows 安全中心 →
应用和浏览器控制 → 基于声誉的保护 → 设置 → 关闭「检查应用和文件」。
（可逆，但会同时降低其它程序的保护。）

**所以发布时建议两种都给**：源码 zip（零提示）+ exe zip（需一次点击）。
