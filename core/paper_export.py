"""Academic DOCX export for selected user entries."""

from __future__ import annotations

import re
import zipfile
from collections import deque
from io import BytesIO
from pathlib import PurePosixPath
from uuid import uuid4
from urllib.parse import unquote, urlparse

from django.conf import settings
from django.core.files.storage import default_storage
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor
from lxml import etree
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Definition, QuestionRelationship, Reference
from .diagram_markup import DIAGRAM_MARKER_PATTERN, decode_diagram_payload
from .diagram_export import diagram_document_data, diagram_png
from .entry_references import available_entry_ids, entry_references_for_export, referenced_entry_ids


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKGREL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

NS = {"w": W_NS, "r": R_NS, "rel": PKGREL_NS, "ct": CT_NS}
REL_TYPE_FOOTNOTES = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
)
CT_FOOTNOTES = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
)

CITATION_RE = re.compile(
    r"\((?:kaynak|k)\s*:\s*(?P<reference_id>\d+)"
    r"(?:\s*,?\s*(?:sayfa|s)\s*:\s*(?P<page>[^)]+?))?\s*\)",
    re.IGNORECASE,
)
ANNOTATION_RE = re.compile(
    r"(?P<spoiler>-g-\s*(?P<new>.*?)\s*-g-"
    r"|--gizli--(?P<old>.*?)--gizli--)"
    r"|(?P<definition>\((?:tanim|t):(?P<definition_label>[^:\n()]+):"
    r"(?P<definition_id>\d+)\))",
    re.IGNORECASE | re.DOTALL,
)
DEFINITION_RE = re.compile(
    r"\((?:tanim|t):(?P<label>[^:\n()]+):(?P<definition_id>\d+)\)",
    re.IGNORECASE,
)
CUSTOM_HEADING_RE = re.compile(
    r"^\s*(?P<marker>------|----|--|==)\s+(?P<title>.+?)\s*$"
)
MARKDOWN_HEADING_RE = re.compile(r"^\s*(?P<marker>#{1,6})\s+(?P<title>.+?)\s*#*\s*$")
IMAGE_RE = re.compile(
    r"^\s*!\[(?P<alt>[^\]]*)\]\((?P<url>[^)]+)\)\s*$"
)
NUMBERED_ITEM_RE = re.compile(
    r"^\s*(?P<marker>(?:\d+\.)+)\s+(?P<content>.+?)\s*$"
)
CUSTOM_HEADING_OFFSETS = {
    "==": 1,
    "--": 1,
    "----": 2,
    "------": 3,
}
INLINE_RE = re.compile(
    r"(?P<footnote>\[\[PAPER_FOOTNOTE_\d+\]\])"
    r"|(?P<link>\[(?P<link_text>[^\]]+)\]\((?P<link_url>https?://[^)]+)\))"
    r"|(?P<bold_italic>\*\*\*(?P<bold_italic_text>.+?)\*\*\*)"
    r"|(?P<bold>\*\*(?P<bold_text>.+?)\*\*)"
    r"|(?P<italic>(?<!\*)\*(?P<italic_text>[^*\n]+?)\*(?!\*))"
)
TURKISH_ALPHABET = "abcçdefgğhıijklmnoöprsştuüvyz"
TURKISH_SORT_ORDER = {
    character: index
    for index, character in enumerate(TURKISH_ALPHABET)
}
MAX_PAPER_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PAPER_IMAGE_WIDTH_CM = 14.5
MAX_PAPER_IMAGE_HEIGHT_CM = 19.5
PAPER_FONT_NAME = "Garamond"
PAPER_BODY_FONT_SIZE = 12
PAPER_BIBLIOGRAPHY_FONT_SIZE = 8
PAPER_LINE_SPACING = 1.15


def _word_tag(local_name):
    return f"{{{W_NS}}}{local_name}"


def _xml_bytes(root):
    return etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        standalone="yes",
    )


def _turkish_sort_key(value):
    normalized = (value or "").translate(
        str.maketrans({"I": "ı", "İ": "i"})
    ).lower()
    unknown_offset = len(TURKISH_SORT_ORDER)
    return tuple(
        TURKISH_SORT_ORDER.get(character, unknown_offset + ord(character))
        for character in normalized
    )


def _author_parts(reference):
    surnames = [
        value.strip()
        for value in (reference.author_surname or "").split(";")
        if value.strip()
    ]
    names = [
        value.strip()
        for value in (reference.author_name or "").split(";")
        if value.strip()
    ]
    author_count = max(len(surnames), len(names))
    authors = []
    for index in range(author_count):
        surname = surnames[index] if index < len(surnames) else ""
        name = names[index] if index < len(names) else ""
        if surname or name:
            authors.append((surname, name))
    return authors


def _citation_author(reference):
    authors = _author_parts(reference)
    if not authors:
        return "Anonim"
    first_surname, first_name = authors[0]
    display = first_surname or first_name or "Anonim"
    if len(authors) > 1:
        display += " vd."
    return display


def _bibliography_author(reference):
    authors = _author_parts(reference)
    if not authors:
        return "Anonim"
    formatted = []
    for surname, name in authors:
        if surname and name:
            formatted.append(f"{surname}, {name}")
        else:
            formatted.append(surname or name)
    return "; ".join(formatted)


