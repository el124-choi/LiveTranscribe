"""Local lightweight semantic analysis for LiveTranscribe.

Classifies individual words into one of three semantic categories:

    * negative  -> red   (errors, problems, urgencies, apologies)
    * neutral   -> grey  (fillers, hesitations, uncertainty)
    * positive  -> green (confirmations, agreements, positives)

A real sentence-transformers model (all-MiniLM-L6-v2) is used when available so
that semantically related words are coloured correctly even if they are not in
the keyword lists. If the model cannot be loaded (offline / not installed), a
fast keyword-based fallback is used so the app keeps working.
"""

from __future__ import annotations

import html as html_module
import logging
import re
from typing import Iterable

logger = logging.getLogger(__name__)

# Display colour for each semantic category.
CATEGORY_COLORS = {
    "negative": "red",
    "neutral": "grey",
    "positive": "green",
}

# CSS class name for each category (used by the UI).
CATEGORY_CLASSES = {
    "negative": "semantic-negative",
    "neutral": "semantic-neutral",
    "positive": "semantic-positive",
}

# Seed words per category. These are used for exact keyword matching and as
# semantic prototypes when the embedding model is loaded.
PROTOTYPES = {
    "negative": [
        "error", "mistake", "fail", "failure", "wrong", "incorrect", "stop", "halt",
        "danger", "warning", "alert", "problem", "issue", "broken", "fault",
        "sorry", "apologise", "apologize", "unfortunately", "bad", "terrible",
        "awful", "cannot", "can't", "unable", "impossible", "no", "never",
    ],
    "neutral": [
        "um", "uh", "er", "like", "you know", "kind of", "sort of", "i think",
        "i guess", "maybe", "perhaps", "possibly", "well", "actually", "basically",
        "literally", "right", "okay", "ok", "so", "then", "just", "quite",
    ],
    "positive": [
        "yes", "yeah", "correct", "right", "good", "great", "excellent", "perfect",
        "confirm", "confirmed", "approved", "agree", "agreed", "thanks", "thank you",
        "awesome", "fantastic", "done", "finished", "success", "sure", "absolutely",
    ],
}

# Cosine-similarity threshold for assigning a word to a semantic category via
# embeddings. Below this, the word stays neutral/grey.
SIMILARITY_THRESHOLD = 0.30

_model = None
_prototype_embeddings = None


def _load_model() -> None:
    """Load the sentence-transformers model if possible; otherwise stay offline."""
    global _model, _prototype_embeddings
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
        import numpy as np  # type: ignore

        _model = SentenceTransformer("all-MiniLM-L6-v2")
        _prototype_embeddings = {}
        for category, words in PROTOTYPES.items():
            _prototype_embeddings[category] = _model.encode(
                words, convert_to_numpy=True, normalize_embeddings=True
            )
        logger.info("Loaded semantic model: sentence-transformers all-MiniLM-L6-v2")
    except Exception as exc:  # pragma: no cover - depends on environment
        _model = None
        _prototype_embeddings = None
        logger.warning(
            "Sentence-transformers unavailable (%s); using keyword fallback.", exc
        )


def _ensure_model_loaded() -> None:
    if _model is None and _prototype_embeddings is None:
        _load_model()


def analyse_word(word: str) -> str:
    """Return the semantic category ('negative'/'neutral'/'positive') for a word."""
    _ensure_model_loaded()
    clean = re.sub(r"[^a-z0-9]", "", word.lower())
    if not clean:
        return "neutral"

    # Fast offline path: exact keyword match.
    for category, words in PROTOTYPES.items():
        if clean in words:
            return category

    # Semantic path: compare the word embedding against category prototypes.
    if _model is not None:
        import numpy as np  # type: ignore

        emb = _model.encode([clean], convert_to_numpy=True, normalize_embeddings=True)[0]
        best_category, best_score = "neutral", SIMILARITY_THRESHOLD
        for category, protos in _prototype_embeddings.items():
            sims = protos @ emb  # both already normalised -> cosine similarity
            top_score = float(np.max(sims)) if sims.size else 0.0
            if top_score > best_score:
                best_score = top_score
                best_category = category
        return best_category

    return "neutral"


def analyse_text(text: str) -> list[tuple[str, str]]:
    """Return [(word, category), ...] for every whitespace-separated token."""
    return [(tok, analyse_word(tok)) for tok in re.findall(r"\S+", text)]


def highlight_html(text: str) -> str:
    """Wrap every word in a span coloured by its semantic category.

    Whitespace is preserved so the highlighted output reconstructs the original
    text when rendered.
    """
    tokens = re.findall(r"\S+|\s+", text)
    parts: list[str] = []
    for tok in tokens:
        if re.fullmatch(r"\s+", tok):
            parts.append(tok)
            continue
        category = analyse_word(tok)
        css_class = CATEGORY_CLASSES[category]
        color = CATEGORY_COLORS[category]
        escaped = html_module.escape(tok)
        parts.append(
            f'<span class="semantic {css_class}" style="color:{color}" '
            f'title="{category}">{escaped}</span>'
        )
    return "".join(parts)


def iter_categories(tokens: Iterable[str]) -> list[str]:
    """Return the category for each token (helper for debugging/tests)."""
    return [analyse_word(tok) for tok in tokens]


# The model is loaded lazily on first use via _ensure_model_loaded(), so
# importing this module never blocks Flask startup or requires network access.
