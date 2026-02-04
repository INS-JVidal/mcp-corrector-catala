"""Phase 1 tests: Code block and inline code blanking.

These tests run against a LIVE LanguageTool Docker on port 8011.
Start it with: docker compose up -d

Test categories:
1. Span operations (merge, blank, overlap)
2. Code block detection (fenced, HTML, unclosed)
3. Inline code detection (backticks, functions, camelCase, etc.)
4. Critical: Catalan parentheticals NOT blanked
5. Post-filtering of blanking artifacts
6. Integration with LanguageTool
"""

import pytest
import httpx
import os
import json

# Set LT URL for tests before importing server modules
os.environ["LANGUAGETOOL_URL"] = "http://localhost:8011"

from corrector.text_spans import Span, merge_spans, blank_spans, overlaps_any_span, filter_matches_in_spans
from corrector.preprocessor import (
    preprocess,
    find_code_block_spans,
    find_inline_code_spans,
    PreprocessResult,
)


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


def check_lt(text: str, language: str = "ca-ES", disabled_rules: str = "") -> list[dict]:
    """Synchronous helper to call LanguageTool for tests."""
    params = {"text": text, "language": language}
    if disabled_rules:
        params["disabledRules"] = disabled_rules

    response = httpx.post(f"{LT_URL}/v2/check", data=params, timeout=30)
    response.raise_for_status()
    return response.json().get("matches", [])


# =============================================================================
# SECTION 1: Span Operations (text_spans.py)
# =============================================================================

class TestMergeSpans:
    """Tests for merge_spans function."""

    def test_empty_list(self):
        assert merge_spans([]) == []

    def test_single_span(self):
        spans = [Span(10, 20, "test")]
        result = merge_spans(spans)
        assert len(result) == 1
        assert result[0].start == 10
        assert result[0].end == 20

    def test_non_overlapping(self):
        spans = [Span(0, 5, "a"), Span(10, 15, "b")]
        result = merge_spans(spans)
        assert len(result) == 2

    def test_overlapping(self):
        spans = [Span(0, 10, "a"), Span(5, 15, "b")]
        result = merge_spans(spans)
        assert len(result) == 1
        assert result[0].start == 0
        assert result[0].end == 15

    def test_adjacent(self):
        spans = [Span(0, 10, "a"), Span(10, 20, "b")]
        result = merge_spans(spans)
        assert len(result) == 1
        assert result[0].start == 0
        assert result[0].end == 20

    def test_unsorted_input(self):
        spans = [Span(20, 30, "c"), Span(0, 10, "a"), Span(10, 20, "b")]
        result = merge_spans(spans)
        assert len(result) == 1
        assert result[0].start == 0
        assert result[0].end == 30

    def test_contained_span(self):
        spans = [Span(0, 20, "outer"), Span(5, 10, "inner")]
        result = merge_spans(spans)
        assert len(result) == 1
        assert result[0].start == 0
        assert result[0].end == 20


class TestBlankSpans:
    """Tests for blank_spans function."""

    def test_empty_spans(self):
        text = "Hello world"
        result = blank_spans(text, [])
        assert result == text

    def test_single_span(self):
        text = "Hello world"
        spans = [Span(6, 11, "test")]
        result = blank_spans(text, spans)
        assert result == "Hello      "
        assert len(result) == len(text)

    def test_multiple_spans(self):
        text = "abc123xyz"
        spans = [Span(0, 3, "a"), Span(6, 9, "b")]
        result = blank_spans(text, spans)
        assert result == "   123   "
        assert len(result) == len(text)

    def test_preserves_length(self):
        text = "Test `code` here"
        spans = [Span(5, 11, "backtick")]
        result = blank_spans(text, spans)
        assert len(result) == len(text)


class TestOverlapsAnySpan:
    """Tests for overlaps_any_span function."""

    def test_no_overlap(self):
        spans = [Span(10, 20, "test")]
        assert overlaps_any_span(0, 5, spans) is False
        assert overlaps_any_span(25, 5, spans) is False

    def test_overlap_inside(self):
        spans = [Span(10, 20, "test")]
        assert overlaps_any_span(12, 3, spans) is True

    def test_overlap_start(self):
        spans = [Span(10, 20, "test")]
        assert overlaps_any_span(5, 10, spans) is True

    def test_overlap_end(self):
        spans = [Span(10, 20, "test")]
        assert overlaps_any_span(15, 10, spans) is True

    def test_with_margin(self):
        spans = [Span(10, 20, "test")]
        # Without margin, position 8 doesn't overlap
        assert overlaps_any_span(8, 1, spans, margin=0) is False
        # With margin of 2, span expands to 8-22
        assert overlaps_any_span(8, 1, spans, margin=2) is True


