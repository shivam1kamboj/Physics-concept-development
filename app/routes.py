import logging
import re
import uuid
from pathlib import Path
import os

from flask import Blueprint, request, jsonify, render_template, send_from_directory
from app.concept_extractor import extract_concepts_with_ai, extract_analogy_from_ai
from werkzeug.utils import secure_filename
from google.genai.errors import APIError

# Prefer pdfplumber; we will also fall back to pypdf inside the extractor if needed.
try:
    import pdfplumber  # wraps pdfminer.six under the hood
except Exception:
    pdfplumber = None

# -----------------------------------------------------------------------------
# Blueprint & basic config
# -----------------------------------------------------------------------------
main = Blueprint("main", __name__)

# Only configure logging if nothing else has done so (avoid overriding gunicorn/app logging)
if not logging.getLogger().hasHandlers():
    logging.basicConfig(level=logging.INFO)

# uploads/ directory: local vs App Engine Standard
_BASE_DIR = Path(__file__).resolve().parent

if os.getenv("GAE_ENV") == "standard":
    # On App Engine Standard, only /tmp is writable
    _UPLOAD_DIR = Path("/tmp/uploads")
else:
    # Local dev: keep uploads/ next to routes.py
    _UPLOAD_DIR = _BASE_DIR / "uploads"

_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# ~10 MB hard cap per request (route-level guard; you can also set app.config['MAX_CONTENT_LENGTH'])
_MAX_REQUEST_BYTES = 10 * 1024 * 1024

# Allow-list of extensions (SVG intentionally excluded due to potential script execution)
_ALLOWED_EXTS = {"png", "jpg", "jpeg", "gif", "pdf"}

# Tags we allow the client or server to set (keeps prompt surface small & predictable)
_ALLOWED_TAGS = {"figure-provided", "image-upload", "pdf-upload"}

# Safe mime mapping for served files
_MIME_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "pdf": "application/pdf",
}

# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def _looks_like(ext: str, head: bytes) -> bool:
    """Simple magic-number sniffing to validate file signatures."""
    ext = (ext or "").lower()
    head = head or b""
    if ext in {"jpg", "jpeg"}:
        # JPEG starts with 0xFFD8FF
        return head.startswith(b"\xFF\xD8\xFF")
    if ext == "png":
        # PNG signature: 89 50 4E 47 0D 0A 1A 0A
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "gif":
        # GIF87a / GIF89a
        return head.startswith(b"GIF87a") or head.startswith(b"GIF89a")
    if ext == "pdf":
        # PDF header: %PDF-
        return head.startswith(b"%PDF-")
    return False


def _extract_text_from_pdf(pdf_path: Path, max_chars: int = 4000, max_pages: int = 6) -> str:
    """
    Extract plain text from a PDF. Tries pdfplumber first, then pypdf as a fallback.
    Returns '' if no text can be extracted (e.g., scanned image-only PDFs).
    """
    text = ""

    # 1) Try pdfplumber
    if pdfplumber is not None:
        try:
            chunks = []
            with pdfplumber.open(str(pdf_path)) as pdf:
                for page in pdf.pages[:max_pages]:
                    t = (page.extract_text() or "").strip()
                    if t:
                        # Normalize whitespace a bit
                        t = " ".join(t.split())
                        chunks.append(t)
                    if sum(len(c) for c in chunks) >= max_chars:
                        break
            text = " ".join(chunks).strip()
        except Exception as e:
            logging.warning(f"pdfplumber failed for {pdf_path}: {e}")

    # 2) Fallback to pypdf
    if not text:
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(pdf_path))
            chunks = []
            for page in reader.pages[:max_pages]:
                t = (page.extract_text() or "").strip()
                if t:
                    t = " ".join(t.split())
                    chunks.append(t)
                if sum(len(c) for c in chunks) >= max_chars:
                    break
            text = " ".join(chunks).strip()
        except Exception as e:
            logging.warning(f"pypdf fallback failed for {pdf_path}: {e}")

    if len(text) > max_chars:
        text = text[:max_chars]
    return text


def _looks_like_see_attached(s: str) -> bool:
    """Heuristic: typed text that merely references the attachment or is too short."""
    s = (s or "").strip().lower()
    if not s:
        return False
    triggers = [
        "see attached",
        "see the attached",
        "attached problem",
        "analyze the attached",
        "analyse the attached",
        "attached pdf",
        "use the attached",
        "please check attachment",
    ]
    return any(t in s for t in triggers)


# Anchored to line starts so a stray "Concept:" inside prose cannot split a
# block, and a heading written without a trailing space still parses.
_CONCEPT_SPLIT = re.compile(r"(?m)^\s*Concept:\s*")


