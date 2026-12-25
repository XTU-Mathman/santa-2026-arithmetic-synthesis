using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace SolverV4;

public readonly record struct Inst(char Op, int A, int B, int Dst);

public sealed class Puzzle
{
    public required string Id { get; init; }
    public required long[] StartingValues { get; init; }
    public required long[] Targets { get; init; }
    public required long ValueLimit { get; init; }
    public required int NumRegs { get; init; }
    public string Family { get; init; } = "";
}

public readonly record struct OneOpInfo(char Op, int Ra, int Rb);
// Dir == 0: (OneOpVal) Op2 Rc; Dir == 1: Rc Op2 (OneOpVal)  (for '-' and '/')
public readonly record struct TwoOpInfo(long V1, char Op2, int Rc, byte Dir);

public static class Program
{
    // =========================================================================
    // 1. 严格本地规则验证器 (Int128 防溢出)
    // =========================================================================
    public static bool VerifyProgram(Puzzle p, List<Inst> prog, out string err)
    {
        err = "";
        long?[] regs = new long?[p.NumRegs];
        HashSet<long> seen = new();
        for (int i = 0; i < p.StartingValues.Length; i++)
        {
            regs[i] = p.StartingValues[i];
            seen.Add(p.StartingValues[i]);
        }

        for (int idx = 0; idx < prog.Count; idx++)
        {
            var ins = prog[idx];
            if (ins.A < 0 || ins.A >= p.NumRegs || ins.B < 0 || ins.B >= p.NumRegs || ins.Dst < 0 || ins.Dst >= p.NumRegs)
            {
                err = $"Step {idx} reg out of bounds";
                return false;
            }
            if (!regs[ins.A].HasValue || !regs[ins.B].HasValue)
            {
                err = $"Step {idx} reads uninitialized reg ({ins.A},{ins.B})";
                return false;
            }
            Int128 va = regs[ins.A]!.Value;
            Int128 vb = regs[ins.B]!.Value;
            Int128 res;
            switch (ins.Op)
            {
                case '+': res = va + vb; break;
                case '-':
                    if (va <= vb) { err = $"Step {idx} non-positive sub"; return false; }
                    res = va - vb;
                    break;
                case '*': res = va * vb; break;
                case '/':
                    if (vb == 0 || va % vb != 0) { err = $"Step {idx} non-exact div"; return false; }
                    res = va / vb;
                    break;
                default:
                    err = $"Step {idx} invalid op";
                    return false;
            }
            if (res < 1 || res > p.ValueLimit)
            {
                err = $"Step {idx} value {res} out of [1, {p.ValueLimit}]";
                return false;
            }
            long rv = (long)res;
            regs[ins.Dst] = rv;
            seen.Add(rv);
        }

        foreach (long t in p.Targets)
        {
            if (!seen.Contains(t))
            {
                err = $"Missing target {t}";
                return false;
            }
        }
        return true;
    }

    // =========================================================================
    // 2. 死代码消除 (Dead-Code Elimination): 自动删掉所有未被读取且不影响目标覆盖的冗余常量/中间步骤
    // =========================================================================
    public static List<Inst> PruneDeadCode(Puzzle p, List<Inst> inputProg)
    {
        List<Inst> prog = new(inputProg);
        HashSet<long> targetSet = new(p.Targets);
        HashSet<long> svSet = new(p.StartingValues);

        bool changed = true;
        while (changed && prog.Count > 0)
        {
            changed = false;
            int n = prog.Count;
            long[] outVals = new long[n];
            long?[] regs = new long?[p.NumRegs];
            for (int i = 0; i < p.StartingValues.Length; i++) regs[i] = p.StartingValues[i];

            Dictionary<long, int> targetHitCount = new();
            foreach (long t in targetSet)
            {
                targetHitCount[t] = svSet.Contains(t) ? 1000000 : 0;
            }

            long?[] prevDstVal = new long?[n];
            for (int i = 0; i < n; i++)
            {
                var ins = prog[i];
                prevDstVal[i] = regs[ins.Dst];
                long va = regs[ins.A]!.Value;
                long vb = regs[ins.B]!.Value;
                long res = ins.Op switch
                {
                    '+' => va + vb,
                    '-' => va - vb,
                    '*' => va * vb,
                    '/' => va / vb,
                    _ => 0
                };
                outVals[i] = res;
                regs[ins.Dst] = res;
                if (targetSet.Contains(res))
                    targetHitCount[res]++;
            }

            // 从后往前尝试删除冗余指令
            for (int i = n - 1; i >= 0; i--)
            {
                long v = outVals[i];
                if (targetSet.Contains(v) && targetHitCount[v] <= 1)
                    continue; // 唯一产生某目标的指令，不能删

                int dst = prog[i].Dst;
                bool isNoOp = prevDstVal[i].HasValue && prevDstVal[i]!.Value == v;

                bool readBeforeOverwrite = false;
                if (!isNoOp)
                {
                    for (int j = i + 1; j < n; j++)
                    {
                        if (prog[j].A == dst || prog[j].B == dst)
                        {
                            readBeforeOverwrite = true;
                            break;
                        }
                        if (prog[j].Dst == dst)
                        {
                            // 在被读取前已被覆盖！
                            break;
                        }
                    }
                }

                if (!readBeforeOverwrite)
                {
                    prog.RemoveAt(i);
                    changed = true;
                    break; // 重新扫描，确保级联删除绝对安全
                }
            }
        }
        return prog;
    }

    // =========================================================================
    // 3. 连分数与 GCD 隐藏主干节点挖掘 (针对 shared / multiplicative / mixed)
    // =========================================================================
    public static List<long> MineHiddenTrunks(Puzzle p, int maxTrunks = 5)
    {
        long[] ts = p.Targets.OrderBy(x => x).ToArray();
        HashSet<long> existing = new(ts);
        foreach (long s in p.StartingValues) existing.Add(s);

        Dictionary<long, int> candidateVotes = new();

        void Vote(long cand)
        {
            if (cand <= 30 || cand > p.ValueLimit || existing.Contains(cand)) return;
            candidateVotes[cand] = candidateVotes.GetValueOrDefault(cand, 0) + 1;
        }

        int m = ts.Length;
        for (int i = 0; i < m; i++)
        {
            for (int j = i + 1; j < m; j++)
            {
                long a = ts[i], b = ts[j];
                // 1) 精确大 GCD
                long g = Gcd(a, b);
                if (g > 40) Vote(g);

                // 2) 连分数有理比 b / a ≈ num / den (den <= 64, num <= 256)
                foreach (var (num, den) in Convergents(b, a, 64, 256))
                {
                    if (num >= 1 && b % num == 0)
                    {
                        long x = b / num;
                        if (x > 40 && Int128.Abs((Int128)a - (Int128)den * x) <= 4000)
                            Vote(x);
                    }
                    if (den >= 1 && a % den == 0)
                    {
                        long x = a / den;
                        if (x > 40 && Int128.Abs((Int128)b - (Int128)num * x) <= 4000)
                            Vote(x);
                    }
                }
            }
        }

        // 对候选主干节点评估真实覆盖目标数 (有多少 target 满足 |t - k*X| 很小)
        List<(long X, int Score)> scored = new();
        foreach (var kv in candidateVotes)
        {
            long x = kv.Key;
            int hits = 0;
            foreach (long t in ts)
            {
                long k = (long)Math.Round((double)t / x);
                if (k >= 1 && (Int128)k * x <= p.ValueLimit)
                {
                    long diff = Math.Abs(t - k * x);
                    if (diff == 0) hits += 3;
                    else if (diff <= 1000) hits += 2;
                    else if (diff <= 20000 && diff < t / 64) hits += 1;
                }
            }
            if (hits >= 4) // 至少明显帮助 2+ 个目标才值得建主干
                scored.Add((x, hits));
        }

        scored.Sort((u, v) => v.Score != u.Score ? v.Score.CompareTo(u.Score) : u.X.CompareTo(v.X));
        List<long> selected = new();
        foreach (var (x, _) in scored)
        {
            // 避免选出几乎成简单整数倍的重复主干
            bool redundant = false;
            foreach (long prev in selected)
            {
                if (x % prev == 0 && x / prev <= 16) { redundant = true; break; }
                if (prev % x == 0 && prev / x <= 16) { redundant = true; break; }
            }
            if (!redundant)
            {
                selected.Add(x);
                if (selected.Count >= maxTrunks) break;
            }
        }
        return selected;
    }

    private static long Gcd(long a, long b)
    {
        while (b != 0) { long t = a % b; a = b; b = t; }
        return a;
    }

    // =========================================================================
    // 3b. 64位确定性 Miller-Rabin 与 Pollard's Rho 极速质因数分解 (微秒级，破解 multiplicative / mixed!)
    // =========================================================================
    private static long MulMod(long a, long b, long m) => (long)((Int128)a * b % m);

