// bitcask-demo —— 项目 3/4 的实验台：让脚本可以驱动真实引擎做演示。
//
//	bitcask-demo fill      -dir D -n 100000          灌入 N 条（value 256B）
//	bitcask-demo overwrite -dir D -n 50000           覆盖写 N 条制造死字节
//	bitcask-demo verify    -dir D -n 100000          全量读回校验（对 fill 的账）
//	bitcask-demo reopen    -dir D                    计时打开（观察 hint 加速）
//	bitcask-demo stats     -dir D                    输出 活/死字节/放大系数
//	bitcask-demo merge     -dir D                    合并回收空间，输出前后对比
package main

import (
	"flag"
	"fmt"
	"os"
	"time"

	"mini-store/internal/bitcask"
)

const valueSize = 256

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "错误:", err)
	os.Exit(1)
}

func valueOf(i int) []byte {
	v := make([]byte, valueSize)
	copy(v, fmt.Sprintf("value-%08d", i))
	for j := range v {
		v[j] ^= byte(j * 31)
	}
	return v
}

func main() {
	flag.Parse()
	args := flag.Args()
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "用法: bitcask-demo fill|overwrite|verify|reopen|stats|merge -dir D [-n N]")
		os.Exit(2)
	}
	fs := flag.NewFlagSet(args[0], flag.ExitOnError)
	dir := fs.String("dir", "", "数据目录")
	n := fs.Int("n", 100000, "操作条数")
	seg := fs.Int64("seg", 8<<20, "数据段滚动阈值（字节）")
	key := fs.String("key", "", "get: 要读的 key")
	fs.Parse(args[1:])
	if *dir == "" {
		fatal(fmt.Errorf("必须指定 -dir"))
	}

	switch args[0] {
	case "fill":
		db := open(*dir, *seg)
		t0 := time.Now()
		for i := 0; i < *n; i++ {
			if err := db.Put(fmt.Sprintf("key-%08d", i), valueOf(i)); err != nil {
				fatal(err)
			}
		}
		st := db.Stats()
		fmt.Printf("FILL %d 条 / 耗时 %s / 吞吐 %.0f ops/s / 活 %.1fMB / %d 段\n",
			*n, time.Since(t0).Round(time.Millisecond),
			float64(*n)/time.Since(t0).Seconds(), mb(st.LiveBytes), st.Segments)
		db.Close()

	case "overwrite":
		db := open(*dir, *seg)
		cnt := 0
		for i := 0; i < *n; i += 2 { // 覆盖全部偶数 key：确定性制造死字节
			if err := db.Put(fmt.Sprintf("key-%08d", i), valueOf(1_000_000+i)); err != nil {
				fatal(err)
			}
			cnt++
		}
		st := db.Stats()
		fmt.Printf("OVERWRITE %d 条后: 活 %.1fMB 死 %.1fMB 放大 %.2fx\n",
			cnt, mb(st.LiveBytes), mb(st.DeadBytes), st.AmpFactor())
		db.Close()

	case "verify":
		db := open(*dir, *seg)
		bad := 0
		t0 := time.Now()
		for i := 0; i < *n; i++ {
			v, err := db.Get(fmt.Sprintf("key-%08d", i))
			if err != nil {
				bad++
				continue
			}
			// 覆盖写打在偶数 key 上，值是 valueOf(1_000_000+i)；其余 key 保持原值
			ok := string(v) == string(valueOf(i)) ||
				(i%2 == 0 && string(v) == string(valueOf(1_000_000+i)))
			if !ok {
				bad++
			}
		}
		fmt.Printf("VERIFY %d 条 / 不符 %d / 耗时 %s\n", *n, bad, time.Since(t0).Round(time.Millisecond))
		if bad > 0 {
			os.Exit(1)
		}
		db.Close()

	case "reopen":
		t0 := time.Now()
		db := open(*dir, *seg)
		st := db.Stats()
		fmt.Printf("REOPEN %d keys / 耗时 %s / %d 段\n", st.Keys, time.Since(t0).Round(time.Microsecond), st.Segments)
		db.Close()

	case "get":
		db := open(*dir, *seg)
		v, err := db.Get(*key)
		if err != nil {
			fmt.Printf("GET %s -> 错误: %v\n", *key, err)
			os.Exit(1)
		}
		fmt.Printf("GET %s -> %d 字节 ok\n", *key, len(v))
		db.Close()

	case "stats":
		db := open(*dir, *seg)
		st := db.Stats()
		fmt.Printf("STATS keys=%d 活=%.1fMB 死=%.1fMB 总=%.1fMB 放大=%.2fx 段=%d\n",
			st.Keys, mb(st.LiveBytes), mb(st.DeadBytes), mb(st.TotalBytes), st.AmpFactor(), st.Segments)
		db.Close()

	case "merge":
		db := open(*dir, *seg)
		before := db.Stats()
		res, err := db.Merge()
		if err != nil {
			fatal(err)
		}
		after := db.Stats()
		fmt.Printf("MERGE 前: 活 %.1fMB 死 %.1fMB 放大 %.2fx 段 %d\n",
			mb(before.LiveBytes), mb(before.DeadBytes), before.AmpFactor(), res.SegmentsBefore)
		fmt.Printf("MERGE 后: 活 %.1fMB 总 %.1fMB 放大 %.2fx 段 %d / 重写 %.1fMB / 耗时 %s\n",
			mb(after.LiveBytes), mb(after.TotalBytes), after.AmpFactor(), res.SegmentsAfter,
			mb(res.WrittenBytes), res.Duration.Round(time.Millisecond))
		db.Close()

	default:
		fatal(fmt.Errorf("未知子命令 %q", args[0]))
	}
}

func open(dir string, maxSeg int64) *bitcask.DB {
	db, err := bitcask.Open(dir, bitcask.Options{MaxSegmentSize: maxSeg})
	if err != nil {
		fatal(err)
	}
	return db
}

func mb(b int64) float64 { return float64(b) / (1 << 20) }