def _bibliography_sort_value(reference):
    authors = _author_parts(reference)
    if not authors:
        return "anonim"
    surname, name = authors[0]
    return _turkish_sort_key(surname or name)


def _next_relationship_id(rels_root):
    highest = 0
    for relationship in rels_root.findall(f"{{{PKGREL_NS}}}Relationship"):
        match = re.match(r"rId(\d+)$", relationship.get("Id") or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return f"rId{highest + 1}"


def _ensure_footnote_relationship(rels_root):
    for relationship in rels_root.findall(f"{{{PKGREL_NS}}}Relationship"):
        if relationship.get("Type") == REL_TYPE_FOOTNOTES:
            return False
    relationship = etree.SubElement(
        rels_root,
        f"{{{PKGREL_NS}}}Relationship",
    )
    relationship.set("Id", _next_relationship_id(rels_root))
    relationship.set("Type", REL_TYPE_FOOTNOTES)
    relationship.set("Target", "footnotes.xml")
    return True


def _ensure_footnote_content_type(content_types_root):
    part_name = "/word/footnotes.xml"
    for override in content_types_root.findall(f"{{{CT_NS}}}Override"):
        if override.get("PartName") == part_name:
            override.set("ContentType", CT_FOOTNOTES)
            return False
    override = etree.SubElement(content_types_root, f"{{{CT_NS}}}Override")
    override.set("PartName", part_name)
    override.set("ContentType", CT_FOOTNOTES)
    return True


def _configure_automatic_footnote_numbering(
    properties,
    *,
    register_separators=False,
):
    for child_name in ("numFmt", "numStart", "numRestart"):
        child = properties.find(_word_tag(child_name))
        if child is not None:
            properties.remove(child)

    insertion_index = 1 if properties.find(_word_tag("pos")) is not None else 0
    number_format = etree.Element(_word_tag("numFmt"))
    number_format.set(_word_tag("val"), "chicago")
    properties.insert(insertion_index, number_format)

    restart = etree.Element(_word_tag("numRestart"))
    restart.set(_word_tag("val"), "eachPage")
    properties.insert(insertion_index + 1, restart)

    if not register_separators:
        return

    registered_ids = {
        footnote.get(_word_tag("id"))
        for footnote in properties.findall(_word_tag("footnote"))
    }
    for note_id in ("-1", "0"):
        if note_id in registered_ids:
            continue
        footnote = etree.SubElement(properties, _word_tag("footnote"))
        footnote.set(_word_tag("id"), note_id)


def _ensure_automatic_footnote_settings(document_root, settings_root):
    document_properties = settings_root.find(_word_tag("footnotePr"))
    if document_properties is None:
        document_properties = etree.Element(_word_tag("footnotePr"))
        following_names = {
            "endnotePr",
            "compat",
            "docVars",
            "rsids",
            "mathPr",
            "themeFontLang",
            "clrSchemeMapping",
        }
        insertion_index = len(settings_root)
        for index, child in enumerate(settings_root):
            if etree.QName(child).localname in following_names:
                insertion_index = index
                break
        settings_root.insert(insertion_index, document_properties)
    _configure_automatic_footnote_numbering(
        document_properties,
        register_separators=True,
    )

    section_properties = document_root.xpath(".//w:sectPr", namespaces=NS)
    for section in section_properties:
        footnote_properties = section.find(_word_tag("footnotePr"))
        if footnote_properties is None:
            footnote_properties = etree.Element(_word_tag("footnotePr"))
            insertion_index = 0
            while (
                insertion_index < len(section)
                and etree.QName(section[insertion_index]).localname
                in {"headerReference", "footerReference"}
            ):
                insertion_index += 1
            section.insert(insertion_index, footnote_properties)
        _configure_automatic_footnote_numbering(footnote_properties)


def _append_direct_run(paragraph, text, *, superscript=False, bold=False):
    run = etree.SubElement(paragraph, _word_tag("r"))
    run_properties = etree.SubElement(run, _word_tag("rPr"))
    fonts = etree.SubElement(run_properties, _word_tag("rFonts"))
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(_word_tag(attribute), "Times New Roman")
    size = etree.SubElement(run_properties, _word_tag("sz"))
    size.set(_word_tag("val"), "18")
    size_cs = etree.SubElement(run_properties, _word_tag("szCs"))
    size_cs.set(_word_tag("val"), "18")
    if superscript:
        vertical_align = etree.SubElement(run_properties, _word_tag("vertAlign"))
        vertical_align.set(_word_tag("val"), "superscript")
    if bold:
        etree.SubElement(run_properties, _word_tag("b"))
    text_element = etree.SubElement(run, _word_tag("t"))
    if text.startswith(" ") or text.endswith(" "):
        text_element.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    text_element.text = text
    return run


def _make_footnotes_part(notes):
    root = etree.Element(_word_tag("footnotes"), nsmap={"w": W_NS, "r": R_NS})

    for note_id, separator_type in ((-1, "separator"), (0, "continuationSeparator")):
        note = etree.SubElement(root, _word_tag("footnote"))
        note.set(_word_tag("id"), str(note_id))
        note.set(_word_tag("type"), separator_type)
        paragraph = etree.SubElement(note, _word_tag("p"))
        run = etree.SubElement(paragraph, _word_tag("r"))
        etree.SubElement(run, _word_tag(separator_type))

    for note in notes:
        footnote = etree.SubElement(root, _word_tag("footnote"))
        footnote.set(_word_tag("id"), str(note["id"]))

        paragraph = etree.SubElement(footnote, _word_tag("p"))
        paragraph_properties = etree.SubElement(paragraph, _word_tag("pPr"))
        spacing = etree.SubElement(paragraph_properties, _word_tag("spacing"))
        spacing.set(_word_tag("after"), "0")
        spacing.set(_word_tag("line"), "240")
        spacing.set(_word_tag("lineRule"), "auto")

        reference_run = etree.SubElement(paragraph, _word_tag("r"))
        reference_properties = etree.SubElement(reference_run, _word_tag("rPr"))
        reference_style = etree.SubElement(reference_properties, _word_tag("rStyle"))
        reference_style.set(_word_tag("val"), "FootnoteReference")
        etree.SubElement(reference_run, _word_tag("footnoteRef"))
        _append_direct_run(paragraph, f" {note['text']}")

    return root


def _replace_footnote_marker(document_root, marker, note_id, text_elements=None):
    if text_elements is None:
        text_elements = document_root.xpath(".//w:t", namespaces=NS)
    for text_element in text_elements:
        if marker not in (text_element.text or ""):
            continue

        text_element.text = text_element.text.replace(marker, "")
        source_run = text_element.getparent()
        while source_run is not None and source_run.tag != _word_tag("r"):
            source_run = source_run.getparent()
        if source_run is None:
            return False

        parent = source_run.getparent()
        reference_run = etree.Element(_word_tag("r"))
        reference_properties = etree.SubElement(reference_run, _word_tag("rPr"))
        reference_style = etree.SubElement(reference_properties, _word_tag("rStyle"))
        reference_style.set(_word_tag("val"), "FootnoteReference")
        reference = etree.SubElement(reference_run, _word_tag("footnoteReference"))
        reference.set(_word_tag("id"), str(note_id))
        source_index = parent.index(source_run)
        parent.insert(source_index + 1, reference_run)
        return True
    return False


def _patch_footnotes(docx_bytes, notes):
    if not notes:
        return docx_bytes

    input_buffer = BytesIO(docx_bytes)
    output_buffer = BytesIO()
    with zipfile.ZipFile(input_buffer, "r") as source:
        document_root = etree.fromstring(source.read("word/document.xml"))
        # Index once instead of scanning the entire document for every note.
        note_elements = {}
        for element in document_root.iter(_word_tag("t")):
            for match in re.finditer(r"\[\[PAPER_FOOTNOTE_\d+\]\]", element.text or ""):
                note_elements.setdefault(match.group(0), []).append(element)
        for note in notes:
            if not _replace_footnote_marker(
                document_root,
                note["marker"],
                note["id"],
                text_elements=note_elements.get(note["marker"], []),
            ):
                raise ValueError(f"Dipnot işareti belgede bulunamadı: {note['marker']}")

        settings_root = etree.fromstring(source.read("word/settings.xml"))
        _ensure_automatic_footnote_settings(document_root, settings_root)
        relationships_root = etree.fromstring(
            source.read("word/_rels/document.xml.rels")
        )
        content_types_root = etree.fromstring(source.read("[Content_Types].xml"))
        _ensure_footnote_relationship(relationships_root)
        _ensure_footnote_content_type(content_types_root)

        replacements = {
            "word/document.xml": _xml_bytes(document_root),
            "word/settings.xml": _xml_bytes(settings_root),
            "word/_rels/document.xml.rels": _xml_bytes(relationships_root),
            "[Content_Types].xml": _xml_bytes(content_types_root),
            "word/footnotes.xml": _xml_bytes(_make_footnotes_part(notes)),
        }
        existing_names = set(source.namelist())

        with zipfile.ZipFile(output_buffer, "w", zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                if info.filename in replacements:
                    target.writestr(info, replacements[info.filename])
                else:
                    target.writestr(info, source.read(info.filename))
            for name, content in replacements.items():
                if name not in existing_names:
                    target.writestr(name, content)

    return output_buffer.getvalue()


def _set_run_font(run, *, size=None, bold=None, italic=None):
    run.font.name = PAPER_FONT_NAME
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        run._element.rPr.rFonts.set(qn(f"w:{attribute}"), PAPER_FONT_NAME)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic


def _add_hyperlink(paragraph, text, url, bold=False, italic=False):
    relationship_id = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relationship_id)
    run = OxmlElement("w:r")
    run_properties = OxmlElement("w:rPr")
    if bold:
        run_properties.append(OxmlElement("w:b"))
    if italic:
        run_properties.append(OxmlElement("w:i"))
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    run_properties.append(color)
    run_properties.append(underline)
    fonts = OxmlElement("w:rFonts")
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{attribute}"), PAPER_FONT_NAME)
    run_properties.append(fonts)
    run.append(run_properties)
    text_node = OxmlElement("w:t")
    text_node.text = text
    run.append(text_node)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _add_internal_hyperlink(paragraph, text, anchor):
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("w:anchor"), anchor)
    hyperlink.set(qn("w:history"), "1")
    run = OxmlElement("w:r")
    run_properties = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{attribute}"), PAPER_FONT_NAME)
    run_properties.append(fonts)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "000000")
    run_properties.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "none")
    run_properties.append(underline)
    run.append(run_properties)
    text_node = OxmlElement("w:t")
    text_node.text = text
    run.append(text_node)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _add_bookmark(paragraph, bookmark_id, bookmark_name):
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bookmark_id))
    start.set(qn("w:name"), bookmark_name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bookmark_id))
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _add_inline_text(paragraph, text, bold=None, italic=None):
    position = 0
    for match in INLINE_RE.finditer(text):
        if match.start() > position:
            run = paragraph.add_run(text[position:match.start()])
            _set_run_font(run, bold=bold, italic=italic)

        if match.group("footnote"):
            run = paragraph.add_run(match.group("footnote"))
            _set_run_font(run)
        elif match.group("link"):
            _add_hyperlink(paragraph, match.group("link_text"), match.group("link_url"), bold, italic)
        elif match.group("bold_italic"):
            _add_inline_text(paragraph, match.group("bold_italic_text"), bold=True, italic=True)
        elif match.group("bold"):
            _add_inline_text(paragraph, match.group("bold_text"), bold=True, italic=italic)
        elif match.group("italic"):
            _add_inline_text(paragraph, match.group("italic_text"), bold=bold, italic=True)
        position = match.end()

    if position < len(text):
        run = paragraph.add_run(text[position:])
        _set_run_font(run, bold=bold, italic=italic)


