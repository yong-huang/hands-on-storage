"""
BIO 层与 I/O 调度模拟 —— 三种调度算法对比

核心概念: BIO 层、请求队列、I/O 调度算法（noop/deadline/cfq）
应用场景: Linux 内核块 I/O 层的请求调度
可视化: io_scheduler_latency.png（延迟对比）+ io_scheduler_timeline.png（处理时序）

用法: python3 io_scheduler.py   # 生成 100 个请求的混合负载，跑三种调度器，打印延迟/吞吐报告
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict
from enum import Enum
from collections import deque
import random


# ──────────────────────────────────────────────
# 1. I/O 请求模型
# ──────────────────────────────────────────────

class Direction(Enum):
    READ = "读"
    WRITE = "写"


@dataclass
class IORequest:
    """一个 I/O 请求"""
    id: int
    sector: int           # 起始扇区号
    size: int             # 请求大小（扇区数）
    direction: Direction  # 读/写
    arrival_time: float   # 到达时间（ms）
    process_id: int = 0   # 进程 ID（CFQ 用）
    start_time: float = 0.0   # 开始处理时间
    end_time: float = 0.0     # 完成时间

    @property
    def latency(self) -> float:
        """延迟 = 完成时间 - 到达时间"""
        return self.end_time - self.arrival_time

    @property
    def wait_time(self) -> float:
        """等待时间 = 开始处理时间 - 到达时间"""
        return self.start_time - self.arrival_time


# ──────────────────────────────────────────────
# 2. I/O 调度器
# ──────────────────────────────────────────────

class IoScheduler:
    """I/O 调度器基类"""

    def __init__(self, name: str, seek_time: float = 5.0, transfer_time: float = 0.1):
        self.name = name
        self.seek_time = seek_time      # 磁头寻道时间（ms/扇区）
        self.transfer_time = transfer_time  # 数据传输时间（ms/扇区）
        self.current_sector: int = 0    # 当前磁头位置
        self.queue: List[IORequest] = []
        self.completed: List[IORequest] = []

    def add_request(self, req: IORequest):
        self.queue.append(req)

    def _process_time(self, req: IORequest) -> float:
        """计算处理时间：寻道 + 传输"""
        seek = abs(req.sector - self.current_sector) * self.seek_time
        transfer = req.size * self.transfer_time
        return seek + transfer

    def _execute(self, req: IORequest, current_time: float) -> float:
        """执行请求，返回完成时间"""
        req.start_time = current_time
        process_time = self._process_time(req)
        req.end_time = current_time + process_time
        self.current_sector = req.sector + req.size
        self.completed.append(req)
        return req.end_time

    def run(self, requests: List[IORequest]) -> List[IORequest]:
        """运行调度算法，返回完成的请求列表"""
        raise NotImplementedError


class NoopScheduler(IoScheduler):
    """Noop 调度器：简单 FIFO 队列

    特点：
    - 不做任何排序或合并
    - 按请求到达顺序处理
    - 适合 SSD（无寻道开销）
    """

    def __init__(self, **kwargs):
        super().__init__("Noop", **kwargs)

    def run(self, requests: List[IORequest]) -> List[IORequest]:
        self.queue = sorted(requests, key=lambda r: r.arrival_time)
        current_time = 0.0
        for req in self.queue:
            current_time = max(current_time, req.arrival_time)
            current_time = self._execute(req, current_time)
        return self.completed


class DeadlineScheduler(IoScheduler):
    """Deadline 调度器：带截止时间的调度

    特点：
    - 维护读/写两个队列
    - 每个请求有截止时间（读 500ms，写 5000ms）
    - 优先处理到期请求，否则按扇区顺序（电梯算法）
    """

    def __init__(self, read_deadline: float = 500, write_deadline: float = 5000, **kwargs):
        super().__init__("Deadline", **kwargs)
        self.read_deadline = read_deadline
        self.write_deadline = write_deadline
        self.read_queue: List[IORequest] = []
        self.write_queue: List[IORequest] = []

    def run(self, requests: List[IORequest]) -> List[IORequest]:
        # 按到达时间排序
        sorted_reqs = sorted(requests, key=lambda r: r.arrival_time)
        current_time = 0.0

        # 模拟时间推进
        pending = list(sorted_reqs)
        arrived = []

        while pending or arrived:
            # 收集已到达的请求
            while pending and pending[0].arrival_time <= current_time:
                req = pending.pop(0)
                if req.direction == Direction.READ:
                    self.read_queue.append(req)
                else:
                    self.write_queue.append(req)
                arrived.append(req)

            if not arrived:
                if pending:
                    current_time = pending[0].arrival_time
                    continue
                else:
                    break

            # 检查是否有到期请求
            expired = None
            for req in self.read_queue:
                if current_time - req.arrival_time >= self.read_deadline:
                    expired = req
                    break
            if not expired:
                for req in self.write_queue:
                    if current_time - req.arrival_time >= self.write_deadline:
                        expired = req
                        break

            if expired:
                # 处理到期请求
                if expired in self.read_queue:
                    self.read_queue.remove(expired)
                else:
                    self.write_queue.remove(expired)
                current_time = self._execute(expired, current_time)
                arrived.remove(expired)
            else:
                # 按扇区顺序处理（电梯算法）
                all_queued = self.read_queue + self.write_queue
                # 选择距离当前磁头最近的请求
                best = min(all_queued, key=lambda r: abs(r.sector - self.current_sector))
                if best in self.read_queue:
                    self.read_queue.remove(best)
                else:
                    self.write_queue.remove(best)
                current_time = self._execute(best, current_time)
                arrived.remove(best)

        return self.completed


class CfqScheduler(IoScheduler):
    """CFQ（完全公平排队）调度器

    特点：
    - 每个进程一个队列
    - 轮转调度，每个进程分配时间片
    - 队列内按扇区排序（电梯算法）
    """

    def __init__(self, time_slice: float = 100, **kwargs):
        super().__init__("CFQ", **kwargs)
        self.time_slice = time_slice
        self.process_queues: Dict[int, deque] = {}

    def run(self, requests: List[IORequest]) -> List[IORequest]:
        sorted_reqs = sorted(requests, key=lambda r: r.arrival_time)

        # 按进程分组
        for req in sorted_reqs:
            if req.process_id not in self.process_queues:
                self.process_queues[req.process_id] = deque()
            self.process_queues[req.process_id].append(req)

        current_time = 0.0
        process_ids = list(self.process_queues.keys())
        idx = 0

        while any(len(q) > 0 for q in self.process_queues.values()):
            pid = process_ids[idx % len(process_ids)]
            queue = self.process_queues[pid]

            if not queue:
                idx += 1
                continue

            # 获取下一个请求
            req = queue.popleft()
            current_time = max(current_time, req.arrival_time)

            # 在时间片内处理同进程的请求
            slice_end = current_time + self.time_slice
            while current_time < slice_end and queue:
                next_req = queue[0]
                if next_req.arrival_time > current_time:
                    break
                queue.popleft()
                current_time = self._execute(next_req, current_time)

            if queue:
                # 时间片用完，切换进程
                idx += 1
            else:
                # 进程队列空，继续下一个
                idx += 1

        return self.completed


# ──────────────────────────────────────────────
# 3. 工作负载生成
# ──────────────────────────────────────────────

def generate_workload(n_requests: int = 100, seed: int = 42) -> List[IORequest]:
    """生成混合读写工作负载"""
    rng = random.Random(seed)
    requests = []
    for i in range(n_requests):
        sector = rng.randint(0, 10000)
        size = rng.randint(1, 64)
        direction = Direction.READ if rng.random() < 0.7 else Direction.WRITE
        arrival = i * rng.uniform(0.5, 2.0)
        process_id = rng.randint(1, 5)
        requests.append(IORequest(
            id=i, sector=sector, size=size,
            direction=direction, arrival_time=arrival,
            process_id=process_id
        ))
    return requests


# ──────────────────────────────────────────────
# 4. 演示入口
# ──────────────────────────────────────────────

def run_demo(verbose: bool = True) -> Dict[str, List[IORequest]]:
    """生成 100 个请求的混合负载，依次跑三种调度器，返回 {调度器名: 完成请求列表}。

    viz.py 以 run_demo(verbose=False) 复用同一份结果出图；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    say("=" * 55)
    say("BIO 层与 I/O 调度模拟")
    say("=" * 55)

    # 生成工作负载
    requests = generate_workload(n_requests=100, seed=42)
    say(f"\n生成 {len(requests)} 个 I/O 请求")
    say(f"  读请求: {sum(1 for r in requests if r.direction == Direction.READ)}")
    say(f"  写请求: {sum(1 for r in requests if r.direction == Direction.WRITE)}")
    say(f"  扇区范围: 0-10000")

    # 运行三种调度算法
    schedulers = [
        NoopScheduler(),
        DeadlineScheduler(),
        CfqScheduler()
    ]

    results = {}
    for scheduler in schedulers:
        say(f"\n运行 {scheduler.name} 调度器...")
        completed = scheduler.run(requests)
        results[scheduler.name] = completed

        avg_latency = sum(r.latency for r in completed) / len(completed)
        total_time = max(r.end_time for r in completed)
        throughput = len(completed) / total_time * 1000

        say(f"  完成请求: {len(completed)}")
        say(f"  平均延迟: {avg_latency:.2f} ms")
        say(f"  总时间: {total_time:.2f} ms")
        say(f"  吞吐量: {throughput:.1f} req/s")

    return results


if __name__ == "__main__":
    run_demo()
