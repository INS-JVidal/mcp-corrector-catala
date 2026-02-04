"""Phase 3 tests: Comment extraction and checking from code blocks.

These tests run against a LIVE LanguageTool Docker on port 8011.
Start it with: docker compose up -d

Test categories:
1. String-aware comment extraction (CRITICAL: avoid URLs, paths)
2. Language detection for comments
3. Comment batching and offset remapping
4. Integration with LanguageTool
5. Full pipeline with prose + code + comments
"""

import pytest
import httpx
import os
import json

# Set LT URL for tests before importing server modules
os.environ["LANGUAGETOOL_URL"] = "http://localhost:8011"

from corrector.comment_extractor import (
    extract_comments_from_code,
    detect_code_language,
    classify_comment_language,
    classify_all_comments,
    has_catalan_chars,
    strip_annotation,
    get_lingua_detector,
    clear_lingua_detector,
    CommentSegment,
)
from corrector.comment_checker import (
    build_comment_batch,
    remap_comment_matches,
    filter_comment_matches_in_segment_bounds,
)
from corrector.preprocessor import preprocess


# --- Test Configuration ---

LT_URL = "http://localhost:8011"


@pytest.fixture(scope="module")
def lt_available():
    """Check if LanguageTool is available."""
    try:
        response = httpx.get(f"{LT_URL}/v2/languages", timeout=5)
        return response.status_code == 200
    except Exception:
        return False


@pytest.fixture(scope="module")
def lingua_detector():
    """Get lingua detector for tests."""
    return get_lingua_detector()


def check_lt(
    text: str,
    language: str = "ca-ES",
    disabled_rules: str = "",
) -> list[dict]:
    """Synchronous helper to call LanguageTool for tests."""
    params = {"text": text, "language": language}
    if disabled_rules:
        params["disabledRules"] = disabled_rules

    response = httpx.post(f"{LT_URL}/v2/check", data=params, timeout=30)
    response.raise_for_status()
    return response.json().get("matches", [])


# =============================================================================
# SECTION 1: Code Language Detection
# =============================================================================

class TestCodeLanguageDetection:
    """Tests for detect_code_language function."""

    def test_python(self):
        assert detect_code_language("```python") == "python"

    def test_javascript(self):
        assert detect_code_language("```javascript") == "javascript"

    def test_js_alias(self):
        assert detect_code_language("```js") == "javascript"

    def test_typescript(self):
        assert detect_code_language("```ts") == "typescript"

    def test_bash(self):
        assert detect_code_language("```bash") == "bash"

    def test_sh_alias(self):
        assert detect_code_language("```sh") == "bash"

    def test_no_language(self):
        assert detect_code_language("```") is None

    def test_empty_fence(self):
        assert detect_code_language("```  ") is None

    def test_case_insensitive(self):
        # Language should be lowercased
        lang = detect_code_language("```Python")
        assert lang == "python"


# =============================================================================
# SECTION 2: String-Aware Comment Extraction (CRITICAL)
# =============================================================================

class TestStringAwareExtraction:
    """CRITICAL TESTS: Comments must NOT be extracted from inside strings."""

    def test_url_with_double_slash_not_extracted(self):
        """// inside URL string must NOT be extracted as comment."""
        code = 'const url = "https://example.com";'
        comments = extract_comments_from_code(code, "javascript", 0)
        # No comments should be extracted
        assert len(comments) == 0

    def test_url_with_comment_after(self):
        """Comment after URL string SHOULD be extracted."""
        code = 'const url = "https://example.com"; // la URL'
        comments = extract_comments_from_code(code, "javascript", 0)
        assert len(comments) == 1
        assert comments[0].text == "la URL"

    def test_hash_in_string_not_extracted(self):
        """# inside string must NOT be extracted as comment."""
        code = 'path = "/tmp/#backup"'
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 0

    def test_hash_comment_after_string(self):
        """Comment after string with # SHOULD be extracted."""
        code = 'path = "/tmp/#backup"  # el camí'
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 1
        assert comments[0].text == "el camí"

    def test_single_quoted_string_with_hash(self):
        """# inside single-quoted string must NOT be extracted."""
        code = "regex = '#[a-z]+'"
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 0

    def test_escaped_quote_in_string(self):
        """Escaped quotes should not end the string early."""
        code = r'msg = "Say \"hello\""; // comment'
        comments = extract_comments_from_code(code, "javascript", 0)
        assert len(comments) == 1
        assert comments[0].text == "comment"

    def test_template_literal_with_url(self):
        """URL inside template literal must NOT be extracted."""
        code = 'const url = `https://example.com/${id}`;'
        comments = extract_comments_from_code(code, "javascript", 0)
        assert len(comments) == 0

    def test_multiline_string_python(self):
        """Content inside triple-quoted string assignment NOT extracted."""
        code = 'desc = """This has // and # inside"""'
        comments = extract_comments_from_code(code, "python", 0)
        # This is an assignment, not a docstring
        assert len(comments) == 0


