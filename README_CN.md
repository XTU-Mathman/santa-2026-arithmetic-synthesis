# 有限寄存器约束下的多目标算术程序迭代综合（Santa 2026）

**语言 / Language:** [English](README.md) | 简体中文

本项目面向 Kaggle [Santa 2026 -- The Elf Calculator](https://www.kaggle.com/competitions/santa-2026/overview) 基准测试，从零独立设计与实现了五轮递进式构造求解器及 Value-DAG 后端编译优化。

全部五次迭代（`V1` 至 `V4 + DAG`）均为 100% 原创代码，且在全部 1,000 道正式评分题（`puzzles.csv`）上通过了本地精确规则验证器（[`src/verify.py`](src/verify.py)）的 128-bit 严格校验。

## 迭代演进结果（1,000 道正式评分题）

| 迭代版本 | 核心算法 | 语言与耗时 | 总指令步数 | 题均步数 | 较上一版改进题数 | 较官方基线降幅 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| 官方基线 | Sample submission | --- | 1,490,379 | 1490.38 | --- | --- |
| **V1** | 多进制与平衡 90 进制 Horner 展开 | Python (1.25 s) | 329,940 | 329.94 | 1,000 / 1,000 | -77.9% |
| **V2** | 2D 平衡进制 + 前缀树共享 + 仿射/因子 MST | Python (26.2 s) | 287,491 | 287.49 | 982 / 1,000 | -80.7% |
| **V3** | 三级乘积表 + 逆向束搜索 + 16 槽缓存 MST | Python 15 进程 (~3 min) | 224,701 | 224.70 | 953 / 1,000 | -84.9% |
| **V4** | 0/1/2-op MITM + Miller--Rabin/Pollard--Rho + 连分数主干 + SSA 捕获 | C# .NET 11 16 线程 (8m 06s) | 195,518 | 195.52 | **1,000 / 1,000** | -86.9% |
| **V4 + DAG** | **全局 Value-DAG 公共子表达式消除 + 1 步短路 + Belady 48 寄存器分配** | **Python (+8.66 s)** | **192,119** | **192.12** | **864 / 1,000 (0 回退)** | **-87.1%** |

![迭代总步数下降曲线](report/figures/fig1_progression.png)

![逐题步数 CDF 与 Value-DAG 净降分布](report/figures/fig2_distributions.png)

![比特信息量缩放与各量级每目标开销](report/figures/fig3_scaling.png)

## 仓库目录结构

```text
.
├── README.md                        # 英文主说明文档
├── README_CN.md                     # 简体中文说明文档
├── LICENSE                          # MIT 开源协议
├── CV_BULLETS.md                    # 中英文简历与动机信要点
├── report/
│   ├── main.tex                     # 英文技术报告 (Overleaf pdflatex)
│   ├── main_cn.tex                  # 中文技术报告 (Overleaf XeLaTeX)
│   ├── generate_figures.py          # 从验证通过的 CSV 复现全部 PDF/PNG 图表
│   └── figures/                     # 论文级高清图表 (PDF + 300 DPI PNG)
└── src/
    ├── verify.py                    # 严格规则验证器 (Referee)
    ├── merge_best.py                # 逐题验证融合脚本
    ├── v1_baseline.py               # 迭代 1：多进制与平衡 90 进制 Horner
    ├── v2_trie_mst.py               # 迭代 2：2D 平衡进制 + 前缀树 + 仿射/因子 MST
    ├── v3_beam_cache.py             # 迭代 3：三级乘积表 + 逆向束搜索 + 缓存 MST
    ├── v4_native_cs/                # 迭代 4：16 线程原生 C# 求解器
    └── v4_dag_opt.py                # 迭代 5：全局 Value-DAG CSE + Belady 寄存器分配
```

## 复现各轮迭代

将 Kaggle 竞赛的 `puzzles.csv` 放入工作目录后，按顺序运行：

```bash
# 迭代 1：平衡 90 进制 Horner (329,940)
python src/v1_baseline.py

# 迭代 2：2D 平衡进制 + 前缀树 + MST (287,491)
python src/v2_trie_mst.py

# 迭代 3：三级乘积表 + 逆向束搜索 + 缓存 MST (224,701)
python src/v3_beam_cache.py

# 迭代 4：16 线程原生 C# 求解器 (195,518)
dotnet run --project src/v4_native_cs -c Release -- puzzles.csv submission_v4.csv

# 迭代 5：全局 Value-DAG CSE + Belady 48 寄存器重分配 (192,119)
python src/v4_dag_opt.py

# 严格规则校验
python src/verify.py puzzles.csv submission_dag_opt.csv
```

### 编译技术报告
- **英文版 PDF**：将 `report/overleaf_upload.zip` 上传至 Overleaf（默认编译器 `pdfLaTeX` 即可）。
- **中文版 PDF**：将 `report/overleaf_upload_cn.zip` 上传至 Overleaf，在左上角 `Menu -> Compiler` 中将编译器切换为 **`XeLaTeX`** 即可一键编译。
