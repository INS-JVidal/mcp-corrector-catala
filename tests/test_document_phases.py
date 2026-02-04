"""Test document progression through all phases.

This test uses a comprehensive Markdown document that contains:
- Catalan prose with embedded English technical terms
- Inline code patterns (backticks, functions, dot notation, SCREAMING_SNAKE)
- Code blocks with comments in both Catalan and English
- Intentional errors at each level

The test demonstrates what each phase catches:
- Phase 1: Code blanking (implemented)
- Phase 2: English term detection (not yet implemented)
- Phase 3: Comment extraction and checking (not yet implemented)
"""

import pytest
import httpx
import os
from pathlib import Path

os.environ["LANGUAGETOOL_URL"] = "http://localhost:8011"

from corrector.text_spans import Span, merge_spans, filter_matches_in_spans
from corrector.preprocessor import preprocess, find_code_block_spans, find_inline_code_spans


LT_URL = "http://localhost:8011"
TEST_DOC_PATH = Path(__file__).parent / "document_test_phases.md"

# Known English technical terms that Phase 2 should handle
ENGLISH_TECH_TERMS = {
    "callback", "promise", "event", "loop", "stack", "queue", "browser",
    "heap", "pending", "fulfilled", "rejected", "pattern", "observer",
    "publisher", "listeners", "handler", "performance", "leaks", "garbage",
    "collector", "caching", "memoization", "testing", "mock", "framework",
    "developers", "async", "await", "try", "catch", "trace", "timeout",
    "hell", "jest", "mocha", "handling", "unit",
}

# Intentional errors in code comments (Phase 3 targets)
CATALAN_COMMENT_ERRORS = {
    "promis": "promesa",      # typo
    "clase": "classe",        # Spanish interference
    # "es correcta/e" - missing accent (harder to detect as single word)
}

ENGLISH_COMMENT_ERRORS = {
    "databse": "database",
    "eror": "error",
    "faild": "failed",
    "listnr": "listener",
    "shoud": "should",
}


@pytest.fixture(scope="module")
def test_document():
    """Load the test document."""
    if not TEST_DOC_PATH.exists():
        pytest.skip(f"Test document not found: {TEST_DOC_PATH}")
    return TEST_DOC_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def lt_available():
    """Check if LanguageTool is available."""
    try:
        response = httpx.get(f"{LT_URL}/v2/languages", timeout=5)
        return response.status_code == 200
    except Exception:
        return False


def call_lt(text: str, language: str = "ca-ES", disabled_rules: str = "") -> list[dict]:
    """Synchronous helper to call LanguageTool."""
    params = {"text": text, "language": language}
    if disabled_rules:
        params["disabledRules"] = disabled_rules
    response = httpx.post(f"{LT_URL}/v2/check", data=params, timeout=60)
    response.raise_for_status()
    return response.json().get("matches", [])


class TestDocumentStructure:
    """Verify the test document has the expected structure."""

    def test_document_exists(self, test_document):
        """Document should exist and have content."""
        assert len(test_document) > 5000
        assert "# Guia de Programació" in test_document

    def test_has_code_blocks(self, test_document):
        """Document should have multiple code blocks."""
        assert test_document.count("```") >= 8  # 4 blocks = 8 fences

    def test_has_inline_code(self, test_document):
        """Document should have inline code with backticks."""
        assert "`fetchData`" in test_document
        assert "`then()`" in test_document

    def test_has_function_calls(self, test_document):
        """Document should have function call patterns."""
        assert "setTimeout(callback, 1000)" in test_document
        assert "addEventListener()" in test_document

    def test_has_catalan_parentheticals(self, test_document):
        """Document should have Catalan parenthetical expressions."""
        assert "(que és molt important)" in test_document
        assert "(també conegut com a promesa en català)" in test_document

    def test_has_english_terms(self, test_document):
        """Document should have English technical terms in prose."""
        assert "El callback és" in test_document
        assert "El event loop" in test_document
        assert "el promise" in test_document.lower()


class TestPhase1Blanking:
    """Test Phase 1: Code blanking functionality."""

    def test_code_blocks_detected(self, test_document):
        """All code blocks should be detected."""
        spans = find_code_block_spans(test_document)
        code_block_spans = [s for s in spans if s.source == "code_block"]
        assert len(code_block_spans) == 4

    def test_backticks_blanked(self, test_document):
        """Backtick spans should be blanked."""
        result = preprocess(test_document)
        assert "`fetchData`" not in result.cleaned_text
        assert "`then()`" not in result.cleaned_text
        assert "`debounce()`" not in result.cleaned_text

    def test_function_calls_blanked(self, test_document):
        """Function calls should be blanked."""
        result = preprocess(test_document)
        assert "setTimeout(callback, 1000)" not in result.cleaned_text
        assert "addEventListener()" not in result.cleaned_text

    def test_dot_notation_blanked(self, test_document):
        """Dot notation should be blanked."""
        result = preprocess(test_document)
        assert "Promise.all()" not in result.cleaned_text
        assert "Promise.race()" not in result.cleaned_text
        assert "console.log()" not in result.cleaned_text

    def test_screaming_snake_blanked(self, test_document):
        """SCREAMING_SNAKE constants should be blanked."""
        result = preprocess(test_document)
        assert "MAX_TIMEOUT_VALUE" not in result.cleaned_text
        assert "CPU_USAGE" not in result.cleaned_text
        assert "MEMORY_LIMIT" not in result.cleaned_text

    def test_catalan_parentheticals_preserved(self, test_document):
        """Catalan parenthetical expressions should NOT be blanked."""
        result = preprocess(test_document)
        # These have space before ( so should be preserved
        assert "(que és molt important)" in result.cleaned_text
        assert "(també conegut com a promesa en català)" in result.cleaned_text
        assert "(que defineix el contracte)" in result.cleaned_text

    def test_offset_preservation(self, test_document):
        """Blanked text must have same length as original."""
        result = preprocess(test_document)
        assert len(result.cleaned_text) == len(result.original_text)

    def test_span_count(self, test_document):
        """Should have reasonable number of blanked spans."""
        result = preprocess(test_document)
        # At least: 4 code blocks + several inline patterns
        assert len(result.blanked_spans) >= 15


