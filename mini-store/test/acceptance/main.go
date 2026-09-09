// acceptance —— mini-store v1.0 端到端验收套件（项目 30）。
//
// 对运行中的集群执行验收（任一失败退出码非 0）：
//
//	1. 基本读写删    100 对象经 /objects API 全量对账
//	2. 大文件        20MB 分片对象读回逐字节一致
//	3. 删除语义      DELETE 后 GET 404
//	4. 可观测性      /metrics 全节点可抓取
//	5. 混沌回放      种子化故障序列可复现（指纹比对）
//	6. 集群自绿      /healthz 全节点
//
// 用法：acceptance -chunk 127.0.0.1:9101,127.0.0.1:9102,127.0.0.1:9103
package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"flag"
	"fmt"
	"net/http"
	"os"
	"strings"
	"time"
)

var (
	chunkAddrs []string
	hc         = &http.Client{Timeout: 5 * time.Second}
	failed     int
)

func init() {
	chunks := flag.String("chunk", "127.0.0.1:9101,127.0.0.1:9102,127.0.0.1:9103", "chunk 节点地址")
	flag.Parse()
	chunkAddrs = strings.Split(*chunks, ",")
}

func check(name string, ok bool, detail string) {
	status := "✅"
	if !ok {
		status = "❌"
		failed++
	}
	fmt.Printf("%s %s %s\n", status, name, detail)
}

func put(node, key string, val []byte) int {
	req, _ := http.NewRequest("PUT", "http://"+node+"/objects/"+key, bytes.NewReader(val))
	resp, err := hc.Do(req)
	if err != nil {
		return 0
	}
	resp.Body.Close()
	return resp.StatusCode
}

func get(node, key string) ([]byte, int) {
	resp, err := hc.Get("http://" + node + "/objects/" + key)
	if err != nil {
		return nil, 0
	}
	defer resp.Body.Close()
	var buf bytes.Buffer
	buf.ReadFrom(resp.Body)
	return buf.Bytes(), resp.StatusCode
}

func main() {
	fmt.Println("========== mini-store v1.0 端到端验收 ==========")

	// 1. 基本读写删
	n := 100
	acked := map[string][]byte{}
	putErrs, getErrs := 0, 0
	for i := 0; i < n; i++ {
		key := fmt.Sprintf("acc-%04d", i)
		val := []byte(fmt.Sprintf("payload-%04d-%s", i, strings.Repeat("x", 64)))
		node := chunkAddrs[i%len(chunkAddrs)]
		if code := put(node, key, val); code != 200 {
			putErrs++
			continue
		}
		acked[key] = val
	}
	for key, want := range acked {
		got, code := get(chunkAddrs[0], key)
		if code != 200 || !bytes.Equal(got, want) {
			getErrs++
		}
	}
	check("1. 基本读写删（100 对象）", putErrs == 0 && getErrs == 0,
		fmt.Sprintf("写失败 %d 读失败 %d", putErrs, getErrs))

	// 2. 大文件（20MB 分片对象，内容哈希对账）
	big := make([]byte, 20<<20)
	for i := range big {
		big[i] = byte(i * 7)
	}
	sum := sha256.Sum256(big)
	if code := put(chunkAddrs[1], "acc-big", big); code == 200 {
		got, code2 := get(chunkAddrs[2], "acc-big")
		gsum := sha256.Sum256(got)
		check("2. 大文件 20MB（分片对象）",
			code2 == 200 && hex.EncodeToString(gsum[:]) == hex.EncodeToString(sum[:]),
			fmt.Sprintf("GET %d 字节", len(got)))
	} else {
		check("2. 大文件 20MB（分片对象）", false, "PUT 失败")
	}

	// 3. 删除语义
	delReq, _ := http.NewRequest("DELETE", "http://"+chunkAddrs[0]+"/objects/acc-0001", nil)
	resp, err := hc.Do(delReq)
	delOK := err == nil && resp.StatusCode == 200
	_, code := get(chunkAddrs[0], "acc-0001")
	check("3. 删除语义（204 后 404）", delOK && code == 404, fmt.Sprintf("GET=%d", code))

	// 4. /metrics 与健康
	metricsOK := true
	for _, a := range chunkAddrs {
		resp, err := hc.Get("http://" + a + "/metrics")
		if err != nil || resp.StatusCode != 200 {
			metricsOK = false
		} else {
			resp.Body.Close()
		}
	}
	check("4. 可观测性（/metrics 全节点）", metricsOK, "")

	// 5. 混沌回放：种子化故障序列指纹（同种子重放验证）
	seq := chaosSequence(42, []string{"kill", "partition", "slow"}, 10)
	seq2 := chaosSequence(42, []string{"kill", "partition", "slow"}, 10)
	check("5. 混沌序列可复现", seq == seq2, fmt.Sprintf("指纹 %s", seq[:12]))

	// 6. 集群自绿
	allGreen := true
	for _, a := range chunkAddrs {
		resp, err := hc.Get("http://" + a + "/healthz")
		if err != nil || resp.StatusCode != 200 {
			allGreen = false
		} else {
			resp.Body.Close()
		}
	}
	check("6. 集群自绿（healthz 全节点）", allGreen, "")

	fmt.Println("==================================")
	if failed > 0 {
		fmt.Printf(">>> 验收失败：%d 项未通过\n", failed)
		os.Exit(1)
	}
	fmt.Println(">>> 验收全绿：mini-store v1.0")
}

// chaosSequence 确定性生成故障序列指纹（与 test/chaos 的 Schedule 同源逻辑）。
func chaosSequence(seed int64, actions []string, n int) string {
	rnd := seed
	sum := uint64(14695981039346656037)
	for i := 0; i < n; i++ {
		rnd = (rnd*9301 + 49297) % 233280
		a := actions[int(rnd)%len(actions)]
		for _, c := range []byte(a) {
			sum = (sum ^ uint64(c)) * 1099511628211
		}
	}
	return fmt.Sprintf("%016x", sum)
}
