"""English term detection for mixed Catalan/English text.

This module provides:
- Dictionary loading from terms_en.txt
- Exact term lookup
- Fuzzy matching for misspelled English terms (edit distance 1)
- Normalization for plurals and common inflections
"""

from pathlib import Path
from rapidfuzz.distance import Levenshtein

# Module-level cache for the dictionary
_dictionary: set[str] | None = None

# Minimum word length for English detection (avoid short ambiguous words)
MIN_WORD_LENGTH = 4


def load_dictionary(path: str | Path | None = None) -> set[str]:
    """Load English terms dictionary, cached at module level.

    Args:
        path: Path to the dictionary file. If None, uses terms_en.txt
              in the same directory as this module.

    Returns:
        Set of lowercase English terms.
    """
    global _dictionary

    if _dictionary is not None:
        return _dictionary

    if path is None:
        path = Path(__file__).parent.parent.parent / "data" / "terms_en.txt"
    else:
        path = Path(path)

    terms = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                # Skip empty lines and comments
                if line and not line.startswith("#"):
                    terms.add(line.lower())

    _dictionary = terms
    return _dictionary


def clear_dictionary_cache() -> None:
    """Clear the cached dictionary. Useful for testing."""
    global _dictionary
    _dictionary = None


def normalize_for_lookup(word: str) -> list[str]:
    """Generate lookup variants for a word.

    Handles common English inflections:
    - Plurals: -s, -es, -ies
    - Gerunds: -ing
    - Past tense: -ed

    Args:
        word: The word to normalize

    Returns:
        List of potential base forms to look up
    """
    w = word.lower()
    variants = [w]

    # Plurals
    if w.endswith("ies") and len(w) > 4:
        variants.append(w[:-3] + "y")  # dependencies -> dependency
    if w.endswith("es") and len(w) > 3:
        variants.append(w[:-2])  # promises -> promis (needs fuzzy)
        variants.append(w[:-1])  # caches -> cache (via -es rule)
    if w.endswith("s") and len(w) > 2:
        variants.append(w[:-1])  # callbacks -> callback

    # Gerunds
    if w.endswith("ing") and len(w) > 5:
        base = w[:-3]
        variants.append(base)  # running -> runn
        variants.append(base + "e")  # caching -> cache
        # Handle doubled consonant: debugging -> debug (remove doubled last char)
        if len(base) >= 2 and base[-1] == base[-2]:
            variants.append(base[:-1])  # debugging -> debug

    # Past tense
    if w.endswith("ed") and len(w) > 4:
        variants.append(w[:-2])  # deployed -> deploy
        variants.append(w[:-1])  # configured -> configur (needs fuzzy)
        if w.endswith("ied"):
            variants.append(w[:-3] + "y")  # modified -> modify

    return variants


def is_english_term(word: str, dictionary: set[str] | None = None) -> bool:
    """Check if a word is a known English technical term.

    Uses exact matching against the dictionary with normalization
    for common inflections.

    Args:
        word: The word to check
        dictionary: Optional dictionary to use. If None, loads default.

    Returns:
        True if the word (or a normalized form) is in the dictionary.
    """
    if dictionary is None:
        dictionary = load_dictionary()

    # Skip short words
    if len(word) < MIN_WORD_LENGTH:
        return False

    # Try all normalized variants
    for variant in normalize_for_lookup(word):
        if variant in dictionary:
            return True

    return False


def find_closest_english_term(
    word: str,
    dictionary: set[str] | None = None,
    max_distance: int = 1,
) -> str | None:
    """Find the closest English term within edit distance.

    Used to detect likely misspelled English terms.

    Args:
        word: The word to check
        dictionary: Optional dictionary to use. If None, loads default.
        max_distance: Maximum Levenshtein distance (default 1)

    Returns:
        The closest dictionary term if within max_distance, else None.
    """
    if dictionary is None:
        dictionary = load_dictionary()

    word_lower = word.lower()

    # Skip short words (too many false positives)
    if len(word_lower) < 5:
        return None

    # First check exact match with normalization
    for variant in normalize_for_lookup(word):
        if variant in dictionary:
            return variant

    # Fuzzy match - only check terms of similar length
    best_match = None
    best_distance = max_distance + 1

    for term in dictionary:
        # Quick length filter
        if abs(len(term) - len(word_lower)) > max_distance:
            continue

        distance = Levenshtein.distance(word_lower, term)
        if distance <= max_distance and distance < best_distance:
            best_distance = distance
            best_match = term

    return best_match


def is_likely_english_term(
    word: str,
    dictionary: set[str] | None = None,
    max_distance: int = 1,
) -> tuple[bool, str | None]:
    """Check if a word is likely an English term (exact or fuzzy match).

    Combines exact matching with fuzzy matching for misspellings.

    Args:
        word: The word to check
        dictionary: Optional dictionary to use. If None, loads default.
        max_distance: Maximum edit distance for fuzzy matching

    Returns:
        Tuple of (is_english, matched_term).
        - (True, term) if exact match found
        - (True, term) if fuzzy match found
        - (False, None) if no match
    """
    if dictionary is None:
        dictionary = load_dictionary()

    # Skip short words
    if len(word) < MIN_WORD_LENGTH:
        return (False, None)

    # Exact match with normalization
    for variant in normalize_for_lookup(word):
        if variant in dictionary:
            return (True, variant)

    # Fuzzy match (only for longer words)
    closest = find_closest_english_term(word, dictionary, max_distance)
    if closest:
        return (True, closest)

    return (False, None)