    private static long PowMod(long a, long d, long m)
    {
        long res = 1;
        a %= m;
        while (d > 0)
        {
            if ((d & 1) != 0) res = MulMod(res, a, m);
            a = MulMod(a, a, m);
            d >>= 1;
        }
        return res;
    }

    private static readonly long[] MrWitnesses = [2, 325, 9375, 28178, 450775, 9780504, 1795265022];

    public static bool IsPrime64(long n)
    {
        if (n < 2) return false;
        if (n is 2 or 3 or 5 or 7 or 11 or 13 or 17 or 19 or 23 or 29 or 31 or 37) return true;
        if (n % 2 == 0 || n % 3 == 0 || n % 5 == 0 || n % 7 == 0) return false;
        long d = n - 1;
        int s = 0;
        while ((d & 1) == 0) { d >>= 1; s++; }
        foreach (long a in MrWitnesses)
        {
            if (a % n == 0) continue;
            long x = PowMod(a, d, n);
            if (x == 1 || x == n - 1) continue;
            bool comp = true;
            for (int r = 1; r < s; r++)
            {
                x = MulMod(x, x, n);
                if (x == n - 1) { comp = false; break; }
            }
            if (comp) return false;
        }
        return true;
    }

    private static long PollardRho(long n)
    {
        if ((n & 1) == 0) return 2;
        for (long c = 1; c < 32; c++)
        {
            long x = 2, y = 2, d = 1;
            long prod = 1;
            int steps = 0;
            while (d == 1)
            {
                x = (MulMod(x, x, n) + c) % n;
                y = (MulMod(y, y, n) + c) % n;
                y = (MulMod(y, y, n) + c) % n;
                long diff = Math.Abs(x - y);
                if (diff == 0) { d = n; break; }
                prod = MulMod(prod, diff, n);
                steps++;
                if ((steps & 31) == 0)
                {
                    d = Gcd(prod, n);
                    prod = 1;
                }
            }
            if (d == 1 && prod > 1) d = Gcd(prod, n);
            if (d > 1 && d < n) return d;
            // 回退逐拍 GCD
            x = 2; y = 2; d = 1;
            while (d == 1)
            {
                x = (MulMod(x, x, n) + c) % n;
                y = (MulMod(y, y, n) + c) % n;
                y = (MulMod(y, y, n) + c) % n;
                d = Gcd(Math.Abs(x - y), n);
            }
            if (d > 1 && d < n) return d;
        }
        return n;
    }

    public static void FactorizeRec(long n, List<long> primes)
    {
        if (n <= 1) return;
        if (IsPrime64(n)) { primes.Add(n); return; }
        long d = PollardRho(n);
        if (d == n) { primes.Add(n); return; }
        FactorizeRec(d, primes);
        FactorizeRec(n / d, primes);
    }

    // 生成非平凡因子对 (a, b = n / a), a <= b，用于乘积拆解 target = a * b
    public static List<long> GetCandidateDivisors(long n)
    {
        List<long> primes = new(16);
        FactorizeRec(n, primes);
        if (primes.Count <= 1) return [];
        primes.Sort();

        // 分组 (p, exp) 并枚举所有约数 (截断过多约数防止爆炸)
        List<(long P, int E)> pe = new();
        foreach (long p in primes)
        {
            if (pe.Count > 0 && pe[^1].P == p) pe[^1] = (p, pe[^1].E + 1);
            else pe.Add((p, 1));
        }

        List<long> divs = [1L];
        foreach (var (p, e) in pe)
        {
            int curCount = divs.Count;
            long pk = 1;
            for (int k = 1; k <= e; k++)
            {
                pk *= p;
                for (int i = 0; i < curCount; i++)
                {
                    if (divs.Count >= 1024) break;
                    Int128 nd = (Int128)divs[i] * pk;
                    if (nd <= n) divs.Add((long)nd);
                }
            }
        }

        HashSet<long> smallHalf = new();
        foreach (long d in divs)
        {
            if (d <= 1 || d >= n || n % d != 0) continue;
            long lo = Math.Min(d, n / d);
            if (lo >= 2) smallHalf.Add(lo);
        }

        return smallHalf.OrderByDescending(d => d).ToList();
    }

    private static List<(long Num, long Den)> Convergents(long num, long den, long maxDen, long maxNum)
    {
        List<(long, long)> res = new(8);
        long p0 = 0, p1 = 1, q0 = 1, q1 = 0;
        long a = num, b = den;
        while (b != 0)
        {
            long q = a / b;
            long r = a % b;
            Int128 p2 = (Int128)q * p1 + p0;
            Int128 q2 = (Int128)q * q1 + q0;
            if (q2 > maxDen || p2 > maxNum) break;
            long lp2 = (long)p2, lq2 = (long)q2;
            if (lp2 >= 1 && lq2 >= 1) res.Add((lp2, lq2));
            p0 = p1; p1 = lp2;
            q0 = q1; q1 = lq2;
            a = b; b = r;
        }
        return res;
    }

    // =========================================================================
    // 4. MITM (0-op, 1-op, 2-op) + 宽反向束搜索 + 动态寄存器增长引擎
    // =========================================================================
    private sealed class MitmContext
    {
        public required long ValueLimit;
        public required Dictionary<long, int> Live; // val -> reg
        public required long[] LiveValsDesc;        // sorted desc (>=2) for division
        public required long[] LargeLiveVals;       // > 100 for affine check
        public required Dictionary<long, OneOpInfo> OneOp;
        public required long[] OneOpDivsDesc;       // selected 1-op divisors (>= 20)
        public required Dictionary<long, TwoOpInfo> TwoOp;

        public static MitmContext Build(
            long?[] regs,
            int maxActiveReg,
            long valueLimit,
            Dictionary<long, TwoOpInfo>? sharedStaticTwoOp = null,
            int maxTwoOpSeeds = 1600)
        {
            Dictionary<long, int> live = new(48);
            for (int r = 0; r <= maxActiveReg; r++)
            {
                if (regs[r].HasValue)
                {
                    long v = regs[r]!.Value;
                    live.TryAdd(v, r);
                }
            }

            long[] sortedAsc = live.Keys.OrderBy(x => x).ToArray();
            int n = sortedAsc.Length;
            int[] sortedRegs = new int[n];
            for (int i = 0; i < n; i++) sortedRegs[i] = live[sortedAsc[i]];

            // 1. 构建 OneOp (极快, n <= 45 -> ~1000 次循环)
            Dictionary<long, OneOpInfo> oneOp = new(n * n * 2);
            for (int i = 0; i < n; i++)
            {
                long va = sortedAsc[i];
                int ra = sortedRegs[i];
                for (int j = i; j < n; j++)
                {
                    long vb = sortedAsc[j];
                    int rb = sortedRegs[j];

                    if (va <= valueLimit - vb)
                    {
                        long s = va + vb;
                        if (!live.ContainsKey(s)) oneOp.TryAdd(s, new OneOpInfo('+', ra, rb));
                    }
                    if (vb > va)
                    {
                        long d = vb - va;
                        if (!live.ContainsKey(d)) oneOp.TryAdd(d, new OneOpInfo('-', rb, ra));
                    }
                    if (va > 1 && vb > 1 && (Int128)va * vb <= valueLimit)
                    {
                        long prod = va * vb;
                        if (!live.ContainsKey(prod)) oneOp.TryAdd(prod, new OneOpInfo('*', ra, rb));
                    }
                    if (va > 1 && vb > va && vb % va == 0)
                    {
                        long q = vb / va;
                        if (!live.ContainsKey(q)) oneOp.TryAdd(q, new OneOpInfo('/', rb, ra));
                    }
                }
            }

            // 2. TwoOp: 若传入了预构建的静态表则直接复用 (零 GC 开销!)，否则仅构建一次
            Dictionary<long, TwoOpInfo> twoOp;
            long[] oneOpSorted = oneOp.Keys.OrderBy(x => x).ToArray();
            if (sharedStaticTwoOp != null)
            {
                twoOp = sharedStaticTwoOp;
            }
            else
            {
                int seedCount = Math.Min(oneOpSorted.Length, maxTwoOpSeeds);
                twoOp = new Dictionary<long, TwoOpInfo>(seedCount * n * 2);
                for (int sIdx = 0; sIdx < seedCount; sIdx++)
                {
                    long v1 = oneOpSorted[sIdx];
                    for (int i = 0; i < n; i++)
                    {
                        long vc = sortedAsc[i];
                        int rc = sortedRegs[i];

                        if (v1 <= valueLimit - vc)
                        {
                            long s = v1 + vc;
                            if (!live.ContainsKey(s) && !oneOp.ContainsKey(s))
                                twoOp.TryAdd(s, new TwoOpInfo(v1, '+', rc, 0));
                        }
                        if (v1 > vc)
                        {
                            long d = v1 - vc;
                            if (!live.ContainsKey(d) && !oneOp.ContainsKey(d))
                                twoOp.TryAdd(d, new TwoOpInfo(v1, '-', rc, 0));
                        }
                        else if (vc > v1)
                        {
                            long d = vc - v1;
                            if (!live.ContainsKey(d) && !oneOp.ContainsKey(d))
                                twoOp.TryAdd(d, new TwoOpInfo(v1, '-', rc, 1));
                        }
                        if (vc > 1 && (Int128)v1 * vc <= valueLimit)
                        {
                            long prod = v1 * vc;
                            if (!live.ContainsKey(prod) && !oneOp.ContainsKey(prod))
                                twoOp.TryAdd(prod, new TwoOpInfo(v1, '*', rc, 0));
                        }
                        if (vc > 1 && v1 > vc && v1 % vc == 0)
                        {
                            long q = v1 / vc;
                            if (!live.ContainsKey(q) && !oneOp.ContainsKey(q))
                                twoOp.TryAdd(q, new TwoOpInfo(v1, '/', rc, 0));
                        }
                    }
                }
            }

            long[] liveDivsDesc = sortedAsc.Where(x => x >= 2).OrderByDescending(x => x).ToArray();
            long[] largeLive = sortedAsc.Where(x => x > 100).OrderByDescending(x => x).ToArray();

            // 挑选约 80 个有代表性的 1-op 除数 (覆盖中大尺度因子，兼顾速度与覆盖率)
            List<long> oneDivs = new(120);
            foreach (long v in oneOpSorted)
            {
                if (v >= 25 && v <= 2_000_000) oneDivs.Add(v);
            }
            long[] oneOpDivsDesc;
            if (oneDivs.Count <= 80)
            {
                oneDivs.Reverse();
                oneOpDivsDesc = oneDivs.ToArray();
            }
            else
            {
                List<long> picked = new(80);
                for (int i = 0; i < 35; i++) picked.Add(oneDivs[i]);
                double step = (oneDivs.Count - 35) / 45.0;
                for (int k = 0; k < 45; k++)
                    picked.Add(oneDivs[35 + (int)(k * step)]);
                picked.Sort((a, b) => b.CompareTo(a));
                oneOpDivsDesc = picked.ToArray();
            }

            return new MitmContext
            {
                ValueLimit = valueLimit,
                Live = live,
                LiveValsDesc = liveDivsDesc,
                LargeLiveVals = largeLive,
                OneOp = oneOp,
                OneOpDivsDesc = oneOpDivsDesc,
                TwoOp = twoOp
            };
        }

