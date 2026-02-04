"""Phase 2 tests: English term detection and dual-language routing.

These tests run against a LIVE LanguageTool Docker on port 8011.
Start it with: docker compose up -d

Test categories:
1. English dictionary loading and lookup
2. Fuzzy matching for misspelled English terms
3. Normalization for plurals and inflections
4. Match partitioning (ca-ES spelling errors -> English terms)
5. en-US payload building and offset remapping
6. Integration with LanguageTool (dual-language routing)
"""

import pytest
import httpx
import os
import json

# Set LT URL for tests before importing server modules
os.environ["LANGUAGETOOL_URL"] = "http://localhost:8011"

from corrector.english_detector import (
    load_dictionary,
    clear_dictionary_cache,
    is_english_term,
    find_closest_english_term,
    is_likely_english_term,
    normalize_for_lookup,
)
from corrector.match_filter import (
    partition_matches,
    build_english_check_payload,
    remap_english_matches,
    merge_and_sort_matches,
    EnglishWord,
    FilterResult,
    CA_SPELLING_RULE,
)
from corrector.preprocessor import preprocess
from corrector.text_spans import filter_matches_in_spans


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


@pytest.fixture(autouse=True)
def reset_dictionary_cache():
    """Reset dictionary cache before each test."""
    clear_dictionary_cache()
    yield
    clear_dictionary_cache()


def check_lt(
    text: str,
    language: str = "ca-ES",
    disabled_rules: str = "",
    enabled_rules: str = "",
    enabled_only: bool = False,
) -> list[dict]:
    """Synchronous helper to call LanguageTool for tests."""
    params = {"text": text, "language": language}
    if disabled_rules:
        params["disabledRules"] = disabled_rules
    if enabled_rules:
        params["enabledRules"] = enabled_rules
    if enabled_only:
        params["enabledOnly"] = "true"

    response = httpx.post(f"{LT_URL}/v2/check", data=params, timeout=30)
    response.raise_for_status()
    return response.json().get("matches", [])


# =============================================================================
# SECTION 1: Dictionary Loading
# =============================================================================

class TestDictionaryLoading:
    """Tests for english_detector dictionary loading."""

    def test_load_dictionary(self):
        """Dictionary should load successfully."""
        dictionary = load_dictionary()
        assert isinstance(dictionary, set)
        assert len(dictionary) > 100  # Should have many terms

    def test_dictionary_contains_common_terms(self):
        """Dictionary should contain common programming terms."""
        dictionary = load_dictionary()
        common_terms = ["callback", "promise", "function", "array", "string"]
        for term in common_terms:
            assert term in dictionary, f"Missing term: {term}"

    def test_dictionary_excludes_comments(self):
        """Dictionary should not contain comment lines."""
        dictionary = load_dictionary()
        for term in dictionary:
            assert not term.startswith("#"), f"Comment not excluded: {term}"

    def test_dictionary_lowercase(self):
        """All dictionary terms should be lowercase."""
        dictionary = load_dictionary()
        for term in dictionary:
            assert term == term.lower(), f"Term not lowercase: {term}"

    def test_dictionary_cached(self):
        """Dictionary should be cached after first load."""
        dict1 = load_dictionary()
        dict2 = load_dictionary()
        assert dict1 is dict2  # Same object

    def test_cache_clear(self):
        """Cache should be clearable."""
        dict1 = load_dictionary()
        clear_dictionary_cache()
        dict2 = load_dictionary()
        assert dict1 is not dict2  # Different objects
        assert dict1 == dict2  # Same contents


# =============================================================================
# SECTION 2: Exact Term Lookup
# =============================================================================

