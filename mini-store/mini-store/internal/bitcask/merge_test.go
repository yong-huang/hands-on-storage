package bitcask

import (
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"testing"
)

// TestMergeReclaimsSpace：覆盖写制造死字节 → merge → 磁盘占用回落到 ≈ 活数据。
func TestMergeReclaimsSpace(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{MaxSegmentSize: 512 << 10})
	val := make([]byte, 512)
	for i := range val {
		val[i] = byte(i)
	}
	const keys = 5000
	for i := 0; i < keys; i++ {
		if err := db.Put(fmt.Sprintf("key-%05d", i), val); err != nil {
			t.Fatal(err)
		}
	}
	// 覆盖写其中一半 3 轮：制造大量死字节
	for round := 0; round < 3; round++ {
		for i := 0; i < keys; i += 2 {
			if err := db.Put(fmt.Sprintf("key-%05d", i), val); err != nil {
				t.Fatal(err)
			}
		}
	}
	before := db.Stats()
	if before.DeadBytes <= 0 {
		t.Fatalf("覆盖写后应有死字节，实际 DeadBytes=%d", before.DeadBytes)
	}
	t.Logf("merge 前: 活 %.1fMB 死 %.1fMB 放大 %.2fx 段数 %d",
		mb(before.LiveBytes), mb(before.DeadBytes), before.AmpFactor(), before.Segments)

	stats, err := db.Merge()
	if err != nil {
		t.Fatalf("Merge: %v", err)
	}
	after := db.Stats()
	t.Logf("merge 后: 活 %.1fMB 总 %.1fMB 放大 %.2fx 段数 %d（耗时 %s，回收 %.1fMB）",
		mb(after.LiveBytes), mb(after.TotalBytes), after.AmpFactor(), after.Segments,
		stats.Duration, mb(before.DeadBytes-after.DeadBytes))

	if after.AmpFactor() > 1.3 {
		t.Fatalf("merge 后空间放大应 ≈1，实际 %.2f", after.AmpFactor())
	}
	if after.Segments >= before.Segments {
		t.Fatalf("merge 后段数应减少: %d -> %d", before.Segments, after.Segments)
	}
	// 数据一条不能丢、不能错
	for i := 0; i < keys; i++ {
		k := fmt.Sprintf("key-%05d", i)
		v, err := db.Get(k)
		if err != nil || string(v) != string(val) {
			t.Fatalf("merge 后 %s 读取异常: %v", k, err)
		}
	}
	db.Close()
}

func mb(b int64) float64 { return float64(b) / (1 << 20) }

// TestMergeConcurrentReadWrite：merge 期间并发读写不报错、读不到脏数据。
// 用 -race 跑，专门打上面"读旧 fd / 条件换索引"的竞态。
func TestMergeConcurrentReadWrite(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{MaxSegmentSize: 256 << 10})
	val := make([]byte, 256)
	const keys = 4000
	for i := 0; i < keys; i++ {
		if err := db.Put(fmt.Sprintf("key-%05d", i), val); err != nil {
			t.Fatal(err)
		}
	}

	var wg sync.WaitGroup
	errCh := make(chan error, 64)

	// 读进程：老 key 必须原值可读（客户端无感）
	for r := 0; r < 4; r++ {
		wg.Add(1)
		go func(r int) {
			defer wg.Done()
			for i := 0; i < 800; i++ {
				k := fmt.Sprintf("key-%05d", (i*37+r*911)%keys)
				v, err := db.Get(k)
				if err != nil {
					errCh <- fmt.Errorf("merge 期间读 %s 失败: %w", k, err)
					return
				}
				if len(v) != len(val) {
					errCh <- fmt.Errorf("读 %s 得到脏数据(len=%d)", k, len(v))
					return
				}
			}
		}(r)
	}
	// 写进程：合并期间照常覆盖 + 追加新 key
	wg.Add(1)
	go func() {
		defer wg.Done()
		for i := 0; i < 500; i++ {
			var err error
			if i%2 == 0 {
				err = db.Put(fmt.Sprintf("key-%05d", i*13%keys), val)
			} else {
				err = db.Put(fmt.Sprintf("new-%05d", i), val)
			}
			if err != nil {
				errCh <- fmt.Errorf("merge 期间写失败: %w", err)
				return
			}
		}
	}()

	if _, err := db.Merge(); err != nil {
		t.Fatalf("Merge: %v", err)
	}
	wg.Wait()
	close(errCh)
	for err := range errCh {
		t.Error(err)
	}
	db.Close()
}

// TestReopenAfterMerge：merge 后重启，索引一致且走 hint 快速路径。
func TestReopenAfterMerge(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{MaxSegmentSize: 256 << 10})
	val := []byte("payload-8191")
	for i := 0; i < 6000; i++ {
		db.Put(fmt.Sprintf("key-%05d", i), val)
	}
	for i := 0; i < 6000; i += 2 { // 一半覆盖制造死字节
		db.Put(fmt.Sprintf("key-%05d", i), val)
	}
	if _, err := db.Merge(); err != nil {
		t.Fatal(err)
	}
	db.Close()

	db2 := mustOpen(t, dir, Options{})
	defer db2.Close()
	for i := 0; i < 6000; i++ {
		v, err := db2.Get(fmt.Sprintf("key-%05d", i))
		if err != nil || string(v) != string(val) {
			t.Fatalf("重启后 key-%05d = (%s, %v)", i, v, err)
		}
	}
}

// TestStaleMergingCleaned：合并中途崩溃留下的 .merging 半成品，
// 必须被下一次 Open 清掉，且不影响既有数据。
func TestStaleMergingCleaned(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{})
	db.Put("survivor", []byte("yes"))
	db.Close()

	// 伪造一个合并半成品
	junk := filepath.Join(dir, "seg-000042.merging")
	os.WriteFile(junk, []byte("half-written-merge-output"), 0o644)

	db2 := mustOpen(t, dir, Options{})
	defer db2.Close()
	if _, err := os.Stat(junk); !os.IsNotExist(err) {
		t.Fatal(".merging 残留应被 Open 清理")
	}
	if v, err := db2.Get("survivor"); err != nil || string(v) != "yes" {
		t.Fatalf("既有数据被 .merging 残留破坏: (%s, %v)", v, err)
	}
}