        // 动态检查 val 是否为动态 OneOp 与当前 Live 的 2 步组合 (无需重建大 TwoOp 字典!)
        public List<Inst>? TryEmitDynamicTwoOp(long val, int dst)
        {
            if (TwoOp.ContainsKey(val)) return EmitTwoOp(val, dst);
            foreach (var (vc, rc) in Live)
            {
                // v1 + vc = val => v1 = val - vc
                if (val > vc && OneOp.ContainsKey(val - vc))
                {
                    var res = EmitOneOp(val - vc, dst);
                    res.Add(new Inst('+', dst, rc, dst));
                    return res;
                }
                // v1 - vc = val => v1 = val + vc
                if (val <= ValueLimit - vc && OneOp.ContainsKey(val + vc))
                {
                    var res = EmitOneOp(val + vc, dst);
                    res.Add(new Inst('-', dst, rc, dst));
                    return res;
                }
                // vc - v1 = val => v1 = vc - val
                if (vc > val && OneOp.ContainsKey(vc - val))
                {
                    var res = EmitOneOp(vc - val, dst);
                    res.Add(new Inst('-', rc, dst, dst));
                    return res;
                }
                // v1 * vc = val
                if (vc > 1 && val % vc == 0 && OneOp.ContainsKey(val / vc))
                {
                    var res = EmitOneOp(val / vc, dst);
                    res.Add(new Inst('*', dst, rc, dst));
                    return res;
                }
                // v1 / vc = val => v1 = val * vc
                if (vc > 1 && (Int128)val * vc <= ValueLimit && OneOp.ContainsKey(val * vc))
                {
                    var res = EmitOneOp(val * vc, dst);
                    res.Add(new Inst('/', dst, rc, dst));
                    return res;
                }
            }
            return null;
        }

        public List<Inst> EmitOneOp(long val, int dst)
        {
            var info = OneOp[val];
            return [new Inst(info.Op, info.Ra, info.Rb, dst)];
        }

        public List<Inst> EmitTwoOp(long val, int dst)
        {
            var info = TwoOp[val];
            if (Live.TryGetValue(info.V1, out int r1))
            {
                return info.Dir == 0
                    ? [new Inst(info.Op2, r1, info.Rc, dst)]
                    : [new Inst(info.Op2, info.Rc, r1, dst)];
            }
            var o1 = OneOp[info.V1];
            List<Inst> res = [new Inst(o1.Op, o1.Ra, o1.Rb, dst)];
            if (info.Dir == 0)
                res.Add(new Inst(info.Op2, dst, info.Rc, dst));
            else
                res.Add(new Inst(info.Op2, info.Rc, dst, dst));
            return res;
        }
    }

