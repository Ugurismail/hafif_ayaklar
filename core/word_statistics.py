"""Shared token normalization for Turkish word statistics and their filters."""

import re
import unicodedata


WORD_PATTERN = re.compile(r'\b\w+\b', re.UNICODE)


def normalize_word(text):
    return unicodedata.normalize('NFC', text or '').replace('I', 'ı').replace('İ', 'i').lower().strip()


def word_tokens(text):
    return WORD_PATTERN.findall(normalize_word(text))


def excluded_word_set(text):
    return {normalize_word(word) for word in (text or '').split(',') if word.strip()}
