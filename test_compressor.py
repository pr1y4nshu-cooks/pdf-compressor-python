"""Tests for PDF compression logic.

Creates synthetic PDFs with embedded images and validates the compression
pipeline end-to-end.
"""

import io

import pikepdf
from PIL import Image
import pytest


# ---------------------------------------------------------------------------
# Helpers — create test PDFs
# ---------------------------------------------------------------------------
def _make_jpeg_stream(pdf: pikepdf.Pdf, width: int, height: int, color: str = "red", quality: int = 95) -> pikepdf.Object:
    """Create a JPEG-encoded image XObject stream."""
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    jpeg_data = buf.getvalue()

    stream = pikepdf.Stream(pdf, jpeg_data)
    stream[pikepdf.Name.Type] = pikepdf.Name.XObject
    stream[pikepdf.Name.Subtype] = pikepdf.Name.Image
    stream[pikepdf.Name.Width] = width
    stream[pikepdf.Name.Height] = height
    stream[pikepdf.Name.ColorSpace] = pikepdf.Name.DeviceRGB
    stream[pikepdf.Name.BitsPerComponent] = 8
    stream[pikepdf.Name.Filter] = pikepdf.Name.DCTDecode
    return stream


def make_test_pdf(num_images: int = 1, image_size: tuple[int, int] = (400, 400), quality: int = 95) -> bytes:
    """Build a simple PDF with *num_images* embedded JPEG images."""
    pdf = pikepdf.Pdf.new()
    for i in range(num_images):
        page = pikepdf.Dictionary(
            Type=pikepdf.Name.Page,
            MediaBox=[0, 0, image_size[0], image_size[1]],
            Resources=pikepdf.Dictionary(
                XObject=pikepdf.Dictionary(),
            ),
        )
        stream = _make_jpeg_stream(pdf, image_size[0], image_size[1], quality=quality)
        page["/Resources"]["/XObject"][f"/Im{i}"] = pdf.make_indirect(stream)
        # Add a content stream that draws the image
        content = f"q {image_size[0]} 0 0 {image_size[1]} 0 0 cm /Im{i} Do Q"
        page_obj = pdf.make_indirect(page)
        page_obj[pikepdf.Name.Contents] = pdf.make_indirect(
            pikepdf.Stream(pdf, content.encode())
        )
        pdf.pages.append(pikepdf.Page(page_obj))

    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def make_text_only_pdf() -> bytes:
    """Build a tiny PDF with no images."""
    pdf = pikepdf.Pdf.new()
    page = pikepdf.Dictionary(
        Type=pikepdf.Name.Page,
        MediaBox=[0, 0, 200, 200],
    )
    page_obj = pdf.make_indirect(page)
    page_obj[pikepdf.Name.Contents] = pdf.make_indirect(
        pikepdf.Stream(pdf, b"BT /F1 12 Tf 50 150 Td (Hello World) Tj ET")
    )
    pdf.pages.append(pikepdf.Page(page_obj))
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Import the module under test
# ---------------------------------------------------------------------------
# We need to import only the compression logic, not the streamlit UI.
# Do this by importing from the module after checking.
import importlib
import sys
import types


def _import_compressor():
    """Import compression functions without triggering Streamlit UI code."""
    # Read the source, extract only the functions we need
    from pathlib import Path
    source = (Path(__file__).parent / "app.py").read_text()

    # Create a fake streamlit module to prevent ImportError
    fake_st = types.ModuleType("streamlit")
    fake_st.set_page_config = lambda **kw: None
    fake_st.markdown = lambda *a, **kw: None
    fake_st.session_state = type("FakeState", (), {"__contains__": lambda s, k: True, "__getattr__": lambda s, k: None})()

    # We'll exec only the functions we need
    mod = types.ModuleType("compressor")
    mod.__dict__["io"] = io
    mod.__dict__["pikepdf"] = pikepdf
    mod.__dict__["Image"] = Image

    from PIL import UnidentifiedImageError as UIE
    mod.__dict__["UnidentifiedImageError"] = UIE

    # Extract function source blocks
    import textwrap
    import re

    # Just exec the top portion of the file (constants + functions, before streamlit UI)
    # Find where the streamlit setup begins
    marker = "# Streamlit setup"
    idx = source.find(marker)
    if idx == -1:
        raise RuntimeError("Could not find Streamlit setup marker in app.py")

    logic_source = source[:idx]
    # Remove the streamlit import line
    logic_source = logic_source.replace("import streamlit as st\n", "")

    exec(compile(logic_source, "app.py", "exec"), mod.__dict__)
    return mod


comp = _import_compressor()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
class TestIterImageXobjects:
    def test_finds_images(self):
        data = make_test_pdf(num_images=3)
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            images = list(comp._iter_image_xobjects(pdf))
            assert len(images) == 3

    def test_no_images_in_text_pdf(self):
        data = make_text_only_pdf()
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            images = list(comp._iter_image_xobjects(pdf))
            assert len(images) == 0