    // 使用 (s0, s1) 两个临时寄存器构造 val 到 s0 (若已在 Live 则返回空列表，outReg = Live[val])
    private static List<Inst>? BeamSynthesize(
        long target,
        MitmContext ctx,
        int s0,
        int s1,
        int beamWidth,
        int maxAllowedSteps,
        out int outReg)
    {
        outReg = s0;
        if (target < 1 || target > ctx.ValueLimit) return null;
        if (ctx.Live.TryGetValue(target, out int existingReg))
        {
            outReg = existingReg;
            return [];
        }
        if (maxAllowedSteps < 1) return null;
        if (ctx.OneOp.ContainsKey(target))
            return ctx.EmitOneOp(target, s0);
        if (maxAllowedSteps < 2) return null;
        var dyn2 = ctx.TryEmitDynamicTwoOp(target, s0);
        if (dyn2 != null)
            return dyn2;
        if (maxAllowedSteps < 3) return null;

        // 快速检查 3-op: (1-op) * (1-op) = target (利用 s0 和 s1!)
        for (int i = ctx.OneOpDivsDesc.Length - 1; i >= 0; i--)
        {
            long u = ctx.OneOpDivsDesc[i];
            if ((Int128)u * u > target) break;
            if (target % u == 0)
            {
                long v = target / u;
                if (ctx.OneOp.ContainsKey(v))
                {
                    var p1 = ctx.EmitOneOp(u, s0);
                    var p2 = ctx.EmitOneOp(v, s1);
                    p1.AddRange(p2);
                    p1.Add(new Inst('*', s0, s1, s0));
                    return p1;
                }
            }
        }

        // 反向束搜索: 按精确前向代价分层 0 .. maxDepth
        int maxDepth = Math.Min(maxAllowedSteps, 15);
        List<long>[] layers = new List<long>[maxDepth + 1];
        for (int i = 0; i <= maxDepth; i++) layers[i] = new();
        layers[0].Add(target);

        // 记录到达每个状态 q 的最优反向深度以及回推一步的前向指令模板
        // stepMap[q] = (parentX, forwardOpsFromQInS0ToParentXInS0)
        Dictionary<long, int> bestDepth = new(beamWidth * 8) { [target] = 0 };
        Dictionary<long, (long Parent, Inst[] Ops)> nextStep = new(beamWidth * 8);

        int bestTotal = maxAllowedSteps + 1;
        long bestHitNode = -1;
        List<Inst>? bestHitInit = null;

        void CheckTerminalOrPush(long q, int newDepth, long parentX, Inst[] forwardOps)
        {
            if (q < 1 || newDepth >= bestTotal) return;

            if (ctx.Live.TryGetValue(q, out int rLive))
            {
                // 0 步起手: 把首条指令里的 s0 输入直接替换成 rLive!
                if (newDepth < bestTotal)
                {
                    bestTotal = newDepth;
                    bestHitNode = parentX;
                    Inst[] patched = (Inst[])forwardOps.Clone();
                    // 第一条读取 s0 的指令改为读取 rLive
                    for (int k = 0; k < patched.Length; k++)
                    {
                        int na = patched[k].A == s0 ? rLive : patched[k].A;
                        int nb = patched[k].B == s0 ? rLive : patched[k].B;
                        patched[k] = patched[k] with { A = na, B = nb };
                        if (patched[k].Dst == s0) break;
                    }
                    bestHitInit = new List<Inst>(patched);
                }
                return;
            }
            if (newDepth + 1 < bestTotal && ctx.OneOp.ContainsKey(q))
            {
                bestTotal = newDepth + 1;
                bestHitNode = parentX;
                var init = ctx.EmitOneOp(q, s0);
                init.AddRange(forwardOps);
                bestHitInit = init;
                return;
            }
            if (newDepth + 2 < bestTotal && ctx.TwoOp.ContainsKey(q))
            {
                bestTotal = newDepth + 2;
                bestHitNode = parentX;
                var init = ctx.EmitTwoOp(q, s0);
                init.AddRange(forwardOps);
                bestHitInit = init;
                return;
            }

            // 否则加入束搜索下一层 (因为 TwoOp 已覆盖 <=2 步，只有 newDepth + 3 < bestTotal 才有必要继续搜!)
            if (newDepth + 3 < bestTotal && newDepth <= maxDepth)
            {
                if (!bestDepth.TryGetValue(q, out int oldD) || newDepth < oldD)
                {
                    bestDepth[q] = newDepth;
                    nextStep[q] = (parentX, forwardOps);
                    layers[newDepth].Add(q);
                }
            }
        }

        long vl = ctx.ValueLimit;
        var liveDivs = ctx.LiveValsDesc;
        var oneDivs = ctx.OneOpDivsDesc;

        for (int dLayer = 0; dLayer <= maxDepth; dLayer++)
        {
            if (dLayer >= bestTotal) break;
            var raw = layers[dLayer];
            if (raw.Count == 0) continue;

            // 去重并优先保留数值最小的 beamWidth 个状态
            raw.Sort();
            List<long> beam = new(Math.Min(raw.Count, beamWidth));
            long prev = -1;
            foreach (long x in raw)
            {
                if (x == prev) continue;
                prev = x;
                if (bestDepth[x] != dLayer) continue;
                beam.Add(x);
                if (beam.Count >= beamWidth) break;
            }

            foreach (long x in beam)
            {
                if (dLayer + 1 >= bestTotal) break;

                // (1) +1 步: 整除 Live 中的 d (前向: s0 = s0 * rd)
                for (int i = 0; i < liveDivs.Length; i++)
                {
                    long d = liveDivs[i];
                    if (d > x) continue;
                    if (x % d == 0)
                    {
                        int rd = ctx.Live[d];
                        CheckTerminalOrPush(x / d, dLayer + 1, x, [new Inst('*', s0, rd, s0)]);
                    }
                }

                // 第 0 层额外允许 +1 步加减 Live 常量 (处理 target ± c 恰好能被大数整除的情况)
                if (dLayer == 0 && dLayer + 1 < bestTotal)
                {
                    for (int i = 0; i < liveDivs.Length; i++)
                    {
                        long c = liveDivs[i];
                        int rc = ctx.Live[c];
                        if (x > c)
                            CheckTerminalOrPush(x - c, 1, x, [new Inst('+', s0, rc, s0)]);
                        if (x <= vl - c)
                            CheckTerminalOrPush(x + c, 1, x, [new Inst('-', s0, rc, s0)]);
                    }
                }

                if (dLayer + 2 >= bestTotal) continue;

                // (2) +2 步: 除以 Live 中的 d，余数 ±r 在 Live 中
                // 以及 +3 步: 除以较大的 Live d (>=30)，余数 ±r 在 OneOp 中 (借用 s1 算 r!)
                bool allow3 = dLayer + 3 < bestTotal;
                for (int i = 0; i < liveDivs.Length; i++)
                {
                    long d = liveDivs[i];
                    if (d < 5) break;
                    if (d > x + d) continue;
                    long r = x % d;
                    if (r == 0) continue;
                    int rd = ctx.Live[d];

                    // Case +r: x = q * d + r
                    if (x > r)
                    {
                        if (ctx.Live.TryGetValue(r, out int rr))
                        {
                            CheckTerminalOrPush((x - r) / d, dLayer + 2, x,
                                [new Inst('*', s0, rd, s0), new Inst('+', s0, rr, s0)]);
                        }
                        else if (allow3 && d >= 30 && ctx.OneOp.TryGetValue(r, out var rop))
                        {
                            CheckTerminalOrPush((x - r) / d, dLayer + 3, x,
                                [new Inst('*', s0, rd, s0), new Inst(rop.Op, rop.Ra, rop.Rb, s1), new Inst('+', s0, s1, s0)]);
                        }
                    }

                    // Case -dr: x = q * d - dr  (需满足 q * d = x + dr <= vl)
                    long dr = d - r;
                    if (x <= vl - dr)
                    {
                        if (ctx.Live.TryGetValue(dr, out int rdr))
                        {
                            CheckTerminalOrPush((x + dr) / d, dLayer + 2, x,
                                [new Inst('*', s0, rd, s0), new Inst('-', s0, rdr, s0)]);
                        }
                        else if (allow3 && d >= 30 && ctx.OneOp.TryGetValue(dr, out var drop))
                        {
                            CheckTerminalOrPush((x + dr) / d, dLayer + 3, x,
                                [new Inst('*', s0, rd, s0), new Inst(drop.Op, drop.Ra, drop.Rb, s1), new Inst('-', s0, s1, s0)]);
                        }
                    }
                }

                // (3) +2 步: 整除 OneOp 中的大除数 D (s1 = 1op(D), s0 = s0 * s1)
                //     以及 +3 步: 除以 OneOp 大除数 D (>=100)，余数 ±r 在 Live 中!
                bool allowOneDivRem = dLayer + 3 < bestTotal;
                for (int i = 0; i < oneDivs.Length; i++)
                {
                    long bigD = oneDivs[i];
                    if (bigD > x + bigD) continue;
                    long r = x % bigD;
                    if (r == 0)
                    {
                        var dop = ctx.OneOp[bigD];
                        CheckTerminalOrPush(x / bigD, dLayer + 2, x,
                            [new Inst(dop.Op, dop.Ra, dop.Rb, s1), new Inst('*', s0, s1, s0)]);
                    }
                    else if (allowOneDivRem && bigD >= 100)
                    {
                        if (x > r && ctx.Live.TryGetValue(r, out int rr))
                        {
                            var dop = ctx.OneOp[bigD];
                            CheckTerminalOrPush((x - r) / bigD, dLayer + 3, x,
                                [new Inst(dop.Op, dop.Ra, dop.Rb, s1), new Inst('*', s0, s1, s0), new Inst('+', s0, rr, s0)]);
                        }
                        long dr = bigD - r;
                        if (x <= vl - dr && ctx.Live.TryGetValue(dr, out int rdr))
                        {
                            var dop = ctx.OneOp[bigD];
                            CheckTerminalOrPush((x + dr) / bigD, dLayer + 3, x,
                                [new Inst(dop.Op, dop.Ra, dop.Rb, s1), new Inst('*', s0, s1, s0), new Inst('-', s0, rdr, s0)]);
                        }
                    }
                }
            }
        }

        if (bestHitInit == null) return null;

        List<Inst> full = new(bestHitInit);
        long cur = bestHitNode;
        while (cur != target)
        {
            var (parentX, ops) = nextStep[cur];
            full.AddRange(ops);
            cur = parentX;
        }
        return full;
    }

