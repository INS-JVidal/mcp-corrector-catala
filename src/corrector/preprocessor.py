"""Preprocessor for mixed Catalan/English text with code.

This module handles Phase 1 of the correction pipeline:
- Detect code blocks (fenced and HTML)
- Detect inline code patterns (backticks, functions, camelCase, etc.)
- Blank detected regions to prevent false positives from LanguageTool
- Extract comments from code blocks for Phase 3 checking
"""

import re
from dataclasses import dataclass, field
from corrector.text_spans import Span, merge_spans, blank_spans
from corrector.comment_extractor import (
    CommentSegment,
    detect_code_language,
    extract_comments_from_code,
)


@dataclass
class PreprocessResult:
    """Result of preprocessing text for code detection.

    Attributes:
        cleaned_text: Text with code regions blanked (same length as original)
        original_text: The original unmodified text
        blanked_spans: List of merged spans that were blanked
        comment_segments: Comments extracted from code blocks (Phase 3)
    """
    cleaned_text: str
    original_text: str
    blanked_spans: list[Span]
    comment_segments: list[CommentSegment] = field(default_factory=list)


# Fenced code block pattern: ```lang\n...\n```
# Captures the entire block including fences
FENCED_CODE_BLOCK = re.compile(
    r'```[^\n]*\n.*?```',
    re.DOTALL
)

# Unclosed fence: ``` at start of line with no closing fence
# Match until double newline or end of text, max ~200 lines worth
UNCLOSED_FENCE = re.compile(
    r'```[^\n]*\n(?:(?!```)[^\n]*\n){0,200}',
    re.MULTILINE
)

# HTML code blocks: <pre>...</pre> and <code>...</code>
HTML_PRE_BLOCK = re.compile(r'<pre[^>]*>.*?</pre>', re.DOTALL | re.IGNORECASE)
HTML_CODE_BLOCK = re.compile(r'<code[^>]*>.*?</code>', re.DOTALL | re.IGNORECASE)


# Inline code patterns - each returns (pattern, source_label)
INLINE_CODE_PATTERNS = [
    # 1. Backtick spans (highest confidence - explicit markup)
    (re.compile(r'`[^`\n]+`'), "backtick"),

    # 2. Dot notation: obj.method or obj.prop (strong code signal)
    (re.compile(r'\b[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+'), "dot_notation"),

    # 3. Function calls: word( immediately after, NO space before (
    #    Content inside parens limited to 80 chars, no nested parens
    #    The identifier must start with lowercase ASCII
    (re.compile(r'\b[a-z_][\w.]*\([^()\n]{0,80}\)'), "function_call"),

    # 4. camelCase identifiers: myVariable, forEach, getElementById
    #    Must have at least one lowercase-to-uppercase transition
    (re.compile(r'\b[a-z]+[A-Z][a-zA-Z]*\b'), "camel_case"),

    # 5. SCREAMING_SNAKE_CASE: MAX_VALUE, HTTP_STATUS
    #    At least one underscore, all caps, minimum 4 chars total
    (re.compile(r'\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b'), "screaming_snake"),
]


def find_code_block_spans(text: str) -> list[Span]:
    """Find all code block spans in text.

    Detects:
    - Fenced code blocks: ```...```
    - Unclosed fences (with safeguard to not eat entire document)
    - HTML blocks: <pre>...</pre>, <code>...</code>

    Args:
        text: The original text to scan

    Returns:
        List of Span objects for all code blocks found
    """
    spans = []

    # Find properly closed fenced blocks first
    for match in FENCED_CODE_BLOCK.finditer(text):
        spans.append(Span(match.start(), match.end(), "code_block"))

    # Find unclosed fences (that weren't already matched)
    # Only add if not overlapping with existing spans
    for match in UNCLOSED_FENCE.finditer(text):
        start, end = match.start(), match.end()
        # Check if this overlaps with an already-found closed fence
        overlaps = any(
            s.start <= start < s.end or s.start < end <= s.end
            for s in spans
        )
        if not overlaps:
            spans.append(Span(start, end, "unclosed_fence"))

    # HTML code blocks
    for match in HTML_PRE_BLOCK.finditer(text):
        spans.append(Span(match.start(), match.end(), "html_pre"))

    for match in HTML_CODE_BLOCK.finditer(text):
        spans.append(Span(match.start(), match.end(), "html_code"))

    return spans


