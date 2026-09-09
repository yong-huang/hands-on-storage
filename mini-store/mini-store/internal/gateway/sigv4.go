// sigv4.go —— AWS Signature V4 验证与签名。
//
// S3 兼容的门槛不是 PUT/GET，而是 aws cli 发来的每一个请求都带 SigV4 签名。
// 本文件实现：
//
//	Verify(r, secret)   —— 服务端验证请求签名（防篡改 + 鉴权）
//	SignRequest(r, ...) —— 客户端签名（mini-store 自家 SDK / 测试用）
//
// 实现的正确性由 AWS 官方文档的测试向量背书（TestSigV4AWSVector）。
package gateway

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"os"
	"sort"
	"strings"
	"time"
)

const sigRegion = "us-east-1"

func hmacSHA256(key, data []byte) []byte {
	h := hmac.New(sha256.New, key)
	h.Write(data)
	return h.Sum(nil)
}

func sha256hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// signedRequest 是解析后的 Authorization 头。
type signedRequest struct {
	accessKey     string
	signedHeaders []string
	signature     string
	amzDate       string
}

// parseAuthorization 解析 Authorization 头（amzDate 由调用方从请求头取）。
func parseAuthorization(h, amzDate string) (signedRequest, error) {
	var sr signedRequest
	if !strings.HasPrefix(h, "AWS4-HMAC-SHA256 ") {
		return sr, fmt.Errorf("sigv4: 不支持的鉴权方案")
	}
	for _, part := range strings.Split(strings.TrimPrefix(h, "AWS4-HMAC-SHA256 "), ",") {
		kv := strings.SplitN(strings.TrimSpace(part), "=", 2)
		if len(kv) != 2 {
			return sr, fmt.Errorf("sigv4: 鉴权头格式非法")
		}
		switch kv[0] {
		case "Credential":
			// AK/date/region/service/aws4_request
			fields := strings.Split(kv[1], "/")
			if len(fields) != 5 {
				return sr, fmt.Errorf("sigv4: Credential 非法")
			}
			sr.accessKey = fields[0]
		case "SignedHeaders":
			sr.signedHeaders = strings.Split(kv[1], ";")
		case "Signature":
			sr.signature = kv[1]
		}
	}
	if sr.accessKey == "" || len(sr.signedHeaders) == 0 || sr.signature == "" {
		return sr, fmt.Errorf("sigv4: 鉴权头缺少必要字段")
	}
	if amzDate == "" {
		return sr, fmt.Errorf("sigv4: 缺少 X-Amz-Date")
	}
	sr.amzDate = amzDate
	return sr, nil
}

// canonicalRequest 构造规范请求（SigV4 的核心：每个字节都要有规矩）。
func canonicalRequest(r *http.Request, signedHeaders []string, payloadHash string) string {
	var b strings.Builder
	b.WriteString(r.Method)
	b.WriteString("\n")
	b.WriteString(canonicalURI(r))
	b.WriteString("\n")
	b.WriteString(canonicalQuery(r))
	b.WriteString("\n")
	for _, h := range signedHeaders {
		values := headerValues(r, h)
		b.WriteString(h)
		b.WriteString(":")
		b.WriteString(strings.Join(values, ","))
		b.WriteString("\n")
	}
	b.WriteString("\n")
	b.WriteString(strings.Join(signedHeaders, ";"))
	b.WriteString("\n")
	b.WriteString(payloadHash)
	return b.String()
}

// canonicalURI 用转义后的路径（必须与服务端逐字节一致，不能解码再编码）。
func canonicalURI(r *http.Request) string {
	uri := r.URL.EscapedPath()
	if uri == "" {
		uri = "/"
	}
	return uri
}

func canonicalQuery(r *http.Request) string {
	// AWS 规范：参数按键排序、RFC3986 编码后拼接（与服务端收到的顺序无关）
	q := r.URL.Query()
	if len(q) == 0 {
		return ""
	}
	return q.Encode()
}

