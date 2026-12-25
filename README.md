# Iterative Constructive Program Synthesis for Bounded-Register Arithmetic Circuits (Santa 2026)

**Language:** English | [简体中文](README_CN.md)

From-scratch constructive solvers and Value-DAG compiler optimization for the Kaggle [Santa 2026 -- The Elf Calculator](https://www.kaggle.com/competitions/santa-2026/overview) benchmark.

All five solver iterations (`V1` through `V4 + DAG`) are 100% original implementations, independently verified across all 1,000 scored instances (`puzzles.csv`) by the exact local referee ([`src/verify.py`](src/verify.py)).

## Iterative Progression (1,000 Scored Puzzles)

| Iteration | Solver | Language / Runtime | Total Instructions | Mean / Puzzle | Improved vs. Prev | Reduction vs. Sample |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| Baseline | Official sample | --- | 1,490,379 | 1490.38 | --- | --- |
| **V1** | Multi-base & balanced base-90 Horner | Python (1.25 s) | 329,940 | 329.94 | 1,000 / 1,000 | -77.9% |
| **V2** | 2D balanced base + prefix trie + affine/factor MST | Python (26.2 s) | 287,491 | 287.49 | 982 / 1,000 | -80.7% |
| **V3** | 3-tier product table + backward beam + 16-slot cache MST | Python 15-proc (~3 min) | 224,701 | 224.70 | 953 / 1,000 | -84.9% |
| **V4** | 0/1/2-op MITM + Miller--Rabin/Pollard--Rho + CF trunk + SSA | C# .NET 11 16T (8m 06s) | 195,518 | 195.52 | **1,000 / 1,000** | -86.9% |
| **V4 + DAG** | **Global Value-DAG CSE + 1-step short-circuit + Belady alloc.** | **Python (+8.66 s)** | **192,119** | **192.12** | **864 / 1,000 (0 reg.)** | **-87.1%** |

![Iterative Instruction Count Reduction](report/figures/fig1_progression.png)

![Empirical CDF and Value-DAG Savings](report/figures/fig2_distributions.png)

![Scaling Across Bit-Budget and Magnitude Regimes](report/figures/fig3_scaling.png)

## Repository Layout

```text
.
├── README.md
├── LICENSE                          # MIT License
├── CV_BULLETS.md                    # Concise CV / motivation letter summary points
├── report/
│   ├── main.tex                     # Overleaf-ready technical report (LaTeX)
│   ├── generate_figures.py          # Reproduces all PDF/PNG figures from verified CSVs
│   └── figures/                     # Publication figures (PDF + 300 DPI PNG)
└── src/
    ├── verify.py                    # Exact competition rule verifier (referee)
    ├── merge_best.py                # Per-puzzle verified ensembler
    ├── v1_baseline.py               # Iteration 1: Multi-base & balanced base-90 Horner
    ├── v2_trie_mst.py               # Iteration 2: 2D radix + prefix trie + affine/factor MST
    ├── v3_beam_cache.py             # Iteration 3: 3-tier product table + backward beam search
    ├── v4_native_cs/                # Iteration 4: 16-thread native C# constructive solver
    └── v4_dag_opt.py                # Iteration 5: Global Value-DAG CSE + Belady 48-reg pass
```

## Reproducing Every Iteration

Place `puzzles.csv` from the Kaggle competition in the working directory:

```bash
# Iteration 1: Balanced base-90 Horner (329,940)
python src/v1_baseline.py

# Iteration 2: 2D balanced base + prefix trie + MST (287,491)
python src/v2_trie_mst.py

# Iteration 3: 3-tier product table + backward beam + cache MST (224,701)
python src/v3_beam_cache.py

# Iteration 4: 16-thread native C# solver (195,518)
dotnet run --project src/v4_native_cs -c Release -- puzzles.csv submission_v4.csv

# Iteration 5: Global Value-DAG CSE + Belady 48-register pass (192,119)
python src/v4_dag_opt.py

# Verify any submission against exact competition rules
python src/verify.py puzzles.csv submission_dag_opt.csv
```

### Compiling the Technical Report

Upload `report/overleaf_upload.zip` directly to Overleaf (**New Project -> Upload Project**), or compile locally:

```bash
cd report && pdflatex main.tex && pdflatex main.tex
```
