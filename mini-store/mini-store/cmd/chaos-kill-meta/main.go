// chaos-kill-meta —— 项目 13：元数据 Failover 真机演练。
//
// 前提：3 个 raftmeta-node 已由脚本拉起（-http 与 -piddir 对齐）。
//
//	chaos-kill-meta -http 127.0.0.1:19601,127.0.0.1:19602,127.0.0.1:19603 \
//	                -peers node1=127.0.0.1:19501,... -piddir /tmp/xxx -rounds 3
//
// 流程：建桶 → 每轮 [leader 确认写 1 条 → kill -9 leader → 重试写测 RTO] →
// 全量对账（确认数 ≤ 元数据对象数）→ 再 kill 一个（剩 1/3）→
// 写必须被拒绝、读必须仍可用。任一不达标退出码非 0。
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"mini-store/internal/meta"
)

type drill struct {
	http    []string          // 与 peers 顺序一一对应的 HTTP 地址
	ids     []string          // 节点 id（顺序同上）
	raft    map[string]string // id → raft addr
	byRaft  map[string]string // raft addr → id
	piddir  string
	dataDir string // 节点启动命令文件所在目录（<id>.cmd）
	hc      *http.Client
}

func newDrill(httpAddrs, peersFlag, piddir, dataDir string) (*drill, error) {
	d := &drill{hc: &http.Client{Timeout: 2 * time.Second},
		http:    strings.Split(httpAddrs, ","),
		piddir:  piddir,
		dataDir: dataDir,
		raft:    map[string]string{}, byRaft: map[string]string{}}
	for _, kv := range strings.Split(peersFlag, ",") {
		p := strings.SplitN(strings.TrimSpace(kv), "=", 2)
		if len(p) == 2 {
			d.raft[p[0]] = p[1]
			d.byRaft[p[1]] = p[0]
		}
	}
	for _, kv := range strings.Split(peersFlag, ",") {
		p := strings.SplitN(strings.TrimSpace(kv), "=", 2)
		d.ids = append(d.ids, p[0])
	}
	if len(d.http) != len(d.ids) {
		return nil, fmt.Errorf("-http 数量与 -peers 不一致")
	}
	return d, nil
}

// leaderHTTP 找出 leader 的 HTTP 地址（"/leader" 返回 raft addr，映射回 id）。
func (d *drill) leaderHTTP() (id, http string) {
	for i, a := range d.http {
		resp, err := d.hc.Get("http://" + a + "/leader")
		if err != nil {
			continue
		}
		var buf bytes.Buffer
		buf.ReadFrom(resp.Body)
		resp.Body.Close()
		raftAddr := strings.TrimSpace(buf.String())
		if raftAddr == "" {
			continue
		}
		if pid, ok := d.byRaft[raftAddr]; ok && d.ids[i] == pid {
			// 该节点自己就是 leader：/leader 返回的 raft addr == 自己的
			if d.raft[pid] == raftAddr {
				return pid, a
			}
		}
	}
	// 没有节点自报 leader：看谁的 /leader 指向谁，返回指向者的 http
	for i, a := range d.http {
		resp, err := d.hc.Get("http://" + a + "/leader")
		if err != nil {
			continue
		}
		var buf bytes.Buffer
		buf.ReadFrom(resp.Body)
		resp.Body.Close()
		raftAddr := strings.TrimSpace(buf.String())
		if pid, ok := d.byRaft[raftAddr]; ok && d.raft[pid] != "" {
			_ = i
			for j, id2 := range d.ids {
				if id2 == pid {
					return pid, d.http[j]
				}
			}
		}
	}
	return "", ""
}

func (d *drill) aliveHTTP() []string {
	var out []string
	for _, a := range d.http {
		resp, err := d.hc.Get("http://" + a + "/healthz")
		if err == nil {
			resp.Body.Close()
			out = append(out, a)
		}
	}
	return out
}

func (d *drill) apply(addr string, cmd meta.Command, timeout time.Duration) (meta.Result, error) {
	payload, _ := json.Marshal(cmd)
	hc := &http.Client{Timeout: timeout}
	resp, err := hc.Post("http://"+addr+"/apply", "application/json", bytes.NewReader(payload))
	if err != nil {
		return meta.Result{}, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		var buf bytes.Buffer
		buf.ReadFrom(resp.Body)
		return meta.Result{}, fmt.Errorf("%s: %s", resp.Status, strings.TrimSpace(buf.String()))
	}
	var res meta.Result
	err = json.NewDecoder(resp.Body).Decode(&res)
	return res, err
}