class TestExactTermLookup:
    """Tests for is_english_term exact matching."""

    def test_known_english_term(self):
        """Known English terms should be detected."""
        assert is_english_term("callback") is True
        assert is_english_term("promise") is True
        assert is_english_term("function") is True

    def test_case_insensitive(self):
        """Lookup should be case-insensitive."""
        assert is_english_term("Callback") is True
        assert is_english_term("CALLBACK") is True
        assert is_english_term("CallBack") is True

    def test_unknown_word(self):
        """Unknown words should not be detected."""
        assert is_english_term("xyzabc") is False
        assert is_english_term("ketchup") is False

    def test_short_words_rejected(self):
        """Words shorter than MIN_WORD_LENGTH should be rejected."""
        # Even if "if" or "or" were in dictionary, they should be rejected
        assert is_english_term("if") is False
        assert is_english_term("or") is False
        assert is_english_term("the") is False

    def test_catalan_words_not_matched(self):
        """Words not in English dictionary should not match."""
        # These are Catalan words that shouldn't be in our English dictionary
        assert is_english_term("funció") is False
        assert is_english_term("mètode") is False


# =============================================================================
# SECTION 3: Normalization and Inflections
# =============================================================================

class TestNormalization:
    """Tests for normalize_for_lookup and inflection handling."""

    def test_normalize_plural_s(self):
        """Should generate singular form for -s plural."""
        variants = normalize_for_lookup("callbacks")
        assert "callback" in variants

    def test_normalize_plural_es(self):
        """Should generate forms for -es plural."""
        variants = normalize_for_lookup("caches")
        assert "cache" in variants or "cach" in variants

    def test_normalize_plural_ies(self):
        """Should generate forms for -ies plural."""
        variants = normalize_for_lookup("dependencies")
        assert "dependency" in variants

    def test_normalize_gerund(self):
        """Should generate base forms for -ing."""
        variants = normalize_for_lookup("debugging")
        assert "debug" in variants
        variants = normalize_for_lookup("caching")
        assert "cache" in variants or "cach" in variants

    def test_normalize_past_tense(self):
        """Should generate base forms for -ed."""
        variants = normalize_for_lookup("deployed")
        assert "deploy" in variants

    def test_plural_detected(self):
        """Plural forms should be detected as English."""
        assert is_english_term("callbacks") is True
        assert is_english_term("functions") is True
        assert is_english_term("promises") is True

    def test_gerund_detected(self):
        """Gerund forms should be detected as English."""
        assert is_english_term("debugging") is True
        assert is_english_term("rendering") is True


# =============================================================================
# SECTION 4: Fuzzy Matching
# =============================================================================

class TestFuzzyMatching:
    """Tests for find_closest_english_term and is_likely_english_term."""

    def test_exact_match_priority(self):
        """Exact matches should be returned first."""
        match = find_closest_english_term("callback")
        assert match == "callback"

    def test_typo_one_char(self):
        """Single character typos should be caught."""
        # calback -> callback (missing l)
        match = find_closest_english_term("calback")
        assert match == "callback"

    def test_typo_transposition(self):
        """Transposed characters need edit distance 2."""
        # callbakc -> callback is distance 2 (two substitutions)
        # With default max_distance=1, this won't match
        match = find_closest_english_term("callbakc", max_distance=1)
        assert match is None
        # But with max_distance=2, it should match
        match = find_closest_english_term("callbakc", max_distance=2)
        assert match == "callback"

    def test_short_words_no_fuzzy(self):
        """Short words should not get fuzzy matching."""
        # "arra" is close to "array" but too short for reliable fuzzy
        match = find_closest_english_term("arra")
        assert match is None

    def test_no_match_beyond_distance(self):
        """Words beyond edit distance should not match."""
        # "calllllback" is too different
        match = find_closest_english_term("calllllback", max_distance=1)
        assert match is None

    def test_is_likely_english_exact(self):
        """is_likely_english_term should find exact matches."""
        is_english, term = is_likely_english_term("callback")
        assert is_english is True
        assert term == "callback"

    def test_is_likely_english_fuzzy(self):
        """is_likely_english_term should find fuzzy matches."""
        is_english, term = is_likely_english_term("calback")
        assert is_english is True
        assert term == "callback"

    def test_is_likely_english_not_found(self):
        """is_likely_english_term should return False for unknown words."""
        is_english, term = is_likely_english_term("xyzabc")
        assert is_english is False
        assert term is None