    // 综合直接合成 + 仿射关联 T = k * V ± diff (利用第 3 个临时寄存器 s2 暂存 k*V!)
    private static List<Inst>? FindBestPlanForTarget(
        long target,
        MitmContext ctx,
        int s0,
        int s1,
        int s2,
        int beamWidth)
    {
        if (ctx.Live.ContainsKey(target)) return [];

        int maxCap = 15;
        List<Inst>? best = BeamSynthesize(target, ctx, s0, s1, beamWidth, maxCap, out int _);
        int bestLen = best?.Count ?? 999;
        if (bestLen <= 2) return best;

        // 0) Pollard's Rho 质因数分解乘积拆解: target = A * B (破解合数与 multiplicative / mixed!)
        if (bestLen >= 4 && target > 1000)
        {
            var candDivs = GetCandidateDivisors(target);
            if (candDivs.Count > 0)
            {
                // 优先挑选: (i) 1 个在 Live/OneOp/TwoOp 中的最大因子; (ii) 1 个最接近 sqrt(target) 的平衡因子 (兼顾精度与速度!)
                List<long> chosenA = new(2);
                foreach (long a in candDivs)
                {
                    long b = target / a;
                    if (ctx.Live.ContainsKey(a) || ctx.OneOp.ContainsKey(a) || ctx.TwoOp.ContainsKey(a) ||
                        ctx.Live.ContainsKey(b) || ctx.OneOp.ContainsKey(b) || ctx.TwoOp.ContainsKey(b))
                    {
                        chosenA.Add(a);
                        break;
                    }
                }
                if (!chosenA.Contains(candDivs[0])) chosenA.Add(candDivs[0]);

                foreach (long a in chosenA)
                {
                    if (bestLen <= 3) break;
                    long b = target / a;
                    // 先用 (s0, s1) 构造 a，然后把最终输出重定向到 s2!
                    int allowA = bestLen - 2;
                    if (allowA < 0) continue;
                    var planA = BeamSynthesize(a, ctx, s0, s1, Math.Min(beamWidth, 100), allowA, out int regA);
                    if (planA == null) continue;

                    List<Inst> opsA = new(planA);
                    int holdA = regA;
                    if (opsA.Count > 0)
                    {
                        opsA[^1] = opsA[^1] with { Dst = s2 };
                        holdA = s2;
                    }

                    int allowB = bestLen - opsA.Count - 2;
                    if (allowB < 0) continue;
                    var planB = BeamSynthesize(b, ctx, s0, s1, Math.Min(beamWidth, 100), allowB, out int regB);
                    if (planB == null) continue;

                    int total = opsA.Count + planB.Count + 1;
                    if (total < bestLen)
                    {
                        var comb = new List<Inst>(total);
                        comb.AddRange(opsA);
                        comb.AddRange(planB);
                        comb.Add(new Inst('*', holdA, regB, s0));
                        best = comb;
                        bestLen = comb.Count;
                    }
                }
            }
        }
        // 检查与所有已缓存大数 V 的仿射/倍数/整除关系: target = k * V ± diff 及 target = (V ± diff) / k
        long bestCandDiff = long.MaxValue;
        (int KvReg, List<Inst> KvOps, long Kv, long Diff)? topBeamAffine = null;

        foreach (long v in ctx.LargeLiveVals)
        {
            if (bestLen <= 2) break;
            int rv = ctx.Live[v];

            // 1) 向下整除/近似约数: V ≈ kDiv * target => target = (V - rem) / kDiv
            if (v > target)
            {
                long kDiv = (long)Math.Round((double)v / target);
                if (kDiv >= 2 && (Int128)kDiv * target <= ctx.ValueLimit + 200_000)
                {
                    long prod = kDiv * target;
                    long rem = Math.Abs(v - prod);
                    if (rem == 0)
                    {
                        if (ctx.Live.TryGetValue(kDiv, out int rq))
                            return [new Inst('/', rv, rq, s0)];
                        if (2 < bestLen && ctx.OneOp.ContainsKey(kDiv))
                        {
                            var cand = ctx.EmitOneOp(kDiv, s0);
                            cand.Add(new Inst('/', rv, s0, s0));
                            best = cand; bestLen = 2; break;
                        }
                        if (3 < bestLen)
                        {
                            var p2 = ctx.TryEmitDynamicTwoOp(kDiv, s0);
                            if (p2 != null)
                            {
                                p2.Add(new Inst('/', rv, s0, s0));
                                best = p2; bestLen = 3;
                            }
                        }
                    }
                    else if (rem <= 200_000 && prod <= ctx.ValueLimit && ctx.Live.TryGetValue(kDiv, out int rkDiv))
                    {
                        char opRem = v > prod ? '-' : '+'; // prod = v - rem 或 v + rem
                        if (2 < bestLen && ctx.Live.TryGetValue(rem, out int rRem))
                        {
                            best = [new Inst(opRem, rv, rRem, s0), new Inst('/', s0, rkDiv, s0)];
                            bestLen = 2; break;
                        }
                        if (3 < bestLen && ctx.OneOp.ContainsKey(rem))
                        {
                            var cand = ctx.EmitOneOp(rem, s0);
                            cand.Add(new Inst(opRem, rv, s0, s0));
                            cand.Add(new Inst('/', s0, rkDiv, s0));
                            best = cand; bestLen = 3;
                        }
                    }
                }
            }

            // 2) k = round(target / v) (同时检查 k = 1)
            long kEst = target >= v ? (long)Math.Round((double)target / v) : 1;
            ReadOnlySpan<long> ks = kEst == 1 ? [1L] : [kEst, 1L];
            foreach (long k in ks)
            {
                if (k < 1) continue;
                if ((Int128)k * v > ctx.ValueLimit) continue;
                long kv = k * v;
                long diff = Math.Abs(target - kv);
                if (diff >= target / 16 && diff > 200_000) continue;

                List<Inst> kvOps = new(3);
                int kvReg;
                if (k == 1)
                {
                    kvReg = rv;
                }
                else if (ctx.Live.TryGetValue(k, out int rk))
                {
                    kvOps.Add(new Inst('*', rv, rk, s2));
                    kvReg = s2;
                }
                else if (ctx.OneOp.ContainsKey(k))
                {
                    kvOps.AddRange(ctx.EmitOneOp(k, s2));
                    kvOps.Add(new Inst('*', rv, s2, s2));
                    kvReg = s2;
                }
                else if (diff == 0)
                {
                    int allowK = bestLen - 2;
                    if (allowK >= 0)
                    {
                        var kPlan = BeamSynthesize(k, ctx, s0, s1, Math.Min(beamWidth, 120), allowK, out int kOut);
                        if (kPlan != null && kPlan.Count + 1 < bestLen)
                        {
                            var cand = new List<Inst>(kPlan) { new Inst('*', rv, kOut, s0) };
                            best = cand;
                            bestLen = cand.Count;
                        }
                    }
                    continue;
                }
                else if (ctx.TwoOp.ContainsKey(k))
                {
                    kvOps.AddRange(ctx.EmitTwoOp(k, s2));
                    kvOps.Add(new Inst('*', rv, s2, s2));
                    kvReg = s2;
                }
                else
                {
                    continue;
                }

                if (diff == 0)
                {
                    if (kvOps.Count < bestLen)
                    {
                        kvOps[^1] = kvOps[^1] with { Dst = s0 };
                        best = kvOps;
                        bestLen = best.Count;
                    }
                    continue;
                }

                char op = target > kv ? '+' : '-';

                // O(1) 快速查表 diff (0, 1, 2 步)
                if (ctx.Live.TryGetValue(diff, out int rDiff))
                {
                    if (kvOps.Count + 1 < bestLen)
                    {
                        var cand = new List<Inst>(kvOps) { new Inst(op, kvReg, rDiff, s0) };
                        best = cand; bestLen = cand.Count;
                    }
                }
                else if (kvOps.Count + 2 < bestLen && ctx.OneOp.ContainsKey(diff))
                {
                    var cand = new List<Inst>(kvOps);
                    cand.AddRange(ctx.EmitOneOp(diff, s0));
                    cand.Add(new Inst(op, kvReg, s0, s0));
                    best = cand; bestLen = cand.Count;
                }
                else if (kvOps.Count + 3 < bestLen)
                {
                    var d2 = ctx.TryEmitDynamicTwoOp(diff, s0);
                    if (d2 != null)
                    {
                        var cand = new List<Inst>(kvOps);
                        cand.AddRange(d2);
                        cand.Add(new Inst(op, kvReg, s0, s0));
                        best = cand; bestLen = cand.Count;
                    }
                    else if (diff < bestCandDiff && diff < target / 256)
                    {
                        bestCandDiff = diff;
                        topBeamAffine = (kvReg, kvOps, kv, diff);
                    }
                }
            }
        }

        // 仅对最接近的 1 个小残差候选调用束搜索
        if (topBeamAffine.HasValue)
        {
            var (kvReg, kvOps, kv, diff) = topBeamAffine.Value;
            int allowDiff = bestLen - kvOps.Count - 2;
            if (allowDiff >= 3)
            {
                var diffPlan = BeamSynthesize(diff, ctx, s0, s1, Math.Min(beamWidth, 120), allowDiff, out int diffReg);
                if (diffPlan != null && kvOps.Count + diffPlan.Count + 1 < bestLen)
                {
                    char op = target > kv ? '+' : '-';
                    var cand = new List<Inst>(kvOps);
                    cand.AddRange(diffPlan);
                    cand.Add(new Inst(op, kvReg, diffReg, s0));
                    best = cand;
                }
            }
        }

        return best;
    }

    // =========================================================================
    // 5. 多配置求解器：紧凑动态增长 + 主干注入 + 大常量表
    // =========================================================================
    private sealed record SolverConfig(
        string Name,
        int SmallMax,
        (int A, int B)[] ProductPairs,
        bool KeepStartingValues,
        bool InjectTrunks,
        int BeamWidth
    );

