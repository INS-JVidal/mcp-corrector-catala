"""Comment extraction from code blocks using string-aware parsing.

This module handles Phase 3 comment extraction:
- String-aware state machine to avoid false extraction from URLs, paths, etc.
- Supports multiple comment styles: //, #, /* */, <!-- -->, docstrings
- Language detection using Catalan-char shortcut, lingua-py, or default
"""

import re
from dataclasses import dataclass, field
from enum import Enum, auto

# Language families for comment syntax
JS_FAMILY = {
    "javascript", "typescript", "java", "c", "cpp", "csharp", "cs",
    "rust", "go", "swift", "kotlin", "scala", "php", "dart", "groovy",
}
HASH_FAMILY = {
    "python", "ruby", "bash", "shell", "sh", "zsh", "yaml", "yml",
    "r", "perl", "powershell", "ps1", "toml", "dockerfile", "makefile",
    "coffeescript", "elixir", "crystal",
}
SQL_FAMILY = {"sql", "plsql", "tsql", "mysql", "postgresql", "sqlite"}
HTML_FAMILY = {"html", "xml", "svg", "vue", "svelte"}

# Language aliases for normalization
LANG_ALIASES = {
    "js": "javascript",
    "ts": "typescript",
    "py": "python",
    "rb": "ruby",
    "sh": "bash",
    "zsh": "bash",
    "cs": "csharp",
    "c++": "cpp",
    "yml": "yaml",
    "ps1": "powershell",
}

# Annotation patterns to strip for language detection
ANNOTATION_PATTERN = re.compile(
    r"^(TODO|FIXME|NOTE|HACK|XXX|CHANGED|BUG|OPTIMIZE|WARNING|REVIEW)\s*:?\s*",
    re.IGNORECASE,
)

# Catalan-specific characters for quick language detection
# Include all accented vowels used in Catalan: à, è, é, í, ï, ò, ó, ú, ü
# Plus ç (cedilla) and their uppercase variants
CATALAN_CHARS = set("çàèéíïòóúüÇÀÈÉÍÏÒÓÚÜ")
CATALAN_DIGRAPH = "l·l"


class ParseState(Enum):
    """State machine states for comment extraction."""
    NORMAL = auto()
    IN_STRING = auto()
    IN_COMMENT = auto()
    IN_BLOCK_COMMENT = auto()
    IN_TEMPLATE_LITERAL = auto()


@dataclass
class CommentSegment:
    """A comment extracted from code.

    Attributes:
        text: Comment text WITHOUT the marker (e.g., "// ")
        original_offset: Position in the ORIGINAL document
        length: Character length of the text
        marker: The comment marker used ("//", "#", "/*", "<!--", "'''", etc.)
        lang: Language code after detection ("ca-ES" or "en-US")
        detection_method: How language was detected
    """
    text: str
    original_offset: int
    length: int
    marker: str
    lang: str | None = None
    detection_method: str | None = None


def detect_code_language(fence_line: str) -> str | None:
    """Extract and normalize language identifier from fence line.

    Args:
        fence_line: The opening fence line, e.g., "```python" or "```js"

    Returns:
        Normalized language name, or None if not specified
    """
    # Strip the backticks and any whitespace
    match = re.match(r"```\s*(\w+)?", fence_line)
    if not match or not match.group(1):
        return None

    lang = match.group(1).lower()
    return LANG_ALIASES.get(lang, lang)


def _supports_line_comment(lang: str | None, marker: str) -> bool:
    """Check if a language supports a specific line comment marker."""
    if lang is None:
        # Unknown language: support both // and #
        return marker in ("//", "#")

    if marker == "//":
        return lang in JS_FAMILY or lang in SQL_FAMILY
    if marker == "#":
        return lang in HASH_FAMILY
    if marker == "--":
        return lang in SQL_FAMILY

    return False


