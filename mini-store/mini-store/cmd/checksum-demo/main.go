// checksum-demo —— 项目 6 实验台：受保护存储的写 / 巡检 / 读验证。
//
//	checksum-demo write -dir D -n 500      写 500 个对象（每对象自动带块校验清单）
//	checksum-demo scrub -dir D             全量巡检，输出损坏清单（退出码 = 损坏数>0）
//	checksum-demo verify -dir D -n 500     读回全部并校验
package main

import (
	"flag"
	"fmt"
	"os"
	"strings"
	"time"

	"mini-store/internal/bitcask"
	"mini-store/internal/checksum"
)

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "错误:", err)
	os.Exit(1)
}

func open(dir string) (*checksum.ProtectedStore, *bitcask.DB) {
	db, err := bitcask.Open(dir, bitcask.Options{})
	if err != nil {
		fatal(err)
	}
	return checksum.New(db), db
}

func main() {
	flag.Parse()
	args := flag.Args()
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "用法: checksum-demo write|scrub|verify -dir D [-n N]")
		os.Exit(2)
	}
	fs := flag.NewFlagSet(args[0], flag.ExitOnError)
	dir := fs.String("dir", "", "数据目录")
	n := fs.Int("n", 500, "对象数")
	fs.Parse(args[1:])
	if *dir == "" {
		fatal(fmt.Errorf("必须指定 -dir"))
	}

	store, db := open(*dir)
	defer db.Close()

	switch args[0] {
	case "write":
		t0 := time.Now()
		for i := 0; i < *n; i++ {
			v := []byte(fmt.Sprintf("payload-%05d-%s", i, strings.Repeat("x", 9000))) // 每个约 9KB，跨 3 块
			if err := store.Put(fmt.Sprintf("obj-%05d", i), v); err != nil {
				fatal(err)
			}
		}
		fmt.Printf("WRITTEN %d 个对象（含校验清单）/ 耗时 %s\n", *n, time.Since(t0).Round(time.Millisecond))

	case "scrub":
		t0 := time.Now()
		issues, err := store.Scrub()
		if err != nil {
			fatal(err)
		}
		fmt.Printf("SCRUB %d 个对象 / 损坏 %d / 耗时 %s\n", *n, len(issues), time.Since(t0).Round(time.Millisecond))
		for _, is := range issues {
			fmt.Println("  坏:", is)
		}
		if len(issues) > 0 {
			os.Exit(1) // 巡检发现损坏：非零退出，好让脚本断言
		}

	case "verify":
		bad := 0
		for i := 0; i < *n; i++ {
			if _, err := store.Get(fmt.Sprintf("obj-%05d", i)); err != nil {
				bad++
				fmt.Printf("  坏: obj-%05d: %v\n", i, err)
			}
		}
		fmt.Printf("VERIFY %d 个对象 / 损坏 %d\n", *n, bad)
		if bad > 0 {
			os.Exit(1)
		}

	default:
		fatal(fmt.Errorf("未知子命令 %q", args[0]))
	}
}
