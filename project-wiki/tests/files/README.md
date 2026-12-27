# The invented documents

Every name, place and rule in these files is invented. They describe pickup lockers for the reserved items of a library.

| File | Made by |
|---|---|
| `prd-v1.docx`, `prd-v2.docx` | LibreOffice 26.8.4, from what `src/make_prd.py` writes |
| `prd-v1.pdf` | LibreOffice, from `prd-v1.docx` |
| `locked.pdf` | LibreOffice, with the password `elm` |
| `requirements-v1.xlsx`, `requirements-v2.xlsx` | LibreOffice, from what `src/make_requirements.py` writes, in the columns of a requirements tool's Excel export |
| `desk-rules.docx`, `desk-rules.xlsx` | LibreOffice, from `src/desk-rules.fodt` and `src/desk-rules.fods`: words crossed out by a style, by a cell and by a rule, numbers that Word makes, links, a text box |
| `requirements-old.xls` | LibreOffice, from `requirements-v1.xlsx`, in the format of Excel 97 |
| `retention.pdf`, `scan.pdf` | Chrome's print to PDF, from `src/retention.html` and `src/scan.html`. `scan.pdf` holds a picture and no text |
| `door-screen.png`, `door-screen-v2.png`, `attachments/98310.png` | Chrome's screenshot of `src/door-screen.html`. In the second, two of its texts are changed |
| `glossary.html` | By hand, in the shape of a Confluence HTML export |
| `security-review.doc` | By hand, in the shape of a Confluence Word export, which is a web page in a mail container |
| `issues.csv` | By hand, in the shape of a Jira CSV export with its repeated columns |
| `rollout.md`, `meeting.txt`, `supplier-mail.txt` | By hand |

A file made by hand shows what the reader does with that shape. It cannot show that a real export has no other shape.

## Make them again

```
python3 src/make_prd.py 1 > prd-v1.fodt
python3 src/make_requirements.py .
soffice --headless --convert-to docx prd-v1.fodt
soffice --headless --convert-to xlsx requirements-v1.fods
soffice --headless --convert-to 'pdf:writer_pdf_Export:{"EncryptFile":{"type":"boolean","value":"true"},"DocumentOpenPassword":{"type":"string","value":"elm"}}' prd-v1.docx
chrome --headless --generate-pdf-document-outline --no-pdf-header-footer --print-to-pdf=retention.pdf file://$PWD/src/retention.html
```

- Print without header and footer: Chrome writes the file's path on your computer into them.
- Set `TZ=UTC` for LibreOffice: a PDF holds your time zone.
- The edits between two versions are typed out in the two scripts and again in `../test_versions.py`.
