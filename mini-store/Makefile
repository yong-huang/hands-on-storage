# mini-store v1.0 一键交付
#   make up    构建并启动（docker-compose：3 Meta + 3 Chunk + Dashboard）
#   make test  端到端验收套件
#   make down  停止并清理
#   make local 单机多进程本地起一套（无 docker）
#   make bench 性能基准
#   make test-go 全量 Go 测试
up:
	cd deploy && docker compose up -d --build
	@sleep 5

test:
	cd test/acceptance && go build -o /tmp/acceptance . && /tmp/acceptance -chunk 127.0.0.1:9101,127.0.0.1:9102,127.0.0.1:9103

down:
	cd deploy && docker compose down -v

local:
	bash labs/10_chunk_cluster/chunk.sh apply
	@echo "集群已就绪：127.0.0.1:19201-03（可用 labs/25_drill 做演练）"

bench:
	cd mini-store && go run ./cmd/bench -values 4096,1048576 -concs 1,8 -ops 2000

test-go:
	cd mini-store && go test -timeout 300s ./...
