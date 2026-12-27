import re
import unicodedata
from hashlib import blake2s

from django.core.cache import caches

from django import template
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.utils.html import escape
from core.models import Question, PollVote, Definition,Reference
from django.contrib.auth.models import User
from urllib.parse import quote_plus, urlparse, unquote
from html import unescape as html_unescape

from core.content_link_preload import (
    MAX_CONTENT_ID,
    get_preloaded_definition,
    get_preloaded_question,
    get_preloaded_reference,
    get_preloaded_user,
)
from core.diagram_markup import (
    DIAGRAM_MARKER_PATTERN,
    decode_diagram_payload,
    render_diagram_html,
)



register = template.Library()

HASHTAG_CHARS = r'A-Za-z0-9_ğüşöçıİĞÜŞÖÇ'
# Hashtag'i yalnız doğal metin bağlamında yakala:
# start, whitespace veya açıcı/ayırıcı noktalama sonrası gelsin.
# Böylece URL fragment'leri (ör. /page#SH1) korunur.
HASHTAG_PATTERN = re.compile(
    rf'(^|[\s(\[{{>"\'“‘,;:!?])#([{HASHTAG_CHARS}]+)'
)
MATH_SEGMENT_PATTERN = re.compile(
    r'(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<!\\)\$(?!\$)(.+?)(?<!\\)\$(?!\$)',
    re.DOTALL,
)
MARKDOWN_INLINE_TOKEN_PATTERNS = (
    re.compile(r'!?\[[^\]\n]*\]\([^\)\n]*\)'),
    re.compile(DIAGRAM_MARKER_PATTERN),
    re.compile(
        r'\((?:kaynak|k|tanim|t|bkz|ref|r):[^\)]*\)',
        flags=re.IGNORECASE,
    ),
)
REFERENCE_LINK_PATTERN = re.compile(
    r'\((?:kaynak|k):(\d{1,19})'
    r'(?:(?:,\s*sayfa:([^)]+))|(?:\s*s:([^)]+)))?\)',
    re.IGNORECASE,
)


def _apply_outside_math(text, transform):
    if not text:
        return ""

    if '$' not in text:
        return transform(str(text))
    result = []
    last_end = 0
    for match in MATH_SEGMENT_PATTERN.finditer(str(text)):
        result.append(transform(str(text)[last_end:match.start()]))
        result.append(match.group(0))
        last_end = match.end()
    result.append(transform(str(text)[last_end:]))
    return ''.join(result)


def _build_hashtag_link(hashtag_name):
    if hashtag_name.isascii() and hashtag_name.isdigit():
        return f'#{hashtag_name}'
    url = reverse('hashtag_view', args=[hashtag_name.lower()])
    return f'<a href="{url}" class="hashtag-link">#{hashtag_name}</a>'

@register.filter
def get_item(dictionary, key):
    return dictionary.get(key, 0)

@register.filter
def dict_get(dictionary, key):
    if dictionary is None:
        return None
    return dictionary.get(key)

@register.filter
def bkz_link(text):
    pattern = r'\(bkz:\s*(.*?)\)'
    def replace(match):
        query = match.group(1).strip()
        url = reverse('bkz', args=[query])
        return f'(bkz: <a href="{url}" target="_blank" rel="noopener noreferrer" style="text-decoration: none;">{escape(query)}</a>)'

    return mark_safe(_apply_outside_math(text, lambda chunk: re.sub(pattern, replace, chunk)))


@register.filter
def ref_link(text):
    pattern = r'\((?:ref|r):([^\)]+)\)'
    question_cache = {}

    def replace_ref(match):
        ref_text = match.group(1).strip()
        cache_key = ref_text.casefold()
        q = question_cache.get(cache_key)
        if q is None and cache_key not in question_cache:
            is_preloaded, q = get_preloaded_question(ref_text)
            if not is_preloaded:
                q = Question.objects.only('slug').filter(question_text__iexact=ref_text).first()
            question_cache[cache_key] = q
        if q is not None:
            url = reverse('question_detail', args=[q.slug])
            return f'<a href="{url}" target="_blank" style="text-decoration: none;">{escape(ref_text)}</a>'
        create_url = reverse('add_question_from_search') + f'?q={quote_plus(ref_text)}'
        return f'<a href="{create_url}" target="_blank" style="text-decoration: none;">{escape(ref_text)}</a>'

    return mark_safe(_apply_outside_math(text, lambda chunk: re.sub(pattern, replace_ref, chunk)))

@register.filter
def user_has_voted(options, user):
    return PollVote.objects.filter(option__in=options, user=user).exists()

@register.filter
def field_by_name(form, name):
    return form[name]

@register.filter
def split(value, separator=' '):
    return value.split(separator)

