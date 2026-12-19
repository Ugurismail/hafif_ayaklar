"""PDF projection of our generated Word document, not a general DOCX converter."""

import gc
import logging
from html import escape
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
import re
import subprocess
import sys
import time
import unicodedata
import zipfile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from lxml import etree

from .pdf_layout import split_inline_html

ROOT = Path(__file__).resolve().parent.parent
ASSET_ROOT = 'https://paper.invalid/'
FONT_FILES = ('EBGaramond-Variable.ttf', 'EBGaramond-Italic-Variable.ttf', 'DejaVuSans.ttf')
NS = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
MAX_DOCUMENT_BYTES = 32 * 1024 * 1024
PDF_TIMEOUT_SECONDS = 60
# Bound the layout cost of a single note before trying page-bottom placement.
MAX_FOOTNOTE_CHARACTERS = 8000
logger = logging.getLogger(__name__)
RENDER_TIMING_LINE = re.compile(
    r'PDF (?:projection loaded; paragraphs=\d+; notes=\d+'
    r'|layout pass \d+ (?:started|finished; pages=\d+)'
    r'|written; bytes=\d+|note verification finished); elapsed=\d+\.\d+s'
)


def _worker_diagnostics(stderr):
    """Keep native tracebacks in private logs, not in the download response."""
    if not stderr:
        return '(no stderr)'
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', errors='replace')
    return ''.join(c for c in stderr[-8192:] if c in '\n\t' or ord(c) >= 32)


class PDFExportError(Exception):
    pass


# These faces have outlines in the bundled DejaVu Sans. Some platforms otherwise
# embed color bitmaps which PDFium cannot read as text. Preserve explicit emoji
# presentation and joined sequences.
_TEXT_FACES = re.compile(
    r'(?<!\u200d)[\U0001f600-\U0001f623\U0001f625-\U0001f62b\U0001f62d-\U0001f640\U0001f643]'
    r'(?![\ufe0e\ufe0f\u200d\U0001f3fb-\U0001f3ff])'
)


def _note_html(text):
    return escape(_TEXT_FACES.sub(r'\g<0>' + '\ufe0e', text))


def _normalize_note_text(text):
    # Discretionary hyphens, zero-width spaces and bidi controls have no glyph
    # in extracted PDF text. Ignore them for comparison, not in the document.
    return ''.join(c for c in unicodedata.normalize('NFKC', text)
                   if not c.isspace() and c != '\ufe0e' and unicodedata.category(c) != 'Cf')


