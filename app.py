import io
import zipfile
from pathlib import Path

import pikepdf
from PIL import Image, UnidentifiedImageError
import streamlit as st

# ──────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────
MAX_UPLOAD_MB = 500
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

DEFAULT_PASSES: list[tuple[int, float]] = [
    (75, 1.0),
    (60, 0.9),
    (45, 0.8),
    (35, 0.7),
    (25, 0.6),
]


# ──────────────────────────────────────────────
# Compression helpers
# ──────────────────────────────────────────────
def _iter_image_xobjects(pdf: pikepdf.Pdf):
    """Yield (xobject dict, name) for every image XObject across all pages."""
    for page in pdf.pages:
        resources = page.get("/Resources")
        if not resources:
            continue
        xobject = resources.get("/XObject")
        if not xobject:
            continue
        for name, obj in xobject.items():
            if obj.get("/Subtype") == "/Image":
                yield (xobject, name)


def _pil_to_jpeg_stream(pdf: pikepdf.Pdf, pil: Image.Image, quality: int) -> pikepdf.Object:
    """Encode a PIL image as a JPEG and wrap it in a pikepdf Stream."""
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=quality)
    jpeg_data = buf.getvalue()

    stream = pikepdf.Stream(pdf, jpeg_data)
    stream[pikepdf.Name.Type] = pikepdf.Name.XObject
    stream[pikepdf.Name.Subtype] = pikepdf.Name.Image
    stream[pikepdf.Name.Width] = pil.width
    stream[pikepdf.Name.Height] = pil.height
    if pil.mode == "L":
        stream[pikepdf.Name.ColorSpace] = pikepdf.Name.DeviceGray
    else:
        stream[pikepdf.Name.ColorSpace] = pikepdf.Name.DeviceRGB
    stream[pikepdf.Name.BitsPerComponent] = 8
    stream[pikepdf.Name.Filter] = pikepdf.Name.DCTDecode
    return pdf.make_indirect(stream)


def _recompress_images(
    pdf: pikepdf.Pdf,
    quality: int,
    scale: float,
    *,
    grayscale: bool = False,
) -> tuple[int, int]:
    """Re-encode images in *pdf* and return (processed, skipped) counts."""
    processed = 0
    skipped = 0
    for xobject, name in _iter_image_xobjects(pdf):
        try:
            image_obj = xobject[name]
            pdf_image = pikepdf.PdfImage(image_obj)
            pil = pdf_image.as_pil_image()

            if scale < 1.0:
                new_size = (
                    max(1, int(pil.width * scale)),
                    max(1, int(pil.height * scale)),
                )
                pil = pil.resize(new_size, Image.LANCZOS)

            if grayscale:
                pil = pil.convert("L")
            elif pil.mode not in ("RGB", "L"):
                pil = pil.convert("RGB")

            xobject[name] = _pil_to_jpeg_stream(pdf, pil, quality)
            processed += 1
        except (pikepdf.PdfError, UnidentifiedImageError):
            skipped += 1
            continue
        except Exception:
            skipped += 1
            continue
    return processed, skipped


def _save_optimized(pdf: pikepdf.Pdf) -> bytes:
    output = io.BytesIO()
    pdf.save(
        output,
        compress_streams=True,
        object_stream_mode=pikepdf.ObjectStreamMode.generate,
    )
    return output.getvalue()


