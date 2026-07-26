@app.post("/pdf2ppt")
async def pdf_to_ppt(file: UploadFile = File(...)):
    import fitz  # PyMuPDF
    from pptx import Presentation
    from pptx.util import Inches
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    doc = fitz.open(str(src))
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]
    for page in doc:
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        img_path = d / f"page_{page.number}.png"
        pix.save(str(img_path))
        slide = prs.slides.add_slide(blank_layout)
        slide.shapes.add_picture(str(img_path), 0, 0, width=prs.slide_width, height=prs.slide_height)
    out = d / "converted.pptx"
    prs.save(str(out))
    return FileResponse(out, filename="converted.pptx",
                         media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")
