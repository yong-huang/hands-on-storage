// 租约与 Fencing —— 项目 14：防脑裂。
//
// 脑裂场景：leader A 因 GC 停顿/网络分区没能续租，集群选出新 leader B；
// A 恢复后**自以为**还是 leader 继续发写。没有 fencing，两份写都会被接受。
//
// 防线是单调 epoch（fencing token）：
//   - 租约由元数据侧统一发放，每次发放 epoch +1（全局单调，只增不减）；
//   - 所有写命令必须携带当前 epoch；
//   - 状态机（Model）拒绝 epoch < 已见最大 epoch 的命令——
//     落后 leader 的写在这里被挡下，且判定规则随 Raft 复制到所有节点，
//     三个元数据节点、全部 ChunkServer 用同一条防线。
package meta

import (
	"errors"
	"sync"
	"time"
)

// ErrLeaseHeld 租约仍被他人持有；ErrLeaseExpired 租约已过期。
var (
	ErrLeaseHeld    = errors.New("meta: 租约仍被持有")
	ErrLeaseExpired = errors.New("meta: 租约已过期")
	ErrStaleEpoch   = errors.New("meta: 过期 epoch 的写被拒绝（fencing）")
)

// Lease 是一条发放中的租约。
type Lease struct {
	Holder  string    `json:"holder"`
	Epoch   uint64    `json:"epoch"`
	Expires time.Time `json:"expires"`
}

// LeaseManager 租约的发放与校验（单点视角；集群权威由 Raft 复制保证）。
type LeaseManager struct {
	mu   sync.Mutex
	now  func() time.Time
	cur  Lease
	next uint64
}

// NewLeaseManager 建租约管理器。
func NewLeaseManager() *LeaseManager {
	return &LeaseManager{now: time.Now}
}

// Grant 发放租约：前任租约有效期内（且不是续租）拒绝；每次发放 epoch +1。
func (l *LeaseManager) Grant(holder string, ttl time.Duration) (Lease, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.cur.Holder != "" && l.cur.Holder != holder && l.now().Before(l.cur.Expires) {
		return Lease{}, ErrLeaseHeld
	}
	l.next++
	l.cur = Lease{Holder: holder, Epoch: l.next, Expires: l.now().Add(ttl)}
	return l.cur, nil
}

// Renew 续租：只有持有者本人、且租约未过期才能续。
func (l *LeaseManager) Renew(holder string, ttl time.Duration) (Lease, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.cur.Holder != holder {
		return Lease{}, ErrLeaseHeld
	}
	if l.now().After(l.cur.Expires) {
		return Lease{}, ErrLeaseExpired
	}
	l.cur.Expires = l.now().Add(ttl)
	return l.cur, nil
}

// Check 校验持有者当前是否在租约内（A 类"自以为在任"的第一道自查）。
func (l *LeaseManager) Check(holder string) (Lease, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.cur.Holder != holder || l.now().After(l.cur.Expires) {
		return Lease{}, ErrLeaseExpired
	}
	return l.cur, nil
}

// Current 当前租约（观察用）。
func (l *LeaseManager) Current() Lease {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.cur
}

// SetNow 注入时钟（测试过期场景用）。
func (l *LeaseManager) SetNow(f func() time.Time) { l.now = f }

// init：占位引用，确保 time 在无 LeaseManager 构建路径下仍被使用。
var _ = time.Now
