package main

import (
	"bufio"
	"context"
	"encoding/binary"
	"io"
	"net"
	"regexp"
	"strings"
	"time"
)

func command(ctx context.Context, socket, cmd string, data []byte) (string, error) {
	dial := net.Dialer{Timeout: 2 * time.Second}
	conn, err := dial.DialContext(ctx, "unix", socket)
	if err != nil {
		return "", failed
	}
	defer conn.Close()
	stop := context.AfterFunc(ctx, func() { conn.Close() })
	defer stop()
	if conn.SetDeadline(time.Now().Add(30*time.Second)) != nil {
		return "", failed
	}
	if _, err = io.WriteString(conn, "z"+cmd+"\x00"); err != nil {
		return "", failed
	}
	if cmd == "INSTREAM" {
		for len(data) > 0 {
			n := min(len(data), 65536)
			if binary.Write(conn, binary.BigEndian, uint32(n)) != nil {
				return "", failed
			}
			count, err := conn.Write(data[:n])
			if err != nil || count != n {
				return "", failed
			}
			data = data[n:]
		}
		if binary.Write(conn, binary.BigEndian, uint32(0)) != nil {
			return "", failed
		}
	}
	return bufio.NewReader(io.LimitReader(conn, 512)).ReadString(0)
}

var versionID = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+/[0-9]+$`)

func version(ctx context.Context, socket string) (string, error) {
	raw, err := command(ctx, socket, "VERSION", nil)
	if err != nil || !strings.HasPrefix(raw, "ClamAV ") {
		return "", failed
	}
	parts := strings.Split(strings.TrimSuffix(strings.TrimPrefix(raw, "ClamAV "), "\x00"), "/")
	if len(parts) != 3 || !versionID.MatchString(parts[0]+"/"+parts[1]) {
		return "", failed
	}
	// clamd and this worker run in UTC. Do not clear files with a stale database.
	date, err := time.Parse(time.ANSIC, parts[2])
	if err != nil || time.Since(date) > 72*time.Hour || time.Since(date) < -time.Hour {
		return "", failed
	}
	return parts[0] + "/" + parts[1], nil
}

func scan(ctx context.Context, socket string, data []byte) string {
	raw, err := command(ctx, socket, "INSTREAM", data)
	if err == nil {
		if raw == "stream: OK\x00" {
			return "CLEAN"
		}
		if strings.HasPrefix(raw, "stream: ") && strings.HasSuffix(raw, " FOUND\x00") {
			return "INFECTED"
		}
	}
	return "SCAN_FAILED"
}
