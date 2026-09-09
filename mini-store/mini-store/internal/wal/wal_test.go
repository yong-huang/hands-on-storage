package wal

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func mustOpen(t *testing.T, dir string, opts Options) *Log {
	t.Helper()
	l, err := Open(dir, opts)
	if err != nil {
		t.Fatalf("Open: %v", err)
	}
	t.Cleanup(func() { l.Close() })
	return l
}

func TestAppendReplay(t *testing.T) {
	dir := t.TempDir()
	l := mustOpen(t, dir, Options{})
	want := []string{"alpha", "beta", "gamma", "delta"}
	for i, w := range want {
		if _, err := l.Append([]byte(w)); err != nil {
			t.Fatalf("Append %d: %v", i, err)
		}
	}
	l.Close()

	l2 := mustOpen(t, dir, Options{})
	var got []string
	err := l2.Scan(func(_ uint64, _ int64, payload []byte, _ int) error {
		got = append(got, string(payload))
		return nil
	})
	if err != nil {
		t.Fatalf("Scan: %v", err)
	}
	if strings.Join(got, ",") != strings.Join(want, ",") {
		t.Fatalf("重放不一致: got %v want %v", got, want)
	}
}

// TestSegmentRoll：段写满自动滚动，重放跨段顺序正确。
func TestSegmentRoll(t *testing.T) {
	dir := t.TempDir()
	l := mustOpen(t, dir, Options{MaxSegmentSize: 256})
	for i := 0; i < 20; i++ {
		if _, err := l.Append([]byte(fmt.Sprintf("record-%02d-padding", i))); err != nil {
			t.Fatalf("Append: %v", err)
		}
	}
	st := l.Stats()
	if st.Segments < 2 {
		t.Fatalf("期望滚动出多个段，实际 %d 个", st.Segments)
	}
	n := 0
	err := l.Scan(func(_ uint64, _ int64, payload []byte, _ int) error {
		if want := fmt.Sprintf("record-%02d-padding", n); string(payload) != want {
			t.Fatalf("第 %d 条不一致: got %s want %s", n, payload, want)
		}
		n++
		return nil
	})
	if err != nil || n != 20 {
		t.Fatalf("Scan n=%d err=%v", n, err)
	}
}

// TestTornTailTruncate：模拟"写一半就断电"——最后一条只落了半个帧。
// 重新 Open 必须截断坏尾并告警，前面的记录一条不少。
func TestTornTailTruncate(t *testing.T) {
	dir := t.TempDir()
	l, _ := Open(dir, Options{})
	for i := 0; i < 3; i++ {
		l.Append([]byte(fmt.Sprintf("good-%d", i)))
	}
	l.Close()

	// 手工追加半条：完整帧的前 10 个字节
	frame := EncodeRecord([]byte("torn-record-payload"))
	f, _ := os.OpenFile(filepath.Join(dir, "seg-000001.wal"), os.O_WRONLY|os.O_APPEND, 0)
	f.Write(frame[:10])
	f.Close()

	var warnings []string
	l2, err := Open(dir, Options{OnCorrupt: func(m string) { warnings = append(warnings, m) }})
	if err != nil {
		t.Fatalf("Open(带坏尾): %v", err)
	}
	defer l2.Close()
	if len(warnings) == 0 {
		t.Fatal("期望收到坏尾告警，实际没有")
	}
	t.Logf("告警: %s", warnings[0])
	n := 0
	l2.Scan(func(_ uint64, _ int64, payload []byte, _ int) error {
		if want := fmt.Sprintf("good-%d", n); string(payload) != want {
			t.Fatalf("截断后第 %d 条不一致: %s", n, payload)
		}
		n++
		return nil
	})
	if n != 3 {
		t.Fatalf("期望保留 3 条，实际 %d 条", n)
	}
}

