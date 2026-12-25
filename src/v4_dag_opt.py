"""
全局算术值图优化器 (Global Value-DAG CSE + 1步短路重写 + Belady 最远下次使用 48 寄存器重分配)

对已有提交中的每一道题:
1. 前向模拟程序，把整个指令序列提升为“纯数值有向无环图 (Value DAG)”:
   - 任何被重复计算过两次及以上的相同数值 V 自动合并为同一个节点 (全局公共子表达式消除 CSE)!
2. 全局 1 步短路重写 (Algebraic Short-Circuiting):
   - 检查 DAG 中按拓扑序出现的每个节点 V: 如果 V 可以由拓扑序更早的任意两个已有节点 (u, w)
     通过 1 步四则运算直接得到，从而使它原本的某个父节点不再被任何其他节点依赖，则直接短路替换并级联删掉孤立父节点!
3. 最小祖先闭包裁剪:
   - 只保留所有 targets 的必要祖先节点。
4. Belady 最远下次使用 (Farthest-Next-Use) 48 寄存器分配器:
   - 将精简后的 DAG 重新线性化并分配到 48 个物理寄存器；若峰值活跃数 <= 48 则零溢出直出最短指令序列！
"""

import csv
import json
import time
from pathlib import Path

from verify import verify_puzzle

csv.field_size_limit(10**7)