def _parse_concepts_blocks(raw_output: str):
    parts = [p.strip() for p in _CONCEPT_SPLIT.split(raw_output or "") if p.strip()]
    return ["Concept: " + p for p in parts]


def _purge_uploads():
    """Clean uploads on startup (simplest policy for classroom demos)."""
    try:
        for f in _UPLOAD_DIR.glob("*"):
            if f.is_file():
                f.unlink()
    except Exception as e:
        logging.warning(f"Could not purge uploads: {e}")


# Run once when the module is imported
_purge_uploads()

# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------
@main.route("/favicon.ico", methods=["GET"])
def favicon():
    """Suppress browser 404 noise by returning empty 204 No Content."""
    return "", 204


@main.route("/", methods=["GET"])
def home():
    return render_template("index.html")


@main.route("/extract_ai", methods=["POST"])
def extract_ai():
    try:
        data = request.get_json(silent=True)

        if data is not None:
            problem = (data.get("problem_text") or "").strip()
            raw_tags = data.get("tags", []) or []
            subject = data.get("subject", "mechanics") # Catch the subject
        else:
            problem = (request.form.get("problem_text") or "").strip()
            raw_tags = []
            subject = request.form.get("subject", "mechanics") # Catch the subject

        if not problem:
            return jsonify({"error": "No input provided"}), 400

        tags = [t for t in (str(x).lower() for x in raw_tags) if t in _ALLOWED_TAGS]

        # Pass the subject parameter
        raw_output = extract_concepts_with_ai(problem, context_tags=tags, subject=subject)
        return jsonify({"concepts": _parse_concepts_blocks(raw_output)})
    except APIError as e:
        logging.error(f"Gemini APIError in /extract_ai: {e}")
        code = getattr(e, "code", 500)
        if code == 402 or "RESOURCE_EXHAUSTED" in str(e):
            return jsonify({"error": "AI service credit balance exhausted. Please top up API credits."}), 402
        if code == 429:
            return jsonify({"error": "AI rate limit reached. Please wait a few seconds and retry."}), 429
        return jsonify({"error": "AI service temporarily unavailable. Please try again."}), 503
    except Exception as e:
        logging.error(f"AI Extraction error: {e}")
        return jsonify({"error": "Internal server error"}), 500
  

@main.route("/get_analogy", methods=["POST"])
def get_analogy():
    """
    Generates an analogy for a given problem statement.
    Accepts JSON or form with 'problem_text'.
    """
    try:
        data = request.get_json(silent=True)

        if data is not None:
            problem = (data.get("problem_text") or "").strip()
        else:
            problem = (request.form.get("problem_text") or "").strip()

        if not problem:
            return jsonify({"error": "No input provided"}), 400

        raw_analogy = extract_analogy_from_ai(problem)
        return jsonify({"analogy": raw_analogy})
    except APIError as e:
        logging.error(f"Gemini APIError in /get_analogy: {e}")
        code = getattr(e, "code", 500)
        return jsonify({"error": "Failed to generate analogy due to AI service issue."}), code if code in {402, 429} else 503
    except Exception as e:
        logging.error(f"Analogy error: {e}")
        return jsonify({"error": "Internal server error"}), 500


