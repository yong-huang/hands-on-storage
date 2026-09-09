// ministored —— mini-store 的主干进程。
//
// 项目 5（single）与项目 10（chunk）两个模式：
//
//	ministored -mode=single -addr :9000 -dir ./data
//	  单机对象存储 v0：HTTP PUT/GET/DELETE → bitcask（SyncEach 确认即持久）
//
//	ministored -mode=chunk -id node1 -addr :9101 -dir ./data1 \
//	           -peers node1=127.0.0.1:9101,node2=127.0.0.1:9102,node3=127.0.0.1:9103 \
//	           [-strategy replica -rf 2 | -strategy ec]
//	  三节点集群：每个进程 = 一个 ChunkServer + 协调器。client 打任意节点：
//	    PUT/GET/DELETE /objects/{key}   协调器按哈希环路由（副本 / EC 可配）
//	  节点间：PUT/GET /kv/{key}（?shard=i 为 EC 分片），见 internal/chunk。
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"mini-store/internal/bitcask"
	"mini-store/internal/chunk"
	"mini-store/internal/gateway"
	"mini-store/internal/metrics"
)

var keyRe = regexp.MustCompile(`^[a-zA-Z0-9._-]{1,256}$`)

// S3 网关的 AK/SK（教学集群固定值；生产从配置/密管下发）
var (
	s3AccessKey = "ministore"
	s3SecretKey = "ministore-secret"
)

func main() {
	mode := flag.String("mode", "single", "运行模式：single（项目 5）| chunk（项目 10）")
	addr := flag.String("addr", ":9000", "HTTP 监听地址")
	dir := flag.String("dir", "./data", "数据目录")
	id := flag.String("id", "", "chunk 模式：本节点 ID")
	peers := flag.String("peers", "", "chunk 模式：node1=a:port,node2=b:port,...")
	rf := flag.Int("rf", 2, "chunk 模式：副本数（replica 策略）")
	strategy := flag.String("strategy", "replica", "chunk 模式：replica | ec")
	metaAddr := flag.String("meta", "", "chunk 模式：元数据 HTTP 地址（设置即进入元数据接管模式，项目 15）")
	piddir := flag.String("piddir", "", "chunk 模式：pid 文件目录（演练器 kill/复活用）")
	flag.Parse()

	switch *mode {
	case "single":
		runSingle(*addr, *dir)
	case "chunk":
		if *piddir != "" && *id != "" {
			os.WriteFile(filepath.Join(*piddir, *id+".pid"), []byte(fmt.Sprint(os.Getpid())), 0o644)
		}
		runChunk(*addr, *dir, *id, *peers, *rf, chunk.Strategy(*strategy), *metaAddr)
	default:
		fmt.Fprintf(os.Stderr, "未知模式 %q\n", *mode)
		os.Exit(2)
	}
}

// ---- single 模式（项目 5） ----

type server struct {
	db *bitcask.DB
}

var reg = metrics.NewRegistry(50, 200*time.Millisecond) // 慢请求阈值 200ms

func runSingle(addr, dir string) {
	db, err := bitcask.Open(dir, bitcask.Options{SyncEach: true}) // 确认即持久
	if err != nil {
		fmt.Fprintf(os.Stderr, "打开数据目录失败: %v\n", err)
		os.Exit(1)
	}
	s := &server{db: db}

	mux := http.NewServeMux()
	mux.Handle("/metrics", reg.Handler())
	mux.HandleFunc("/debug/slow", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(reg.SlowTraces())
	})
	mux.HandleFunc("/objects/", s.objectHandler)
	// S3 兼容接口（项目 20）：path-style /{bucket}[/{key}]，SigV4 鉴权
	gateway.New(s.db, map[string]string{s3AccessKey: s3SecretKey}).Attach(mux)
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })
	mux.HandleFunc("/stats", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(s.db.Stats())
	})

	fmt.Printf("[%s] ministored single 模式启动 dir=%s addr=%s\n",
		time.Now().Format("15:04:05.000"), dir, addr)
	if err := http.ListenAndServe(addr, reg.Middleware(mux)); err != nil {
		fmt.Fprintf(os.Stderr, "HTTP 服务退出: %v\n", err)
		os.Exit(1)
	}
}

