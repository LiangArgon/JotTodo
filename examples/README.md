示例目录。

内容：

| 文件 | 用途 |
|---|---|
| `demo_step1.py` | 第 1 步演示：把时间从 09:00 拨到 14:00，展示星标到期自动失效、违约 +1、`settled_at` 等于原到期时刻（验收判据 A5） |
| `demo_step3.py` | 第 3 步演示：承诺过期被判违约后，用 `done --at 今天中午` 补记完成时间，改判为达成（验收判据 A13）；顺带展示删除保护 |
| `demo_step4.py` | 第 4 步演示：一周内 4 次承诺的周报，先打印手算结果再跑程序，逐项 assert（验收判据 A9） |
| `session_step2.md` | 第 2 步的一段真实终端会话（原样记录，非示意） |
| `bench_rows.py` | 清单一页的耗时实验：500/1000/2000 条各测一次，验证「一次扫描星标」是线性增长（评阅建议补的计时实验） |

运行方式：

```powershell
python examples\demo_step1.py     # 星标到期自动结算
python examples\demo_step3.py     # 补记改判
python examples\demo_step4.py     # 周报能手算核对（12 项 assert）
python examples\bench_rows.py     # 清单查询的耗时曲线
```

前三个脚本都用假时钟、数据写在系统临时目录，不会碰你的 `~/.jottodo`。

用途：

- 阅卷者无需真实使用一段时间，就能看到违约统计的效果；
- 也是 A9「5 条手工小样例」的核对材料来源。