def _add_horizontal_rule(document):
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(8)
    properties = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "4")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "B7B7B7")
    borders.append(bottom)
    properties.append(borders)


def _media_storage_name(image_url):
    image_path = unquote(urlparse((image_url or "").strip()).path)
    media_path = urlparse(settings.MEDIA_URL or "/media/").path or "/media/"
    media_path = f"/{media_path.strip('/')}/"
    if not image_path.startswith(media_path):
        return None

    storage_name = image_path[len(media_path):].lstrip("/")
    if not storage_name or ".." in PurePosixPath(storage_name).parts:
        return None
    return storage_name


def _paper_image_data(image_url):
    storage_name = _media_storage_name(image_url)
    if not storage_name or not default_storage.exists(storage_name):
        return None

    with default_storage.open(storage_name, "rb") as image_file:
        raw_image = image_file.read(MAX_PAPER_IMAGE_BYTES + 1)
    if len(raw_image) > MAX_PAPER_IMAGE_BYTES:
        return None

    try:
        with Image.open(BytesIO(raw_image)) as source_image:
            source_image.seek(0)
            source_format = (source_image.format or "").upper()
            orientation = source_image.getexif().get(274, 1)
            width_px, height_px = source_image.size
            source_image.load()
            if width_px < 1 or height_px < 1:
                return None
            if source_format in {"PNG", "JPEG"} and orientation in {None, 1}:
                return raw_image, width_px, height_px

            image = ImageOps.exif_transpose(source_image)
            image.load()
            width_px, height_px = image.size
            has_alpha = image.mode in {"RGBA", "LA"} or "transparency" in image.info
            image = image.convert("RGBA" if has_alpha else "RGB")
            output = BytesIO()
            image.save(output, format="PNG")
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ):
        return None

    if width_px < 1 or height_px < 1:
        return None
    return output.getvalue(), width_px, height_px


