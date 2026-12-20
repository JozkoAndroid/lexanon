# Third-party components bundled in Lexanon

| Component | Use | License |
|---|---|---|
| PyMuPDF 1.27.2.3 / MuPDF | PDF reading, redaction, built-in Tesseract OCR | AGPL-3.0 (hence Lexanon is AGPL-3.0) |
| Tesseract tessdata_best / tessdata_fast 4.1.0 (slk, ces, deu, eng) | OCR language data | Apache-2.0 |
| ivlcic/snerta-12l-base (exported to ONNX int8) | Name and address recognition | Apache-2.0 |
| ONNX Runtime | Runs the model on the CPU | MIT |
| tokenizers (Hugging Face) | Model tokenizer | Apache-2.0 |
| pywebview | Window (Microsoft Edge WebView2 on Windows) | BSD-3-Clause |
| pythonnet | .NET bridge used by pywebview on Windows | MIT |
| lxml | Word (.docx) XML | BSD-3-Clause |
| Pillow | Images | MIT-CMU |
| pillow-heif (includes libheif) | iPhone HEIC photos | BSD-3-Clause; libheif LGPL-3.0 (separate DLL) |
| NumPy | Image arrays | BSD-3-Clause |
| Outfit, IBM Plex Serif, IBM Plex Mono | Interface and label fonts | SIL OFL 1.1 (texts in lexanon/ui/fonts) |
| Python | Runtime | PSF License |
