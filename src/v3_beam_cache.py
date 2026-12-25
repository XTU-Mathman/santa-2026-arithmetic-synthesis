"""
Santa 2026 - The Elf Calculator v3 求解器 (反向束搜索 + 3层乘积常量表 + 实时目标缓存 MST)

核心突破:
1. 3层乘积常量表 (1..18 + 14个中乘积 + 14个大乘积，共 46 个常量，每项只需 1 步构造):
   不再用固定进制，而是用所有 46 个寄存器同时做“除数 d”和“偏移量 c”。
2. O(|table|) 反向束搜索 (Backward Beam Search):
   - 1 步转移: x / d (前向为 * d)
   - 2 步转移: (x ± c) / d (利用 r = x % d 判断 r 或 d - r 是否在常量表中，极快！)
   - 1 步终点表: 预计算所有两两常量运算 (a+b, a*b, b-a)，提前 1 步收尾！
   单个 10^14 大数从 v2 的 13 步压缩到 7~9 步！
3. 双模式竞争 + 多进程并行:
   - Mode 1: 46 常量全表反向束搜索 (专攻 independent / mixed 大数)
   - Mode 2: 30 常量紧凑表 + 16 槽实时目标缓存 + 仿射/倍数 MST + 反向束搜索 (专攻 shared / multiplicative)

用法:
    python solver_v3.py
"""

import csv
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from solver_v2 import solve_puzzle as solve_v2
from verify import verify_puzzle


def build_tier_table_ops(
    starting_values: list[int],
    value_limit: int,
    small_max: int,
    mid_pairs: list[tuple[int, int]],
    big_pairs: list[tuple[int, int]],
) -> tuple[list[list], dict[int, int], set[int]]:
    """
    构造 1..small_max 以及 1 步乘积常量表 (只保留 <= value_limit 的不重复值)。
    返回 (ops, val_to_reg, seen_vals)。
    """
    ops = []
    seen = set(starting_values)
    val_to_reg: dict[int, int] = {}

    if value_limit < 1:
        return ops, val_to_reg, seen

    # 1. reg 0 = 1
    if starting_values[0] != 1:
        ops.append(["/", 0, 0, 0])
    val_to_reg[1] = 0
    seen.add(1)
    next_reg = 1

    # 2. reg 1 .. small_max-1 = 2 .. small_max
    for v in range(2, min(small_max, value_limit) + 1):
        ops.append(["+", val_to_reg[v - 1], 0, next_reg])
        val_to_reg[v] = next_reg
        seen.add(v)
        next_reg += 1

    # 3. 构造中乘积与大乘积 (每个只花 1 步!)
    for a, b in mid_pairs + big_pairs:
        if a in val_to_reg and b in val_to_reg:
            v = a * b
            if v <= value_limit and v not in val_to_reg:
                ops.append(["*", val_to_reg[a], val_to_reg[b], next_reg])
                val_to_reg[v] = next_reg
                seen.add(v)
                next_reg += 1

    return ops, val_to_reg, seen


def precompute_one_op(val_to_reg: dict[int, int], value_limit: int) -> dict[int, tuple[str, int, int]]:
    """预计算常量表两两 1 步可达的值 -> (op, reg_a, reg_b)。"""
    one_op: dict[int, tuple[str, int, int]] = {}
    items = sorted(val_to_reg.items())
    n = len(items)
    for i in range(n):
        va, ra = items[i]
        for j in range(i, n):
            vb, rb = items[j]
            s = va + vb
            if s <= value_limit and s not in val_to_reg and s not in one_op:
                one_op[s] = ("+", ra, rb)
            p = va * vb
            if p <= value_limit and p not in val_to_reg and p not in one_op:
                one_op[p] = ("*", ra, rb)
            if vb > va:
                diff = vb - va
                if diff not in val_to_reg and diff not in one_op:
                    one_op[diff] = ("-", rb, ra)
    return one_op


