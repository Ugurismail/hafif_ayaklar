"""Shared token normalization for Turkish word statistics and their filters."""

import json
import re
import unicodedata
import zlib
from collections import Counter

from .models import Answer, Question, SiteWordSnapshot


WORD_PATTERN = re.compile(r'\b\w+\b', re.UNICODE)


def normalize_word(text):
    return unicodedata.normalize('NFC', text or '').replace('I', 'ı').replace('İ', 'i').lower().strip()


def word_tokens(text):
    return WORD_PATTERN.findall(normalize_word(text))


def excluded_word_set(text):
    return {normalize_word(word) for word in (text or '').split(',') if word.strip()}


def _unpack(row):
    return [Counter(data) for data in json.loads(zlib.decompress(row.vocabulary))]


def _combined_counts(parts):
    # Counter breaks ties by first occurrence. Even a newly added title is
    # read before all answers in the original full scan.
    questions, answers = parts
    counts = questions.copy()
    counts.update(answers)
    return counts


def rebuild_word_snapshot(row, *, append=False):
    """New rows can extend an existing dictionary. Edits/deletes require a fresh count."""
    totals = row.summary.copy() if append else {}
    parts = _unpack(row) if append else [Counter(), Counter()]
    total_words = totals.get('total_words', 0)
    total_characters = totals.get('total_characters', 0)
    cursors = {}
    sources = ((Question, 'question_text', 'total_questions'),
               (Answer, 'answer_text', 'total_answers'))
    for counts, (model, field, key) in zip(parts, sources):
        cursor = model._meta.model_name + '_cursor'
        cursors[cursor] = getattr(row, cursor) if append else 0
        items = model.objects.order_by('pk')
        if append:
            items = items.filter(pk__gt=cursors[cursor])
        total = totals.get(key, 0)
        for pk, text in items.values_list('pk', field).iterator(chunk_size=500):
            cursors[cursor] = pk
            total += 1
            if text:
                total_characters += len(text)
                words = word_tokens(text)
                total_words += len(words)
                counts.update(words)
        totals[key] = total

    entries = totals['total_questions'] + totals['total_answers']
    totals.update(
        total_words=total_words,
        total_characters=total_characters,
        avg_words_per_entry=round(total_words / entries, 2) if entries else 0,
        avg_chars_per_entry=round(total_characters / entries, 2) if entries else 0,
        top_words=_combined_counts(parts).most_common(10),
        generation=row.generation.hex,
    )
    vocabulary = zlib.compress(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode(), 1)
    # A concurrent edit wins. Do not keep a snapshot built across two generations.
    saved = SiteWordSnapshot.objects.filter(pk=row.pk, generation=row.generation).update(
        summary=totals, vocabulary=vocabulary, **cursors,
    )
    row.question_cursor = cursors['question_cursor']
    row.answer_cursor = cursors['answer_cursor']
    row.summary = totals
    row.vocabulary = vocabulary
    return bool(saved)


def site_text_statistics(params, *, frequencies):
    query = normalize_word(params.get('search_word', '')) if frequencies else ''
    raw = params.get('exclude_words', '') if frequencies else ''
    excluded = excluded_word_set(raw)
    rows = SiteWordSnapshot.objects.all()
    if not query and not excluded:
        rows = rows.defer('vocabulary')
    # A writer may invalidate an aggregate mid-scan. Retry once with the new
    # generation, without holding a lock during the scan or blocking writers.
    for _ in range(2):
        row, _ = rows.get_or_create(pk=1)
        if row.summary and row.summary['generation'] == row.generation.hex:
            break
        if row.summary and 'vocabulary' in row.get_deferred_fields():
            row.refresh_from_db(fields=['generation', 'summary', 'vocabulary', 'question_cursor', 'answer_cursor'])
            if row.summary and row.summary['generation'] == row.generation.hex:
                break
        if rebuild_word_snapshot(row, append=bool(row.summary)):
            break
    totals = row.summary.copy()
    totals.pop('generation')
    top = totals.pop('top_words')
    if frequencies:
        if query or excluded:
            counts = _combined_counts(_unpack(row))
            search_count = counts[query] if query else None
            for word in excluded:
                counts.pop(word, None)
            top = counts.most_common(10)
        else:
            search_count = None
        totals.update(
            top_words=[tuple(item) for item in top],
            search_word=query, search_word_count=search_count,
            exclude_words=', '.join(sorted(excluded)), exclude_words_input=raw,
        )
    return totals
