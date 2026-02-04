"""Span operations for text preprocessing.

This module provides utilities for working with text spans:
- Span dataclass to represent regions of text
- Merging overlapping/adjacent spans
- Blanking spans with same-length whitespace
- Checking if a position overlaps with any span
"""

from dataclasses import dataclass


@dataclass
class Span:
    """Represents a region of text with start/end positions.

    Attributes:
        start: Starting character index (inclusive)
        end: Ending character index (exclusive)
        source: Label for what pattern generated this span (for debugging)
    """
    start: int
    end: int
    source: str

    def __repr__(self) -> str:
        return f"Span({self.start}, {self.end}, '{self.source}')"


def merge_spans(spans: list[Span]) -> list[Span]:
    """Merge overlapping or adjacent spans.

    Takes a list of potentially overlapping spans and returns a list
    of non-overlapping spans. Adjacent spans (end == start) are also merged.

    Args:
        spans: List of Span objects to merge

    Returns:
        List of merged, non-overlapping Span objects sorted by start position
    """
    if not spans:
        return []

    sorted_spans = sorted(spans, key=lambda s: s.start)
    merged = [Span(sorted_spans[0].start, sorted_spans[0].end, sorted_spans[0].source)]

    for span in sorted_spans[1:]:
        if span.start <= merged[-1].end:
            # Overlapping or adjacent - extend the current merged span
            merged[-1] = Span(
                merged[-1].start,
                max(merged[-1].end, span.end),
                merged[-1].source  # keep first source label
            )
        else:
            merged.append(span)

    return merged


def blank_spans(text: str, spans: list[Span]) -> str:
    """Replace span regions with whitespace of the same length.

    This preserves all character offsets - the returned string has
    exactly the same length as the input.

    Args:
        text: Original text
        spans: List of Span objects indicating regions to blank

    Returns:
        Text with span regions replaced by spaces
    """
    if not spans:
        return text

    chars = list(text)
    for span in spans:
        for i in range(span.start, min(span.end, len(chars))):
            chars[i] = ' '

    return ''.join(chars)


def overlaps_any_span(
    offset: int,
    length: int,
    spans: list[Span],
    margin: int = 0
) -> bool:
    """Check if a position range overlaps with any span.

    Used for post-filtering LanguageTool matches that fall inside
    blanked regions.

    Args:
        offset: Start position of the range to check
        length: Length of the range to check
        spans: List of Span objects to check against
        margin: Optional margin to expand spans for adjacency tolerance

    Returns:
        True if the range overlaps with any span (including margin)
    """
    match_start = offset
    match_end = offset + length

    for span in spans:
        span_start = span.start - margin
        span_end = span.end + margin

        # Check for any overlap
        if match_start < span_end and match_end > span_start:
            return True

    return False


def filter_matches_in_spans(
    matches: list[dict],
    blanked_spans: list[Span],
    margin: int = 0
) -> list[dict]:
    """Remove LanguageTool matches that overlap with blanked spans.

    Args:
        matches: List of LT match dictionaries with 'offset' and 'length' keys
        blanked_spans: List of Span objects representing blanked regions
        margin: Optional margin to expand spans for adjacency tolerance

    Returns:
        Filtered list of matches that don't overlap with any blanked span
    """
    filtered = []
    for match in matches:
        match_offset = match["offset"]
        match_length = match["length"]

        if not overlaps_any_span(match_offset, match_length, blanked_spans, margin):
            filtered.append(match)

    return filtered