def extract_comments_from_code(
    code: str,
    code_lang: str | None,
    block_offset: int,
) -> list[CommentSegment]:
    """Extract comments using string-aware state machine.

    This parser correctly handles:
    - Strings with // or # inside (e.g., URLs, file paths)
    - Escaped characters in strings
    - Multiple comment styles based on language
    - Block comments and docstrings

    Args:
        code: The code block content (without fence markers)
        code_lang: Detected language (e.g., "python", "javascript")
        block_offset: Position where this code block starts in the original document

    Returns:
        List of CommentSegment objects
    """
    comments = []
    i = 0
    state = ParseState.NORMAL
    string_char = None
    comment_start = 0
    comment_marker = ""
    block_end_marker = ""

    # Track position for offset calculation
    # block_offset points to start of code content (after opening fence)

    while i < len(code):
        char = code[i]
        next_char = code[i + 1] if i + 1 < len(code) else ""
        two_chars = code[i:i + 2]
        three_chars = code[i:i + 3]
        four_chars = code[i:i + 4]

        if state == ParseState.NORMAL:
            # Check for string start
            if char in ('"', "'"):
                # Check for triple-quoted strings (Python docstrings)
                if three_chars in ('"""', "'''"):
                    # Check if this is a docstring (not an assignment)
                    # Look back for '=' to detect assignment
                    lookback = code[max(0, i - 20):i].strip()
                    if lookback.endswith("="):
                        # This is an assignment, treat as string
                        state = ParseState.IN_STRING
                        string_char = three_chars
                        i += 3
                        continue
                    else:
                        # Treat as block comment (docstring)
                        state = ParseState.IN_BLOCK_COMMENT
                        comment_marker = three_chars
                        block_end_marker = three_chars
                        comment_start = i + 3
                        i += 3
                        continue
                else:
                    state = ParseState.IN_STRING
                    string_char = char

            # Template literals (JavaScript)
            elif char == "`" and code_lang in ("javascript", "typescript"):
                state = ParseState.IN_TEMPLATE_LITERAL
                string_char = "`"

            # Line comments
            elif two_chars == "//" and _supports_line_comment(code_lang, "//"):
                state = ParseState.IN_COMMENT
                comment_marker = "//"
                comment_start = i + 2

            elif char == "#" and _supports_line_comment(code_lang, "#"):
                # Skip shebangs
                if i == 0 and next_char == "!":
                    # Skip to end of line
                    while i < len(code) and code[i] != "\n":
                        i += 1
                    i += 1
                    continue
                state = ParseState.IN_COMMENT
                comment_marker = "#"
                comment_start = i + 1

            elif two_chars == "--" and code_lang in SQL_FAMILY:
                state = ParseState.IN_COMMENT
                comment_marker = "--"
                comment_start = i + 2

            # Block comments
            elif two_chars == "/*":
                state = ParseState.IN_BLOCK_COMMENT
                comment_marker = "/*"
                block_end_marker = "*/"
                comment_start = i + 2
                i += 2
                continue

            elif four_chars == "<!--" and (code_lang in HTML_FAMILY or code_lang is None):
                state = ParseState.IN_BLOCK_COMMENT
                comment_marker = "<!--"
                block_end_marker = "-->"
                comment_start = i + 4
                i += 4
                continue

        elif state == ParseState.IN_STRING:
            if char == "\\" and string_char not in ('"""', "'''"):
                # Skip escaped character
                i += 2
                continue
            elif string_char in ('"""', "'''"):
                # Triple-quoted string: look for closing
                if three_chars == string_char:
                    state = ParseState.NORMAL
                    i += 3
                    continue
            elif char == string_char:
                state = ParseState.NORMAL

        elif state == ParseState.IN_TEMPLATE_LITERAL:
            if char == "\\":
                i += 2
                continue
            elif two_chars == "${":
                # Skip template expression - find matching }
                depth = 1
                i += 2
                while i < len(code) and depth > 0:
                    if code[i] == "{":
                        depth += 1
                    elif code[i] == "}":
                        depth -= 1
                    elif code[i] == "\\":
                        i += 1
                    i += 1
                continue
            elif char == "`":
                state = ParseState.NORMAL

        elif state == ParseState.IN_COMMENT:
            if char == "\n":
                raw_comment = code[comment_start:i]
                comment_text = raw_comment.strip()
                if comment_text:
                    # Calculate leading whitespace removed by strip()
                    leading_stripped = len(raw_comment) - len(raw_comment.lstrip())
                    comments.append(CommentSegment(
                        text=comment_text,
                        original_offset=block_offset + comment_start + leading_stripped,
                        length=len(comment_text),
                        marker=comment_marker,
                    ))
                state = ParseState.NORMAL

        elif state == ParseState.IN_BLOCK_COMMENT:
            end_len = len(block_end_marker)
            if code[i:i + end_len] == block_end_marker:
                comment_text = code[comment_start:i]
                # Split multi-line comments into separate segments
                lines = comment_text.split("\n")
                line_offset = comment_start
                for line in lines:
                    # Strip common block comment prefixes
                    stripped = line.strip()
                    if stripped.startswith("*"):
                        stripped = stripped[1:].strip()
                    if stripped:
                        comments.append(CommentSegment(
                            text=stripped,
                            original_offset=block_offset + line_offset + (len(line) - len(line.lstrip())),
                            length=len(stripped),
                            marker=comment_marker,
                        ))
                    line_offset += len(line) + 1  # +1 for newline

                state = ParseState.NORMAL
                i += end_len
                continue

        i += 1

    # Handle comment at end of file (no trailing newline)
    if state == ParseState.IN_COMMENT:
        raw_comment = code[comment_start:]
        comment_text = raw_comment.strip()
        if comment_text:
            leading_stripped = len(raw_comment) - len(raw_comment.lstrip())
            comments.append(CommentSegment(
                text=comment_text,
                original_offset=block_offset + comment_start + leading_stripped,
                length=len(comment_text),
                marker=comment_marker,
            ))

    return comments


