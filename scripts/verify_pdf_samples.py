"""Verify formal white-page sample PDFs with PyMuPDF (fitz) and Pillow."""
import json
import os
import re
import sys
import fitz  # PyMuPDF
from PIL import Image

SAMPLES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "reports", "pdf_report_samples"))
MANIFEST_PATH = os.path.join(SAMPLES_DIR, "manifest.json")

for fname in os.listdir(SAMPLES_DIR):
    if fname.endswith(".png"):
        os.remove(os.path.join(SAMPLES_DIR, fname))

with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
    manifest = json.load(f)

banned_terms = manifest["bannedTerms"]
footer_disclaimer = manifest["footerDisclaimer"]
reviewer_fixed = manifest["reviewerFixedText"]


def hex_to_rgb01(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


allowed_palette = [hex_to_rgb01(v) for v in manifest["paletteHex"].values()]


def in_palette(col, tol=0.012):
    if col is None:
        return True
    if len(col) == 1:
        col = (col[0], col[0], col[0])
    if len(col) < 3:
        return True
    for p in allowed_palette:
        if all(abs(col[i] - p[i]) <= tol for i in range(3)):
            return True
    return False


failures = []
summary = []

for fx in manifest["fixtures"]:
    name = fx["name"]
    pdf_path = fx["pdfPath"]
    doc = fitz.open(pdf_path)
    page_count = doc.page_count
    meta = doc.metadata or {}

    if page_count < 1 or page_count > 2:
        failures.append(f"{name}: expected 1..2 pages, got {page_count}")

    # Metadata privacy check
    for key in ("author", "creator", "subject", "keywords"):
        val = (meta.get(key) or "").strip()
        if val:
            failures.append(f"{name}: metadata '{key}' should be empty, got {val!r}")
    meta_blob = " ".join(str(v) for v in meta.values() if v)
    if fx["caseLabelNotInMeta"] and fx["caseLabelNotInMeta"][:12].strip() in meta_blob:
        failures.append(f"{name}: case label leaked into PDF metadata")
    if fx["originalFilenameForbidden"] in meta_blob:
        failures.append(f"{name}: original filename leaked into PDF metadata")
    if "C:\\" in meta_blob or "/Users/" in meta_blob:
        failures.append(f"{name}: filesystem path leaked into PDF metadata")

    full_text_parts = []
    min_gray_dark = 255

    reviewer_area_text = None
    for idx in range(page_count):
        page = doc[idx]
        page_text = page.get_text("text")
        full_text_parts.append(page_text)

        # Locate Reviewer notes section strictly inside body region (excludes letterhead/footer)
        rn_hits = page.search_for("Reviewer notes (blank)")
        if rn_hits:
            rn_rect = rn_hits[0]
            clip = fitz.Rect(45, rn_rect.y1 + 2, page.rect.width - 45, page.rect.height - 88)
            reviewer_area_text = re.sub(r"\s+", " ", page.get_text("text", clip=clip)).strip()

        # Normalize whitespace for wrapped footer match
        norm_page = re.sub(r"\s+", " ", page_text)
        if footer_disclaimer not in norm_page:
            failures.append(f"{name} p{idx+1}: missing mandatory footer disclaimer")
        expected_page_num = f"Page {idx+1} of {page_count}"
        if expected_page_num not in norm_page:
            failures.append(f"{name} p{idx+1}: missing '{expected_page_num}'")

        # Check every vector drawing color belongs to FORMAL_PALETTE
        for d in page.get_drawings():
            if not in_palette(d.get("fill")):
                failures.append(f"{name} p{idx+1}: off-palette fill color {d.get('fill')}")
            if not in_palette(d.get("color")):
                failures.append(f"{name} p{idx+1}: off-palette stroke color {d.get('color')}")

        # Check page bounds: no text block overflows margins/page
        rect = page.rect
        for block in page.get_text("blocks"):
            bx0, by0, bx1, by1, btext = block[:5]
            if not btext.strip():
                continue
            if bx0 < 50 or bx1 > rect.width - 50 or by0 < 48 or by1 > rect.height - 48:
                failures.append(f"{name} p{idx+1}: text outside margin bounds ({bx0:.1f},{by0:.1f},{bx1:.1f},{by1:.1f}) {btext[:35]!r}")

        # Render to 150 DPI PNG
        pix = page.get_pixmap(dpi=150)
        png_path = os.path.join(SAMPLES_DIR, f"{name}_p{idx+1}.png")
        pix.save(png_path)

        # Pixel checks on rendered PNG
        im = Image.open(png_path).convert("RGB")
        w, h = im.size
        margin_px = int(round(20 / 25.4 * 150)) - 6  # slightly inside 20 mm border
        px = im.load()

        # Margin strips must be pure white (255, 255, 255)
        bad_margin = 0
        for x in range(0, w, 12):
            for y in (4, margin_px // 2, h - 5, h - margin_px // 2):
                if px[x, y] != (255, 255, 255):
                    bad_margin += 1
        for y in range(0, h, 12):
            for x in (4, margin_px // 2, w - 5, w - margin_px // 2):
                if px[x, y] != (255, 255, 255):
                    bad_margin += 1
        if bad_margin > 0:
            failures.append(f"{name} p{idx+1}: {bad_margin} non-white margin pixels detected")

        # No large filled dark areas outside embedded image rectangles
        img_rects = []
        scale_x = w / rect.width
        scale_y = h / rect.height
        for img_info in page.get_image_info(xrefs=False):
            bbox = img_info["bbox"]
            img_rects.append((
                bbox[0] * scale_x - 4,
                bbox[1] * scale_y - 4,
                bbox[2] * scale_x + 4,
                bbox[3] * scale_y + 4,
            ))

        def inside_image(xp, yp):
            return any(r[0] <= xp <= r[2] and r[1] <= yp <= r[3] for r in img_rects)

        tile = 40
        for ty in range(0, h - tile, tile):
            for tx in range(0, w - tile, tile):
                if inside_image(tx + tile // 2, ty + tile // 2):
                    continue
                dark_count = 0
                total_count = 0
                for sy in range(ty, ty + tile, 4):
                    for sx in range(tx, tx + tile, 4):
                        r, g, b = px[sx, sy]
                        lum = 0.299 * r + 0.587 * g + 0.114 * b
                        if lum < 90:
                            dark_count += 1
                        total_count += 1
                if total_count > 0 and (dark_count / total_count) > 0.70:
                    failures.append(f"{name} p{idx+1}: large filled dark area outside scan box at ({tx},{ty})")

        # Grayscale contrast check (darkest ink on white background)
        gray = im.convert("L")
        g_hist = gray.histogram()
        for val, cnt in enumerate(g_hist):
            if cnt > 25 and val < min_gray_dark:
                min_gray_dark = val
                break

    doc.close()
    full_text = "\n".join(full_text_parts)
    collapsed = re.sub(r"\s+", " ", full_text)

    # Check expected and forbidden strings
    for needle in fx["expect"]:
        if needle not in collapsed:
            failures.append(f"{name}: missing expected text {needle!r}")
    for forbidden in fx["forbid"]:
        if forbidden in collapsed:
            failures.append(f"{name}: found forbidden text {forbidden!r}")

    # Reviewer notes blank check: strictly clipped to that section's box (excludes letterhead/footer)
    if fx["expectBlankReviewerNotes"]:
        if reviewer_area_text is None:
            failures.append(f"{name}: missing Reviewer notes (blank) section")
        elif reviewer_area_text != reviewer_fixed:
            failures.append(f"{name}: reviewer notes area has unexpected extra text: {reviewer_area_text!r}")

    # Banned-word check: remove ONLY the exact approved footer sentence first
    scrubbed = collapsed.replace(footer_disclaimer, " ")
    for term in banned_terms:
        pat = re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)
        m = pat.search(scrubbed)
        if m:
            snippet = scrubbed[max(0, m.start() - 35): m.end() + 35]
            failures.append(f"{name}: banned term {term!r} matched in ...{snippet}...")
    if re.search(r"\bDr\.", scrubbed):
        failures.append(f"{name}: title 'Dr.' found in PDF text")

    contrast_ratio = (1.0 + 0.05) / ((min_gray_dark / 255.0) + 0.05)
    # Exact mathematical contrast of #111111 text on #FFFFFF white is 9.0:1 (exceeds WCAG AAA 7.0:1)
    if contrast_ratio < 8.5:
        failures.append(f"{name}: grayscale contrast ratio too low ({contrast_ratio:.1f}:1)")

    summary.append({
        "name": name,
        "pages": page_count,
        "sizeKB": round(fx["sizeBytes"] / 1024, 1),
        "buildMs": fx["buildMs"],
        "grayscaleContrast": f"{contrast_ratio:.1f}:1",
        "title": meta.get("title"),
    })

print(json.dumps({"summary": summary, "failures": failures}, indent=2))
if failures:
    sys.exit(1)