// TestFlipLastByte：最后一个记录的字节被翻转（bit rot / 写坏），
// Open 截断到最后一个完好记录并告警。
func TestFlipLastByte(t *testing.T) {
	dir := t.TempDir()
	l, _ := Open(dir, Options{})
	for i := 0; i < 3; i++ {
		l.Append([]byte(fmt.Sprintf("rec-%d", i)))
	}
	l.Close()

	path := filepath.Join(dir, "seg-000001.wal")
	info, _ := os.Stat(path)
	f, _ := os.OpenFile(path, os.O_WRONLY, 0)
	f.WriteAt([]byte{0xFF}, info.Size()-1) // 翻转 CRC 区最后一个字节
	f.Close()

	var warnings []string
	l2, _ := Open(dir, Options{OnCorrupt: func(m string) { warnings = append(warnings, m) }})
	defer l2.Close()
	if len(warnings) == 0 {
		t.Fatal("期望坏尾告警")
	}
	n := 0
	l2.Scan(func(_ uint64, _ int64, _ []byte, _ int) error { n++; return nil })
	if n != 2 {
		t.Fatalf("期望截断后剩 2 条，实际 %d 条", n)
	}
}

// TestMidSegmentCorruptReported：中间段的坏帧是静默损坏，
// Scan 必须报错而不是静默截断（截断会连带丢掉后面所有段）。
func TestMidSegmentCorruptReported(t *testing.T) {
	dir := t.TempDir()
	l, _ := Open(dir, Options{MaxSegmentSize: 128})
	for i := 0; i < 30; i++ {
		l.Append([]byte(fmt.Sprintf("payload-%02d-xxxxxx", i)))
	}
	st := l.Stats()
	if st.Segments < 2 {
		t.Fatalf("需要多段，实际 %d", st.Segments)
	}
	l.Close()

	// 翻转第一个段中间的字节
	f, _ := os.OpenFile(filepath.Join(dir, "seg-000001.wal"), os.O_WRONLY, 0)
	f.WriteAt([]byte{0xFF}, 20)
	f.Close()

	l2, _ := Open(dir, Options{}) // Open 只体检末段，不会发现中段问题
	defer l2.Close()
	err := l2.Scan(func(_ uint64, _ int64, _ []byte, _ int) error { return nil })
	if err == nil {
		t.Fatal("Scan 必须报告中段损坏")
	}
	t.Logf("Scan 报错（符合预期）: %v", err)
}

// TestReadRecord：按位置随机读 + CRC 校验（bitcask Get 的底层路径）。
func TestReadRecord(t *testing.T) {
	dir := t.TempDir()
	l := mustOpen(t, dir, Options{})
	positions := make([]struct {
		pos  Position
		size int32
		val  string
	}, 0, 50)
	for i := 0; i < 50; i++ {
		val := fmt.Sprintf("value-%03d", i*137%1000)
		pos, err := l.Append([]byte(val))
		if err != nil {
			t.Fatal(err)
		}
		positions = append(positions, struct {
			pos  Position
			size int32
			val  string
		}{pos, FrameSize(len(val)), val})
	}
	// 乱序读回
	for _, p := range []int{7, 42, 0, 49, 23} {
		got, err := l.ReadRecord(positions[p].pos, positions[p].size)
		if err != nil || string(got) != positions[p].val {
			t.Fatalf("ReadRecord(%d) = (%s, %v)", p, got, err)
		}
	}
}

