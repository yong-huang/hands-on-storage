// bench —— mini-store 项目 29：fio 风格基准（矩阵 + 优化前后对比）。
//
//	bench -data D -values 4096,1048576 -concs 1,8 -ops 2000
//
// 矩阵：写/读 × 4KB/1MB × 并发 1/8，跑在真实 bitcask 引擎上。
// 另输出"优化前后"对比：逐笔 fsync（确认即持久）vs 组提交（攒批落盘）——
// 语义不同（后者崩溃窗口更大），但吞吐差异是项目 01 账单的直接体现。
package main

import (
	"flag"
	"fmt"
	"math/rand"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"mini-store/internal/bitcask"
)

type result struct {
	name      string
	ops       int
	elapsed   time.Duration
	latencies []time.Duration
	bytes     int64
}

func (r result) iops() float64 { return float64(r.ops) / r.elapsed.Seconds() }
func (r result) mbs() float64  { return float64(r.bytes) / r.elapsed.Seconds() / (1 << 20) }
func (r result) p(p float64) time.Duration {
	lat := append([]time.Duration(nil), r.latencies...)
	sort.Slice(lat, func(i, j int) bool { return lat[i] < lat[j] })
	return lat[int(float64(len(lat)-1)*p)]
}

func main() {
	dir := flag.String("dir", "", "基准数据目录（空 = 临时目录）")
	values := flag.String("values", "4096,1048576", "value 大小列表（逗号分隔）")
	concs := flag.String("concs", "1,8", "并发度列表")
	ops := flag.Int("ops", 2000, "每组合的操作数")
	flag.Parse()

	if *dir == "" {
		d, err := os.MkdirTemp("", "bench-*")
		if err != nil {
			panic(err)
		}
		*dir = d
	}
	fmt.Printf("=====> [bench] bitcask 引擎基准 ops=%d/组合\n", *ops)

	var rows []result
	for _, vs := range splitInts(*values) {
		for _, cc := range splitInts(*concs) {
			rows = append(rows,
				runWrite(*dir, vs, cc, *ops, true),
				runWrite(*dir, vs, cc, *ops, false),
			)
		}
	}
	// 读基准（数据已在盘上）
	for _, vs := range splitInts(*values) {
		for _, cc := range splitInts(*concs) {
			rows = append(rows, runRead(*dir, vs, cc, *ops))
		}
	}

	fmt.Printf("\n%-28s %10s %10s %10s %10s\n", "场景", "IOPS", "MB/s", "P50", "P99")
	for _, r := range rows {
		fmt.Printf("%-28s %10.0f %10.1f %10s %10s\n",
			r.name, r.iops(), r.mbs(),
			fms(r.p(0.5)), fms(r.p(0.99)))
	}
	fmt.Println("\n场景说明：write-sync（逐笔 fsync=确认即持久）/ write-nosync（组提交风格，")
	fmt.Println("崩溃窗口大）/ read（内存索引 + 定点读）。")
}

func splitInts(s string) []int {
	var out []int
	for _, f := range strings.Split(s, ",") {
		if v, err := strconv.Atoi(strings.TrimSpace(f)); err == nil {
			out = append(out, v)
		}
	}
	return out
}

func fms(d time.Duration) string {
	if d < time.Millisecond {
		return fmt.Sprintf("%.0fµs", float64(d)/1e3)
	}
	return fmt.Sprintf("%.2fms", float64(d)/1e6)
}

// runWrite 跑一轮写基准。syncEach=true = 逐笔 fsync（现状），false = 组提交风格。
func runWrite(dir string, valueSize, conc, ops int, syncEach bool) result {
	name := fmt.Sprintf("write-%dB-c%d-%s", valueSize, conc, map[bool]string{true: "sync", false: "nosync"}[syncEach])
	db, err := bitcask.Open(dir+"/bench-"+name, bitcask.Options{SyncEach: syncEach, MaxSegmentSize: 64 << 20})
	if err != nil {
		panic(err)
	}
	defer db.Close()

	value := make([]byte, valueSize)
	for i := range value {
		value[i] = byte(i * 31)
	}

	res := result{name: name, ops: ops, latencies: make([]time.Duration, 0, ops)}
	var mu sync.Mutex
	var wg sync.WaitGroup
	start := time.Now()
	for w := 0; w < conc; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			rnd := rand.New(rand.NewSource(int64(w)))
			for i := 0; i < ops/conc; i++ {
				key := fmt.Sprintf("key-%d-%d", w, i)
				t0 := time.Now()
				db.Put(key, value)
				mu.Lock()
				res.latencies = append(res.latencies, time.Since(t0))
				mu.Unlock()
				_ = rnd
			}
		}(w)
	}
	wg.Wait()
	res.elapsed = time.Since(start)
	res.bytes = int64(ops) * int64(valueSize)
	return res
}

// runRead 读基准：先灌数据，再随机读。
func runRead(dir string, valueSize, conc, ops int) result {
	name := fmt.Sprintf("read-%dB-c%d", valueSize, conc)
	db, err := bitcask.Open(dir+"/bench-read-"+fmt.Sprint(valueSize), bitcask.Options{})
	if err != nil {
		panic(err)
	}
	defer db.Close()
	n := 1000
	value := make([]byte, valueSize)
	for i := 0; i < n; i++ {
		db.Put(fmt.Sprintf("rk-%d", i), value)
	}

	res := result{name: name, ops: ops, latencies: make([]time.Duration, 0, ops)}
	var mu sync.Mutex
	var wg sync.WaitGroup
	start := time.Now()
	for w := 0; w < conc; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			rnd := rand.New(rand.NewSource(int64(w)))
			for i := 0; i < ops/conc; i++ {
				key := fmt.Sprintf("rk-%d", rnd.Intn(n))
				t0 := time.Now()
				db.Get(key)
				mu.Lock()
				res.latencies = append(res.latencies, time.Since(t0))
				mu.Unlock()
			}
		}(w)
	}
	wg.Wait()
	res.elapsed = time.Since(start)
	res.bytes = int64(ops) * int64(valueSize)
	return res
}