@register.filter
def tanim_link(text):
    """
    Metin içerisinde (tanim:Özgürlük:42) kalıplarını yakalayıp, popover oluşturur.
    """
    if not text:
        return ""

    # Pattern: (tanim:kelime:ID) veya kısa form (t:kelime:ID)
    #  Grup 1 => kelime
    #  Grup 2 => id
    pattern = re.compile(r'\((?:tanim|t):([^:]+):(\d{1,19})\)')
    # Tanım içinde geçen kaynak notlarını popover'da göstermeyelim.
    source_pattern = re.compile(
        r'\((?:kaynak|k):\d+(?:(?:,\s*sayfa:[^)]+)|(?:\s*s:[^)]+))?\)'
    )
    definition_cache = {}

    def replacer(match):
        question_word = match.group(1).strip()  # "Özgürlük"
        def_id_str    = match.group(2).strip()  # "42"
        if int(def_id_str) > MAX_CONTENT_ID:
            return match.group(0)
        definition = definition_cache.get(def_id_str)
        if definition is None and def_id_str not in definition_cache:
            is_preloaded, definition = get_preloaded_definition(def_id_str)
            if not is_preloaded:
                definition = (
                    Definition.objects.select_related('user')
                    .only('id', 'definition_text', 'user__username')
                    .filter(id=def_id_str)
                    .first()
                )
            definition_cache[def_id_str] = definition
        if definition is not None:
            # Tanım metni
            def_text = definition.definition_text
            clean_def_text = source_pattern.sub('', def_text)
            clean_def_text = re.sub(r'\s{2,}', ' ', clean_def_text).strip()
            # (İstersen "definition.user.username" vs. de popover’a ekleyebilirsin.)
            user_name = definition.user.username


            # HTML popover
            # Bootstrap 5: data-bs-toggle="popover" data-bs-content="..."
            # Hover/focus ile açtırmak için -> data-bs-trigger="hover focus"
            return f'''<span class="tanim-popover" 
                          style="text-decoration:underline; cursor:pointer;"
                          data-bs-toggle="popover" 
                          data-bs-placement="top" 
                          data-bs-trigger="hover focus"
                          data-bs-title="{escape(user_name)}"
                          data-bs-content="{escape(clean_def_text)}">
                          {escape(question_word)}
                       </span>'''
        # ID bulunamadıysa => orijinal metni döndürmek yerine 
        # plain text olarak "kelime" döndürebiliriz veya "Tanım yok" diyen bir span.
        return escape(question_word)

    # text içinde tüm (tanim:word:id) kalıplarını replacer ile değiştir.
    new_text = _apply_outside_math(text, lambda chunk: pattern.sub(replacer, chunk))

    return mark_safe(new_text)


def _references_for_ids(reference_ids):
    reference_cache = {}
    missing_reference_ids = set()
    for reference_id in reference_ids:
        if reference_id > MAX_CONTENT_ID:
            continue
        is_preloaded, reference = get_preloaded_reference(reference_id)
        if is_preloaded:
            reference_cache[reference_id] = reference
        else:
            missing_reference_ids.add(reference_id)
    if missing_reference_ids:
        reference_cache.update(Reference.objects.only(
            'id',
            'author_surname',
            'author_name',
            'year',
            'metin_ismi',
            'rest',
            'abbreviation',
        ).in_bulk(missing_reference_ids))
    return reference_cache


@register.filter
def reference_link(text):
    """
    Metin içinde (kaynak:ID[, sayfa:NUM]) kalıplarını yakalar.
    Her unique ID için sırayla [1], [2], [3] vs. gösterir.
    Hover (veya tooltip) ile tam künyeyi gösterir.
    """
    if not text:
        return ""

    reference_map = {}
    current_index = 1

    pattern = REFERENCE_LINK_PATTERN
    reference_ids = {
        int(match.group(1))
        for match in pattern.finditer(str(text))
    }
    reference_cache = _references_for_ids(reference_ids)

    def replace_reference(match):
        nonlocal current_index
        ref_id_str = match.group(1)
        sayfa = match.group(2) or match.group(3)  # Opsiyonel: None veya string (12-14, 123a vs.)
        ref_id = int(ref_id_str)
        if ref_id > MAX_CONTENT_ID:
            return match.group(0)

        if ref_id not in reference_map:
            reference_map[ref_id] = current_index
            current_index += 1

        ref_num = reference_map[ref_id]

        ref_obj = reference_cache.get(ref_id)

        if ref_obj is not None:
            # Çoklu yazarları düzgün formatla
            surnames = [s.strip() for s in ref_obj.author_surname.split(';') if s.strip()]
            names = [n.strip() for n in ref_obj.author_name.split(';') if n.strip()]

            authors = []
            for i in range(max(len(surnames), len(names))):
                surname = surnames[i] if i < len(surnames) else ''
                name = names[i] if i < len(names) else ''
                if surname or name:
                    authors.append(f"{surname}, {name}".strip(', '))

            author_str = '; '.join(authors)
            metin = f". {ref_obj.metin_ismi}" if ref_obj.metin_ismi else ""
            full_citation = f"{author_str}{metin} ({ref_obj.year}). {ref_obj.rest}"
            if ref_obj.abbreviation:
                full_citation += f" [{ref_obj.abbreviation}]"
            if sayfa:
                full_citation += f", s. {sayfa.strip()}"
        else:
            full_citation = f"Kaynak bulunamadı (ID: {ref_id})"

        html = f'<sup class="reference-tooltip" data-bs-toggle="tooltip" title="{escape(full_citation)}">[{ref_num}]</sup>'
        return html

    # HTML etiketlerinin/attribute'larının içini değiştirmeyelim.
    # Aksi halde data-bs-content gibi attribute'larda HTML kırılabilir.
    def transform_chunk(chunk):
        chunks = re.split(r'(<[^>]+>)', chunk)
        for i, subchunk in enumerate(chunks):
            if subchunk.startswith('<') and subchunk.endswith('>'):
                continue
            chunks[i] = pattern.sub(replace_reference, subchunk)
        return ''.join(chunks)

    new_text = _apply_outside_math(text, transform_chunk)
    return mark_safe(new_text)

