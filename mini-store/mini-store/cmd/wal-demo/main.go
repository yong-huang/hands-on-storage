// wal-demo —— 项目 2 的实验台：让脚本可以对一个真实的 WAL 目录
// 做 写入 → kill -9 → 重放 → 截断坏尾 的全生命周期操作。
//
//	wal-demo write  -dir D -n 100000 -sync-every 5000   循环追加，每 syncEvery 条落盘并打印进度
//	wal-demo replay -dir D                              全量重放（逐条验 CRC），报告条数与耗时
//	wal-demo torn   -dir D                              模拟"写一半断电"：最后一条只落半个帧
//	wal-demo corrupt -dir D                             模拟 bit rot：翻转文件最后一个字节
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"mini-store/internal/wal"
)

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "错误:", err)
	os.Exit(1)
}

func main() {
	flag.Parse()
	args := flag.Args()
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "用法: wal-demo write|replay|torn|corrupt -dir D [options]")
		os.Exit(2)
	}

	fs := flag.NewFlagSet(args[0], flag.ExitOnError)
	dir := fs.String("dir", "", "WAL 数据目录")
	n := fs.Int("n", 100000, "write: 追加条数")
	size := fs.Int("size", 128, "write: 每条 payload 字节数")
	syncEvery := fs.Int("sync-every", 5000, "write: 每 N 条 fsync 一次并打印进度")
	seg := fs.Int64("seg", 8<<20, "write: 段滚动阈值（字节）")
	fs.Parse(args[1:]) // 子命令后面的部分才是本子命令的 flag
	if *dir == "" {
		fatal(fmt.Errorf("必须指定 -dir"))
	}

	switch args[0] {
	case "write":
		doWrite(*dir, *n, *size, *syncEvery, *seg)
	case "replay":
		doReplay(*dir)
	case "torn":
		doTorn(*dir)
	case "corrupt":
		doCorrupt(*dir)
	default:
		fatal(fmt.Errorf("未知子命令 %q", args[0]))
	}
}

func doWrite(dir string, n, size, syncEvery int, maxSeg int64) {
	l, err := wal.Open(dir, wal.Options{MaxSegmentSize: maxSeg})
	if err != nil {
		fatal(err)
	}
	payload := make([]byte, size)
	for i := range payload { // 底纹先填好，循环里只改前缀
		payload[i] = byte(i * 31)
	}
	t0 := time.Now()
	for i := 0; i < n; i++ {
		copy(payload, fmt.Sprintf("record-%08d", i))
		if _, err := l.Append(payload); err != nil {
			fatal(err)
		}
		if (i+1)%syncEvery == 0 {
			if err := l.Sync(); err != nil {
				fatal(err)
			}
			// 进度行是"已确认"的凭证：脚本 kill -9 后拿最后一行做断言
			fmt.Printf("WROTE %d (fsynced, %.1fs)\n", i+1, time.Since(t0).Seconds())
		}
	}
	l.Close()
	fmt.Printf("DONE %d\n", n)
}

func doReplay(dir string) {
	l, err := wal.Open(dir, wal.Options{})
	if err != nil {
		fatal(err)
	}
	defer l.Close()
	t0 := time.Now()
	count, bytes := 0, 0
	err = l.Scan(func(_ uint64, _ int64, payload []byte, frameSize int) error {
		count++
		bytes += frameSize
		return nil
	})
	if err != nil {
		fatal(err)
	}
	st := l.Stats()
	fmt.Printf("REPLAYED %d 条记录 / %d 字节 / %d 段 / 耗时 %s\n",
		count, bytes, st.Segments, time.Since(t0).Round(time.Microsecond))
}

// doTorn 把最后一个段截掉一半帧：真实断电"写一半"的等价物。
func doTorn(dir string) {
	path, size, frameLen := lastSegment(dir)
	half := frameLen / 2
	if err := os.Truncate(path, size-int64(half)); err != nil {
		fatal(err)
	}
	fmt.Printf("TORN: %s 从 %d 截到 %d（最后一条只剩 %d/%d 字节）\n",
		filepath.Base(path), size, size-int64(half), frameLen-half, frameLen)
}

// doCorrupt 翻转最后一个字节：模拟 bit rot。
func doCorrupt(dir string) {
	path, size, _ := lastSegment(dir)
	f, err := os.OpenFile(path, os.O_WRONLY, 0)
	if err != nil {
		fatal(err)
	}
	defer f.Close()
	if _, err := f.WriteAt([]byte{0xFF}, size-1); err != nil {
		fatal(err)
	}
	fmt.Printf("CORRUPTED: %s 末字节已翻转\n", filepath.Base(path))
}

// lastSegment 找出段号最大的段文件，返回路径、大小、最后一帧总长。
func lastSegment(dir string) (path string, size, lastFrame int64) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		fatal(err)
	}
	var last string
	for _, e := range entries {
		if !e.Type().IsRegular() {
			continue
		}
		name := e.Name()
		var id int
		if c, _ := fmt.Sscanf(name, "seg-%d.wal", &id); c == 1 {
			if info, err := e.Info(); err == nil && info.Size() == 0 {
				continue // 跳过空段（Close 滚动留下的尾巴）
			}
			if name > last { // 段号零填充，字典序即数值序
				last = name
			}
		}
	}
	if last == "" {
		fatal(fmt.Errorf("目录里没有段文件"))
	}
	path = filepath.Join(dir, last)
	info, err := os.Stat(path)
	if err != nil {
		fatal(err)
	}
	size = info.Size()

	// 读出最后一帧的长度：从尾部反向试探帧尾不可行（变长），
	// 直接开日志扫最后一条的帧长
	l, err := wal.Open(dir, wal.Options{})
	if err != nil {
		fatal(err)
	}
	var lastSize int
	err = l.Scan(func(_ uint64, _ int64, _ []byte, frameSize int) error {
		lastSize = frameSize
		return nil
	})
	l.Close()
	if err != nil {
		fatal(err)
	}
	return path, size, int64(lastSize)
}