def _add_paper_image(document, image_url, alt_text):
    image_data = _paper_image_data(image_url)
    if image_data is None:
        paragraph = document.add_paragraph(style="Paper Image Note")
        label = alt_text.strip() or "Görsel"
        run = paragraph.add_run(f"{label}: ")
        _set_run_font(run, size=10, italic=True)
        if image_url.startswith(("http://", "https://")):
            _add_hyperlink(paragraph, image_url, image_url)
        else:
            run = paragraph.add_run(image_url)
            _set_run_font(run, size=10, italic=True)
        return

    image_bytes, width_px, height_px = image_data
    natural_width_cm = width_px * 2.54 / 96
    natural_height_cm = height_px * 2.54 / 96
    scale = min(
        1,
        MAX_PAPER_IMAGE_WIDTH_CM / natural_width_cm,
        MAX_PAPER_IMAGE_HEIGHT_CM / natural_height_cm,
    )

    paragraph = document.add_paragraph(style="Paper Image")
    run = paragraph.add_run()
    inline_shape = run.add_picture(
        BytesIO(image_bytes),
        width=Cm(natural_width_cm * scale),
    )
    inline_shape._inline.docPr.set(
        "descr",
        alt_text.strip() or "Entry görseli",
    )


def _add_paper_diagram(document, encoded, renderer):
    data = diagram_document_data(encoded)
    if data is None:
        document.add_paragraph('Diyagram verisi okunamadı.', style='Paper Body')
        return
    payload, svg, notes = data
    renderer.diagram_count += 1
    caption = document.add_paragraph(style='Caption')
    run = caption.add_run(f'Diyagram {renderer.diagram_count}. {payload["title"]}')
    _set_run_font(run, bold=True)
    run.font.color.rgb = RGBColor(0, 0, 0)
    caption.paragraph_format.keep_with_next = True
    image_bytes = diagram_png(svg)
    with Image.open(BytesIO(image_bytes)) as image:
        width, height = image.size
    scale = min(MAX_PAPER_IMAGE_WIDTH_CM / width, MAX_PAPER_IMAGE_HEIGHT_CM / height)
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    shape = paragraph.add_run().add_picture(BytesIO(image_bytes), width=Cm(width * scale))
    shape._inline.docPr.set('descr', payload['title'])
    for title, body in notes:
        paragraph = document.add_paragraph(style='Paper Body')
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        paragraph.paragraph_format.first_line_indent = Cm(0)
        _set_run_font(paragraph.add_run(title + ': '), bold=True)
        _add_inline_text(paragraph, renderer.prepare_text(body))


