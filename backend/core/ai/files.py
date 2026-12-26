from pathlib import Path
import io
import zipfile

from PIL import Image, UnidentifiedImageError

from .types import Attachment

MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 2000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 24 * 1024 * 1024
MAX_ARCHIVE_ENTRY_BYTES = 12 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MAX_EXTRACTED_TEXT_BYTES = 2 * 1024 * 1024
MAX_XLSX_SHEETS = 20
MAX_XLSX_ROWS = 10000
MAX_XLSX_COLUMNS = 100
MAX_XLSX_CELLS = 100000
MAX_PDF_PAGES = 100
MAX_PDF_PREVIEWS = 3
MAX_IMAGE_PIXELS = 40_000_000

ALLOWED_IMAGES = {"image/jpeg", "image/png", "image/webp"}
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".yaml", ".yml", ".xml", ".html", ".css", ".js", ".ts", ".py", ".sql"}
EXTENSION_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".pdf": "application/pdf"}


def _validate_binary_signature(name, mime, data):
    signatures = {
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
        "application/pdf": data.startswith(b"%PDF-"),
    }
    if mime in signatures and not signatures[mime]:
        raise ValueError(f"{name}: file content does not match its declared type.")
    if mime in ALLOWED_IMAGES:
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError(f"{name}: image dimensions exceed the 40 megapixel limit.")
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise ValueError(f"{name}: image data is corrupt or incomplete.") from exc


