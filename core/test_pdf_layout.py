from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase
from docx import Document
from lxml import html

from core.pdf_layout import split_inline_html
from core.paper_export import _configure_document, _patch_footnotes
from core.paper_pdf import _WordProjection


class PdfLayoutTests(SimpleTestCase):
    def test_long_nested_formatting_preserves_text_and_links(self):
        content = '<span style="font-weight:bold"><a href="https://example.com">' + ('Türkçe &amp; metin ' * 1000) + '</a></span>SON'
        parts = split_inline_html(content, limit=300)
        self.assertGreater(len(parts), 10)
        trees = [html.fragment_fromstring(part, create_parent='div') for part in parts]
        self.assertEqual(''.join(tree.text_content() for tree in trees),
                         html.fragment_fromstring(content, create_parent='div').text_content())
        for tree in trees[:-1]:
            self.assertTrue(tree.xpath('.//span[@style="font-weight:bold"]/a[@href="https://example.com"]'))

    def test_notes_images_and_line_breaks_are_not_lost_or_duplicated(self):
        note = '<span id="note-call-1"><span class="footnote" data-note-mark="*">Dipnot ' + ('uzun ' * 100) + '</span></span>'
        content = ('önce ' * 100) + note + '<img src="https://paper.invalid/image-1"><br>' + ('sonra ' * 100)
        joined = ''.join(split_inline_html(content, limit=100))
        tree = html.fragment_fromstring(joined, create_parent='div')
        self.assertEqual(len(tree.xpath('.//*[@id="note-call-1"]')), 1)
        self.assertEqual(len(tree.xpath('.//img')), 1)
        self.assertEqual(len(tree.xpath('.//br')), 1)
        self.assertEqual(tree.text_content(), html.fragment_fromstring(content, create_parent='div').text_content())

    def test_long_unbroken_tokens_are_also_bounded(self):
        content = 'x' * 25001
        parts = split_inline_html(content, limit=1000)
        self.assertEqual(''.join(parts), content)
        self.assertLessEqual(max(map(len, parts)), 1256)

    def test_small_paragraphs_are_unchanged(self):
        for content in ['Kısa metin', '<b>Kalın</b> ve <i>italik</i>', '<br>']:
            self.assertEqual(split_inline_html(content), [content])

    def test_projection_keeps_first_indent_and_only_one_bookmark(self):
        from core.paper_export import _add_bookmark
        document = Document()
        _configure_document(document)
        paragraph = document.add_paragraph('Uzun metin ' * 2000, style='Paper Body')
        _add_bookmark(paragraph, 1, 'long_text')
        source = BytesIO()
        document.save(source)
        tree = html.fromstring(_WordProjection(source.getvalue()).html())
        paragraphs = tree.xpath('//p')
        self.assertGreater(len(paragraphs), 1)
        self.assertEqual(len(tree.xpath('//*[@id="long_text"]')), 1)
        self.assertNotIn('text-align-last:justify', paragraphs[0].get('style'))
        self.assertIn('text-indent:0', paragraphs[1].get('style'))
        self.assertNotIn('margin-bottom:0', paragraphs[-1].get('style'))

    def test_footnotes_use_indexed_candidates_and_keep_document_order(self):
        from core.paper_export import _replace_footnote_marker
        document = Document()
        notes = []
        for i in range(1, 301):
            marker = f'[[PAPER_FOOTNOTE_{i}]]'
            document.add_paragraph(f'Metin {marker}')
            notes.append({'id': i, 'marker': marker, 'text': f'Not {i}'})
        source = BytesIO()
        document.save(source)
        with patch('core.paper_export._replace_footnote_marker', wraps=_replace_footnote_marker) as replace:
            data = _patch_footnotes(source.getvalue(), notes)
        self.assertEqual(replace.call_count, len(notes))
        self.assertTrue(all(len(call.kwargs['text_elements']) == 1 for call in replace.call_args_list))
        projected = _WordProjection(data).html()
        self.assertNotIn('PAPER_FOOTNOTE_', projected)
        self.assertEqual(projected.count('id="note-call-'), 300)
        self.assertLess(projected.index('note-call-1"'), projected.index('note-call-300"'))
