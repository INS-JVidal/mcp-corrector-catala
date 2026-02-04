"""Preprocessor for mixed Catalan/English text with code.

This module handles Phase 1 of the correction pipeline:
- Detect code blocks (fenced and HTML)
- Detect inline code patterns (backticks, functions, camelCase, etc.)
- Blank detected regions to prevent false positives from LanguageTool
"""

import re
from dataclasses import dataclass
from text_spans import Span, merge_spans, blank_spans


@dataclass
class PreprocessResult:
    """Result of preprocessing text for code detection.

    Attributes:
        cleaned_text: Text with code regions blanked (same length as original)
        original_text: The original unmodified text
        blanked_spans: List of merged spans that were blanked
    """
    cleaned_text: str
    original_text: str
    blanked_spans: list[Span]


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
    """Preprocess text by blanking code regions.

    Orchestrates the full preprocessing pipeline:
    1. Find code block spans
    2. Find inline code spans (excluding code blocks)
    3. Merge all spans
    4. Blank the merged spans

    The cleaned text has exactly the same length as the original,
    with code regions replaced by spaces.

    Args:
        text: The original text to preprocess
        debug: If True, includes extra debugging info (future use)

    Returns:
        PreprocessResult with cleaned text, original text, and blanked spans
    """
    # Step 1: Find code blocks
    code_block_spans = find_code_block_spans(text)

    # Step 2: Find inline code (avoiding code blocks)
    inline_spans = find_inline_code_spans(text, code_block_spans)

    # Step 3: Merge all spans
    all_spans = merge_spans(code_block_spans + inline_spans)

    # Step 4: Blank the spans
    cleaned = blank_spans(text, all_spans)

    # Verify offset preservation
    assert len(cleaned) == len(text), "Blanking changed text length!"

    return PreprocessResult(
        cleaned_text=cleaned,
        original_text=text,
        blanked_spans=all_spans,
    )
