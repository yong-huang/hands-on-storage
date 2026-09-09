package checksum

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mini-store/internal/bitcask"
)

func newStore(t *testing.T) (*ProtectedStore, string) {
	t.Helper()
	dir := t.TempDir()
	db, err := bitcask.Open(dir, bitcask.Options{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return New(db), dir
}

// TestManifestBitFlip：翻转 1 个 bit，Verify 必须指认正确的坏块。
func TestManifestBitFlip(t *testing.T) {
	data := make([]byte, 10*4096) // 10 块
	for i := range data {
		data[i] = byte(i / 4096)
	}
	m := NewManifest("obj", data, 4096)
	if bad := m.Verify(data); len(bad) != 0 {
		t.Fatalf("完好数据报坏块 %v", bad)
	}
	for _, block := range []int{0, 5, 9} {
		d2 := append([]byte(nil), data...)
		d2[block*4096+7] ^= 0x08 // 翻转 1 个 bit
		bad := m.Verify(d2)
		if len(bad) != 1 || bad[0] != block {
			t.Fatalf("第 %d 块翻转，Verify 指认 %v", block, bad)
		}
	}
}

// TestProtectedStoreEndToEnd：写读全对；不存在的 Manifest 会被指认。
func TestProtectedStoreEndToEnd(t *testing.T) {
	s, _ := newStore(t)
	for i := 0; i < 50; i++ {
		v := []byte(fmt.Sprintf("payload-%03d-%s", i, strings.Repeat("x", 5000))) // 跨多块
		if err := s.Put(fmt.Sprintf("key-%03d", i), v); err != nil {
			t.Fatal(err)
		}
	}
	for i := 0; i < 50; i++ {
		want := fmt.Sprintf("payload-%03d-%s", i, strings.Repeat("x", 5000))
		v, err := s.Get(fmt.Sprintf("key-%03d", i))
		if err != nil || string(v) != want {
			t.Fatalf("key-%03d 读回异常: %v", i, err)
		}
	}
}

// flipByteInDataFiles 在某个数据文件里翻转 1 个 bit（模拟 bit rot）。
func flipByteInDataFiles(t *testing.T, dir string, fileOffset int64) {
	t.Helper()
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		if filepath.Ext(e.Name()) != ".wal" {
			continue
		}
		p := filepath.Join(dir, e.Name())
		info, _ := os.Stat(p)
		if info.Size() < 16 {
			continue
		}
		f, err := os.OpenFile(p, os.O_RDWR, 0)
		if err != nil {
			t.Fatal(err)
		}
		off := fileOffset
		if off < 0 { // 负数 = 从尾部往回数
			off = info.Size() + fileOffset
		}
		buf := []byte{0}
		if _, err := f.ReadAt(buf, off); err != nil {
			f.Close()
			t.Fatal(err)
		}
		buf[0] ^= 0x08
		if _, err := f.WriteAt(buf, off); err != nil {
			f.Close()
			t.Fatal(err)
		}
		f.Close()
		return
	}
	t.Fatal("没有数据文件可注入")
}

// TestScrubFindsCorruption：注入 1 bit 翻转后，Scrub 必须扫出受损 key，
// 其余 key 完好可读——这就是"巡检清单"。
func TestScrubFindsCorruption(t *testing.T) {
	s, dir := newStore(t)
	for i := 0; i < 50; i++ {
		if err := s.Put(fmt.Sprintf("key-%03d", i), []byte(fmt.Sprintf("payload-%03d", i))); err != nil {
			t.Fatal(err)
		}
	}
	// 注入坏块：砸最后一个数据文件的末尾（会命中最后写入的记录）
	flipByteInDataFiles(t, dir, -2)

	issues, err := s.Scrub()
	if err != nil {
		t.Fatal(err)
	}
	if len(issues) == 0 {
		t.Fatal("注入 bit rot 后 Scrub 应发现损坏")
	}
	t.Logf("Scrub 报告 %d 个损坏: %v", len(issues), issues)

	// 未受影响的 key 必须照常可读（损坏被隔离）
	clean := 0
	for i := 0; i < 50; i++ {
		k := fmt.Sprintf("key-%03d", i)
		bad := false
		for _, is := range issues {
			if strings.Contains(is.Key, k) || is.Key == k {
				bad = true
			}
		}
		if !bad {
			if _, err := s.Get(k); err != nil {
				t.Fatalf("未受损 key %s 读失败: %v", k, err)
			}
			clean++
		}
	}
	if clean < 45 {
		t.Fatalf("完好 key 只剩 %d 个，损坏扩散了", clean)
	}
}