def has_catalan_chars(text: str) -> bool:
    """Check if text contains Catalan-specific characters."""
    if CATALAN_DIGRAPH in text.lower():
        return True
    return bool(CATALAN_CHARS & set(text))


def strip_annotation(text: str) -> str:
    """Strip TODO/FIXME/etc. annotations from comment text."""
    return ANNOTATION_PATTERN.sub("", text)


def count_words(text: str) -> int:
    """Count words in text."""
    return len(text.split())


def classify_comment_language(
    segment: CommentSegment,
    lingua_detector=None,
) -> CommentSegment:
    """Classify the language of a comment segment.

    Detection layers:
    1. Catalan-specific chars -> ca-ES (shortcut)
    2. Very short text (< 3 words) -> default ca-ES
    3. lingua-py detection (confidence >= 0.25)
    4. Below threshold -> default ca-ES

    Args:
        segment: The comment segment to classify
        lingua_detector: Optional lingua LanguageDetector instance

    Returns:
        The segment with lang and detection_method populated
    """
    text = segment.text
    text_for_detection = strip_annotation(text)

    # Layer 1: Catalan-specific characters
    if has_catalan_chars(text_for_detection):
        segment.lang = "ca-ES"
        segment.detection_method = "catalan_chars"
        return segment

    # Layer 2: Very short text
    if count_words(text_for_detection) < 3:
        segment.lang = "ca-ES"
        segment.detection_method = "default_short"
        return segment

    # Layer 3: lingua-py detection
    if lingua_detector is not None:
        try:
            from lingua import Language

            confidence_values = lingua_detector.compute_language_confidence_values(
                text_for_detection
            )
            # Find the highest confidence
            best_lang = None
            best_conf = 0.0
            for cv in confidence_values:
                if cv.value > best_conf:
                    best_conf = cv.value
                    best_lang = cv.language

            if best_conf >= 0.25 and best_lang is not None:
                if best_lang == Language.CATALAN:
                    segment.lang = "ca-ES"
                elif best_lang == Language.ENGLISH:
                    segment.lang = "en-US"
                else:
                    # Other language detected, default to Catalan
                    segment.lang = "ca-ES"
                segment.detection_method = f"lingua_{best_conf:.2f}"
                return segment
        except Exception:
            pass

    # Layer 4: Default to Catalan
    segment.lang = "ca-ES"
    segment.detection_method = "default_low_confidence"
    return segment


def classify_all_comments(
    segments: list[CommentSegment],
    lingua_detector=None,
) -> list[CommentSegment]:
    """Classify language for all comment segments.

    Args:
        segments: List of comment segments to classify
        lingua_detector: Optional lingua LanguageDetector instance

    Returns:
        List of segments with language classification
    """
    return [classify_comment_language(seg, lingua_detector) for seg in segments]


# Lingua detector singleton
_lingua_detector = None


def get_lingua_detector():
    """Get or create the lingua language detector (cached)."""
    global _lingua_detector
    if _lingua_detector is None:
        try:
            from lingua import Language, LanguageDetectorBuilder

            _lingua_detector = (
                LanguageDetectorBuilder
                .from_languages(Language.CATALAN, Language.ENGLISH, Language.SPANISH)
                .with_minimum_relative_distance(0.1)
                .build()
            )
        except ImportError:
            # lingua not installed, return None
            pass
    return _lingua_detector


def clear_lingua_detector():
    """Clear the cached lingua detector. Useful for testing."""
    global _lingua_detector
    _lingua_detector = None