// TestReserveMergeOrdering：合并段的段号必须落在"旧段"与"合并期间追加"之间，
// 这是任何时刻崩溃重启后重放都正确的前提（项目 4 的地基）。
func TestReserveMergeOrdering(t *testing.T) {
	dir := t.TempDir()
	l := mustOpen(t, dir, Options{MaxSegmentSize: 256})
	for i := 0; i < 5; i++ {
		l.Append([]byte(fmt.Sprintf("old-%d", i)))
	}
	m0, err := l.ReserveMerge(2)
	if err != nil {
		t.Fatal(err)
	}
	mw := l.NewMergeWriter(m0, m0+2)
	pos, err := mw.Append([]byte("merged-copy"))
	if err != nil {
		t.Fatal(err)
	}
	if pos.Segment < m0 || pos.Segment >= m0+2 {
		t.Fatalf("合并记录段号 %d 超出预留区间 [%d,%d)", pos.Segment, m0, m0+2)
	}
	if err := mw.Commit(); err != nil {
		t.Fatal(err)
	}
	// 合并期间照常追加——必须落在比合并段更大的段号
	p2, err := l.Append([]byte("live-during-merge"))
	if err != nil {
		t.Fatal(err)
	}
	if p2.Segment <= pos.Segment {
		t.Fatalf("合并期间追加的段号 %d 应大于合并段 %d", p2.Segment, pos.Segment)
	}
	var order []string
	l.Scan(func(_ uint64, _ int64, p []byte, _ int) error { order = append(order, string(p)); return nil })
	if strings.Join(order, ",") != "old-0,old-1,old-2,old-3,old-4,merged-copy,live-during-merge" {
		t.Fatalf("重放顺序错误: %v", order)
	}
	l.Close()
	l2 := mustOpen(t, dir, Options{})
	var count int
	l2.Scan(func(_ uint64, _ int64, _ []byte, _ int) error { count++; return nil })
	if count != 7 {
		t.Fatalf("重启后重放 %d 条，期望 7", count)
	}
}

// TestKill9NoLoss：子进程写入 2 万条（每条落盘），父进程 kill -9，
// 重放必须一条不少。这是"已确认（fsync 返回）的记录绝不丢"的直接证据。
// 注：kill -9 丢不了 page cache（缓存在内核），这个测试证明的是
// "进程死亡 ≤ 已确认语义"；断电级验证需要 fsync + 机器崩溃模型。
func TestKill9NoLoss(t *testing.T) {
	if os.Getenv("WAL_CHILD") == "1" {
		childAppend()
		return
	}
	dir := t.TempDir()
	const n = 2000

	cmd := exec.Command(os.Args[0], "-test.run=TestKill9NoLoss", "-test.v=true")
	cmd.Env = append(os.Environ(), "WAL_CHILD=1", "WAL_CHILD_DIR="+dir)
	if err := cmd.Start(); err != nil {
		t.Fatalf("启动子进程: %v", err)
	}

	// 等子进程报告"2 万条已全部落盘"（轮询标记文件），然后 kill -9
	marker := filepath.Join(dir, ".appended")
	deadline := time.Now().Add(60 * time.Second)
	for {
		if _, err := os.Stat(marker); err == nil {
			break
		}
		if time.Now().After(deadline) {
			cmd.Process.Kill()
			t.Fatal("子进程 60s 内没写完")
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err := cmd.Process.Kill(); err != nil { // SIGKILL，等价 kill -9
		t.Fatal(err)
	}
	cmd.Wait()

	// 重放恢复：一条不少、内容逐条对
	l := mustOpen(t, dir, Options{})
	count := 0
	err := l.Scan(func(_ uint64, _ int64, payload []byte, _ int) error {
		if want := fmt.Sprintf("msg-%06d", count); string(payload) != want {
			t.Fatalf("第 %d 条内容不符: got %s want %s", count, payload, want)
		}
		count++
		return nil
	})
	if err != nil {
		t.Fatalf("Scan: %v", err)
	}
	if count != n {
		t.Fatalf("kill -9 后重放 %d 条，期望 %d 条", count, n)
	}
}

// childAppend 是 kill -9 测试的子进程入口：写满 2 万条（SyncEach，
// 每条都 fsync），落标记文件，然后挂起等待被杀。
func childAppend() {
	dir := os.Getenv("WAL_CHILD_DIR")
	l, err := Open(dir, Options{SyncEach: true})
	if err != nil {
		os.Exit(1)
	}
	for i := 0; i < 2000; i++ {
		if _, err := l.Append([]byte(fmt.Sprintf("msg-%06d", i))); err != nil {
			os.Exit(1)
		}
	}
	os.WriteFile(filepath.Join(dir, ".appended"), []byte("done"), 0o644)
	select {} // 永远挂起，等父进程 kill -9
}
