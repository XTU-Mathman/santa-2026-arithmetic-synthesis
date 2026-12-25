"""
Santa 2026 - The Elf Calculator 第一版优化 Baseline

核心数学思路:
1. 多进制 + 平衡进制 (Signed-Digit / Balanced Base B) 霍纳法则求值:
   - 官方示例对每个目标数单独做二进制展开 (~75 步/目标)。
   - 我们利用 48 个寄存器，预先在寄存器中建立共享的小数字表 1..D 和进制基数 B。
   - 若使用平衡进制 B = 2D (允许 +d 和 -d)，只需存 1..D 共 D 个数字就能表示 2D 进制！
     例如存 1..45 和 90，只需 46 个寄存器，对 10^15 的大数只需要约 8 位、~15 步即可算出。
2. 对每道题自动尝试多种进制方案 (含无符号与平衡进制)，取总步数最短且严格合法的解。

用法:
    python baseline.py
"""

import csv
import json
import time
from pathlib import Path


def to_unsigned_digits(n: int, base: int) -> list[int]:
    """将正整数 n 转为无符号 base 进制数字列表 (高位在前)。"""
    digits = []
    while n > 0:
        digits.append(n % base)
        n //= base
    digits.reverse()
    return digits


def to_balanced_digits(n: int, base: int, max_d: int) -> list[int]:
    """
    将正整数 n 转为平衡 base 进制数字列表 (高位在前)，
    每位数字 d 满足 -max_d <= d <= max_d，且最高位 > 0。
    """
    digits = []
    while n > 0:
        r = n % base
        if r > max_d:
            d = r - base
            n = (n - d) // base
        else:
            d = r
            n = (n - d) // base
        digits.append(d)
    digits.reverse()
    return digits


def build_base_program(
    starting_values: list[int],
    targets: list[int],
    value_limit: int,
    num_regs: int,
    base: int,
    balanced: bool,
) -> list[list] | None:
    """
    用指定进制 base (无符号或平衡) 构造整道题的指令序列。
    如果遇到数值超限或寄存器不足，返回 None。
    """
    remaining = set(targets) - set(starting_values)
    if not remaining:
        return []

    max_d = (base // 2) if balanced else (base - 1)
    # 需要存 1..max_d (共 max_d 个)，如果 base > max_d 再多存一个 base，再加上 1 个累加器 acc
    need_base_reg = base > max_d
    needed_regs = max_d + (1 if need_base_reg else 0) + 1
    if needed_regs > num_regs:
        return None
    if base > value_limit or max_d > value_limit:
        return None

    program = []
    # 预先把常用常量 1..max_d 放到寄存器 0..(max_d-1)，base 放到寄存器 max_d (若需要)，acc 放到最后一个寄存器
    acc_reg = num_regs - 1

    # 1. 在寄存器 0 中得到 1
    #    如果 starting_values[0] 已经是 1，直接省 1 步；否则用 r[0] / r[0] = 1
    if starting_values[0] != 1:
        program.append(["/", 0, 0, 0])
    remaining.discard(1)

    # 2. 依次构造 2..max_d (放入寄存器 1..max_d-1)
    #    用倍增/加法构造，这里 v = (v//2) + (v - v//2) 和 v = (v-1) + 1 都是 1 步
    for v in range(2, max_d + 1):
        program.append(["+", v - 2, 0, v - 1])
        remaining.discard(v)

    # 3. 构造 base (放入寄存器 base_reg)
    if need_base_reg:
        base_reg = max_d
        half1 = base // 2
        half2 = base - half1
        program.append(["+", half1 - 1, half2 - 1, base_reg])
        remaining.discard(base)
    else:
        base_reg = base - 1

    if not remaining:
        return program

    # 4. 用霍纳法则 (Horner's method) 逐个构造剩余目标数
    for t in sorted(remaining):
        if balanced:
            digits = to_balanced_digits(t, base, max_d)
        else:
            digits = to_unsigned_digits(t, base)

        # 最高位 d0 一定在 [1, max_d] 中，对应寄存器 d0 - 1
        d0 = digits[0]
        if len(digits) == 1:
            # 目标已经在常量表里，不会走到这里
            continue

        cur_reg = d0 - 1
        cur_val = d0

        for d in digits[1:]:
            # 先乘以 base
            next_val = cur_val * base
            if next_val > value_limit:
                return None
            program.append(["*", cur_reg, base_reg, acc_reg])
            cur_reg = acc_reg
            cur_val = next_val
            remaining.discard(cur_val)

            # 再加上或减去 |d|
            if d > 0:
                next_val = cur_val + d
                if next_val > value_limit:
                    return None
                program.append(["+", acc_reg, d - 1, acc_reg])
                cur_val = next_val
            elif d < 0:
                next_val = cur_val + d  # d < 0
                if next_val < 1:
                    return None
                program.append(["-", acc_reg, (-d) - 1, acc_reg])
                cur_val = next_val

        if cur_val != t:
            return None

    return program


def solve_puzzle(puzzle: dict) -> list[list]:
    """为单道题尝试多组进制配置，返回步数最短的合法程序。"""
    starting_values = json.loads(puzzle["starting_values"])
    targets = json.loads(puzzle["targets"])
    value_limit = int(puzzle["value_limit"])
    num_regs = int(puzzle["registers"])

    # 候选方案: (base, balanced)
    # 包含小进制 (适合目标数很少的题) 和大平衡进制 (适合 30 个大目标数的题)
    candidates = [
        (2, False),
        (4, False),
        (8, False),
        (16, False),
        (32, False),
        (46, False),
        (16, True),
        (32, True),
        (50, True),
        (70, True),
        (90, True),
    ]

    best_prog = None
    for base, balanced in candidates:
        prog = build_base_program(
            starting_values, targets, value_limit, num_regs, base, balanced
        )
        if prog is not None:
            if best_prog is None or len(prog) < len(best_prog):
                best_prog = prog

    if best_prog is None:
        raise RuntimeError(f"题目 {puzzle['id']} 未能找到合法解！")
    return best_prog


def main():
    base_dir = Path(r"C:\Users\ASUS\Desktop\kaggle\圣诞2026")
    puzzles_path = base_dir / "puzzles.csv"
    output_path = base_dir / "submission_baseline.csv"

    t0 = time.time()
    with open(puzzles_path, "r", encoding="utf-8") as f:
        puzzles = list(csv.DictReader(f))

    total_steps = 0
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "program"])
        for p in puzzles:
            prog = solve_puzzle(p)
            total_steps += len(prog)
            writer.writerow([p["id"], json.dumps(prog, separators=(",", ":"))])

    elapsed = time.time() - t0
    print(f"求解完成！耗时: {elapsed:.2f} 秒")
    print(f"生成文件: {output_path}")
    print(f"1,000 题总步数: {total_steps:,} (官方 sample_submission 为 1,490,379)")


if __name__ == "__main__":
    main()