    private static List<Inst>? RunConfig(Puzzle p, SolverConfig cfg, List<long> trunks)
    {
        int numRegs = p.NumRegs;
        int s0 = numRegs - 1; // 47
        int s1 = numRegs - 2; // 46
        int s2 = numRegs - 3; // 45
        int maxUsable = numRegs - 3; // 0..44 共 45 个槽位

        long?[] regs = new long?[numRegs];
        bool[] pinned = new bool[numRegs]; // pinned 的常量不参与淘汰
        HashSet<long> seen = new();
        List<Inst> masterProg = new();

        for (int i = 0; i < p.StartingValues.Length; i++)
        {
            regs[i] = p.StartingValues[i];
            seen.Add(p.StartingValues[i]);
        }

        int nextConstReg = 0;
        Dictionary<long, int> constMap = new();

        if (cfg.KeepStartingValues)
        {
            for (int i = 0; i < p.StartingValues.Length; i++)
            {
                pinned[i] = true;
                constMap.TryAdd(p.StartingValues[i], i);
            }
            nextConstReg = p.StartingValues.Length;
        }

        void EmitAndRecord(Inst ins)
        {
            long va = regs[ins.A]!.Value;
            long vb = regs[ins.B]!.Value;
            long res = ins.Op switch
            {
                '+' => va + vb,
                '-' => va - vb,
                '*' => va * vb,
                '/' => va / vb,
                _ => throw new InvalidOperationException()
            };
            regs[ins.Dst] = res;
            seen.Add(res);
            masterProg.Add(ins);
        }

        // 1. 优先利用 starting_values 两两 1 步运算直接命中 1..SmallMax 中的小常量 (省去冗余前置步骤!)
        if (cfg.KeepStartingValues && p.StartingValues.Length >= 2)
        {
            var svEntries = constMap.ToArray();
            for (int i = 0; i < svEntries.Length; i++)
            {
                for (int j = i; j < svEntries.Length; j++)
                {
                    long va = svEntries[i].Key, vb = svEntries[j].Key;
                    int ra = svEntries[i].Value, rb = svEntries[j].Value;
                    long hi = Math.Max(va, vb), lo = Math.Min(va, vb);
                    int rHi = va >= vb ? ra : rb, rLo = va >= vb ? rb : ra;

                    if (hi > lo && hi - lo <= cfg.SmallMax && !constMap.ContainsKey(hi - lo) && nextConstReg < maxUsable)
                    {
                        EmitAndRecord(new Inst('-', rHi, rLo, nextConstReg));
                        pinned[nextConstReg] = true; constMap[hi - lo] = nextConstReg++;
                    }
                    if (lo >= 1 && hi % lo == 0 && hi / lo <= cfg.SmallMax && !constMap.ContainsKey(hi / lo) && nextConstReg < maxUsable)
                    {
                        EmitAndRecord(new Inst('/', rHi, rLo, nextConstReg));
                        pinned[nextConstReg] = true; constMap[hi / lo] = nextConstReg++;
                    }
                    if (va + vb <= cfg.SmallMax && va + vb <= p.ValueLimit && !constMap.ContainsKey(va + vb) && nextConstReg < maxUsable)
                    {
                        EmitAndRecord(new Inst('+', ra, rb, nextConstReg));
                        pinned[nextConstReg] = true; constMap[va + vb] = nextConstReg++;
                    }
                }
            }
        }

        // 2. 构造 1 (若尚未存在)
        if (!constMap.ContainsKey(1) && p.ValueLimit >= 1 && nextConstReg < maxUsable)
        {
            EmitAndRecord(new Inst('/', 0, 0, nextConstReg));
            pinned[nextConstReg] = true;
            constMap[1] = nextConstReg;
            nextConstReg++;
        }

        // 2. 用二叉树加法 v = (v/2) + (v - v/2) 构造 2..SmallMax (使未用叶子节点可被 DCE 直接剪掉!)
        for (int v = 2; v <= cfg.SmallMax && v <= p.ValueLimit; v++)
        {
            if (constMap.ContainsKey(v)) continue;
            if (nextConstReg >= maxUsable) break;
            int h1 = v / 2;
            int h2 = v - h1;
            if (constMap.TryGetValue(h1, out int r1) && constMap.TryGetValue(h2, out int r2))
            {
                EmitAndRecord(new Inst('+', r1, r2, nextConstReg));
                pinned[nextConstReg] = true;
                constMap[v] = nextConstReg;
                nextConstReg++;
            }
        }

        // 3. 构造层级乘积常量 (大尺度除数)
        foreach (var (a, b) in cfg.ProductPairs)
        {
            if (nextConstReg >= maxUsable) break;
            if (constMap.TryGetValue(a, out int ra) && constMap.TryGetValue(b, out int rb))
            {
                Int128 prod = (Int128)a * b;
                if (prod <= p.ValueLimit)
                {
                    long lp = (long)prod;
                    if (!constMap.ContainsKey(lp))
                    {
                        EmitAndRecord(new Inst('*', ra, rb, nextConstReg));
                        pinned[nextConstReg] = true;
                        constMap[lp] = nextConstReg;
                        nextConstReg++;
                    }
                }
            }
        }

        // 缓存槽: [nextConstReg .. maxUsable - 1]
        List<int> cacheSlots = new();
        for (int r = nextConstReg; r < maxUsable; r++) cacheSlots.Add(r);
        HashSet<int> isTargetSlot = new(); // 优先保留真正的 target / 主干，优先淘汰普通中间值

        // 重要优化: 静态 TwoOp 只在 pinned 常量建立后构建一次 (所有非淘汰寄存器永不失效!)
        var initCtx = MitmContext.Build(regs, nextConstReg - 1, p.ValueLimit);
        var staticTwoOp = initCtx.TwoOp;

        // 如果启用主干节点注入，先把挖掘出的隐藏主干节点作为高优前置节点构造进缓存！
        if (cfg.InjectTrunks && trunks.Count > 0 && cacheSlots.Count >= 2)
        {
            foreach (long tr in trunks)
            {
                if (seen.Contains(tr)) continue;
                var ctxTr = MitmContext.Build(regs, maxUsable - 1, p.ValueLimit, staticTwoOp);
                var plan = FindBestPlanForTarget(tr, ctxTr, s0, s1, s2, cfg.BeamWidth);
                if (plan == null) continue;
                if (plan.Count > 0)
                    AppendPlanWithFreeCapture(plan, s0, s1, s2, regs, cacheSlots, isTargetSlot, [], isImportant: true, EmitAndRecord);
            }
        }

        // 收集剩余未完成的目标
        List<long> remaining = p.Targets.Where(t => !seen.Contains(t)).Distinct().OrderBy(t => t).ToList();
        if (remaining.Count == 0) return masterProg;

        // 若没有缓存槽 (全表模式)，按从小到大依次构造到 s0
        if (cacheSlots.Count <= 1)
        {
            var ctxStatic = MitmContext.Build(regs, maxUsable - 1, p.ValueLimit, maxTwoOpSeeds: 2200);
            foreach (long t in remaining)
            {
                if (seen.Contains(t)) continue;
                var plan = FindBestPlanForTarget(t, ctxStatic, s0, s1, s2, cfg.BeamWidth);
                if (plan == null) return null;
                foreach (var ins in plan) EmitAndRecord(ins);
            }
            return masterProg;
        }

        // 动态增长贪心 MST 模式:
        // 先用初始上下文计算一次每个目标的基准方案 (仅引用 pinned 寄存器，因此永远合法可复用!)
        var baseCtx = MitmContext.Build(regs, nextConstReg - 1, p.ValueLimit, staticTwoOp);
        Dictionary<long, List<Inst>> pinnedPlans = new(remaining.Count);
        foreach (long t in remaining)
        {
            var pl = FindBestPlanForTarget(t, baseCtx, s0, s1, s2, cfg.BeamWidth);
            if (pl != null) pinnedPlans[t] = pl;
        }

        // 快速仅检查与动态缓存大数的仿射关系 (零全量束搜索!)
        List<Inst>? QuickAffineOrMitmCheck(long t, MitmContext ctx, int currentBestLen)
        {
            if (ctx.Live.ContainsKey(t)) return [];
            if (currentBestLen <= 1) return null;
            if (ctx.OneOp.ContainsKey(t)) return ctx.EmitOneOp(t, s0);
            if (currentBestLen <= 2) return null;
            var d2 = ctx.TryEmitDynamicTwoOp(t, s0);
            if (d2 != null) return d2;

            List<Inst>? best = null;
            int bestLen = currentBestLen;

            foreach (long v in ctx.LargeLiveVals)
            {
                if (bestLen <= 2) break;
                int rv = ctx.Live[v];
                if (v > t && v % t == 0)
                {
                    long q = v / t;
                    if (ctx.Live.TryGetValue(q, out int rq)) return [new Inst('/', rv, rq, s0)];
                    if (2 < bestLen && ctx.OneOp.ContainsKey(q))
                    {
                        var c = ctx.EmitOneOp(q, s0); c.Add(new Inst('/', rv, s0, s0));
                        best = c; bestLen = 2; break;
                    }
                }

                long kEst = t >= v ? (long)Math.Round((double)t / v) : 1;
                ReadOnlySpan<long> ks = kEst == 1 ? [1L] : [kEst, 1L];
                foreach (long k in ks)
                {
                    if (k < 1 || (Int128)k * v > ctx.ValueLimit) continue;
                    long kv = k * v;
                    long diff = Math.Abs(t - kv);
                    if (diff >= t / 32 && diff > 200_000) continue;

                    List<Inst> kvOps = new(3);
                    int kvReg;
                    if (k == 1) kvReg = rv;
                    else if (ctx.Live.TryGetValue(k, out int rk)) { kvOps.Add(new Inst('*', rv, rk, s2)); kvReg = s2; }
                    else if (ctx.OneOp.ContainsKey(k)) { kvOps.AddRange(ctx.EmitOneOp(k, s2)); kvOps.Add(new Inst('*', rv, s2, s2)); kvReg = s2; }
                    else if (ctx.TwoOp.ContainsKey(k)) { kvOps.AddRange(ctx.EmitTwoOp(k, s2)); kvOps.Add(new Inst('*', rv, s2, s2)); kvReg = s2; }
                    else continue;

                    if (diff == 0)
                    {
                        if (kvOps.Count < bestLen)
                        {
                            kvOps[^1] = kvOps[^1] with { Dst = s0 };
                            best = kvOps; bestLen = best.Count;
                        }
                        continue;
                    }

                    char op = t > kv ? '+' : '-';
                    if (kvOps.Count + 1 < bestLen && ctx.Live.TryGetValue(diff, out int rd))
                    {
                        var c = new List<Inst>(kvOps) { new Inst(op, kvReg, rd, s0) };
                        best = c; bestLen = c.Count;
                    }
                    else if (kvOps.Count + 2 < bestLen && ctx.OneOp.ContainsKey(diff))
                    {
                        var c = new List<Inst>(kvOps); c.AddRange(ctx.EmitOneOp(diff, s0)); c.Add(new Inst(op, kvReg, s0, s0));
                        best = c; bestLen = c.Count;
                    }
                    else if (kvOps.Count + 3 < bestLen)
                    {
                        var diff2 = ctx.TryEmitDynamicTwoOp(diff, s0);
                        if (diff2 != null)
                        {
                            var c = new List<Inst>(kvOps); c.AddRange(diff2); c.Add(new Inst(op, kvReg, s0, s0));
                            best = c; bestLen = c.Count;
                        }
                    }
                }
            }
            return best;
        }

        while (remaining.Count > 0)
        {
            remaining.RemoveAll(t => seen.Contains(t));
            if (remaining.Count == 0) break;

            var ctx = MitmContext.Build(regs, maxUsable - 1, p.ValueLimit, staticTwoOp);

            long bestT = -1;
            List<Inst>? bestPlan = null;
            int bestCost = 999999;

            foreach (long t in remaining)
            {
                pinnedPlans.TryGetValue(t, out var pPlan);
                int curLimit = pPlan?.Count ?? 999;
                var fastCand = QuickAffineOrMitmCheck(t, ctx, curLimit);
                var chosen = fastCand ?? pPlan;
                if (chosen != null && chosen.Count < bestCost)
                {
                    bestCost = chosen.Count;
                    bestPlan = chosen;
                    bestT = t;
                    if (bestCost <= 1) break;
                }
            }

            // 对选出的下一个目标 (或若尚未找到解)，基于当前最新的全部动态寄存器做一次完整束宽精搜！
            if (bestT == -1) bestT = remaining[0];
            if (bestCost >= 3)
            {
                var refined = FindBestPlanForTarget(bestT, ctx, s0, s1, s2, cfg.BeamWidth);
                if (refined != null && refined.Count < bestCost)
                {
                    bestPlan = refined;
                    bestCost = refined.Count;
                }
            }

            if (bestPlan == null) return null;

            if (bestPlan.Count > 0)
            {
                AppendPlanWithFreeCapture(bestPlan, s0, s1, s2, regs, cacheSlots, isTargetSlot, remaining, isImportant: true, EmitAndRecord);
            }
            remaining.Remove(bestT);
        }

        return masterProg;
    }