@register.filter
def highlight(text, keyword):
    """
    'text' içinde 'keyword' kelimesi geçiyorsa, 
    <mark>...</mark> ile vurgulansın (case-insensitive).
    """
    if not keyword:
        return text  # aranan kelime boşsa, değiştirmeden dön

    # Tüm 'keyword' geçen yerleri bul, <mark> ekle
    pattern = re.compile(re.escape(keyword), re.IGNORECASE)
    highlighted = pattern.sub(
        lambda m: f'<mark>{m.group(0)}</mark>',
        text
    )
    return mark_safe(highlighted)

@register.filter
def mention_link(text):
    # @ ile başlayan ve sonrasında max 3 kelime yakala
    # Use `\w` to support unicode letters like î/û/â etc, and normalize common dash variants.
    pattern = r'@([\w.\-\u00A0 ]{1,50})'  # 50 karakterlik kullanıcı adı limiti
    user_cache = {}

    def replace(match):
        import unicodedata

        candidate = unicodedata.normalize('NFKC', match.group(1))
        candidate = candidate.replace('\u00A0', ' ')  # nbsp -> space
        for dash in ('‐', '‑', '‒', '–', '—', '−'):
            candidate = candidate.replace(dash, '-')
        candidate = ' '.join(candidate.split())

        words = candidate.split()
        for i in range(len(words), 0, -1):
            username = ' '.join(words[:i])
            cache_key = username.casefold()
            user = user_cache.get(cache_key)
            if user is None and cache_key not in user_cache:
                is_preloaded, user = get_preloaded_user(username)
                if not is_preloaded:
                    user = User.objects.only('username').filter(username__iexact=username).first()
                user_cache[cache_key] = user
            if user is not None:
                url = reverse('user_profile', args=[user.username])
                # kalan kelimeler ek veya düz metin olur
                tail = ' '.join(words[i:])
                safe_username = escape(username)
                safe_tail = escape(tail) if tail else ""
                return f'<a href="{url}" class="mention">@{safe_username}</a>{(" " + safe_tail) if safe_tail else ""}'
            continue
        # hiçbiri yoksa düz metin döndür
        return f'@{escape(candidate)}'

    result = _apply_outside_math(text, lambda chunk: re.sub(pattern, replace, chunk))
    return mark_safe(result)

@register.filter
def collapsible_images(text):
    """
    Standalone markdown görüntülerini küçük açılır/kapanır blok olarak gösterir.
    Kaynaklar gibi collapse davranışı sağlar ama daha kompakt kalır.
    """
    if not text:
        return ""

    if '<img' not in text.lower():
        return mark_safe(text)

    def parse_attrs(raw_attrs):
        attrs = {}
        for key, value in re.findall(r'([a-zA-Z_:][a-zA-Z0-9_:\-]*)\s*=\s*"([^"]*)"', raw_attrs):
            attrs[key.lower()] = html_unescape(value)
        return attrs

    def build_image_name(src_value, alt_value):
        if alt_value and alt_value.strip():
            return alt_value.strip()
        parsed = urlparse(src_value or "")
        filename = unquote(parsed.path.rsplit('/', 1)[-1]).strip()
        return filename or "Gorsel"

    def build_details_html(raw_attrs):
        attrs = parse_attrs(raw_attrs)
        src = (attrs.get('src') or '').strip()
        if not src:
            return None

        alt = (attrs.get('alt') or '').strip()
        image_name = build_image_name(src, alt)

        safe_src = escape(src)
        safe_name = escape(image_name)
        safe_alt = escape(alt if alt else image_name)

        return (
            '<details class="answer-image-toggle">'
            '<summary class="answer-image-summary">'
            '<span class="answer-image-summary-main">'
            '<span class="answer-image-summary-arrow" aria-hidden="true">&#9656;</span>'
            '<span class="answer-image-summary-label">Gorsel</span>'
            f'<span class="answer-image-summary-name">{safe_name}</span>'
            '</span>'
            f'<img class="answer-image-summary-thumb" width="42" height="42" src="{safe_src}" alt="{safe_alt}" loading="lazy" decoding="async">'
            '</summary>'
            '<div class="answer-image-content">'
            f'<img class="answer-image-enlargeable" src="{safe_src}" alt="{safe_alt}" loading="lazy" decoding="async">'
            '</div>'
            '</details>'
        )

    paragraph_with_image_pattern = re.compile(
        r'<p>\s*(.*?)\s*<img\s+([^>]*?)\s*/?>\s*(.*?)\s*</p>',
        flags=re.IGNORECASE | re.DOTALL
    )

    def replace_paragraph(match):
        before_html = (match.group(1) or '').strip()
        attrs_raw = match.group(2)
        after_html = (match.group(3) or '').strip()

        details_html = build_details_html(attrs_raw)
        if not details_html:
            return match.group(0)

        parts = []
        if before_html:
            parts.append(f'<p>{before_html}</p>')
        parts.append(details_html)
        if after_html:
            parts.append(f'<p>{after_html}</p>')

        return ''.join(parts)

    # Tek geçiş uygula. Döngüsel tekrar, bazı içeriklerde üretilen HTML'i
    # tekrar eşleştirip metni sonsuz büyütebiliyor.
    transformed = paragraph_with_image_pattern.sub(replace_paragraph, text)
    return mark_safe(transformed)

