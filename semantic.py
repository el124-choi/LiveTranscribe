"""Phrase-aware local semantic highlighting for LiveTranscribe.

The classifier deliberately works with short word spans instead of embedding
each word in isolation.  That makes ambiguous terms such as ``right`` depend
on their neighbours: ``right now`` can be urgent while ``that's right`` is a
confirmation.  It still returns a category for each displayed token so the UI
can preserve its existing word-level highlighting.
"""

from __future__ import annotations

import html as html_module
import logging
import re
from typing import Iterable

logger = logging.getLogger(__name__)

CATEGORY_COLORS = {"negative": "red", "neutral": "grey", "positive": "green"}
CATEGORY_CLASSES = {
    "negative": "semantic-negative",
    "neutral": "semantic-neutral",
    "positive": "semantic-positive",
}

# Single terms are only a lightweight fallback.  Contextual phrase matching is
# used first, so ambiguous terms are not forced into a category on their own.
WORD_PROTOTYPES = {
    "negative": {
        "error", "mistake", "fail", "failure", "wrong", "incorrect", "stop",
        "halt", "danger", "warning", "alert", "problem", "issue", "broken",
        "fault", "sorry", "apologise", "apologize", "unfortunately", "bad",
        "terrible", "awful", "unable", "impossible", "never",
    },
    "neutral": {
        "um", "uh", "er", "like", "maybe", "perhaps", "possibly", "well",
        "actually", "basically", "literally", "okay", "ok", "so", "then",
        "just", "quite",
    },
    "positive": {
        "yes", "yeah", "correct", "good", "great", "excellent", "perfect",
        "confirm", "confirmed", "approved", "agree", "agreed", "thanks",
        "awesome", "fantastic", "done", "finished", "success", "sure",
        "absolutely",
    },
}

# These are both exact offline rules and semantic prototypes for the local
# embedding model.  Keep them phrase-like: embedding models convey more useful
# meaning for a compact utterance than for a bare word.
PHRASE_PROTOTYPES = {
    "negative": [
        "there is a problem", "this is not working", "something went wrong",
        "we need to stop", "this is an urgent issue", "I am sorry about that",
        "I cannot do that", "that failed to work", "this is a serious error",
        "we have a warning", "right now is urgent",
    ],
    "neutral": [
        "I think that", "I am not sure", "you know what I mean",
        "it might be", "perhaps we could", "kind of like that",
        "let us see", "I guess so", "as far as I know",
    ],
    "positive": [
        "that sounds good", "that is correct", "this is working well",
        "we are all set", "thank you very much", "I agree with that",
        "that is exactly right", "we can confirm this", "no problem at all",
        "this has been approved", "we are finished now",
    ],
}

EXACT_PHRASES = {
    "negative": {
        "not working", "does not work", "doesn't work", "cannot do", "can't do",
        "went wrong", "an error", "a problem", "right now", "please stop",
    },
    "neutral": {
        "i think", "i guess", "you know", "kind of", "sort of", "not sure",
        "let us", "let's see", "maybe we", "perhaps we",
    },
    "positive": {
        "thank you", "sounds good", "all good", "no problem", "that works",
        "we are good", "all set", "that is right", "that's right", "good to go",
    },
}

PHRASE_LENGTHS = (4, 3, 2)
PHRASE_SIMILARITY_THRESHOLD = 0.42
PHRASE_MARGIN = 0.04

_model = None
_prototype_embeddings = None
_model_load_attempted = False


def _load_model() -> None:
    """Load the embedding model once, falling back to exact phrase rules."""
    global _model, _prototype_embeddings, _model_load_attempted
    if _model_load_attempted:
        return
    _model_load_attempted = True
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        _model = SentenceTransformer("all-MiniLM-L6-v2")
        _prototype_embeddings = {
            category: _model.encode(
                phrases, convert_to_numpy=True, normalize_embeddings=True
            )
            for category, phrases in PHRASE_PROTOTYPES.items()
        }
        logger.info("Loaded phrase semantic model: all-MiniLM-L6-v2")
    except Exception as exc:  # pragma: no cover - environment dependent
        _model = None
        _prototype_embeddings = None
        logger.warning("Semantic model unavailable (%s); using exact phrase rules.", exc)


