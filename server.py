"""
PDF Toolkit backend — implements every tool your frontend marks
"(runs on your backend)". Deploy this, then set the deployed URL
in the app via the gear icon.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

app = FastAPI(title="PDF Toolkit Backend")

# Allow your frontend (any origin) to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")


def run(cmd: list[str], timeout: int = 120):
    """Run a subprocess and raise a readable error if it fails."""
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise HTTPException(status_code=500, detail=f"{cmd[0]} failed: {result.stderr[-800:]}")


def save_upload(upload: UploadFile, dest: Path):
    with open(dest, "wb") as f:
        shutil.copyfileobj(upload.file, f)


def workdir():
    return Path(tempfile.mkdtemp(prefix="pdftk_"))


# ---------------------------------------------------------------- OCR
@app.post("/ocr")
async def ocr_pdf(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.pdf"
    out = d / "out.pdf"
    save_upload(file, src)
    run(["ocrmypdf", "--skip-text", str(src), str(out)])
    return FileResponse(out, filename="searchable.pdf", media_type="application/pdf")


# ---------------------------------------------------------------- PDF/A
@app.post("/pdfa")
async def pdf_to_pdfa(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.pdf"
    out = d / "out.pdf"
    save_upload(file, src)
    run([
        "gs", "-dPDFA=2", "-dBATCH", "-dNOPAUSE", "-dNOOUTERSAVE",
        "-sColorConversionStrategy=UseDeviceIndependentColor",
        "-sDEVICE=pdfwrite", "-dPDFACompatibilityPolicy=1",
        f"-sOutputFile={out}", str(src),
    ])
    return FileResponse(out, filename="archive.pdf", media_type="application/pdf")


# ---------------------------------------------------------------- Repair
@app.post("/repair")
async def repair_pdf(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.pdf"
    out = d / "out.pdf"
    save_upload(file, src)
    run(["gs", "-o", str(out), "-sDEVICE=pdfwrite", str(src)])
    return FileResponse(out, filename="repaired.pdf", media_type="application/pdf")


# ---------------------------------------------------------------- Protect
@app.post("/protect")
async def protect_pdf(file: UploadFile = File(...), password: str = Form(...)):
    import pikepdf
    d = workdir()
    src = d / "in.pdf"
    out = d / "out.pdf"
    save_upload(file, src)
    with pikepdf.open(src) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(owner=password, user=password, R=6))
    return FileResponse(out, filename="protected.pdf", media_type="application/pdf")


# ---------------------------------------------------------------- Unlock (backend fallback)
@app.post("/unlock")
async def unlock_pdf(file: UploadFile = File(...), password: str = Form("")):
    import pikepdf
    d = workdir()
    src = d / "in.pdf"
    out = d / "out.pdf"
    save_upload(file, src)
    try:
        with pikepdf.open(src, password=password) as pdf:
            pdf.save(out)
    except pikepdf.PasswordError:
        raise HTTPException(status_code=400, detail="Wrong password.")
    return FileResponse(out, filename="unlocked.pdf", media_type="application/pdf")


# ---------------------------------------------------------------- Forms
@app.post("/forms")
async def fill_forms(file: UploadFile = File(...), fields: str = Form(...)):
    import json
    from pypdf import PdfReader, PdfWriter
    d = workdir()
    src = d / "in.pdf"
    out = d / "out.pdf"
    save_upload(file, src)
    data = json.loads(fields)  # {"FieldName": "value", ...}
    reader = PdfReader(str(src))
    writer = PdfWriter()
    writer.append(reader)
    for page in writer.pages:
        writer.update_page_form_field_values(page, data)
    with open(out, "wb") as f:
        writer.write(f)
    return FileResponse(out, filename="filled.pdf", media_type="application/pdf")


# ---------------------------------------------------------------- AI Summarizer
@app.post("/aisum")
async def ai_summarize(file: UploadFile = File(...)):
    from pypdf import PdfReader
    import anthropic
    if not ANTHROPIC_API_KEY:
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY not set on server.")
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    reader = PdfReader(str(src))
    text = "\n".join((p.extract_text() or "") for p in reader.pages)[:100000]
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        messages=[{"role": "user", "content": f"Summarize this document clearly and concisely:\n\n{text}"}],
    )
    summary = "".join(b.text for b in msg.content if b.type == "text")
    out = d / "summary.txt"
    out.write_text(summary, encoding="utf-8")
    return FileResponse(out, filename="summary.txt", media_type="text/plain")


# ---------------------------------------------------------------- Translate
@app.post("/translate")
async def translate_pdf(file: UploadFile = File(...), target_lang: str = Form(...)):
    from pypdf import PdfReader
    import anthropic
    if not ANTHROPIC_API_KEY:
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY not set on server.")
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    reader = PdfReader(str(src))
    text = "\n".join((p.extract_text() or "") for p in reader.pages)[:100000]
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4000,
        messages=[{"role": "user", "content": f"Translate the following document text to {target_lang}. Output only the translation:\n\n{text}"}],
    )
    translated = "".join(b.text for b in msg.content if b.type == "text")
    out = d / "translated.txt"
    out.write_text(translated, encoding="utf-8")
    return FileResponse(out, filename="translated.txt", media_type="text/plain")


# ---------------------------------------------------------------- Office <-> PDF (LibreOffice)
def libreoffice_convert(src: Path, out_dir: Path, target_ext: str):
    run(["soffice", "--headless", "--convert-to", target_ext, "--outdir", str(out_dir), str(src)], timeout=180)
    produced = list(out_dir.glob(f"*.{target_ext}"))
    if not produced:
        raise HTTPException(status_code=500, detail="Conversion produced no output file.")
    return produced[0]


@app.post("/word2pdf")
async def word_to_pdf(file: UploadFile = File(...)):
    d = workdir()
    src = d / file.filename
    save_upload(file, src)
    out = libreoffice_convert(src, d, "pdf")
    return FileResponse(out, filename="converted.pdf", media_type="application/pdf")


@app.post("/ppt2pdf")
async def ppt_to_pdf(file: UploadFile = File(...)):
    d = workdir()
    src = d / file.filename
    save_upload(file, src)
    out = libreoffice_convert(src, d, "pdf")
    return FileResponse(out, filename="converted.pdf", media_type="application/pdf")


@app.post("/xls2pdf")
async def xls_to_pdf(file: UploadFile = File(...)):
    d = workdir()
    src = d / file.filename
    save_upload(file, src)
    out = libreoffice_convert(src, d, "pdf")
    return FileResponse(out, filename="converted.pdf", media_type="application/pdf")


@app.post("/pdf2word")
async def pdf_to_word(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    out = libreoffice_convert(src, d, "docx")
    return FileResponse(out, filename="converted.docx",
                         media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.post("/pdf2ppt")
async def pdf_to_ppt(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    out = libreoffice_convert(src, d, "pptx")
    return FileResponse(out, filename="converted.pptx",
                         media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")


@app.post("/pdf2xls")
async def pdf_to_xls(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    out = libreoffice_convert(src, d, "xlsx")
    return FileResponse(out, filename="converted.xlsx",
                         media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/html2pdf")
async def html_to_pdf(file: UploadFile = File(...)):
    d = workdir()
    src = d / "in.html"
    save_upload(file, src)
    out = libreoffice_convert(src, d, "pdf")
    return FileResponse(out, filename="converted.pdf", media_type="application/pdf")


@app.get("/")
def health():
    return {"status": "ok"}