    // SSA 零成本中间寄存器捕获: 将 (s0, s1, s2) 上的全部中间结果和最终结果直接写入空闲缓存槽，且智能淘汰低亲和度缓存!
    private static void AppendPlanWithFreeCapture(
        List<Inst> plan,
        int s0,
        int s1,
        int s2,
        long?[] regs,
        List<int> cacheSlots,
        HashSet<int> isTargetSlot,
        List<long> remainingTargets,
        bool isImportant,
        Action<Inst> emit)
    {
        if (plan.Count == 0 || cacheSlots.Count == 0)
        {
            foreach (var ins in plan) emit(ins);
            return;
        }

        int PickCacheSlot(bool forFinalTarget)
        {
            foreach (int r in cacheSlots)
                if (!regs[r].HasValue) return r;

            if (!forFinalTarget) return -1;

            foreach (int r in cacheSlots)
                if (!isTargetSlot.Contains(r)) return r;

            // 智能亲和度淘汰: 保护能近似整除剩余目标的缓存值!
            int worstSlot = cacheSlots[0];
            double worstUtility = double.MaxValue;
            foreach (int r in cacheSlots)
            {
                long v = regs[r]!.Value;
                if (v <= 0) { worstSlot = r; break; }
                double util = 0;
                foreach (long rt in remainingTargets)
                {
                    if (rt == v) { util += 1000; continue; }
                    long k = rt >= v ? (long)Math.Round((double)rt / v) : (long)Math.Round((double)v / rt);
                    if (k >= 1 && k <= 500)
                    {
                        long diff = rt >= v ? Math.Abs(rt - k * v) : Math.Abs(v - k * rt);
                        if (diff == 0) util += 50;
                        else if (diff < 2000) util += 25;
                        else if (diff < 100_000) util += 5;
                    }
                }
                if (util < worstUtility)
                {
                    worstUtility = util;
                    worstSlot = r;
                    if (util == 0) break;
                }
            }
            cacheSlots.Remove(worstSlot);
            cacheSlots.Add(worstSlot);
            return worstSlot;
        }

        int curS0 = s0, curS1 = s1, curS2 = s2;
        int MapRead(int reg)
        {
            if (reg == s0) return curS0;
            if (reg == s1) return curS1;
            if (reg == s2) return curS2;
            return reg;
        }

        for (int i = 0; i < plan.Count; i++)
        {
            var ins = plan[i];
            int a = MapRead(ins.A);
            int b = MapRead(ins.B);
            int dst = ins.Dst;

            bool isLast = i == plan.Count - 1;
            if (isLast && dst == s0)
            {
                int slot = PickCacheSlot(forFinalTarget: true);
                if (slot != -1)
                {
                    dst = slot;
                    curS0 = slot;
                    if (isImportant) isTargetSlot.Add(slot);
                }
            }
            else if (!isLast && (dst == s0 || dst == s1 || dst == s2))
            {
                int origScratch = dst;
                int emptySlot = PickCacheSlot(forFinalTarget: false);
                if (emptySlot != -1)
                {
                    dst = emptySlot;
                    isTargetSlot.Remove(emptySlot);
                }
                if (origScratch == s0) curS0 = dst;
                else if (origScratch == s1) curS1 = dst;
                else if (origScratch == s2) curS2 = dst;
            }

            emit(new Inst(ins.Op, a, b, dst));
        }
    }

    // 针对 tiny / 极小目标题的 BFS 精确最短路搜索
    private static List<Inst>? SolveTinyExact(Puzzle p)
    {
        if (p.Targets.Max() > 1000 || p.Targets.Length > 6) return null;
        HashSet<long> rem0 = new(p.Targets);
        foreach (long s in p.StartingValues) rem0.Remove(s);
        if (rem0.Count == 0) return [];

        // 用紧凑贪心：每步尝试所有 1~2 步可达目标
        long?[] regs = new long?[p.NumRegs];
        for (int i = 0; i < p.StartingValues.Length; i++) regs[i] = p.StartingValues[i];
        int nextR = p.StartingValues.Length;
        List<Inst> prog = new();

        while (rem0.Count > 0 && nextR < p.NumRegs - 2)
        {
            var ctx = MitmContext.Build(regs, nextR - 1, p.ValueLimit);
            long hit = -1;
            List<Inst>? plan = null;
            foreach (long t in rem0.OrderBy(x => x))
            {
                var pl = BeamSynthesize(t, ctx, nextR, nextR + 1, 100, 6, out _);
                if (pl != null && (plan == null || pl.Count < plan.Count))
                {
                    plan = pl;
                    hit = t;
                }
            }
            if (plan == null) return null;
            foreach (var ins in plan)
            {
                long va = regs[ins.A]!.Value, vb = regs[ins.B]!.Value;
                long res = ins.Op switch { '+' => va + vb, '-' => va - vb, '*' => va * vb, '/' => va / vb, _ => 0 };
                regs[ins.Dst] = res;
                rem0.Remove(res);
                prog.Add(ins);
            }
            nextR++;
        }
        return rem0.Count == 0 ? prog : null;
    }