# =============================================================================
# SECTION 5: Match Partitioning
# =============================================================================

class TestMatchPartitioning:
    """Tests for partition_matches function."""

    def test_spelling_error_english_term(self):
        """Spelling errors on English terms should be partitioned."""
        matches = [{
            "offset": 3,
            "length": 8,
            "rule": {"id": CA_SPELLING_RULE},
            "message": "Possible spelling error",
        }]
        text = "El callback es crida."
        result = partition_matches(matches, text)

        assert len(result.catalan_errors) == 0
        assert len(result.english_words) == 1
        assert result.english_words[0].word == "callback"

    def test_spelling_error_catalan_word(self):
        """Spelling errors on Catalan words should be kept."""
        matches = [{
            "offset": 3,
            "length": 7,
            "rule": {"id": CA_SPELLING_RULE},
            "message": "Possible spelling error",
        }]
        text = "El xyzabc es diu."  # Unknown word, not English
        result = partition_matches(matches, text)

        assert len(result.catalan_errors) == 1
        assert len(result.english_words) == 0

    def test_grammar_errors_kept(self):
        """Grammar errors should always be kept as Catalan."""
        matches = [{
            "offset": 0,
            "length": 2,
            "rule": {"id": "SOME_GRAMMAR_RULE"},
            "message": "Grammar issue",
        }]
        text = "El callback."
        result = partition_matches(matches, text)

        assert len(result.catalan_errors) == 1
        assert len(result.english_words) == 0

    def test_mixed_matches(self):
        """Mixed matches should be correctly partitioned."""
        matches = [
            {
                "offset": 3,
                "length": 8,
                "rule": {"id": CA_SPELLING_RULE},
                "message": "callback",
            },
            {
                "offset": 20,
                "length": 6,
                "rule": {"id": CA_SPELLING_RULE},
                "message": "xyzabc",
            },
            {
                "offset": 30,
                "length": 3,
                "rule": {"id": "GRAMMAR_RULE"},
                "message": "grammar",
            },
        ]
        text = "El callback retorna xyzabc amb error gramàtic."
        result = partition_matches(matches, text)

        assert len(result.english_words) == 1
        assert len(result.catalan_errors) == 2  # xyzabc + grammar

    def test_fuzzy_match_detected(self):
        """Misspelled English terms should be detected via fuzzy matching."""
        matches = [{
            "offset": 3,
            "length": 7,
            "rule": {"id": CA_SPELLING_RULE},
            "message": "Possible spelling error",
        }]
        text = "El calback es crida."  # Typo: calback
        result = partition_matches(matches, text)

        assert len(result.english_words) == 1
        assert result.english_words[0].word == "calback"
        assert result.english_words[0].matched_term == "callback"


# =============================================================================
# SECTION 6: en-US Payload Building
# =============================================================================

class TestPayloadBuilding:
    """Tests for build_english_check_payload function."""

    def test_empty_list(self):
        """Empty list should return empty payload."""
        payload, mapping = build_english_check_payload([])
        assert payload == ""
        assert mapping == []

    def test_single_word(self):
        """Single word should be correctly formatted."""
        words = [EnglishWord("callback", 10, 8, "callback")]
        payload, mapping = build_english_check_payload(words)

        assert payload == "callback"
        assert len(mapping) == 1
        assert mapping[0].word == "callback"
        assert mapping[0].joined_offset == 0
        assert mapping[0].original_offset == 10

    def test_multiple_words(self):
        """Multiple words should be joined with newlines."""
        words = [
            EnglishWord("callback", 10, 8, "callback"),
            EnglishWord("promise", 30, 7, "promise"),
        ]
        payload, mapping = build_english_check_payload(words)

        assert payload == "callback\npromise"
        assert len(mapping) == 2
        assert mapping[0].joined_offset == 0
        assert mapping[1].joined_offset == 9  # len("callback") + 1


