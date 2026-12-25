# CV & Motivation Letter Reference Points (Bilingual / 中英双语)

Target programs: M.Sc. Computational Mathematics, Data Science, Scientific Computing (TUM, RWTH Aachen, LMU Munich, University of Bonn, KIT, FAU).

---

## English Version (For German M.Sc. Applications)

### Resume / CV Project Entry (3 Bullet Points)
**Constructive Arithmetic Program Synthesis under Register Constraints (Santa 2026)** | *Python, C\# (.NET)*
- Built a five-iteration constructive synthesis pipeline from scratch across 1,000 60-bit integer instances (balanced base-90 Horner $\to$ 2D radix prefix trie \& affine/factor MST $\to$ 3-tier product table \& backward beam search $\to$ 16-thread C\# solver $\to$ global Value-DAG backend), cutting total instruction count by 87.1\% (1,490,379 $\to$ 192,119, verified by an exact 128-bit referee).
- Rewrote the core search engine in 16-thread native C\# with static/dynamic 2-op meet-in-the-middle tables, deterministic 64-bit Miller--Rabin/Pollard--Rho factorization, continued-fraction trunk mining, and SSA intermediate capture, improving all 1,000/1,000 instances over the multiprocessing Python solver (224,701 $\to$ 195,518 in 8 min).
- Implemented a standalone Value-DAG compiler pass performing global common subexpression elimination, 1-step short-circuiting, and Belady farthest-next-use 48-register reallocation, strictly improving 864/1,000 instances with 0 regressions in 8.7 s (195,518 $\to$ 192,119).

### Motivation Letter (Motivationsschreiben) Paragraph
> Outside coursework, I designed and implemented an independent five-stage combinatorial optimization and compiler-backend project on the *Santa 2026* benchmark, which requires synthesizing minimum-length straight-line arithmetic programs over 60-bit integers on a 48-register machine. Starting from a balanced-radix Horner baseline (329,940 instructions across 1,000 instances), I iteratively diagnosed and removed structural bottlenecks by introducing 2D radix prefix-trie sharing and affine/factor minimum spanning trees (287,491), a three-tier product table with backward beam search (224,701), a 16-thread native C\# engine combining 2-op meet-in-the-middle search, 64-bit Pollard--Rho factorization, continued-fraction trunk mining, and SSA intermediate capture (195,518; improving all 1,000/1,000 instances), and a global Value-DAG pass with Belady farthest-next-use register reallocation (192,119; -87.1\% relative to the official baseline). Building every stage from scratch and profiling each algorithmic transition reinforced my interest in the intersection of discrete mathematics, numerical algorithms, and software engineering.

---

## 中文版（简历与个人陈述参考）

### 简历项目经历（3 条要点）
**有限寄存器约束下的算术程序迭代综合（Kaggle Santa 2026）** | *Python, C\# (.NET)*
- 独立从零完成五轮递进式构造求解器研发（平衡 90 进制 Horner $\to$ 二维进制前缀树与仿射/因子 MST $\to$ 三级乘积表与逆向束搜索 $\to$ 16 线程原生 C\# 求解引擎 $\to$ 全局 Value-DAG 编译后端），在 1,000 道 60-bit 评分题上将总指令数压缩 87.1\%（1,490,379 $\to$ 192,119，全部通过 128-bit 精确验证）。
- 用 16 线程原生 C\# 重写核心搜索引擎，集成动静结合 2-op 双向搜索（MITM）、64-bit 确定性 Miller--Rabin/Pollard--Rho 素因子分解、连分数主干挖掘与 SSA 中间值零开销捕获，8 分钟内在全部 1,000/1,000 题上严格超越多进程 Python 版本（224,701 $\to$ 195,518）。
- 设计独立的 Value-DAG 后端优化遍，实现全局公共子表达式消除（CSE）、1 步短路重写与 Belady 最远下一次使用 48 寄存器重分配，8.7 秒内进一步改进 864/1,000 题且 0 回退（195,518 $\to$ 192,119）。
