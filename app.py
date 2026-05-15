import io
from typing import Iterable, Tuple

import pikepdf
from PIL import Image
import streamlit as st


def _iter_image_xobjects(pdf: pikepdf.Pdf) -> Iterable[Tuple[pikepdf.Object, pikepdf.Object]]:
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


def _recompress_images(pdf: pikepdf.Pdf, quality: int, scale: float) -> None:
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
            if pil.mode not in ("RGB", "L"):
                pil = pil.convert("RGB")
            new_img = pikepdf.PdfImage.from_pil_image(pil, quality=quality)
            xobject[name] = new_img
        except Exception:
            continue


def _save_optimized(pdf: pikepdf.Pdf) -> bytes:
    output = io.BytesIO()
    pdf.save(
        output,
        optimize_streams=True,
        compress_streams=True,
        object_stream_mode=pikepdf.ObjectStreamMode.generate,
    )
    return output.getvalue()


def compress_pdf_to_target(data: bytes, target_kb: int = 200) -> Tuple[bytes, bool]:
    target_bytes = target_kb * 1024
    best = data
    best_size = len(data)

    with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
        pdf.docinfo.clear()
        pdf_bytes = _save_optimized(pdf)
        if len(pdf_bytes) < best_size:
            best = pdf_bytes
            best_size = len(pdf_bytes)
        if best_size <= target_bytes:
            return best, True

    passes = [
        (75, 1.0),
        (60, 0.9),
        (45, 0.8),
        (35, 0.7),
        (25, 0.6),
    ]

    for quality, scale in passes:
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            pdf.docinfo.clear()
            _recompress_images(pdf, quality=quality, scale=scale)
            pdf_bytes = _save_optimized(pdf)
        if len(pdf_bytes) < best_size:
            best = pdf_bytes
            best_size = len(pdf_bytes)
        if best_size <= target_bytes:
            return best, True

    return best, False