# =============================================================================
# SECTION 3: Basic Comment Extraction
# =============================================================================

class TestBasicCommentExtraction:
    """Tests for basic comment extraction."""

    def test_python_hash_comment(self):
        """Python # comment should be extracted."""
        code = "# This is a comment\nx = 1"
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 1
        assert comments[0].text == "This is a comment"
        assert comments[0].marker == "#"

    def test_javascript_line_comment(self):
        """JavaScript // comment should be extracted."""
        code = "// This is a comment\nlet x = 1;"
        comments = extract_comments_from_code(code, "javascript", 0)
        assert len(comments) == 1
        assert comments[0].text == "This is a comment"
        assert comments[0].marker == "//"

    def test_multiple_comments(self):
        """Multiple comments should all be extracted."""
        code = "# First\nx = 1\n# Second\ny = 2"
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 2
        assert comments[0].text == "First"
        assert comments[1].text == "Second"

    def test_inline_comment(self):
        """Inline comment at end of line should be extracted."""
        code = "x = 1  # inline"
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 1
        assert comments[0].text == "inline"

    def test_empty_comment_skipped(self):
        """Empty comments (just whitespace) should be skipped."""
        code = "#   \nx = 1"
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 0

    def test_shebang_skipped(self):
        """Shebang line should be skipped."""
        code = "#!/bin/bash\n# Script principal"
        comments = extract_comments_from_code(code, "bash", 0)
        assert len(comments) == 1
        assert comments[0].text == "Script principal"

    def test_block_comment_js(self):
        """JavaScript block comment should be extracted."""
        code = "/* This is\na block\ncomment */\ncode();"
        comments = extract_comments_from_code(code, "javascript", 0)
        # Should be split into lines
        assert len(comments) >= 1

    def test_html_comment(self):
        """HTML comment should be extracted."""
        code = "<!-- Capçalera principal -->\n<h1>Hola</h1>"
        comments = extract_comments_from_code(code, "html", 0)
        assert len(comments) == 1
        assert comments[0].text == "Capçalera principal"

    def test_docstring_extracted(self):
        """Python docstring should be extracted as comment."""
        code = 'def f():\n    """Retorna el valor."""\n    pass'
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) >= 1
        texts = [c.text for c in comments]
        assert any("Retorna" in t for t in texts)

    def test_unknown_language_both_styles(self):
        """Unknown language should support both // and # comments."""
        code = "// first\n# second"
        comments = extract_comments_from_code(code, None, 0)
        assert len(comments) == 2


# =============================================================================
# SECTION 4: Offset Calculation
# =============================================================================

class TestOffsetCalculation:
    """Tests for correct offset calculation."""

    def test_offset_with_block_offset(self):
        """Comment offset should include block_offset."""
        code = "# Comment"
        comments = extract_comments_from_code(code, "python", 100)
        assert comments[0].original_offset > 100

    def test_offset_after_code(self):
        """Comment on later line should have higher offset."""
        code = "x = 1\n# Comment"
        comments = extract_comments_from_code(code, "python", 0)
        # Offset should be after "x = 1\n"
        assert comments[0].original_offset >= 6


