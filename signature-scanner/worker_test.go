package main

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func fakeClam(t *testing.T, age time.Duration, response string) string {
	t.Helper()
	dir, err := os.MkdirTemp("/tmp", "clam-test-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.Remove(dir) })
	path := dir + "/socket"
	l, err := net.Listen("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { l.Close() })
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			func() {
				defer c.Close()
				c.SetDeadline(time.Now().Add(3 * time.Second))
				r := bufio.NewReader(c)
				cmd, _ := r.ReadString(0)
				switch cmd {
				case "zVERSION\x00":
					fmt.Fprintf(c, "ClamAV 1.4.4/12345/%s\x00", time.Now().UTC().Add(-age).Format(time.ANSIC))
				case "zINSTREAM\x00":
					for {
						var n uint32
						if binary.Read(r, binary.BigEndian, &n) != nil || n > 65536 {
							return
						}
						if n == 0 {
							break
						}
						if _, err := io.CopyN(io.Discard, r, int64(n)); err != nil {
							return
						}
					}
					io.WriteString(c, response)
				}
			}()
		}
	}()
	return path
}
func TestFailClosed(t *testing.T) {
	ctx := context.Background()
	if _, err := version(ctx, fakeClam(t, 73*time.Hour, "")); err == nil {
		t.Fatal("stale database")
	}
	for _, resp := range []string{"", "stream: OK", "stream: incomplete ERROR\x00", "unexpected OK\x00"} {
		if scan(ctx, fakeClam(t, 0, resp), make([]byte, 65538)) != "SCAN_FAILED" {
			t.Fatal("incomplete verdict")
		}
	}
	if scan(ctx, fakeClam(t, 0, "stream: Synthetic FOUND\x00"), testPDF()) != "INFECTED" {
		t.Fatal("detection")
	}
}
func TestJob(t *testing.T) {
	for _, want := range []string{"CLEAN", "INVALID", "SCAN_FAILED"} {
		t.Run(want, func(t *testing.T) {
			data := testPDF()
			if want == "INVALID" {
				data = []byte("%PDF-1.7")
			}
			j := job{ID: 3, Revision: strings.Repeat("1", 32), Slot: "doc", MIME: "application/pdf", Digest: fmt.Sprintf("%x", sha256.Sum256(data)), Lease: strings.Repeat("2", 32)}
			if want == "SCAN_FAILED" {
				j.Digest = strings.Repeat("3", 64)
			}
			sent := make(chan verdict, 1)
			token := strings.Repeat("a", 64)
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method == "GET" {
					if r.Header.Get("Authorization") != "" || !strings.HasSuffix(r.URL.Path, j.Revision) {
						t.Error("credential leak or wrong file")
					}
					w.Write(data)
					return
				}
				if r.Header.Get("Authorization") != "Bearer "+token {
					t.Error("missing auth")
				}
				switch r.URL.Path {
				case "/api/v1/internal/homelab/signature-scan/claim":
					json.NewEncoder(w).Encode(j)
				case "/api/v1/internal/homelab/signature-scan/complete":
					var v verdict
					if json.NewDecoder(r.Body).Decode(&v) != nil {
						t.Error("invalid response")
					}
					sent <- v
				default:
					t.Error("unexpected path")
				}
			}))
			defer server.Close()
			j.URL = server.URL + "/onboarding/signature-purchase/quarantine/" + j.Revision + "?token=fake&expires=" + fmt.Sprint(time.Now().Unix()+90)
			w := worker{client: server.Client(), cfg: config{Orders: server.URL, CDN: strings.TrimPrefix(server.URL, "https://"), Token: token, Socket: fakeClam(t, 0, "stream: OK\x00")}}
			ok, err := w.once(context.Background())
			if ok != (want != "SCAN_FAILED") || (err != nil) == ok {
				t.Fatal("result", ok, err)
			}
			select {
			case v := <-sent:
				if v.Status != want || v.Lease != j.Lease || v.Digest != j.Digest || v.Engine != "1.4.4/12345" {
					t.Fatal("wrong verdict", v.Status)
				}
			default:
				t.Fatal("missing verdict")
			}
		})
	}
}
func TestPrivateDownload(t *testing.T) {
	w := worker{cfg: config{CDN: "private.example.org"}}
	id := strings.Repeat("1", 32)
	u := "https://private.example.org/onboarding/signature-purchase/quarantine/" + id + "?token=fake&expires="
	exp := fmt.Sprint(time.Now().Unix() + 80)
	for _, link := range []string{u + "1", u + fmt.Sprint(time.Now().Unix()+600), strings.Replace(u, "private.", "external.", 1) + exp, strings.Replace(u, "https:", "http:", 1) + exp, strings.Replace(u, id, "other", 1) + exp, strings.Replace(u, "token", "x", 1) + exp} {
		if _, err := w.download(context.Background(), job{URL: link, Revision: id}); err == nil {
			t.Fatal("unsafe download")
		}
	}
}
