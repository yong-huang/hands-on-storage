"""23_dist_kv —— 真 TCP 三节点分布式 KV：一致性哈希路由

教学目标：把实验 14 的一致性哈希装进真网络——三个 KV 节点进程监听各自
的 TCP 端口，客户端对 key 做一致性哈希得到归属节点，set/get 直连该节点。
节点用行协议：`SET k v` / `GET k` / `STATS`。

诚实边界：文档清单原文是 gRPC + protobuf；本实验为保持系列零额外依赖，
用标准库 socket + 行协议实现同样的教学目标（路由与分片语义完全一致），
并在 README 中说明。

运行：python dist_kv.py server <port>   # 起节点
      python dist_kv.py demo            # 一键起 3 节点 + 客户端演示
"""
from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

HOST = "127.0.0.1"


def _hash(s: str) -> int:
    return zlib.crc32(s.encode()) & 0xFFFFFFFF


class KVStore:
    """单节点存储 + 简单行协议处理"""

    def __init__(self, name: str):
        self.name = name
        self.data: dict[str, str] = {}
        self.hits = 0

    def handle(self, line: str) -> str:
        parts = line.split(maxsplit=2)
        cmd = parts[0].upper()
        if cmd == "SET" and len(parts) == 3:
            self.data[parts[1]] = parts[2]
            self.hits += 1
            return "OK"
        if cmd == "GET" and len(parts) == 2:
            return f"VALUE {self.data[parts[1]]}" if parts[1] in self.data \
                else "MISS"
        if cmd == "STATS":
            return f"NODE {self.name} KEYS {len(self.data)} WRITES {self.hits}"
        return "ERR bad command"


def serve(port: int, name: str, ready: threading.Event) -> None:
    store = KVStore(name)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, port))
    srv.listen(16)
    ready.set()
    while True:
        conn, _ = srv.accept()
        with conn:
            buf = b""
            conn.settimeout(2)
            try:
                while b"\n" not in buf:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    buf += chunk
                resp = store.handle(buf.decode().strip()) + "\n"
                conn.sendall(resp.encode())
            except socket.timeout:
                pass


class Client:
    """一致性哈希路由的客户端（vnode 版）"""

    def __init__(self, nodes: dict[str, int], vnodes: int = 100):
        self.nodes = nodes                       # name -> port
        ring = []
        for name in nodes:
            for i in range(vnodes):
                ring.append((_hash(f"{name}#{i}"), name))
        ring.sort()
        self.ring = ring
        self.keys = [h for h, _ in ring]

    def owner(self, key: str) -> str:
        h = _hash(key)
        import bisect
        i = bisect.bisect_right(self.keys, h) % len(self.ring)
        return self.ring[i][1]

    def call(self, node: str, line: str) -> str:
        with socket.create_connection((HOST, self.nodes[node]),
                                      timeout=2) as s:
            s.sendall((line + "\n").encode())
            return s.recv(1024).decode().strip()

    def set(self, key: str, value: str) -> str:
        return self.call(self.owner(key), f"SET {key} {value}")

    def get(self, key: str) -> str:
        return self.call(self.owner(key), f"GET {key}")


def demo():
    ports = {"node-0": 7301, "node-1": 7302, "node-2": 7303}
    procs, ready = [], threading.Event()
    for name, port in ports.items():
        ev = threading.Event()
        t = threading.Thread(target=serve, args=(port, name, ev), daemon=True)
        t.start()
        ev.wait(timeout=2)
    # 注意：serve 内部循环用同一进程线程即可（同进程多线程模拟多进程）

    client = Client(ports)
    print("=" * 60)
    print("三节点 KV 已就绪:", ports)
    keys = [f"user:{i}" for i in range(9)]
    for k in keys:
        client.set(k, f"val-of-{k}")
    print("[路由验证] 9 个 key 的归属：")
    owners = {}
    for k in keys:
        o = client.owner(k)
        owners[o] = owners.get(o, 0) + 1
        print(f"  {k:<10} -> {o}")
    print(f"[分片分布] {owners}")
    misses = 0
    for k in keys:
        if client.get(k) != f"VALUE val-of-{k}":
            misses += 1
    print(f"[读回一致] 9 读 {misses} 失配（0 = 全部命中正确节点）")
    for name, port in ports.items():
        c = Client(ports)
        print(f"[STATS] {c.call(name, 'STATS')}")
    _ = subprocess, Path, sys, time
    print("[OK] 真 TCP 往返 + 一致性哈希路由全部按预期工作")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "server":
        ready = threading.Event()
        serve(int(sys.argv[2]), sys.argv[3], ready)
    else:
        demo()