def backward_beam_search(
    target: int,
    val_to_reg: dict[int, int],
    one_op: dict[int, tuple[str, int, int]],
    divs: list[int],
    value_limit: int,
    acc_reg: int,
    width: int = 80,
    max_depth: int = 15,
) -> list[list] | None:
    """
    反向束搜索构造 target 到 acc_reg (若 target 已在 val_to_reg 返回 [])。
    严格保证前向执行每一步都在 [1, value_limit] 内。
    """
    if target < 1 or target > value_limit:
        return None
    if target in val_to_reg:
        return []
    if target in one_op:
        op, ra, rb = one_op[target]
        return [[op, ra, rb, acc_reg]]

    # parent[val] = (prev_val_closer_to_target, forward_ops_from_val_to_prev)
    # 反向搜索从 target 出发，向下走到 q (q 在 val_to_reg 或 one_op 中)
    # 记录 child_action[q] = (next_val_towards_target, forward_ops_list)
    layers: list[set[int]] = [set() for _ in range(max_depth + 3)]
    layers[0].add(target)
    dist: dict[int, int] = {target: 0}
    # next_step[q] = (parent_x, forward_ops_to_go_from_q_to_parent_x)
    next_step: dict[int, tuple[int, list[list]]] = {}

    best_total = max_depth + 1
    best_end_val = None
    best_end_init_ops: list[list] | None = None

    for s in range(max_depth):
        if s >= best_total:
            break
        if not layers[s]:
            continue
        # 优先扩展数值最小的状态
        cur = sorted(layers[s])[:width]
        for x in cur:
            # 1 步转移: x = q * d
            if s + 1 < best_total:
                for d in divs:
                    if x % d == 0:
                        q = x // d
                        if q in val_to_reg:
                            best_total = s + 1
                            best_end_val = x
                            best_end_init_ops = [["*", val_to_reg[q], val_to_reg[d], acc_reg]]
                        elif q in one_op and s + 2 < best_total:
                            best_total = s + 2
                            op0, ra0, rb0 = one_op[q]
                            best_end_val = x
                            best_end_init_ops = [
                                [op0, ra0, rb0, acc_reg],
                                ["*", acc_reg, val_to_reg[d], acc_reg],
                            ]
                        elif q not in dist and s + 1 < best_total:
                            dist[q] = s + 1
                            next_step[q] = (x, [["*", acc_reg, val_to_reg[d], acc_reg]])
                            layers[s + 1].add(q)

            # 2 步转移: x = q * d + r  或  x = q * d - dr
            if s + 2 >= best_total:
                continue
            for d in divs:
                if d < 6:
                    break
                r = x % d
                if r == 0:
                    continue
                # Case 1: x = q * d + r (q * d = x - r <= x <= value_limit，永不溢出)
                if r in val_to_reg:
                    q = (x - r) // d
                    if q > 0:
                        if q in val_to_reg:
                            if s + 2 < best_total:
                                best_total = s + 2
                                best_end_val = x
                                best_end_init_ops = [
                                    ["*", val_to_reg[q], val_to_reg[d], acc_reg],
                                    ["+", acc_reg, val_to_reg[r], acc_reg],
                                ]
                        elif q in one_op and s + 3 < best_total:
                            best_total = s + 3
                            op0, ra0, rb0 = one_op[q]
                            best_end_val = x
                            best_end_init_ops = [
                                [op0, ra0, rb0, acc_reg],
                                ["*", acc_reg, val_to_reg[d], acc_reg],
                                ["+", acc_reg, val_to_reg[r], acc_reg],
                            ]
                        elif q not in dist:
                            dist[q] = s + 2
                            next_step[q] = (
                                x,
                                [
                                    ["*", acc_reg, val_to_reg[d], acc_reg],
                                    ["+", acc_reg, val_to_reg[r], acc_reg],
                                ],
                            )
                            layers[s + 2].add(q)

                # Case 2: x = q * d - dr (需要检查 q * d = x + dr <= value_limit!)
                dr = d - r
                if dr in val_to_reg and x + dr <= value_limit:
                    q = (x + dr) // d
                    if q > 0:
                        if q in val_to_reg:
                            if s + 2 < best_total:
                                best_total = s + 2
                                best_end_val = x
                                best_end_init_ops = [
                                    ["*", val_to_reg[q], val_to_reg[d], acc_reg],
                                    ["-", acc_reg, val_to_reg[dr], acc_reg],
                                ]
                        elif q in one_op and s + 3 < best_total:
                            best_total = s + 3
                            op0, ra0, rb0 = one_op[q]
                            best_end_val = x
                            best_end_init_ops = [
                                [op0, ra0, rb0, acc_reg],
                                ["*", acc_reg, val_to_reg[d], acc_reg],
                                ["-", acc_reg, val_to_reg[dr], acc_reg],
                            ]
                        elif q not in dist:
                            dist[q] = s + 2
                            next_step[q] = (
                                x,
                                [
                                    ["*", acc_reg, val_to_reg[d], acc_reg],
                                    ["-", acc_reg, val_to_reg[dr], acc_reg],
                                ],
                            )
                            layers[s + 2].add(q)

    if best_end_val is None or best_end_init_ops is None:
        return None

    # 回溯构造完整前向指令
    full_ops = list(best_end_init_ops)
    cur_v = best_end_val
    while cur_v != target:
        nxt_v, step_ops = next_step[cur_v]
        full_ops.extend(step_ops)
        cur_v = nxt_v
    return full_ops