class TestRecompressImages:
    def test_processes_images(self):
        data = make_test_pdf(num_images=2, image_size=(200, 200))
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            processed, skipped = comp._recompress_images(pdf, quality=50, scale=1.0)
            assert processed == 2
            assert skipped == 0

    def test_scale_down(self):
        data = make_test_pdf(num_images=1, image_size=(200, 200))
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            processed, skipped = comp._recompress_images(pdf, quality=50, scale=0.5)
            assert processed == 1
            # Verify image was actually resized
            for xobj, name in comp._iter_image_xobjects(pdf):
                img_obj = xobj[name]
                assert int(img_obj[pikepdf.Name.Width]) == 100
                assert int(img_obj[pikepdf.Name.Height]) == 100

    def test_grayscale_conversion(self):
        data = make_test_pdf(num_images=1, image_size=(100, 100))
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            processed, skipped = comp._recompress_images(pdf, quality=50, scale=1.0, grayscale=True)
            assert processed == 1
            for xobj, name in comp._iter_image_xobjects(pdf):
                img_obj = xobj[name]
                pdf_img = pikepdf.PdfImage(img_obj)
                pil = pdf_img.as_pil_image()
                assert pil.mode == "L"

    def test_no_images_returns_zero(self):
        data = make_text_only_pdf()
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            processed, skipped = comp._recompress_images(pdf, quality=50, scale=1.0)
            assert processed == 0
            assert skipped == 0


class TestSaveOptimized:
    def test_returns_bytes(self):
        data = make_test_pdf(num_images=1)
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            result = comp._save_optimized(pdf)
            assert isinstance(result, bytes)
            assert len(result) > 0

    def test_output_is_valid_pdf(self):
        data = make_test_pdf(num_images=1)
        with pikepdf.Pdf.open(io.BytesIO(data)) as pdf:
            result = comp._save_optimized(pdf)
        # Should be openable as a valid PDF
        with pikepdf.Pdf.open(io.BytesIO(result)) as pdf2:
            assert len(pdf2.pages) == 1


class TestCompressPdfToTarget:
    def test_already_small_enough(self):
        """A small PDF with a generous target should hit target immediately."""
        data = make_test_pdf(num_images=1, image_size=(50, 50))
        target_kb = len(data) // 1024 + 100  # generous target
        result, hit, processed, skipped = comp.compress_pdf_to_target(data, target_kb=target_kb)
        assert hit is True
        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_compression_reduces_size(self):
        """A PDF with large high-quality images should get smaller."""
        data = make_test_pdf(num_images=3, image_size=(800, 800), quality=95)
        original_size = len(data)
        result, hit, processed, skipped = comp.compress_pdf_to_target(data, target_kb=5)
        assert len(result) < original_size

    def test_output_is_valid_pdf(self):
        data = make_test_pdf(num_images=2, image_size=(200, 200))
        result, _, _, _ = comp.compress_pdf_to_target(data, target_kb=1)
        with pikepdf.Pdf.open(io.BytesIO(result)) as pdf:
            assert len(pdf.pages) == 2

    def test_custom_quality_and_scale(self):
        data = make_test_pdf(num_images=1, image_size=(200, 200))
        result, _, processed, _ = comp.compress_pdf_to_target(
            data, target_kb=1,
            quality_override=30, scale_override=0.5,
        )
        assert isinstance(result, bytes)
        assert processed >= 1

    def test_strip_metadata(self):
        # Create PDF with metadata
        pdf = pikepdf.Pdf.new()
        pdf.docinfo[pikepdf.Name.Title] = "Test Document"
        pdf.docinfo[pikepdf.Name.Author] = "Test Author"
        page = pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 100, 100])
        pdf.pages.append(pikepdf.Page(pdf.make_indirect(page)))
        buf = io.BytesIO()
        pdf.save(buf)
        data = buf.getvalue()

        result, _, _, _ = comp.compress_pdf_to_target(data, target_kb=9999, strip_metadata=True)
        with pikepdf.Pdf.open(io.BytesIO(result)) as pdf2:
            assert len(pdf2.docinfo) == 0

    def test_preserve_metadata_when_disabled(self):
        pdf = pikepdf.Pdf.new()
        pdf.docinfo[pikepdf.Name.Title] = "Keep This"
        page = pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 100, 100])
        pdf.pages.append(pikepdf.Page(pdf.make_indirect(page)))
        buf = io.BytesIO()
        pdf.save(buf)
        data = buf.getvalue()

        result, _, _, _ = comp.compress_pdf_to_target(data, target_kb=9999, strip_metadata=False)
        with pikepdf.Pdf.open(io.BytesIO(result)) as pdf2:
            assert str(pdf2.docinfo.get(pikepdf.Name.Title)) == "Keep This"

    def test_progress_callback_called(self):
        data = make_test_pdf(num_images=1, image_size=(200, 200))
        calls = []
        def cb(frac, text):
            calls.append((frac, text))
        comp.compress_pdf_to_target(data, target_kb=1, progress_callback=cb)
        assert len(calls) > 0
        # Fractions should be between 0 and 1
        for frac, _ in calls:
            assert 0 < frac <= 1.0

    def test_grayscale_mode(self):
        data = make_test_pdf(num_images=1, image_size=(100, 100))
        result, _, processed, _ = comp.compress_pdf_to_target(
            data, target_kb=1, grayscale=True,
        )
        assert processed >= 1
        # Verify result has grayscale images
        with pikepdf.Pdf.open(io.BytesIO(result)) as pdf:
            for xobj, name in comp._iter_image_xobjects(pdf):
                img_obj = xobj[name]
                pdf_img = pikepdf.PdfImage(img_obj)
                pil = pdf_img.as_pil_image()
                assert pil.mode == "L"

    def test_text_only_pdf_no_crash(self):
        """A text-only PDF shouldn't crash, even with aggressive settings."""
        data = make_text_only_pdf()
        result, hit, processed, skipped = comp.compress_pdf_to_target(data, target_kb=1)
        assert isinstance(result, bytes)
        assert processed == 0
        assert skipped == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
