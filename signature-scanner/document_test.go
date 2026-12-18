package main

import (
	"bytes"
	"fmt"
	"image"
	"image/jpeg"
	"image/png"
	"testing"
)

func TestPDF(t *testing.T) {
	if !readableDocument(testPDF(), "application/pdf") || readableDocument([]byte("%PDF-1.7\nstartxref\n0\n%%EOF"), "application/pdf") {
		t.Fatal("PDF structure")
	}
}
func testPDF() []byte {
	var b bytes.Buffer
	b.WriteString("%PDF-1.4\n")
	offsets := []int{}
	for i, obj := range []string{"<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Count 1 /Kids [3 0 R] >>", "<< /Type /Page /Parent 2 0 R /Resources << >> /MediaBox [0 0 100 100] >>"} {
		offsets = append(offsets, b.Len())
		fmt.Fprintf(&b, "%d 0 obj\n%s\nendobj\n", i+1, obj)
	}
	start := b.Len()
	b.WriteString("xref\n0 4\n0000000000 65535 f \n")
	for _, offset := range offsets {
		fmt.Fprintf(&b, "%010d 00000 n \n", offset)
	}
	fmt.Fprintf(&b, "trailer\n<< /Root 1 0 R /Size 4 >>\nstartxref\n%d\n%%%%EOF", start)
	return b.Bytes()
}
func TestImageDecode(t *testing.T) {
	for _, ext := range []string{"png", "jpeg"} {
		img := image.NewRGBA(image.Rect(0, 0, 80, 80))
		var b bytes.Buffer
		var err error
		if ext == "png" {
			err = png.Encode(&b, img)
		} else {
			err = jpeg.Encode(&b, img, nil)
		}
		if err != nil {
			t.Fatal(err)
		}
		if !readableDocument(b.Bytes(), "image/"+ext) || readableDocument(b.Bytes()[:b.Len()-12], "image/"+ext) {
			t.Fatal(ext)
		}
	}
}