@register.filter
def hashtag_link(text):
    """
    Convert #hashtags to clickable links
    Supports Turkish characters: ç, ğ, ı, ö, ş, ü and their uppercase versions
    """
    def replace(match):
        prefix = match.group(1)
        hashtag_name = match.group(2)
        return f'{prefix}{_build_hashtag_link(hashtag_name)}'

    result = HASHTAG_PATTERN.sub(replace, text)
    return mark_safe(result)

@register.filter
def safe_markdownify(text, arg='default'):
    return _finish_markdown(*_prepare_markdown(text, arg)) if text else ""


# Plain prose only. Each line must start with a letter, ruling out lists,
# indentation, horizontal rules and headings. Dots inside URLs must go
# through the regular Markdown/linkifier pipeline.
_PLAIN_LINE = re.compile(r'[A-Za-zÇĞİÖŞÜçğıöşü][A-Za-zÇĞİÖŞÜçğıöşü0-9 ,;:!?…“”‘’().]*')


def _plain_prose(text):
    if re.search(r'\.(?![. \n]|$)', text) or '\n\n\n' in text:
        return None
    paragraphs = text.split('\n\n')
    for paragraph in paragraphs:
        for line in paragraph.split('\n'):
            if line.endswith(' ') or not _PLAIN_LINE.fullmatch(line):
                return None
    return mark_safe('\n'.join(
        '<p>' + str(escape(p)).replace('\n', '<br>\n') + '</p>' for p in paragraphs
    ))


@register.filter
def published_markdown(text, arg='default'):
    # Only persisted public entries use this cache. Never cache page HTML,
    # draft text, viewer controls or the availability of linked entries.
    if not text or len(text) > 64000 or re.search(DIAGRAM_MARKER_PATTERN, text):
        return safe_markdownify(text, arg)
    if arg == 'default' and (len(text) <= 1000 or '\n' not in text):
        plain = _plain_prose(text)
        if plain is not None:
            return plain
    key = 'entry:v1:' + blake2s((arg + '\0' + text).encode()).hexdigest()
    cache = caches['published_text']
    prepared = cache.get(key)
    if prepared is None:
        prepared = _prepare_markdown(text, arg)
        if len(prepared[0].encode()) <= 65536:
            cache.set(key, prepared, 600)
    return _finish_markdown(*prepared)


