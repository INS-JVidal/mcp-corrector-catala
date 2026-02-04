"""Comment checking orchestration for Phase 3.

This module handles:
- Building batches of comments by language
- Remapping LT match offsets back to original document positions
- Integrating with Phase 2 English term handling for Catalan comments
"""

from dataclasses import dataclass
from corrector.comment_extractor import CommentSegment


@dataclass
class CommentBatchMapping:
    """Mapping for offset remapping from joined text to original.

    Attributes:
        segment: The original comment segment
        joined_offset: Start position in the joined batch string
        joined_length: Length in the joined batch (same as segment text length)
    """
    segment: CommentSegment
    joined_offset: int
    joined_length: int


def build_comment_batch(
    segments: list[CommentSegment],
    lang: str,
) -> tuple[str, list[CommentBatchMapping]] | None:
    """Build a batch of comments for a specific language.

    Joins comment texts with double newlines (prevents cross-sentence
    grammar rules from firing).

    Args:
        segments: All classified comment segments
        lang: Language to filter by ("ca-ES" or "en-US")

    Returns:
        Tuple of (joined_text, mappings) or None if no matching segments
    """
    filtered = [s for s in segments if s.lang == lang]
    if not filtered:
        return None

    mappings = []
    parts = []
    current_offset = 0

    for segment in filtered:
        mappings.append(CommentBatchMapping(
            segment=segment,
            joined_offset=current_offset,
            joined_length=len(segment.text),
        ))
        parts.append(segment.text)
        # +2 for the "\n\n" separator
        current_offset += len(segment.text) + 2

    joined = "\n\n".join(parts)
    return (joined, mappings)


def remap_comment_matches(
    matches: list[dict],
    mappings: list[CommentBatchMapping],
    joined_text: str,
) -> list[dict]:
    """Remap LT match offsets from joined text to original document positions.

    Args:
        matches: LT matches with offsets relative to joined text
        mappings: Mapping info from build_comment_batch
        joined_text: The joined text that was checked (for validation)

    Returns:
        Matches with offsets corrected to original document positions
    """
    if not mappings:
        return []

    remapped = []

    for match in matches:
        match_offset = match["offset"]
        match_length = match["length"]

        # Find which segment this match falls into
        for mapping in mappings:
            seg_start = mapping.joined_offset
            seg_end = seg_start + mapping.joined_length

            if seg_start <= match_offset < seg_end:
                # Calculate offset within the segment
                offset_in_segment = match_offset - seg_start

                # Create remapped match
                remapped_match = match.copy()
                remapped_match["offset"] = mapping.segment.original_offset + offset_in_segment

                # Clamp length to not exceed segment bounds
                max_length = mapping.joined_length - offset_in_segment
                if match_length > max_length:
                    remapped_match["length"] = max_length

                # Add metadata
                remapped_match["_source"] = "comment"
                remapped_match["_comment_lang"] = mapping.segment.lang
                remapped_match["_comment_marker"] = mapping.segment.marker

                remapped.append(remapped_match)
                break

    return remapped


def filter_comment_matches_in_segment_bounds(
    matches: list[dict],
    mappings: list[CommentBatchMapping],
) -> list[dict]:
    """Filter out matches that span across segment boundaries.

    When comments are joined with \\n\\n, LT might fire rules that
    span the gap. These are spurious and should be removed.

    Args:
        matches: LT matches from the joined text
        mappings: Mapping info from build_comment_batch

    Returns:
        Filtered matches that fall within single segments
    """
    filtered = []

    for match in matches:
        match_offset = match["offset"]
        match_end = match_offset + match["length"]

        # Check if match is fully contained in one segment
        for mapping in mappings:
            seg_start = mapping.joined_offset
            seg_end = seg_start + mapping.joined_length

            if seg_start <= match_offset and match_end <= seg_end:
                filtered.append(match)
                break

    return filtered


