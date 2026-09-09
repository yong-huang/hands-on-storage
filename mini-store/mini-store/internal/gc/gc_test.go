package gc

import (
	"fmt"
	"sync"
	"testing"
	"time"

	"mini-store/internal/meta"
)

// fakeCleaner 数据面替身：记录删除请求，统计当前"存着的分片"。
type fakeCleaner struct {
	mu      sync.Mutex
	objects map[string]int  // "bucket/key" → 分片数
	orphans map[string]bool // 存活的孤儿分片
	failFor map[string]bool // 注入：这些 key 删除失败
}

func newFakeCleaner() *fakeCleaner {
	return &fakeCleaner{objects: map[string]int{}, orphans: map[string]bool{}, failFor: map[string]bool{}}
}

func (f *fakeCleaner) DeleteObjectData(bucket, key string, chunkIDs []string) error {
	k := bucket + "/" + key
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.failFor[k] {
		return fmt.Errorf("磁盘忙")
	}
	delete(f.objects, k)
	return nil
}

func (f *fakeCleaner) DeleteOrphan(chunkID string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	delete(f.orphans, chunkID)
	return nil
}

// ListChunks 数据面实际存着的分片（对账源）。
func (f *fakeCleaner) ListChunks() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := make([]string, 0, len(f.orphans))
	for id := range f.orphans {
		out = append(out, id)
	}
	return out
}

func (f *fakeCleaner) addObject(bucket, key string, n int) {
	f.objects[bucket+"/"+key] = n
}

// setup 建一套 meta + cleaner：photos 桶里 3 个对象（每个 2 分片）。
func setup(t *testing.T) (*Sweeper, *meta.Store, *fakeCleaner, *time.Time) {
	t.Helper()
	store, err := meta.Open(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { store.Close() })
	if err := store.CreateBucket("photos"); err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	grace := 1 * time.Hour
	sw := New(grace, store, newFakeCleaner())
	sw.SetNow(func() time.Time { return now })
	for _, k := range []string{"a.jpg", "b.jpg", "c.jpg"} {
		if _, _, err := store.PutObject("photos", k, 100, []int64{50, 50}); err != nil {
			t.Fatal(err)
		}
	}
	return sw, store, sw.Data.(*fakeCleaner), &now
}

// TestThreePhaseDelete：删除 → 宽限期内可反悔 → 到期物理回收。
// 这是项目 24 验收的主线。
func TestThreePhaseDelete(t *testing.T) {
	sw, store, cleaner, now := setup(t)

	// 删除 a.jpg：宽限期内数据还在、可反悔
	if _, err := store.DeleteObject("photos", "a.jpg"); err != nil {
		t.Fatal(err)
	}
	rep, err := sw.Sweep()
	if err != nil {
		t.Fatal(err)
	}
	if rep.Purged != 0 || rep.Recoverable != 1 {
		t.Fatalf("宽限期内不应回收: %s", rep)
	}
	// 反悔：undelete 恢复对象
	if _, err := store.Undelete("photos", "a.jpg"); err != nil {
		t.Fatal(err)
	}
	rep, _ = sw.Sweep()
	if rep.Purged != 0 {
		t.Fatalf("恢复后的对象不应被回收: %s", rep)
	}
	if _, ok := store.GetObject("photos", "a.jpg"); !ok {
		t.Fatal("反悔后对象应可见")
	}

	// 再删除，时间推进超过宽限期 → 物理回收
	if _, err := store.DeleteObject("photos", "a.jpg"); err != nil {
		t.Fatal(err)
	}
	*now = now.Add(2 * time.Hour)
	rep, err = sw.Sweep()
	if err != nil {
		t.Fatal(err)
	}
	if rep.Purged != 1 {
		t.Fatalf("应回收 1 个对象: %s", rep)
	}
	if _, ok := cleaner.objects["photos/a.jpg"]; ok {
		t.Fatal("数据面分片应被删除")
	}
	if _, ok := store.GetObject("photos", "a.jpg"); ok {
		t.Fatal("元数据条目应被移除")
	}
	// 同一轮 Sweep 的对账阶段已清扫孤儿
	if rep.OrphansCleaned < 2 {
		t.Fatalf("孤儿分片应被清扫: %s", rep)
	}
}

// TestGraceProtectsFromClockJitter：宽限期边界——恰好到期才回收。
func TestGraceProtectsFromClockJitter(t *testing.T) {
	sw, store, _, now := setup(t)
	store.DeleteObject("photos", "b.jpg")
	*now = now.Add(59 * time.Minute) // 宽限 1h：还差 1 分钟
	rep, _ := sw.Sweep()
	if rep.Purged != 0 || rep.Recoverable != 1 {
		t.Fatalf("宽限期内不应回收: %s", rep)
	}
	*now = now.Add(2 * time.Minute) // 超过宽限期
	rep, _ = sw.Sweep()
	if rep.Purged != 1 {
		t.Fatalf("到期应回收: %s", rep)
	}
}

// TestFailedDeleteRetriedNextSweep：数据面删除失败 → 墓碑保留 → 下一轮重试。
func TestFailedDeleteRetriedNextSweep(t *testing.T) {
	sw, store, cleaner, now := setup(t)
	store.DeleteObject("photos", "c.jpg")
	*now = now.Add(2 * time.Hour)

	cleaner.mu.Lock()
	cleaner.failFor["photos/c.jpg"] = true
	cleaner.mu.Unlock()

	rep, _ := sw.Sweep()
	if rep.Purged != 0 || len(rep.Errors) == 0 {
		t.Fatalf("失败删除应报错且不推进: %s", rep)
	}
	// 故障恢复后下一轮成功
	cleaner.mu.Lock()
	delete(cleaner.failFor, "photos/c.jpg")
	cleaner.mu.Unlock()
	rep, _ = sw.Sweep()
	if rep.Purged != 1 {
		t.Fatalf("故障恢复后应完成回收: %s", rep)
	}
}

// TestOrphanSweep：数据面残留的孤儿分片被对账清出。
// 场景：停机注入——对象上传了 3 个分片，元数据只记录了 2 个。
func TestOrphanSweep(t *testing.T) {
	sw, store, cleaner, _ := setup(t)
	cleaner.mu.Lock()
	cleaner.orphans["chunk-999001"] = true
	cleaner.orphans["chunk-999002"] = true
	cleaner.mu.Unlock()

	rep, _ := sw.Sweep()
	if rep.OrphansCleaned != 2 {
		t.Fatalf("应清扫 2 个孤儿: %s", rep)
	}
	cleaner.mu.Lock()
	defer cleaner.mu.Unlock()
	if len(cleaner.orphans) != 0 {
		t.Fatalf("孤儿数据应被删除: %v", cleaner.orphans)
	}
	// 元数据侧的分片记录也清掉了
	if n := len(store.OrphanChunks()); n != 0 {
		t.Fatalf("孤儿元数据残留 %d", n)
	}
}