# =============================================================================
# SECTION 5: Catalan Character Detection
# =============================================================================

class TestCatalanCharDetection:
    """Tests for Catalan-specific character detection."""

    def test_catalan_cedilla(self):
        assert has_catalan_chars("funció") is True

    def test_catalan_grave_accent(self):
        assert has_catalan_chars("què") is True

    def test_catalan_acute_accent(self):
        assert has_catalan_chars("café") is True

    def test_catalan_diaeresis(self):
        assert has_catalan_chars("aigües") is True

    def test_catalan_ela_geminada(self):
        assert has_catalan_chars("col·lecció") is True

    def test_english_only(self):
        assert has_catalan_chars("function returns value") is False

    def test_mixed_text(self):
        assert has_catalan_chars("La funció callback") is True


# =============================================================================
# SECTION 6: Annotation Stripping
# =============================================================================

class TestAnnotationStripping:
    """Tests for TODO/FIXME/etc annotation stripping."""

    def test_strip_todo(self):
        assert strip_annotation("TODO: fix this") == "fix this"

    def test_strip_fixme(self):
        assert strip_annotation("FIXME: urgent") == "urgent"

    def test_strip_note(self):
        assert strip_annotation("NOTE: remember") == "remember"

    def test_strip_todo_no_colon(self):
        assert strip_annotation("TODO fix this") == "fix this"

    def test_no_annotation(self):
        assert strip_annotation("Regular comment") == "Regular comment"

    def test_case_insensitive(self):
        assert strip_annotation("todo: fix") == "fix"


# =============================================================================
# SECTION 7: Language Classification
# =============================================================================

class TestLanguageClassification:
    """Tests for comment language classification."""

    def test_catalan_chars_shortcut(self):
        """Catalan-specific chars should trigger ca-ES shortcut."""
        seg = CommentSegment("La funció calcula l'àrea", 0, 24, "#")
        result = classify_comment_language(seg, None)
        assert result.lang == "ca-ES"
        assert result.detection_method == "catalan_chars"

    def test_short_text_defaults_catalan(self):
        """Short text (< 3 words) should default to ca-ES."""
        seg = CommentSegment("valor", 0, 5, "#")
        result = classify_comment_language(seg, None)
        assert result.lang == "ca-ES"
        assert result.detection_method == "default_short"

    def test_english_detected(self, lingua_detector):
        """Clear English text should be detected as en-US."""
        if lingua_detector is None:
            pytest.skip("lingua not available")
        seg = CommentSegment("This function returns the calculated value", 0, 42, "//")
        result = classify_comment_language(seg, lingua_detector)
        assert result.lang == "en-US"
        assert "lingua" in result.detection_method

    def test_catalan_detected(self, lingua_detector):
        """Clear Catalan text should be detected as ca-ES."""
        if lingua_detector is None:
            pytest.skip("lingua not available")
        seg = CommentSegment("Aquesta funció calcula el valor total", 0, 36, "#")
        result = classify_comment_language(seg, lingua_detector)
        assert result.lang == "ca-ES"

    def test_classify_all_comments(self, lingua_detector):
        """classify_all_comments should process all segments."""
        segments = [
            CommentSegment("Recorrem l'array", 0, 16, "#"),
            CommentSegment("Returns the value", 20, 17, "//"),
        ]
        results = classify_all_comments(segments, lingua_detector)
        assert len(results) == 2
        # First should be Catalan (has Catalan chars)
        assert results[0].lang == "ca-ES"


# =============================================================================
# SECTION 8: Comment Batching
# =============================================================================