# ---------- multipart upload + analysis (text + optional file) ----------
@main.route("/analyze", methods=["POST"])
def analyze_with_optional_file():
    try:
        if request.content_length is not None and request.content_length > _MAX_REQUEST_BYTES:
            return jsonify({"error": "Upload too large."}), 413

        data = request.get_json(silent=True) if request.is_json else None

        raw_tags = []
        if data is not None and not request.files:
            problem_text = (data.get("problem_text") or "").strip()
            raw_tags = data.get("tags", []) or []
            subject = data.get("subject", "mechanics") # Catch the subject
        else:
            problem_text = (request.form.get("problem_text") or "").strip()
            subject = request.form.get("subject", "mechanics") # Catch the subject

        file_meta = {}
        tags = [str(x).lower() for x in raw_tags if isinstance(x, str)]

        image_path = None
        pdf_text = ""

        # Accept either 'problem_file' (your UI) or 'file' (common clients)
        f = None
        if "problem_file" in request.files and request.files["problem_file"].filename:
            f = request.files["problem_file"]
        elif "file" in request.files and request.files["file"].filename:
            f = request.files["file"]

        if f:
            safe_name = secure_filename(f.filename or "")
            if not safe_name:
                return jsonify({"error": "Invalid filename"}), 400

            # Enforce extension allow-list
            if "." not in safe_name:
                return jsonify({"error": "Unsupported file type"}), 415
            ext = safe_name.rsplit(".", 1)[-1].lower()
            if ext not in _ALLOWED_EXTS:
                return jsonify({"error": "Unsupported file type"}), 415

            # Peek at the first 16 bytes (a bit more robust)
            head = f.stream.read(16) or b""
            f.stream.seek(0, 0)

            if not _looks_like(ext, head):
                return jsonify({"error": "File signature mismatch"}), 415

            # Secure, unique name
            unique_name = f"{uuid.uuid4().hex}.{ext}"
            target_path = _UPLOAD_DIR / unique_name
            f.save(target_path)

            file_meta = {
                "original_name": safe_name,
                "stored_name": unique_name,
                "ext": ext,
                "size": target_path.stat().st_size,
            }

            # Tagging to indicate a figure/PDF was provided
            tags.append("figure-provided")
            if ext in {"png", "jpg", "jpeg", "gif"}:
                tags.append("image-upload")
                image_path = str(target_path)

            if ext == "pdf":
                tags.append("pdf-upload")
                # Try extracting text regardless of whether user typed something
                pdf_text = _extract_text_from_pdf(target_path) or ""
                if not pdf_text:
                    logging.info(
                        f"No text extracted from {target_path}; likely scanned or protected PDF."
                    )

        # Only allow known tags (defense-in-depth)
        tags = [t for t in tags if t in _ALLOWED_TAGS]

        # Decide final problem_text based on what we have
        typed = (problem_text or "")
        if pdf_text:
            if not typed or _looks_like_see_attached(typed):
                problem_text = f"{pdf_text}\n\n(Parsed from attached PDF.)"
            else:
                problem_text = (
                    f"{typed}\n\n---\nPDF excerpt:\n{pdf_text}\n(Parsed from attached PDF.)"
                )
        else:
            # No text extracted from PDF
            if not typed and f and file_meta.get("ext") == "pdf":
                return jsonify({
                    "error": (
                        "I couldn't extract text from the PDF. It may be a scanned (image-only) document. "
                        "Please paste the problem text or upload a text-based PDF."
                    ),
                    "file": file_meta,
                    "tags": tags
                }), 422

        # If there's an image but no text, we currently cannot analyze it
        if not problem_text and f and file_meta.get("ext") in {"png", "jpg", "jpeg", "gif"}:
            return jsonify({
                "error": (
                    "Right now I can’t read physics problems directly from images. "
                    "Please type the problem text or upload a PDF that contains selectable text."
                ),
                "file": file_meta,
                "tags": tags
            }), 422

        # If still nothing at all:
        if not problem_text and not f:
            return jsonify({"error": "No input provided"}), 400

        # Call concept extractor with text and tags
        extracted = []
        if problem_text:
            try:
                raw_output = extract_concepts_with_ai(
                    problem_text,
                    context_tags=tags,
                    image_path=image_path,  # will be None unless we had an image
                    subject=subject,
                )

                extracted = _parse_concepts_blocks(raw_output)
            except APIError as e:
                logging.error(f"Gemini APIError in /analyze: {e}")
                code = getattr(e, "code", 500)
                error_msg = (
                    "AI credit balance exhausted. Please check API account."
                    if code == 402 or "RESOURCE_EXHAUSTED" in str(e)
                    else "Rate limit exceeded. Please wait a moment."
                    if code == 429
                    else "AI service temporarily unavailable."
                )
                status_code = code if code in {402, 429} else 503
                return jsonify({"error": error_msg, "file": file_meta, "tags": tags}), status_code
            except Exception as e:
                logging.error(f"AI Extraction error in /analyze: {e}")
                # Return partial metadata so the UI can at least show the attachment
                return jsonify({
                    "error": "Analyzer failed. Please try again.",
                    "file": file_meta,
                    "tags": tags
                }), 500

        return jsonify({
            "ok": True,
            "concepts": extracted,
            "file": file_meta,
            "tags": tags,
        }), 200

    except Exception as e:
        logging.error(f"Analyze error: {e}")
        return jsonify({"error": "Internal server error"}), 500


# ---------- safe file serving ----------
@main.route("/uploads/<path:stored_name>", methods=["GET"])
def serve_uploaded(stored_name: str):
    # Only allow files that actually exist under _UPLOAD_DIR and have an allowed extension
    p = Path(stored_name)
    if p.name != stored_name:  # prevent traversal tricks
        return jsonify({"error": "Not found"}), 404

    ext = p.suffix.lstrip(".").lower()
    if ext not in _ALLOWED_EXTS:
        return jsonify({"error": "Not found"}), 404

    mimetype = _MIME_BY_EXT.get(ext, "application/octet-stream")
    try:
        return send_from_directory(
            str(_UPLOAD_DIR),
            stored_name,
            mimetype=mimetype,
            as_attachment=False,
        )
    except Exception:
        return jsonify({"error": "Not found"}), 404