# mini-store 镜像：多阶段构建（构建器 + 最小运行时）
FROM golang:1.26-alpine AS builder
WORKDIR /src
COPY mini-store/go.mod mini-store/go.sum ./
RUN go mod download || true
COPY mini-store/ .
RUN CGO_ENABLED=0 go build -o /bin/ministored ./cmd/ministored \
 && CGO_ENABLED=0 go build -o /bin/raftmeta-node ./cmd/raftmeta-node \
 && CGO_ENABLED=0 go build -o /bin/dashboard ./cmd/dashboard

FROM alpine:3.19
RUN adduser -D -u 10001 ministore
COPY --from=builder /bin/ministored /bin/raftmeta-node /bin/dashboard /bin/
USER ministore
EXPOSE 9101 19501 19601 19800
ENTRYPOINT ["/bin/sh", "-c"]
