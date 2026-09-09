package meta

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mini-store/internal/wal"
)

// TestCRUDFlow：建桶 → 放对象（chunk WRITING→COMMITTED）→ 查 → 删 → 孤儿。
func TestCRUDFlow(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.CreateBucket("photos"); err != nil {
		t.Fatal(err)
	}
	if err := s.CreateBucket("photos"); err == nil {
		t.Fatal("重复建桶应报错")
	}
	if _, ok := s.GetBucket("nope"); ok {
		t.Fatal("不存在的桶不应查到")
	}

	// 两阶段：add_chunk（WRITING）→ put_object（隐式提交引用）
	version, ids, err := s.PutObject("photos", "cat.jpg", 16<<20, []int64{8 << 20, 8 << 20})
	if err != nil {
		t.Fatal(err)
	}
	if version != 1 || len(ids) != 2 {
		t.Fatalf("version=%d ids=%v", version, ids)
	}
	for _, id := range ids {
		if err := s.CommitChunk(id); err != nil {
			t.Fatal(err)
		}
		c, _ := s.GetChunk(id)
		if c.State != StateCommitted {
			t.Fatalf("chunk %s 状态 %s，要 COMMITTED", id, c.State)
		}
	}
	o, ok := s.GetObject("photos", "cat.jpg")
	if !ok || o.Size != 16<<20 || len(o.Chunks) != 2 || o.Chunks[1].Index != 1 {
		t.Fatalf("对象元数据不符: %+v", o)
	}

	// 覆盖写：版本单调
	v2, _, err := s.PutObject("photos", "cat.jpg", 16<<20, []int64{16 << 20})
	if err != nil || v2 != 2 {
		t.Fatalf("覆盖写版本 = %d err=%v", v2, err)
	}

	// 删除：只写墓碑（分片保持 COMMITTED——宽限期内可反悔，物理回收是 GC 的事）
	if _, err := s.DeleteObject("photos", "cat.jpg"); err != nil {
		t.Fatal(err)
	}
	if _, ok := s.GetObject("photos", "cat.jpg"); ok {
		t.Fatal("删除后不应可见")
	}
	if st := s.Stats(); st.OrphanChunks != 0 {
		t.Fatalf("墓碑阶段不应有孤儿分片（分片还在等反悔）: %+v", st)
	}
	// 宽限期内反悔：恢复对象，版本继续单调
	if _, err := s.Undelete("photos", "cat.jpg"); err != nil {
		t.Fatal(err)
	}
	if _, ok := s.GetObject("photos", "cat.jpg"); !ok {
		t.Fatal("反悔后应恢复可见")
	}
	v3, _, err := s.PutObject("photos", "cat.jpg", 16<<20, []int64{16 << 20})
	if err != nil || v3 < 4 {
		t.Fatalf("反悔后覆盖写版本异常: %d %v", v3, err)
	}
	// 再删除 → GC purge：分片转孤儿、元数据条目移除
	if _, err := s.DeleteObject("photos", "cat.jpg"); err != nil {
		t.Fatal(err)
	}
	if err := s.Purge("photos", "cat.jpg"); err != nil {
		t.Fatal(err)
	}
	if st := s.Stats(); st.OrphanChunks == 0 {
		t.Fatalf("purge 后应有孤儿分片: %+v", st)
	}
	if _, err := s.DeleteObject("photos", "cat.jpg"); err == nil {
		t.Fatal("purge 后对象应彻底不存在")
	}
	s.Close()
}

// TestRestartRecovery：进程重启后模型必须完整恢复——元数据的命根。
func TestRestartRecovery(t *testing.T) {
	dir := t.TempDir()
	s, _ := Open(dir)
	s.CreateBucket("docs")
	for i := 0; i < 100; i++ {
		if _, _, err := s.PutObject("docs", fmt.Sprintf("file-%03d", i), int64(i*100), []int64{int64(i * 100)}); err != nil {
			t.Fatal(err)
		}
	}
	s.DeleteObject("docs", "file-007")
	before := s.Stats()
	s.Close()

	s2, err := Open(filepath.Clean(dir))
	if err != nil {
		t.Fatal(err)
	}
	defer s2.Close()
	after := s2.Stats()
	if before != after {
		t.Fatalf("重启前后模型不一致:\n before=%+v\n after =%+v", before, after)
	}
	if o, ok := s2.GetObject("docs", "file-042"); !ok || o.Version != 1 || len(o.Chunks) != 1 {
		t.Fatalf("重启后对象元数据不符: %+v ok=%v", o, ok)
	}
	if _, ok := s2.GetObject("docs", "file-007"); ok {
		t.Fatal("重启后墓碑失效了")
	}
	// 版本计数器也必须恢复：覆盖写继续单调
	v, _, err := s2.PutObject("docs", "file-042", 1, []int64{1})
	if err != nil || v != 2 {
		t.Fatalf("重启后版本计数不连续: v=%d err=%v", v, err)
	}
}

// TestCorruptLogFails：op 日志坏了必须报错，不能带病启动。
// 注：坏帧尾部会被 wal.Open 截断（实验 02 的语义），所以这里注入的是
// "合法帧 + 非法 op JSON"——帧层完好、语义层损坏，重放必须报错。
func TestCorruptLogFails(t *testing.T) {
	dir := t.TempDir()
	s, _ := Open(dir)
	s.CreateBucket("x")
	s.Close()
	appendOpFrame(t, dir, []byte("not-a-valid-op-{{{"))

	if _, err := Open(dir); err == nil {
		t.Fatal("损坏的 op 日志应导致启动失败")
	} else {
		t.Logf("带病日志被拦下: %v", err)
	}
}

// appendOpFrame 往最后一个段文件追加一帧合法 WAL 帧（内容是垃圾 op）。
func appendOpFrame(t *testing.T, dir string, payload []byte) {
	t.Helper()
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	var last string
	for _, e := range entries {
		name := e.Name()
		if strings.HasPrefix(name, "seg-") && strings.HasSuffix(name, ".wal") && name > last {
			last = name
		}
	}
	if last == "" {
		t.Fatal("没有段文件")
	}
	f, err := os.OpenFile(filepath.Join(dir, last), os.O_WRONLY|os.O_APPEND, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if _, err := f.Write(wal.EncodeRecord(payload)); err != nil {
		t.Fatal(err)
	}
}
