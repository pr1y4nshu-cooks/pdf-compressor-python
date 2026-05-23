# 📄 PDF Lab — Smart PDF Compressor

A sleek, image-aware PDF compressor built with Streamlit. Upload one or more PDFs, set a target size, and download optimized versions — all from a polished dark-mode UI.

## ✨ Features

- **Multi-pass compression** — progressively reduces image quality and scale until the target size is reached
- **Batch processing** — compress multiple PDFs at once, download individually or as a ZIP
- **Advanced controls** — fine-tune image quality, scale, grayscale conversion, and metadata stripping
- **Live progress** — real-time progress bar showing each compression pass
- **Compression stats** — see original size, compressed size, percentage saved, and per-file status
- **Session history** — track all compressions made during your session
- **Dark / Light mode** — toggle between themes (dark by default)
- **File validation** — rejects files over 500 MB with a clear error

## 🛠 Requirements

- Python 3.10+

## 🚀 Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Run the app
streamlit run app.py
```

The app will open at [http://localhost:8501](http://localhost:8501).

## 📁 Project Structure

```
pdf-compressor/
├── app.py                 # Main application (compression logic + Streamlit UI)
├── style.css              # Extracted CSS with light/dark theme support
├── requirements.txt       # Pinned dependencies
├── test_compressor.py     # Pytest suite (17 tests)
└── .streamlit/
    └── config.toml        # Streamlit server config (500 MB upload limit)
```

## 🧪 Running Tests

```bash
pip install pytest
python -m pytest test_compressor.py -v
```

## ⚙️ How It Works

1. **Stream optimization** — removes bloat, compresses PDF object streams
2. **Metadata stripping** — clears document info and trailer references (optional)
3. **Image recompression** — iterates through embedded images and re-encodes as JPEG at lower quality/scale across multiple passes:

   | Pass | Quality | Scale |
   |------|---------|-------|
   | 1    | 75      | 100%  |
   | 2    | 60      | 90%   |
   | 3    | 45      | 80%   |
   | 4    | 35      | 70%   |
   | 5    | 25      | 60%   |

4. **Early exit** — stops as soon as the target file size is reached
5. **Best-effort** — if the target can't be met, returns the smallest version produced

## 📦 Dependencies

| Package    | Version       | Purpose                        |
|------------|---------------|--------------------------------|
| Streamlit  | ≥1.30, <2     | Web UI framework               |
| pikepdf    | ≥8.0, <10     | PDF manipulation (QPDF-based)  |
| Pillow     | ≥10.0, <11    | Image decoding and re-encoding |

## 📝 Notes

- **Text-heavy PDFs** with few or no images may not compress significantly — most savings come from image recompression.
- **Password-protected PDFs** are not currently supported and will be skipped.
- **Unusual color spaces** (CMYK, ICC-based, DeviceN) may cause some images to be skipped; a warning is shown when this happens.

## 📜 License

MIT