# ============================================================
# Mode 1: 全表反向束搜索 (46 常量 + 2 临时寄存器)
# ============================================================
def strategy_full_beam(puzzle: dict, width: int = 80) -> list[list] | None:
    starting_values = json.loads(puzzle["starting_values"])
    targets = json.loads(puzzle["targets"])
    value_limit = int(puzzle["value_limit"])
    num_regs = int(puzzle["registers"])

    remaining = set(targets) - set(starting_values)
    if not remaining:
        return []

    # 3层常量表 (1..18 + 14中乘积 + 14大乘积 = 46个)
    mid_pairs = [
        (18, 17), (17, 16), (16, 15), (15, 14), (14, 13), (13, 12), (12, 11),
        (11, 10), (10, 9), (9, 8), (8, 7), (7, 6), (6, 5), (5, 5),
    ]
    big_pairs = [
        (306, 18), (272, 17), (240, 13), (210, 17), (182, 15), (156, 11), (132, 17),
        (110, 13), (90, 17), (72, 13), (56, 17), (42, 17), (30, 17), (25, 17),
    ]
    ops, val_to_reg, seen = build_tier_table_ops(starting_values, value_limit, 18, mid_pairs, big_pairs)
    if len(val_to_reg) >= num_regs:
        return None

    remaining -= seen
    if not remaining:
        return ops

    acc_reg = num_regs - 1
    one_op = precompute_one_op(val_to_reg, value_limit)
    divs = [d for d in sorted(val_to_reg.keys(), reverse=True) if d >= 2]

    for t in sorted(remaining):
        if t in seen:
            continue
        t_ops = backward_beam_search(t, val_to_reg, one_op, divs, value_limit, acc_reg, width=width)
        if t_ops is None:
            return None
        ops.extend(t_ops)
        seen.add(t)

    return ops