class TestCommentBatching:
    """Tests for comment batch building."""

    def test_empty_list(self):
        """Empty list should return None."""
        result = build_comment_batch([], "ca-ES")
        assert result is None

    def test_filter_by_language(self):
        """Should only include comments of specified language."""
        segments = [
            CommentSegment("Catalan comment", 0, 15, "#", lang="ca-ES"),
            CommentSegment("English comment", 20, 15, "//", lang="en-US"),
        ]
        ca_batch = build_comment_batch(segments, "ca-ES")
        en_batch = build_comment_batch(segments, "en-US")

        assert ca_batch is not None
        assert en_batch is not None
        assert "Catalan" in ca_batch[0]
        assert "English" in en_batch[0]

    def test_joined_with_double_newline(self):
        """Comments should be joined with \\n\\n."""
        segments = [
            CommentSegment("First", 0, 5, "#", lang="ca-ES"),
            CommentSegment("Second", 10, 6, "#", lang="ca-ES"),
        ]
        result = build_comment_batch(segments, "ca-ES")
        joined, _ = result
        assert joined == "First\n\nSecond"

    def test_mapping_offsets(self):
        """Mappings should have correct joined offsets."""
        segments = [
            CommentSegment("First", 0, 5, "#", lang="ca-ES"),
            CommentSegment("Second", 10, 6, "#", lang="ca-ES"),
        ]
        _, mappings = build_comment_batch(segments, "ca-ES")
        assert mappings[0].joined_offset == 0
        assert mappings[1].joined_offset == 7  # len("First\n\n")


# =============================================================================
# SECTION 9: Offset Remapping
# =============================================================================

class TestOffsetRemapping:
    """Tests for remapping LT offsets to original document."""

    def test_remap_single_match(self):
        """Single match should be remapped correctly."""
        seg = CommentSegment("error aquí", 100, 10, "#", lang="ca-ES")
        _, mappings = build_comment_batch([seg], "ca-ES")

        matches = [{"offset": 0, "length": 5, "rule": {"id": "TEST"}}]
        remapped = remap_comment_matches(matches, mappings, "error aquí")

        assert len(remapped) == 1
        assert remapped[0]["offset"] == 100  # Original offset

    def test_remap_preserves_metadata(self):
        """Remapped matches should have source metadata."""
        seg = CommentSegment("test", 50, 4, "//", lang="en-US")
        _, mappings = build_comment_batch([seg], "en-US")

        matches = [{"offset": 0, "length": 4, "rule": {"id": "TEST"}}]
        remapped = remap_comment_matches(matches, mappings, "test")

        assert remapped[0]["_source"] == "comment"
        assert remapped[0]["_comment_lang"] == "en-US"

    def test_filter_cross_segment_matches(self):
        """Matches spanning segment boundaries should be filtered."""
        segments = [
            CommentSegment("First", 0, 5, "#", lang="ca-ES"),
            CommentSegment("Second", 10, 6, "#", lang="ca-ES"),
        ]
        _, mappings = build_comment_batch(segments, "ca-ES")

        # Match that spans the \n\n gap
        matches = [{"offset": 4, "length": 5, "rule": {"id": "TEST"}}]
        filtered = filter_comment_matches_in_segment_bounds(matches, mappings)

        assert len(filtered) == 0  # Should be filtered out


# =============================================================================
# SECTION 10: Preprocessor Integration
# =============================================================================

class TestPreprocessorIntegration:
    """Tests for preprocessor with comment extraction."""

    def test_preprocess_extracts_comments(self):
        """preprocess should populate comment_segments."""
        text = """Text.

```python
# Comentari en català
x = 1
```

Més text."""
        result = preprocess(text)
        assert len(result.comment_segments) >= 1
        assert any("Comentari" in c.text for c in result.comment_segments)

    def test_preprocess_blanks_code_but_has_comments(self):
        """Code should be blanked but comments should be extracted."""
        text = """```javascript
// Important comment
const x = 1;
```"""
        result = preprocess(text)
        # Code block should be blanked
        assert "const x" not in result.cleaned_text
        # But comments should be extracted
        assert len(result.comment_segments) >= 1

    def test_url_in_code_no_false_comment(self):
        """URL in code should NOT produce false comment extraction."""
        text = """```javascript
const url = "https://example.com";
```"""
        result = preprocess(text)
        # No comments should be extracted from the URL
        for comment in result.comment_segments:
            assert "example.com" not in comment.text


# =============================================================================
# SECTION 11: Full Integration with LanguageTool
# =============================================================================

