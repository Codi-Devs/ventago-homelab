package main

import (
	"bytes"
	"github.com/pdfcpu/pdfcpu/pkg/api"
	"github.com/pdfcpu/pdfcpu/pkg/pdfcpu/model"
	"image"
	_ "image/jpeg"
	_ "image/png"
)

func readableDocument(data []byte, mime string) (ok bool) {
	defer func() {
		if recover() != nil {
			ok = false
		}
	}()
	switch mime {
	case "image/jpeg", "image/png":
		cfg, format, err := image.DecodeConfig(bytes.NewReader(data))
		if err != nil || "image/"+format != mime || cfg.Width <= 0 || cfg.Height <= 0 || cfg.Width > 20_000_000/cfg.Height {
			return false
		}
		_, _, err = image.Decode(bytes.NewReader(data))
		return err == nil
	case "application/pdf":
		if !bytes.HasSuffix(bytes.TrimSpace(data), []byte("%%EOF")) || !bytes.Contains(data, []byte("startxref")) {
			return false
		}
		// Explicit in-memory configuration avoids config files and external link checks.
		conf := &model.Configuration{Reader15: true, ValidationMode: model.ValidationRelaxed, Offline: true}
		doc, err := api.ReadAndValidate(bytes.NewReader(data), conf)
		return err == nil && doc != nil && doc.Encrypt == nil && doc.PageCount > 0
	default:
		return false
	}
}
