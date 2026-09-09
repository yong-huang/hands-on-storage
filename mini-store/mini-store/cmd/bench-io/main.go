// bench-io —— mini-store 项目 1：磁盘 I/O 基石微基准。
//
// 回答一个问题：write() 返回了，数据真的"写完"了吗？
// 同样的 1MB 顺序写 ×N 次，三种持久化级别各跑一遍：
//
//	none      只 write()：数据拷进内核 page cache 就返回——快得离谱，但那是页缓存在垫钱
//	fdatasync write() + fdatasync()：强制刷出文件数据；Linux 上尽量不刷元数据
//	fsync     write() + fsync()：数据+元数据全部落盘
//
// 跑完输出对比表。"none" 与 "fsync" 的差距就是页缓存替你垫付的部分：
// 进程崩溃丢不了它（缓存在内核，进程死了内核还在），断电/机器崩全丢。
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"time"
)

// syncer 是"落盘动作"。none 模式为 nil。
// fdatasync/fsync 的平台差异见 sync_linux.go / sync_other.go。
type syncer func(*os.File) error

type benchResult struct {
	mode      string
	bytes     int64
	elapsed   time.Duration
	latencies []time.Duration
}

func (r benchResult) mbs() float64 { return float64(r.bytes) / r.elapsed.Seconds() / (1 << 20) }

// pct 取延迟分位数：先排序，再按位置取值。
func (r benchResult) pct(p float64) time.Duration {
	lat := append([]time.Duration(nil), r.latencies...)
	sort.Slice(lat, func(i, j int) bool { return lat[i] < lat[j] })
	return lat[int(float64(len(lat)-1)*p)]
}

func runBench(mode string, syncFn syncer, size, count int, dir string) (benchResult, error) {
	f, err := os.CreateTemp(dir, "bench-io-*.bin")
	if err != nil {
		return benchResult{}, err
	}
	defer os.Remove(f.Name())
	defer f.Close()

	// 非全零内容，避免底层任何压缩/去重类优化干扰测量
	block := make([]byte, size)
	for i := range block {
		block[i] = byte(i * 31)
	}

	res := benchResult{mode: mode, bytes: int64(size) * int64(count),
		latencies: make([]time.Duration, 0, count)}
	start := time.Now()
	for i := 0; i < count; i++ {
		t0 := time.Now()
		if _, err := f.Write(block); err != nil {
			return benchResult{}, err
		}
		if syncFn != nil {
			if err := syncFn(f); err != nil {
				return benchResult{}, err
			}
		}
		res.latencies = append(res.latencies, time.Since(t0))
	}
	res.elapsed = time.Since(start)
	return res, nil
}

// fms 把延迟格式成人类友好的 ms 数。
func fms(d time.Duration) string { return fmt.Sprintf("%.3fms", float64(d)/1e6) }

func main() {
	sizeKB := flag.Int("size-kb", 1024, "每次写入的块大小 (KB)，1024=1MB")
	count := flag.Int("n", 1000, "写入次数")
	dir := flag.String("dir", os.TempDir(), "基准文件存放目录")
	flag.Parse()
	size := *sizeKB << 10

	modes := []struct {
		name   string
		desc   string
		syncFn syncer
	}{
		{"none", "只 write()，数据停留在 page cache", nil},
		{"fdatasync", "write()+fdatasync()，刷数据尽量免元数据", fdatasyncFile},
		{"fsync", "write()+fsync()，数据+元数据全落盘", func(f *os.File) error { return f.Sync() }},
	}

	fmt.Printf("=====> [bench] 顺序写 %dKB × %d 次 = %dMB/模式，文件落地 %s\n",
		*sizeKB, *count, *sizeKB**count/1024, *dir)

	rows := make([]benchResult, 0, len(modes))
	for _, m := range modes {
		res, err := runBench(m.name, m.syncFn, size, *count, *dir)
		if err != nil {
			fmt.Fprintf(os.Stderr, "%s 模式失败: %v\n", m.name, err)
			os.Exit(1)
		}
		rows = append(rows, res)
	}

	fmt.Println()
	fmt.Printf("%-11s %12s %12s %12s %12s %12s\n", "模式", "吞吐 MB/s", "平均", "P50", "P99", "最大")
	for _, r := range rows {
		fmt.Printf("%-11s %12.0f %12s %12s %12s %12s\n",
			r.mode, r.mbs(),
			fms(r.elapsed/time.Duration(len(r.latencies))),
			fms(r.pct(0.50)), fms(r.pct(0.99)), fms(r.pct(1.0)))
	}

	fmt.Println()
	fmt.Println("结论怎么读：")
	fmt.Println("  · none 快出的那部分 = page cache 垫的钱。write() 只是把数据搬进内核内存；")
	fmt.Println("  · 进程被 kill -9 也丢不了它（缓存在内核里），但断电/机器panic 会全丢；")
	fmt.Println("  · fsync/fdatasync 才是\"确认即持久\"的代价——存储引擎每次确认写成功前都要付。")
	if filepath.Base(*dir) == "/tmp" || *dir == os.TempDir() {
		fmt.Println("  · 注意：/tmp 与数据目录同盘时测的是同一块盘；换 -dir 可对比不同卷。")
	}
}
