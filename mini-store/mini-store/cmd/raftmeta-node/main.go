// raftmeta-node —— 项目 13 的真机演练节点：一个进程 = 一个元数据成员。
//
//	raftmeta-node -id node1 -raft 127.0.0.1:19501 -http 127.0.0.1:19601 \
//	              -dir ./n1 -peers node1=127.0.0.1:19501,... -bootstrap
//
// HTTP 接口（演练与观察用）：
//
//	GET  /healthz            存活
//	GET  /leader             当前已知 leader 的 raft 地址
//	POST /apply              body = meta.Command JSON，经 Raft 复制写
//	GET  /stats              本 FSM 的模型统计
//	POST /shutdown           优雅下线（kill -9 不走这里）
//
// 启动时把 pid 写进 -piddir/<id>.pid，供 chaos-kill-meta 发 kill -9。
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"mini-store/internal/raftmeta"
)

func main() {
	id := flag.String("id", "", "节点 id")
	raftAddr := flag.String("raft", "", "raft 通信地址 host:port")
	httpAddr := flag.String("http", "", "HTTP 服务地址 host:port")
	dir := flag.String("dir", "", "数据目录")
	peers := flag.String("peers", "", "node1=a:port,node2=b:port,...")
	bootstrap := flag.Bool("bootstrap", false, "尝试初始化集群（所有节点同一份列表）")
	piddir := flag.String("piddir", "", "pid 文件目录")
	flag.Parse()
	if *id == "" || *raftAddr == "" || *httpAddr == "" || *dir == "" || *peers == "" {
		fmt.Fprintln(os.Stderr, "缺少必要参数")
		os.Exit(2)
	}

	peerMap := map[string]string{}
	for _, kv := range strings.Split(*peers, ",") {
		p := strings.SplitN(strings.TrimSpace(kv), "=", 2)
		if len(p) == 2 {
			peerMap[p[0]] = p[1]
		}
	}

	node, err := raftmeta.OpenNode(*id, *raftAddr, *dir, peerMap, *bootstrap)
	if err != nil {
		fmt.Fprintln(os.Stderr, "启动失败:", err)
		os.Exit(1)
	}
	if *piddir != "" {
		os.WriteFile(filepath.Join(*piddir, *id+".pid"), []byte(fmt.Sprint(os.Getpid())), 0o644)
	}

	node.AttachHTTP(http.DefaultServeMux)
	http.HandleFunc("/stats", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(node.Model().Stats())
	})
	http.HandleFunc("/shutdown", func(w http.ResponseWriter, _ *http.Request) {
		node.Shutdown(3 * time.Second)
		w.WriteHeader(200)
	})

	fmt.Printf("[%s] raftmeta-node %s raft=%s http=%s pid=%d\n",
		time.Now().Format("15:04:05.000"), *id, *raftAddr, *httpAddr, os.Getpid())
	if err := http.ListenAndServe(*httpAddr, nil); err != nil {
		fmt.Fprintln(os.Stderr, "HTTP 退出:", err)
		os.Exit(1)
	}
}
