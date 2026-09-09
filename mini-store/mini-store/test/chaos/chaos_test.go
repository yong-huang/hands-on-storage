package chaos

import (
	"bytes"
	"fmt"
	"io"
	"net"
	"sync"
	"testing"
	"time"
)

// TestProxyRoundtripAndCut：代理正常转发；Cut 后连接立即失败；Heal 后恢复。
func TestProxyRoundtripAndCut(t *testing.T) {
	// 后端：简单 echo 服务
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func(c net.Conn) {
				io.Copy(c, c)
				c.Close()
			}(c)
		}
	}()

	proxy, err := NewProxy("127.0.0.1:0", ln.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer proxy.Close()

	talk := func() error {
		c, err := net.DialTimeout("tcp", proxy.Addr(), time.Second)
		if err != nil {
			return err
		}
		defer c.Close()
		c.SetDeadline(time.Now().Add(2 * time.Second))
		if _, err := c.Write([]byte("ping")); err != nil {
			return err
		}
		buf := make([]byte, 4)
		if _, err := io.ReadFull(c, buf); err != nil {
			return err
		}
		if !bytes.Equal(buf, []byte("ping")) {
			return fmt.Errorf("echo 不符")
		}
		return nil
	}

	if err := talk(); err != nil {
		t.Fatalf("Cut 前应正常: %v", err)
	}
	proxy.Cut()
	if err := talk(); err == nil {
		t.Fatal("Cut 后连接应失败")
	}
	proxy.Heal()
	if err := talk(); err != nil {
		t.Fatalf("Heal 后应恢复: %v", err)
	}
}

// TestSlowDelay：慢盘注入——后端收满 4096 字节的时刻因注入延迟明显后移。
func TestSlowDelay(t *testing.T) {
	// 后端：收满 4096 字节后回一个 "ok"
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func(c net.Conn) {
				buf := make([]byte, 4096)
				io.ReadFull(c, buf)
				c.Write([]byte("ok"))
				c.Close()
			}(c)
		}
	}()
	proxy, _ := NewProxy("127.0.0.1:0", ln.Addr().String())
	defer proxy.Close()
	proxy.SetDelay(100 * time.Millisecond) // 代理每转发块注入 100ms

	start := time.Now()
	c, _ := net.Dial("tcp", proxy.Addr())
	defer c.Close()
	c.SetDeadline(time.Now().Add(3 * time.Second))
	c.Write(make([]byte, 4096))
	buf := make([]byte, 2)
	io.ReadFull(c, buf) // 等 backend 的 ack（= 数据经代理延迟后到达后端）
	el := time.Since(start)
	if el < 100*time.Millisecond {
		t.Fatalf("慢盘注入未生效: %v", el)
	}
	t.Logf("4KB 经注入 100ms 的代理后 ack 耗时 %v", el)
}

// TestScheduleReproducible：同种子 → 同故障序列；不同种子 → 不同。
func TestScheduleReproducible(t *testing.T) {
	actions := []string{"kill-node1", "kill-node2", "kill-node3", "partition", "slow-disk"}
	run := func(seed int64) (string, []string) {
		s := NewSchedule(seed)
		var seq []string
		for i := 0; i < 20; i++ {
			seq = append(seq, s.Pick(actions))
		}
		return s.SequenceHash(), seq
	}
	h1, seq1 := run(42)
	h2, seq2 := run(42)
	h3, _ := run(43)
	if fmt.Sprint(seq1) != fmt.Sprint(seq2) || h1 != h2 {
		t.Fatal("同种子应重放同序列")
	}
	if h1 == h3 {
		t.Fatal("不同种子不应得到同序列")
	}
	t.Logf("种子 42 序列指纹 %s，前 5 步: %v", h1, seq1[:5])
}

// TestVerifierZeroFalsePositive：校验器只对确认过的写负责——
// 未确认的 key 缺失不算丢失（0 误报）。
func TestVerifierZeroFalsePositive(t *testing.T) {
	v := NewVerifier()
	v.Ack("k1", "v1")
	v.Ack("k2", "v2")
	v.Deleted("k2")
	// 数据面：k1 完好；k3 从未写过（不应被报告）
	lost := v.Lost(func(key string) (string, bool) {
		data := map[string]string{"k1": "v1"}
		g, ok := data[key]
		return g, ok
	})
	if len(lost) != 0 {
		t.Fatalf("0 误报被破坏: %v", lost)
	}
	// k1 内容被破坏 → 必须报告
	lost = v.Lost(func(key string) (string, bool) {
		data := map[string]string{"k1": "CORRUPTED"}
		g, ok := data[key]
		return g, ok
	})
	if len(lost) != 1 || lost[0] != "k1" {
		t.Fatalf("内容损坏必须报告: %v", lost)
	}
	if v.Size() != 1 {
		t.Fatalf("台账规模 %d ≠ 1", v.Size())
	}
}

// TestConcurrentProxy：并发连接下的代理稳定性（-race）。
func TestConcurrentProxy(t *testing.T) {
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func(c net.Conn) {
				io.Copy(c, c)
				c.Close()
			}(c)
		}
	}()
	proxy, _ := NewProxy("127.0.0.1:0", ln.Addr().String())
	defer proxy.Close()

	var wg sync.WaitGroup
	errs := make(chan error, 20)
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			c, err := net.DialTimeout("tcp", proxy.Addr(), time.Second)
			if err != nil {
				errs <- err
				return
			}
			defer c.Close()
			c.SetDeadline(time.Now().Add(2 * time.Second))
			c.Write([]byte("x"))
			buf := make([]byte, 1)
			io.ReadFull(c, buf)
		}()
	}
	wg.Wait()
	close(errs)
	for e := range errs {
		t.Error(e)
	}
}
