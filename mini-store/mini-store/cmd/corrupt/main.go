// corrupt —— 项目 6 的损坏注入工具（模拟 bit rot）。
//
//	corrupt -dir D -offset -2          翻转最后一个数据文件倒数第 2 字节的 1 个 bit
//	corrupt -dir D -file seg-000003.wal -offset 1234   指定文件与绝对偏移
//	corrupt -dir D -random             随机挑一个文件与偏移
//
// 只翻 1 个 bit（XOR 0x08）——真实磁盘的静默损坏就是 bit 级的，
// 教学上要证明"任何一位翻转都逃不过校验"。
package main

import (
	"flag"
	"fmt"
	"math/rand"
	"os"
	"path/filepath"
	"strings"
)

func segFiles(dir string) []string {
	entries, err := os.ReadDir(dir)
	if err != nil {
		fatal(err)
	}
	var segs []string
	for _, e := range entries {
		if !e.Type().IsRegular() {
			continue
		}
		name := e.Name()
		if strings.HasPrefix(name, "seg-") && filepath.Ext(name) == ".wal" {
			info, _ := e.Info()
			if info.Size() >= 16 {
				segs = append(segs, p(dir, name))
			}
		}
	}
	return segs
}

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "错误:", err)
	os.Exit(1)
}

func p(elems ...string) string { return filepath.Join(elems...) }

func main() {
	dir := flag.String("dir", "", "bitcask 数据目录")
	file := flag.String("file", "", "目标段文件名（默认最后一个）")
	offset := flag.Int64("offset", -2, "翻转偏移（负数 = 距文件尾）")
	random := flag.Bool("random", false, "随机选择文件与偏移")
	flag.Parse()
	if *dir == "" {
		fatal(fmt.Errorf("必须指定 -dir"))
	}

	segs := segFiles(*dir)
	if len(segs) == 0 {
		fatal(fmt.Errorf("目录里没有可注入的段文件"))
	}
	target := segs[len(segs)-1]
	if *file != "" {
		target = p(*dir, *file)
	}
	if *random {
		target = segs[rand.Intn(len(segs))]
	}

	info, err := os.Stat(target)
	if err != nil {
		fatal(err)
	}
	off := *offset
	if off < 0 {
		off = info.Size() + off
	}
	if off < 0 || off >= info.Size() {
		fatal(fmt.Errorf("偏移 %d 超出 %s（大小 %d）", off, filepath.Base(target), info.Size()))
	}

	f, err := os.OpenFile(target, os.O_RDWR, 0)
	if err != nil {
		fatal(err)
	}
	defer f.Close()
	buf := []byte{0}
	if _, err := f.ReadAt(buf, off); err != nil {
		fatal(err)
	}
	buf[0] ^= 0x08 // 只翻 1 个 bit
	if _, err := f.WriteAt(buf, off); err != nil {
		fatal(err)
	}
	fmt.Printf("FLIPPED: %s 偏移 %d 的 1 个 bit 已翻转（bit rot 注入完成）\n",
		filepath.Base(target), off)
}
