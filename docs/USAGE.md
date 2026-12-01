# 怎么用 JotTodo（照着敲就行）

> 面向第一次用命令行的人写。不需要懂编程，只要会复制粘贴、会看输出。

---

## 1. 在哪里敲：先打开一个终端窗口

### 方法 A（推荐，不用打那串中文路径）

1. 打开资源管理器，进到 `D:\User\Desktop\学习资料\计概\计概大作业\JotTodo`
2. 点一下**地址栏**（就是显示路径的那一长条），把里面的字全删掉
3. 输入 `powershell`，回车
4. 会弹出一个窗口，提示符是 `PS D:\User\Desktop\学习资料\计概\计概大作业\JotTodo>`

看到这个提示符，就说明你已经站在项目目录里了，可以开始敲。

### 方法 B（先开窗口再进去）

1. 按 `Win` 键，输入 `powershell`，回车
2. 敲这一行（注意引号是英文的）：

```powershell
cd "D:\User\Desktop\学习资料\计概\计概大作业\JotTodo"
```

### 怎么确认自己在对的地方（**这一步最容易错，务必看**）

看提示符**最后一段**是不是 `JotTodo`：

```
PS D:\User\Desktop\学习资料\计概\计概大作业\JotTodo>     ✅ 对了，可以开始
PS D:\User\Desktop\学习资料\计概\计概大作业>             ❌ 差一层，敲 cd JotTodo
PS C:\Users\你的用户名>                                  ❌ 差很远，见方法 B
```

差一层的时候，敲这一条就进去了（不用打中文路径）：

```powershell
cd JotTodo
```

另一种确认方式：敲 `dir` 回车，能看到 `jot.cmd`、`src`、`docs`、`README.md` 这些就对了。

> 为什么会踩这个坑：`.\jot.cmd` 里的 `.\` 意思是「当前目录」。站错目录时，PowerShell 会说
> 「无法将“.\jot.cmd”项识别为 cmdlet、函数、脚本文件或可运行程序的名称」——**它不是在说程序坏了，只是在说这个文件夹里没有它**。

---

## 2. 三条必须知道的规矩

| 规矩 | 说明 |
|---|---|
| **命令前面要加 `.\`** | PowerShell 不会自动在当前目录里找程序。所以必须敲 `.\jot.cmd`，只敲 `jot.cmd` 会报「不是内部或外部命令」 |
| **内容里有空格就用英文双引号包起来** | `.\jot.cmd add "写 计概 大作业"` 可以；`.\jot.cmd add 写 计概 大作业` 会被当成三条内容 |
| **引号必须是英文 `"`** | 中文引号 `“”` 不算引号，会原样当成文字 |

---

## 3. 第一次上手：照着敲这 8 条

每敲完一条按回车，看到输出就成功了，再敲下一条。

### 第 1 条：看看有哪些命令

```powershell
.\jot.cmd -h
```

会列出 `add / list / show / star / unstar / done / undone` 七个命令，每个后面有一句中文说明。

### 第 2 条：记一条待办

```powershell
.\jot.cmd add "写计概报告" --ddl 明天 --imp 4 --est 90
```

意思是：记下「写计概报告」，截止时间是**明天**，重要程度 4 星，预估要花 90 分钟。

预期输出：

```
已记下 #1「写计概报告」，ddl 12-03 23:59
  想圈出时间就说：jot star 1 --level 1
```

那个 **#1** 就是它的编号，后面所有命令都用这个数字指代它。

### 第 3 条：看清单

```powershell
.\jot.cmd list
```

预期输出（最左边那列就是编号）：

```
ID  标题          ddl          重要   预估  状态    星标
--  ------------  -----------  -----  ----  ------  ----
1   写计概报告    12-03 23:59  ★★★★☆  90m   未完成
```

### 第 4 条：给它一个期限（这是核心功能）

```powershell
.\jot.cmd star 1 --level 1
```

意思是：**我承诺今天（12-02 23:59 之前）做完 #1**。

`--level` 三个档位：

| level | 含义 | 到期时刻 |
|---|---|---|
| `1` | 今天 | 今天 23:59:59 |
| `2` | 这周 | 本周日 23:59:59 |
| `3` | 自定义 | 必须再用 `--window` 指定，例如 `--window 4h` |

**到期没做完，就会被记一次违约。** 这是它和普通待办清单的区别。

### 第 5 条：再看一次清单

```powershell
.\jot.cmd list
```

「星标」那一列会多出 `L1 23.5h` 这样的东西，表示：今天这档的承诺，还剩 23.5 小时。

### 第 6 条：打钩

```powershell
.\jot.cmd done 1
```

预期输出：

```
✓ 完成「写计概报告」
  L1「今天」承诺达成 ✓
```

### 第 7 条：看这条的详情（承诺流水）

```powershell
.\jot.cmd show 1
```

会列出它什么时候记的、ddl、完成时间，以及每条承诺的结局（完成 / 违约 / 改期 / 取消）。

### 第 8 条：连做完的一起看

```powershell
.\jot.cmd list --all
```

不加 `--all` 只看没做完的。加 `--star` 则只看有星标的。

---

## 4. 七个命令分别是什么意思

