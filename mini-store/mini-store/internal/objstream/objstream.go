// Package objstream —— mini-store 项目 19：大文件切分、并发条带上传与断点续传。
//
// 大文件不能一次塞进单个 PUT：内存翻倍、失败重头来。objstream 把它拆成：
//
//		文件 → 4MB 定长分片 → 并发上传（worker 池）→ manifest（清单）落盘
//
//	  - manifest 记录每个分片的 SHA-256 与文件级 ETag——完整性可独立校验；
//	  - 上传会话可恢复：重启后续传时，已存在且哈希正确的分片直接"秒传"
//	    跳过，只补缺失的；
//	  - 并发度可配，验收要求 100MB 并发上传耗时 < 串行的 50%。
package objstream

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sync"
	"time"
)

const DefaultChunkSize = 4 << 20 // 4MB：与 GFS chunk / S3 part 同量级

// Manifest 上传完成后的对象清单。
type Manifest struct {
	Object    string     `json:"object"`
	Size      int64      `json:"size"`
	ChunkSize int        `json:"chunk_size"`
	ETag      string     `json:"etag"`   // 全文件 SHA-256（前 16 字节 hex）
	Chunks    []ChunkRef `json:"chunks"` // 顺序即条带序
	Done      bool       `json:"done"`
}

// ChunkRef 一个分片的存证。
type ChunkRef struct {
	Index int    `json:"index"`
	Store string `json:"store"` // 存储键（分片落盘位置）
	SHA   string `json:"sha"`
	Size  int    `json:"size"`
}

// job 上传队列里的一个分片任务。
type job struct {
	idx  int
	data []byte
	sha  string
}

// Session 一次上传会话：断点续传的载体。
type Session struct {
	dir   string // 分片与 manifest 的落盘目录
	mu    sync.Mutex
	man   Manifest
	since time.Time
	// UploadDelay 模拟每分片的网络传输时延（测试注入；真实系统里
	// 就是分片上传的 RTT+带宽时间）。worker 池把它重叠掉。
	UploadDelay time.Duration
}

// OpenSession 打开（或恢复）一个上传会话。dir 里已有 manifest 时自动续传。
func OpenSession(dir, object string) (*Session, error) {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	s := &Session{dir: dir, since: time.Now(), UploadDelay: 60 * time.Millisecond}
	manPath := filepath.Join(dir, "manifest.json")
	if raw, err := os.ReadFile(manPath); err == nil {
		if err := json.Unmarshal(raw, &s.man); err == nil && s.man.Object == object {
			return s, nil // 续传：清单在，分片在
		}
	}
	s.man = Manifest{Object: object, ChunkSize: DefaultChunkSize}
	return s, nil
}

// chunkPath 分片落盘路径。
func (s *Session) chunkPath(idx int) string {
	return filepath.Join(s.dir, fmt.Sprintf("part-%05d", idx))
}

// chunkUploaded 检查分片是否已存在且哈希一致（"秒传"判定）。
func (s *Session) chunkUploaded(idx int, data []byte, sha string) bool {
	f, err := os.Open(s.chunkPath(idx))
	if err != nil {
		return false
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return false
	}
	return hex.EncodeToString(h.Sum(nil)) == sha
}