# ============================================================
# Mode 2: 紧凑常量表 + 16 槽实时目标缓存 + 仿射/倍数 MST + 反向束搜索
# ============================================================
def strategy_beam_mst(puzzle: dict, width: int = 50) -> list[list] | None:
    starting_values = json.loads(puzzle["starting_values"])
    targets = json.loads(puzzle["targets"])
    value_limit = int(puzzle["value_limit"])
    num_regs = int(puzzle["registers"])

    remaining = set(targets) - set(starting_values)
    if not remaining:
        return []

    # 紧凑常量表: 1..16 + 14 个乘积 = 30 个常量，留出 16 个缓存槽 + 2 个临时寄存器!
    mid_pairs = [
        (16, 15), (15, 14), (14, 13), (13, 12), (12, 11), (11, 10), (10, 9),
        (9, 8), (8, 7), (7, 6), (6, 5), (5, 5), (16, 13), (15, 13),
    ]
    big_pairs = []

    # 先把较大的 starting_values 备份到缓存槽
    tmp1 = num_regs - 1
    tmp2 = num_regs - 2
    ops: list[list] = []
    seen = set(starting_values)
    cache: dict[int, int] = {}

    # 预估常量数量 <= 30
    cache_start = 30
    cache_regs = list(range(cache_start, num_regs - 2))
    big_svs = [(i, v) for i, v in enumerate(starting_values) if v > 16]
    if big_svs and cache_regs:
        ops.append(["/", 0, 0, tmp1])
        seen.add(1)
        for idx_sv, v in big_svs[: len(cache_regs)]:
            creg = cache_regs[len(cache)]
            ops.append(["*", idx_sv, tmp1, creg])
            cache[creg] = v

    c_ops, val_to_reg, c_seen = build_tier_table_ops(starting_values, value_limit, 16, mid_pairs, big_pairs)
    ops.extend(c_ops)
    seen |= c_seen

    remaining -= seen
    if not remaining:
        return ops

    one_op = precompute_one_op(val_to_reg, value_limit)
    divs = [d for d in sorted(val_to_reg.keys(), reverse=True) if d >= 2]

    # 缓存每个数的反向束搜索结果，避免重复计算
    beam_memo: dict[int, list[list] | None] = {}

    def get_beam(val: int, dst: int) -> tuple[int, list[list]] | None:
        if val < 1 or val > value_limit:
            return None
        if val in val_to_reg:
            return val_to_reg[val], []
        if val not in beam_memo:
            beam_memo[val] = backward_beam_search(
                val, val_to_reg, one_op, divs, value_limit, tmp2, width=width, max_depth=14
            )
        res = beam_memo[val]
        if res is None:
            return None
        if dst == tmp2:
            return tmp2, res
        # 将指令中的 tmp2 替换为 dst
        remapped = [[op, dst if a == tmp2 else a, dst if b == tmp2 else b, dst if c == tmp2 else c] for op, a, b, c in res]
        return dst, remapped

    # 先为所有目标算好从零构造的基础代价
    base_plans: dict[int, list[list] | None] = {}
    for t in sorted(remaining):
        got = get_beam(t, tmp1)
        base_plans[t] = got[1] if got is not None else None

    rem_list = sorted(remaining)

    def best_plan(t: int) -> list[list] | None:
        best = base_plans[t]
        best_len = len(best) if best is not None else 10**9

        cache_items = list(cache.items())
        val_to_creg = {v: r for r, v in cache_items}

        # 1. 1步直达检查
        for r1, v1 in cache_items:
            if v1 == t:
                return []
            need = t - v1
            if need > 0:
                if need in val_to_creg:
                    return [["+", r1, val_to_creg[need], tmp1]]
                if need in val_to_reg:
                    return [["+", r1, val_to_reg[need], tmp1]]
            need = v1 - t
            if need > 0:
                if need in val_to_creg:
                    return [["-", r1, val_to_creg[need], tmp1]]
                if need in val_to_reg:
                    return [["-", r1, val_to_reg[need], tmp1]]
            if t % v1 == 0:
                q = t // v1
                if q in val_to_creg:
                    return [["*", r1, val_to_creg[q], tmp1]]
                if q in val_to_reg:
                    return [["*", r1, val_to_reg[q], tmp1]]
            if v1 % t == 0:
                q = v1 // t
                if q in val_to_creg:
                    return [["/", r1, val_to_creg[q], tmp1]]
                if q in val_to_reg:
                    return [["/", r1, val_to_reg[q], tmp1]]

        # 2. 精确倍数/约数 + 仿射关系 (t = k*v ± diff)
        for r1, v1 in cache_items:
            if t % v1 == 0:
                q = t // v1
                got = get_beam(q, tmp2)
                if got is not None and len(got[1]) + 1 < best_len:
                    best = got[1] + [["*", r1, got[0], tmp1]]
                    best_len = len(best)
            if v1 % t == 0:
                q = v1 // t
                got = get_beam(q, tmp2)
                if got is not None and len(got[1]) + 1 < best_len:
                    best = got[1] + [["/", r1, got[0], tmp1]]
                    best_len = len(best)

            # k = 1: t = v1 ± diff
            diff = abs(t - v1)
            if 0 < diff < t and diff.bit_length() < t.bit_length() - 2:
                got = get_beam(diff, tmp2)
                if got is not None and len(got[1]) + 1 < best_len:
                    op = "+" if t > v1 else "-"
                    best = got[1] + [[op, r1, got[0], tmp1]]
                    best_len = len(best)

            # k >= 2 in val_to_reg: t = k * v1 ± diff
            if v1 > 0 and t > v1:
                k_est = round(t / v1)
                if k_est in val_to_reg and k_est >= 2:
                    kv = k_est * v1
                    if kv <= value_limit:
                        diff = abs(t - kv)
                        if diff == 0:
                            if 1 < best_len:
                                best = [["*", r1, val_to_reg[k_est], tmp1]]
                                best_len = 1
                        elif diff.bit_length() < t.bit_length() - 3:
                            got = get_beam(diff, tmp2)
                            if got is not None and len(got[1]) + 2 < best_len:
                                op = "+" if t > kv else "-"
                                best = got[1] + [
                                    ["*", r1, val_to_reg[k_est], tmp1],
                                    [op, tmp1, got[0], tmp1],
                                ]
                                best_len = len(best)
        return best

    while rem_list:
        best_t = None
        best_ops = None
        for t in rem_list:
            cand = best_plan(t)
            if cand is not None:
                if best_ops is None or len(cand) < len(best_ops):
                    best_ops = cand
                    best_t = t
                    if len(best_ops) <= 1:
                        break

        if best_ops is None or best_t is None:
            return None

        if len(cache) < len(cache_regs):
            slot = cache_regs[len(cache)]
        else:
            slot = max(
                cache.keys(),
                key=lambda r: min(abs(rt - cache[r]) for rt in rem_list if rt != best_t) if len(rem_list) > 1 else 0,
            )

        if best_ops:
            last = list(best_ops[-1])
            if last[3] == tmp1:
                last[3] = slot
                best_ops = best_ops[:-1] + [last]
            ops.extend(best_ops)
            cache[slot] = best_t

        rem_list.remove(best_t)

    return ops