// applyWithRetry 轮询所有节点直到有人接受写；返回耗时（RTO）与节点。
func (d *drill) applyWithRetry(cmd meta.Command, timeout time.Duration) (time.Duration, string, error) {
	start := time.Now()
	deadline := start.Add(timeout)
	for time.Now().Before(deadline) {
		for _, a := range d.aliveHTTP() {
			if _, err := d.apply(a, cmd, 500*time.Millisecond); err == nil {
				return time.Since(start), a, nil
			}
		}
		time.Sleep(25 * time.Millisecond)
	}
	return time.Since(start), "", fmt.Errorf("超时")
}

func (d *drill) kill(id string) error {
	b, err := os.ReadFile(filepath.Join(d.piddir, id+".pid"))
	if err != nil {
		return err
	}
	pid, err := strconv.Atoi(strings.TrimSpace(string(b)))
	if err != nil {
		return err
	}
	return syscall.Kill(pid, syscall.SIGKILL)
}

func (d *drill) stats(addr string) (meta.Stats, error) {
	var st meta.Stats
	resp, err := d.hc.Get("http://" + addr + "/stats")
	if err != nil {
		return st, err
	}
	defer resp.Body.Close()
	return st, json.NewDecoder(resp.Body).Decode(&st)
}

func fatal(format string, args ...interface{}) {
	fmt.Printf(">>> 演练失败: "+format+"\n", args...)
	os.Exit(1)
}

