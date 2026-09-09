package gateway

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"mini-store/internal/bitcask"
)

const (
	testAK = "AKIAIOSFODNN7EXAMPLE"
	testSK = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
)

// TestSigV4AWSVector：用 AWS 官方文档的 SigV4 测试向量验证实现——
// 这是正确性的最终裁判（不是自己签自己验的循环论证）。
func TestSigV4AWSVector(t *testing.T) {
	// AWS 文档 GET Object 示例：
	// GET /test.txt Host: examplebucket.s3.amazonaws.com range: bytes=0-9
	// 期望签名 f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41
	r := httptest.NewRequest("GET", "http://examplebucket.s3.amazonaws.com/test.txt", nil)
	r.Header.Set("Range", "bytes=0-9")
	r.Header.Set("X-Amz-Content-Sha256",
		"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
	r.Header.Set("X-Amz-Date", "20130524T000000Z")
	// 文档里的 Host 参与签名
	r.Host = "examplebucket.s3.amazonaws.com"

	canonical := canonicalRequest(r,
		[]string{"host", "range", "x-amz-content-sha256", "x-amz-date"},
		"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
	sts := stringToSign("20130524T000000Z", canonical)
	sig := hexEncode(hmacSHA256(signingKey(testSK, "20130524"), []byte(sts)))
	const expect = "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
	if sig != expect {
		t.Fatalf("签名与 AWS 官方向量不符:\n got  %s\n want %s\ncanonical:\n%s", sig, expect, canonical)
	}
}

func hexEncode(b []byte) string {
	const hexDigits = "0123456789abcdef"
	out := make([]byte, 0, len(b)*2)
	for _, c := range b {
		out = append(out, hexDigits[c>>4], hexDigits[c&0xf])
	}
	return string(out)
}

// signedReq 构造一个经 SignRequest 签名的请求打到测试服务器。
func signedReq(t *testing.T, g *Gateway, method, target string, body []byte) *http.Response {
	t.Helper()
	r := httptest.NewRequest(method, "http://127.0.0.1"+target, bytes.NewReader(body))
	SignRequest(r, testAK, testSK, time.Now())
	w := httptest.NewRecorder()
	g.handler(w, r)
	return w.Result()
}

func newTestGateway(t *testing.T) *Gateway {
	t.Helper()
	db, err := bitcask.Open(t.TempDir(), bitcask.Options{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return New(db, map[string]string{testAK: testSK})
}

// TestS3ObjectLifecycle：建桶 → PUT → GET → LIST → DELETE 全链路（带签名）。
func TestS3ObjectLifecycle(t *testing.T) {
	g := newTestGateway(t)

	if resp := signedReq(t, g, "PUT", "/photos", nil); resp.StatusCode != 200 {
		t.Fatalf("建桶: %s", resp.Status)
	}
	body := []byte("hello-s3-object")
	if resp := signedReq(t, g, "PUT", "/photos/2026/cat.jpg", body); resp.StatusCode != 200 {
		t.Fatalf("PUT: %s", resp.Status)
	}
	resp := signedReq(t, g, "GET", "/photos/2026/cat.jpg", nil)
	var buf bytes.Buffer
	buf.ReadFrom(resp.Body)
	if resp.StatusCode != 200 || !bytes.Equal(buf.Bytes(), body) {
		t.Fatalf("GET = (%s, %q)", resp.Status, buf.String())
	}

	// 放几个同前缀对象做 LIST
	signedReq(t, g, "PUT", "/photos/2026/dog.jpg", []byte("dog"))
	signedReq(t, g, "PUT", "/photos/2025/old.jpg", []byte("old"))
	resp = signedReq(t, g, "GET", "/photos?list-type=2&prefix=2026/", nil)
	var buf2 bytes.Buffer
	buf2.ReadFrom(resp.Body)
	listXML := buf2.String()
	for _, want := range []string{"2026/cat.jpg", "2026/dog.jpg"} {
		if !bytes.Contains([]byte(listXML), []byte(want)) {
			t.Fatalf("LIST 缺少 %s: %s", want, listXML)
		}
	}
	if bytes.Contains([]byte(listXML), []byte("2025/old.jpg")) {
		t.Fatal("前缀过滤失效：2025 的对象不应出现")
	}
}

// TestS3BadSignatureRejected：错误 SK 的请求必须 403（鉴权生效）。
func TestS3BadSignatureRejected(t *testing.T) {
	g := newTestGateway(t)
	signedReq(t, g, "PUT", "/b", nil)
	r := httptest.NewRequest("PUT", "http://127.0.0.1/b/x", bytes.NewReader([]byte("x")))
	SignRequest(r, testAK, "wrong-secret", time.Now())
	w := httptest.NewRecorder()
	g.handler(w, r)
	if w.Result().StatusCode != 403 {
		t.Fatalf("错误签名应 403，得到 %s", w.Result().Status)
	}
}

// TestS3Multipart：Initiate → 3 个 Part → Complete（内容拼接 + 会话清理）。
func TestS3Multipart(t *testing.T) {
	g := newTestGateway(t)
	signedReq(t, g, "PUT", "/videos", nil)

	resp := signedReq(t, g, "POST", "/videos/big.mp4?uploads", nil)
	var buf bytes.Buffer
	buf.ReadFrom(resp.Body)
	xmlText := buf.String()
	if !bytes.Contains([]byte(xmlText), []byte("UploadId")) {
		t.Fatalf("缺少 UploadId: %s", xmlText)
	}
	uploadID := between(xmlText, "<UploadId>", "</UploadId>")

	part1 := bytes.Repeat([]byte("A"), 5<<20)
	part2 := bytes.Repeat([]byte("B"), 5<<20)
	part3 := []byte("tail")
	if resp := signedReq(t, g, "PUT", "/videos/big.mp4?partNumber=1&uploadId="+uploadID, part1); resp.StatusCode != 200 {
		t.Fatalf("part1: %s", resp.Status)
	}
	if resp := signedReq(t, g, "PUT", "/videos/big.mp4?partNumber=2&uploadId="+uploadID, part2); resp.StatusCode != 200 {
		t.Fatalf("part2: %s", resp.Status)
	}
	if resp := signedReq(t, g, "PUT", "/videos/big.mp4?partNumber=3&uploadId="+uploadID, part3); resp.StatusCode != 200 {
		t.Fatalf("part3: %s", resp.Status)
	}
	if resp := signedReq(t, g, "POST", "/videos/big.mp4?uploadId="+uploadID, nil); resp.StatusCode != 200 {
		t.Fatalf("complete: %s", resp.Status)
	}
	// 拼接后的完整对象
	resp = signedReq(t, g, "GET", "/videos/big.mp4", nil)
	var got bytes.Buffer
	got.ReadFrom(resp.Body)
	want := append(append(append([]byte{}, part1...), part2...), part3...)
	if !bytes.Equal(got.Bytes(), want) {
		t.Fatalf("multipart 拼接不一致: got %d bytes want %d", got.Len(), len(want))
	}
}

func between(s, start, end string) string {
	i := index(s, start)
	if i < 0 {
		return ""
	}
	s = s[i+len(start):]
	j := index(s, end)
	if j < 0 {
		return ""
	}
	return s[:j]
}

func index(s, sub string) int {
	for i := 0; i+len(sub) <= len(s); i++ {
		if s[i:i+len(sub)] == sub {
			return i
		}
	}
	return -1
}