def solve_one_puzzle(puzzle: dict) -> tuple[str, str, int, str]:
    best_prog = None
    best_name = ""

    def consider(prog: list[list] | None, name: str):
        nonlocal best_prog, best_name
        if prog is None:
            return
        if best_prog is None or len(prog) < len(best_prog):
            # 确认合法再采纳
            ok, _, _ = verify_puzzle(puzzle, json.dumps(prog, separators=(",", ":")))
            if ok:
                best_prog = prog
                best_name = name

    consider(strategy_full_beam(puzzle, width=80), "FullBeam(80)")
    consider(strategy_beam_mst(puzzle, width=50), "BeamMST(50)")

    # 兜底: 若某些极特殊小题未覆盖，回退到 v2
    if best_prog is None:
        v2_prog, v2_name = solve_v2(puzzle)
        consider(v2_prog, f"v2:{v2_name}")

    prog_str = json.dumps(best_prog, separators=(",", ":"))
    return puzzle["id"], prog_str, len(best_prog), best_name


def main():
    base_dir = Path(r"C:\Users\ASUS\Desktop\kaggle\圣诞2026")
    puzzles_path = base_dir / "puzzles.csv"
    output_path = base_dir / "submission_v3.csv"

    t0 = time.time()
    with open(puzzles_path, "r", encoding="utf-8") as f:
        puzzles = list(csv.DictReader(f))

    workers = max(1, (os.cpu_count() or 4) - 1)
    print(f"启动多进程求解 (进程数: {workers}, 题目数: {len(puzzles)})...", flush=True)

    results = []
    win_counts: dict[str, int] = {}
    total_steps = 0

    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, res in enumerate(ex.map(solve_one_puzzle, puzzles, chunksize=8)):
            pid, prog_str, steps, name = res
            results.append((pid, prog_str))
            total_steps += steps
            win_counts[name] = win_counts.get(name, 0) + 1
            if (i + 1) % 100 == 0:
                print(f"  已完成 {i + 1}/1000 题, 当前累计步数: {total_steps:,} (耗时 {time.time() - t0:.1f}s)", flush=True)

    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "program"])
        writer.writerows(results)

    elapsed = time.time() - t0
    print(f"\n求解完成！总耗时: {elapsed:.2f} 秒")
    print(f"生成文件: {output_path}")
    print(f"v3 单独总步数: {total_steps:,} (v2 为 287,491)")
    print("各策略胜出题数:")
    for k, v in sorted(win_counts.items(), key=lambda x: -x[1]):
        print(f"  {k:20s}: {v:4d} 题")


if __name__ == "__main__":
    main()
