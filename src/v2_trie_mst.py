"""
Santa 2026 - The Elf Calculator v2 升级求解器

三大核心数学优化 (每道题自动竞争择优，取最短合法解):
1. 策略 A (2D 双层大进制霍纳法则):
   - 利用 48 个寄存器存小数字 1..S 和步长倍数 (1..M)*S，
     实现 B ≈ 2000 的超大平衡进制，对完全独立的随机大数也能大幅压低步数。
2. 策略 B (多目标共享前缀树 Prefix Trie):
   - 将所有目标数转为平衡 B 进制后按高位建前缀树 (DFS 遍历)，
     公共高位只算一次，直接用空余寄存器缓存前缀节点。
3. 策略 C (目标关联贪心最小生成树 Affine/Factor MST):
   - 保留一部分寄存器作为“已计算目标缓存”，每步选择代价最小的目标:
     - 1 步直接由现有两寄存器四则运算得到
     - 整除/倍数关系: T = v * q 或 T = v / q
     - 仿射关系 (小差值 / 近似倍数): T = k * v ± r (覆盖 shared / multiplicative 题型!)
     - 或从零用平衡进制构造

用法:
    python solver_v2.py
"""

import csv
import json
import time
from pathlib import Path

from verify import verify_puzzle


def to_unsigned_digits(n: int, base: int) -> list[int]:
    digits = []
    while n > 0:
        digits.append(n % base)
        n //= base
    digits.reverse()
    return digits


def to_balanced_digits(n: int, base: int, max_d: int) -> list[int]:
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


def emit_horner_value(
    val: int,
    base: int,
    max_d: int,
    balanced: bool,
    base_reg: int,
    acc_reg: int,
    value_limit: int,
) -> list[list] | None:
    """
    假设寄存器 0..(max_d-1) 存了 1..max_d，base_reg 存了 base。
    生成将 val 放入 acc_reg (或若 val <= max_d 直接返回空，调用方可知在 val-1) 的指令。
    这里保证最终结果一定在 acc_reg，或者如果 val <= max_d 返回 [] 表示直接读寄存器 val-1。
    """
    if val < 1 or val > value_limit:
        return None
    if val <= max_d:
        return []
    if val == base:
        return []  # 调用方特判 base_reg

    digits = to_balanced_digits(val, base, max_d) if balanced else to_unsigned_digits(val, base)
    d0 = digits[0]
    if d0 < 1 or d0 > max_d:
        return None

    ops = []
    cur_reg = d0 - 1
    cur_val = d0

    for d in digits[1:]:
        nxt = cur_val * base
        if nxt > value_limit:
            return None
        ops.append(["*", cur_reg, base_reg, acc_reg])
        cur_reg = acc_reg
        cur_val = nxt

        if d > 0:
            nxt = cur_val + d
            if nxt > value_limit:
                return None
            ops.append(["+", acc_reg, d - 1, acc_reg])
            cur_val = nxt
        elif d < 0:
            nxt = cur_val + d
            if nxt < 1:
                return None
            ops.append(["-", acc_reg, (-d) - 1, acc_reg])
            cur_val = nxt

    if cur_val != val:
        return None
    return ops


def build_const_table(
    starting_values: list[int],
    max_d: int,
    base: int,
    value_limit: int,
    num_regs: int,
) -> tuple[list[list], int, set[int]] | None:
    """
    建立常量表 1..max_d (在 reg 0..max_d-1) 以及 base (若 base > max_d 则在 reg max_d)。
    返回 (ops, base_reg, seen_vals)。
    """
    need_base_reg = base > max_d
    used_regs = max_d + (1 if need_base_reg else 0)
    if used_regs >= num_regs or base > value_limit or max_d > value_limit:
        return None

    ops = []
    seen = set(starting_values)

    if starting_values[0] != 1:
        ops.append(["/", 0, 0, 0])
    seen.add(1)

    for v in range(2, max_d + 1):
        ops.append(["+", v - 2, 0, v - 1])
        seen.add(v)

    if need_base_reg:
        base_reg = max_d
        h1 = base // 2
        h2 = base - h1
        ops.append(["+", h1 - 1, h2 - 1, base_reg])
        seen.add(base)
    else:
        base_reg = base - 1

    return ops, base_reg, seen


