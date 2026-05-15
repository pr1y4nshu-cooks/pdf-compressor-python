# PDF Compressor (Streamlit)

Compress PDF files toward a target size (default 200 KB) using an image-aware pipeline.

## Requirements

- Python 3.10+

## Setup

```
pip install -r requirements.txt
```

## Run

```
streamlit run app.py
```

## Notes

- The compressor removes document metadata and recompresses embedded images in multiple passes.
- Some PDFs may not reach the target size depending on content.
