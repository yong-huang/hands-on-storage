//go:build linux

package main

import "syscall"

// Linux 上 fdatasync 只强制刷文件数据、尽量跳过元数据（mtime/size 未变时），
// 比完整 fsync 少一次元数据落盘，数据库类负载常选它。
func fdatasyncFile(f *os.File) error { return syscall.Fdatasync(int(f.Fd())) }
