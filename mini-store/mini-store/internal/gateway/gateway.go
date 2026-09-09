// gateway.go —— mini-store 项目 20：S3 兼容网关。
//
// mini-store 从此可以用 aws cli / s3cmd / boto3 访问。实现 S3 的核心子集
// （path-style，region us-east-1）：
//
//	PUT    /{bucket}                          CreateBucket
//	PUT    /{bucket}/{key}                    PutObject
//	GET    /{bucket}/{key}                    GetObject
//	DELETE /{bucket}/{key}                    DeleteObject
//	GET    /{bucket}?list-type=2              ListObjectsV2（前缀 + 分页）
//	POST   /{bucket}/{key}?uploads            CreateMultipartUpload
//	PUT    /{bucket}/{key}?partNumber&uploadId  UploadPart
//	POST   /{bucket}/{key}?uploadId           CompleteMultipartUpload
//	DELETE /{bucket}/{key}?uploadId           AbortMultipartUpload
//
// 鉴权：每个请求验证 AWS Signature V4（sigv4.go）——AK/SK 正确且请求
// 未被篡改才放行。存储直接落 bitcask（key = bucket + "/" + key）。
package gateway

import (
	"crypto/md5"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"mini-store/internal/bitcask"
)

var bucketRe = regexp.MustCompile(`^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$`)

// Gateway 是 S3 兼容层。backed by bitcask。
type Gateway struct {
	db      *bitcask.DB
	secrets map[string]string // accessKey → secretKey
	now     func() time.Time
}

// New 建网关。
func New(db *bitcask.DB, secrets map[string]string) *Gateway {
	return &Gateway{db: db, secrets: secrets, now: time.Now}
}

// Attach 把 S3 接口挂到 mux 上（与对象 API 共存一个端口）。
func (g *Gateway) Attach(mux *http.ServeMux) {
	mux.HandleFunc("/", g.handler)
}

func (g *Gateway) secretFor(ak string) (string, bool) {
	sk, ok := g.secrets[ak]
	return sk, ok
}

// handler 统一入口：鉴权 → 路由。
func (g *Gateway) handler(w http.ResponseWriter, r *http.Request) {
	// 鉴权：body 哈希必须与声明的 x-amz-content-sha256 一致（防篡改）
	var payloadHash string
	if r.Body != nil {
		body, _ := io.ReadAll(r.Body)
		r.Body = io.NopCloser(strings.NewReader(string(body)))
		payloadHash = sha256hex(body)
	} else {
		payloadHash = sha256hex(nil)
	}
	if declared := r.Header.Get("X-Amz-Content-Sha256"); declared != "" && declared != payloadHash {
		s3Error(w, "XAmzContentSHA256Mismatch", "请求体与 content-sha256 不符", 400)
		return
	}
	sk, ok := g.secretFor(accessKeyOf(r))
	if !ok {
		s3Error(w, "InvalidAccessKeyId", "非法 AccessKey", 403)
		return
	}
	if err := Verify(r, payloadHash, sk); err != nil {
		s3Error(w, "SignatureDoesNotMatch", err.Error(), 403)
		return
	}

	// 路由：path-style /{bucket}[/{key}]
	path := strings.TrimPrefix(r.URL.EscapedPath(), "/")
	bucket, objKey := splitPath(path)
	if bucket == "" {
		s3Error(w, "InvalidRequest", "缺少 bucket", 400)
		return
	}
	q := r.URL.Query()

	switch {
	case objKey == "" && r.Method == http.MethodPut:
		g.createBucket(w, bucket)
	case objKey == "" && r.Method == http.MethodGet:
		g.listObjects(w, bucket, q)
	case objKey != "" && q.Get("uploadId") != "" && r.Method == http.MethodDelete:
		g.abortMultipart(w, bucket, objKey, q.Get("uploadId"))
	case objKey != "" && q.Get("uploadId") != "" && r.Method == http.MethodPost:
		g.completeMultipart(w, bucket, objKey, q.Get("uploadId"))
	case objKey != "" && q.Get("uploadId") != "" && q.Get("partNumber") != "" && r.Method == http.MethodPut:
		g.uploadPart(w, bucket, objKey, q.Get("uploadId"), q.Get("partNumber"), r)
	case objKey != "" && hasQuery(q, "uploads") && r.Method == http.MethodPost:
		g.initiateMultipart(w, bucket, objKey)
	case objKey != "" && r.Method == http.MethodPut:
		g.putObject(w, bucket, objKey, r)
	case objKey != "" && r.Method == http.MethodHead:
		g.headObject(w, bucket, objKey)
	case objKey != "" && r.Method == http.MethodGet:
		g.getObject(w, r, bucket, objKey)
	case objKey != "" && r.Method == http.MethodDelete:
		g.deleteObject(w, bucket, objKey)
	default:
		s3Error(w, "MethodNotAllowed", "方法不支持", 405)
	}
}

