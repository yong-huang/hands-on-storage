package snapshot

import (
	"bytes"
	"fmt"
	"testing"
)

func newStore(t *testing.T) *Store {
	t.Helper()
	s, err := New(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	return s
}

// TestSnapshotCOW：验收主线——快照后覆盖/删除原对象，快照读仍是旧数据；
// 覆盖写只增加被改部分的空间（COW）。
func TestSnapshotCOW(t *testing.T) {
	s := newStore(t)
	for i := 0; i < 10; i++ {
		if err := s.Put("photos", fmt.Sprintf("img-%d", i), []byte(fmt.Sprintf("original-%d", i))); err != nil {
			t.Fatal(err)
		}
	}
	before, err := s.Stats()
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.Snapshot("snap-1"); err != nil {
		t.Fatal(err)
	}

	// 覆盖 1 个 + 删除 1 个 + 新增 1 个
	s.Put("photos", "img-3", []byte("OVERWRITTEN-3"))
	s.Delete("photos", "img-4")
	s.Put("photos", "img-new", []byte("brand-new"))

	// 快照读：仍是旧数据（含被删除的对象）
	for i := 0; i < 10; i++ {
		want := fmt.Sprintf("original-%d", i)
		got, err := s.Read("snap-1", "photos", fmt.Sprintf("img-%d", i))
		if err != nil || string(got) != want {
			t.Fatalf("快照读 img-%d = (%q, %v)，要 %q", i, got, err, want)
		}
	}
	// 当前视图：覆盖生效、删除生效、新增可见
	if v, _ := s.Get("photos", "img-3"); string(v) != "OVERWRITTEN-3" {
		t.Fatalf("当前视图应为新值: %q", v)
	}
	if _, err := s.Get("photos", "img-4"); err == nil {
		t.Fatal("当前视图不应有 img-4")
	}

	// COW 空账：只覆盖 1 个对象 → 物理 chunk 只增加 1 个（新增的对象占 1 个，
	// 被删除对象的 chunk 仍被快照引用不回收）
	after, _ := s.Stats()
	t.Logf("chunks: %d → %d（快照引用 %d 个旧 chunk 不占新空间）",
		before.Chunks, after.Chunks, after.ManifestRefs)
	if after.Chunks != before.Chunks+2 { // 覆盖的新 chunk + 新增对象的 chunk
		t.Fatalf("COW 失效：chunk 增量 %d ≠ 2", after.Chunks-before.Chunks)
	}
}

// TestRollback：回滚后对象恢复旧值；回滚不影响快照本身。
func TestRollback(t *testing.T) {
	s := newStore(t)
	s.Put("db", "config", []byte("v1"))
	s.Put("db", "users", []byte("u1"))
	s.Snapshot("clean")

	// "搞破坏"
	s.Put("db", "config", []byte("BROKEN"))
	s.Delete("db", "users")
	s.Put("db", "junk", []byte("junk"))

	n, err := s.Rollback("clean")
	if err != nil || n != 2 {
		t.Fatalf("回滚恢复 %d 项: %v", n, err)
	}
	v, err := s.Get("db", "config")
	if err != nil || string(v) != "v1" {
		t.Fatalf("回滚后 config = (%q, %v)", v, err)
	}
	if v, err := s.Get("db", "users"); err != nil || string(v) != "u1" {
		t.Fatalf("回滚后 users = (%q, %v)", v, err)
	}
	// 回滚不影响快照本身：再次回滚结果一致
	s.Put("db", "config", []byte("BROKEN-AGAIN"))
	if _, err := s.Rollback("clean"); err != nil {
		t.Fatal(err)
	}
	if v, _ := s.Get("db", "config"); string(v) != "v1" {
		t.Fatalf("二次回滚应一致: %q", v)
	}
}

// TestContentAddressing：相同内容全局去重——物理 chunk 只存一份。
func TestContentAddressing(t *testing.T) {
	s := newStore(t)
	same := []byte("identical-content")
	s.Put("b1", "k1", same)
	s.Put("b1", "k2", same) // 同内容
	s.Put("b2", "k1", same) // 跨桶同内容
	st, _ := s.Stats()
	if st.Chunks != 1 {
		t.Fatalf("相同内容应只占 1 个 chunk，实际 %d", st.Chunks)
	}
	// 三个索引都指向它
	for _, k := range []struct{ b, kk string }{{"b1", "k1"}, {"b1", "k2"}, {"b2", "k1"}} {
		if v, err := s.Get(k.b, k.kk); err != nil || !bytes.Equal(v, same) {
			t.Fatalf("%s/%s 读回异常", k.b, k.kk)
		}
	}
}

// TestDeadChunks：覆盖写产生死 chunk（无引用），供 GC 回收。
func TestDeadChunks(t *testing.T) {
	s := newStore(t)
	s.Put("b", "k", []byte("v1"))
	s.Put("b", "k", []byte("v2")) // 旧 chunk 无人引用 → 死
	st, _ := s.Stats()
	if st.DeadChunks != 1 {
		t.Fatalf("应有 1 个死 chunk: %+v", st)
	}
}
