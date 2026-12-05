"""Manual PDF conversion scale check: python tests/benchmark_large_pdf.py --words 500000."""
import argparse
from collections import Counter
from io import BytesIO
import os
from pathlib import Path
import random
import resource
import sys
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'hafifayaklar.settings')
import django
django.setup()
from docx import Document
from docx.shared import Cm
from PIL import Image
from pypdf import PdfReader
from core.paper_export import _configure_document, _patch_footnotes
from core.paper_pdf import paper_docx_to_pdf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--words', type=int, default=300000)
    parser.add_argument('--notes', type=int, default=0)
    parser.add_argument('--images', type=int, default=0,
                        help='Add distinct lossless 600x250 images (about 450 KB each)')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    words = ['Türkçe', 'düşünce', 'özgürlük', 'ışık', 'metin', 'deneme.']
    text = ' '.join(words[i % len(words)] for i in range(args.words))
    document = Document()
    _configure_document(document)
    notes = []
    if args.notes:
        # Put notes throughout the document, not all on one page.
        pieces = text.split(' ')
        step = max(1, len(pieces) // args.notes)
        for index in range(0, len(pieces), step):
            paragraph = document.add_paragraph(' '.join(pieces[index:index + step]), style='Paper Body')
            if len(notes) < args.notes:
                note_id = len(notes) + 1
                marker = f'[[PAPER_FOOTNOTE_{note_id}]]'
                paragraph.add_run(' ' + marker)
                notes.append({'id': note_id, 'marker': marker, 'text': f'Dipnot açıklaması {note_id}.'})
    else:
        document.add_paragraph(text, style='Paper Body')
    random_pixels = random.Random(42)
    for _ in range(args.images):
        image = Image.frombytes('RGB', (600, 250), random_pixels.randbytes(600 * 250 * 3))
        image_bytes = BytesIO()
        image.save(image_bytes, format='PNG')
        document.add_picture(BytesIO(image_bytes.getvalue()), width=Cm(14))
    source = BytesIO()
    document.save(source)
    started = time.perf_counter()
    source_bytes = _patch_footnotes(source.getvalue(), notes)
    patch_seconds = time.perf_counter() - started
    started = time.perf_counter()
    pdf = paper_docx_to_pdf(source_bytes)
    seconds = time.perf_counter() - started
    print(f'words={args.words}, notes={len(notes)}, images={args.images}, docx_bytes={len(source_bytes)}, note_patch={patch_seconds:.2f}s, PDF={seconds:.2f}s, bytes={len(pdf)}', flush=True)
    reader = PdfReader(BytesIO(pdf))
    tokens = []
    for page in reader.pages:
        tokens.extend(unicodedata.normalize('NFKC', page.extract_text()).split())
    # Count each source word, excluding page numbers and distinct note text.
    counts = Counter(tokens)
    expected = Counter(text.split())
    for word, count in expected.items():
        assert counts[word] == count, (word, counts[word], count)
    if args.output:
        args.output.write_bytes(pdf)
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    mib = rss / (1024 ** 2 if sys.platform == 'darwin' else 1024)
    print(f'pages={len(reader.pages)}, worker_peak_rss={mib:.0f} MiB, all source words verified', flush=True)


if __name__ == '__main__':
    main()