// hasQuery 判断无值参数（如 ?uploads）是否存在。
func hasQuery(q url.Values, key string) bool {
	_, ok := q[key]
	return ok
}

func accessKeyOf(r *http.Request) string {
	auth := r.Header.Get("Authorization")
	for _, part := range strings.Split(auth, ",") {
		if strings.HasPrefix(part, "AWS4-HMAC-SHA256 Credential=") {
			cred := strings.TrimPrefix(part, "AWS4-HMAC-SHA256 Credential=")
			return strings.Split(strings.TrimSpace(cred), "/")[0]
		}
	}
	return ""
}

func splitPath(p string) (bucket, key string) {
	if i := strings.Index(p, "/"); i >= 0 {
		unescape := func(s string) string {
			u, err := url.PathUnescape(s)
			if err != nil {
				return s
			}
			return u
		}
		return unescape(p[:i]), unescape(p[i+1:])
	}
	return p, ""
}

// ---- 对象与桶 ----

func (g *Gateway) createBucket(w http.ResponseWriter, bucket string) {
	if !bucketRe.MatchString(bucket) {
		s3Error(w, "InvalidBucketName", "桶名非法", 400)
		return
	}
	if _, err := g.db.Get("bucket:" + bucket); err == nil {
		s3Error(w, "BucketAlreadyOwnedByYou", "桶已存在", 409)
		return
	}
	if err := g.db.Put("bucket:"+bucket, []byte(time.Now().Format(time.RFC3339))); err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	w.Header().Set("Location", "/"+bucket)
	w.WriteHeader(200)
}

type listBucketResult struct {
	XMLName               xml.Name   `xml:"ListBucketResult"`
	Name                  string     `xml:"Name"`
	Prefix                string     `xml:"Prefix"`
	KeyCount              int        `xml:"KeyCount"`
	MaxKeys               int        `xml:"MaxKeys"`
	IsTruncated           bool       `xml:"IsTruncated"`
	ContinuationToken     string     `xml:"ContinuationToken,omitempty"`
	NextContinuationToken string     `xml:"NextContinuationToken,omitempty"`
	Contents              []contents `xml:"Contents"`
}

type contents struct {
	Key          string `xml:"Key"`
	LastModified string `xml:"LastModified"`
	Size         int    `xml:"Size"`
	ETag         string `xml:"ETag"`
	StorageClass string `xml:"StorageClass"`
}

// listObjects ListObjectsV2：前缀过滤 + max-keys 分页 + continuation token。
func (g *Gateway) listObjects(w http.ResponseWriter, bucket string, q url.Values) {
	prefix := q.Get("prefix")
	maxKeys, _ := strconv.Atoi(q.Get("max-keys"))
	if maxKeys <= 0 {
		maxKeys = 1000
	}
	token := q.Get("continuation-token")

	var keys []string
	for _, k := range g.db.Keys() {
		if !strings.HasPrefix(k, bucket+"/") || strings.HasPrefix(k, "bucket:") {
			continue
		}
		obj := strings.TrimPrefix(k, bucket+"/")
		if prefix != "" && !strings.HasPrefix(obj, prefix) {
			continue
		}
		keys = append(keys, obj)
	}
	sort.Strings(keys)

	start := 0
	if token != "" {
		if last, err := url.QueryUnescape(token); err == nil {
			for i, k := range keys {
				if k > last { // token 之后的第一个
					start = i
					break
				}
			}
		}
	}
	end := start + maxKeys
	truncated := end < len(keys)
	if end > len(keys) {
		end = len(keys)
	}

	res := listBucketResult{Name: bucket, Prefix: prefix,
		KeyCount: end - start, MaxKeys: maxKeys, IsTruncated: truncated}
	if token != "" {
		res.ContinuationToken = token
	}
	for _, k := range keys[start:end] {
		v, _ := g.db.Get(bucket + "/" + k)
		res.Contents = append(res.Contents, contents{
			Key: k, LastModified: time.Now().UTC().Format(time.RFC3339),
			Size: len(v), ETag: `"` + md5hex(v) + `"`, StorageClass: "STANDARD",
		})
	}
	if truncated && end > 0 {
		res.NextContinuationToken = url.QueryEscape(keys[end-1])
	}
	w.Header().Set("Content-Type", "application/xml")
	xml.NewEncoder(w).Encode(res)
}