# =============================================================================
# SECTION 7: Offset Remapping
# =============================================================================

class TestOffsetRemapping:
    """Tests for remap_english_matches function."""

    def test_remap_single_match(self):
        """Single match should be remapped correctly."""
        from corrector.match_filter import EnglishCheckMapping

        mapping = [EnglishCheckMapping("calback", 0, 10, 7)]

        en_matches = [{
            "offset": 0,
            "length": 7,
            "rule": {"id": "MORFOLOGIK_RULE_EN_US"},
            "message": "Possible spelling error",
        }]

        remapped = remap_english_matches(en_matches, mapping)

        assert len(remapped) == 1
        assert remapped[0]["offset"] == 10  # Remapped to original position
        assert remapped[0]["_source"] == "en-US"

    def test_remap_multiple_matches(self):
        """Multiple matches should be remapped correctly."""
        from corrector.match_filter import EnglishCheckMapping

        mapping = [
            EnglishCheckMapping("calback", 0, 10, 7),
            EnglishCheckMapping("promis", 8, 30, 6),
        ]

        en_matches = [
            {"offset": 0, "length": 7, "rule": {"id": "EN_RULE"}, "message": "1"},
            {"offset": 8, "length": 6, "rule": {"id": "EN_RULE"}, "message": "2"},
        ]

        remapped = remap_english_matches(en_matches, mapping)

        assert len(remapped) == 2
        assert remapped[0]["offset"] == 10
        assert remapped[1]["offset"] == 30


# =============================================================================
# SECTION 8: Merge and Sort
# =============================================================================

class TestMergeAndSort:
    """Tests for merge_and_sort_matches function."""

    def test_merge_empty(self):
        """Empty lists should return empty result."""
        result = merge_and_sort_matches([], [])
        assert result == []

    def test_merge_catalan_only(self):
        """Catalan-only matches should be returned as-is."""
        ca = [{"offset": 10, "message": "ca"}]
        result = merge_and_sort_matches(ca, [])
        assert len(result) == 1
        assert result[0]["message"] == "ca"

    def test_merge_sorted_by_offset(self):
        """Merged matches should be sorted by offset."""
        ca = [{"offset": 20, "message": "ca"}]
        en = [{"offset": 10, "message": "en"}]
        result = merge_and_sort_matches(ca, en)

        assert len(result) == 2
        assert result[0]["offset"] == 10
        assert result[1]["offset"] == 20


# =============================================================================
# SECTION 9: Integration with LanguageTool
# =============================================================================