def _prepare_markdown(text, arg):
    """
    Markdownify with hashtag protection
    Converts hashtags after markdown only on text nodes, so URL fragments
    like https://example.com/page#section are not corrupted.
    Supports Turkish characters: ç, ğ, ı, ö, ş, ü and their uppercase versions
    """
    import uuid
    from markdownify.templatetags.markdownify import markdownify as original_markdownify
    from core.entry_references import transform_markdown_prose

    text_with_placeholders = text
    hashtag_map = {}
    spacer_map = {}
    block_map = {}
    indent_map = {}
    outline_map = {}
    diagram_map = {}
    escaped_entry_map = {}

    def _store_escaped_entry(match):
        placeholder = f"LITERALENTRY{uuid.uuid4().hex}END"
        escaped_entry_map[placeholder] = match.group(0)[1:]
        return placeholder

    # Protect TeX blocks so Markdown doesn't eat backslashes like `\\` (align/matrix).
    # We restore as HTML-escaped text so BLEACH safety is preserved.
    math_map = {}
    display_math_re = re.compile(r'\$\$(.+?)\$\$', re.DOTALL)
    inline_math_re = re.compile(r'(?<!\\)\$(?!\$)(.+?)(?<!\\)\$(?!\$)', re.DOTALL)

    def _normalize_math_backslashes(raw_block: str) -> str:
        """
        Normalize double-escaped TeX commands inside math blocks.
        Example: $$\\int_0^\\infty$$ -> $$\\int_0^\\infty$$ with single slashes.
        """
        if raw_block.startswith('$$') and raw_block.endswith('$$'):
            delim = '$$'
            content = raw_block[2:-2]
        elif raw_block.startswith('$') and raw_block.endswith('$'):
            delim = '$'
            content = raw_block[1:-1]
        else:
            delim = ''
            content = raw_block

        # Convert accidental double-escaped commands (\\int -> \int) without touching line breaks.
        content = re.sub(r'\\\\([A-Za-z])', r'\\\1', content)
        # Fix accidental single backslash row breaks like "\3" or "\ 3" -> "\\ 3".
        # Already-correct row breaks such as "\\ 3" must be left untouched.
        content = re.sub(r'(?<!\\)\\\s*(\d)', lambda m: "\\\\ " + m.group(1), content)
        return f"{delim}{content}{delim}"

    def _store_math_block(raw_block: str) -> str:
        # Some users naturally end TeX lines with a single "\" before newline.
        # In TeX environments like align/pmatrix, line breaks require "\\".
        # Normalize only the "backslash + newline" case to avoid touching valid commands.
        raw_block = re.sub(r'\\[ \t]*\r?\n', r'\\\\\n', raw_block)
        raw_block = _normalize_math_backslashes(raw_block)
        placeholder = f"MATH_{uuid.uuid4().hex[:10]}_END"
        math_map[placeholder] = escape(raw_block)
        return placeholder

    def _store_hashtag(match):
        prefix = match.group(1)
        hashtag_name = match.group(2)
        placeholder = f"HASHTAG_{uuid.uuid4().hex[:10]}_END"
        hashtag_map[placeholder] = _build_hashtag_link(hashtag_name)
        return f"{prefix}{placeholder}"

    def _store_spacer(match):
        newline_count = match.group(0).count('\n')
        extra_breaks = max(1, newline_count - 2)
        placeholder = f"SPACER_{uuid.uuid4().hex[:10]}_END"
        spacer_map[placeholder] = '<br>' * extra_breaks
        return f"\n\n{placeholder}\n\n"

    def _render_block_inline(content):
        # These custom blocks are restored after the main Markdown pass.
        # Parse their content now, using the same sanitizer as ordinary prose.
        rendered = str(original_markdownify(content.strip(), arg)).strip()
        if rendered.startswith('<p>') and rendered.endswith('</p>'):
            return rendered[3:-4]
        return rendered

    def _store_block(tag_name, content=''):
        placeholder = f"BLOCK_{uuid.uuid4().hex[:10]}_END"
        if tag_name == 'hr':
            block_map[placeholder] = '<hr>'
        else:
            block_map[placeholder] = f'<{tag_name}>{_render_block_inline(content)}</{tag_name}>'
        return placeholder

    def _store_indent(match):
        prefix = match.group(1)
        placeholder = f"INDENT_{uuid.uuid4().hex[:10]}_END"
        indent_map[placeholder] = '<span class="answer-paragraph-indent" aria-hidden="true"></span>'
        return f"{prefix}{placeholder}"

    def _store_outline_block(lines):
        placeholder = f"OUTLINE_{uuid.uuid4().hex[:10]}_END"
        items = []
        for marker, content in lines:
            level = marker.rstrip('.').count('.') + 1
            items.append(
                '<div class="answer-outline-item '
                f'answer-outline-level-{level}" style="--outline-depth:{min(level - 1, 12)}" data-outline-level="{level}">'
                f'<span class="answer-outline-marker">{escape(marker)}</span>'
                f'<span class="answer-outline-content">{_render_block_inline(content)}</span>'
                '</div>'
            )
        outline_map[placeholder] = '<div class="answer-outline-list">' + ''.join(items) + '</div>'
        return placeholder

    def _store_diagram(match):
        encoded_payload = match.group(1)
        payload = decode_diagram_payload(encoded_payload)
        if not payload:
            return match.group(0)
        placeholder = f"DIAGRAM_{uuid.uuid4().hex[:10]}_END"
        diagram_map[placeholder] = render_diagram_html(payload, encoded_payload)
        return f"\n\n{placeholder}\n\n"

    def _replace_numbered_outline_blocks(raw_text):
        line_pattern = re.compile(r'^\s*((?:\d+\.)+)\s+(.+)$')
        lines = raw_text.splitlines()
        transformed = []
        index = 0

        while index < len(lines):
            match = line_pattern.match(lines[index])
            if not match:
                transformed.append(lines[index])
                index += 1
                continue

            block = []
            has_nested_marker = False
            while index < len(lines):
                line_match = line_pattern.match(lines[index])
                if not line_match:
                    break
                marker = line_match.group(1)
                content = line_match.group(2)
                has_nested_marker = has_nested_marker or marker.rstrip('.').count('.') >= 1
                block.append((marker, content))
                index += 1

            if has_nested_marker:
                transformed.append(_store_outline_block(block))
            else:
                transformed.extend([f"{marker} {content}" for marker, content in block])

        return '\n'.join(transformed)

    def _replace_custom_block_markers(raw_text):
        lines = raw_text.splitlines()
        transformed = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith('== '):
                transformed.append(_store_block('h2', stripped[3:]))
                continue
            if stripped.startswith('-- '):
                transformed.append(_store_block('h2', stripped[3:]))
                continue
            if stripped.startswith('---- '):
                transformed.append(_store_block('h4', stripped[5:]))
                continue
            if stripped.startswith('------ '):
                transformed.append(_store_block('h6', stripped[7:]))
                continue
            if stripped in {'---', '***'}:
                transformed.append(_store_block('hr'))
                continue
            transformed.append(line)
        return '\n'.join(transformed)

    def _protect_leading_multi_digit_ordinals(raw_text):
        # Markdown treats "16. yuzyil" as an ordered list and renders it as "1.".
        # Keep two-or-more digit sentence starts as prose while preserving 1./2. lists.
        return re.sub(r'(?m)^(\s*)(\d{2,4})\.(?=\s+\S)', r'\1\2\\.', raw_text)

    def _replace_display(match):
        raw = match.group(0)
        return _store_math_block(raw)

    def _replace_inline(match):
        raw = match.group(0)
        return _store_math_block(raw)

    text_with_placeholders = re.sub(
        DIAGRAM_MARKER_PATTERN,
        _store_diagram,
        text_with_placeholders,
        flags=re.MULTILINE,
    )
    text_with_placeholders = display_math_re.sub(_replace_display, text_with_placeholders)
    text_with_placeholders = inline_math_re.sub(_replace_inline, text_with_placeholders)
    if r'\#' in text_with_placeholders:
        text_with_placeholders = transform_markdown_prose(
            text_with_placeholders,
            lambda part: re.sub(r'\\#[0-9]+', _store_escaped_entry, part),
        )
    # Protect plain-text hashtags before markdown so `#etiket` line starts
    # are not interpreted as markdown headings.
    text_with_placeholders = HASHTAG_PATTERN.sub(_store_hashtag, text_with_placeholders)
    text_with_placeholders = re.sub(r'(^|(?:\r?\n))(\u2003{1,})(?=\S)', _store_indent, text_with_placeholders)
    text_with_placeholders = _replace_custom_block_markers(text_with_placeholders)
    text_with_placeholders = _replace_numbered_outline_blocks(text_with_placeholders)
    text_with_placeholders = _protect_leading_multi_digit_ordinals(text_with_placeholders)
    # Preserve user-authored extra blank lines beyond the normal paragraph break.
    text_with_placeholders = re.sub(r'(?:\r?\n){3,}', _store_spacer, text_with_placeholders)

    # Apply markdown
    markdown_result = original_markdownify(text_with_placeholders, arg)

    # Add target="_blank" to all external links (not hashtag links)
    # This makes all markdown links open in new tab
    markdown_result = re.sub(
        r'<a\s+href="([^"]+)"',
        r'<a href="\1" target="_blank" rel="noopener noreferrer"',
        markdown_result
    )

    # Convert hashtags only on text nodes so we never touch href/src attribute
    # fragments such as https://example.com/page#section.
    skip_tags = {'a', 'code', 'pre', 'script', 'style'}
    open_tag_counts = {tag: 0 for tag in skip_tags}

    def replace_hashtag(match):
        prefix = match.group(1)
        hashtag_name = match.group(2)
        return f'{prefix}{_build_hashtag_link(hashtag_name)}'

    def update_tag_state(tag_html):
        tag_match = re.match(r'<\s*(/)?\s*([A-Za-z0-9]+)', tag_html)
        if not tag_match:
            return
        is_closing = bool(tag_match.group(1))
        tag_name = tag_match.group(2).lower()
        if tag_name not in open_tag_counts:
            return
        if is_closing:
            open_tag_counts[tag_name] = max(0, open_tag_counts[tag_name] - 1)
        elif not tag_html.rstrip().endswith('/>'):
            open_tag_counts[tag_name] += 1

    if '#' in markdown_result:
        processed_parts = []
        for part in re.split(r'(<[^>]+>)', markdown_result):
            if not part:
                continue
            if part.startswith('<') and part.endswith('>'):
                update_tag_state(part)
                processed_parts.append(part)
                continue
            if any(open_tag_counts.values()):
                processed_parts.append(part)
                continue
            processed_parts.append(HASHTAG_PATTERN.sub(replace_hashtag, part))

        markdown_result = ''.join(processed_parts)

    for placeholder, spacer_html in spacer_map.items():
        markdown_result = markdown_result.replace(f'<p>{placeholder}</p>', spacer_html)
        markdown_result = markdown_result.replace(placeholder, spacer_html)

    for placeholder, block_html in block_map.items():
        markdown_result = markdown_result.replace(f'<p>{placeholder}</p>', block_html)
        markdown_result = markdown_result.replace(placeholder, block_html)

    for placeholder, outline_html in outline_map.items():
        markdown_result = markdown_result.replace(f'<p>{placeholder}</p>', outline_html)
        markdown_result = markdown_result.replace(placeholder, outline_html)

    for placeholder, diagram_html in diagram_map.items():
        markdown_result = markdown_result.replace(f'<p>{placeholder}</p>', diagram_html)
        markdown_result = markdown_result.replace(placeholder, diagram_html)

    for placeholder, indent_html in indent_map.items():
        markdown_result = markdown_result.replace(placeholder, indent_html)

    # Restore pre-protected hashtags after markdown rendering.
    for placeholder, hashtag_html in hashtag_map.items():
        markdown_result = markdown_result.replace(placeholder, hashtag_html)

    return markdown_result, escaped_entry_map, math_map