def _normalise_token(token: str) -> str:
    """Return a comparison-friendly version of one displayed token."""
    return re.sub(r"[^a-z0-9']", "", token.lower()).strip("'")


def _word_positions(tokens: list[str]) -> list[tuple[int, str]]:
    return [(index, clean) for index, token in enumerate(tokens)
            if not token.isspace() and (clean := _normalise_token(token))]


def _exact_phrase_category(phrase: str) -> str | None:
    for category, phrases in EXACT_PHRASES.items():
        if phrase in phrases:
            return category
    return None


def _apply_category(
    categories: list[str], scores: list[float], token_indexes: list[int], category: str, score: float
) -> None:
    for index in token_indexes:
        if score > scores[index]:
            categories[index] = category
            scores[index] = score


def _classify_phrase_candidates(
    candidates: list[tuple[list[int], str]], categories: list[str], scores: list[float]
) -> None:
    """Classify candidates in a single embedding batch when a model is available."""
    _load_model()
    if _model is None or not candidates:
        return

    import numpy as np  # type: ignore

    embeddings = _model.encode(
        [phrase for _, phrase in candidates], convert_to_numpy=True, normalize_embeddings=True
    )
    for (indexes, _phrase), embedding in zip(candidates, embeddings):
        ranked = []
        for category, prototypes in _prototype_embeddings.items():
            ranked.append((float(np.max(prototypes @ embedding)), category))
        ranked.sort(reverse=True)
        best_score, category = ranked[0]
        runner_up = ranked[1][0]
        if best_score >= PHRASE_SIMILARITY_THRESHOLD and best_score - runner_up >= PHRASE_MARGIN:
            _apply_category(categories, scores, indexes, category, best_score)


def _analyse_token_categories(tokens: list[str]) -> list[str]:
    """Return a phrase-aware category for every display token, including spaces."""
    categories = ["neutral"] * len(tokens)
    scores = [0.0] * len(tokens)
    words = _word_positions(tokens)

    # Exact phrases have priority and work without a downloaded model.
    for length in PHRASE_LENGTHS:
        for start in range(len(words) - length + 1):
            span = words[start:start + length]
            phrase = " ".join(word for _, word in span)
            category = _exact_phrase_category(phrase)
            if category:
                _apply_category(categories, scores, [index for index, _ in span], category, 2.0 + length / 10)

    # Batch all meaningful short spans.  This avoids a model call for every
    # displayed word and lets the embeddings use surrounding language.
    candidates: list[tuple[list[int], str]] = []
    for length in PHRASE_LENGTHS:
        for start in range(len(words) - length + 1):
            span = words[start:start + length]
            candidates.append(([index for index, _ in span], " ".join(word for _, word in span)))
    _classify_phrase_candidates(candidates, categories, scores)

    # Finally colour clear standalone signals that were not part of a phrase.
    for index, word in words:
        if scores[index] != 0:
            continue
        for category, prototype_words in WORD_PROTOTYPES.items():
            if word in prototype_words:
                categories[index] = category
                break
    return categories


def analyse_word(word: str) -> str:
    """Classify one word; retained for callers using the previous public API."""
    return _analyse_token_categories([word])[0]


def analyse_text(text: str) -> list[tuple[str, str]]:
    """Return each non-whitespace token with its phrase-aware category."""
    tokens = re.findall(r"\S+|\s+", text)
    categories = _analyse_token_categories(tokens)
    return [(token, categories[index]) for index, token in enumerate(tokens) if not token.isspace()]


def highlight_html(text: str) -> str:
    """Render text with semantic spans, preserving the original whitespace."""
    tokens = re.findall(r"\S+|\s+", text)
    categories = _analyse_token_categories(tokens)
    parts: list[str] = []
    for index, token in enumerate(tokens):
        if token.isspace():
            parts.append(token)
            continue
        category = categories[index]
        parts.append(
            f'<span class="semantic {CATEGORY_CLASSES[category]}" '
            f'title="{category}">{html_module.escape(token)}</span>'
        )
    return "".join(parts)


def iter_categories(tokens: Iterable[str]) -> list[str]:
    """Return phrase-aware categories for a token sequence."""
    token_list = list(tokens)
    return _analyse_token_categories(token_list)