def _inspect_ooxml_archive(name, data, required_member):
    """Reject malformed or resource-amplifying OOXML ZIP containers before parsing."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if not members or len(members) > MAX_ARCHIVE_ENTRIES:
                raise ValueError(f"{name}: Office archive contains too many entries.")
            names = set()
            total_uncompressed = 0
            for member in members:
                member_name = member.filename.replace("\\", "/")
                parts = member_name.split("/")
                if member_name.startswith("/") or (parts and len(parts[0]) >= 2 and parts[0][1] == ":") or any(part == ".." for part in parts):
                    raise ValueError(f"{name}: Office archive contains an unsafe path.")
                if member_name in names:
                    raise ValueError(f"{name}: Office archive contains duplicate entries.")
                names.add(member_name)
                if member.flag_bits & 0x1:
                    raise ValueError(f"{name}: encrypted Office archives are not supported.")
                if member.file_size > MAX_ARCHIVE_ENTRY_BYTES:
                    raise ValueError(f"{name}: an Office archive entry is too large.")
                total_uncompressed += member.file_size
                if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                    raise ValueError(f"{name}: Office archive expands beyond the safety limit.")
                if member.file_size and not member.compress_size:
                    raise ValueError(f"{name}: Office archive has an invalid compression size.")
                if member.compress_size and member.file_size / member.compress_size > MAX_COMPRESSION_RATIO:
                    raise ValueError(f"{name}: Office archive compression ratio is too high.")
            if "[Content_Types].xml" not in names or required_member not in names:
                raise ValueError(f"{name}: file is not a valid supported Office document.")

            # Validate CRCs and reject DTD/entity declarations before XML parsers see the data.
            for member in members:
                if member.is_dir():
                    continue
                try:
                    raw = archive.read(member)
                except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
                    raise ValueError(f"{name}: Office archive integrity check failed.") from exc
                if member.filename.lower().endswith(".xml"):
                    upper = raw.upper()
                    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
                        raise ValueError(f"{name}: XML DTD and entity declarations are not supported.")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{name}: invalid Office archive.") from exc


def _extract_docx(name, data):
    from docx import Document

    _inspect_ooxml_archive(name, data, "word/document.xml")
    try:
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        document = Document(io.BytesIO(data))
        sections = []
        for child in document.element.body.iterchildren():
            if child.tag == qn("w:p"):
                paragraph = Paragraph(child, document)
                if paragraph.text.strip():
                    sections.append(paragraph.text)
            elif child.tag == qn("w:tbl"):
                table = Table(child, document)
                for row in table.rows:
                    sections.append("\t".join(cell.text for cell in row.cells))
        text = "\n".join(sections)
    except Exception as exc:
        raise ValueError(f"{name}: could not safely read this DOCX document.") from exc
    if len(text.encode("utf-8")) > MAX_EXTRACTED_TEXT_BYTES:
        raise ValueError(f"{name}: extracted document text exceeds the 2 MB limit.")
    return text


def _extract_xlsx(name, data):
    from openpyxl import load_workbook

    _inspect_ooxml_archive(name, data, "xl/workbook.xml")
    book = None
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
        if len(book.worksheets) > MAX_XLSX_SHEETS:
            raise ValueError(f"{name}: workbook contains too many worksheets.")
        sections = []
        total_cells = 0
        total_text_bytes = 0
        for sheet in book.worksheets:
            rows = sheet.max_row or 0
            columns = sheet.max_column or 0
            if rows > MAX_XLSX_ROWS or columns > MAX_XLSX_COLUMNS:
                raise ValueError(f"{name}: worksheet dimensions exceed the extraction limits.")
            total_cells += rows * columns
            if total_cells > MAX_XLSX_CELLS:
                raise ValueError(f"{name}: workbook contains too many cells to extract safely.")
            lines = []
            for row in sheet.iter_rows(values_only=True, max_row=rows, max_col=columns):
                line = "\t".join("" if value is None else str(value) for value in row)
                total_text_bytes += len(line.encode("utf-8")) + 1
                if total_text_bytes > MAX_EXTRACTED_TEXT_BYTES:
                    raise ValueError(f"{name}: extracted workbook text exceeds the 2 MB limit.")
                lines.append(line)
            sections.append(f"[Sheet: {sheet.title}]\n" + "\n".join(lines))
        return "\n".join(sections)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"{name}: could not safely read this XLSX workbook.") from exc
    finally:
        if book is not None:
            book.close()


def _extract_pdf(name, data):
    import pymupdf as fitz

    try:
        with fitz.open(stream=data, filetype="pdf") as document:
            if document.is_encrypted:
                raise ValueError(f"{name}: encrypted PDFs are not supported.")
            total = document.page_count
            if not total:
                raise ValueError(f"{name}: PDF contains no pages.")
            pages = []
            previews = []
            preview_pages = []
            scanned = []
            visual = []
            size = 0
            for index in range(min(total, MAX_PDF_PAGES)):
                page = document[index]
                text = page.get_text("text", sort=True).strip()
                if not text:
                    scanned.append(index + 1)
                try:
                    has_images = bool(page.get_images())
                except (RuntimeError, ValueError):
                    has_images = False
                if has_images:
                    visual.append(index + 1)
                if text:
                    entry = f"[Page {index + 1}]\n{text}"
                    if size + len(entry.encode("utf-8")) > MAX_EXTRACTED_TEXT_BYTES:
                        break
                    pages.append(entry)
                    size += len(entry.encode("utf-8"))
            for page_number in list(dict.fromkeys(scanned + visual))[:MAX_PDF_PREVIEWS]:
                page = document[page_number - 1]
                if page.rect.width * page.rect.height <= 36_000_000 and max(page.rect.width, page.rect.height) <= 16000:
                    scale = min(1.6, 1300 / max(page.rect.width, page.rect.height, 1))
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                    previews.append(pixmap.tobytes("png"))
                    preview_pages.append(page_number)
            text = "\n\n".join(pages)
            note = f"PDF: {total} page(s); extracted text from up to {min(total, MAX_PDF_PAGES)} pages."
            if total > MAX_PDF_PAGES:
                note += f" The remaining {total - MAX_PDF_PAGES} pages were not read."
            if scanned:
                note += f" No extractable text on page(s): {', '.join(map(str, scanned[:15]))}."
            if visual:
                note += f" Image-bearing page(s): {', '.join(map(str, visual[:15]))}."
            if previews:
                note += f" Page preview(s) supplied for visual inspection: {', '.join(map(str, preview_pages))}."
            if len(text) > 100000:
                note += " Extracted text is truncated to 100000 characters for model input."
            if not text and not previews:
                note += " No readable text or safe page preview was available."
            return text, previews, note, preview_pages
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"{name}: could not safely read this PDF.") from exc


def _text_attachment(name, text):
    if len(text.encode("utf-8")) > MAX_EXTRACTED_TEXT_BYTES:
        raise ValueError(f"{name}: extracted text exceeds the 2 MB limit.")
    return Attachment(name=name, mime_type="text/plain", data=f"\n--- {name} ---\n{text}".encode(), text=text)


def prepare_upload(upload):
    name = Path(upload.name).name
    suffix = Path(name).suffix.lower()
    if upload.size > MAX_FILE_BYTES:
        raise ValueError(f"{name}: file exceeds the 12 MB limit.")
    data = upload.read()
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{name}: file exceeds the 12 MB limit.")
    mime = (upload.content_type or "").lower()
    if mime in {"image/jpg", "image/pjpeg"}:
        mime = "image/jpeg"
    if mime in {"", "application/octet-stream"} and suffix in EXTENSION_MIME:
        mime = EXTENSION_MIME[suffix]
    if mime in ALLOWED_IMAGES or mime == "application/pdf":
        _validate_binary_signature(name, mime, data)
        if mime == "application/pdf":
            text, previews, note, preview_pages = _extract_pdf(name, data)
            return Attachment(name=name, mime_type=mime, data=data, text=text, previews=previews, note=note, preview_pages=preview_pages)
        return Attachment(name=name, mime_type=mime, data=data)
    if suffix in TEXT_EXTENSIONS:
        try:
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            text = data.decode(encoding)
        except UnicodeDecodeError as exc:
            raise ValueError(f"{name}: text file must be UTF-8 or UTF-16 with a BOM.") from exc
        return _text_attachment(name, text)
    if suffix == ".docx":
        return _text_attachment(name, _extract_docx(name, data))
    if suffix == ".xlsx":
        return _text_attachment(name, _extract_xlsx(name, data))
    raise ValueError(f"{name}: unsupported file type. Use images, PDF, DOCX, XLSX, TXT, CSV, JSON or Markdown.")


def attachment_content(attachment):
    """Text and visual fallback for providers without native PDF input."""
    if attachment.mime_type == "application/pdf":
        if attachment.text:
            yield "text", attachment.name, f"\n\nAttachment {attachment.name}:\n{attachment.note}\n{attachment.text[:100000]}"
        else:
            yield "text", attachment.name, f"\n\nAttachment {attachment.name}: {attachment.note}"
        for index, preview in enumerate(attachment.previews):
            page = attachment.preview_pages[index] if index < len(attachment.preview_pages) else index + 1
            yield "image", f"{attachment.name} page {page}", preview
    elif attachment.mime_type.startswith("image/"):
        yield "image", attachment.name, attachment.data
    elif attachment.mime_type.startswith("text/") or attachment.mime_type == "application/json":
        yield "text", attachment.name, f"\n\nAttachment {attachment.name}:\n{attachment.data.decode('utf-8', 'replace')[:100000]}"
    else:
        yield "text", attachment.name, f"Attachment {attachment.name} ({attachment.mime_type}) was not parsed; do not claim to have read it."