def _finish_markdown(markdown_result, escaped_entry_map, math_map):
    from core.entry_references import link_entry_references

    # Resolve references against the current request, then restore literal text.

    if '#' in markdown_result:
        markdown_result = link_entry_references(markdown_result)
    for placeholder, literal in escaped_entry_map.items():
        markdown_result = markdown_result.replace(placeholder, literal)
    for placeholder, math_html in math_map.items():
        markdown_result = markdown_result.replace(placeholder, math_html)

    return mark_safe(markdown_result)


def _is_escaped_markup(text, index):
    backslash_count = 0
    index -= 1
    while index >= 0 and text[index] == '\\':
        backslash_count += 1
        index -= 1
    return backslash_count % 2 == 1


def _is_markdown_punctuation(character):
    if not character:
        return False
    return unicodedata.category(character)[0] in {'P', 'S'}


def _delimiter_flanking(text, start, end, marker):
    previous_character = text[start - 1] if start > 0 else '\n'
    next_character = text[end] if end < len(text) else '\n'
    previous_is_whitespace = previous_character.isspace()
    next_is_whitespace = next_character.isspace()
    previous_is_punctuation = _is_markdown_punctuation(previous_character)
    next_is_punctuation = _is_markdown_punctuation(next_character)

    left_flanking = (
        not next_is_whitespace
        and (
            not next_is_punctuation
            or previous_is_whitespace
            or previous_is_punctuation
        )
    )
    right_flanking = (
        not previous_is_whitespace
        and (
            not previous_is_punctuation
            or next_is_whitespace
            or next_is_punctuation
        )
    )

    if marker == '*':
        return left_flanking, right_flanking

    can_open = left_flanking and (not right_flanking or previous_is_punctuation)
    can_close = right_flanking and (not left_flanking or next_is_punctuation)
    return can_open, can_close