func first8(b []byte) []byte {
	if len(b) > 8 {
		return b[:8]
	}
	return b
}

func (g *Gateway) putObject(w http.ResponseWriter, bucket, key string, r *http.Request) {
	if !g.bucketExists(bucket) {
		s3Error(w, "NoSuchBucket", "桶不存在", 404)
		return
	}
	body, _ := io.ReadAll(r.Body)
	fmt.Printf("[putObject] %s/%s len=%d sha-decl=%q ce=%q first8=%v\n",
		bucket, key, len(body), r.Header.Get("X-Amz-Content-Sha256"),
		r.Header.Get("Content-Encoding"), first8(body))
	if err := g.db.Put(bucket+"/"+key, body); err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	w.Header().Set("ETag", `"`+md5hex(body)+`"`)
	w.WriteHeader(200)
}

func (g *Gateway) getObject(w http.ResponseWriter, r *http.Request, bucket, key string) {
	v, err := g.db.Get(bucket + "/" + key)
	if err == bitcask.ErrNotFound {
		s3Error(w, "NoSuchKey", "对象不存在", 404)
		return
	}
	if err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	etag := `"` + md5hex(v) + `"`
	w.Header().Set("ETag", etag)

	// Range 支持（aws cli v2 用并行分段 GET 下载大对象）
	if rng := r.Header.Get("Range"); rng != "" {
		start, end, ok := parseRange(rng, int64(len(v)))
		if !ok {
			w.Header().Set("Content-Range", fmt.Sprintf("bytes */%d", len(v)))
			s3Error(w, "InvalidRange", "Range 非法", 416)
			return
		}
		w.Header().Set("Content-Range",
			fmt.Sprintf("bytes %d-%d/%d", start, end, len(v)))
		w.Header().Set("Content-Length", fmt.Sprint(end-start+1))
		w.WriteHeader(http.StatusPartialContent)
		w.Write(v[start : end+1])
		return
	}
	w.Header().Set("Content-Length", fmt.Sprint(len(v)))
	w.Write(v)
}

// parseRange 解析 "bytes=start-end" / "bytes=start-" / "bytes=-suffix"。
func parseRange(spec string, total int64) (start, end int64, ok bool) {
	spec = strings.TrimPrefix(spec, "bytes=")
	if strings.HasPrefix(spec, "-") { // 后缀式：最后 N 字节
		n, err := strconv.ParseInt(spec[1:], 10, 64)
		if err != nil || n <= 0 {
			return 0, 0, false
		}
		if n > total {
			n = total
		}
		return total - n, total - 1, true
	}
	parts := strings.SplitN(spec, "-", 2)
	start64, err1 := strconv.ParseInt(parts[0], 10, 64)
	if err1 != nil || start64 < 0 || start64 >= total {
		return 0, 0, false
	}
	if parts[1] == "" {
		return start64, total - 1, true
	}
	end64, err2 := strconv.ParseInt(parts[1], 10, 64)
	if err2 != nil || end64 < start64 {
		return 0, 0, false
	}
	if end64 >= total {
		end64 = total - 1
	}
	return start64, end64, true
}

// headObject 只回元数据（aws cli s3 cp 下载前会先 HeadObject）。
func (g *Gateway) headObject(w http.ResponseWriter, bucket, key string) {
	v, err := g.db.Get(bucket + "/" + key)
	if err == bitcask.ErrNotFound {
		s3Error(w, "NoSuchKey", "对象不存在", 404)
		return
	}
	w.Header().Set("ETag", `"`+md5hex(v)+`"`)
	w.Header().Set("Last-Modified", time.Now().UTC().Format("Mon, 02 Jan 2006 15:04:05 GMT"))
	w.Header().Set("Content-Length", fmt.Sprint(len(v)))
	w.WriteHeader(200)
}

func (g *Gateway) deleteObject(w http.ResponseWriter, bucket, key string) {
	if err := g.db.Delete(bucket + "/" + key); err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	w.WriteHeader(204)
}