    private static readonly (int A, int B)[] UltraCompactPairs =
    [
        (6, 6), (6, 5)
    ];

    private static readonly (int A, int B)[] CompactPairs =
    [
        (11, 11), (11, 10), (10, 9), (9, 8),
        (121, 11), (110, 10), (121, 110)
    ];

    private static readonly (int A, int B)[] BalancedPairs =
    [
        (15, 14), (14, 13), (13, 12), (12, 11), (11, 10), (10, 9), (9, 8), (15, 15),
        (225, 15), (210, 14), (182, 13), (156, 12),
        (3375, 15), (2940, 14), (225, 210)
    ];

    private static readonly (int A, int B)[] RichPairs =
    [
        (18, 17), (17, 16), (16, 15), (15, 14), (14, 13), (13, 12), (12, 11),
        (11, 10), (10, 9), (9, 8), (8, 7), (18, 18),
        (324, 18), (306, 17), (272, 16), (240, 15), (210, 14), (182, 13),
        (5832, 18), (5202, 17), (324, 306), (272, 240), (210, 182),
        (104976, 8), (99144, 7)
    ];

    private static readonly SolverConfig[] Configs =
    [
        new("UltraCompact-6",  6, UltraCompactPairs, KeepStartingValues: true, InjectTrunks: true,  BeamWidth: 160),
        new("CompactGrow-11", 11, CompactPairs,      KeepStartingValues: true, InjectTrunks: false, BeamWidth: 160),
        new("TrunkGCD-15",    15, BalancedPairs,     KeepStartingValues: true, InjectTrunks: true,  BeamWidth: 170),
        new("BalancedGrow-15",15, BalancedPairs,     KeepStartingValues: true, InjectTrunks: false, BeamWidth: 170),
        new("RichTable-18",   18, RichPairs,         KeepStartingValues: false, InjectTrunks: false, BeamWidth: 240),
    ];

    public static (List<Inst> Prog, string WinName) SolvePuzzle(Puzzle p)
    {
        List<Inst>? bestProg = null;
        string bestName = "";

        void Consider(List<Inst>? raw, string name)
        {
            if (raw == null) return;
            if (!VerifyProgram(p, raw, out _)) return;
            var pruned = PruneDeadCode(p, raw);
            if (!VerifyProgram(p, pruned, out _)) pruned = raw;
            if (bestProg == null || pruned.Count < bestProg.Count)
            {
                bestProg = pruned;
                bestName = name;
            }
        }

        Consider(SolveTinyExact(p), "TinyExact");

        var trunks = MineHiddenTrunks(p, maxTrunks: 4);
        foreach (var cfg in Configs)
        {
            if (cfg.Name == "TrunkGCD-15" && trunks.Count == 0) continue;
            var cand = RunConfig(p, cfg, trunks);
            Consider(cand, cfg.Name);
        }

        if (bestProg == null)
            throw new Exception($"No valid solution found for {p.Id}");

        return (bestProg, bestName);
    }

    // =========================================================================
    // 6. CSV 读写与多线程主入口
    // =========================================================================
    public static List<Puzzle> LoadPuzzles(string path)
    {
        List<Puzzle> list = new();
        using var sr = new StreamReader(path, Encoding.UTF8);
        string? headerLine = sr.ReadLine();
        if (headerLine == null) return list;
        string[] headers = ParseCsvLine(headerLine);
        int idxId = Array.IndexOf(headers, "id");
        int idxSv = Array.IndexOf(headers, "starting_values");
        int idxTg = Array.IndexOf(headers, "targets");
        int idxVl = Array.IndexOf(headers, "value_limit");
        int idxRg = Array.IndexOf(headers, "registers");
        int idxFm = Array.IndexOf(headers, "family");

        string? line;
        while ((line = sr.ReadLine()) != null)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            string[] cols = ParseCsvLine(line);
            list.Add(new Puzzle
            {
                Id = cols[idxId],
                StartingValues = JsonSerializer.Deserialize<long[]>(cols[idxSv])!,
                Targets = JsonSerializer.Deserialize<long[]>(cols[idxTg])!,
                ValueLimit = long.Parse(cols[idxVl]),
                NumRegs = int.Parse(cols[idxRg]),
                Family = idxFm >= 0 && idxFm < cols.Length ? cols[idxFm] : ""
            });
        }
        return list;
    }

    private static string[] ParseCsvLine(string line)
    {
        List<string> fields = new();
        StringBuilder sb = new();
        bool inQuotes = false;
        for (int i = 0; i < line.Length; i++)
        {
            char c = line[i];
            if (inQuotes)
            {
                if (c == '"')
                {
                    if (i + 1 < line.Length && line[i + 1] == '"') { sb.Append('"'); i++; }
                    else inQuotes = false;
                }
                else sb.Append(c);
            }
            else
            {
                if (c == '"') inQuotes = true;
                else if (c == ',') { fields.Add(sb.ToString()); sb.Clear(); }
                else sb.Append(c);
            }
        }
        fields.Add(sb.ToString());
        return fields.ToArray();
    }

    public static string SerializeProgram(List<Inst> prog)
    {
        StringBuilder sb = new(prog.Count * 16 + 2);
        sb.Append('[');
        for (int i = 0; i < prog.Count; i++)
        {
            if (i > 0) sb.Append(',');
            var ins = prog[i];
            sb.Append("[\"").Append(ins.Op).Append("\",").Append(ins.A).Append(',').Append(ins.B).Append(',').Append(ins.Dst).Append(']');
        }
        sb.Append(']');
        return sb.ToString();
    }

    public static void Main(string[] args)
    {
        string baseDir = @"C:\Users\ASUS\Desktop\kaggle\圣诞2026";
        string puzzlesFile = args.Length >= 1 ? args[0] : Path.Combine(baseDir, "puzzles.csv");
        string outFile = args.Length >= 2 ? args[1] : Path.Combine(baseDir, "submission_v4.csv");

        var sw = Stopwatch.StartNew();
        var puzzles = LoadPuzzles(puzzlesFile);
        Console.WriteLine($"[SolverV4] 加载 {puzzles.Count} 道题 ({Path.GetFileName(puzzlesFile)}), CPU 线程数: {Environment.ProcessorCount}");

        string[] outPrograms = new string[puzzles.Count];
        int[] outSteps = new int[puzzles.Count];
        string[] outWinners = new string[puzzles.Count];

        int doneCount = 0;
        long runningSteps = 0;

        Parallel.For(0, puzzles.Count, new ParallelOptions { MaxDegreeOfParallelism = Environment.ProcessorCount }, i =>
        {
            var (prog, win) = SolvePuzzle(puzzles[i]);
            outPrograms[i] = SerializeProgram(prog);
            outSteps[i] = prog.Count;
            outWinners[i] = win;

            int d = Interlocked.Increment(ref doneCount);
            long tot = Interlocked.Add(ref runningSteps, prog.Count);
            if (d % 100 == 0 || d == puzzles.Count)
            {
                Console.WriteLine($"  进度 {d}/{puzzles.Count} | 累计步数: {tot:N0} | 平均: {(double)tot / d:F2} | 耗时: {sw.Elapsed.TotalSeconds:F1}s");
            }
        });

        using (var writer = new StreamWriter(outFile, false, new UTF8Encoding(false)))
        {
            writer.WriteLine("id,program");
            for (int i = 0; i < puzzles.Count; i++)
            {
                string escaped = outPrograms[i].Replace("\"", "\"\"");
                writer.WriteLine($"{puzzles[i].Id},\"{escaped}\"");
            }
        }

        long totalSteps = outSteps.Sum(x => (long)x);
        Console.WriteLine($"\n[完成] 耗时: {sw.Elapsed.TotalSeconds:F2}s | 输出: {outFile}");
        Console.WriteLine($"[总步数] {totalSteps:N0} (平均 {(double)totalSteps / puzzles.Count:F2} 步/题)");

        var winGroups = outWinners.GroupBy(x => x).OrderByDescending(g => g.Count());
        Console.WriteLine("各策略胜出统计:");
        foreach (var g in winGroups)
            Console.WriteLine($"  {g.Key,-20}: {g.Count(),4} 题");

        if (puzzles.Any(x => !string.IsNullOrEmpty(x.Family)))
        {
            Console.WriteLine("\n各题型 (family) 平均步数:");
            foreach (var fg in puzzles.Select((p, idx) => (p.Family, Steps: outSteps[idx])).GroupBy(x => x.Family).OrderBy(g => g.Key))
            {
                Console.WriteLine($"  {fg.Key,-15}: 题数={fg.Count(),3}, 平均={fg.Average(x => x.Steps):F1}, 最小={fg.Min(x => x.Steps),3}, 最大={fg.Max(x => x.Steps),3}");
            }
        }
    }
}