def _safe_link(url):
    if not url or any(ord(c) < 32 for c in url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme in {'http', 'https'} and parsed.netloc:
        return url
    if parsed.scheme == 'mailto' and parsed.path:
        return url
    return None


def _inherited(paragraph, owner, name):
    value = getattr(getattr(paragraph, owner), name) if owner == 'paragraph_format' else None
    if value is not None:
        return value
    style = paragraph.style
    while style is not None:
        value = getattr(getattr(style, owner), name)
        if value is not None:
            return value
        style = style.base_style
    return None


def _paragraph_css(paragraph):
    declarations = []
    for name, css_name in (
        ('left_indent', 'margin-left'), ('right_indent', 'margin-right'),
        ('first_line_indent', 'text-indent'), ('space_before', 'margin-top'),
        ('space_after', 'margin-bottom'),
    ):
        value = _inherited(paragraph, 'paragraph_format', name)
        if value is not None:
            declarations.append(f'{css_name}:{value.pt:g}pt')
    alignment = _inherited(paragraph, 'paragraph_format', 'alignment')
    alignments = {WD_ALIGN_PARAGRAPH.LEFT: 'left', WD_ALIGN_PARAGRAPH.CENTER: 'center',
                  WD_ALIGN_PARAGRAPH.RIGHT: 'right', WD_ALIGN_PARAGRAPH.JUSTIFY: 'justify'}
    if alignment in alignments:
        declarations.append(f'text-align:{alignments[alignment]}')
    spacing = _inherited(paragraph, 'paragraph_format', 'line_spacing')
    if spacing is not None:
        declarations.append(f'line-height:{spacing.pt:g}pt' if hasattr(spacing, 'pt') else f'line-height:{spacing:g}')
    for name, css_name in (('keep_with_next', 'break-after'), ('keep_together', 'break-inside')):
        if _inherited(paragraph, 'paragraph_format', name):
            declarations.append(f'{css_name}:avoid')
    if _inherited(paragraph, 'paragraph_format', 'page_break_before'):
        declarations.append('break-before:page')
    size = _inherited(paragraph, 'font', 'size')
    if size is not None:
        declarations.append(f'font-size:{size.pt:g}pt')
    if _inherited(paragraph, 'font', 'bold'):
        declarations.append('font-weight:bold')
    if _inherited(paragraph, 'font', 'italic'):
        declarations.append('font-style:italic')
    return ';'.join(declarations)


class _WordProjection:
    def __init__(self, document_bytes):
        self.document = Document(BytesIO(document_bytes))
        self.assets = {}
        self.notes = {}
        self.note_marks = {}
        self._paragraph_css_cache = {}
        with zipfile.ZipFile(BytesIO(document_bytes)) as archive:
            if 'word/footnotes.xml' in archive.namelist():
                root = etree.fromstring(archive.read('word/footnotes.xml'),
                                        etree.XMLParser(resolve_entities=False, no_network=True))
                for note in root.findall('w:footnote', NS):
                    if int(note.get(qn('w:id'))) > 0:
                        self.notes[note.get(qn('w:id'))] = ''.join(note.itertext()).strip()
        self.note_marks = {note_id: '*' for note_id in self.notes}
        self.endnote_ids = {note_id for note_id, text in self.notes.items()
                            if len(text) > MAX_FOOTNOTE_CHARACTERS}

    def move_notes_to_end(self, note_ids):
        self.endnote_ids.update(note_ids)
        self.note_marks = {key: value for key, value in self.note_marks.items()
                           if key not in self.endnote_ids}

    def paragraph_css(self, paragraph):
        properties = paragraph._p.pPr
        key = (paragraph.style.style_id,
               etree.tostring(properties) if properties is not None else b'')
        if key not in self._paragraph_css_cache:
            self._paragraph_css_cache[key] = _paragraph_css(paragraph)
        return self._paragraph_css_cache[key]

    def fetch_asset(self, url, *args, **kwargs):
        # Never delegate to a network/file fetcher, including for nested SVG/CSS.
        if url not in self.assets:
            raise ValueError('PDF resource is not a generated document asset')
        data, mime_type = self.assets[url]
        return {'string': data, 'mime_type': mime_type}

    def _image(self, drawing):
        blips = drawing.xpath('.//a:blip')
        extents = drawing.xpath('.//wp:extent')
        if not blips or not extents:
            return ''
        relationship_id = blips[0].get(qn('r:embed'))
        part = self.document.part.related_parts.get(relationship_id)
        if part is None or part.content_type not in {'image/png', 'image/jpeg'}:
            return ''
        url = ASSET_ROOT + f'image-{relationship_id}'
        self.assets[url] = (part.blob, part.content_type)
        width = int(extents[0].get('cx')) / 12700
        height = int(extents[0].get('cy')) / 12700
        descriptions = drawing.xpath('.//wp:docPr')
        alt = descriptions[0].get('descr', '') if descriptions else ''
        return f'<img src="{url}" alt="{escape(alt, quote=True)}" style="width:{width:g}pt;height:{height:g}pt">'

    def _run(self, run):
        pieces = []
        for child in run:
            if child.tag == qn('w:t'):
                pieces.append(escape(child.text or ''))
            elif child.tag == qn('w:tab'):
                pieces.append('<span class="tab">&#160;</span>')
            elif child.tag == qn('w:br') and child.get(qn('w:type')) != 'page':
                pieces.append('<br>')
            elif child.tag == qn('w:drawing'):
                pieces.append(self._image(child))
            elif child.tag == qn('w:footnoteReference'):
                note_id = child.get(qn('w:id'))
                text = self.notes.get(note_id, '')
                mark = self.note_marks.get(note_id, '*')
                if note_id in self.endnote_ids:
                    pieces.append(f'<sup id="note-call-{note_id}" class="endnote-call"><a href="#note-body-{note_id}">[{note_id}]</a></sup>')
                else:
                    pieces.append(f'<span id="note-call-{note_id}"><span class="footnote" data-note-id="{note_id}" data-note-mark="{escape(mark, quote=True)}">{_note_html(text)}</span></span>')
        text = ''.join(pieces)
        properties = run.find(qn('w:rPr'))
        if properties is None:
            return text
        declarations = []
        for tag, css in (('b', 'font-weight:bold'), ('i', 'font-style:italic')):
            prop = properties.find(qn('w:' + tag))
            if prop is not None and prop.get(qn('w:val'), '1') not in {'0', 'false', 'off'}:
                declarations.append(css)
        size = properties.find(qn('w:sz'))
        if size is not None:
            declarations.append(f'font-size:{int(size.get(qn("w:val"))) / 2:g}pt')
        color = properties.find(qn('w:color'))
        if color is not None and re.fullmatch(r'[0-9a-fA-F]{6}', color.get(qn('w:val'), '')):
            declarations.append(f'color:#{color.get(qn("w:val"))}')
        return f'<span style="{";".join(declarations)}">{text}</span>' if declarations else text

    def _inline(self, paragraph):
        pieces = []
        for child in paragraph._p:
            if child.tag == qn('w:r'):
                pieces.append(self._run(child))
            elif child.tag == qn('w:hyperlink'):
                text = ''.join(self._run(run) for run in child.findall(qn('w:r')))
                anchor = child.get(qn('w:anchor'))
                if anchor and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', anchor):
                    href = '#' + anchor
                else:
                    rel = self.document.part.rels.get(child.get(qn('r:id')))
                    href = _safe_link(rel.target_ref) if rel is not None and rel.is_external else None
                pieces.append(f'<a href="{escape(href, quote=True)}">{text}</a>' if href else text)
        return ''.join(pieces)

    def html(self):
        pieces = []
        for paragraph in self.document.paragraphs:
            if paragraph._p.xpath('.//w:br[@w:type="page"]'):
                pieces.append('<div class="page-break"></div>')
                continue
            if paragraph._p.xpath('./w:pPr/w:pBdr'):
                pieces.append('<hr>')
                continue
            content = self._inline(paragraph)
            if not content:
                continue
            name = paragraph.style.name
            heading = re.fullmatch(r'Heading ([1-9])', name)
            tag = f'h{min(int(heading.group(1)), 6)}' if heading else 'p'
            attributes = []
            if heading:
                attributes.append(f'role="heading" aria-level="{heading.group(1)}"')
            bookmarks = paragraph._p.findall(qn('w:bookmarkStart'))
            if bookmarks:
                attributes.append(f'id="{escape(bookmarks[0].get(qn("w:name")), quote=True)}"')
            class_name = {
                'Paper TOC Heading': 'toc-heading', 'Paper TOC Entry': 'toc-entry',
                'Paper Numbered Item': 'numbered', 'Paper Bibliography': 'bibliography',
                'Paper Quote': 'quote', 'Caption': 'caption',
            }.get(name, 'body')
            if name == 'Paper Numbered Item':
                # Word uses a hanging tab; keep marker/content in separate columns.
                marker, separator, remainder = content.partition('<span class="tab">&#160;</span>')
                if separator:
                    content = f'<span class="marker">{marker}</span><span>{remainder}</span>'
            css = self.paragraph_css(paragraph)
            if name == 'Paper Numbered Item':
                left = _inherited(paragraph, 'paragraph_format', 'left_indent')
                hanging = _inherited(paragraph, 'paragraph_format', 'first_line_indent')
                if left is not None and hanging is not None:
                    css += f';padding-left:{max(0, left.pt + hanging.pt):g}pt'
            fragments = split_inline_html(content) if class_name in {'body', 'quote'} and not heading else [content]
            for index, fragment in enumerate(fragments):
                fragment_css = css
                if index:
                    fragment_css += ';text-indent:0;margin-top:0'
                if index < len(fragments) - 1:
                    fragment_css += ';margin-bottom:0'
                fragment_attributes = attributes if not index else []
                pieces.append(f'<{tag} class="{class_name}" style="{fragment_css}" {" ".join(fragment_attributes)}>{fragment}</{tag}>')
        if self.endnote_ids:
            pieces.append('<section class="endnotes"><h1>Notlar</h1>')
            for note_id, text in self.notes.items():
                if note_id not in self.endnote_ids:
                    continue
                fragments = split_inline_html(_note_html(text))
                for index, fragment in enumerate(fragments):
                    anchor = f'id="note-body-{note_id}"' if not index else ''
                    label = f'<a class="note-backlink" href="#note-call-{note_id}">[{note_id}]</a> ' if not index else ''
                    spacing = 'margin-bottom:0' if index < len(fragments) - 1 else ''
                    pieces.append(f'<p class="endnote" data-note-id="{note_id}" {anchor} style="{spacing}">{label}{fragment}</p>')
            pieces.append('</section>')
        title = escape(self.document.core_properties.title or 'Entryler')
        author = escape(self.document.core_properties.author or '', quote=True)
        return f'<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>{title}</title><meta name="author" content="{author}"></head><body>{"".join(pieces)}</body></html>'


def _render_pdf(document_bytes):
    from weasyprint import CSS, HTML
    from weasyprint.urls import URLFetcher, URLFetcherResponse
    from weasyprint.text.fonts import FontConfiguration

    started = time.monotonic()
    projection = _WordProjection(document_bytes)
    logger.info('PDF projection loaded; paragraphs=%s; notes=%s; elapsed=%.2fs',
                len(projection.document.paragraphs), len(projection.notes), time.monotonic() - started)
    for filename in FONT_FILES:
        projection.assets[ASSET_ROOT + filename] = ((ROOT / 'static/fonts' / filename).read_bytes(), 'font/ttf')
    class DocumentAssets(URLFetcher):
        def fetch(self, url, headers=None):
            resource = projection.fetch_asset(url)
            return URLFetcherResponse(url, resource['string'], {'Content-Type': resource['mime_type']})

    fetcher = DocumentAssets(fail_on_errors=True)
    font_config = FontConfiguration()
    css = CSS(string=(ROOT / 'static/css/paper_pdf.css').read_text(encoding='utf-8'),
              url_fetcher=fetcher, font_config=font_config)
    # Reuse decoded images when footnote placement needs another layout pass.
    # The cache belongs only to this export, never to another user's document.
    image_cache = {}
    projection.move_notes_to_end(projection.endnote_ids)
    for attempt in range(8):
        logger.info('PDF layout pass %s started; elapsed=%.2fs', attempt + 1, time.monotonic() - started)
        document = HTML(string=projection.html(), url_fetcher=fetcher).render(
            stylesheets=[css], font_config=font_config, cache=image_cache,
        )
        logger.info('PDF layout pass %s finished; pages=%s; elapsed=%.2fs',
                    attempt + 1, len(document.pages), time.monotonic() - started)
        misplaced = _unplaced_note_ids(document, projection.notes)
        if misplaced:
            recoverable = misplaced - projection.endnote_ids
            if not recoverable:
                raise PDFExportError('PDF notlarının sayfa yerleşimi doğrulanamadı. Word biçimini kullanabilirsiniz.')
            logger.info('Moving %s unplaced notes to the notes section', len(recoverable))
            projection.move_notes_to_end(recoverable)
            del document
            gc.collect()
            continue
        marks = {}
        for page in document.pages:
            note_ids = sorted(int(name.removeprefix('note-call-')) for name in page.anchors
                              if name.startswith('note-call-') and name.removeprefix('note-call-') not in projection.endnote_ids)
            for index, note_id in enumerate(note_ids):
                marks[str(note_id)] = ('*', '†', '‡', '§', '‖', '¶')[index % 6] * (index // 6 + 1)
        if marks == projection.note_marks:
            pdf = document.write_pdf()
            logger.info('PDF written; bytes=%s; elapsed=%.2fs', len(pdf), time.monotonic() - started)
            # Drop layout trees before the independent text verification pass.
            del document
            gc.collect()
            missing = _missing_note_ids(pdf, projection.notes)
            if missing:
                recoverable = missing - projection.endnote_ids
                logger.warning('PDF note text mismatch; notes=%s; lengths=%s',
                               sorted(missing), [len(projection.notes[key]) for key in sorted(missing)])
                if not recoverable:
                    raise PDFExportError('PDF notlarının tam metni doğrulanamadı. Word biçimini kullanabilirsiniz.')
                projection.move_notes_to_end(recoverable)
                continue
            logger.info('PDF note verification finished; elapsed=%.2fs', time.monotonic() - started)
            return pdf
        projection.note_marks = marks
        # Do not keep both full layouts alive while recalculating note marks.
        del document
        gc.collect()
    raise PDFExportError('PDF dipnot yerleşimi tamamlanamadı. Word biçimini kullanabilirsiniz.')


def _unplaced_note_ids(document, notes):
    """Check actual text bounds: PDF extraction also includes off-page text.

    WeasyPrint is pinned; keep its layout-tree access in this single adapter.
    Only generated note text is inspected, not body paragraphs or page numbers.
    """
    expected = {key for key, text in notes.items() if _normalize_note_text(text)}
    if not expected:
        return set()
    rendered = {key: [] for key in expected}
    misplaced = set()
    for page in document.pages:
        root = page._page_box
        left, top = root.content_box_x(), root.content_box_y()
        right, bottom = left + root.width, top + root.height
        for box in root.descendants():
            if not getattr(box, 'text', '') or box.element is None or '::' in (box.element_tag or ''):
                continue
            note_id = box.element.get('data-note-id')
            if note_id not in expected:
                continue
            rendered[note_id].append(box.text)
            # Garamond's ink box slightly exceeds the CSS line height at the
            # bottom margin. Allow this normal font-metric overhang (3 CSS px).
            if (box.position_x < left - 3 or box.position_y < top - 3 or
                    box.position_x + box.width > right + 3 or box.position_y + box.height > bottom + 3):
                misplaced.add(note_id)
    missing = {key for key in expected
               if _normalize_note_text(notes[key]) not in _normalize_note_text(''.join(rendered[key]))}
    return misplaced | missing


def _missing_notes_in_pages(page_texts, notes):
    pages = []
    for number, text in enumerate(page_texts, 1):
        # Our only page footer is the page counter, emitted last. Exclude it
        # so a note continuing on the next page can still match as a whole.
        text = re.sub(r'\n' + str(number) + r'\s*$', '', text or '')
        # Normalize one page at a time to bound temporary character lists.
        pages.append(_normalize_note_text(text))
    text = ''.join(pages)
    return {key for key, note in notes.items() if _normalize_note_text(note) not in text}


def _pdfium_page_texts(pdf):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(pdf) as document:
        for page in document:
            try:
                textpage = page.get_textpage()
                try:
                    # Bounded text supports all Unicode, unlike get_text_range.
                    yield textpage.get_text_bounded()
                finally:
                    textpage.close()
            finally:
                page.close()


def _missing_note_ids(pdf, notes):
    if not notes:
        return set()
    try:
        missing = _missing_notes_in_pages(_pdfium_page_texts(pdf), notes)
    except (ImportError, OSError, RuntimeError) as exc:
        # Keep existing installations working until their packages are updated.
        logger.warning('Fast PDF text reader unavailable (%s); using compatibility reader', type(exc).__name__)
        missing = set(notes)
    if not missing:
        return set()

    # An extractor can order text differently. Confirm mismatches with the old
    # reader before moving any notes or rejecting an otherwise complete PDF.
    from pypdf import PdfReader
    return _missing_notes_in_pages(
        (page.extract_text() for page in PdfReader(BytesIO(pdf)).pages),
        {key: notes[key] for key in missing},
    )


def paper_docx_to_pdf(document_bytes, *, timeout=PDF_TIMEOUT_SECONDS):
    if len(document_bytes) > MAX_DOCUMENT_BYTES:
        raise PDFExportError('PDF için daha az entry seçerek tekrar deneyin.')
    # Isolate native font/layout failures and stop pathological pagination.
    interpreter = Path(sys.prefix) / 'bin/python'
    try:
        result = subprocess.run(
            [str(interpreter) if interpreter.is_file() else sys.executable, '-m', 'core.paper_pdf', str(timeout)], cwd=ROOT,
            input=document_bytes, capture_output=True, timeout=timeout,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        logger.error('PDF renderer timed out after %ss; input_bytes=%s; stderr:\n%s',
                     timeout, len(document_bytes), _worker_diagnostics(exc.stderr))
        raise PDFExportError('PDF oluşturma süresi aşıldı. Daha az entry seçerek tekrar deneyin.') from exc
    except subprocess.CalledProcessError as exc:
        logger.error('PDF renderer failed; exit_code=%s; input_bytes=%s; stderr:\n%s',
                     exc.returncode, len(document_bytes), _worker_diagnostics(exc.stderr))
        raise PDFExportError('PDF oluşturulamadı. Word biçimini kullanabilir veya daha sonra tekrar deneyebilirsiniz.') from exc
    except OSError as exc:
        logger.exception('PDF renderer could not start: %s', interpreter)
        raise PDFExportError('PDF oluşturulamadı. Word biçimini kullanabilir veya daha sonra tekrar deneyebilirsiniz.') from exc
    if not result.stdout.startswith(b'%PDF-'):
        raise PDFExportError('PDF çıktısı doğrulanamadı. Word biçimini kullanabilirsiniz.')
    # Successful renders also need stage timings in the Always-on task log.
    # Forward only our numeric timing lines, not arbitrary library diagnostics.
    for line in _worker_diagnostics(result.stderr).splitlines():
        if RENDER_TIMING_LINE.fullmatch(line):
            logger.info('%s', line)
    return result.stdout


if __name__ == '__main__':
    logger.setLevel(logging.INFO)
    logger.addHandler(logging.StreamHandler(sys.stderr))
    timeout = int(sys.argv[1]) if len(sys.argv) > 1 else PDF_TIMEOUT_SECONDS
    if sys.platform.startswith('linux'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (1024 ** 3, 1024 ** 3))
        resource.setrlimit(resource.RLIMIT_CPU, (timeout, timeout))
    data = sys.stdin.buffer.read(MAX_DOCUMENT_BYTES + 1)
    if len(data) > MAX_DOCUMENT_BYTES:
        raise SystemExit('Document exceeds PDF size budget')
    sys.stdout.buffer.write(_render_pdf(data))