def _answer_heading(line, question_level):
    custom_match = CUSTOM_HEADING_RE.fullmatch(line)
    if custom_match:
        offset = CUSTOM_HEADING_OFFSETS[custom_match.group("marker")]
        return custom_match.group("title"), min(question_level + offset, 9)

    markdown_match = MARKDOWN_HEADING_RE.fullmatch(line)
    if markdown_match:
        relative_level = max(1, (len(markdown_match.group("marker")) + 1) // 2)
        return markdown_match.group("title"), min(question_level + relative_level, 9)
    return None


def _answer_blocks(text, question_level):
    blocks = []
    paragraph_lines = []
    active_numbered_item = None

    def flush_paragraph():
        if paragraph_lines:
            blocks.append(("paragraph", list(paragraph_lines)))
            paragraph_lines.clear()

    separated = re.sub(DIAGRAM_MARKER_PATTERN, lambda m: '\n' + m.group(0) + '\n', str(text or ''))
    for line in separated.splitlines():
        heading = _answer_heading(line, question_level)
        image = IMAGE_RE.fullmatch(line)
        numbered_item = NUMBERED_ITEM_RE.fullmatch(line)
        stripped = line.strip()
        diagram = re.fullmatch(DIAGRAM_MARKER_PATTERN, stripped)
        if diagram:
            flush_paragraph()
            active_numbered_item = None
            blocks.append(('diagram', diagram.group(1)))
        elif heading:
            flush_paragraph()
            active_numbered_item = None
            blocks.append(("heading", heading))
        elif image:
            flush_paragraph()
            active_numbered_item = None
            blocks.append(
                (
                    "image",
                    {
                        "alt": image.group("alt"),
                        "url": image.group("url").strip(),
                    },
                )
            )
        elif stripped in {"--", "---", "***"}:
            flush_paragraph()
            active_numbered_item = None
            blocks.append(("rule", None))
        elif numbered_item:
            flush_paragraph()
            marker = numbered_item.group("marker")
            active_numbered_item = {
                "marker": marker,
                "level": len(marker.rstrip(".").split(".")),
                "lines": [numbered_item.group("content")],
            }
            blocks.append(("numbered", active_numbered_item))
        elif not stripped:
            flush_paragraph()
            active_numbered_item = None
        elif active_numbered_item is not None:
            active_numbered_item["lines"].append(line)
        else:
            paragraph_lines.append(line)
    flush_paragraph()
    return blocks


def _plain_heading_text(text):
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text or "")
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _answer_heading_outline(text, question_level):
    return [
        {"title": _plain_heading_text(value[0]), "level": value[1]}
        for kind, value in _answer_blocks(text, question_level)
        if kind == "heading"
    ]