# ============================================================
# 策略 A: 2D 双层平衡大进制 (例如 S=22, M=22, B=2024)
# ============================================================
def strategy_2d_large_base(
    starting_values: list[int],
    targets: list[int],
    value_limit: int,
    num_regs: int,
    s_max: int,
    m_max: int,
) -> list[list] | None:
    """
    寄存器布局:
      0 .. s_max-1           : 1 .. s_max
      s_max .. s_max+m_max-1 : 1*step .. m_max*step, 其中 step = 2*s_max + 1
      s_max + m_max          : base = (2*m_max + 1) * step  (或 2*m_max*step)
      num_regs - 1           : acc_reg
    任意平衡位 d in [-max_d, max_d] 可拆成 d = q*step + r，|q| <= m_max, |r| <= s_max，
    每一步推进 log2(base) ≈ 11 比特！
    """
    step = 2 * s_max + 1
    max_d = m_max * step + s_max
    base = 2 * max_d + 1  # 平衡奇数进制: 范围 [-max_d, +max_d]
    # 我们需要构造 step 和 base
    # 所需寄存器: s_max (存 1..s_max) + m_max (存 1*step..m_max*step) + 1 (base) + 1 (acc)
    if s_max + m_max + 2 > num_regs:
        return None
    if base > value_limit or step > value_limit:
        return None

    remaining = set(targets) - set(starting_values)
    if not remaining:
        return []

    ops = []
    acc_reg = num_regs - 1

    # 1. 构造 1..s_max -> reg 0..s_max-1
    if starting_values[0] != 1:
        ops.append(["/", 0, 0, 0])
    remaining.discard(1)
    for v in range(2, s_max + 1):
        ops.append(["+", v - 2, 0, v - 1])
        remaining.discard(v)

    # 2. 构造 step = 2*s_max + 1 -> reg s_max (即 1*step)
    step_reg = s_max
    # 先用 acc_reg 算 2*s_max，再 + 1 放到 step_reg
    ops.append(["+", s_max - 1, s_max - 1, acc_reg])
    remaining.discard(2 * s_max)
    ops.append(["+", acc_reg, 0, step_reg])
    remaining.discard(step)

    # 3. 构造 2*step .. m_max*step -> reg s_max+1 .. s_max+m_max-1
    for m in range(2, m_max + 1):
        ops.append(["+", step_reg + m - 2, step_reg, step_reg + m - 1])
        remaining.discard(m * step)

    # 4. 构造 base = 2*max_d + 1 = 2*(m_max*step + s_max) + 1 = 2*m_max*step + step
    base_reg = s_max + m_max
    ops.append(["+", step_reg + m_max - 1, step_reg + m_max - 1, acc_reg])
    if 2 * m_max * step > value_limit:
        return None
    remaining.discard(2 * m_max * step)
    ops.append(["+", acc_reg, step_reg, base_reg])
    remaining.discard(base)

    if not remaining:
        return ops

    def decompose_digit(d: int) -> tuple[int, int]:
        """将 d in [-max_d, max_d] 拆为 q*step + r, |q| <= m_max, |r| <= s_max。"""
        q = round(d / step)
        r = d - q * step
        return q, r

    for t in sorted(remaining):
        digits = to_balanced_digits(t, base, max_d)
        # 先构造最高位 d0 (d0 >= 1)
        d0 = digits[0]
        q0, r0 = decompose_digit(d0)
        if q0 == 0:
            cur_reg = r0 - 1
            cur_val = r0
        elif r0 == 0:
            cur_reg = step_reg + q0 - 1
            cur_val = q0 * step
        else:
            # q0 > 0, r0 != 0
            if r0 > 0:
                ops.append(["+", step_reg + q0 - 1, r0 - 1, acc_reg])
            else:
                ops.append(["-", step_reg + q0 - 1, (-r0) - 1, acc_reg])
            cur_reg = acc_reg
            cur_val = d0
            remaining.discard(cur_val)

        for d in digits[1:]:
            nxt = cur_val * base
            if nxt > value_limit:
                return None
            ops.append(["*", cur_reg, base_reg, acc_reg])
            cur_reg = acc_reg
            cur_val = nxt
            remaining.discard(cur_val)

            if d != 0:
                q, r = decompose_digit(d)
                if q > 0:
                    nxt = cur_val + q * step
                    if nxt > value_limit:
                        return None
                    ops.append(["+", acc_reg, step_reg + q - 1, acc_reg])
                    cur_val = nxt
                elif q < 0:
                    nxt = cur_val + q * step
                    if nxt < 1:
                        return None
                    ops.append(["-", acc_reg, step_reg + (-q) - 1, acc_reg])
                    cur_val = nxt

                if r > 0:
                    nxt = cur_val + r
                    if nxt > value_limit:
                        return None
                    ops.append(["+", acc_reg, r - 1, acc_reg])
                    cur_val = nxt
                elif r < 0:
                    nxt = cur_val + r
                    if nxt < 1:
                        return None
                    ops.append(["-", acc_reg, (-r) - 1, acc_reg])
                    cur_val = nxt

        if cur_val != t:
            return None

    return ops