| 命令 | 中文含义 | 例子 |
|---|---|---|
| `add` | 记一条新的 | `.\jot.cmd add "交作业" --imp 5` |
| `list` | 看清单 | `.\jot.cmd list --star` |
| `show` | 看某一条的详情 | `.\jot.cmd show 1` |
| `star` | 给它一个期限 = 许下承诺 | `.\jot.cmd star 1 --level 2` |
| `unstar` | 收回承诺（不算违约，但算改期） | `.\jot.cmd unstar 1` |
| `done` | 打钩（记下完成时刻） | `.\jot.cmd done 1` |
| `undone` | 取消打钩（打错了用） | `.\jot.cmd undone 1` |

---

## 5. 参数是什么意思

| 参数 | 用在哪 | 含义 | 能写什么 |
|---|---|---|---|
| `--ddl` | `add` | 截止时间 | `4h`、`90m`、`今天`、`明天`、`后天`、`2026-12-05`、`"2026-12-05 18:00"` |
| `--imp` | `add` | 重要程度 | `1`～`5`，默认 3 |
| `--est` | `add` | 预估用时 | 分钟数，如 `90` |
| `--level` | `star` / `unstar` | 承诺档位 | `1` 今天 / `2` 这周 / `3` 自定义 |
| `--window` | `star` | 自定义到期时间 | `4h`、`90m`、`明天`、`"2026-12-05 18:00"` |
| `--star` | `list` | 只列有星标的 | — |
| `--all` | `list` | 连已完成的也列 | — |

> ⚠️ `--ddl 今天下午`、`--ddl 本周五` 这类中文词条**还没做**，属于第 3 步的内容。现在只能用上面表里那几种。

---

## 6. 出问题了对照着看

| 你看到 | 原因 | 怎么办 |
|---|---|---|
| `无法将".\jot.cmd"项识别为 cmdlet、函数、脚本文件或可运行程序的名称` | **站错目录**（最常见），或忘了 `.\` | 看提示符最后一段是不是 `JotTodo`；不是就 `cd JotTodo` |
| `错误：找不到任务 #5` | 编号写错了 | 先 `.\jot.cmd list` 看最左列的编号 |
| `错误：L3（自定义）必须用 --window` | 3 档没给到期时间 | 加 `--window 4h` 之类 |
| `python : 无法将"python"项识别为...` | Python 没装或没加进 PATH | 重装 Python 时勾选 "Add python.exe to PATH" |
| 中文变成乱码 | 老式 cmd 窗口编码问题 | 敲 `chcp 65001` 再试，或改用 PowerShell 新窗口 |
| 提示 `找不到路径` | 不在项目目录里 | 见第 1 节，重新打开终端 |

---

## 7. 每次都要敲 `.\jot.cmd` 很烦？两行解决

PowerShell 支持在启动时加载一段自己的脚本（`$PROFILE`）。在里头放一个叫 `jot` 的函数，以后**任何目录**下都能直接敲 `jot`。

### 一次性设置（三条命令，复制粘贴执行）

```powershell
New-Item -ItemType Directory -Force -Path (Split-Path $PROFILE) | Out-Null
Add-Content -Path $PROFILE -Value 'function jot { & "D:\User\Desktop\学习资料\计概\计概大作业\JotTodo\jot.cmd" @args }' -Encoding utf8
. $PROFILE
```

### 验证

```powershell
jot -h
```

能看到命令列表就成功了。**之后新开的 PowerShell 窗口都会自动生效**，在任何目录下都能用：

```powershell
jot add "写计概报告" --ddl 明天 --imp 4 --est 90
```

### 撤销

```powershell
notepad $PROFILE
```

把 `function jot { ... }` 那一行删掉，保存即可。或者干脆 `Remove-Item $PROFILE`。

### 说明

- 只对 **PowerShell** 有效；在 `cmd.exe` 里仍然要用 `.\jot.cmd`。
- 这段设置**只加一次**。如果执行了两遍，打开 `$PROFILE` 会看到两行相同的函数，删掉一行即可。
- 上面的仓库路径写死了。**以后如果挪了文件夹，这一行要跟着改。**
- 如果提示「无法加载文件 ... 因为在此系统上禁止运行脚本」，执行一次：
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

---

## 8. 数据在哪、怎么清空重来

数据默认在：

```
C:\Users\你的用户名\.jottodo\events.jsonl
```

查看：

看起来是下面这样（在 PowerShell 里敲）：

```powershell
Get-Content "$env:USERPROFILE\.jottodo\events.jsonl"
```

**想清空重来**（会删掉所有待办和记录，删之前想清楚）：

```powershell
Remove-Item "$env:USERPROFILE\.jottodo" -Recurse -Force
```

**想试用又不想留痕**（每次开新窗口都要设一次）：

```powershell
$env:JOTTODO_HOME="$env:TEMP\jot_try"
```

---

## 9. 现在还不能做的事（后面几步会补）

| 想做的事 | 状态 |
|---|---|
| `--ddl 今天下午`、`今天上午`、`本周五`、`下周一`、`3天后` | 第 3 步 |
| `done --at 昨天下午`（忘了打钩，事后补记完成时间） | 第 3 步 |
| `edit`（改标题 / 改 ddl）、`rm`（删掉） | 第 3 步 |
| 周报月报、违约统计 | 第 4 步 |