class TestPhase1WithLanguageTool:
    """Integration tests with live LanguageTool."""

    def test_no_errors_from_code(self, lt_available, test_document):
        """Code patterns should not produce LT errors after blanking."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        result = preprocess(test_document)
        matches = call_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # Extract flagged words
        flagged_words = [
            test_document[m["offset"]:m["offset"] + m["length"]]
            for m in filtered
        ]

        # None of these code patterns should be flagged
        code_patterns = [
            "fetchData", "setTimeout", "addEventListener", "Promise",
            "MAX_TIMEOUT_VALUE", "CPU_USAGE", "console"
        ]
        for pattern in code_patterns:
            assert pattern not in flagged_words, f"Code pattern '{pattern}' was incorrectly flagged"


class TestPhase2Requirements:
    """Tests that demonstrate what Phase 2 needs to handle."""

    def test_english_terms_flagged_without_phase2(self, lt_available, test_document):
        """English terms are incorrectly flagged without Phase 2."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        result = preprocess(test_document)
        matches = call_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # Count English terms flagged as errors
        english_term_errors = []
        for m in filtered:
            word = test_document[m["offset"]:m["offset"] + m["length"]].lower()
            if word in ENGLISH_TECH_TERMS:
                english_term_errors.append(word)

        # Without Phase 2, many English terms should be flagged
        assert len(english_term_errors) > 10, (
            f"Expected many English terms to be flagged, got {len(english_term_errors)}"
        )

    def test_identify_english_terms_for_phase2(self, lt_available, test_document):
        """Identify all English terms that Phase 2 should handle."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        result = preprocess(test_document)
        matches = call_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # Collect English terms for Phase 2 to handle
        terms_for_phase2 = set()
        for m in filtered:
            word = test_document[m["offset"]:m["offset"] + m["length"]].lower()
            if word in ENGLISH_TECH_TERMS:
                terms_for_phase2.add(word)

        print(f"\nEnglish terms that Phase 2 should handle: {sorted(terms_for_phase2)}")

        # Should include common programming terms
        expected_terms = {"callback", "promise", "event", "loop"}
        found_expected = expected_terms & terms_for_phase2
        assert len(found_expected) > 0, "Should find some common English terms"


class TestPhase3Requirements:
    """Tests that demonstrate what Phase 3 needs to handle."""

    def test_code_blocks_contain_comments(self, test_document):
        """Code blocks should contain comments with intentional errors."""
        # Check that the intentional errors exist in the document
        assert "promis" in test_document  # Catalan typo in comment
        assert "databse" in test_document  # English typo in comment
        assert "faild" in test_document    # English typo in comment
        assert "listnr" in test_document   # English typo in comment

    def test_comments_inside_blanked_regions(self, test_document):
        """Comments are inside code blocks, which are blanked in Phase 1."""
        result = preprocess(test_document)

        # These comment errors are inside code blocks, so blanked
        # Note: "promis" appears in prose as part of "promise", so check specific phrases
        assert "un promis amb" not in result.cleaned_text  # Comment: "Retorna un promis amb"
        assert "databse" not in result.cleaned_text
        assert "faild" not in result.cleaned_text

    def test_comment_errors_not_detected_without_phase3(self, lt_available, test_document):
        """Comment errors are hidden inside blanked code blocks."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        result = preprocess(test_document)
        matches = call_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        flagged_words = {
            test_document[m["offset"]:m["offset"] + m["length"]].lower()
            for m in filtered
        }

        # These errors are in comments, which are blanked - so NOT detected
        comment_errors = {"promis", "databse", "faild", "listnr", "shoud"}
        detected_comment_errors = flagged_words & comment_errors

        assert len(detected_comment_errors) == 0, (
            f"Comment errors should NOT be detected without Phase 3: {detected_comment_errors}"
        )


class TestOverallMetrics:
    """Overall metrics for the test document."""

    def test_total_error_count(self, lt_available, test_document):
        """Report total errors at Phase 1 level."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        result = preprocess(test_document)
        matches = call_lt(
            result.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
        )
        filtered = filter_matches_in_spans(matches, result.blanked_spans)

        # Categorize errors
        english_terms = 0
        real_catalan = 0

        for m in filtered:
            word = test_document[m["offset"]:m["offset"] + m["length"]].lower()
            if word in ENGLISH_TECH_TERMS:
                english_terms += 1
            else:
                real_catalan += 1

        print(f"\n{'='*50}")
        print("PHASE 1 RESULTS SUMMARY")
        print(f"{'='*50}")
        print(f"Document length: {len(test_document)} chars")
        print(f"Blanked spans: {len(result.blanked_spans)}")
        print(f"Total LT matches after filtering: {len(filtered)}")
        print(f"  - English terms (need Phase 2): {english_terms}")
        print(f"  - Other errors: {real_catalan}")
        print(f"{'='*50}")

        # Sanity checks
        assert len(filtered) > 20, "Should have substantial number of matches"
        assert english_terms > 10, "Should have many English term false positives"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