# ============================================================
# 策略 B: 平衡进制共享前缀树 (Prefix Trie DFS)
# ============================================================
def strategy_prefix_trie(
    starting_values: list[int],
    targets: list[int],
    value_limit: int,
    num_regs: int,
    base: int,
    balanced: bool,
) -> list[list] | None:
    remaining = set(targets) - set(starting_values)
    if not remaining:
        return []

    max_d = (base // 2) if balanced else (base - 1)
    res = build_const_table(starting_values, max_d, base, value_limit, num_regs)
    if res is None:
        return None
    ops, base_reg, seen = res
    remaining -= seen
    if not remaining:
        return ops

    free_start = max_d + (1 if base > max_d else 0)
    free_regs = list(range(free_start, num_regs))
    if not free_regs:
        return None

    # 为每个剩余目标生成数字序列，并构建 Trie
    # Trie 节点: {"children": {digit: node}, "is_end": bool}
    root: dict = {"children": {}, "is_end": False}
    for t in remaining:
        digs = to_balanced_digits(t, base, max_d) if balanced else to_unsigned_digits(t, base)
        node = root
        for d in digs:
            if d not in node["children"]:
                node["children"][d] = {"children": {}, "is_end": False}
            node = node["children"][d]
        node["is_end"] = True

    failed = False

    def dfs(node: dict, cur_reg: int, cur_val: int, depth: int):
        nonlocal failed
        if failed:
            return
        children = list(node["children"].items())
        if not children:
            return

        # 只有一个子节点时，可以直接原地覆盖 cur_reg (只要不是常量寄存器)
        for idx, (d, child) in enumerate(children):
            is_last_child = idx == len(children) - 1
            # 如果还有其他兄弟节点，不能破坏 cur_reg，需要分配新寄存器
            can_reuse_cur = is_last_child and (cur_reg >= free_start)

            if can_reuse_cur:
                target_reg = cur_reg
                pushed_reg = None
            else:
                if not free_regs:
                    failed = True
                    return
                target_reg = free_regs.pop()
                pushed_reg = target_reg

            nxt = cur_val * base
            if nxt > value_limit:
                failed = True
                return
            ops.append(["*", cur_reg, base_reg, target_reg])
            v = nxt

            if d > 0:
                nxt = v + d
                if nxt > value_limit:
                    failed = True
                    return
                ops.append(["+", target_reg, d - 1, target_reg])
                v = nxt
            elif d < 0:
                nxt = v + d
                if nxt < 1:
                    failed = True
                    return
                ops.append(["-", target_reg, (-d) - 1, target_reg])
                v = nxt

            dfs(child, target_reg, v, depth + 1)
            if pushed_reg is not None:
                free_regs.append(pushed_reg)
            if failed:
                return

    # 顶层数字 d0 in 1..max_d 已经在常量表 reg (d0 - 1) 中
    for d0, child in root["children"].items():
        if d0 < 1 or d0 > max_d:
            return None
        dfs(child, d0 - 1, d0, 1)
        if failed:
            return None

    return ops


# ============================================================
# 策略 C: 目标关联贪心 MST (利用小差值、倍数/整除、仿射关系 T = k*v ± r)
# ============================================================
def strategy_affine_mst(
    starting_values: list[int],
    targets: list[int],
    value_limit: int,
    num_regs: int,
    base: int,
    balanced: bool,
) -> list[list] | None:
    """
    保留常量表 1..max_d 和 base，再留 2 个临时计算寄存器 (tmp1, tmp2)，
    其余寄存器全部用来缓存已算出的目标数 (和有用的初始值)！
    每一步贪心挑代价最小的目标 T，尝试:
      1. 现有缓存两两四则运算 1 步直达
      2. T = v * q 或 T = v / q (精确倍数/约数)
      3. T = k * v ± r (k in 1..max_d 或 k=base, r 越小越省步数!)
      4. 从零用平衡进制构造 T
    """
    remaining = set(targets) - set(starting_values)
    if not remaining:
        return []

    max_d = (base // 2) if balanced else (base - 1)
    need_base_reg = base > max_d
    const_end = max_d + (1 if need_base_reg else 0)
    # 至少需要 2 个工作寄存器 + 1 个缓存槽
    if const_end + 3 > num_regs:
        return None

    # 如果初始值里有大数且能帮上忙，先把它们备份到缓存区 (只在 const_end 还没覆盖前)
    # 为简化且保证合法，我们先记录哪些 starting_values 值得保留，若超过 const_end 之后还在就能保留；
    # 更稳妥：在覆盖 reg 0..const_end-1 之前，如果某个 starting_value > max_d，先把它复制到缓存区！
    res_check = base <= value_limit and max_d <= value_limit
    if not res_check:
        return None

    tmp1 = num_regs - 1
    tmp2 = num_regs - 2
    cache_regs = list(range(const_end, num_regs - 2))

    ops = []
    seen = set(starting_values)
    # 缓存区: reg -> val
    cache: dict[int, int] = {}

    # 1. 在建立常量表前，把有用的大初始值备份到缓存寄存器 (用 sv[i] + 0 不行，用 (sv[i] * 1) 也不行还没1，
    #    所以先算 1 放到 tmp1，再把大初始值 * 1 存到 cache，只需要 1 步且不破坏原值!)
    big_svs = [(i, v) for i, v in enumerate(starting_values) if v > max_d and v != base]
    if big_svs and len(cache_regs) >= 1:
        # 先在 tmp1 造出 1
        ops.append(["/", 0, 0, tmp1])
        seen.add(1)
        for idx_sv, v in big_svs[: min(len(big_svs), len(cache_regs))]:
            creg = cache_regs[len(cache)]
            ops.append(["*", idx_sv, tmp1, creg])
            cache[creg] = v

    # 2. 建立常量表 1..max_d 和 base
    if starting_values[0] != 1:
        ops.append(["/", 0, 0, 0])
    seen.add(1)
    for v in range(2, max_d + 1):
        ops.append(["+", v - 2, 0, v - 1])
        seen.add(v)
    if need_base_reg:
        base_reg = max_d
        h1 = base // 2
        h2 = base - h1
        ops.append(["+", h1 - 1, h2 - 1, base_reg])
        seen.add(base)
    else:
        base_reg = base - 1

    remaining -= seen
    if not remaining:
        return ops

    def get_val_reg_or_ops(val: int, dst_reg: int) -> tuple[int, list[list]] | None:
        """若 val 已在常量表返回 (reg, [])，否则返回 (dst_reg, ops) 构造到 dst_reg。"""
        if val < 1 or val > value_limit:
            return None
        if val <= max_d:
            return val - 1, []
        if val == base:
            return base_reg, []
        e = emit_horner_value(val, base, max_d, balanced, base_reg, dst_reg, value_limit)
        if e is None:
            return None
        return dst_reg, e

    def best_plan_for_target(t: int) -> list[list] | None:
        """为目标 t 找到当前缓存状态下步数最短的构造方案 (结果写入 tmp1)。"""
        best: list[list] | None = None

        # 候选 0: 从零用平衡进制构造 (写入 tmp1)
        e0 = emit_horner_value(t, base, max_d, balanced, base_reg, tmp1, value_limit)
        if e0 is not None:
            best = e0

        # 当前所有缓存值
        cache_items = list(cache.items())

        # 候选 1: 缓存两两 1 步直达 (或缓存与常量 1 步直达)
        val_to_reg = {v: r for r, v in cache_items}
        for r1, v1 in cache_items:
            if v1 == t:
                return []
            # v1 + v2 == t
            need = t - v1
            if need > 0:
                if need in val_to_reg:
                    return [["+", r1, val_to_reg[need], tmp1]]
                if need <= max_d:
                    return [["+", r1, need - 1, tmp1]]
                if need == base:
                    return [["+", r1, base_reg, tmp1]]
            # v1 - v2 == t  => v2 = v1 - t
            need = v1 - t
            if need > 0:
                if need in val_to_reg:
                    return [["-", r1, val_to_reg[need], tmp1]]
                if need <= max_d:
                    return [["-", r1, need - 1, tmp1]]
                if need == base:
                    return [["-", r1, base_reg, tmp1]]
            # v1 * v2 == t
            if t % v1 == 0:
                q = t // v1
                if q in val_to_reg:
                    return [["*", r1, val_to_reg[q], tmp1]]
                if q <= max_d:
                    return [["*", r1, q - 1, tmp1]]
                if q == base:
                    return [["*", r1, base_reg, tmp1]]
            # v1 / v2 == t
            if v1 % t == 0:
                q = v1 // t
                if q in val_to_reg:
                    return [["/", r1, val_to_reg[q], tmp1]]
                if q <= max_d:
                    return [["/", r1, q - 1, tmp1]]
                if q == base:
                    return [["/", r1, base_reg, tmp1]]

        # 候选 2: 精确倍数 / 约数: t = v * q 或 t = v / q
        for r1, v1 in cache_items:
            if t % v1 == 0:
                q = t // v1
                got = get_val_reg_or_ops(q, tmp2)
                if got is not None:
                    q_reg, q_ops = got
                    cand = q_ops + [["*", r1, q_reg, tmp1]]
                    if best is None or len(cand) < len(best):
                        best = cand
            if v1 % t == 0:
                q = v1 // t
                got = get_val_reg_or_ops(q, tmp2)
                if got is not None:
                    q_reg, q_ops = got
                    cand = q_ops + [["/", r1, q_reg, tmp1]]
                    if best is None or len(cand) < len(best):
                        best = cand

        # 候选 3: 仿射关系 t = k * v ± r (k=1 或 k in 2..max_d 或 k=base)
        # 快速剪枝阈值: 仅当 diff 显著小于 t 时才值得展开 (避免无效的 Horner 构造)
        best_len = len(best) if best is not None else 10**9
        for r1, v1 in cache_items:
            # 3a. k = 1: t = v1 ± diff
            diff = abs(t - v1)
            if 0 < diff < t and (diff <= base or diff.bit_length() < t.bit_length() - 1):
                got = get_val_reg_or_ops(diff, tmp2)
                if got is not None:
                    d_reg, d_ops = got
                    if len(d_ops) + 1 < best_len:
                        op = "+" if t > v1 else "-"
                        best = d_ops + [[op, r1, d_reg, tmp1]]
                        best_len = len(best)

            # 3b. 最接近 t/v1 的整数 k (2 <= k <= max_d 或 k == base)
            if v1 > 0 and t > v1:
                k_est = round(t / v1)
                if 2 <= k_est <= max_d:
                    k_reg = k_est - 1
                elif k_est == base:
                    k_reg = base_reg
                else:
                    continue
                kv = k_est * v1
                if kv > value_limit:
                    continue
                diff = abs(t - kv)
                if diff == 0:
                    if 1 < best_len:
                        best = [["*", r1, k_reg, tmp1]]
                        best_len = 1
                elif diff <= base or diff.bit_length() < t.bit_length() - 3:
                    got = get_val_reg_or_ops(diff, tmp2)
                    if got is not None:
                        d_reg, d_ops = got
                        if len(d_ops) + 2 < best_len:
                            op = "+" if t > kv else "-"
                            best = d_ops + [["*", r1, k_reg, tmp1], [op, tmp1, d_reg, tmp1]]
                            best_len = len(best)

        return best

    # 贪心 MST 循环: 每次选当前代价最小的目标
    rem_list = sorted(remaining)
    cache_order = list(cache.keys())  # 简单 FIFO / 最近使用替换

    while rem_list:
        best_t = None
        best_ops = None
        for t in rem_list:
            cand = best_plan_for_target(t)
            if cand is not None:
                if best_ops is None or len(cand) < len(best_ops):
                    best_ops = cand
                    best_t = t
                    if len(best_ops) <= 1:
                        break  # 1 步已经最优

        if best_ops is None or best_t is None:
            return None

        # 决定将 best_t 存入哪个缓存寄存器 (如果缓存未满直接用空槽，否则替换最老的槽)
        if len(cache) < len(cache_regs):
            slot = cache_regs[len(cache)]
        else:
            # 替换与剩余目标距离最远的缓存值
            def usefulness(val: int) -> int:
                return min(abs(rt - val) for rt in rem_list if rt != best_t) if len(rem_list) > 1 else 0
            slot = max(cache.keys(), key=lambda r: usefulness(cache[r]))

        # 把最后一条写入 tmp1 的指令直接重定向写入 slot (省 1 步拷贝!)
        if best_ops:
            last = list(best_ops[-1])
            if last[3] == tmp1:
                last[3] = slot
                best_ops = best_ops[:-1] + [last]
            ops.extend(best_ops)
            cache[slot] = best_t

        rem_list.remove(best_t)

    return ops


def solve_puzzle(puzzle: dict) -> tuple[list[list], str]:
    starting_values = json.loads(puzzle["starting_values"])
    targets = json.loads(puzzle["targets"])
    value_limit = int(puzzle["value_limit"])
    num_regs = int(puzzle["registers"])

    best_prog = None
    best_name = ""

    def consider(prog: list[list] | None, name: str):
        nonlocal best_prog, best_name
        if prog is None:
            return
        if best_prog is None or len(prog) < len(best_prog):
            best_prog = prog
            best_name = name

    # 1. 策略 A: 2D 大进制 (对大独立目标数极强)
    for s_max, m_max in [(16, 16), (20, 20), (22, 22), (23, 22)]:
        consider(
            strategy_2d_large_base(starting_values, targets, value_limit, num_regs, s_max, m_max),
            f"2D({s_max},{m_max})",
        )

    # 2. 策略 B: 共享前缀树 (多种进制)
    for base, bal in [(2, False), (8, False), (16, True), (32, True), (60, True), (80, True), (90, True)]:
        consider(
            strategy_prefix_trie(starting_values, targets, value_limit, num_regs, base, bal),
            f"Trie(B={base},bal={bal})",
        )

    # 3. 策略 C: 目标关联 MST (留出不同数量的缓存槽)
    for base, bal in [(24, True), (36, True), (52, True)]:
        consider(
            strategy_affine_mst(starting_values, targets, value_limit, num_regs, base, bal),
            f"MST(B={base},bal={bal})",
        )

    if best_prog is None:
        raise RuntimeError(f"题目 {puzzle['id']} 未能找到合法解！")
    return best_prog, best_name


def main():
    base_dir = Path(r"C:\Users\ASUS\Desktop\kaggle\圣诞2026")
    puzzles_path = base_dir / "puzzles.csv"
    output_path = base_dir / "submission_v2.csv"

    t0 = time.time()
    with open(puzzles_path, "r", encoding="utf-8") as f:
        puzzles = list(csv.DictReader(f))

    total_steps = 0
    win_counts: dict[str, int] = {}

    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "program"])
        for i, p in enumerate(puzzles):
            prog, name = solve_puzzle(p)
            prog_str = json.dumps(prog, separators=(",", ":"))
            ok, msg, steps = verify_puzzle(p, prog_str)
            if not ok:
                raise RuntimeError(f"内部验证失败 {p['id']} ({name}): {msg}")
            total_steps += steps
            win_counts[name] = win_counts.get(name, 0) + 1
            writer.writerow([p["id"], prog_str])
            if (i + 1) % 200 == 0:
                print(f"  已完成 {i + 1}/1000 题, 当前累计步数: {total_steps:,} (耗时 {time.time() - t0:.1f}s)", flush=True)

    elapsed = time.time() - t0
    print(f"\n求解完成！总耗时: {elapsed:.2f} 秒")
    print(f"生成文件: {output_path}")
    print(f"1,000 题总步数: {total_steps:,} (v1 为 329,940, 官方 sample 为 1,490,379)")
    print("各策略胜出题数统计:")
    for k, v in sorted(win_counts.items(), key=lambda x: -x[1]):
        print(f"  {k:22s}: {v:4d} 题")


if __name__ == "__main__":
    main()
