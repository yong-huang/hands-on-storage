// Agent —— 节点侧的心跳发送器（HTTP 面）。
package cluster

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// HeartbeatRequest 心跳载荷。
type HeartbeatRequest struct {
	ID      string `json:"id"`
	Addr    string `json:"addr,omitempty"`
	Entries int    `json:"entries"`
	Bytes   int64  `json:"bytes"`
}

// RegisterRequest 注册载荷。
type RegisterRequest struct {
	ID   string `json:"id"`
	Addr string `json:"addr"`
}

// AgentConfig 心跳代理配置。Stat 由节点提供（bitcask 统计）。
type AgentConfig struct {
	MetaAddr string        // 元数据 HTTP 地址
	ID       string        // 本节点 id
	Addr     string        // 本节点数据面地址
	Interval time.Duration // 心跳间隔
	Stat     func() (int, int64)
}

// AttachServer 把注册/心跳 HTTP 面挂到元数据的 mux 上（Sweep 周期也在此启动）。
func AttachServer(mux *http.ServeMux, reg *Registry, sweepEvery time.Duration) {
	mux.HandleFunc("/register", func(w http.ResponseWriter, r *http.Request) {
		var req RegisterRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		reg.Register(req.ID, req.Addr)
		w.WriteHeader(200)
	})
	mux.HandleFunc("/heartbeat", func(w http.ResponseWriter, r *http.Request) {
		var hb HeartbeatRequest
		if err := json.NewDecoder(r.Body).Decode(&hb); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		if err := reg.Heartbeat(hb.ID, hb.Entries, hb.Bytes); err != nil {
			http.Error(w, err.Error(), 404)
			return
		}
		w.WriteHeader(200)
	})
	mux.HandleFunc("/members", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(reg.Members())
	})
	go func() {
		t := time.NewTicker(sweepEvery)
		defer t.Stop()
		for range t.C {
			reg.Sweep()
		}
	}()
}

// Agent 周期心跳代理。Stop() 停止并等待退出。
type Agent struct {
	stop chan struct{}
	done chan struct{}
}

// StartHeartbeat 启动心跳循环：注册 → 周期上报；失败不中断（下轮重试）。
func StartHeartbeat(cfg AgentConfig, stop <-chan struct{}) *Agent {
	a := &Agent{stop: make(chan struct{}), done: make(chan struct{})}
	go func() {
		defer close(a.done)
		client := &http.Client{Timeout: cfg.Interval / 2}
		post := func(path string, payload interface{}) error {
			body, _ := json.Marshal(payload)
			resp, err := client.Post("http://"+cfg.MetaAddr+path,
				"application/json", bytes.NewReader(body))
			if err != nil {
				return err
			}
			resp.Body.Close()
			if resp.StatusCode != 200 {
				return fmt.Errorf("%s", resp.Status)
			}
			return nil
		}
		if err := post("/register", RegisterRequest{ID: cfg.ID, Addr: cfg.Addr}); err != nil {
			fmt.Printf("[agent %s] 注册失败（将在心跳中重试）: %v\n", cfg.ID, err)
		}
		t := time.NewTicker(cfg.Interval)
		defer t.Stop()
		for {
			entries, bytes := cfg.Stat()
			if err := post("/heartbeat", HeartbeatRequest{
				ID: cfg.ID, Addr: cfg.Addr, Entries: entries, Bytes: bytes}); err != nil {
				fmt.Printf("[agent %s] 心跳失败: %v\n", cfg.ID, err)
			}
			select {
			case <-t.C:
			case <-a.stop:
				return
			case <-stop:
				return
			}
		}
	}()
	return a
}

// Stop 停止心跳循环。
func (a *Agent) Stop() { close(a.stop) }

// Wait 等待循环退出。
func (a *Agent) Wait() { <-a.done }

// decodeJSON 局部辅助（测试与 handler 共用）。
func decodeJSON(r *http.Request, v interface{}) error {
	return json.NewDecoder(r.Body).Decode(v)
}