def compress_pdf_to_target(
    data: bytes,
    target_kb: int = 200,
    *,
    quality_override: int | None = None,
    scale_override: float | None = None,
    grayscale: bool = False,
    strip_metadata: bool = True,
    progress_callback=None,
) -> tuple[bytes, bool, int, int]:
    """Compress *data* toward *target_kb*.

    Returns (compressed_bytes, hit_target, images_processed, images_skipped).
    """
    target_bytes = target_kb * 1024
    best = data
    best_size = len(data)
    total_processed = 0
    total_skipped = 0

    # -- Pass 0: stream optimization + metadata strip ----------------------
    with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
        if strip_metadata:
            for key in list(pdf.docinfo.keys()):
                del pdf.docinfo[key]
            if "/Info" in pdf.trailer:
                del pdf.trailer["/Info"]
        pdf_bytes = _save_optimized(pdf)
        # Always use pass-0 output when metadata was stripped, even if
        # slightly larger, because the original still contains metadata.
        if strip_metadata or len(pdf_bytes) < best_size:
            best = pdf_bytes
            best_size = len(pdf_bytes)
        if best_size <= target_bytes:
            return best, True, 0, 0

    # -- Build pass list --------------------------------------------------
    if quality_override is not None and scale_override is not None:
        passes = [(quality_override, scale_override)]
    else:
        passes = list(DEFAULT_PASSES)

    total_passes = len(passes)

    for idx, (quality, scale) in enumerate(passes):
        if progress_callback:
            progress_callback((idx + 1) / total_passes, f"Pass {idx + 1}/{total_passes} — quality {quality}, scale {scale:.0%}")

        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            if strip_metadata:
                for key in list(pdf.docinfo.keys()):
                    del pdf.docinfo[key]
                if "/Info" in pdf.trailer:
                    del pdf.trailer["/Info"]
            processed, skipped = _recompress_images(
                pdf, quality=quality, scale=scale, grayscale=grayscale,
            )
            total_processed += processed
            total_skipped += skipped
            pdf_bytes = _save_optimized(pdf)

        if len(pdf_bytes) < best_size:
            best = pdf_bytes
            best_size = len(pdf_bytes)
        if best_size <= target_bytes:
            return best, True, total_processed, total_skipped

    return best, False, total_processed, total_skipped


# ──────────────────────────────────────────────
# Streamlit setup
# ──────────────────────────────────────────────
st.set_page_config(page_title="PDF Compressor", page_icon="📄", layout="wide")

css_path = Path(__file__).parent / "style.css"
st.markdown(f"<style>{css_path.read_text()}</style>", unsafe_allow_html=True)

# ── Session state defaults ───────────────────
if "dark_mode" not in st.session_state:
    st.session_state.dark_mode = True
if "history" not in st.session_state:
    st.session_state.history = []

# Apply dark mode class
if st.session_state.dark_mode:
    st.markdown('<script>document.querySelector(".stApp").classList.add("dark-mode");</script>', unsafe_allow_html=True)
    st.markdown("""
    <style>
    .stApp {
        --ink: #e2e8f0; --muted: #94a3b8;
        --card: rgba(30, 41, 59, 0.88); --stroke: rgba(100, 116, 139, 0.35);
        --accent: #38bdf8; --accent-deep: #60a5fa;
        --glow: rgba(56, 189, 248, 0.2);
        --bg-gradient-1: rgba(14, 165, 233, 0.08);
        --bg-gradient-2: rgba(239, 68, 68, 0.06);
        --bg-from: #0f172a; --bg-to: #1e293b;
        --success-bg: rgba(16, 185, 129, 0.15); --success-text: #34d399;
        --warning-bg: rgba(245, 158, 11, 0.15); --warning-text: #fbbf24;
        --danger-bg: rgba(239, 68, 68, 0.15); --danger-text: #f87171;
        --tag-bg: rgba(56, 189, 248, 0.12); --tag-text: var(--accent);
        --uploader-bg: rgba(30, 41, 59, 0.6);
        background:
            radial-gradient(1100px 500px at 10% -10%, var(--bg-gradient-1) 0%, transparent 60%),
            radial-gradient(900px 500px at 90% 0%, var(--bg-gradient-2) 0%, transparent 55%),
            linear-gradient(180deg, var(--bg-from) 0%, var(--bg-to) 100%) !important;
        color: var(--ink) !important;
    }
    </style>
    """, unsafe_allow_html=True)


