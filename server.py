@app.post("/pdf2xls")
async def pdf_to_xls(file: UploadFile = File(...)):
    import pdfplumber
    from openpyxl import Workbook
    d = workdir()
    src = d / "in.pdf"
    save_upload(file, src)
    wb = Workbook()
    wb.remove(wb.active)
    with pdfplumber.open(str(src)) as pdf:
        for i, page in enumerate(pdf.pages):
            ws = wb.create_sheet(title=f"Page{i+1}"[:31])
            tables = page.extract_tables()
            if tables:
                row_idx = 1
                for table in tables:
                    for row in table:
                        for col_idx, val in enumerate(row, start=1):
                            ws.cell(row=row_idx, column=col_idx, value=val)
                        row_idx += 1
                    row_idx += 1
            else:
                text = page.extract_text() or ""
                for r, line in enumerate(text.split("\n"), start=1):
                    ws.cell(row=r, column=1, value=line)
    out = d / "converted.xlsx"
    wb.save(str(out))
    return FileResponse(out, filename="converted.xlsx",
                         media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