func main() {
	httpAddrs := flag.String("http", "127.0.0.1:19601,127.0.0.1:19602,127.0.0.1:19603", "节点 HTTP 地址（与 peers 同序）")
	peersFlag := flag.String("peers", "node1=127.0.0.1:19501,node2=127.0.0.1:19502,node3=127.0.0.1:19503", "id=raftaddr")
	piddir := flag.String("piddir", "", "pid 文件目录")
	rounds := flag.Int("rounds", 3, "kill leader 轮数")
	rtoCap := flag.Int("rto-cap-ms", 5000, "RTO 上限（毫秒）")
	dataDir := flag.String("data-dir", "", "节点 <id>.cmd 启动命令文件目录（用于复活被杀节点）")
	flag.Parse()

	d, err := newDrill(*httpAddrs, *peersFlag, *piddir, *dataDir)
	if err != nil {
		fatal("%v", err)
	}

	// 等选主完成（不裸 sleep：轮询 /leader 带超时）
	var id, a string
	deadline := time.Now().Add(20 * time.Second)
	for time.Now().Before(deadline) {
		if id, a = d.leaderHTTP(); id != "" {
			break
		}
		time.Sleep(100 * time.Millisecond)
	}
	if id == "" {
		fatal("20s 内未选出 leader")
	}
	fmt.Printf("集群就绪，leader = %s\n", id)
	if _, err := d.apply(a, meta.Command{Kind: "create_bucket", Bucket: "drill"}, 3*time.Second); err != nil {
		if !strings.Contains(err.Error(), "已存在") {
			fatal("建桶: %v", err)
		}
	}

	confirmed := 0
	rtoMax := time.Duration(0)
	for round := 1; round <= *rounds; round++ {
		id, a := d.leaderHTTP()
		if id == "" {
			fatal("第 %d 轮找不到 leader", round)
		}
		// leader 上确认写一条
		cmd := meta.Command{Kind: "put_object", Bucket: "drill",
			Key: fmt.Sprintf("r%d-pre", round), Size: 1}
		if _, err := d.apply(a, cmd, 3*time.Second); err != nil {
			fatal("第 %d 轮 leader 写: %v", round, err)
		}
		confirmed++

		// kill -9 leader
		if err := d.kill(id); err != nil {
			fatal("kill %s: %v", id, err)
		}
		fmt.Printf("[round %d] kill -9 %s（pid 文件命中）\n", round, id)

		// 重试写 → RTO
		cmd2 := meta.Command{Kind: "put_object", Bucket: "drill",
			Key: fmt.Sprintf("r%d-post", round), Size: 1}
		rto, newLd, err := d.applyWithRetry(cmd2, time.Duration(*rtoCap)*time.Millisecond)
		if err != nil {
			fatal("第 %d 轮 RTO 超上限 %dms——集群不可写", round, *rtoCap)
		}
		confirmed++
		if rto > rtoMax {
			rtoMax = rto
		}
		fmt.Printf("[round %d] RTO = %s（写恢复于 %s）\n", round, rto.Round(time.Millisecond), newLd)

		// 复活被杀的 leader（模拟运维重启），下一轮才有完整多数派
		if *dataDir != "" {
			if err := d.revive(id, 15*time.Second); err != nil {
				fatal("复活 %s: %v", id, err)
			}
			fmt.Printf("[round %d] %s 已重启归队\n", round, id)
		}
	}

	// 对账：存活节点上对象数必须 ≥ 确认数（RPO=0）
	alive := d.aliveHTTP()
	if len(alive) == 0 {
		fatal("无存活节点")
	}
	st, err := d.stats(alive[0])
	if err != nil {
		fatal("读 stats: %v", err)
	}
	if st.Objects < confirmed {
		fatal("数据丢失：确认 %d 条，元数据只剩 %d（RPO > 0）", confirmed, st.Objects)
	}

	fmt.Printf("\n========== Failover 演练报告 ==========\n")
	fmt.Printf("kill leader 轮数 : %d\n", *rounds)
	fmt.Printf("最大 RTO         : %s（上限 %dms）\n", rtoMax.Round(time.Millisecond), *rtoCap)
	fmt.Printf("存活节点         : %d/3\n", len(alive))
	fmt.Printf("元数据对象数     : %d（台账确认 %d，RPO=0）\n", st.Objects, confirmed)

	// 少数派场景：kill 到只剩 1/3 → 写必须被拒绝（多数派仲裁），读仍可用
	if len(alive) >= 3 {
		for _, a := range alive[1:] { // 只留 alive[0]
			if victim := d.idOfHTTP(a); victim != "" {
				d.kill(victim)
			}
		}
		time.Sleep(600 * time.Millisecond)
		aliveNow := d.aliveHTTP()
		fmt.Printf("再 kill 两个 → 存活 %d/3（少数派）\n", len(aliveNow))
		if len(aliveNow) == 0 {
			fatal("全部节点死亡")
		}
		if len(aliveNow) >= 2 {
			fatal("没有打到少数派状态")
		}
		if _, _, err := d.applyWithRetry(meta.Command{Kind: "put_object", Bucket: "drill",
			Key: "minority-must-fail", Size: 1}, 1500*time.Millisecond); err == nil {
			fatal("少数派存活时写不应成功——脑裂防护失效")
		}
		if _, err := d.stats(aliveNow[0]); err != nil {
			fatal("少数派读不可用: %v", err)
		}
		fmt.Println(">>> 少数派写被拒绝、读仍可用（多数派仲裁生效）")
	}
	fmt.Println(">>> 演练通过：不丢数据 + RTO 达标 + 少数派只读")
}

// revive 按 <id>.cmd 里的启动命令把被杀节点拉起来，并等它健康。
func (d *drill) revive(id string, timeout time.Duration) error {
	raw, err := os.ReadFile(filepath.Join(d.dataDir, id+".cmd"))
	if err != nil {
		return err
	}
	cmd := exec.Command("sh", "-c", string(raw))
	if err := cmd.Start(); err != nil {
		return err
	}
	// 找到该节点的 HTTP 地址用于健康检查
	var httpAddr string
	for i, nid := range d.ids {
		if nid == id && i < len(d.http) {
			httpAddr = d.http[i]
		}
	}
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		resp, err := d.hc.Get("http://" + httpAddr + "/healthz")
		if err == nil {
			resp.Body.Close()
			return nil
		}
		time.Sleep(100 * time.Millisecond)
	}
	return fmt.Errorf("%s 重启后 %s 未就绪", id, timeout)
}

func (d *drill) idOfHTTP(addr string) string {
	for i, a := range d.http {
		if a == addr && i < len(d.ids) {
			return d.ids[i]
		}
	}
	return ""
}
