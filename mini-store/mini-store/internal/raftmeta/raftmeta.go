// Package raftmeta —— mini-store 项目 12：嵌入 Raft 的元数据集群。
//
// 项目 11 的元数据是单机的：命令日志写在本地 WAL。本包把"日志存哪"换成
// **Raft 日志**——命令先在集群内复制到多数派、再提交，于是三个元数据节点
// 对"数据在哪"永远给出同一个答案，任何一台重启都不丢已确认的变更。
//
// 架构只有三句话：
//
//	FSM      = meta.Model（项目 11 的模型原封不动，ApplyCommand 就是状态转移）
//	Raft 日志 = 命令的复制载体（替代单机 WAL）
//	Apply    = 写；读直接查本地 Model（读自己 FSM 的状态，不参与共识）
//
// 持久化用 raft-boltdb（日志 + 稳定存储），快照落文件目录——
// 重启恢复 = 重放 Raft 日志 + 快照，验收标准"任一节点重启数据不丢"由此保证。
package raftmeta

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sync"
	"time"

	"github.com/hashicorp/raft"
	raftboltdb "github.com/hashicorp/raft-boltdb"

	"mini-store/internal/meta"
)

// Node 是一个元数据集群成员。
type Node struct {
	id        string
	dir       string
	raft      *raft.Raft
	model     *meta.Model
	fsm       *fsm
	logStore  *raftboltdb.BoltStore
	transport *raft.NetworkTransport
	mu        sync.Mutex
	closed    bool
}

// fsm 把 meta.Model 挂进 Raft：Apply = 执行命令，Snapshot/Restore = 全量快照。
type fsm struct{ model *meta.Model }

func (f *fsm) Apply(l *raft.Log) interface{} {
	var c meta.Command
	if err := json.Unmarshal(l.Data, &c); err != nil {
		return err
	}
	res, err := f.model.ApplyCommand(c)
	if err != nil {
		return err // 命令级失败（如桶已存在）：进提交历史，客户端拿到错误
	}
	return res
}

type snapshot struct{ data []byte }

func (s *snapshot) Persist(sink raft.SnapshotSink) error {
	if _, err := sink.Write(s.data); err != nil {
		sink.Cancel()
		return err
	}
	return sink.Close()
}
func (s *snapshot) Release() {}

func (f *fsm) Snapshot() (raft.FSMSnapshot, error) {
	data, err := f.model.Snapshot()
	if err != nil {
		return nil, err
	}
	return &snapshot{data: data}, nil
}

func (f *fsm) Restore(rc io.ReadCloser) error {
	defer rc.Close()
	data, err := io.ReadAll(rc)
	if err != nil {
		return err
	}
	return f.model.Restore(data)
}

// OpenNode 启动一个成员。peers 是全体成员的 id→addr（教学集群用静态配置；
// 动态成员变更见 hashicorp/raft 的 Join API，超出本实验范围）。
// bootstrap=true 的节点会尝试初始化集群（全部成员用同一份 servers 列表）。
func OpenNode(id, addr, dir string, peers map[string]string, bootstrap bool) (*Node, error) {
	if _, ok := peers[id]; !ok {
		return nil, fmt.Errorf("raftmeta: id %q 不在 peers 里", id)
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}

	cfg := raft.DefaultConfig()
	cfg.LocalID = raft.ServerID(id)
	// 教学集群把选举/心跳调快：RTO 才能压到秒级（生产默认 1s/2s 级）
	cfg.HeartbeatTimeout = 500 * time.Millisecond
	cfg.ElectionTimeout = 500 * time.Millisecond

	transport, err := raft.NewTCPTransport(addr, nil, 2, time.Second, os.Stderr)
	if err != nil {
		return nil, fmt.Errorf("raftmeta: transport: %w", err)
	}

	snapshots, err := raft.NewFileSnapshotStore(dir, 2, os.Stderr)
	if err != nil {
		transport.Close()
		return nil, fmt.Errorf("raftmeta: snapshot store: %w", err)
	}
	logStore, err := raftboltdb.NewBoltStore(filepath.Join(dir, "raft.db"))
	if err != nil {
		transport.Close()
		return nil, fmt.Errorf("raftmeta: bolt store: %w", err)
	}

	n := &Node{id: id, dir: dir, model: meta.NewModel(), logStore: logStore, transport: transport}
	n.fsm = &fsm{model: n.model}

	if bootstrap {
		servers := raft.Configuration{Servers: make([]raft.Server, 0, len(peers))}
		for sid, saddr := range peers {
			servers.Servers = append(servers.Servers,
				raft.Server{ID: raft.ServerID(sid), Address: raft.ServerAddress(saddr)})
		}
		// BootstrapCluster 只写"集群成员表"到本地存储——所有成员写同一份
		if err := raft.BootstrapCluster(cfg, logStore, logStore, snapshots, transport, servers); err != nil {
			// 已初始化过（重启场景）不算错
			if err != raft.ErrCantBootstrap {
				transport.Close()
				logStore.Close()
				return nil, fmt.Errorf("raftmeta: bootstrap: %w", err)
			}
		}
	}

	r, err := raft.NewRaft(cfg, n.fsm, logStore, logStore, snapshots, transport)
	if err != nil {
		transport.Close()
		logStore.Close()
		return nil, fmt.Errorf("raftmeta: new raft: %w", err)
	}
	n.raft = r
	return n, nil
}

