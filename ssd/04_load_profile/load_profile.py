"""
介质级负载画像 — Media Load Profile

给裸介质（实验 01 的时延模型 + 多通道并行）做一次"体检"：
四类负载（顺序读/随机读/顺序写/随机写）× QD 两档（1/32），
输出有效带宽矩阵与并行收益，量化 NAND 的读写不对称。

核心概念:
- 负载画像: 用固定负载集合给存储测出"能力四象限"，是基准测试的雏形
- 随机写灾难: 没有映射层时，改 1 页要擦整块——随机写的延迟 = 擦除 + 编程
- QD（Queue Depth）: 队列深度，主机同时挂起的 I/O 数；只有多通道并行
  才能把深队列变成带宽（单芯片串行执行，QD 再深也白搭）
- 诚实边界: 时延为 1:10:100 比例模型（真实 NAND 约 50µs/300µs/3ms），
  通道数 8 为模型参数；本实验数字用于理解量级与机制，非真盘结论

用法: python3 load_profile.py   # 跑一遍负载矩阵，打印画像报告
"""

import random

PAGE_SIZE = 4096          # 页 4KB
CHANNELS = 8              # 模拟 8 通道
PAGES_PER_BLOCK = 64
T_READ, T_PROG, T_ERASE = 1, 10, 100   # 比例时延模型（同实验 01）
OPS_PER_LOAD = 1024       # 每种负载的操作数（数值稳定性）


class ParallelMedia:
    """多通道裸介质：通道内串行执行，通道间并行；QD 决定并发上限。"""

    def __init__(self, channels: int = CHANNELS):
        self.channels = channels
        self._programmed: set[tuple[int, int]] = set()   # 已编程页账本
        self.ops_count = {"read": 0, "program": 0, "erase": 0}

    def _cost(self, kind: str) -> int:
        return {"read": T_READ, "program": T_PROG, "erase": T_ERASE}[kind]

    def run_ops(self, ops, qd: int) -> int:
        """执行一串 (kind, block, page, nbytes) 操作，返回总耗时（模型单位）。

        QD1：严格串行（一次一个 I/O）；QD>1：贪心分发给当前最闲的
        通道（真实硬件队列的调度行为），总耗时 = 最忙通道的负载。
        """
        for kind, block, page, _ in ops:
            if kind == "program":
                self._programmed.add((block, page))
            elif kind == "erase":
                self._programmed = {k for k in self._programmed if k[0] != block}
            self.ops_count[kind] += 1

        lanes = min(max(qd, 1), self.channels)
        if lanes == 1:
            return sum(self._cost(k) for k, *_ in ops)
        lane_times = [0] * lanes
        for kind, *_rest in ops:
            lane = lane_times.index(min(lane_times))   # 贪心：挑最闲通道
            lane_times[lane] += self._cost(kind)
        return max(lane_times)


def make_workload(kind: str, media: ParallelMedia, n: int = OPS_PER_LOAD,
                  seed: int = 42) -> list:
    """生成四类负载的操作序列（介质级：读写按页、随机写含整块擦除）。"""
    rng = random.Random(seed)
    ops = []
    if kind == "seq_read":
        ops = [("read", 1, i % PAGES_PER_BLOCK, PAGE_SIZE) for i in range(n)]
    elif kind == "rand_read":
        ops = [("read", 1, rng.randrange(PAGES_PER_BLOCK), PAGE_SIZE)
               for _ in range(n)]
    elif kind == "seq_write":
        ops = [("program", 1 + i // PAGES_PER_BLOCK, i % PAGES_PER_BLOCK,
                PAGE_SIZE) for i in range(n)]
    elif kind == "rand_write":
        # 热区 = 块 0：改已编程页必须先整块擦除（无映射层的裸介质现实）
        for _ in range(n):
            ops.append(("erase", 0, 0, PAGE_SIZE))
            ops.append(("program", 0, rng.randrange(PAGES_PER_BLOCK), PAGE_SIZE))
    else:
        raise ValueError(f"未知负载类型 {kind}")
    return ops


LOAD_KINDS = ("seq_read", "rand_read", "seq_write", "rand_write")
LOAD_LABELS = {"seq_read": "顺序读", "rand_read": "随机读",
               "seq_write": "顺序写", "rand_write": "随机写"}


def profile(media: ParallelMedia, qd: int, n: int = OPS_PER_LOAD,
            seed: int = 42) -> dict:
    """对四类负载各测一遍，返回 {负载类型: 有效带宽 KB/单位时间}。"""
    result = {}
    for kind in LOAD_KINDS:
        ops = make_workload(kind, media, n, seed)
        t = media.run_ops(ops, qd)
        nbytes = sum(op[3] for op in ops if op[0] != "erase")   # 擦除不搬数据
        result[kind] = nbytes / t / 1024   # KB per 时间单位
    return result


def run_demo(verbose: bool = True) -> dict:
    """演示剧本：带宽矩阵 -> 读写不对称 -> 并行收益 -> 画像结论。"""
    media = ParallelMedia()
    m1 = profile(media, qd=1)
    m32 = profile(media, qd=32)

    if verbose:
        # [1/4] 带宽矩阵
        print(f"=====> [1/4] 负载带宽矩阵（KB / 模型时间单位，{OPS_PER_LOAD} ops/负载）")
        print(f"  {'负载':<6}{'QD1':>10}{'QD32':>10}{'并行收益':>10}")
        for kind in LOAD_KINDS:
            gain = m32[kind] / m1[kind]
            print(f"  {LOAD_LABELS[kind]:<6}{m1[kind]:>10.3f}{m32[kind]:>10.3f}"
                  f"{gain:>9.1f}x")

        # [2/4] 读写不对称：随机写 vs 顺序读
        ratio = m1["rand_write"] / m1["seq_read"]
        print("=====> [2/4] 读写不对称：随机写 QD1 vs 顺序读 QD1")
        print(f"  随机写带宽 = 顺序读的 {ratio:.1%}（< 5% ✅）")
        print(f"  根因：改 1 页 = 整块擦除({T_ERASE}) + 重编程({T_PROG})，"
              f"代价是读的 {T_ERASE + T_PROG} 倍")

        # [3/4] 并行收益：QD32 vs QD1（贪心调度下逼近 8 通道理想值）
        print("=====> [3/4] 并行收益：QD32 vs QD1（贪心调度，逼近通道数上限）")
        for kind in LOAD_KINDS:
            gain = m32[kind] / m1[kind]
            print(f"  {LOAD_LABELS[kind]} QD32/QD1 = {gain:.1f}x（通道数 {CHANNELS}）")

        # [4/4] 画像结论
        rr_gap = abs(m1["rand_read"] - m1["seq_read"]) / m1["seq_read"]
        print("=====> [4/4] 画像结论")
        print(f"  随机读 ≈ 顺序读（差距 {rr_gap:.1%}）：NAND 没有机械寻道，随机读不罚时")
        print(f"  顺序写 ≈ 顺序读 ÷ 10（编程时延 10 倍的直接后果）")
        print(f"  💡 随机写是唯一短板——把'随机写'翻译成'顺序写'正是下一实验")
        print(f"     FTL 映射层的出发点。")
    return {"qd1": m1, "qd32": m32}


if __name__ == "__main__":
    run_demo()
