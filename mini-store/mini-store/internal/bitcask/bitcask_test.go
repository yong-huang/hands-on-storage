package bitcask

import (
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func mustOpen(t *testing.T, dir string, opts Options) *DB {
	t.Helper()
	db, err := Open(dir, opts)
	if err != nil {
		t.Fatalf("Open: %v", err)
	}
	return db
}

func TestPutGetDelete(t *testing.T) {
	db := mustOpen(t, t.TempDir(), Options{})
	defer db.Close()
	if err := db.Put("name", []byte("mini-store")); err != nil {
		t.Fatal(err)
	}
	v, err := db.Get("name")
	if err != nil || string(v) != "mini-store" {
		t.Fatalf("Get = (%s, %v)", v, err)
	}
	if err := db.Delete("name"); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Get("name"); err != ErrNotFound {
		t.Fatalf("删除后应 ErrNotFound，得到 %v", err)
	}
}

// TestOverwriteAndTombstone：后写覆盖先写；墓碑重启后仍要压住旧值——
// 这是 bitcask 正确性的命门（旧副本留在旧段里，靠墓碑/新版本压制）。
func TestOverwriteAndTombstone(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{})
	db.Put("k", []byte("v1"))
	db.Put("k", []byte("v2"))
	db.Put("gone", []byte("x"))
	db.Delete("gone")
	db.Close()

	db2 := mustOpen(t, dir, Options{})
	defer db2.Close()
	v, err := db2.Get("k")
	if err != nil || string(v) != "v2" {
		t.Fatalf("重启后 Get(k) = (%s, %v)，要 v2", v, err)
	}
	if _, err := db2.Get("gone"); err != ErrNotFound {
		t.Fatalf("重启后 Get(gone) 应 ErrNotFound，得到 %v", err)
	}
}

// TestRandomVerify：2 万个 key 的随机写 + 随机删，重启后全量对答案。
func TestRandomVerify(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{MaxSegmentSize: 1 << 20}) // 小段强制滚动
	want := map[string]string{}
	for i := 0; i < 20000; i++ {
		k := fmt.Sprintf("key-%05d", i*7919%20000) // 伪随机散布
		v := fmt.Sprintf("value-%08d", i)
		if _, dup := want[k]; !dup && i%5 == 0 {
			delete(want, k)
			if err := db.Delete(k); err != nil {
				t.Fatal(err)
			}
			continue
		}
		want[k] = v
		if err := db.Put(k, []byte(v)); err != nil {
			t.Fatal(err)
		}
	}
	db.Close()

	db2 := mustOpen(t, dir, Options{})
	defer db2.Close()
	if got := len(want); db2.Stats().Keys != got {
		t.Fatalf("重启后 key 数 %d != 期望 %d", db2.Stats().Keys, got)
	}
	for k, v := range want {
		got, err := db2.Get(k)
		if err != nil || string(got) != v {
			t.Fatalf("key %s = (%s, %v)，期望 %s", k, got, err, v)
		}
	}
}

// TestHintSpeedup：hint 快速恢复 vs 全量扫描恢复的耗时对比。
// hint 省掉的是"数据扫描"这一项，索引构建（map 插入）两者都省不掉，
// 所以本机（页缓存热、SSD 快）加速比有限；冷启动/机械盘下差距按数据量放大。
func TestHintSpeedup(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{MaxSegmentSize: 8 << 20})
	val := make([]byte, 8192)
	for i := range val {
		val[i] = byte(i)
	}
	const keys = 50000
	for i := 0; i < keys; i++ {
		if err := db.Put(fmt.Sprintf("key-%06d", i), val); err != nil {
			t.Fatal(err)
		}
	}
	db.Close()

	hints, _ := filepath.Glob(filepath.Join(dir, "*.hint"))
	if len(hints) == 0 {
		t.Fatal("Close 后应当有 hint 文件")
	}

	start := time.Now()
	dbFast := mustOpen(t, dir, Options{})
	hintTime := time.Since(start)
	dbFast.Close()

	for _, h := range hints { // 删掉 hint，强迫走全量扫描
		os.Remove(h)
	}
	start = time.Now()
	dbSlow := mustOpen(t, dir, Options{})
	fullTime := time.Since(start)
	dbSlow.Close()

	t.Logf("hint 恢复 %v vs 全量扫描 %v（加速 %.1fx）", hintTime, fullTime, float64(fullTime)/float64(hintTime))
	if hintTime >= fullTime {
		t.Fatalf("hint 恢复应更快: %v vs %v", hintTime, fullTime)
	}
}

// TestGetCorruptReports：数据被损坏时 Get 必须报错而不是返回脏数据。
func TestGetCorruptReports(t *testing.T) {
	dir := t.TempDir()
	db := mustOpen(t, dir, Options{})
	db.Put("victim", []byte("precious"))
	st := db.Stats()
	db.Close()

	// 直接砸数据文件里的一个字节（bit rot）
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		if filepath.Ext(e.Name()) == ".wal" {
			p := filepath.Join(dir, e.Name())
			f, _ := os.OpenFile(p, os.O_WRONLY, 0)
			info, _ := os.Stat(p)
			f.WriteAt([]byte{0xAA}, info.Size()-3) // 帧尾 CRC 区域内
			f.Close()
		}
	}
	db2 := mustOpen(t, dir, Options{})
	defer db2.Close()
	_ = st
	if _, err := db2.Get("victim"); err == nil {
		t.Fatal("损坏数据必须被 CRC 拦下")
	}
}