# ──────────────────────────────────────────────
# Hero
# ──────────────────────────────────────────────
hero_left, hero_right = st.columns([6, 1])
with hero_left:
    st.markdown(
        """
        <div class="hero">
            <div class="hero-content">
                <div class="badge">PDF Lab</div>
                <h1 class="headline">Tight, clean PDFs in seconds</h1>
                <p class="note">Upload one or more files, pick a target size, and download the best compressed version we can produce.</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with hero_right:
    dark = st.toggle("🌙 Dark", value=st.session_state.dark_mode, key="dark_toggle")
    if dark != st.session_state.dark_mode:
        st.session_state.dark_mode = dark
        st.rerun()

st.write("")

# ──────────────────────────────────────────────
# Inputs
# ──────────────────────────────────────────────
left, right = st.columns([1.1, 0.9], gap="large")

with left:
    st.markdown('<div class="card"><div class="card-title">Inputs</div>', unsafe_allow_html=True)
    target_kb = st.slider("Target size (KB)", min_value=50, max_value=2048, value=200, step=10)
    uploaded_files = st.file_uploader(
        "Drop PDF(s) here",
        type=["pdf"],
        accept_multiple_files=True,
    )

    # -- Advanced settings --
    with st.expander("⚙️ Advanced Settings"):
        adv_col1, adv_col2 = st.columns(2)
        with adv_col1:
            custom_quality = st.slider("Image quality", min_value=10, max_value=95, value=50, step=5,
                                       help="Lower = smaller file, worse image quality")
            strip_meta = st.checkbox("Strip metadata", value=True)
        with adv_col2:
            custom_scale = st.slider("Image scale", min_value=0.3, max_value=1.0, value=0.8, step=0.05,
                                      help="Downscale images to reduce size")
            grayscale = st.checkbox("Convert to grayscale", value=False,
                                     help="Can significantly reduce file size")
        use_custom = st.checkbox("Use custom quality/scale instead of automatic passes", value=False)

    compress_clicked = st.button("🚀 Compress PDF(s)")
    st.markdown("</div>", unsafe_allow_html=True)

with right:
    st.markdown('<div class="card"><div class="card-title">How it works</div>', unsafe_allow_html=True)
    st.markdown(
        """
        - **Stream optimization** — removes bloat, compresses streams
        - **Image recompression** — multi-pass quality/scale reduction
        - **Smart targeting** — stops as soon as target size is reached
        - **Batch support** — compress multiple PDFs at once
        """
    )
    st.markdown("</div>", unsafe_allow_html=True)

st.write("")

# ──────────────────────────────────────────────
# File validation & metrics
# ──────────────────────────────────────────────
if uploaded_files:
    # Validate file sizes
    oversized = [f for f in uploaded_files if f.size > MAX_UPLOAD_BYTES]
    if oversized:
        names = ", ".join(f.name for f in oversized)
        st.error(f"🚫 The following file(s) exceed the {MAX_UPLOAD_MB} MB limit: **{names}**. Please upload smaller files.")
        st.stop()

    total_original_kb = sum(f.size for f in uploaded_files) / 1024
    file_count = len(uploaded_files)

    metrics = st.columns(3, gap="large")
    with metrics[0]:
        st.markdown(
            f'<div class="card"><div class="card-title">Original ({file_count} file{"s" if file_count > 1 else ""})</div>'
            f'<div class="stat">{total_original_kb:.1f} KB</div></div>',
            unsafe_allow_html=True,
        )
    with metrics[1]:
        st.markdown(
            f'<div class="card"><div class="card-title">Target (per file)</div>'
            f'<div class="stat">{int(target_kb)} KB</div></div>',
            unsafe_allow_html=True,
        )
    with metrics[2]:
        file_tags = "".join(f'<span class="file-tag">📄 {f.name}</span>' for f in uploaded_files)
        st.markdown(
            f'<div class="card"><div class="card-title">Files</div>{file_tags}</div>',
            unsafe_allow_html=True,
        )

    # ──────────────────────────────────────────
    # Compression
    # ──────────────────────────────────────────
    if compress_clicked:
        results = []
        progress_bar = st.progress(0, text="Starting compression...")

        for file_idx, uploaded in enumerate(uploaded_files):
            original_data = uploaded.read()
            original_kb = len(original_data) / 1024
            file_stem = uploaded.name.rsplit(".", 1)[0]

            def _progress_cb(frac, text):
                overall = (file_idx + frac) / file_count
                progress_bar.progress(
                    min(overall, 1.0),
                    text=f"**{uploaded.name}** — {text}",
                )

            _progress_cb(0.0, "Starting…")

            compressed, hit_target, processed, skipped = compress_pdf_to_target(
                original_data,
                target_kb=int(target_kb),
                quality_override=custom_quality if use_custom else None,
                scale_override=custom_scale if use_custom else None,
                grayscale=grayscale,
                strip_metadata=strip_meta,
                progress_callback=_progress_cb,
            )

            compressed_kb = len(compressed) / 1024
            reduction_pct = ((original_kb - compressed_kb) / original_kb * 100) if original_kb > 0 else 0
            saved_kb = original_kb - compressed_kb

            results.append({
                "name": uploaded.name,
                "stem": file_stem,
                "original_kb": original_kb,
                "compressed_kb": compressed_kb,
                "reduction_pct": reduction_pct,
                "saved_kb": saved_kb,
                "hit_target": hit_target,
                "processed": processed,
                "skipped": skipped,
                "data": compressed,
            })

            # Add to session history
            st.session_state.history.append({
                "name": uploaded.name,
                "original_kb": round(original_kb, 1),
                "compressed_kb": round(compressed_kb, 1),
                "reduction_pct": round(reduction_pct, 1),
                "hit_target": hit_target,
            })

        progress_bar.progress(1.0, text="✅ Done!")

        # ── Results ────────────────────────────
        st.write("")
        st.markdown('<div class="card"><div class="card-title">Results</div>', unsafe_allow_html=True)

        # Summary table
        table_rows = ""
        for r in results:
            status_cls = "success" if r["hit_target"] else "warning"
            status_label = "Target met" if r["hit_target"] else "Best effort"
            warn = f' <span style="color:var(--warning-text);font-size:11px;">({r["skipped"]} images skipped)</span>' if r["skipped"] > 0 else ""
            table_rows += f"""
            <tr>
                <td><strong>{r["name"]}</strong>{warn}</td>
                <td>{r["original_kb"]:.1f} KB</td>
                <td>{r["compressed_kb"]:.1f} KB</td>
                <td><strong>-{r["reduction_pct"]:.1f}%</strong> ({r["saved_kb"]:.1f} KB saved)</td>
                <td><span class="result-tag {status_cls}">{status_label}</span></td>
            </tr>
            """

        st.markdown(
            f"""
            <table class="summary-table">
                <thead>
                    <tr>
                        <th>File</th>
                        <th>Original</th>
                        <th>Compressed</th>
                        <th>Savings</th>
                        <th>Status</th>
                    </tr>
                </thead>
                <tbody>{table_rows}</tbody>
            </table>
            """,
            unsafe_allow_html=True,
        )
        st.markdown("</div>", unsafe_allow_html=True)

        st.write("")

        # ── Download buttons ───────────────────
        if len(results) == 1:
            r = results[0]
            st.download_button(
                label=f"⬇️ Download {r['stem']}_compressed.pdf",
                data=r["data"],
                file_name=f"{r['stem']}_compressed.pdf",
                mime="application/pdf",
            )
        else:
            # Create zip for batch
            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for r in results:
                    zf.writestr(f"{r['stem']}_compressed.pdf", r["data"])
            zip_buf.seek(0)

            dl_col1, dl_col2 = st.columns([1, 1])
            with dl_col1:
                st.download_button(
                    label=f"⬇️ Download all ({len(results)} files) as ZIP",
                    data=zip_buf.getvalue(),
                    file_name="compressed_pdfs.zip",
                    mime="application/zip",
                )
            with dl_col2:
                for r in results:
                    st.download_button(
                        label=f"⬇️ {r['stem']}_compressed.pdf",
                        data=r["data"],
                        file_name=f"{r['stem']}_compressed.pdf",
                        mime="application/pdf",
                        key=f"dl_{r['name']}",
                    )

        # ── Skipped images warning ─────────────
        total_skipped = sum(r["skipped"] for r in results)
        if total_skipped > 0:
            st.warning(
                f"⚠️ {total_skipped} image(s) could not be recompressed and were left unchanged. "
                "This may happen with unusual color spaces or corrupted image data."
            )

else:
    st.markdown(
        '<p class="note">Add one or more PDFs to unlock compression stats and download.</p>',
        unsafe_allow_html=True,
    )

# ──────────────────────────────────────────────
# Session History
# ──────────────────────────────────────────────
if st.session_state.history:
    st.write("")
    with st.expander("📋 Session History"):
        st.markdown('<div class="card"><div class="card-title">Previous Compressions</div>', unsafe_allow_html=True)
        hist_rows = ""
        for h in reversed(st.session_state.history):
            status_cls = "success" if h["hit_target"] else "warning"
            status_label = "✓" if h["hit_target"] else "~"
            hist_rows += f"""
            <tr>
                <td>{h["name"]}</td>
                <td>{h["original_kb"]} KB</td>
                <td>{h["compressed_kb"]} KB</td>
                <td>-{h["reduction_pct"]}%</td>
                <td><span class="result-tag {status_cls}">{status_label}</span></td>
            </tr>
            """
        st.markdown(
            f"""
            <table class="summary-table">
                <thead><tr><th>File</th><th>Original</th><th>Compressed</th><th>Saved</th><th></th></tr></thead>
                <tbody>{hist_rows}</tbody>
            </table>
            """,
            unsafe_allow_html=True,
        )
        st.markdown("</div>", unsafe_allow_html=True)