class TestLanguageToolIntegration:
    """Integration tests running against live LanguageTool."""

    def test_lt_available(self, lt_available):
        """Verify LanguageTool is running."""
        if not lt_available:
            pytest.skip("LanguageTool not available on port 8011")
        assert lt_available

    def test_english_term_detected(self, lt_available):
        """English terms should be flagged by ca-ES."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "El callback es crida."
        matches = check_lt(text, "ca-ES")

        # ca-ES should flag "callback" as unknown
        spelling_matches = [
            m for m in matches
            if m.get("rule", {}).get("id") == CA_SPELLING_RULE
        ]
        flagged_words = [
            text[m["offset"]:m["offset"] + m["length"]]
            for m in spelling_matches
        ]
        assert "callback" in flagged_words

    def test_english_term_filtered(self, lt_available):
        """English terms should be filtered from ca-ES results."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "El callback es crida."
        matches = check_lt(text, "ca-ES")

        result = partition_matches(matches, text)

        # "callback" should be moved to english_words
        assert len(result.english_words) == 1
        assert result.english_words[0].word == "callback"

        # No Catalan spelling errors remain
        ca_spelling = [
            m for m in result.catalan_errors
            if m.get("rule", {}).get("id") == CA_SPELLING_RULE
        ]
        assert len(ca_spelling) == 0

    def test_en_us_spell_check(self, lt_available):
        """en-US should catch misspelled English terms."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # "calback" is a typo for "callback"
        matches = check_lt(
            "calback",
            "en-US",
            enabled_rules="MORFOLOGIK_RULE_EN_US",
            enabled_only=True,
        )

        assert len(matches) >= 1
        # Should suggest "callback"
        suggestions = []
        for m in matches:
            suggestions.extend([r["value"] for r in m.get("replacements", [])])
        assert "callback" in suggestions

    def test_correct_english_no_error(self, lt_available):
        """Correctly spelled English terms should not produce en-US errors."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        matches = check_lt(
            "callback",
            "en-US",
            enabled_rules="MORFOLOGIK_RULE_EN_US",
            enabled_only=True,
        )

        assert len(matches) == 0

    def test_full_pipeline_english_term(self, lt_available):
        """Full pipeline should handle English terms correctly."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "El callback retorna un promise."

        # Phase 1: Preprocess
        prep = preprocess(text)

        # Phase 1: ca-ES check
        ca_matches = check_lt(
            prep.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES",
        )
        ca_filtered = filter_matches_in_spans(ca_matches, prep.blanked_spans)

        # Phase 2: Partition
        result = partition_matches(ca_filtered, text)

        # Should detect "callback" and "promise" as English
        english_words = {ew.word for ew in result.english_words}
        assert "callback" in english_words
        assert "promise" in english_words

        # No Catalan spelling errors (only English terms)
        ca_spelling = [
            m for m in result.catalan_errors
            if m.get("rule", {}).get("id") == CA_SPELLING_RULE
        ]
        assert len(ca_spelling) == 0

    def test_full_pipeline_misspelled_english(self, lt_available):
        """Full pipeline should catch misspelled English terms."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "El calback retorna un promis."

        # Phase 1
        prep = preprocess(text)
        ca_matches = check_lt(
            prep.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES",
        )
        ca_filtered = filter_matches_in_spans(ca_matches, prep.blanked_spans)

        # Phase 2: Partition
        result = partition_matches(ca_filtered, text)

        # Should detect typos as likely English
        english_words = {ew.word for ew in result.english_words}
        assert "calback" in english_words
        assert "promis" in english_words

        # Check en-US
        if result.english_words:
            payload, mapping = build_english_check_payload(result.english_words)
            en_matches = check_lt(
                payload,
                "en-US",
                enabled_rules="MORFOLOGIK_RULE_EN_US",
                enabled_only=True,
            )
            remapped = remap_english_matches(en_matches, mapping)

            # Should have errors for the typos
            assert len(remapped) >= 2

    def test_ambiguous_word_passes_through(self, lt_available):
        """Ambiguous words (valid in both languages) should pass through."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        # "canal" is valid in both Catalan and English
        text = "El canal principal funciona."

        ca_matches = check_lt(text, "ca-ES")

        # ca-ES should NOT flag "canal" as spelling error (it's valid Catalan)
        spelling_matches = [
            m for m in ca_matches
            if m.get("rule", {}).get("id") == CA_SPELLING_RULE
        ]
        flagged_words = [
            text[m["offset"]:m["offset"] + m["length"]]
            for m in spelling_matches
        ]
        assert "canal" not in flagged_words

    def test_catalan_only_single_lt_call(self, lt_available):
        """Pure Catalan text should only need one LT call."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "Els bucles permeten repetir instruccions."

        # Phase 1
        prep = preprocess(text)
        ca_matches = check_lt(
            prep.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES",
        )
        ca_filtered = filter_matches_in_spans(ca_matches, prep.blanked_spans)

        # Phase 2
        result = partition_matches(ca_filtered, text)

        # No English words detected -> no en-US call needed
        assert len(result.english_words) == 0

    def test_offset_correctness(self, lt_available):
        """Offsets should be correct after remapping."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "Primer calback, després promis."
        #       0     7      15      24

        # Phase 1
        prep = preprocess(text)
        ca_matches = check_lt(
            prep.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES",
        )
        ca_filtered = filter_matches_in_spans(ca_matches, prep.blanked_spans)

        # Phase 2
        result = partition_matches(ca_filtered, text)
        payload, mapping = build_english_check_payload(result.english_words)

        if payload:
            en_matches = check_lt(
                payload,
                "en-US",
                enabled_rules="MORFOLOGIK_RULE_EN_US",
                enabled_only=True,
            )
            remapped = remap_english_matches(en_matches, mapping)

            # Check that offsets point to correct words
            for m in remapped:
                word = text[m["offset"]:m["offset"] + m["length"]]
                assert word in ["calback", "promis"], f"Wrong word at offset: {word}"

    def test_phase1_phase2_integration(self, lt_available):
        """Phase 1 (blanking) + Phase 2 (English) should work together."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = """Text correcte.