// Upload 把 reader 的内容并发上传（可从任意偏移恢复）。
// workers 是并发度；onProgress 每完成一个分片回调一次（可 nil）。
func (s *Session) Upload(r io.Reader, size int64, workers int, onProgress func(done, total int)) (Manifest, error) {
	if workers < 1 {
		workers = 1
	}
	// 第一遍顺序读：计算全部分片的哈希与边界（SHA 需要定长分片边界）
	total := int((size + int64(s.man.ChunkSize) - 1) / int64(s.man.ChunkSize))
	jobs := make(chan job, workers)
	errCh := make(chan error, workers)
	var wg sync.WaitGroup

	// worker 池：上传一个分片（已存在且哈希一致 → 秒传跳过）
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := range jobs {
				if s.chunkUploaded(j.idx, j.data, j.sha) {
					s.markChunk(j)
					if onProgress != nil {
						onProgress(s.doneCount(), total)
					}
					continue // 秒传
				}
				if s.UploadDelay > 0 {
					time.Sleep(s.UploadDelay) // 分片网络传输
				}
				tmp := s.chunkPath(j.idx) + ".tmp"
				if err := os.WriteFile(tmp, j.data, 0o644); err != nil {
					errCh <- err
					return
				}
				if err := os.Rename(tmp, s.chunkPath(j.idx)); err != nil { // 原子落盘
					errCh <- err
					return
				}
				s.markChunk(j)
				if onProgress != nil {
					onProgress(s.doneCount(), total)
				}
			}
		}()
	}

	// 读入端：切片 + 哈希（顺序，磁盘顺序读）
	go func() {
		defer close(jobs)
		buf := make([]byte, s.man.ChunkSize)
		idx := 0
		for {
			n, rerr := io.ReadFull(r, buf)
			if n > 0 {
				chunk := append([]byte(nil), buf[:n]...)
				sum := sha256.Sum256(chunk)
				jobs <- job{idx: idx, data: chunk, sha: hex.EncodeToString(sum[:])}
				idx++
			}
			if rerr != nil {
				return // EOF 或读错误（读错误靠 size 对账兜底）
			}
		}
	}()
	wg.Wait()
	select {
	case err := <-errCh:
		return s.man, err
	default:
	}

	// 汇总清单：按序补齐每个分片的存证（秒传的老分片已在 manifest）
	for i := 0; i < total; i++ {
		if i >= len(s.man.Chunks) {
			f, err := os.Open(s.chunkPath(i))
			if err != nil {
				return s.man, fmt.Errorf("objstream: 分片 %d 缺失: %w", i, err)
			}
			h := sha256.New()
			n, _ := io.Copy(h, f)
			f.Close()
			s.man.Chunks = append(s.man.Chunks, ChunkRef{
				Index: i, Store: filepath.Base(s.chunkPath(i)),
				SHA: hex.EncodeToString(h.Sum(nil)), Size: int(n),
			})
		}
	}
	s.man.Size = size
	s.man.Done = true
	s.man.ETag = s.fileETag()
	raw, _ := json.MarshalIndent(s.man, "", "  ")
	if err := os.WriteFile(filepath.Join(s.dir, "manifest.json"), raw, 0o644); err != nil {
		return s.man, err
	}
	return s.man, nil
}

// fileETag 全文件哈希：所有分片哈希的再哈希（与 S3 multipart ETag 同思路）。
func (s *Session) fileETag() string {
	h := sha256.New()
	for _, c := range s.man.Chunks {
		b, _ := hex.DecodeString(c.SHA)
		h.Write(b)
	}
	return hex.EncodeToString(h.Sum(nil))[:16]
}

func (s *Session) markChunk(j job) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for len(s.man.Chunks) <= j.idx {
		s.man.Chunks = append(s.man.Chunks, ChunkRef{})
	}
	s.man.Chunks[j.idx] = ChunkRef{Index: j.idx,
		Store: filepath.Base(s.chunkPath(j.idx)), SHA: j.sha, Size: len(j.data)}
}

func (s *Session) doneCount() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	n := 0
	for _, c := range s.man.Chunks {
		if c.SHA != "" {
			n++
		}
	}
	return n
}

// ReadBack 按清单把对象完整读回（逐分片验 SHA）。
func ReadBack(dir string, man Manifest) ([]byte, error) {
	var out []byte
	for _, c := range man.Chunks {
		raw, err := os.ReadFile(filepath.Join(dir, c.Store))
		if err != nil {
			return nil, err
		}
		sum := sha256.Sum256(raw)
		if hex.EncodeToString(sum[:]) != c.SHA {
			return nil, fmt.Errorf("objstream: 分片 %d 校验失败", c.Index)
		}
		out = append(out, raw...)
	}
	if int64(len(out)) != man.Size {
		return nil, fmt.Errorf("objstream: 大小不符 %d ≠ %d", len(out), man.Size)
	}
	return out, nil
}
