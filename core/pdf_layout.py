"""Bound layout work for very long paragraphs without losing inline markup."""

from copy import deepcopy
from lxml import etree, html

MAX_PARAGRAPH_CHARACTERS = 4000


def split_inline_html(content, limit=MAX_PARAGRAPH_CHARACTERS):
    """Split inline HTML at word boundaries; footnotes and images stay atomic."""
    if len(content) <= limit:
        return [content]
    source = html.fragment_fromstring(content, create_parent='div')
    if sum(len(text) for text in source.itertext()) <= limit:
        return [content]
    root = etree.Element('div')
    stack = [root]
    ancestors = []
    chunks = []
    length = 0

    def flush():
        nonlocal root, stack, length
        if not length:
            return
        serialized = etree.tostring(root, encoding='unicode', method='html')
        chunks.append(serialized[5:-6])
        root = etree.Element('div')
        stack = [root]
        for tag, attrs in ancestors:
            stack.append(etree.SubElement(stack[-1], tag, attrs))
        length = 0

    def add_text(text):
        nonlocal length
        start = 0
        while start < len(text):
            remaining = limit - length
            if remaining <= 0:
                flush()
                remaining = limit
            end = min(len(text), start + remaining)
            if end < len(text):
                # Extend to the next whitespace rather than breaking a word.
                boundary_limit = min(len(text), end + 256)
                while end < boundary_limit and not text[end - 1].isspace():
                    end += 1
            part = text[start:end]
            parent = stack[-1]
            if len(parent):
                parent[-1].tail = (parent[-1].tail or '') + part
            else:
                parent.text = (parent.text or '') + part
            length += len(part)
            start = end
            if length >= limit:
                flush()

    def visit(node):
        nonlocal length
        atomic = (node.tag in {'br', 'img'} or
                  node.get('id', '').startswith('note-call-') or
                  'footnote' in node.get('class', '').split())
        if atomic:
            copied = deepcopy(node)
            copied.tail = None
            stack[-1].append(copied)
            length += max(1, sum(len(text) for text in node.itertext()))
        else:
            ancestors.append((node.tag, dict(node.attrib)))
            stack.append(etree.SubElement(stack[-1], node.tag, dict(node.attrib)))
            add_text(node.text or '')
            for child in node:
                visit(child)
            stack.pop()
            ancestors.pop()
        add_text(node.tail or '')

    add_text(source.text or '')
    for child in source:
        visit(child)
    flush()
    return chunks