def extract_and_blank_code_blocks(
    text: str,
) -> tuple[list[Span], list[CommentSegment]]:
    """Find code blocks and extract comments from them.

    For each fenced code block:
    1. Detect the code language from the fence line
    2. Extract comments using string-aware parser
    3. Record the block span for blanking

    Args:
        text: The original text to scan

    Returns:
        Tuple of (spans for blanking, extracted comment segments)
    """
    spans = []
    comments = []

    # Pattern to capture fence line and content separately
    fence_pattern = re.compile(
        r'(```[^\n]*)\n(.*?)```',
        re.DOTALL
    )

    # Process fenced code blocks
    for match in fence_pattern.finditer(text):
        block_start = match.start()
        block_end = match.end()
        fence_line = match.group(1)
        code_content = match.group(2)

        # Record span for blanking
        spans.append(Span(block_start, block_end, "code_block"))

        # Detect language and extract comments
        code_lang = detect_code_language(fence_line)

        # Calculate offset where code content starts
        # (after fence line and newline)
        content_offset = block_start + len(fence_line) + 1

        block_comments = extract_comments_from_code(
            code_content,
            code_lang,
            content_offset,
        )
        comments.extend(block_comments)

    # Find unclosed fences (that weren't already matched)
    for match in UNCLOSED_FENCE.finditer(text):
        start, end = match.start(), match.end()
        overlaps = any(
            s.start <= start < s.end or s.start < end <= s.end
            for s in spans
        )
        if not overlaps:
            spans.append(Span(start, end, "unclosed_fence"))
            # Extract comments from unclosed fence too
            fence_match = re.match(r'(```[^\n]*)\n', match.group())
            if fence_match:
                fence_line = fence_match.group(1)
                code_content = match.group()[len(fence_match.group()):]
                code_lang = detect_code_language(fence_line)
                content_offset = start + len(fence_match.group())
                block_comments = extract_comments_from_code(
                    code_content, code_lang, content_offset
                )
                comments.extend(block_comments)

    # HTML code blocks (no comment extraction - HTML comments handled differently)
    for match in HTML_PRE_BLOCK.finditer(text):
        spans.append(Span(match.start(), match.end(), "html_pre"))

    for match in HTML_CODE_BLOCK.finditer(text):
        spans.append(Span(match.start(), match.end(), "html_code"))

    return spans, comments


def find_inline_code_spans(text: str, code_block_spans: list[Span]) -> list[Span]:
    """Find inline code patterns in text.

    Runs all inline code patterns on the original text.
    Skips any match that falls inside an already-identified code block span.

    Args:
        text: The original text to scan
        code_block_spans: Already-identified code block spans to avoid

    Returns:
        List of Span objects for all inline code found
    """
    spans = []

    for pattern, source in INLINE_CODE_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.start(), match.end()

            # Skip if this match falls inside a code block
            inside_block = any(
                block.start <= start and end <= block.end
                for block in code_block_spans
            )

            if not inside_block:
                spans.append(Span(start, end, source))

    return spans


def preprocess(text: str, debug: bool = False) -> PreprocessResult:
    """Preprocess text by blanking code regions and extracting comments.

    Orchestrates the full preprocessing pipeline:
    1. Find code block spans and extract comments (Phase 1a + Phase 3 prep)
    2. Find inline code spans (excluding code blocks) (Phase 1b)
    3. Merge all spans
    4. Blank the merged spans

    The cleaned text has exactly the same length as the original,
    with code regions replaced by spaces.

    Args:
        text: The original text to preprocess
        debug: If True, includes extra debugging info (future use)

    Returns:
        PreprocessResult with cleaned text, original text, blanked spans,
        and extracted comment segments
    """
    # Step 1a: Find code blocks and extract comments
    code_block_spans, comment_segments = extract_and_blank_code_blocks(text)

    # Step 1b: Find inline code (avoiding code blocks)
    inline_spans = find_inline_code_spans(text, code_block_spans)

    # Step 2: Merge all spans
    all_spans = merge_spans(code_block_spans + inline_spans)

    # Step 3: Blank the spans
    cleaned = blank_spans(text, all_spans)

    # Verify offset preservation
    assert len(cleaned) == len(text), "Blanking changed text length!"

    return PreprocessResult(
        cleaned_text=cleaned,
        original_text=text,
        blanked_spans=all_spans,
        comment_segments=comment_segments,
    )