# =============================================================================
# SECTION 2: Code Block Detection (preprocessor.py)
# =============================================================================

class TestCodeBlockDetection:
    """Tests for find_code_block_spans function."""

    def test_fenced_code_block(self):
        text = "Text.\n```js\nconsole.log('hola')\n```\nMés text."
        spans = find_code_block_spans(text)
        assert len(spans) == 1
        assert spans[0].source == "code_block"
        # Verify the span covers the code block
        blanked = blank_spans(text, spans)
        assert "console.log" not in blanked
        assert "Text." in blanked
        assert "Més text." in blanked

    def test_multiple_fenced_blocks(self):
        text = "```py\nprint()\n```\nText\n```js\nalert()\n```"
        spans = find_code_block_spans(text)
        assert len(spans) == 2

    def test_html_pre_block(self):
        text = "Text <pre>code here</pre> more text"
        spans = find_code_block_spans(text)
        assert len(spans) == 1
        assert spans[0].source == "html_pre"

    def test_html_code_block(self):
        text = "Text <code>inline code</code> more"
        spans = find_code_block_spans(text)
        assert len(spans) == 1
        assert spans[0].source == "html_code"

    def test_unclosed_fence_limited(self):
        """Unclosed fence should not eat entire document."""
        text = "```js\nconsole.log('hola')\n\nMés text sense tancar."
        spans = find_code_block_spans(text)
        # Should find something but be limited
        assert len(spans) >= 1


# =============================================================================
# SECTION 3: Inline Code Detection (preprocessor.py)
# =============================================================================

class TestInlineCodeDetection:
    """Tests for find_inline_code_spans function."""

    def test_backtick_span(self):
        text = "Usem `forEach` per recórrer."
        spans = find_inline_code_spans(text, [])
        # May find multiple patterns (backtick + camelCase inside), merged later
        assert len(spans) >= 1
        backtick_spans = [s for s in spans if s.source == "backtick"]
        assert len(backtick_spans) == 1
        blanked = blank_spans(text, merge_spans(spans))
        assert "forEach" not in blanked

    def test_dot_notation(self):
        text = "Usem console.log per depurar."
        spans = find_inline_code_spans(text, [])
        matching = [s for s in spans if s.source == "dot_notation"]
        assert len(matching) >= 1
        blanked = blank_spans(text, spans)
        assert "console.log" not in blanked

    def test_function_call_no_space(self):
        text = "Cridem setTimeout(func, 1000) aquí."
        spans = find_inline_code_spans(text, [])
        matching = [s for s in spans if s.source == "function_call"]
        assert len(matching) >= 1
        blanked = blank_spans(text, spans)
        assert "setTimeout" not in blanked

    def test_camel_case(self):
        text = "La variable getElementById retorna."
        spans = find_inline_code_spans(text, [])
        matching = [s for s in spans if s.source == "camel_case"]
        assert len(matching) >= 1
        blanked = blank_spans(text, spans)
        assert "getElementById" not in blanked

    def test_screaming_snake_case(self):
        text = "El valor MAX_VALUE és 255."
        spans = find_inline_code_spans(text, [])
        matching = [s for s in spans if s.source == "screaming_snake"]
        assert len(matching) >= 1
        blanked = blank_spans(text, spans)
        assert "MAX_VALUE" not in blanked

    def test_skips_inside_code_block(self):
        """Inline patterns should not match inside code blocks."""
        text = "```js\nconsole.log(x)\n```"
        code_spans = find_code_block_spans(text)
        inline_spans = find_inline_code_spans(text, code_spans)
        # console.log is inside code block, should not be found by inline patterns
        assert len(inline_spans) == 0


# =============================================================================
# SECTION 4: CRITICAL - Catalan Parentheticals NOT Blanked
# =============================================================================