// Apply 经 Raft 复制一条命令：多数派落盘并提交后才返回。
// 非_leader 节点调用会返回明确错误——客户端应重试到新 leader（项目 13 演练）。
func (n *Node) Apply(c meta.Command, timeout time.Duration) (meta.Result, error) {
	if n.raft.State() != raft.Leader {
		return meta.Result{}, fmt.Errorf("raftmeta: not leader (leader=%s)", n.Leader())
	}
	payload, err := json.Marshal(c)
	if err != nil {
		return meta.Result{}, err
	}
	f := n.raft.Apply(payload, timeout)
	if err := f.Error(); err != nil {
		return meta.Result{}, err
	}
	switch resp := f.Response().(type) {
	case error:
		return meta.Result{}, resp // 命令级失败
	case meta.Result:
		return resp, nil
	default:
		return meta.Result{}, nil
	}
}

// Leader 返回当前已知 leader 地址（"" = 未知/选举中）。
func (n *Node) Leader() string { return string(n.raft.Leader()) }

// IsLeader 是否本节点在当 leader。
func (n *Node) IsLeader() bool { return n.raft.State() == raft.Leader }

// Model 只读访问本地 FSM 模型（读不参与共识——本地已提交状态即可信）。
func (n *Node) Model() *meta.Model { return n.model }

// WaitLeader 等到选出 leader（带超时，不裸 sleep）。
func (n *Node) WaitLeader(timeout time.Duration) error {
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if n.raft.Leader() != "" {
			return nil
		}
		time.Sleep(20 * time.Millisecond)
	}
	return fmt.Errorf("raftmeta: %s 等待 leader 超时", n.id)
}

// Shutdown 优雅下线（演练脚本用 kill -9 时不会走到这里）。
func (n *Node) Shutdown(timeout time.Duration) error {
	n.mu.Lock()
	if n.closed {
		n.mu.Unlock()
		return nil
	}
	n.closed = true
	n.mu.Unlock()

	done := make(chan struct{})
	go func() {
		_ = n.raft.Shutdown().Error()
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(timeout):
	}
	n.transport.Close()
	return n.logStore.Close()
}

// ID 节点 id。
func (n *Node) ID() string { return n.id }

// ---- HTTP 面（raftmeta-node 与集成测试共用） ----

// AttachHTTP 挂载元数据的 HTTP 接口：
//
//	POST /apply               body = meta.Command JSON（register_node/alloc_object/...）
//	GET  /lookup?bucket&key   查对象放置（本 FSM 已提交状态）
//	GET  /leader /healthz
func (n *Node) AttachHTTP(mux *http.ServeMux) {
	mux.HandleFunc("/apply", func(w http.ResponseWriter, r *http.Request) {
		var c meta.Command
		if err := json.NewDecoder(r.Body).Decode(&c); err != nil {
			http.Error(w, "bad command", http.StatusBadRequest)
			return
		}
		res, err := n.Apply(c, 3*time.Second)
		if err != nil {
			http.Error(w, err.Error(), http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(res)
	})
	mux.HandleFunc("/lookup", func(w http.ResponseWriter, r *http.Request) {
		bucket := r.URL.Query().Get("bucket")
		key := r.URL.Query().Get("key")
		o, ok := n.model.GetObject(bucket, key)
		if !ok {
			http.Error(w, "not found", http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(o)
	})
	mux.HandleFunc("/leader", func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprint(w, n.Leader())
	})
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.Write([]byte("ok"))
	})
}
