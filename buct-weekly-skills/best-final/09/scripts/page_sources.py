"""Read physical PDF blocks or numbered text lines without inventing JATS identifiers."""
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET


def source_blocks(path, raw):
    native, locations, warnings = [], {}, []
    metadata = {}
    def add(key, value, locator, **extra):
        if value.strip():
            native.append((key, "", value.strip()))
            locations[key] = {"locator":locator, **extra}

    if path.suffix.lower() != ".pdf":
        lines = raw.decode("utf-8-sig").splitlines()
        start = 0
        for i, line in enumerate([*lines, ""]):
            if not line.strip():
                if i > start:
                    add(f"lines-{start+1}-{i}", "\n".join(lines[start:i]), f"{path.name}, lines {start+1}–{i}",
                        locator_kind="text_lines", first_line=start+1,last_line=i)
                start = i+1
        return metadata,native,locations,warnings
    if not raw.startswith(b"%PDF-"):
        raise ValueError(f"{path.name}: invalid PDF header")
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz = None
    if fitz:
        with fitz.open(stream=raw,filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError(f"{path.name}: password-protected PDF")
            if (title := ((doc.metadata or {}).get("title") or "").strip()):
                metadata["title"] = title
            for page in doc:
                n = page.number+1
                blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
                if not blocks:
                    warnings.append(f"physical page {n} has no selectable text; inspect page image or run OCR")
                for b in blocks:
                    k = int(b[5])+1
                    add(f"pdf-p{n:04}-b{k:04}", b[4], f"{path.name}, physical page {n}, text block {k}",
                        locator_kind="pdf_block",physical_page=n,bbox_pt=[round(v,2) for v in b[:4]])
    else:
        tool = shutil.which("pdftotext")
        if not tool:
            raise ValueError("PDF input requires PyMuPDF or Poppler pdftotext; native XML and JSON need only Python")
        result = subprocess.run([tool,"-bbox-layout",str(Path(path).resolve()),"-"],capture_output=True,timeout=120)
        if result.returncode:
            raise ValueError(f"{path.name}: Poppler extraction failed: "+result.stderr.decode(errors="replace")[:300])
        for n,pg in enumerate(ET.fromstring(result.stdout).iterfind(".//{*}page"),1):
            items=pg.findall(".//{*}block")
            if not items:
                warnings.append(f"physical page {n} has no selectable text; inspect page image or run OCR")
            for k,block in enumerate(items,1):
                value="\n".join(" ".join(w.text or "" for w in line.findall("{*}word"))
                                for line in block.findall("{*}line"))
                coords=[float(block.attrib[x]) for x in ("xMin","yMin","xMax","yMax")]
                add(f"pdf-p{n:04}-b{k:04}",value,f"{path.name}, physical page {n}, text block {k}",
                    locator_kind="pdf_block",physical_page=n,bbox_pt=coords)
    return metadata,native,locations,warnings