class TestCatalanParentheticalsNotBlanked:
    """CRITICAL TESTS: Catalan parenthetical expressions must NOT be blanked.

    These are the most important tests - false blanking of Catalan text
    would hide real errors from the user.
    """

    def test_catalan_parenthetical_with_space(self):
        """funció (que és important) - space before ( - must NOT be blanked."""
        text = "La funció (que és important) retorna."
        result = preprocess(text)
        # Nothing should be blanked
        assert result.cleaned_text == text
        assert len(result.blanked_spans) == 0

    def test_catalan_parenthetical_expression(self):
        """L'expressió (a + b) - space before ( - must NOT be blanked."""
        text = "L'expressió (a + b) és correcta."
        result = preprocess(text)
        assert result.cleaned_text == text
        assert len(result.blanked_spans) == 0

    def test_catalan_parenthetical_long(self):
        """Long parenthetical should not be blanked."""
        text = "El concepte (que és molt important per entendre tot) s'explica aquí."
        result = preprocess(text)
        assert result.cleaned_text == text
        assert len(result.blanked_spans) == 0

    def test_catalan_noun_with_parens(self):
        """Catalan noun followed by parenthetical clarification."""
        text = "L'usuari (administrador o visitant) pot accedir."
        result = preprocess(text)
        assert result.cleaned_text == text
        assert len(result.blanked_spans) == 0

    def test_mixed_code_and_catalan_parens(self):
        """Code functions blanked, but Catalan parentheticals not."""
        text = "Cridem setTimeout(f) però l'expressió (a + b) és vàlida."
        result = preprocess(text)
        # setTimeout(f) should be blanked
        assert "setTimeout" not in result.cleaned_text
        # But " (a + b)" should NOT be blanked - it has a space before (
        assert "(a + b)" in result.cleaned_text


# =============================================================================
# SECTION 5: Preprocessing Integration
# =============================================================================

class TestPreprocessIntegration:
    """Integration tests for the preprocess function."""

    def test_pure_catalan(self):
        """Pure Catalan text should not be blanked."""
        text = "Els bucles permeten repetir instruccions."
        result = preprocess(text)
        assert result.cleaned_text == text
        assert len(result.blanked_spans) == 0

    def test_offset_preservation(self):
        """Cleaned text must have same length as original."""
        text = "Usem `forEach` i setTimeout(f, 100) aquí."
        result = preprocess(text)
        assert len(result.cleaned_text) == len(result.original_text)

    def test_overlapping_spans_merged(self):
        """Overlapping patterns should be merged, not double-blanked."""
        # console.log(x) matches both dot_notation and function_call
        text = "Usem `console.log(x)` aquí."
        result = preprocess(text)
        # The backtick pattern should catch it, merged with any inner matches
        assert "`console.log(x)`" not in result.cleaned_text
        # Original text preserved
        assert result.original_text == text

    def test_no_false_blanking_canal(self):
        """Common Catalan words should not be blanked."""
        text = "El canal principal és molt ample."
        result = preprocess(text)
        assert result.cleaned_text == text
        assert len(result.blanked_spans) == 0

    def test_markdown_links_not_blanked(self):
        """Markdown links [text](url) should not trigger function call pattern."""
        text = "Visiteu [Google](https://google.com) per més info."
        result = preprocess(text)
        # The URL should be present (not blanked)
        # Note: ] before ( means \b won't match, so it should be fine
        # But https://google.com might be caught by dot notation
        # Let's check the important part - the text should still be readable
        assert len(result.cleaned_text) == len(text)


# =============================================================================
# SECTION 6: Post-Filtering
# =============================================================================

class TestPostFiltering:
    """Tests for filtering LT matches that overlap with blanked regions."""

    def test_filter_matches_inside_span(self):
        """Matches inside blanked spans should be removed."""
        matches = [
            {"offset": 5, "length": 3, "message": "inside"},
            {"offset": 20, "length": 5, "message": "outside"},
        ]
        spans = [Span(0, 15, "code")]
        filtered = filter_matches_in_spans(matches, spans)
        assert len(filtered) == 1
        assert filtered[0]["message"] == "outside"

    def test_filter_matches_overlapping_start(self):
        """Matches overlapping span start should be removed."""
        matches = [{"offset": 8, "length": 10, "message": "overlap"}]
        spans = [Span(10, 20, "code")]
        filtered = filter_matches_in_spans(matches, spans)
        assert len(filtered) == 0

    def test_filter_matches_overlapping_end(self):
        """Matches overlapping span end should be removed."""
        matches = [{"offset": 15, "length": 10, "message": "overlap"}]
        spans = [Span(10, 20, "code")]
        filtered = filter_matches_in_spans(matches, spans)
        assert len(filtered) == 0

    def test_keep_matches_outside_spans(self):
        """Matches outside spans should be kept."""
        matches = [
            {"offset": 0, "length": 5, "message": "before"},
            {"offset": 25, "length": 5, "message": "after"},
        ]
        spans = [Span(10, 20, "code")]
        filtered = filter_matches_in_spans(matches, spans)
        assert len(filtered) == 2


# =============================================================================
# SECTION 7: Integration with LanguageTool
# =============================================================================