func (g *Gateway) bucketExists(bucket string) bool {
	_, err := g.db.Get("bucket:" + bucket)
	return err == nil
}

// ---- Multipart ----

func (g *Gateway) initiateMultipart(w http.ResponseWriter, bucket, key string) {
	if !g.bucketExists(bucket) {
		s3Error(w, "NoSuchBucket", "桶不存在", 404)
		return
	}
	uploadID := fmt.Sprintf("mpu-%016x", time.Now().UnixNano())
	meta, _ := json.Marshal(map[string]string{"bucket": bucket, "key": key})
	if err := g.db.Put("mpu:"+uploadID+":meta", meta); err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	w.Header().Set("Content-Type", "application/xml")
	fmt.Fprintf(w, `<InitiateMultipartUploadResult><Bucket>%s</Bucket><Key>%s</Key><UploadId>%s</UploadId></InitiateMultipartUploadResult>`,
		bucket, key, uploadID)
}

func (g *Gateway) uploadPart(w http.ResponseWriter, bucket, key, uploadID, partNumber string, r *http.Request) {
	if !g.mpuExists(uploadID) {
		s3Error(w, "NoSuchUpload", "上传会话不存在", 404)
		return
	}
	body, _ := io.ReadAll(r.Body)
	fmt.Printf("[uploadPart] n=%s len=%d md5=%s\n", partNumber, len(body), md5hex(body))
	if err := g.db.Put(fmt.Sprintf("mpu:%s:part%s", uploadID, partNumber), body); err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	w.Header().Set("ETag", `"`+md5hex(body)+`"`)
	w.WriteHeader(200)
}

func (g *Gateway) completeMultipart(w http.ResponseWriter, bucket, key, uploadID string) {
	if !g.mpuExists(uploadID) {
		s3Error(w, "NoSuchUpload", "上传会话不存在", 404)
		return
	}
	// 按 partNumber 顺序拼接
	var full []byte
	var etagSrc []byte
	for n := 1; ; n++ {
		part, err := g.db.Get(fmt.Sprintf("mpu:%s:part%d", uploadID, n))
		if err != nil {
			break
		}
		full = append(full, part...)
		fmt.Printf("[complete] part n=%d len=%d md5=%s\n", n, len(part), md5hex(part))
		sum := md5.Sum(part)
		etagSrc = append(etagSrc, sum[:]...)
	}
	if err := g.db.Put(bucket+"/"+key, full); err != nil {
		s3Error(w, "InternalError", err.Error(), 500)
		return
	}
	g.cleanupMPU(uploadID)
	combined := md5.Sum(etagSrc)
	w.Header().Set("Content-Type", "application/xml")
	fmt.Fprintf(w, `<CompleteMultipartUploadResult><Location>/%s/%s</Location><Bucket>%s</Bucket><Key>%s</Key><ETag>"%s-%d"</ETag></CompleteMultipartUploadResult>`,
		bucket, key, bucket, key, hex.EncodeToString(combined[:]), len(etagSrc)/16)
}

func (g *Gateway) abortMultipart(w http.ResponseWriter, bucket, key, uploadID string) {
	if !g.mpuExists(uploadID) {
		s3Error(w, "NoSuchUpload", "上传会话不存在", 404)
		return
	}
	for n := 1; ; n++ {
		if _, err := g.db.Get(fmt.Sprintf("mpu:%s:part%d", uploadID, n)); err != nil {
			break
		}
		g.db.Delete(fmt.Sprintf("mpu:%s:part%d", uploadID, n))
	}
	g.cleanupMPU(uploadID)
	w.WriteHeader(204)
}

func (g *Gateway) mpuExists(id string) bool {
	_, err := g.db.Get("mpu:" + id + ":meta")
	return err == nil
}

func (g *Gateway) cleanupMPU(id string) {
	g.db.Delete("mpu:" + id + ":meta")
}

// ---- 杂项 ----

func md5hex(b []byte) string {
	sum := md5.Sum(b)
	return hex.EncodeToString(sum[:])
}

// s3Error 输出 S3 风格的 XML 错误。
func s3Error(w http.ResponseWriter, code, message string, status int) {
	w.Header().Set("Content-Type", "application/xml")
	w.WriteHeader(status)
	xml.NewEncoder(w).Encode(struct {
		XMLName xml.Name `xml:"Error"`
		Code    string   `xml:"Code"`
		Message string   `xml:"Message"`
	}{Code: code, Message: message})
}