```javascript
const callback = () => {};
```

El callback retorna un promise."""

        # Phase 1
        prep = preprocess(text)

        # Code block should be blanked
        assert "const callback" not in prep.cleaned_text

        # ca-ES check
        ca_matches = check_lt(
            prep.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES",
        )
        ca_filtered = filter_matches_in_spans(ca_matches, prep.blanked_spans)

        # Phase 2
        result = partition_matches(ca_filtered, text)

        # Only prose "callback" and "promise" should be detected
        english_words = {ew.word for ew in result.english_words}
        assert "callback" in english_words
        assert "promise" in english_words

        # Should be exactly 2 (not including code block callback)
        assert len(result.english_words) == 2

    def test_debug_mode_shows_phase2_info(self, lt_available):
        """Debug mode should show Phase 2 information."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "El callback es crida."

        # Full pipeline with debug
        prep = preprocess(text, debug=True)
        ca_matches = check_lt(
            prep.cleaned_text,
            "ca-ES",
            disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES",
        )
        ca_filtered = filter_matches_in_spans(ca_matches, prep.blanked_spans)
        result = partition_matches(ca_filtered, text)

        # Debug info should be available
        assert len(result.english_words) == 1
        assert result.english_words[0].word == "callback"
        assert result.english_words[0].matched_term == "callback"


# =============================================================================
# SECTION 10: Edge Cases
# =============================================================================

class TestEdgeCases:
    """Edge case tests."""

    def test_empty_text(self):
        """Empty text should work."""
        result = partition_matches([], "")
        assert len(result.catalan_errors) == 0
        assert len(result.english_words) == 0

    def test_no_spelling_errors(self):
        """Text with no spelling errors should pass through."""
        matches = [
            {"offset": 0, "length": 3, "rule": {"id": "GRAMMAR_RULE"}, "message": "g"},
        ]
        result = partition_matches(matches, "abc")
        assert len(result.catalan_errors) == 1
        assert len(result.english_words) == 0

    def test_english_plural(self, lt_available):
        """English plurals should be detected."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "Els callbacks es criden."

        ca_matches = check_lt(text, "ca-ES")
        result = partition_matches(ca_matches, text)

        # "callbacks" should be detected as English (plural of callback)
        english_words = {ew.word for ew in result.english_words}
        assert "callbacks" in english_words

    def test_mixed_case_english(self, lt_available):
        """Mixed case English terms should be detected."""
        if not lt_available:
            pytest.skip("LanguageTool not available")

        text = "El Callback es crida."

        ca_matches = check_lt(text, "ca-ES")
        result = partition_matches(ca_matches, text)

        # "Callback" (capitalized) should be detected
        english_words = {ew.word for ew in result.english_words}
        assert "Callback" in english_words


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
