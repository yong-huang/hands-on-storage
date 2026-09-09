//go:build !linux

package main

import "os"

// macOS（Darwin）的 fdatasync 手册明说"等价于 fsync"——它照样刷元数据，
// 所以本机跑出来 fdatasync 与 fsync 两行几乎一样是正常现象，不是 bug。
// 另外两层诚实标注：
//  1. APFS 上真正的断电级持久需要 F_FULLFSYNC，fsync 并不等价；
//  2. 本实验看的重点是"有 sync vs 无 sync"的数量级差异。
func fdatasyncFile(f *os.File) error { return f.Sync() }
