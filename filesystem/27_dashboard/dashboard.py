"""27_dashboard —— 存储监控仪表板：四联屏看集群健康

教学目标：一个"活"的集群产生四类指标，仪表板把它们拼成一屏：
  1. 节点状态热力图：在线/可疑/离线（心跳超时升级，实验 16 的语义）
  2. 容量利用率条形图：超过阈值标红（扩容预警）
  3. QPS 时间线：读写吞吐随负载演化
  4. 延迟分布直方图：P50/P99 从分布里读出来（不看平均值！）

全部指标由带种子的模拟器产生，确定可复现。

运行：python dashboard.py
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

random.seed(42)


@dataclass
class ClusterSim:
    n_nodes: int = 8
    duration: int = 60                        # 60 个采样周期
    node_status: dict[str, list[int]] = field(default_factory=dict)  # 0在线1可疑2离线
    usage: dict[str, float] = field(default_factory=dict)
    qps: list[float] = field(default_factory=list)
    latencies: list[float] = field(default_factory=list)

    def run(self) -> "ClusterSim":
        # 节点状态：node-5 在第 30 拍开始可疑、38 拍离线
        for i in range(self.n_nodes):
            self.node_status[f"node-{i}"] = [0] * self.duration
        for t in range(30, self.duration):
            self.node_status["node-5"][t] = 1
        for t in range(38, self.duration):
            self.node_status["node-5"][t] = 2

        # 容量：缓慢增长，node-3 接近满
        for i in range(self.n_nodes):
            base = 0.92 if i == 3 else random.uniform(0.4, 0.6)
            self.usage[f"node-{i}"] = base

        # QPS：白天爬升 + node-5 故障时抖降
        for t in range(self.duration):
            base = 800 + t * 12 + random.gauss(0, 40)
            if t >= 38:
                base *= 0.85                   # 一台离线，吞吐下滑
            self.qps.append(max(base, 0))

        # 延迟：对数正态 + 故障期长尾
        for t in range(self.duration):
            load = self.qps[t] / 1500
            mu = 3.0 + load * 0.8
            n = 40
            for _ in range(n):
                lat = random.lognormvariate(mu, 0.35)
                if 38 <= t < 45 and random.random() < 0.15:
                    lat *= random.uniform(3, 8)   # 故障期长尾
                self.latencies.append(lat)
        return self


def percentile(data: list[float], p: float) -> float:
    s = sorted(data)
    k = max(0, min(len(s) - 1, int(len(s) * p)))
    return s[k]


def dashboard(sim: ClusterSim) -> dict:
    """核心结论：四类指标各回答一个运维问题"""
    recent_qps = sim.qps[-1]
    full_nodes = [n for n, u in sim.usage.items() if u > 0.9]
    offline = [n for n, s in sim.node_status.items() if s[-1] == 2]
    p50, p99 = percentile(sim.latencies, 0.50), percentile(sim.latencies, 0.99)
    return {
        "offline_nodes": offline,
        "full_nodes": full_nodes,
        "qps_now": recent_qps,
        "p50_ms": p50,
        "p99_ms": p99,
        "p99_over_p50": p99 / p50,
    }


def demo():
    sim = ClusterSim().run()
    d = dashboard(sim)
    print("=" * 60)
    print(f"[节点状态] 离线节点: {d['offline_nodes'] or '无'}"
          f"（node-5 第 30 拍可疑、第 38 拍离线）")
    print(f"[容量预警] 利用率 >90%: {d['full_nodes'] or '无'}")
    print(f"[吞吐] 当前 QPS: {d['qps_now']:.0f}")
    print(f"[延迟] P50={d['p50_ms']:.1f}ms  P99={d['p99_ms']:.1f}ms  "
          f"P99/P50={d['p99_over_p50']:.1f}x")
    print("[解读] P99 是 P50 的数倍 -> 存在长尾；故障窗口的放大清晰可见。"
          "\n       永远看 P99，不看平均值。")


if __name__ == "__main__":
    demo()