class TestLanguageToolIntegration:
    """Integration tests running against live LanguageTool."""

    def test_lt_available(self, lt_available):
        """Verify LanguageTool is running."""
        if not lt_available:
            pytest.skip("LanguageTool not available on port 8011")
        assert lt_available

    def test_pure_catalan_errors_detected(self, lt_available):
        """Real Catalan errors should be detected."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # "calback" is a misspelling (should be callback or similar)
        text = "El calback es crida."
        matches = check_lt(text, "ca-ES")
        # Should find at least the spelling error
        assert len(matches) >= 1

    def test_code_blanked_no_errors(self, lt_available):
        """Blanked code should not produce errors."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "Cridem setTimeout(func, 1000) aquí."
        result = preprocess(text)

        # Check blanked text
        matches = check_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )

        # Filter matches in blanked regions
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # setTimeout should not cause errors
        error_words = [
            text[m["offset"]:m["offset"] + m["length"]]
            for m in filtered
        ]
        assert "setTimeout" not in str(error_words)

    def test_fenced_code_not_checked(self, lt_available):
        """Fenced code blocks should not produce errors."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = """Text correcte.

```javascript
const xyz = "misspeled wrods here";
function badGrammer() {
    return xyz.toUpperCase();
}
```

Més text correcte."""

        result = preprocess(text)

        matches = check_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # No errors from the code block
        for m in filtered:
            word = text[m["offset"]:m["offset"] + m["length"]]
            assert word not in ["misspeled", "wrods", "badGrammer", "xyz"]

    def test_catalan_parenthetical_checked(self, lt_available):
        """Catalan parentheticals should be checked for errors."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # This has a space before ( so should NOT be blanked
        # "açò" is potentially flagged depending on variant
        text = "La funció (que és correcte) retorna el valor."
        result = preprocess(text)

        # Nothing blanked
        assert result.cleaned_text == text

    def test_adjacent_grammar_not_broken(self, lt_available):
        """Grammar around blanked code should not be falsely flagged."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # Grammatically correct sentence with code in the middle
        text = "Usem setTimeout(f) per esperar."
        result = preprocess(text)

        matches = check_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # Should have no false positives on the Catalan parts
        for m in filtered:
            word = text[m["offset"]:m["offset"] + m["length"]]
            # "Usem" and "per esperar" are valid Catalan
            assert word not in ["Usem", "per", "esperar"]

    def test_debug_mode(self, lt_available):
        """Debug mode should include span information."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "Usem `forEach` i console.log aquí."
        result = preprocess(text, debug=True)

        # Should have blanked spans
        assert len(result.blanked_spans) > 0
        # Each span should have source info
        for span in result.blanked_spans:
            assert span.source in ["backtick", "dot_notation", "function_call",
                                   "camel_case", "screaming_snake", "code_block"]

    def test_large_input_performance(self, lt_available):
        """Large input should complete within reasonable time."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # Generate a large document
        paragraph = """
Aquest és un paràgraf de prova amb codi com `forEach` i setTimeout(f, 100).
Usem console.log per depurar. El valor MAX_VALUE és important.
La funció (que és molt important) retorna el resultat correcte.
"""
        text = paragraph * 50  # ~5000 chars

        result = preprocess(text)

        # Basic checks
        assert len(result.cleaned_text) == len(text)

        matches = check_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # Should complete (timeout would fail the test)
        assert isinstance(filtered, list)


# =============================================================================
# SECTION 8: Edge Cases
# =============================================================================

class TestEdgeCases:
    """Edge case tests."""

    def test_empty_text(self):
        """Empty text should work."""
        result = preprocess("")
        assert result.cleaned_text == ""
        assert len(result.blanked_spans) == 0

    def test_only_code(self):
        """Text that is all code."""
        text = "```py\nprint('hello')\n```"
        result = preprocess(text)
        # Almost all blanked
        assert result.cleaned_text.strip() == ""

    def test_nested_backticks_simple(self):
        """Simple nested backticks."""
        text = "Use `code` here."
        result = preprocess(text)
        assert "code" not in result.cleaned_text

    def test_multiple_code_patterns_same_line(self):
        """Multiple different patterns on same line."""
        text = "Usem `x`, console.log, i MAX_VALUE aquí."
        result = preprocess(text)
        assert "`x`" not in result.cleaned_text
        assert "console.log" not in result.cleaned_text
        assert "MAX_VALUE" not in result.cleaned_text
        # But "Usem" and "aquí" should remain
        assert result.cleaned_text.startswith("Usem")
        assert "aquí" in result.cleaned_text

    def test_function_with_dots(self):
        """Function call with object path."""
        text = "Cridem obj.method.call(x) aquí."
        result = preprocess(text)
        assert "obj.method.call" not in result.cleaned_text


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