async def check_comments(
    segments: list[CommentSegment],
    english_dictionary: set[str],
    call_languagetool,
    partition_matches,
    build_english_check_payload,
    remap_english_matches,
    ca_variant: str = "ES",
) -> list[dict]:
    """Check all comments and return merged matches.

    Orchestrates:
    1. Building batches by language
    2. Calling LT for each batch
    3. Applying Phase 2 English term handling to Catalan comments
    4. Remapping all offsets

    Args:
        segments: Classified comment segments
        english_dictionary: English terms dictionary for Phase 2
        call_languagetool: Async function to call LT
        partition_matches: Phase 2 partition function
        build_english_check_payload: Phase 2 payload builder
        remap_english_matches: Phase 2 offset remapper
        ca_variant: Catalan variant code (ES, valencia, balear)

    Returns:
        List of all comment matches with correct offsets
    """
    import asyncio

    all_matches = []

    # Build batches
    ca_batch = build_comment_batch(segments, "ca-ES")
    en_batch = build_comment_batch(segments, "en-US")

    # Prepare tasks
    async def check_ca_comments():
        if not ca_batch:
            return []

        joined, mappings = ca_batch
        lang = f"ca-{ca_variant}" if ca_variant else "ca-ES"

        # Call LT
        raw_matches = await call_languagetool(joined, language=lang)

        # Filter matches that span segment boundaries
        bounded_matches = filter_comment_matches_in_segment_bounds(raw_matches, mappings)

        # Remap offsets
        remapped = remap_comment_matches(bounded_matches, mappings, joined)

        # Apply Phase 2: partition English terms
        # We need the original text for partition_matches, but we're working
        # with comment segments. Create a pseudo-text for lookup.
        # Actually, partition_matches extracts word from text using offset/length,
        # but our offsets are in original document space. We need to handle this.

        # For comment matches, the word is in the comment text itself.
        # We'll extract words from the segment text.
        ca_errors = []
        en_terms_to_check = []

        for match in remapped:
            # Find the segment this match belongs to
            for mapping in mappings:
                if (mapping.segment.original_offset <= match["offset"] <
                        mapping.segment.original_offset + mapping.segment.length):
                    # Extract word from segment text
                    offset_in_segment = match["offset"] - mapping.segment.original_offset
                    word = mapping.segment.text[offset_in_segment:offset_in_segment + match["length"]]

                    rule_id = match.get("rule", {}).get("id", "")
                    if rule_id == "MORFOLOGIK_RULE_CA_ES":
                        from english_detector import is_likely_english_term
                        is_english, matched_term = is_likely_english_term(word, english_dictionary)
                        if is_english:
                            from match_filter import EnglishWord
                            en_terms_to_check.append(EnglishWord(
                                word=word,
                                offset=match["offset"],
                                length=match["length"],
                                matched_term=matched_term,
                            ))
                        else:
                            ca_errors.append(match)
                    else:
                        ca_errors.append(match)
                    break
            else:
                # No segment found, keep as-is
                ca_errors.append(match)

        # Check English terms found in Catalan comments
        en_term_matches = []
        if en_terms_to_check:
            payload, mapping = build_english_check_payload(en_terms_to_check)
            en_raw = await call_languagetool(
                payload,
                language="en-US",
                enabled_rules="MORFOLOGIK_RULE_EN_US",
                enabled_only=True,
            )
            en_term_matches = remap_english_matches(en_raw, mapping)

        return ca_errors + en_term_matches

    async def check_en_comments():
        if not en_batch:
            return []

        joined, mappings = en_batch

        # Call LT with full grammar checking
        raw_matches = await call_languagetool(joined, language="en-US")

        # Filter and remap
        bounded_matches = filter_comment_matches_in_segment_bounds(raw_matches, mappings)
        return remap_comment_matches(bounded_matches, mappings, joined)

    # Execute in parallel
    ca_results, en_results = await asyncio.gather(
        check_ca_comments(),
        check_en_comments(),
    )

    all_matches = ca_results + en_results
    return all_matches
