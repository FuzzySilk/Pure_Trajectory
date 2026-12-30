"""Page-labelled text extraction in a short-lived worker. Never retain the binary upload."""
import base64
import binascii
import io
import json
import subprocess
import sys
from pathlib import Path


def extract(raw):
    from pypdf import PdfReader
    doc = PdfReader(io.BytesIO(raw))
    if doc.is_encrypted:
        raise ValueError("Use an unlocked PDF.")
    if not 1 <= len(doc.pages) <= 100:
        raise ValueError("Use a PDF of one to 100 pages.")
    pages, skipped, length = [], [], 0
    for index, page in enumerate(doc.pages, 1):
        body = page.extract_text().replace("\x00", "").strip()
        if not body:
            skipped.append(index)
            body = "[No selectable text on this page]"
        labelled = f"[Page {index}]\n{body}"
        length += len(labelled) + 2
        if length > 250000:
            raise ValueError("The extracted text is too long. Split the PDF into smaller files.")
        pages.append(labelled)
    if len(skipped) == len(pages):
        raise ValueError("This PDF has no selectable text. Use OCR first or paste your notes.")
    return {"content": "\n\n".join(pages), "pages": len(pages), "skipped": skipped}


def convert(body):
    if not body.name.lower().endswith(".pdf") or len(body.name) > 236:
        raise ValueError("Choose a PDF with a shorter filename.")
    try:
        raw = base64.b64decode(body.encoded, validate=True)
    except binascii.Error:
        raise ValueError("Upload a readable PDF.") from None
    if not raw.startswith(b"%PDF-") or len(raw) > 4_000_000:
        raise ValueError("Use a valid PDF of up to 4 MB.")
    try:
        proc = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve())],
                              input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=20, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        result = json.loads(proc.stdout)
    except (subprocess.SubprocessError, ValueError, OSError):
        raise ValueError("PDF extraction failed. Try a smaller text-based PDF.") from None
    if "error" in result:
        raise ValueError(result["error"])
    return dict(result, name=body.name + ".txt")


if __name__ == "__main__":
    try:
        result = extract(sys.stdin.buffer.read(4_000_001))
    except ImportError:
        result = {"error": "Install the project's requirements to enable PDF extraction."}
    except ValueError as exc:
        result = {"error": str(exc) if type(exc) is ValueError and str(exc).startswith(("Use ", "The extracted", "This PDF"))
                  else "The PDF is damaged or unreadable."}
    except Exception:
        result = {"error": "The PDF is damaged or unreadable."}
    print(json.dumps(result))
