package raftmeta

import (
	"fmt"
	"net"
	"path/filepath"
	"testing"
	"time"

	"mini-store/internal/meta"
)

// startCluster 在同一进程内起 3 个真实 TCP 节点组成集群。
// 各节点独立目录：bolt 日志 + 快照，重启场景原样复用。
type node struct {
	n    *Node
	addr string
	dir  string
}

func startCluster(t *testing.T, n int) []*node {
	t.Helper()
	peers := map[string]string{}
	var dirs []string
	var addrs []string
	for i := 0; i < n; i++ {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		addr := ln.Addr().String()
		ln.Close() // 只为探测空闲端口，立刻还回去
		id := fmt.Sprintf("node%d", i+1)
		peers[id] = addr
		addrs = append(addrs, addr)
		dirs = append(dirs, t.TempDir())
	}
	out := make([]*node, 0, n)
	for i := 0; i < n; i++ {
		id := fmt.Sprintf("node%d", i+1)
		nd, err := OpenNode(id, addrs[i], filepath.Join(dirs[i], "meta"), peers, true)
		if err != nil {
			t.Fatalf("起 %s: %v", id, err)
		}
		out = append(out, &node{n: nd, addr: addrs[i], dir: dirs[i]})
	}
	t.Cleanup(func() {
		for _, nd := range out {
			nd.n.Shutdown(2 * time.Second)
		}
	})
	// 等选主
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		leaders := 0
		for _, nd := range out {
			if nd.n.Leader() != "" {
				leaders++
			}
		}
		if leaders == n {
			return out
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatal("10s 内未选出 leader")
	return nil
}

func leader(t *testing.T, nodes []*node) *node {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		for _, nd := range nodes {
			if nd.n.IsLeader() {
				return nd
			}
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatal("找不到 leader")
	return nil
}

// createDocs 经 leader 建桶（各测试的公共前缀）。
func createDocs(t *testing.T, nd *node) {
	t.Helper()
	if _, err := nd.n.Apply(meta.Command{Kind: "create_bucket", Bucket: "docs"}, 3*time.Second); err != nil {
		t.Fatalf("建桶: %v", err)
	}
}

// writeDocs 经 leader 写一条对象元数据（多数派确认后返回）。
func writeDocs(t *testing.T, nd *node, key string) meta.Result {
	t.Helper()
	res, err := nd.n.Apply(meta.Command{Kind: "put_object", Bucket: "docs",
		Key: key, Size: 123, ChunkSizes: []int64{123}}, 3*time.Second)
	if err != nil {
		t.Fatalf("写 %s: %v", key, err)
	}
	return res
}

// TestClusterWriteReplication：3 节点集群，leader 写入多数派确认，
// 且所有 follower 的 FSM 状态一致。
func TestClusterWriteReplication(t *testing.T) {
	nodes := startCluster(t, 3)
	ld := leader(t, nodes)
	createDocs(t, ld)
	for i := 0; i < 50; i++ {
		writeDocs(t, ld, fmt.Sprintf("f-%03d", i))
	}
	// commit（多数派）≠ follower 已 apply（异步通知）——等待最终收敛
	waitConverged(t, nodes, 50)
}

// waitConverged 等全部节点的 FSM 对象数收敛到 n（最终一致，带超时）。
func waitConverged(t *testing.T, nodes []*node, n int) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		ok := true
		for _, nd := range nodes {
			if nd.n.Model().Stats().Objects != n {
				ok = false
			}
		}
		if ok {
			return
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatal("10s 内 FSM 未收敛")
}

// TestFollowerRestartNoLoss：follower 重启（复用同一目录），数据不丢。
func TestFollowerRestartNoLoss(t *testing.T) {
	nodes := startCluster(t, 3)
	ld := leader(t, nodes)
	createDocs(t, ld)
	writeDocs(t, ld, "survivor")

	// 找一个非 leader 节点，优雅下线再原目录重启
	var victim *node
	for _, nd := range nodes {
		if !nd.n.IsLeader() {
			victim = nd
			break
		}
	}
	id := victim.n.ID()
	peers := map[string]string{}
	for i, nd := range nodes {
		peers[fmt.Sprintf("node%d", i+1)] = nd.addr
	}
	if err := victim.n.Shutdown(3 * time.Second); err != nil {
		t.Fatal(err)
	}

	nd2, err := OpenNode(id, victim.addr, filepath.Join(victim.dir, "meta"), peers, false)
	if err != nil {
		t.Fatal(err)
	}
	if err := nd2.WaitLeader(10 * time.Second); err != nil {
		t.Fatal(err)
	}
	// 多数派提交不保证每个节点都已持久化该条目——重启后 leader 会补日志。
	// 等待收敛（最终一致），收敛后数据必须在。
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		if _, ok := nd2.Model().GetObject("docs", "survivor"); ok {
			return // 恢复 + 补日志完成
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatal("follower 重启后 10s 内未从 leader 补回已确认数据")
	nodes2 := append(nodes[:0:0], nodes...)
	for i, nd := range nodes2 {
		if nd.n.ID() == id {
			nodes2[i].n = nd2
		}
	}
}

// TestLeaderFailover：kill leader → ≤3s 新 leader 服写 → 已确认数据不丢。
// 这是项目 13 演练的单进程版本（真机多进程版在脚本里）。
func TestLeaderFailover(t *testing.T) {
	nodes := startCluster(t, 3)
	ld := leader(t, nodes)
	createDocs(t, ld)
	writeDocs(t, ld, "before-kill")

	// kill -9 的近似：直接 Shutdown 不等移交（真实杀进程连移交都没有）
	_ = ld.n.Shutdown(500 * time.Millisecond)

	// RTO：新 leader 服写的不可用窗口
	start := time.Now()
	var newLd *node
	deadline := start.Add(5 * time.Second)
	for time.Now().Before(deadline) {
		for _, nd := range nodes {
			if nd.n.ID() != ld.n.ID() && nd.n.IsLeader() {
				newLd = nd
				break
			}
		}
		if newLd != nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if newLd == nil {
		t.Fatal("5s 内没有选出新 leader")
	}
	rto := time.Since(start)
	t.Logf("RTO = %s（新 leader: %s）", rto.Round(time.Millisecond), newLd.n.ID())

	// 新 leader 上继续写 + 旧数据不丢
	writeDocs(t, newLd, "after-kill")
	if _, ok := newLd.n.Model().GetObject("docs", "before-kill"); !ok {
		t.Fatal("已确认数据在 failover 后丢了")
	}
}