class TestLanguageToolIntegration:
    """Integration tests with live LanguageTool."""

    def test_lt_available(self, lt_available):
        """Verify LanguageTool is running."""
        if not lt_available:
            pytest.skip("LanguageTool not available on port 8011")
        assert lt_available

    def test_catalan_comment_error_detected(self, lt_available):
        """Errors in Catalan comments should be detected."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # "Recoerem" is a typo for "Recorrem"
        text = "Recoerem l'array"
        matches = check_lt(text, "ca-ES")
        # Should have at least one match
        assert len(matches) >= 1

    def test_english_comment_error_detected(self, lt_available):
        """Errors in English comments should be detected."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # "Retunrs" is a typo for "Returns"
        text = "Retunrs the value"
        matches = check_lt(text, "en-US")
        assert len(matches) >= 1

    def test_full_pipeline_with_comments(self, lt_available, lingua_detector):
        """Full pipeline should check comments correctly."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = """Text correcte.

```python
# Recorrem els elements
for x in arr:
    pass
```

Més text."""

        result = preprocess(text)

        # Should have extracted the comment
        assert len(result.comment_segments) >= 1

        # Classify
        classified = classify_all_comments(result.comment_segments, lingua_detector)

        # First comment should be Catalan
        assert classified[0].lang == "ca-ES"

    def test_english_term_in_catalan_comment(self, lt_available, lingua_detector):
        """English terms in Catalan comments should be handled."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = """```python
# Recorrem el callback per validar
for x in callbacks:
    pass
```"""

        result = preprocess(text)
        classified = classify_all_comments(result.comment_segments, lingua_detector)

        # Should be classified as Catalan (has Catalan chars)
        assert classified[0].lang == "ca-ES"
        # "callback" should be handled by Phase 2 logic

    def test_mixed_language_comments(self, lt_available, lingua_detector):
        """Document with both Catalan and English comments."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = """```python
# Recorrem els elements
# Returns the calculated result
for x in items:
    pass
```"""

        result = preprocess(text)
        classified = classify_all_comments(result.comment_segments, lingua_detector)

        # Should have 2 comments
        assert len(classified) == 2

        # First should be Catalan (has "els")
        # Second should be English
        langs = {c.lang for c in classified}
        assert "ca-ES" in langs
        assert "en-US" in langs

    def test_no_comments_no_crash(self, lt_available):
        """Code block with no comments should work fine."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = """```javascript
const x = 1;
const y = 2;
```"""

        result = preprocess(text)
        # No comments extracted
        assert len(result.comment_segments) == 0


# =============================================================================
# SECTION 12: Edge Cases
# =============================================================================

class TestEdgeCases:
    """Edge case tests."""

    def test_empty_code_block(self):
        """Empty code block should not crash."""
        text = """```python
```"""
        result = preprocess(text)
        assert len(result.comment_segments) == 0

    def test_regex_literal_edge_case(self):
        """Regex literal with # should ideally not extract comment."""
        # This is a known limitation but should not crash
        code = "const re = /^#[a-z]/; // match hash"
        comments = extract_comments_from_code(code, "javascript", 0)
        # At minimum, "match hash" should be extracted
        texts = [c.text for c in comments]
        assert any("match hash" in t for t in texts)

    def test_very_long_comment(self):
        """Very long comments should work."""
        long_text = "This is a very long comment " * 50
        code = f"# {long_text}"
        comments = extract_comments_from_code(code, "python", 0)
        assert len(comments) == 1

    def test_unicode_in_comment(self):
        """Unicode characters should be preserved."""
        code = "# Això és un comentari amb caràcters especials: àéïöü"
        comments = extract_comments_from_code(code, "python", 0)
        assert "àéïöü" in comments[0].text

    def test_sql_comment_style(self):
        """SQL -- comment style should work."""
        code = "-- Select all users\nSELECT * FROM users;"
        comments = extract_comments_from_code(code, "sql", 0)
        assert len(comments) == 1
        assert comments[0].text == "Select all users"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
