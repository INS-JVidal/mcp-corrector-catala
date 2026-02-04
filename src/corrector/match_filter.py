"""Match filtering and partitioning for dual-language correction.

This module handles Phase 2 of the correction pipeline:
- Partition ca-ES matches into real Catalan errors vs English terms
- Build payload for en-US spell checking
- Remap en-US match offsets back to original text
"""

from dataclasses import dataclass
from corrector.english_detector import is_likely_english_term, load_dictionary

# LanguageTool rule IDs for spelling errors
CA_SPELLING_RULE = "MORFOLOGIK_RULE_CA_ES"
EN_SPELLING_RULE = "MORFOLOGIK_RULE_EN_US"


@dataclass
class EnglishWord:
    """An English word extracted from the text for en-US checking.

    Attributes:
        word: The word text
        offset: Position in the original text
        length: Length of the word
        matched_term: The dictionary term it matched (may differ for fuzzy)
    """
    word: str
    offset: int
    length: int
    matched_term: str | None = None


@dataclass
class FilterResult:
    """Result of partitioning ca-ES matches.

    Attributes:
        catalan_errors: Real Catalan errors to show to user
        english_words: Words to check in en-US
        removed_matches: Matches removed (English terms correctly spelled)
    """
    catalan_errors: list[dict]
    english_words: list[EnglishWord]
    removed_matches: list[dict]


def partition_matches(
    matches: list[dict],
    original_text: str,
    dictionary: set[str] | None = None,
) -> FilterResult:
    """Partition ca-ES matches into Catalan errors and English terms.

    For each match with MORFOLOGIK_RULE_CA_ES (spelling error):
    - If the flagged word is a known English term -> move to english_words
    - If not -> keep as Catalan error

    Grammar and style rules are always kept as Catalan errors.

    Args:
        matches: List of LT match dictionaries from ca-ES check
        original_text: The original text (for extracting flagged words)
        dictionary: Optional English dictionary. Loads default if None.

    Returns:
        FilterResult with partitioned matches
    """
    if dictionary is None:
        dictionary = load_dictionary()

    catalan_errors = []
    english_words = []
    removed_matches = []

    for match in matches:
        rule_id = match.get("rule", {}).get("id", "")
        offset = match["offset"]
        length = match["length"]

        # Extract the flagged word from original text
        flagged_word = original_text[offset:offset + length]

        # Only check spelling rules for English term detection
        if rule_id == CA_SPELLING_RULE:
            is_english, matched_term = is_likely_english_term(flagged_word, dictionary)

            if is_english:
                english_words.append(EnglishWord(
                    word=flagged_word,
                    offset=offset,
                    length=length,
                    matched_term=matched_term,
                ))
                removed_matches.append(match)
            else:
                catalan_errors.append(match)
        else:
            # Grammar/style rules - keep as Catalan error
            catalan_errors.append(match)

    return FilterResult(
        catalan_errors=catalan_errors,
        english_words=english_words,
        removed_matches=removed_matches,
    )


@dataclass
class EnglishCheckMapping:
    """Mapping entry for en-US offset remapping.

    Attributes:
        word: The English word
        joined_offset: Offset in the joined payload string
        original_offset: Offset in the original document
        length: Word length
    """
    word: str
    joined_offset: int
    original_offset: int
    length: int


def build_english_check_payload(
    english_words: list[EnglishWord],
) -> tuple[str, list[EnglishCheckMapping]]:
    """Build the payload string for en-US checking.

    Joins English words with newlines so LT treats each independently.

    Args:
        english_words: List of EnglishWord objects to check

    Returns:
        Tuple of (joined_text, mapping_list) for offset remapping
    """
    if not english_words:
        return ("", [])

    words = []
    mapping = []
    current_offset = 0

    for ew in english_words:
        words.append(ew.word)
        mapping.append(EnglishCheckMapping(
            word=ew.word,
            joined_offset=current_offset,
            original_offset=ew.offset,
            length=ew.length,
        ))
        # +1 for the newline separator
        current_offset += len(ew.word) + 1

    joined = "\n".join(words)
    return (joined, mapping)


def remap_english_matches(
    en_matches: list[dict],
    mapping: list[EnglishCheckMapping],
) -> list[dict]:
    """Remap en-US match offsets to original document positions.

    Args:
        en_matches: LT matches from en-US check (offsets relative to joined string)
        mapping: Mapping list from build_english_check_payload

    Returns:
        Matches with offsets corrected to original document positions
    """
    if not mapping:
        return []

    remapped = []

    for match in en_matches:
        match_offset = match["offset"]
        match_length = match["length"]

        # Find which word this match belongs to
        for entry in mapping:
            word_start = entry.joined_offset
            word_end = word_start + entry.length

            # Check if match falls within this word
            if word_start <= match_offset < word_end:
                # Calculate offset within the word
                offset_in_word = match_offset - word_start

                # Create remapped match
                remapped_match = match.copy()
                remapped_match["offset"] = entry.original_offset + offset_in_word

                # Add metadata about the source
                if "context" not in remapped_match:
                    remapped_match["context"] = {}
                remapped_match["_source"] = "en-US"
                remapped_match["_original_word"] = entry.word

                remapped.append(remapped_match)
                break

    return remapped


def merge_and_sort_matches(
    catalan_matches: list[dict],
    english_matches: list[dict],
) -> list[dict]:
    """Merge and sort matches from both languages by offset.

    Args:
        catalan_matches: Matches from ca-ES check
        english_matches: Matches from en-US check (already remapped)

    Returns:
        Combined list sorted by offset
    """
    all_matches = catalan_matches + english_matches
    return sorted(all_matches, key=lambda m: m["offset"])
