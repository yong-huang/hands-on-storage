package chunk

import (
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"mini-store/internal/raftmeta"
)

// TestMetaTakeover —— 项目 15 集成验收：
// 真实 Raft 元数据接管放置决策 → 1000 对象写读删全对 →
// 元数据不可用时：读仍可用（数据面独立）、写被拒（新放置无权威）。
// （kill 元数据 leader 的 RTO 演练在真机脚本与实验 13，见 labs/13。）
func TestMetaTakeover(t *testing.T) {
	if testing.Short() {
		t.Skip("integration")
	}

	// ① 起单成员 Raft 元数据（3 节点 failover 在 raftmeta 包与实验 13 演练）
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := ln.Addr().String()
	ln.Close()
	metaNode, err := raftmeta.OpenNode("meta1", addr, t.TempDir(),
		map[string]string{"meta1": addr}, true)
	if err != nil {
		t.Fatal(err)
	}
	defer metaNode.Shutdown(2 * time.Second)
	if err := metaNode.WaitLeader(10 * time.Second); err != nil {
		t.Fatal(err)
	}
	metaMux := http.NewServeMux()
	metaNode.AttachHTTP(metaMux)
	metaSrv := httptest.NewServer(metaMux)
	defer metaSrv.Close()
	metaAddr := strings.TrimPrefix(metaSrv.URL, "http://")

	// ② 起 3 个 ChunkServer 并注册进元数据（-meta 接管模式）
	nodes := startCluster(t, StrategyReplica)
	for _, nd := range nodes {
		if err := nd.c.SetMetaHTTP(metaAddr); err != nil {
			t.Fatalf("注册元数据: %v", err)
		}
	}
	if metaNode.Model().NodeCount() != 3 {
		t.Fatalf("注册节点数 %d ≠ 3", metaNode.Model().NodeCount())
	}

	// ③ 经元数据放置写 1000 对象，任意节点读全对
	c0 := nodes[0].c
	for i := 0; i < 1000; i++ {
		key := fmt.Sprintf("obj-%05d", i)
		if err := c0.Put(key, valueOf(i)); err != nil {
			t.Fatalf("写 %d: %v", i, err)
		}
	}
	if failed := readVia(t, c0, 1000); len(failed) > 0 {
		t.Fatalf("元数据模式下 %d 个对象读失败", len(failed))
	}
	// 放置决策确实来自元数据：映射记录在 Raft 状态机里，且副本防同点
	o, ok := metaNode.Model().GetObject("objects", "obj-00499")
	if !ok || len(o.Chunks) != 2 {
		t.Fatalf("元数据缺少放置映射: ok=%v %+v", ok, o)
	}
	if o.Chunks[0].ChunkID == o.Chunks[1].ChunkID {
		t.Fatal("副本落在同一节点（防同点失效）")
	}
	t.Logf("obj-00499 放置于 %s / %s（由元数据下发）", o.Chunks[0].ChunkID, o.Chunks[1].ChunkID)

	// 删除
	if err := c0.Delete("obj-00001"); err != nil {
		t.Fatal(err)
	}
	if _, err := c0.Get("obj-00001"); err == nil {
		t.Fatal("删除后不应可读")
	}

	// ④ 元数据不可用：读不受影响（数据面独立），写被拒（放置无权威）
	metaSrv.Close()
	_ = metaNode.Shutdown(500 * time.Millisecond)
	// obj-00001 已删除，其余 999 个必须全部可读
	failed := readVia(t, c0, 1000)
	if len(failed) > 1 || (len(failed) == 1 && failed[0] != "obj-00001") {
		t.Fatalf("元数据挂掉后读不应失败：%v", failed)
	}
	t.Log("元数据不可用 → 1000 对象读全部正常（数据面与控制面解耦）")
	if err := c0.Put("needs-meta", []byte("x")); err == nil {
		t.Fatal("元数据不可用时新放置应当失败")
	}
	t.Log("元数据不可用 → 新写被拒（放置决策必须有权威）——符合预期")
}