def _add_answer_body(
    document,
    text,
    renderer,
    question_level,
    heading_outline=None,
):
    diagrams = {}
    def protect_diagram(match):
        token = f'PAPERDIAGRAM{uuid4().hex}END'
        diagrams[token] = match.group(0)
        return token
    protected = re.sub(DIAGRAM_MARKER_PATTERN, protect_diagram, str(text or ''))
    prepared = renderer.prepare_text(protected)
    for token, marker in diagrams.items():
        prepared = prepared.replace(token, marker)
    if not prepared.strip():
        return

    heading_index = 0
    for kind, value in _answer_blocks(prepared, question_level):
        if kind == 'diagram':
            _add_paper_diagram(document, value, renderer)
            continue
        if kind == "rule":
            _add_horizontal_rule(document)
            continue
        if kind == "heading":
            title, level = value
            heading = document.add_heading(level=level)
            _add_inline_text(heading, title)
            if heading_outline and heading_index < len(heading_outline):
                outline_item = heading_outline[heading_index]
                _add_bookmark(
                    heading,
                    outline_item["bookmark_id"],
                    outline_item["bookmark_name"],
                )
            heading_index += 1
            continue

        if kind == "image":
            _add_paper_image(document, value["url"], value["alt"])
            continue

        if kind == "numbered":
            paragraph = document.add_paragraph(style="Paper Numbered Item")
            marker_width = Cm(1.1 if value['level'] <= 4 else min(6, len(value['marker']) * 0.18 + 0.35))
            item_start = Cm(min((value["level"] - 1) * 0.75, 3))
            content_start = item_start + marker_width
            paragraph.paragraph_format.left_indent = content_start
            paragraph.paragraph_format.first_line_indent = -marker_width
            paragraph.paragraph_format.tab_stops.add_tab_stop(content_start)

            marker_run = paragraph.add_run(f'{value["marker"]}\t')
            _set_run_font(marker_run)
            for index, line in enumerate(value["lines"]):
                _add_inline_text(paragraph, line)
                if index < len(value["lines"]) - 1:
                    paragraph.add_run().add_break(WD_BREAK.LINE)
            continue

        paragraph = document.add_paragraph(style="Paper Body")
        lines = value
        if all(line.lstrip().startswith(">") for line in lines):
            paragraph.paragraph_format.left_indent = Cm(0.75)
            paragraph.paragraph_format.right_indent = Cm(0.5)
            paragraph.paragraph_format.first_line_indent = Cm(0)
            lines = [line.lstrip()[1:].lstrip() for line in lines]
            paragraph.style = document.styles["Paper Quote"]

        for index, line in enumerate(lines):
            _add_inline_text(paragraph, line)
            if index < len(lines) - 1:
                paragraph.add_run().add_break(WD_BREAK.LINE)


def _insert_toc(document, outline):
    heading = document.add_paragraph(style="Paper TOC Heading")
    run = heading.add_run("İçindekiler")
    _set_run_font(run, size=18, bold=True)

    for item in outline:
        paragraph = document.add_paragraph(style="Paper TOC Entry")
        paragraph.paragraph_format.left_indent = Cm((item["level"] - 1) * 0.65)
        _add_internal_hyperlink(
            paragraph,
            item["title"],
            item["bookmark_name"],
        )
    document.add_page_break()


def _add_page_number(section):
    footer = section.footer
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = " PAGE "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instruction, end])
    _set_run_font(run, size=10)


def _set_style_font(style, *, size=None):
    style.font.name = PAPER_FONT_NAME
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        style._element.rPr.rFonts.set(qn(f"w:{attribute}"), PAPER_FONT_NAME)
    if size is not None:
        style.font.size = Pt(size)


