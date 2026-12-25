"""
Santa 2026 - The Elf Calculator 本地规则验证器 (Referee)

用法:
    python verify.py puzzles.csv sample_submission.csv
    python verify.py puzzles.csv submission_baseline.csv
"""

import csv
import json
import sys
from pathlib import Path

csv.field_size_limit(10**7)
MAX_CELL_BYTES = 128 * 1024  # 128 KiB per cell


def verify_puzzle(puzzle: dict, program_str: str) -> tuple[bool, str, int]:
    """验证单道题的程序是否完全合法，返回 (是否合法, 错误信息, 指令步数)。"""
    if len(program_str.encode("utf-8")) > MAX_CELL_BYTES:
        return False, f"program 超过 {MAX_CELL_BYTES} 字节限制", 0

    try:
        program = json.loads(program_str)
    except json.JSONDecodeError as e:
        return False, f"JSON 解析失败: {e}", 0

    if not isinstance(program, list):
        return False, "program 必须是列表", 0

    starting_values = json.loads(puzzle["starting_values"])
    targets = set(json.loads(puzzle["targets"]))
    value_limit = int(puzzle["value_limit"])
    num_regs = int(puzzle["registers"])

    regs = [None] * num_regs
    seen = set()
    for i, val in enumerate(starting_values):
        regs[i] = int(val)
        seen.add(regs[i])

    for step_idx, inst in enumerate(program):
        if not (isinstance(inst, list) and len(inst) == 4):
            return False, f"第 {step_idx} 步格式错误: {inst}", 0

        op, a, b, dst = inst
        if op not in ("+", "-", "*", "/"):
            return False, f"第 {step_idx} 步非法运算符: {op}", 0
        if not (isinstance(a, int) and isinstance(b, int) and isinstance(dst, int)):
            return False, f"第 {step_idx} 步寄存器编号必须是整数: {inst}", 0
        if not (0 <= a < num_regs and 0 <= b < num_regs and 0 <= dst < num_regs):
            return False, f"第 {step_idx} 步寄存器越界: {inst}", 0
        if regs[a] is None or regs[b] is None:
            return False, f"第 {step_idx} 步读取了空寄存器: {inst}", 0

        va, vb = regs[a], regs[b]
        if op == "+":
            res = va + vb
        elif op == "-":
            if va <= vb:
                return False, f"第 {step_idx} 步减法结果非正: {va} - {vb}", 0
            res = va - vb
        elif op == "*":
            res = va * vb
        elif op == "/":
            if va % vb != 0:
                return False, f"第 {step_idx} 步除法不能整除: {va} / {vb}", 0
            res = va // vb

        if res < 1 or res > value_limit:
            return False, f"第 {step_idx} 步结果 {res} 超出范围 [1, {value_limit}]", 0

        regs[dst] = res
        seen.add(res)

    missing = targets - seen
    if missing:
        sample_missing = sorted(missing)[:5]
        return False, f"缺少 {len(missing)} 个目标数，例如: {sample_missing}", 0

    return True, "OK", len(program)


def verify_submission(puzzles_path: str, submission_path: str) -> None:
    with open(puzzles_path, "r", encoding="utf-8") as f:
        puzzles = {row["id"]: row for row in csv.DictReader(f)}

    with open(submission_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ["id", "program"]:
            print(f"[失败] 列名必须为 ['id', 'program']，实际为 {reader.fieldnames}")
            sys.exit(1)
        sub_rows = list(reader)

    if len(sub_rows) != len(puzzles):
        print(f"[失败] 行数不匹配: 提交 {len(sub_rows)} 行，题目 {len(puzzles)} 行")
        sys.exit(1)

    total_steps = 0
    per_puzzle = []
    seen_ids = set()

    for row in sub_rows:
        pid = row["id"]
        if pid not in puzzles or pid in seen_ids:
            print(f"[失败] 非法或重复的题目 ID: {pid}")
            sys.exit(1)
        seen_ids.add(pid)

        ok, msg, steps = verify_puzzle(puzzles[pid], row["program"])
        if not ok:
            print(f"[失败] 题目 {pid}: {msg}")
            sys.exit(1)

        total_steps += steps
        per_puzzle.append((steps, pid))

    per_puzzle.sort(reverse=True)
    steps_only = [s for s, _ in per_puzzle]
    median_steps = sorted(steps_only)[len(steps_only) // 2]

    print(f"[验证通过] 文件: {Path(submission_path).name}")
    print(f"  题目总数   : {len(sub_rows)}")
    print(f"  总指令步数 : {total_steps:,}  (越低越好)")
    print(f"  平均步数   : {total_steps / len(sub_rows):.2f}")
    print(f"  中位数步数 : {median_steps}")
    print(f"  最小 / 最大: {min(steps_only)} / {max(steps_only)}")
    print(f"  最耗步数的 5 道题: {[(pid, s) for s, pid in per_puzzle[:5]]}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python verify.py <puzzles.csv> <submission.csv>")
        sys.exit(1)
    verify_submission(sys.argv[1], sys.argv[2])
