from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase
from docx import Document
from docx.shared import Cm
from PIL import Image
from weasyprint import HTML

from .paper_export import _configure_document, _patch_footnotes
from .paper_pdf import ASSET_ROOT, _WordProjection, _note_html, _missing_note_ids, _render_pdf
from .test_pdf_notes import document_with_notes


class PdfSpeedTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.notes = {'1': 'Görünmez an\u00adlam ve bağ\u200blantı. Türkçe ığşöçü. 😀'}
        cls.pdf = _render_pdf(document_with_notes(cls.notes))

    def test_complete_notes_do_not_need_the_python_fallback_reader(self):
        with patch('pypdf.PdfReader', side_effect=AssertionError('Slow reader was used')):
            self.assertEqual(_missing_note_ids(self.pdf, self.notes), set())

    def test_emoji_in_middle_is_verified_and_cannot_be_substituted(self):
        notes = {'1': 'Önce 😀 sonra 🙃 Türkçe.'}
        pdf = _render_pdf(document_with_notes(notes))
        with patch('pypdf.PdfReader', side_effect=AssertionError('Slow reader was used')):
            self.assertEqual(_missing_note_ids(pdf, notes), set())
        for changed in ('Önce sonra 🙃 Türkçe.', 'Önce 😀 sonra 😁 Türkçe.'):
            self.assertEqual(_missing_note_ids(pdf, {'1': changed}), {'1'})

    def test_note_markup_preserves_explicit_presentation_and_joiners(self):
        explicit = '😀\ufe0f 😀\ufe0e 😶\u200d🌫️ 🐻\u200d❄️'
        self.assertEqual(_note_html(explicit + '<&'), explicit + '&lt;&amp;')

    def test_missing_native_package_and_native_read_failure_preserve_downloads(self):
        for error in (ImportError('missing package'), RuntimeError('native reader failed')):
            with self.subTest(error=type(error).__name__), \
                    patch('core.paper_pdf._pdfium_page_texts', side_effect=error), \
                    self.assertLogs('core.paper_pdf', level='WARNING'):
                self.assertEqual(_missing_note_ids(self.pdf, self.notes), set())

    def test_text_order_disagreement_is_confirmed_by_the_compatibility_reader(self):
        with patch('core.paper_pdf._pdfium_page_texts', return_value=iter(['Different text order'])):
            self.assertEqual(_missing_note_ids(self.pdf, self.notes), set())
            self.assertEqual(_missing_note_ids(self.pdf, {'2': 'This note is really missing'}), {'2'})

    def test_images_are_fetched_once_across_multiple_layout_passes(self):
        document = Document()
        _configure_document(document)
        document.add_paragraph('Bir [[PAPER_FOOTNOTE_1]] ve iki [[PAPER_FOOTNOTE_2]]', style='Paper Body')
        png = BytesIO()
        Image.new('RGB', (80, 40), '#316c96').save(png, format='PNG')
        document.add_picture(BytesIO(png.getvalue()), width=Cm(2))
        source = BytesIO()
        document.save(source)
        data = _patch_footnotes(source.getvalue(), [
            {'id': n, 'marker': f'[[PAPER_FOOTNOTE_{n}]]', 'text': f'Dipnot {n}.'}
            for n in (1, 2)
        ])
        fetched_images = []
        fetch = _WordProjection.fetch_asset

        def fetch_asset(projection, url, *args, **kwargs):
            if url.startswith(ASSET_ROOT + 'image-'):
                fetched_images.append(url)
            return fetch(projection, url, *args, **kwargs)

        with patch.object(_WordProjection, 'fetch_asset', fetch_asset), \
                patch.object(HTML, 'render', autospec=True, side_effect=HTML.render) as render:
            pdf = _render_pdf(data)
        self.assertGreaterEqual(render.call_count, 2)
        self.assertEqual(len(fetched_images), 1)
        self.assertEqual(_missing_note_ids(pdf, {'1': 'Dipnot 1.', '2': 'Dipnot 2.'}), set())
