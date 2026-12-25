"""
逐题择优合并器 (Portfolio Ensembler)

将多个提交文件按 1,000 道题逐题验证并取步数最短的合法解，生成最优合并提交。
用法:
    python merge_best.py submission_v2.csv submission_v3.csv -o submission_best.csv
"""

import argparse
import csv
import sys
from pathlib import Path

from verify import verify_puzzle

csv.field_size_limit(10**7)


def main():
    parser = argparse.ArgumentParser(description="逐题择优合并多个提交文件")
    parser.add_argument("submissions", nargs="+", help="待合并的提交 CSV 文件列表")
    parser.add_argument("-p", "--puzzles", default="puzzles.csv", help="题目文件 (默认 puzzles.csv)")
    parser.add_argument("-o", "--output", default="submission_best.csv", help="合并输出文件")
    args = parser.parse_args()

    with open(args.puzzles, "r", encoding="utf-8") as f:
        puzzles_list = list(csv.DictReader(f))
    puzzles = {row["id"]: row for row in puzzles_list}

    best_prog: dict[str, str] = {}
    best_steps: dict[str, int] = {}
    best_src: dict[str, str] = {}

    for sub_path in args.submissions:
        name = Path(sub_path).name
        with open(sub_path, "r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        for row in rows:
            pid = row["id"]
            prog_str = row["program"]
            ok, msg, steps = verify_puzzle(puzzles[pid], prog_str)
            if not ok:
                print(f"[警告] 跳过非法解 {name} -> {pid}: {msg}")
                continue
            if pid not in best_steps or steps < best_steps[pid]:
                best_steps[pid] = steps
                best_prog[pid] = prog_str
                best_src[pid] = name

    if len(best_prog) != len(puzzles):
        print(f"[失败] 合并后缺少题目: {len(best_prog)}/{len(puzzles)}")
        sys.exit(1)

    with open(args.output, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "program"])
        for p in puzzles_list:
            pid = p["id"]
            writer.writerow([pid, best_prog[pid]])

    src_counts: dict[str, int] = {}
    for s in best_src.values():
        src_counts[s] = src_counts.get(s, 0) + 1

    total = sum(best_steps.values())
    print(f"[合并完成] 输出文件: {args.output}")
    print(f"  总指令步数: {total:,} (平均 {total / len(puzzles):.2f} 步/题)")
    print("  各来源贡献题数:")
    for k, v in sorted(src_counts.items(), key=lambda x: -x[1]):
        print(f"    {k:28s}: {v:4d} 题")


if __name__ == "__main__":
    main()