def _configure_document(document):
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.header_distance = Cm(1.25)
    section.footer_distance = Cm(1.25)

    normal = document.styles["Normal"]
    _set_style_font(normal, size=PAPER_BODY_FONT_SIZE)
    normal.font.color.rgb = RGBColor(0, 0, 0)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    normal.paragraph_format.line_spacing = PAPER_LINE_SPACING
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.widow_control = True

    body = document.styles.add_style("Paper Body", WD_STYLE_TYPE.PARAGRAPH)
    body.base_style = normal
    _set_style_font(body, size=PAPER_BODY_FONT_SIZE)
    body.paragraph_format.first_line_indent = Cm(1.25)

    numbered_item = document.styles.add_style(
        "Paper Numbered Item",
        WD_STYLE_TYPE.PARAGRAPH,
    )
    numbered_item.base_style = normal
    _set_style_font(numbered_item, size=PAPER_BODY_FONT_SIZE)
    numbered_item.paragraph_format.space_after = Pt(6)

    image = document.styles.add_style("Paper Image", WD_STYLE_TYPE.PARAGRAPH)
    image.base_style = normal
    image.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    image.paragraph_format.space_before = Pt(8)
    image.paragraph_format.space_after = Pt(10)
    image.paragraph_format.keep_together = True

    image_note = document.styles.add_style(
        "Paper Image Note",
        WD_STYLE_TYPE.PARAGRAPH,
    )
    image_note.base_style = normal
    _set_style_font(image_note, size=10)
    image_note.font.italic = True
    image_note.font.color.rgb = RGBColor(100, 100, 100)
    image_note.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    image_note.paragraph_format.space_after = Pt(8)

    heading_sizes = {
        1: 16,
        2: 14,
        3: 12,
        4: 11,
        5: 11,
        6: 10,
        7: 10,
        8: 10,
        9: 10,
    }
    for level, size in heading_sizes.items():
        style = document.styles[f"Heading {level}"]
        _set_style_font(style, size=size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_before = Pt(16 if level == 1 else 10)
        style.paragraph_format.space_after = Pt(8 if level == 1 else 5)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.keep_together = True

    toc_heading = document.styles.add_style("Paper TOC Heading", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_font(toc_heading, size=18)
    toc_heading.font.bold = True
    toc_heading.font.color.rgb = RGBColor(0, 0, 0)
    toc_heading.paragraph_format.space_after = Pt(16)

    toc_entry = document.styles.add_style("Paper TOC Entry", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_font(toc_entry, size=PAPER_BODY_FONT_SIZE)
    toc_entry.font.color.rgb = RGBColor(0, 0, 0)
    toc_entry.paragraph_format.space_after = Pt(6)
    toc_entry.paragraph_format.keep_together = True

    quote = document.styles.add_style("Paper Quote", WD_STYLE_TYPE.PARAGRAPH)
    quote.base_style = normal
    _set_style_font(quote, size=11)
    quote.font.italic = True
    quote.paragraph_format.line_spacing = PAPER_LINE_SPACING
    quote.paragraph_format.space_before = Pt(4)
    quote.paragraph_format.space_after = Pt(8)

    bibliography = document.styles.add_style("Paper Bibliography", WD_STYLE_TYPE.PARAGRAPH)
    bibliography.base_style = normal
    _set_style_font(bibliography, size=PAPER_BIBLIOGRAPHY_FONT_SIZE)
    bibliography.paragraph_format.left_indent = Cm(1.25)
    bibliography.paragraph_format.first_line_indent = Cm(-1.25)
    bibliography.paragraph_format.line_spacing = PAPER_LINE_SPACING
    bibliography.paragraph_format.space_after = Pt(8)

    footnote_reference = document.styles.add_style(
        "Footnote Reference",
        WD_STYLE_TYPE.CHARACTER,
    )
    footnote_reference.font.name = "Times New Roman"
    footnote_reference._element.rPr.rFonts.set(
        qn("w:eastAsia"),
        "Times New Roman",
    )
    footnote_reference.font.size = Pt(9)
    footnote_reference.font.superscript = True

    _add_page_number(section)


def _question_levels(answers, target_user, root_question_id=None):
    question_ids = {answer.question_id for answer in answers}
    if not question_ids:
        return {}

    relationships = list(
        QuestionRelationship.objects.filter(user=target_user).values_list(
            "parent_id",
            "child_id",
        )
    )
    children = {}
    parents = {}
    graph_nodes = set(question_ids)
    for parent_id, child_id in relationships:
        children.setdefault(parent_id, []).append(child_id)
        parents.setdefault(child_id, []).append(parent_id)
        graph_nodes.update((parent_id, child_id))

    levels = {}
    if root_question_id:
        queue = deque([(root_question_id, 1)])
        visited = set()
        while queue:
            question_id, level = queue.popleft()
            if question_id in visited:
                continue
            visited.add(question_id)
            levels[question_id] = min(level, 9)
            for child_id in children.get(question_id, []):
                queue.append((child_id, level + 1))

    roots = [node_id for node_id in graph_nodes if not parents.get(node_id)]
    queue = deque((root_id, 1) for root_id in roots)
    while queue:
        question_id, level = queue.popleft()
        existing = levels.get(question_id)
        if existing is not None and existing <= level:
            continue
        levels[question_id] = min(level, 9)
        for child_id in children.get(question_id, []):
            queue.append((child_id, level + 1))

    return {question_id: levels.get(question_id, 1) for question_id in question_ids}


class PaperTextRenderer:
    def __init__(self, answers):
        all_text = "\n".join(answer.answer_text or "" for answer in answers)
        diagram_texts = []
        for match in re.finditer(DIAGRAM_MARKER_PATTERN, all_text):
            payload = decode_diagram_payload(match.group(1))
            if payload:
                diagram_texts.extend(node['label'] for node in payload['nodes'])
                diagram_texts.extend(edge['description'] for edge in payload['edges'] + payload['arrows'])
        all_text += '\n' + '\n'.join(diagram_texts)
        self.diagram_count = 0
        definition_ids = {
            int(match.group("definition_id"))
            for match in DEFINITION_RE.finditer(all_text)
        }
        self.definitions = Definition.objects.in_bulk(definition_ids)
        definition_text = "\n".join(
            definition.definition_text or ""
            for definition in self.definitions.values()
        )
        self.entry_ids = available_entry_ids(referenced_entry_ids(f"{all_text}\n{definition_text}"))
        reference_ids = {
            int(match.group("reference_id"))
            for match in CITATION_RE.finditer(f"{all_text}\n{definition_text}")
        }
        self.references = Reference.objects.in_bulk(reference_ids)
        self.used_reference_ids = set(reference_ids)
        self.notes = []

    def _add_note(self, text):
        note_id = len(self.notes) + 1
        marker = f"[[PAPER_FOOTNOTE_{note_id}]]"
        self.notes.append(
            {
                "id": note_id,
                "marker": marker,
                "text": self._clean_footnote_text(text),
            }
        )
        return marker

    def _replace_citation(self, match):
        reference_id = int(match.group("reference_id"))
        self.used_reference_ids.add(reference_id)
        reference = self.references.get(reference_id)
        if reference is None:
            return f"(Kaynak {reference_id})"

        parts = [_citation_author(reference), str(reference.year)]
        page = (match.group("page") or "").strip()
        if page:
            parts.append(f"s. {page}")
        return f"({', '.join(parts)})"

    def _clean_footnote_text(self, text):
        text = CITATION_RE.sub(self._replace_citation, text or "")
        text = entry_references_for_export(text, self.entry_ids)
        text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
        text = re.sub(r"\*\*\*(.+?)\*\*\*", r"\1", text, flags=re.DOTALL)
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.DOTALL)
        text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"\1", text, flags=re.DOTALL)
        return re.sub(r"\s+", " ", text).strip()

    def prepare_text(self, text):
        def replace_annotation(match):
            if match.group("definition"):
                label = match.group("definition_label").strip()
                definition = self.definitions.get(
                    int(match.group("definition_id"))
                )
                if definition is None:
                    return label
                return f"{label}{self._add_note(definition.definition_text)}"

            note_text = (
                match.group("new")
                if match.group("new") is not None
                else match.group("old")
            )
            return self._add_note(note_text)

        prepared = ANNOTATION_RE.sub(replace_annotation, str(text or ""))
        prepared = re.sub(
            r"[ \t]+(?=\[\[PAPER_FOOTNOTE_\d+\]\])",
            "\u00a0",
            prepared,
        )
        return entry_references_for_export(
            CITATION_RE.sub(self._replace_citation, prepared), self.entry_ids,
        )

    def bibliography(self):
        found = [
            self.references[reference_id]
            for reference_id in self.used_reference_ids
            if reference_id in self.references
        ]
        return sorted(found, key=_bibliography_sort_value)

    def missing_reference_ids(self):
        return sorted(self.used_reference_ids - set(self.references))


def _add_bibliography_entry(document, reference):
    paragraph = document.add_paragraph(style="Paper Bibliography")
    author_run = paragraph.add_run(
        f"{_bibliography_author(reference)} ({reference.year}). "
    )
    _set_run_font(author_run, size=PAPER_BIBLIOGRAPHY_FONT_SIZE)
    if reference.metin_ismi:
        title_run = paragraph.add_run(reference.metin_ismi.rstrip(". "))
        _set_run_font(
            title_run,
            size=PAPER_BIBLIOGRAPHY_FONT_SIZE,
            italic=True,
        )
        punctuation_run = paragraph.add_run(". ")
        _set_run_font(punctuation_run, size=PAPER_BIBLIOGRAPHY_FONT_SIZE)
    if reference.rest:
        rest_run = paragraph.add_run(reference.rest.strip())
        _set_run_font(rest_run, size=PAPER_BIBLIOGRAPHY_FONT_SIZE)


def build_paper_docx(answers, target_user, root_question_id=None):
    """Build a styled academic DOCX and return its bytes."""
    answers = list(answers)
    document = Document()
    _configure_document(document)
    renderer = PaperTextRenderer(answers)
    levels = _question_levels(answers, target_user, root_question_id)
    bibliography = renderer.bibliography()
    missing_reference_ids = renderer.missing_reference_ids()

    outline = []
    question_outline = {}
    answer_heading_outline = {}

    def add_outline_item(title, level, bookmark_name):
        item = {
            "title": title,
            "level": level,
            "bookmark_name": bookmark_name,
            "bookmark_id": len(outline) + 1,
        }
        outline.append(item)
        return item

    for answer in answers:
        question_level = levels.get(answer.question_id, 1)
        if answer.question_id not in question_outline:
            question_outline[answer.question_id] = add_outline_item(
                answer.question.question_text,
                question_level,
                f"paper_question_{answer.question_id}",
            )

        answer_heading_outline[answer.id] = []
        for heading in _answer_heading_outline(answer.answer_text, question_level):
            item = add_outline_item(
                heading["title"],
                heading["level"],
                f"paper_content_{len(outline) + 1}",
            )
            answer_heading_outline[answer.id].append(item)

    bibliography_outline = None
    if bibliography or missing_reference_ids:
        bibliography_outline = add_outline_item(
            "Kaynakça",
            1,
            "paper_bibliography",
        )

    document.core_properties.title = f"{target_user.username} - Entryler"
    document.core_properties.author = target_user.username
    _insert_toc(document, outline)

    last_question_id = None
    bookmarked_question_ids = set()
    for answer in answers:
        level = levels.get(answer.question_id, 1)
        if answer.question_id != last_question_id:
            heading = document.add_heading(answer.question.question_text, level=level)
            if answer.question_id not in bookmarked_question_ids:
                outline_item = question_outline[answer.question_id]
                _add_bookmark(
                    heading,
                    outline_item["bookmark_id"],
                    outline_item["bookmark_name"],
                )
                bookmarked_question_ids.add(answer.question_id)
            last_question_id = answer.question_id
        _add_answer_body(
            document,
            answer.answer_text,
            renderer,
            level,
            heading_outline=answer_heading_outline.get(answer.id),
        )

    if bibliography or missing_reference_ids:
        document.add_page_break()
        bibliography_heading = document.add_heading("Kaynakça", level=1)
        _add_bookmark(
            bibliography_heading,
            bibliography_outline["bookmark_id"],
            bibliography_outline["bookmark_name"],
        )
        for reference in bibliography:
            _add_bibliography_entry(document, reference)
        for reference_id in missing_reference_ids:
            paragraph = document.add_paragraph(style="Paper Bibliography")
            run = paragraph.add_run(f"Kaynak kaydı bulunamadı (ID: {reference_id}).")
            _set_run_font(run, size=PAPER_BIBLIOGRAPHY_FONT_SIZE)

    buffer = BytesIO()
    document.save(buffer)
    return _patch_footnotes(buffer.getvalue(), renderer.notes)