st.set_page_config(page_title="PDF Compressor", page_icon="4c4", layout="wide")

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Fraunces:wght@600;700&family=Space+Grotesk:wght@400;500;600&display=swap');

    :root {
        --ink: #0f172a;
        --muted: #475569;
        --card: rgba(255, 255, 255, 0.86);
        --stroke: rgba(148, 163, 184, 0.35);
        --accent: #0ea5e9;
        --accent-deep: #2563eb;
        --glow: rgba(14, 165, 233, 0.18);
    }

    .stApp {
        background:
            radial-gradient(1100px 500px at 10% -10%, #e0f2fe 0%, transparent 60%),
            radial-gradient(900px 500px at 90% 0%, #fee2e2 0%, transparent 55%),
            linear-gradient(180deg, #f8fafc 0%, #eef2ff 100%);
        color: var(--ink);
    }

    h1, h2, h3, .headline {
        font-family: 'Fraunces', serif;
        letter-spacing: -0.5px;
    }

    body, p, label, .stMarkdown, .stButton button, .stFileUploader, .stTextInput, .stNumberInput {
        font-family: 'Space Grotesk', sans-serif;
    }

    .hero {
        background: var(--card);
        border: 1px solid var(--stroke);
        border-radius: 20px;
        padding: 28px 30px 26px 30px;
        box-shadow: 0 18px 40px rgba(15, 23, 42, 0.08);
        backdrop-filter: blur(6px);
        animation: rise 0.6s ease-out both;
    }

    .hero .badge {
        display: inline-block;
        padding: 6px 12px;
        border-radius: 999px;
        background: linear-gradient(90deg, var(--accent), var(--accent-deep));
        color: white;
        font-size: 12px;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 1.4px;
    }

    .card {
        background: var(--card);
        border: 1px solid var(--stroke);
        border-radius: 16px;
        padding: 18px 18px;
        box-shadow: 0 10px 28px rgba(15, 23, 42, 0.08);
        animation: rise 0.6s ease-out both;
    }

    .card-title {
        font-weight: 600;
        color: var(--muted);
        text-transform: uppercase;
        font-size: 12px;
        letter-spacing: 1.2px;
        margin-bottom: 6px;
    }

    .stat {
        font-size: 24px;
        font-weight: 600;
        color: var(--ink);
    }

    .stButton button {
        background: linear-gradient(90deg, var(--accent), var(--accent-deep));
        color: white;
        border-radius: 12px;
        border: none;
        padding: 0.6rem 1.4rem;
        box-shadow: 0 10px 18px var(--glow);
        transition: transform 0.2s ease, box-shadow 0.2s ease;
    }

    .stButton button:hover {
        transform: translateY(-2px);
        box-shadow: 0 14px 24px rgba(37, 99, 235, 0.25);
    }

    .stFileUploader > div {
        border: 1px dashed rgba(37, 99, 235, 0.4);
        background: rgba(255, 255, 255, 0.6);
        border-radius: 14px;
        padding: 12px;
    }

    .note {
        color: var(--muted);
        font-size: 14px;
    }

    @keyframes rise {
        from { opacity: 0; transform: translateY(10px); }
        to { opacity: 1; transform: translateY(0); }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
        <div class="badge">PDF Lab</div>
        <h1 class="headline">Tight, clean PDFs in minutes</h1>
        <p class="note">Upload a file, pick a target size, and download the best compressed version we can produce.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

st.write("")

left, right = st.columns([1.1, 0.9], gap="large")

with left:
    st.markdown("<div class=\"card\"><div class=\"card-title\">Inputs</div>", unsafe_allow_html=True)
    target_kb = st.slider("Target size (KB)", min_value=50, max_value=1024, value=200, step=10)
    uploaded = st.file_uploader("Drop a PDF here", type=["pdf"])
    compress_clicked = st.button("Compress PDF")
    st.markdown("</div>", unsafe_allow_html=True)

with right:
    st.markdown("<div class=\"card\"><div class=\"card-title\">How it works</div>", unsafe_allow_html=True)
    st.markdown(
        """
        - Strips metadata and optimizes streams
        - Recompresses embedded images in passes
        - Keeps the smallest output found
        """
    )
    st.markdown("</div>", unsafe_allow_html=True)

st.write("")

if uploaded:
    original_data = uploaded.read()
    original_kb = len(original_data) / 1024

    metrics = st.columns(3, gap="large")
    with metrics[0]:
        st.markdown(
            f"<div class=\"card\"><div class=\"card-title\">Original</div><div class=\"stat\">{original_kb:.1f} KB</div></div>",
            unsafe_allow_html=True,
        )
    with metrics[1]:
        st.markdown(
            f"<div class=\"card\"><div class=\"card-title\">Target</div><div class=\"stat\">{int(target_kb)} KB</div></div>",
            unsafe_allow_html=True,
        )
    with metrics[2]:
        st.markdown(
            "<div class=\"card\"><div class=\"card-title\">Status</div><div class=\"stat\">Ready</div></div>",
            unsafe_allow_html=True,
        )

    if compress_clicked:
        with st.spinner("Compressing..."):
            compressed, hit_target = compress_pdf_to_target(original_data, target_kb=int(target_kb))

        compressed_kb = len(compressed) / 1024

        st.write("")
        result = st.columns([1.2, 0.8], gap="large")
        with result[0]:
            st.markdown(
                f"<div class=\"card\"><div class=\"card-title\">Compressed</div><div class=\"stat\">{compressed_kb:.1f} KB</div></div>",
                unsafe_allow_html=True,
            )
        with result[1]:
            if hit_target:
                st.success("Target size achieved.")
            else:
                st.warning("Target size not reached, but this is the smallest version produced.")

        st.download_button(
            label="Download compressed PDF",
            data=compressed,
            file_name="compressed.pdf",
            mime="application/pdf",
        )
else:
    st.markdown("<p class=\"note\">Add a PDF to unlock compression stats and download.</p>", unsafe_allow_html=True)
