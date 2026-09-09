package replica

import (
	"fmt"
	"testing"
)

func cluster(t *testing.T, policy WritePolicy) *Cluster {
	t.Helper()
	c, err := New(policy, "p", "s1", "s2")
	if err != nil {
		t.Fatal(err)
	}
	return c
}

// TestWriteReadAllReplicas：同步复制写，三副本版本与内容全一致。
func TestWriteReadAllReplicas(t *testing.T) {
	c := cluster(t, PolicyAll)
	for i := 0; i < 100; i++ {
		v, ack, err := c.Put(fmt.Sprintf("k-%03d", i), []byte(fmt.Sprintf("v-%03d", i)))
		if err != nil || ack != 3 {
			t.Fatalf("写 %d: ack=%d err=%v", i, ack, err)
		}
		if v != uint64(1) {
			t.Fatalf("首写版本应为 1，得到 %d", v)
		}
	}
	{
		vs := c.Versions("k-042")
		if vs["p"] != vs["s1"] || vs["s1"] != vs["s2"] {
			t.Fatalf("副本版本不一致: %v", vs)
		}
	}
	got, v, err := c.Get("k-042")
	if err != nil || string(got) != "v-042" || v != 1 {
		t.Fatalf("Get = (%s, %d, %v)", got, v, err)
	}
}

// TestOverwriteBumpsVersion：覆盖写版本必须单调 +1。
func TestOverwriteBumpsVersion(t *testing.T) {
	c := cluster(t, PolicyAll)
	c.Put("k", []byte("v1"))
	v2, _, err := c.Put("k", []byte("v2"))
	if err != nil || v2 != 2 {
		t.Fatalf("第二次写版本应为 2: %d %v", v2, err)
	}
	got, _, _ := c.Get("k")
	if string(got) != "v2" {
		t.Fatalf("读到 %s，要 v2", got)
	}
}

// TestReadRepair：手工把一个副本改旧 → 读触发修复 → 三副本版本收敛。
// 这是本项目验收的核心场景。
func TestReadRepair(t *testing.T) {
	c := cluster(t, PolicyAll)
	c.Put("k", []byte("v1"))
	c.Put("k", []byte("v2")) // 全副本到 v2

	// 手工把 s2 拨回 v1（模拟：副本落伍/网络分区期间漏更新）
	s2 := c.nodes[2]
	s2.mu.Lock()
	s2.data["k"] = entry{version: 1, value: []byte("v1")}
	s2.mu.Unlock()
	if vs := c.Versions("k"); vs["s2"] != 1 {
		t.Fatalf("注入失败: %v", vs)
	}

	got, v, err := c.Get("k") // 普通读也要触发修复
	if err != nil || string(got) != "v2" {
		t.Fatalf("Get = (%s, %v)", got, err)
	}
	_ = v
	if vs := c.Versions("k"); vs["s2"] != 2 {
		t.Fatalf("读修复未生效: %v", vs)
	}
}

// TestDeleteTombstoneWins：删除是墓碑；旧副本不能让数据复活。
func TestDeleteTombstoneWins(t *testing.T) {
	c := cluster(t, PolicyAll)
	c.Put("k", []byte("v1"))
	// 直接写一个墓碑（版本更高的删除）
	p := c.nodes[0]
	p.mu.Lock()
	p.data["k"] = entry{version: 5, deleted: true}
	p.mu.Unlock()

	// 普通读（读其一）可能撞上旧副本读到 v1——这正是 read-one 的陈旧性；
	// 完整的读修复靠协调读（问全部副本、取最大版本、回写落后者）
	got, _, err := c.GetQuorum("k")
	if err == nil || got != nil {
		t.Fatalf("协调读应看到墓碑: (%s, %v)", got, err)
	}
	// 读修复把墓碑传给其他副本
	if vs := c.Versions("k"); vs["s1"] != 5 || vs["s2"] != 5 {
		t.Fatalf("墓碑未通过读修复传播: %v", vs)
	}
}

// TestPrimaryDownRejectsWrites：主挂 → 写拒绝；副本数据仍可读。
func TestPrimaryDownRejectsWrites(t *testing.T) {
	c := cluster(t, PolicyAll)
	c.Put("k", []byte("v1"))
	c.SetDown("p", true)
	if _, _, err := c.Put("k2", []byte("x")); err == nil {
		t.Fatal("primary 挂时写应被拒绝")
	}
	if got, _, err := c.Get("k"); err != nil || string(got) != "v1" {
		t.Fatalf("副本数据应可读: (%s, %v)", got, err)
	}
	c.SetDown("p", false)
}

// TestQuorumDegradedWrite：quorum 策略下，一备挂仍可写；恢复后读修复补齐。
func TestQuorumDegradedWrite(t *testing.T) {
	c := cluster(t, PolicyQuorum)
	c.SetDown("s2", true)
	v, ack, err := c.Put("k", []byte("v1"))
	if err != nil || ack != 2 {
		t.Fatalf("quorum 降级写应成功: v=%d ack=%d err=%v", v, ack, err)
	}
	// 副本恢复（数据为空 = 落后 v1）→ 读修复把它追上
	c.SetDown("s2", false)
	if _, _, err := c.Get("k"); err != nil {
		t.Fatal(err)
	}
	if vs := c.Versions("k"); vs["s2"] != 1 {
		t.Fatalf("恢复后读修复未补齐: %v", vs)
	}
}