def _has_closing_delimiter(text, start, marker, *, code=False):
    marker_character = marker[0]
    position = text.find(marker, start)

    while position >= 0:
        end = position + len(marker)
        is_exact_run = (
            (position == 0 or text[position - 1] != marker_character)
            and (end >= len(text) or text[end] != marker_character)
        )
        if is_exact_run and not _is_escaped_markup(text, position):
            if code:
                return True
            _, can_close = _delimiter_flanking(
                text,
                position,
                end,
                marker_character,
            )
            if can_close:
                return True

        position = text.find(marker, position + 1)

    return False


def _crossing_markdown_closers(text, cut_at):
    """Return closing delimiters needed for markup spanning the preview cut."""
    emphasis_stack = []
    active_code = None
    index = 0

    while index < cut_at:
        character = text[index]

        if character == '`' and not _is_escaped_markup(text, index):
            end = index + 1
            while end < len(text) and text[end] == '`':
                end += 1
            marker = text[index:end]

            if active_code and active_code[0] == marker:
                active_code = None
            elif active_code is None:
                active_code = (marker, index)

            index = end
            continue

        if active_code is not None:
            index += 1
            continue

        if character not in {'*', '_'} or _is_escaped_markup(text, index):
            index += 1
            continue

        end = index + 1
        while end < len(text) and text[end] == character:
            end += 1
        marker = text[index:end]

        # The editor emits one, two, or three-character emphasis delimiters.
        if len(marker) <= 3:
            can_open, can_close = _delimiter_flanking(
                text,
                index,
                end,
                character,
            )
            matched_closer = False
            if (
                can_close
                and emphasis_stack
                and emphasis_stack[-1][0] == marker
            ):
                emphasis_stack.pop()
                matched_closer = True

            if can_open and not matched_closer:
                emphasis_stack.append((marker, index))

        index = end

    closers = []
    if (
        active_code
        and _has_closing_delimiter(
            text,
            cut_at,
            active_code[0],
            code=True,
        )
    ):
        marker = active_code[0]
        closers.append(('\n' if len(marker) >= 3 else '') + marker)

    for marker, _ in reversed(emphasis_stack):
        if _has_closing_delimiter(text, cut_at, marker):
            closers.append(marker)

    return ''.join(closers)


def _avoid_partial_markup_token(text, cut_at):
    for pattern in MARKDOWN_INLINE_TOKEN_PATTERNS:
        for match in pattern.finditer(text):
            if match.start() < cut_at < match.end():
                return match.start()
            if match.start() >= cut_at:
                break
    return cut_at


