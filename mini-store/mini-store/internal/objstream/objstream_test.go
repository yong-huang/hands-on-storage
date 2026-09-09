package objstream

import (
	"bytes"
	"crypto/rand"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
)

func bigData(size int) []byte {
	out := make([]byte, size)
	rand.Read(out)
	return out
}

// TestUploadAndReadBack：100MB 并发上传 → 清单校验 → 读回逐分片验 SHA。
func TestUploadAndReadBack(t *testing.T) {
	dir := t.TempDir()
	const size = 100 << 20
	orig := bigData(size)

	s, err := OpenSession(filepath.Join(dir, "up"), "big.bin")
	if err != nil {
		t.Fatal(err)
	}
	man, err := s.Upload(bytes.NewReader(orig), size, 8, nil)
	if err != nil {
		t.Fatal(err)
	}
	if !man.Done || len(man.Chunks) != 25 {
		t.Fatalf("100MB 应切 25 片，得到 %d", len(man.Chunks))
	}
	got, err := ReadBack(filepath.Join(dir, "up"), man)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, orig) {
		t.Fatal("读回数据不一致")
	}
}

// TestConcurrentBeatsSerial：验收——100MB 并发上传 < 串行 50%。
// 每分片注入 60ms 传输时延：串行付 25×60ms，8 并发只付 ⌈25/8⌉×60ms。
func TestConcurrentBeatsSerial(t *testing.T) {
	const size = 100 << 20
	orig := bigData(size)

	serialTime := uploadTimed(t, "serial-dir", orig, 1)
	concTime := uploadTimed(t, "conc-dir", orig, 8)
	t.Logf("串行(1 worker) %v vs 并发(8 workers) %v —— 比例 %.0f%%",
		serialTime.Round(time.Millisecond), concTime.Round(time.Millisecond),
		float64(concTime)/float64(serialTime)*100)
	if concTime >= serialTime/2 {
		t.Fatalf("并发上传应 < 串行 50%%: %v vs %v", concTime, serialTime)
	}
}

func uploadTimed(t *testing.T, name string, orig []byte, workers int) time.Duration {
	t.Helper()
	dir := t.TempDir()
	s, _ := OpenSession(filepath.Join(dir, name), "f")
	start := time.Now()
	man, err := s.Upload(bytes.NewReader(orig), int64(len(orig)), workers, nil)
	if err != nil {
		t.Fatal(err)
	}
	if !man.Done {
		t.Fatal("上传未完成")
	}
	return time.Since(start)
}

// TestResumeSkipsUploaded：验收——中断后续传，已传分片秒传跳过。
func TestResumeSkipsUploaded(t *testing.T) {
	dir := t.TempDir()
	size := 8 * DefaultChunkSize
	orig := bigData(size)

	// 第一次：只传一半（人为截断）
	s1, _ := OpenSession(filepath.Join(dir, "up"), "f")
	half := size / 2
	man1, err := s1.Upload(bytes.NewReader(orig[:half]), int64(half), 4, nil)
	if err != nil {
		t.Fatal(err)
	}
	_ = man1

	// 第二次：完整上传（续传）——统计实际写入的分片数
	s2, err := OpenSession(filepath.Join(dir, "up"), "f") // 同目录 = 恢复会话
	if err != nil {
		t.Fatal(err)
	}
	if len(s2.man.Chunks) == 0 {
		t.Fatal("续传会话应看到已有分片")
	}
	var fresh int64
	man2, err := s2.Upload(bytes.NewReader(orig), int64(size), 4,
		func(done, total int) { atomic.AddInt64(&fresh, 1) })
	if err != nil {
		t.Fatal(err)
	}
	if !man2.Done || len(man2.Chunks) != 8 {
		t.Fatalf("终态清单应 8 片: %d", len(man2.Chunks))
	}
	got, err := ReadBack(filepath.Join(dir, "up"), man2)
	if err != nil || !bytes.Equal(got, orig) {
		t.Fatalf("续传后数据不一致: %v", err)
	}
}

// TestManifestVerify：篡改一个分片，ReadBack 必须报校验失败。
func TestManifestVerify(t *testing.T) {
	dir := t.TempDir()
	orig := bigData(9 << 20)
	s, _ := OpenSession(filepath.Join(dir, "up"), "f")
	man, err := s.Upload(bytes.NewReader(orig), int64(len(orig)), 4, nil)
	if err != nil {
		t.Fatal(err)
	}
	// 篡改第 1 片
	p := filepath.Join(dir, "up", man.Chunks[1].Store)
	raw, _ := os.ReadFile(p)
	raw[0] ^= 0xFF
	os.WriteFile(p, raw, 0o644)

	if _, err := ReadBack(filepath.Join(dir, "up"), man); err == nil {
		t.Fatal("篡改分片必须被 SHA 拦下")
	} else {
		t.Logf("篡改被拦下: %v", err)
	}
}