def optimize_single_program(puzzle: dict, prog: list[list]) -> list[list]:
    if len(prog) <= 2:
        return prog

    sv = [int(x) for x in json.loads(puzzle["starting_values"])]
    targets = set(int(x) for x in json.loads(puzzle["targets"]))
    vl = int(puzzle["value_limit"])
    num_regs = int(puzzle["registers"])

    # 1. 前向模拟并构建去重后的 Value DAG
    # val_to_id: value -> node_id
    # nodes[id]: {"val": int, "is_sv": bool, "sv_reg": int, "op": str|None, "a": id|None, "b": id|None}
    val_to_id: dict[int, int] = {}
    nodes: list[dict] = []
    reg_node: list[int | None] = [None] * num_regs

    for r_idx, v in enumerate(sv):
        if v not in val_to_id:
            nid = len(nodes)
            val_to_id[v] = nid
            nodes.append({"val": v, "is_sv": True, "sv_reg": r_idx, "op": None, "a": None, "b": None})
        reg_node[r_idx] = val_to_id[v]

    for op, ra, rb, dst in prog:
        na, nb = reg_node[ra], reg_node[rb]
        va, vb = nodes[na]["val"], nodes[nb]["val"]
        if op == "+":
            res = va + vb
        elif op == "-":
            res = va - vb
        elif op == "*":
            res = va * vb
        else:
            res = va // vb

        if res not in val_to_id:
            nid = len(nodes)
            val_to_id[res] = nid
            nodes.append({"val": res, "is_sv": False, "sv_reg": -1, "op": op, "a": na, "b": nb})
        reg_node[dst] = val_to_id[res]

    # 2. 迭代提取必要祖先闭包 + 1 步短路重写 (消除单扇出中间节点!)
    def prune_required() -> set[int]:
        req = set()
        stack = [val_to_id[t] for t in targets if t in val_to_id]
        while stack:
            u = stack.pop()
            if u in req:
                continue
            req.add(u)
            nd = nodes[u]
            if not nd["is_sv"]:
                stack.append(nd["a"])
                stack.append(nd["b"])
        return req

    req = prune_required()

    # 尝试短路: 若某必要计算节点 u 的某个父节点 p 仅被 u 使用 (ref_count[p] == 1 且 p 的值不是 target 且非 sv)，
    # 而 u 可以改由两个更早的 req 节点 (x, y < u) 1 步算出，则直接省掉 p！
    improved = True
    while improved:
        improved = False
        ref_count: dict[int, int] = {u: 0 for u in req}
        for u in req:
            if not nodes[u]["is_sv"]:
                ref_count[nodes[u]["a"]] += 1
                ref_count[nodes[u]["b"]] += 1

        req_sorted = sorted(req)
        avail_val_to_id: dict[int, int] = {}
        avail_list: list[tuple[int, int]] = []  # (val, nid)

        for u in req_sorted:
            nd = nodes[u]
            v = nd["val"]
            if not nd["is_sv"]:
                pa, pb = nd["a"], nd["b"]
                killable = set()
                if not nodes[pa]["is_sv"] and nodes[pa]["val"] not in targets and ref_count[pa] == 1:
                    killable.add(pa)
                if pa != pb and not nodes[pb]["is_sv"] and nodes[pb]["val"] not in targets and ref_count[pb] == 1:
                    killable.add(pb)
                if pa == pb and not nodes[pa]["is_sv"] and nodes[pa]["val"] not in targets and ref_count[pa] == 2:
                    killable.add(pa)

                if killable:
                    found = None
                    for vx, nx in avail_list:
                        if nx in killable:
                            continue
                        # vx + vy = v
                        if v > vx and (v - vx) in avail_val_to_id:
                            ny = avail_val_to_id[v - vx]
                            if ny not in killable:
                                found = ("+", nx, ny)
                                break
                        # vx - vy = v => vy = vx - v
                        if vx > v and (vx - v) in avail_val_to_id:
                            ny = avail_val_to_id[vx - v]
                            if ny not in killable:
                                found = ("-", nx, ny)
                                break
                        # vy - vx = v => vy = v + vx
                        if (v + vx) <= vl and (v + vx) in avail_val_to_id:
                            ny = avail_val_to_id[v + vx]
                            if ny not in killable:
                                found = ("-", ny, nx)
                                break
                        # vx * vy = v
                        if vx > 1 and v % vx == 0 and (v // vx) in avail_val_to_id:
                            ny = avail_val_to_id[v // vx]
                            if ny not in killable:
                                found = ("*", nx, ny)
                                break
                        # vx / vy = v => vy = vx // v
                        if vx > v and vx % v == 0 and (vx // v) in avail_val_to_id:
                            ny = avail_val_to_id[vx // v]
                            if ny not in killable:
                                found = ("/", nx, ny)
                                break
                    if found is not None:
                        old_len = len(req)
                        nd["op"], nd["a"], nd["b"] = found
                        req = prune_required()
                        if len(req) < old_len:
                            improved = True
                            break

            avail_val_to_id[v] = u
            avail_list.append((v, u))

    # 3. 拓扑序线性化 + Belady 最远下次使用 48 寄存器分配
    req_sorted = sorted(req)
    op_nodes = [u for u in req_sorted if not nodes[u]["is_sv"]]
    if len(op_nodes) >= len(prog):
        return prog

    # 统计每个节点在 op_nodes 中的使用位置列表
    uses: dict[int, list[int]] = {u: [] for u in req_sorted}
    for step_idx, u in enumerate(op_nodes):
        uses[nodes[u]["a"]].append(step_idx)
        if nodes[u]["b"] != nodes[u]["a"]:
            uses[nodes[u]["b"]].append(step_idx)

    use_ptr: dict[int, int] = {u: 0 for u in req_sorted}

    def next_use(nid: int, cur_step: int) -> int:
        arr = uses[nid]
        p = use_ptr[nid]
        while p < len(arr) and arr[p] <= cur_step:
            p += 1
        use_ptr[nid] = p
        return arr[p] if p < len(arr) else 10**9

    # 初始物理寄存器状态
    phys_regs: list[int | None] = [None] * num_regs
    node_to_reg: dict[int, int] = {}
    for r_idx, v in enumerate(sv):
        nid = val_to_id[v]
        phys_regs[r_idx] = nid
        if nid in req and nid not in node_to_reg:
            node_to_reg[nid] = r_idx

    new_prog: list[list] = []
    for step_idx, u in enumerate(op_nodes):
        nd = nodes[u]
        na, nb = nd["a"], nd["b"]
        if na not in node_to_reg or nb not in node_to_reg:
            # 活跃节点数超过 48 导致被提前驱逐，放弃重分配回退原程序
            return prog
        ra, rb = node_to_reg[na], node_to_reg[nb]

        # 选择目标寄存器 dst:
        # 1) 优先选死寄存器 (phys_regs[r] is None 或 next_use == 10^9)
        dst = -1
        # 如果 ra 或 rb 在本步之后再也不会被用到，可以直接原地覆盖 ra 或 rb！
        if next_use(na, step_idx) == 10**9:
            dst = ra
        elif next_use(nb, step_idx) == 10**9:
            dst = rb
        else:
            for r in range(num_regs):
                cur_nid = phys_regs[r]
                if cur_nid is None or cur_nid not in node_to_reg or node_to_reg.get(cur_nid) != r:
                    dst = r
                    break
                if next_use(cur_nid, step_idx) == 10**9:
                    dst = r
                    break

        if dst == -1:
            # 所有 48 个寄存器之后还要用 -> 驱逐最远下次使用的寄存器 (通常不会发生)
            return prog

        old_nid = phys_regs[dst]
        if old_nid is not None and node_to_reg.get(old_nid) == dst:
            del node_to_reg[old_nid]

        phys_regs[dst] = u
        node_to_reg[u] = dst
        new_prog.append([nd["op"], ra, rb, dst])

    # 严格校验新程序合法性
    ok, _, _ = verify_puzzle(puzzle, json.dumps(new_prog, separators=(",", ":")))
    return new_prog if (ok and len(new_prog) < len(prog)) else prog


def main():
    base_dir = Path(r"C:\Users\ASUS\Desktop\kaggle\圣诞2026")
    puzzles_path = base_dir / "puzzles.csv"
    in_sub = base_dir / "submission_best.csv"
    out_sub = base_dir / "submission_dag_opt.csv"

    t0 = time.time()
    with open(puzzles_path, "r", encoding="utf-8") as f:
        puzzles = {row["id"]: row for row in csv.DictReader(f)}
    with open(in_sub, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    before_total = 0
    after_total = 0
    improved_cnt = 0
    out_rows = []

    for row in rows:
        pid = row["id"]
        prog = json.loads(row["program"])
        before_total += len(prog)
        opt = optimize_single_program(puzzles[pid], prog)
        after_total += len(opt)
        if len(opt) < len(prog):
            improved_cnt += 1
        out_rows.append((pid, json.dumps(opt, separators=(",", ":"))))

    with open(out_sub, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "program"])
        w.writerows(out_rows)

    print(f"[DAG 全局优化完成] 耗时: {time.time() - t0:.2f}s")
    print(f"  优化题数: {improved_cnt} / {len(rows)} 题")
    print(f"  优化前总步数: {before_total:,}")
    print(f"  优化后总步数: {after_total:,} (净省 {before_total - after_total:,} 步!)")


if __name__ == "__main__":
    main()