func (s *server) objectHandler(w http.ResponseWriter, r *http.Request) {
	key := strings.TrimPrefix(r.URL.Path, "/objects/")
	if !keyRe.MatchString(key) {
		http.Error(w, "非法 key（允许 [a-zA-Z0-9._-]，≤256 字节）", http.StatusBadRequest)
		return
	}
	switch r.Method {
	case http.MethodPut:
		body := http.MaxBytesReader(w, r.Body, 64<<20)
		if err := s.db.Put(key, mustRead(body)); err != nil {
			http.Error(w, "写入失败: "+err.Error(), http.StatusInternalServerError)
			return
		}
		w.WriteHeader(http.StatusOK) // 走到这里 = 已 fsync，"确认即持久"的兑现点

	case http.MethodGet:
		v, err := s.db.Get(key)
		if err == bitcask.ErrNotFound {
			http.Error(w, "对象不存在", http.StatusNotFound)
			return
		}
		if err != nil {
			http.Error(w, "读取失败: "+err.Error(), http.StatusInternalServerError)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Write(v)

	case http.MethodDelete:
		if err := s.db.Delete(key); err != nil {
			http.Error(w, "删除失败: "+err.Error(), http.StatusInternalServerError)
			return
		}
		w.WriteHeader(http.StatusOK)

	default:
		http.Error(w, "仅支持 PUT/GET/DELETE", http.StatusMethodNotAllowed)
	}
}

// ---- chunk 模式（项目 10） ----

func runChunk(addr, dir, id, peers string, rf int, strategy chunk.Strategy, metaAddr string) {
	if id == "" || peers == "" {
		fmt.Fprintln(os.Stderr, "chunk 模式需要 -id 与 -peers")
		os.Exit(2)
	}
	var peerList []chunk.Peer
	for _, kv := range strings.Split(peers, ",") {
		parts := strings.SplitN(strings.TrimSpace(kv), "=", 2)
		if len(parts) != 2 {
			fmt.Fprintf(os.Stderr, "-peers 格式应为 node1=a:port,node2=b:port\n")
			os.Exit(2)
		}
		peerList = append(peerList, chunk.Peer{ID: parts[0], Addr: parts[1]})
	}
	found := false
	for _, p := range peerList {
		if p.ID == id {
			found = true
		}
	}
	if !found {
		fmt.Fprintf(os.Stderr, "-id %q 不在 -peers 里\n", id)
		os.Exit(2)
	}

	db, err := bitcask.Open(dir, bitcask.Options{SyncEach: true})
	if err != nil {
		fmt.Fprintf(os.Stderr, "打开数据目录失败: %v\n", err)
		os.Exit(1)
	}
	self := chunk.Peer{ID: id, Addr: strings.TrimPrefix(addr, ":")}
	self.Addr = "127.0.0.1" + addrColon(addr)
	c, err := chunk.New(self, peerList, rf, strategy, db)
	if err != nil {
		fmt.Fprintf(os.Stderr, "集群初始化失败: %v\n", err)
		os.Exit(1)
	}

	mux := http.NewServeMux()
	mux.Handle("/metrics", reg.Handler())
	c.Attach(mux) // 节点间协议 /kv/*、/healthz、/stats
	mux.HandleFunc("/objects/", func(w http.ResponseWriter, r *http.Request) {
		key := strings.TrimPrefix(r.URL.Path, "/objects/")
		if !keyRe.MatchString(key) {
			http.Error(w, "非法 key", http.StatusBadRequest)
			return
		}
		switch r.Method {
		case http.MethodPut:
			body := http.MaxBytesReader(w, r.Body, 64<<20)
			if err := c.Put(key, mustRead(body)); err != nil {
				http.Error(w, "写入失败: "+err.Error(), http.StatusInternalServerError)
				return
			}
			w.WriteHeader(http.StatusOK)
		case http.MethodGet:
			v, err := c.Get(key)
			if err != nil {
				http.Error(w, "对象不存在", http.StatusNotFound)
				return
			}
			w.Write(v)
		case http.MethodDelete:
			if err := c.Delete(key); err != nil {
				http.Error(w, "删除失败: "+err.Error(), http.StatusInternalServerError)
				return
			}
			w.WriteHeader(http.StatusOK)
		default:
			http.Error(w, "仅支持 PUT/GET/DELETE", http.StatusMethodNotAllowed)
		}
	})
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		k, m := c.ECInfo()
		fmt.Fprintf(w, `{"mode":"chunk","node":%q,"strategy":%q,"rf":%d,"ec":{"k":%d,"m":%d}}`,
			id, strategy, rf, k, m)
	})

	fmt.Printf("[%s] ministored chunk 节点启动 id=%s dir=%s addr=%s strategy=%s rf=%d\n",
		time.Now().Format("15:04:05.000"), id, dir, addr, strategy, rf)
	if err := http.ListenAndServe(addr, reg.Middleware(mux)); err != nil {
		fmt.Fprintf(os.Stderr, "HTTP 服务退出: %v\n", err)
		os.Exit(1)
	}
}

// addrColon 把 ":9101" 转成 "127.0.0.1:9101"（peers 里的地址形态）。
func addrColon(addr string) string {
	if strings.HasPrefix(addr, ":") {
		return addr
	}
	return ":" + addr
}

func mustRead(r io.Reader) []byte {
	buf := make([]byte, 0, 4096)
	tmp := make([]byte, 32*1024)
	for {
		n, err := r.Read(tmp)
		buf = append(buf, tmp[:n]...)
		if err != nil {
			break
		}
	}
	return buf
}
