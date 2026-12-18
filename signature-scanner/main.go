// The scanner is independent of the OCR service. No inbound listener, database or Docker socket.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/spf13/viper"
)

const maxDocument = 7 << 20

type config struct {
	Enabled  bool   `mapstructure:"SIGNATURE_SCAN_ENABLED"`
	Orders   string `mapstructure:"SIGNATURE_SCAN_ORDERS"`
	CDN      string `mapstructure:"SIGNATURE_SCAN_CDN_HOST"`
	Token    string `mapstructure:"SIGNATURE_PURCHASE_SCAN_TOKEN"`
	Socket   string `mapstructure:"SIGNATURE_SCAN_SOCKET"`
	Interval int    `mapstructure:"SIGNATURE_SCAN_INTERVAL_SECONDS"`
}
type job struct {
	ID                                       int64
	Slot, Revision, Digest, MIME, URL, Lease string
}
type verdict struct {
	ID                                            int64
	Slot, Revision, Digest, Lease, Status, Engine string
}
type worker struct {
	cfg    config
	client *http.Client
}

var failed = errors.New("scanner unavailable")
var revision = regexp.MustCompile(`^[a-f0-9]{32}$`)

func (c config) valid() bool {
	t, err := hex.DecodeString(c.Token)
	u, e := url.Parse(c.Orders)
	return err == nil && len(t) == 32 && c.Token != strings.Repeat("0", 64) && e == nil && u.Scheme == "https" && u.User == nil && u.Hostname() != "" && c.Orders == "https://"+u.Host &&
		c.CDN != "" && !strings.ContainsAny(c.CDN, "/:@?# ") && c.CDN != u.Hostname() && strings.HasPrefix(c.Socket, "/") && c.Interval >= 30 && c.Interval <= 60
}

func main() {
	v := viper.New()
	v.SetConfigFile(".env")
	v.SetConfigType("env")
	var c config
	if v.ReadInConfig() != nil || v.Unmarshal(&c) != nil || !c.Enabled || !c.valid() {
		log.Print("signature scanner disabled or configuration unavailable")
		return
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	w := worker{cfg: c, client: &http.Client{Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	for ctx.Err() == nil {
		wait := time.Duration(c.Interval) * time.Second
		active, err := w.once(ctx)
		if err != nil {
			log.Print("signature scan deferred; check scanner and queue connectivity")
		} else if active {
			wait = 2 * time.Second
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(wait):
		}
	}
}

func (w worker) post(ctx context.Context, action string, payload any) (*http.Response, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return nil, failed
	}
	req, err := http.NewRequestWithContext(ctx, "POST", w.cfg.Orders+"/api/v1/internal/homelab/signature-scan/"+action, bytes.NewReader(raw))
	if err != nil {
		return nil, failed
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+w.cfg.Token)
	return w.client.Do(req)
}

func (w worker) download(ctx context.Context, j job) ([]byte, error) {
	u, err := url.Parse(j.URL)
	if err != nil || u.Scheme != "https" || u.Host != w.cfg.CDN || u.User != nil || u.Fragment != "" || !revision.MatchString(j.Revision) || u.EscapedPath() != "/onboarding/signature-purchase/quarantine/"+j.Revision || u.Query().Get("token") == "" {
		return nil, failed
	}
	expiry, err := strconv.ParseInt(u.Query().Get("expires"), 10, 64)
	if err != nil || expiry <= time.Now().Unix() || expiry > time.Now().Add(2*time.Minute).Unix() {
		return nil, failed
	}
	req, err := http.NewRequestWithContext(ctx, "GET", j.URL, nil)
	if err != nil {
		return nil, failed
	}
	req.Header.Set("Accept-Encoding", "identity")
	res, err := w.client.Do(req)
	if err != nil {
		return nil, failed
	}
	defer res.Body.Close()
	if res.StatusCode != 200 || res.ContentLength > maxDocument {
		return nil, failed
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, maxDocument+1))
	if err != nil || len(data) == 0 || len(data) > maxDocument || fmt.Sprintf("%x", sha256.Sum256(data)) != j.Digest {
		return nil, failed
	}
	return data, nil
}

func (w worker) once(parent context.Context) (bool, error) {
	ctx, cancel := context.WithTimeout(parent, 110*time.Second)
	defer cancel()
	engine, err := version(ctx, w.cfg.Socket)
	if err != nil {
		return false, failed
	}
	res, err := w.post(ctx, "claim", struct{}{})
	if err != nil {
		return false, failed
	}
	defer res.Body.Close()
	if res.StatusCode == 204 {
		return false, nil
	}
	var j job
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 8192)).Decode(&j) != nil || j.ID <= 0 || !revision.MatchString(j.Lease) {
		return false, failed
	}
	v := verdict{j.ID, j.Slot, j.Revision, j.Digest, j.Lease, "SCAN_FAILED", engine}
	data, err := w.download(ctx, j)
	if err == nil {
		// A hostile parser input must not permanently stall the only consumer.
		watchdog := time.AfterFunc(65*time.Second, func() { os.Exit(1) })
		defer watchdog.Stop()
		v.Status = scan(ctx, w.cfg.Socket, data)
		if v.Status == "CLEAN" && (http.DetectContentType(data) != j.MIME || !readableDocument(data, j.MIME)) {
			v.Status = "INVALID"
		}
		clear(data)
	}
	reply, err := w.post(ctx, "complete", v)
	if err != nil {
		return false, failed
	}
	defer reply.Body.Close()
	if reply.StatusCode != 200 || v.Status == "SCAN_FAILED" {
		return false, failed
	}
	return true, nil
}
