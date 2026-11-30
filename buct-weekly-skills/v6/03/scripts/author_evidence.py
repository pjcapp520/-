"""Fill a missing author field using a reviewed, DOI-matched title-page byline."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata


def line_text(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def byline_words(text):
    # The page may put numeric affiliation markers between adjacent authors.
    return [w.casefold() for w in re.findall(r"[^\W\d_]+",text,re.UNICODE)
            if w.casefold() not in {"and","与","和"}]


def recover(record, item, folder):
    if record.get("author"):
        raise ValueError("author recovery only fills a missing field: "+record["id"])
    path=Path(folder,item["pdf"]).resolve()
    page=item["page"]
    if type(page) is not int or page<1:
        raise ValueError("author evidence requires a one-based physical PDF page")
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz=None
    if fitz:
        with fitz.open(path) as doc:
            if page>len(doc):
                raise ValueError("author-evidence page outside PDF")
            source=doc[page-1].get_text()
    else:
        tool=shutil.which("pdftotext")
        if not tool: raise ValueError("extracting a byline requires PyMuPDF or pdftotext")
        proc=subprocess.run([tool,"-f",str(page),"-l",str(page),str(path),"-"],capture_output=True,timeout=50)
        if proc.returncode:raise ValueError("author-evidence PDF page could not be read")
        source=proc.stdout.decode("utf-8",errors="replace")
    source=line_text(source)
    quote=line_text(item["byline"])
    doi=record.get("DOI","").lower().removeprefix("https://doi.org/")
    if not doi or not re.search(re.escape(doi)+r"(?![\w/-])",source,re.I):
        raise ValueError("record DOI not confirmed on the cited title page")
    if not quote or source.count(quote)!=1:
        raise ValueError("byline must quote one unique title-page span, including affiliations printed between names")
    authors=item["author"]
    if not isinstance(authors,list) or not authors:
        raise ValueError("expected an ordered CSL author list")
    names=[]
    for row in authors:
        if row.get("literal"): names.append(row["literal"])
        elif row.get("family"): names.append(" ".join(filter(None,(row.get("given"),row.get("non-dropping-particle"),row["family"],row.get("suffix")))))
        else:raise ValueError("author needs a literal name or a family name")
    if byline_words(" ".join(names))!=byline_words(quote):
        raise ValueError("author names or order disagree with the quoted byline")
    record["author"]=authors
    return {"field":"author","pdf":path.name,"page":page,"quote":quote,"doi":doi,
            "pdf_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