func headerValues(r *http.Request, name string) []string {
	var out []string
	switch name {
	case "host":
		out = append(out, r.Host)
	default:
		for _, v := range r.Header.Values(http.CanonicalHeaderKey(name)) {
			out = append(out, strings.Join(strings.Fields(v), " ")) // 连续空格折叠
		}
	}
	sort.Strings(out)
	return out
}

func stringToSign(amzDate, canonical string) string {
	return strings.Join([]string{
		"AWS4-HMAC-SHA256",
		amzDate,
		scope(amzDate),
		sha256hex([]byte(canonical)),
	}, "\n")
}

func scope(amzDate string) string {
	if len(amzDate) < 8 {
		return amzDate + "/" + sigRegion + "/s3/aws4_request"
	}
	return amzDate[:8] + "/" + sigRegion + "/s3/aws4_request"
}

func signingKey(secret, date string) []byte {
	k := hmacSHA256([]byte("AWS4"+secret), []byte(date))
	k = hmacSHA256(k, []byte(sigRegion))
	k = hmacSHA256(k, []byte("s3"))
	return hmacSHA256(k, []byte("aws4_request"))
}

// Verify 验证请求签名。secrets 是 AK → SK 表。payloadHash 为请求体的
// x-amz-content-sha256（服务端已校验过它等于 body 的真实哈希）。
func Verify(r *http.Request, payloadHash, secret string) error {
	sr, err := parseAuthorization(r.Header.Get("Authorization"), r.Header.Get("X-Amz-Date"))
	if err != nil {
		return err
	}
	canonical := canonicalRequest(r, sr.signedHeaders, payloadHash)
	sts := stringToSign(sr.amzDate, canonical)
	date := sr.amzDate
	if len(date) > 8 {
		date = date[:8]
	}
	expect := hex.EncodeToString(hmacSHA256(signingKey(secret, date), []byte(sts)))
	if os.Getenv("SIGV4_DEBUG") != "" {
		fmt.Printf("[sigv4] canonical:\n%s\n--- sts:\n%s\n--- expect=%s got=%s\n", canonical, sts, expect, sr.signature)
	}
	if !hmac.Equal([]byte(expect), []byte(sr.signature)) {
		return fmt.Errorf("sigv4: 签名不匹配")
	}
	return nil
}

// SignRequest 客户端签名（测试与 mini-store SDK 用）。
func SignRequest(r *http.Request, accessKey, secret string, now time.Time) {
	payloadHash := r.Header.Get("X-Amz-Content-Sha256")
	if payloadHash == "" {
		body := readAllBody(r)
		payloadHash = sha256hex(body)
		r.Header.Set("X-Amz-Content-Sha256", payloadHash)
	}
	amzDate := now.UTC().Format("20060102T150405Z")
	r.Header.Set("X-Amz-Date", amzDate)
	if r.Host == "" {
		r.Host = r.URL.Host
	}

	signed := []string{"host"}
	for h := range r.Header {
		lower := strings.ToLower(h)
		if strings.HasPrefix(lower, "x-amz-") || lower == "content-type" {
			signed = append(signed, lower)
		}
	}
	sort.Strings(signed)
	canonical := canonicalRequest(r, signed, payloadHash)
	sts := stringToSign(amzDate, canonical)
	date := amzDate[:8]
	sig := hex.EncodeToString(hmacSHA256(signingKey(secret, date), []byte(sts)))
	r.Header.Set("Authorization", fmt.Sprintf(
		"AWS4-HMAC-SHA256 Credential=%s/%s/%s/s3/aws4_request,SignedHeaders=%s,Signature=%s",
		accessKey, date, sigRegion, strings.Join(signed, ";"), sig))
}

func readAllBody(r *http.Request) []byte {
	if r.Body == nil {
		return nil
	}
	var buf []byte
	tmp := make([]byte, 32<<10)
	for {
		n, err := r.Body.Read(tmp)
		buf = append(buf, tmp[:n]...)
		if err != nil {
			break
		}
	}
	r.Body = io.NopCloser(strings.NewReader(string(buf)))
	return buf
}