@register.filter
def truncate_math_safe(text, length=1000):
    """
    Build a renderable preview without cutting TeX or inline Markdown markup.

    TeX blocks are excluded when the limit falls inside one. Markdown emphasis
    and code delimiters that close after the limit are closed temporarily in
    the preview, while the stored answer remains unchanged.
    """
    if not text:
        return ""

    try:
        max_len = int(length)
    except (TypeError, ValueError):
        return text

    if max_len <= 0 or len(text) <= max_len:
        return text

    in_display = False
    in_inline = False
    last_safe = 0
    i = 0

    limit = min(max_len, len(text))
    while i < limit:
        ch = text[i]

        # Skip escaped characters (e.g. \$)
        if ch == '\\':
            i += 2
            continue

        if ch == '$':
            # Toggle display math with $$
            if i + 1 < len(text) and text[i + 1] == '$':
                in_display = not in_display
                i += 2
                continue

            # Toggle inline math with $
            in_inline = not in_inline
            i += 1
            continue

        if not in_display and not in_inline:
            last_safe = i + 1

        i += 1

    cut_at = last_safe if last_safe > 0 else max_len

    # Prefer a nearby word boundary so the preview never ends mid-word.
    boundary_start = max(0, cut_at - 120)
    word_boundary = max(
        text.rfind(' ', boundary_start, cut_at),
        text.rfind('\n', boundary_start, cut_at),
        text.rfind('\t', boundary_start, cut_at),
    )
    if word_boundary > boundary_start:
        cut_at = word_boundary

    cut_at = _avoid_partial_markup_token(text, cut_at)
    preview = text[:cut_at].rstrip()
    return preview + _crossing_markdown_closers(text, cut_at)


@register.filter
def extract_bibliography(text):
    """
    Extract unique references from text and return them as a list of dicts.
    Each dict contains {'number': int, 'reference': Reference, 'pages': list}.
    This maintains the same numbering order as reference_link filter.
    Returns a list suitable for rendering the bibliography section.
    """
    if not text:
        return []

    reference_map = {}
    reference_pages = {}  # Store page numbers for each reference
    current_index = 1

    pattern = REFERENCE_LINK_PATTERN
    matches = pattern.finditer(text)

    for match in matches:
        ref_id_str = match.group(1)
        sayfa = match.group(2) or match.group(3)  # Optional: None or string (12-14, 123a etc.)
        ref_id = int(ref_id_str)
        if ref_id > MAX_CONTENT_ID:
            continue

        if ref_id not in reference_map:
            reference_map[ref_id] = current_index
            reference_pages[ref_id] = []
            current_index += 1

        # Collect page numbers if they exist
        if sayfa:
            page_str = sayfa.strip()
            if page_str not in reference_pages[ref_id]:
                reference_pages[ref_id].append(page_str)

    references = _references_for_ids(reference_map)

    # Build the bibliography list
    bibliography = []
    for ref_id, ref_num in sorted(reference_map.items(), key=lambda x: x[1]):
        ref_obj = references.get(ref_id)
        if ref_obj is not None:
            pages = reference_pages.get(ref_id, [])

            # Çoklu yazarları düzgün formatla
            surnames = [s.strip() for s in ref_obj.author_surname.split(';') if s.strip()]
            names = [n.strip() for n in ref_obj.author_name.split(';') if n.strip()]

            authors = []
            for i in range(max(len(surnames), len(names))):
                surname = surnames[i] if i < len(surnames) else ''
                name = names[i] if i < len(names) else ''
                if surname or name:
                    authors.append(f"{surname}, {name}".strip(', '))

            formatted_authors = '; '.join(authors)

            bibliography.append({
                'number': ref_num,
                'reference': ref_obj,
                'formatted_authors': formatted_authors,
                'pages': pages
            })
        else:
            bibliography.append({
                'number': ref_num,
                'reference': None,
                'ref_id': ref_id,
                'pages': []
            })

    return bibliography

@register.filter
def spoiler_link(text):
    """
    -g- text -g- veya --gizli--text--gizli-- formatını * işaretine çevirir, hover'da içeriği gösterir
    """
    def replace(match):
        hidden_text = match.group(1).strip()
        # HTML encode to prevent XSS
        from html import escape
        escaped_text = escape(hidden_text)
        # reference_link runs after this filter. Keep citations in their original
        # position so its numbering remains aligned with the raw bibliography.
        reference_markers = ''.join(
            (
                '<span class="spoiler-reference-index" '
                'hidden aria-hidden="true">'
                f'{escape(reference.group(0))}'
                '</span>'
            )
            for reference in REFERENCE_LINK_PATTERN.finditer(hidden_text)
        )

        # Bu filter'dan sonra bkz/reference/mention filtreleri çalıştığı için,
        # tooltip içeriğindeki özel işaretleri entity'e çevirip ikinci parse'ı engelliyoruz.
        escaped_text = (
            escaped_text
            .replace('(', '&#40;')
            .replace(')', '&#41;')
            .replace('@', '&#64;')
        )

        return (
            '<span class="spoiler-text" data-bs-toggle="tooltip" '
            f'data-bs-html="false" title="{escaped_text}">*</span>'
            f'{reference_markers}'
        )

    # Yeni kısa format: -g- text -g-
    pattern_new = r'-g-\s+(.*?)\s+-g-'
    text = re.sub(pattern_new, replace, text, flags=re.DOTALL)

    # Eski format için backward compatibility: --gizli--text--gizli--
    pattern_old = r'--gizli--(.*?)--gizli--'
    text = re.sub(pattern_old, replace, text, flags=re.DOTALL)

    return mark_safe(text)
