package cluster

import (
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"
)

// TestRegisterHeartbeatTimeout：3 节点注册后正常心跳；停掉一个的心跳，
// 超时后被标记 Down，其余仍 Up——项目 16 验收的核心场景。
func TestRegisterHeartbeatTimeout(t *testing.T) {
	reg := NewRegistry(10 * time.Second)
	now := time.Now()
	reg.SetNow(func() time.Time { return now })

	for _, id := range []string{"node1", "node2", "node3"} {
		reg.Register(id, "127.0.0.1:9000")
	}
	// node2 心跳一次后停止；node1/node3 持续心跳
	reg.Heartbeat("node2", 100, 1<<20)

	for elapsed := time.Duration(0); elapsed <= 25*time.Second; elapsed += 5 * time.Second {
		now = now.Add(5 * time.Second)
		reg.Heartbeat("node1", 100, 1<<20)
		reg.Heartbeat("node3", 100, 1<<20)
		reg.Sweep()
		if elapsed >= 10*time.Second {
			n2, _ := reg.Get("node2")
			if n2.State != StateDown {
				t.Fatalf("%v 后 node2 应 Down，实际 %s", elapsed, n2.State)
			}
			t.Logf("%v 后 node2 → Down（%d 秒无心跳）", elapsed,
				int(elapsed.Seconds())-10)
		}
	}
	if got := reg.UpCount(); got != 2 {
		t.Fatalf("存活节点 %d ≠ 2", got)
	}
	n2, _ := reg.Get("node2")
	if n2.Entries != 100 || n2.Bytes != 1<<20 {
		t.Fatalf("最近上报丢失: %+v", n2)
	}
}

// TestReregisterRevives：Down 的节点重新注册即复活（重启场景）。
func TestReregisterRevives(t *testing.T) {
	reg := NewRegistry(time.Second)
	now := time.Now()
	reg.SetNow(func() time.Time { return now })
	reg.Register("node1", "a")
	now = now.Add(5 * time.Second)
	reg.Sweep()
	if n, _ := reg.Get("node1"); n.State != StateDown {
		t.Fatal("超时后应 Down")
	}
	reg.Register("node1", "a") // 重启重新注册
	if n, _ := reg.Get("node1"); n.State != StateUp {
		t.Fatal("重新注册应复活")
	}
}

// TestUnknownHeartbeat：未注册节点的心跳必须报错（身份校验）。
func TestUnknownHeartbeat(t *testing.T) {
	reg := NewRegistry(time.Second)
	if err := reg.Heartbeat("ghost", 0, 0); err == nil {
		t.Fatal("未注册节点的心跳应报错")
	}
}

// TestConcurrentAccess：并发注册/心跳/扫描无竞态（-race）。
func TestConcurrentAccess(t *testing.T) {
	reg := NewRegistry(time.Minute)
	var wg sync.WaitGroup
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			id := "node" + string(rune('a'+i%5))
			reg.Register(id, "addr")
			for j := 0; j < 50; j++ {
				reg.Heartbeat(id, j, int64(j))
				reg.Members()
			}
		}(i)
	}
	wg.Wait()
}

// TestAgentHeartbeatOverHTTP：Agent 经真实 HTTP 周期心跳，节点停跳后被摘除。
// 这是"真机 10 秒内标记 Down"验收的进程内版本。
func TestAgentHeartbeatOverHTTP(t *testing.T) {
	reg := NewRegistry(3 * time.Second)
	stop := make(chan struct{})
	var beatCount int
	var mu sync.Mutex

	mux := http.NewServeMux()
	mux.HandleFunc("/register", func(w http.ResponseWriter, r *http.Request) {
		var req RegisterRequest
		decodeJSON(r, &req)
		reg.Register(req.ID, req.Addr)
	})
	mux.HandleFunc("/heartbeat", func(w http.ResponseWriter, r *http.Request) {
		var hb HeartbeatRequest
		if err := decodeJSON(r, &hb); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		reg.Heartbeat(hb.ID, hb.Entries, hb.Bytes)
		mu.Lock()
		beatCount++
		mu.Unlock()
		w.WriteHeader(200)
	})
	srv := httptest.NewServer(mux)

	agent := StartHeartbeat(AgentConfig{
		MetaAddr: addrOf(srv), ID: "node1", Addr: "127.0.0.1:9001",
		Interval: 300 * time.Millisecond,
		Stat:     func() (int, int64) { return 7, 700 },
	}, stop)
	time.Sleep(1 * time.Second)

	mu.Lock()
	n := beatCount
	mu.Unlock()
	if n < 2 {
		t.Fatalf("1s 内心跳次数 %d < 2", n)
	}
	// 停掉 agent 的心跳 → 超时 → Down
	close(stop)
	agent.Wait()
	time.Sleep(3500 * time.Millisecond)
	if got, _ := reg.Get("node1"); got.State != StateDown {
		t.Fatalf("停跳后应 Down，实际 %s", got.State)
	}
}

func addrOf(srv *httptest.Server) string {
	return srv.Listener.Addr().String()
}
