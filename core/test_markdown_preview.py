from django.test import SimpleTestCase

from core.answer_git import build_answer_render_preview
from core.templatetags.custom_tags import safe_markdownify, truncate_math_safe


class MarkdownPreviewTests(SimpleTestCase):
    def test_triple_emphasis_is_closed_when_preview_cuts_inside_it(self):
        raw_text = (
            '***"Diğer primatlarda da ahlaki yargının izleri görülüyor. '
            + ('Bu uzun alıntı önizleme sınırını geçiyor. ' * 40)
            + '"***'
        )

        preview = truncate_math_safe(raw_text, 1000)
        rendered = str(safe_markdownify(preview))

        self.assertTrue(preview.endswith('***'))
        self.assertNotIn('***', rendered)
        self.assertIn('<strong><em>', rendered)
        self.assertIn('</em></strong>', rendered)

    def test_preview_uses_a_nearby_word_boundary(self):
        raw_text = ('tamkelime ' * 150) + 'son'

        preview = truncate_math_safe(raw_text, 1003)

        self.assertTrue(preview.endswith('tamkelime'))
        self.assertNotIn('tamkeli***', preview)

    def test_preview_does_not_include_a_partial_markdown_link(self):
        raw_text = (
            ('Önceki metin. ' * 70)
            + '[çok uzun bağlantı başlığı '
            + ('devam ' * 50)
            + '](https://example.com/uzun-baglanti)'
        )

        preview = truncate_math_safe(raw_text, 1000)

        self.assertNotIn('[çok uzun bağlantı', preview)

    def test_preview_does_not_cut_inside_display_math(self):
        raw_text = 'Başlangıç metni $$' + ('x + y ' * 300) + '$$ son'

        preview = truncate_math_safe(raw_text, 1000)

        self.assertEqual(preview, 'Başlangıç metni')

    def test_revision_preview_uses_markup_safe_truncation(self):
        raw_text = '***' + ('biçimli uzun metin ' * 80).rstrip() + '***'

        rendered = build_answer_render_preview(raw_text, 520)

        self.assertNotIn('***', rendered)
        self.assertIn('<strong><em>', rendered)


class BlockEmphasisTests(SimpleTestCase):
    def test_mixed_numbered_outline_preserves_nested_emphasis(self):
        source = ('a.\n---\n1. Ben kimim?\n1.1. Birinci alt madde.\n'
                  '1.2. İkinci alt madde.\n'
                  '1.3. Demografik bilgilerin ötesine geçersek, ***gerçekten*** kim olduğunu nasıl açıklayabilirsin?\n'
                  '2. Neden buradayım?\n3. **Ne yapmalı?**\n4. *Nasıl yapmalı?*')
        html = str(safe_markdownify(source))
        self.assertIn('answer-outline-level-2', html)
        self.assertIn('<strong><em>gerçekten</em></strong>', html)
        self.assertIn('<strong>Ne yapmalı?</strong>', html)
        self.assertIn('<em>Nasıl yapmalı?</em>', html)
        self.assertNotIn('***', html)

    def test_emphasis_survives_custom_headings_and_nested_numbered_items(self):
        for prefix in ('', '\u2003\u2003', '> ', '-- ', '---- ', '------ ', '== ', '1.1. '):
            with self.subTest(prefix=prefix):
                html = str(safe_markdownify(prefix + 'Bunların ötesine geçersek, ***gerçekten*** kim olduğunu **açıkla** ve *yaz*.'))
                self.assertIn('<strong><em>gerçekten</em></strong>', html)
                self.assertIn('<strong>açıkla</strong>', html)
                self.assertIn('<em>yaz</em>', html)
                self.assertNotIn('***', html)

    def test_custom_blocks_still_sanitize_unsafe_html(self):
        for prefix in ('-- ', '1.1. '):
            html = str(safe_markdownify(prefix + '**metin** <img src="x" onerror="alert(1)"> <script>alert(2)</script>'))
            self.assertIn('<strong>metin</strong>', html)
            self.assertNotIn('onerror=', html)
            self.assertNotIn('<script>', html)

    def test_explicit_code_keeps_literal_asterisks(self):
        for source in ('`***gerçekten***`', '```\n***gerçekten***\n```'):
            html = str(safe_markdownify(source))
            self.assertIn('***gerçekten***', html)
            self.assertNotIn('<strong>', html)
