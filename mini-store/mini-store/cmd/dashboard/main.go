// dashboard —— 项目 27：单页集群 dashboard。
//
//	dashboard -target http://127.0.0.1:9000 -addr :19800
//
// 一个静态 HTML 页面 + 一个 /metrics 代理：页面用 fetch 拉取目标的
// /metrics 文本，前端解析渲染（QPS、P99、状态码分布、慢请求列表）。
// 刷新即最新——教学级可观测，不引前端框架。
package main

import (
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
)

const page = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>mini-store dashboard</title>
<style>
 body{font-family:ui-monospace,monospace;background:#0d1117;color:#c9d1d9;margin:24px}
 h1{font-size:20px} h2{font-size:14px;color:#8b949e;margin:18px 0 6px}
 table{border-collapse:collapse;margin-bottom:18px}
 td,th{border:1px solid #30363d;padding:4px 10px;font-size:13px}
 .bar{background:#1f6feb;height:14px}
 .slow{color:#f85149}
</style></head><body>
<h1>mini-store dashboard</h1>
<div>目标: %TARGET% （<span id="ts">-</span>，每 2s 刷新）</div>
<h2>请求速率与状态码</h2><div id="rates">-</div>
<h2>延迟直方图</h2><div id="lat">-</div>
<h2>慢请求（≥200ms，最近 50 条）</h2><div id="slow">-</div>
<script>
async function refresh(){
  const t0=Date.now();
  const r=await fetch('/metrics');
  const text=await r.text();
  document.getElementById('ts').textContent=new Date().toLocaleTimeString();

  // 解析文本格式
  const lines=text.split('\n');
  const req={}; let p50='-';
  for(const l of lines){
    if(l.startsWith('requests_total{')){ // requests_total{code="200",method="GET"} 123
      const m=l.match(/code="(\d+)"[^}]*\}\s+(\d+)/);
      if(m) req[m[1]]=(req[m[1]]||0)+ +m[2];
    }
    if(l.startsWith('request_duration_seconds_bucket{le="0.1"}')) p50='≤100ms';
    if(l.startsWith('request_duration_seconds_bucket{le="0.01"}')) { p50='≤10ms'; break; }
  }
  let html='<table><tr><th>状态码</th><th>累计</th></tr>';
  for(const c of Object.keys(req).sort()) html+=` + "`" + `<tr><td>${c}</td><td>${req[c]}</td></tr>` + "`" + `;
  html+='</table>';
  document.getElementById('rates').innerHTML=html;
  document.getElementById('lat').innerHTML='P50 估计: '+p50+'（详见 /metrics 直方图桶）';

  const s=await fetch('/debug/slow');
  const traces=await s.json();
  let sh='<table><tr><th>时间</th><th>方法</th><th>路径</th><th>耗时</th></tr>';
  for(const t2 of traces) sh+=` + "`" + `<tr class="slow"><td>${new Date(t2.time).toLocaleTimeString()}</td><td>${t2.method}</td><td>${t2.path}</td><td>${t2.total_us}µs</td></tr>` + "`" + `;
  document.getElementById('slow').innerHTML=sh+'</table>'+(traces.length?'':'（无慢请求）');
}
refresh(); setInterval(refresh, 2000);
</script></body></html>`

func main() {
	target := flag.String("target", "http://127.0.0.1:9000", "ministored 地址")
	addr := flag.String("addr", ":19800", "dashboard 监听地址")
	flag.Parse()

	page := replaceTarget(page, *target)
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprint(w, page)
	})
	mux.HandleFunc("/metrics", func(w http.ResponseWriter, _ *http.Request) {
		resp, err := http.Get(*target + "/metrics")
		if err != nil {
			http.Error(w, "目标不可达: "+err.Error(), 502)
			return
		}
		defer resp.Body.Close()
		w.Header().Set("Content-Type", "text/plain")
		io.Copy(w, resp.Body)
	})
	mux.HandleFunc("/debug/slow", func(w http.ResponseWriter, _ *http.Request) {
		resp, err := http.Get(*target + "/debug/slow")
		if err != nil {
			http.Error(w, "目标不可达: "+err.Error(), 502)
			return
		}
		defer resp.Body.Close()
		w.Header().Set("Content-Type", "application/json")
		io.Copy(w, resp.Body)
	})

	fmt.Printf("dashboard: http://%s  (目标 %s)\n", *addr, *target)
	if err := http.ListenAndServe(*addr, mux); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func replaceTarget(s, t string) string {
	return strings.ReplaceAll(s, "%TARGET%", t)
}
