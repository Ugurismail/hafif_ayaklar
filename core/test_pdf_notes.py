from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase
from docx import Document
from pypdf import PdfReader
from weasyprint import HTML

from .paper_export import _configure_document, _patch_footnotes
from .paper_pdf import (
    _missing_note_ids, _normalize_note_text, _render_pdf, _unplaced_note_ids,
)


def document_with_notes(notes):
    document = Document()
    _configure_document(document)
    document.add_paragraph('Önceki paragraf. ' * 200, style='Paper Body')
    for number in notes:
        document.add_paragraph(f'Sav {number} [[PAPER_FOOTNOTE_{number}]]', style='Paper Body')
    document.add_paragraph('Sonraki paragraf.', style='Paper Body')
    source = BytesIO()
    document.save(source)
    return _patch_footnotes(source.getvalue(), [
        {'id': number, 'marker': f'[[PAPER_FOOTNOTE_{number}]]', 'text': text}
        for number, text in notes.items()
    ])


class PdfNoteTests(SimpleTestCase):
    def test_invisible_copy_paste_characters_do_not_reject_complete_footnotes(self):
        notes = {'1': 'Bir an\u00adlam, bağ\u200blantı ve \ufeffbaşlangıç. \u2060Son söz\u200e.'}
        pdf = _render_pdf(document_with_notes(notes))
        pages = PdfReader(BytesIO(pdf)).pages
        self.assertEqual(len(pages), 1)
        self.assertEqual(_missing_note_ids(pdf, notes), set())
        self.assertIn('Biranlam,bağlantıvebaşlangıç.Sonsöz.',
                      _normalize_note_text(pages[0].extract_text()))
        self.assertNotIn('Notlar', pages[0].extract_text())

    def test_multi_page_note_is_complete_and_linked_without_moving_short_notes(self):
        long_note = ' '.join(f'açıklama{number:04d}' for number in range(1800))
        notes = {'1': 'Kısa dipnot sayfa altında.', '2': long_note}
        pdf = _render_pdf(document_with_notes(notes))
        reader = PdfReader(BytesIO(pdf))
        self.assertGreater(len(reader.pages), 3)
        self.assertIn('Kısa dipnot sayfa altında.', reader.pages[0].extract_text())
        self.assertIn('*', reader.pages[0].extract_text())
        self.assertIn('[2]', reader.pages[0].extract_text())
        self.assertIn('Notlar', reader.pages[1].extract_text())
        self.assertEqual(_missing_note_ids(pdf, notes), set())
        text = _normalize_note_text(''.join(page.extract_text() for page in reader.pages))
        for number in range(1800):
            self.assertEqual(text.count(f'açıklama{number:04d}'), 1)
        destinations = [annotation.get_object().get('/Dest')
                        for page in reader.pages for annotation in page.get('/Annots', [])]
        self.assertIn('note-body-2', destinations)
        self.assertIn('note-call-2', destinations)

    def test_off_page_text_is_recovered_even_when_it_is_extractable_from_pdf(self):
        notes = {'1': ' '.join(f'ayrıntı{number:04d}' for number in range(2500))}
        layouts = []
        original = HTML.render

        def inspect(renderer, *args, **kwargs):
            document = original(renderer, *args, **kwargs)
            layouts.append(_unplaced_note_ids(document, notes))
            return document

        # Exercise geometry recovery independently of the early size safeguard.
        with patch('core.paper_pdf.MAX_FOOTNOTE_CHARACTERS', 100000), \
                patch.object(HTML, 'render', inspect):
            pdf = _render_pdf(document_with_notes(notes))
        self.assertEqual(layouts[0], {'1'})
        self.assertEqual(layouts[-1], set())
        self.assertEqual(_missing_note_ids(pdf, notes), set())

    def test_missing_words_are_still_rejected_by_the_content_check(self):
        pdf = _render_pdf(document_with_notes({'1': 'Notun başlangıcı ve sonu.'}))
        self.assertEqual(_missing_note_ids(pdf, {'1': 'Notun başlangıcı EKSİK METİN ve sonu.'}), {'1'})

    def test_unbroken_long_note_wraps_inside_page_margins(self):
        notes = {'1': 'https://example.com/' + 'uzunadres' * 200 + '?son=1'}
        pdf = _render_pdf(document_with_notes(notes))
        self.assertEqual(_missing_note_ids(pdf, notes), set())

    def test_notes_in_numbered_items_are_not_duplicated(self):
        document = Document()
        _configure_document(document)
        document.add_paragraph('1.\tMadde [[PAPER_FOOTNOTE_1]]', style='Paper Numbered Item')
        source = BytesIO()
        document.save(source)
        notes = {'1': 'Maddenin açıklaması.'}
        data = _patch_footnotes(source.getvalue(), [
            {'id': 1, 'marker': '[[PAPER_FOOTNOTE_1]]', 'text': notes['1']},
        ])
        pdf = _render_pdf(data)
        text = ''.join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
        self.assertEqual(text.count(notes['1']), 1)
        self.assertNotIn('Notlar', text)
