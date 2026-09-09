package chunk

import (
	"bytes"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"

	"mini-store/internal/bitcask"
)

// nodeState 是一个可 kill / 可重启的完整节点。
type nodeState struct {
	self  Peer
	peers []Peer
	rf    int
	strat Strategy
	dir   string
	ln    net.Listener // 固定端口：重启后地址不变
	srv   *http.Server
	db    *bitcask.DB
	c     *Cluster
}

// start（重）建本地存储与集群数据面并开始服务。
// 重启场景下目录已被清空/保留，都从这里重建 Cluster（旧 Cluster 握着已关闭的 db）。
func (n *nodeState) start(t *testing.T) {
	t.Helper()
	db, err := bitcask.Open(filepath.Join(n.dir, "data"), bitcask.Options{})
	if err != nil {
		t.Fatal(err)
	}
	c, err := New(n.self, n.peers, n.rf, n.strat, db)
	if err != nil {
		t.Fatal(err)
	}
	n.db, n.c = db, c
	if n.ln == nil { // 重启：原 listener 已随 srv.Close 关闭，按固定地址重开
		ln, err := net.Listen("tcp", n.self.Addr)
		if err != nil {
			t.Fatal(err)
		}
		n.ln = ln
	}
	mux := http.NewServeMux()
	c.Attach(mux)
	n.srv = &http.Server{Handler: mux}
	go n.srv.Serve(n.ln)
	t.Cleanup(n.shutdown)
}

func (n *nodeState) shutdown() {
	if n.srv != nil {
		n.srv.Close()
		n.srv = nil
		n.ln = nil // listener 已被一并关闭
	}
	if n.db != nil {
		n.db.Close()
		n.db = nil
	}
}

// startCluster 起 3 节点集群；返回节点列表与"全集群协调视图重建"回调。
// 环的 peers 地址固定，节点重启不换端口，因此环无需变更。
func startCluster(t *testing.T, strategy Strategy) []*nodeState {
	t.Helper()
	const n = 3
	states := make([]*nodeState, 0, n)
	for i := 0; i < n; i++ {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		states = append(states, &nodeState{
			self: Peer{ID: fmt.Sprintf("node%d", i+1), Addr: ln.Addr().String()},
			dir:  t.TempDir(),
			ln:   ln,
		})
	}
	peers := make([]Peer, n)
	for i, s := range states {
		peers[i] = s.self
	}
	rf := 2
	if strategy == StrategyEC {
		rf = 3
	}
	for _, s := range states {
		s.peers, s.rf, s.strat = peers, rf, strategy
		s.start(t)
	}
	return states
}

// readVia 通过 node0 协调读全部 key，返回失败清单。
func readVia(t *testing.T, c *Cluster, n int) []string {
	t.Helper()
	var failed []string
	for i := 0; i < n; i++ {
		key := fmt.Sprintf("obj-%05d", i)
		got, err := c.Get(key)
		if err != nil {
			failed = append(failed, key)
			continue
		}
		if want := valueOf(i); !bytes.Equal(got, want) {
			failed = append(failed, key)
		}
	}
	return failed
}

func valueOf(i int) []byte {
	return []byte(fmt.Sprintf("payload-%05d-%s", i, string(make([]byte, 200))))
}

// TestReplicaCluster：分布均匀 → kill 节点读不失败 → 空数据重启被读修复治愈。
// 这是项目 10 验收标准的直接展开。
func TestReplicaCluster(t *testing.T) {
	const N = 600
	nodes := startCluster(t, StrategyReplica)
	c0 := nodes[0].c

	for i := 0; i < N; i++ {
		if err := c0.Put(fmt.Sprintf("obj-%05d", i), valueOf(i)); err != nil {
			t.Fatalf("写 %d: %v", i, err)
		}
	}
	// 分布均匀性：rf=2 × 600 对象 = 1200 个副本，理想每节点 400，偏差应在 ±20% 内
	for _, nd := range nodes {
		got := nd.c.LocalCount()
		t.Logf("%s 本地条目 %d（理想 400）", nd.self.ID, got)
		if got < 320 || got > 480 {
			t.Fatalf("%s 分布不均: %d", nd.self.ID, got)
		}
	}

	// kill node2：所有读必须仍成功（每对象还有 1 个幸存副本）
	victim := nodes[1]
	victim.shutdown()
	time.Sleep(50 * time.Millisecond)
	if failed := readVia(t, c0, N); len(failed) > 0 {
		t.Fatalf("kill 节点后 %d 个对象读失败: %v", len(failed), failed[:min(3, len(failed))])
	}
	t.Log("kill node2 后 600 对象全部可读 ✓")

	// node2 空盘重启（数据全丢）→ 逐个读触发读修复 → 副本数恢复
	os.RemoveAll(filepath.Join(victim.dir, "data"))
	victim.start(t)
	time.Sleep(50 * time.Millisecond)
	if failed := readVia(t, c0, N); len(failed) > 0 {
		t.Fatalf("重启后读失败: %v", failed)
	}
	// 读修复的成效：node2 的条目数应恢复到 ≈400
	healed := victim.c.LocalCount()
	t.Logf("node2 空盘重启后被读修复补回 %d 条", healed)
	if healed < N/2 {
		t.Fatalf("读修复效果差: node2 只有 %d 条", healed)
	}
}

// TestECCluster：EC(2,1) 模式——kill 节点靠重建读，空盘重启靠修复。
func TestECCluster(t *testing.T) {
	const N = 300
	nodes := startCluster(t, StrategyEC)
	c0 := nodes[0].c

	for i := 0; i < N; i++ {
		if err := c0.Put(fmt.Sprintf("obj-%05d", i), valueOf(i)); err != nil {
			t.Fatal(err)
		}
	}
	k, m := c0.ECInfo()
	if k != 2 || m != 1 {
		t.Fatalf("EC 参数应为 (2,1)，得到 (%d,%d)", k, m)
	}

	victim := nodes[2]
	victim.shutdown()
	time.Sleep(50 * time.Millisecond)
	if failed := readVia(t, c0, N); len(failed) > 0 {
		t.Fatalf("kill 后 EC 读失败 %d 个", len(failed))
	}
	t.Log("kill node3 后 EC(2,1) 靠剩余分片重建，全部可读 ✓")

	os.RemoveAll(filepath.Join(victim.dir, "data"))
	victim.start(t)
	time.Sleep(50 * time.Millisecond)
	if failed := readVia(t, c0, N); len(failed) > 0 {
		t.Fatalf("EC 读修复后仍失败: %v", failed)
	}
	t.Logf("node3 空盘重启后被修复补回 %d 个分片", victim.c.LocalCount())
}

func min(a, b int) int {
	if a < b {
		return a
	}
	return b
}
