# Phase 2: English Term Detection & Dual-Language Routing (REVISED)

## Goal

After Phase 1 blanks code blocks and inline code, the remaining text is Catalan prose that may contain bare English technical terms. This phase detects those terms, checks them for English spelling, and filters out the false Catalan spelling errors they would otherwise generate.

## Critical Change from Previous Plan: Post-Filter Instead of `ignoredWords`

The previous plan relied on LanguageTool's `ignoredWords` per-request parameter. **This parameter may not exist** in the standard `/v2/check` API. The personal dictionary (`/v2/words/add`) is server-side and persistent — unsuitable for per-request use.

**Revised approach: let LanguageTool flag everything, then post-filter.**

The algorithm becomes:

1. Send cleaned text to ca-ES — **let it flag English terms as spelling errors**
2. Separately detect which words are English terms
3. Remove ca-ES matches where the flagged word is a known English term
4. Send those English terms to en-US for proper spell-checking
5. Merge surviving ca-ES matches + en-US matches

This is:
- **API-independent** — works with any LanguageTool version
- **Stateless** — no persistent dictionary to manage
- **Simpler** — no need to verify parameter names
- **Actually more robust** — we see ALL LT output and decide what to keep

```
Input (after Phase 1 blanking)
  │
  ▼
LanguageTool ca-ES (full text, no special params)
  │  Returns all matches including English-word spelling errors
  │
  ▼
detect_english_terms(text)
  │  Returns set of (offset, length, word) for English terms
  │
  ▼
Partition ca-ES matches:
  ├── Match flags a known English term? → REMOVE from ca results
  │                                        → ADD word to en-US check batch
  └── Match flags a Catalan word?       → KEEP (real Catalan error)
  │
  ▼
LanguageTool en-US (collected English terms, spelling only)
  │
  ▼
Merge: surviving ca-ES matches + en-US matches (with remapped offsets)
```

### Why this ordering is better

In the previous plan, English detection had to run BEFORE the LT call. Now it can run in parallel — the ca-ES call and the English detection are independent. And we don't need to guess whether a word is English before seeing LT's opinion; we cross-reference after the fact.

## Critical Change: Catalan Lexicon Instead of lingua for Single Words

The previous plan used lingua-py as a fallback for single words not in the English dictionary. lingua is unreliable for isolated words — "port", "sort", "canal" are ambiguous between Catalan and English.

**Revised approach: Catalan spell-checker as the arbiter.**

```
Word not in English dictionary?
  │
  ├── Contains Catalan-specific chars (ç, à, è, ò, í, ï, ü, é, l·l)?
  │     → Definitely Catalan → skip
  │
  ├── Check against Catalan hunspell dictionary
  │     ├── Valid Catalan word → Catalan → skip
  │     └── Not a valid Catalan word → likely English → add to English terms
  │
  └── Not valid in either language → unknown → leave for LT to flag
```

**Why this works better:** hunspell/aspell have comprehensive Catalan dictionaries. If "callback" is not in the Catalan dictionary but IS in the English dictionary, it's English. If "canal" IS in the Catalan dictionary, it's Catalan — even though it also exists in English. This resolves the ambiguity that lingua can't handle.

**Implementation:** Use `pyspellchecker` with Catalan dictionary, or shell out to `hunspell -d ca_ES`. The hunspell approach is simplest since the Docker environment likely has hunspell available.

However — there is a simpler alternative that avoids adding a Catalan spell-checker dependency:

**Shortcut: cross-reference with LanguageTool's own output.** If LT ca-ES flags a word with the `MORFOLOGIK_RULE_CA_ES` rule (Catalan spelling), that word is NOT in LT's Catalan dictionary. If it IS in our English dictionary → it's an English term. If it's NOT in our English dictionary either → it's a genuine typo (in some unknown language).

This means we don't even need a separate Catalan lexicon check — **LanguageTool itself tells us which words it doesn't recognize as Catalan.**

```
For each ca-ES match with rule == MORFOLOGIK_RULE_CA_ES:
  │
  ├── Flagged word is in English dictionary?
  │     → English term → remove from ca results, add to en-US batch
  │
  └── Flagged word is NOT in English dictionary?
        → Real spelling error → keep in ca results
```

This is elegant: we only need the English dictionary, and LT does the Catalan-side work for us.

## Architecture (Revised)

```
Input (after Phase 1 blanking)
  │
  ├──────────────────────────────────┐
  ▼                                  ▼
LanguageTool ca-ES                load_english_dictionary()
  │                                  │
  ▼                                  ▼
ca_matches                        english_words: set[str]
  │                                  │
  └──────────┬───────────────────────┘
             ▼
  Partition ca_matches:
    For each match where rule == MORFOLOGIK_RULE_CA_ES:
      flagged_word = text[match.offset : match.offset + match.length].lower()
      if flagged_word in english_words:
        → move to en_batch
      else:
        → keep as ca_error
  │
  ├── ca_errors (real Catalan issues)
  │
  ├── en_batch (English words to spell-check)
  │     ▼
  │   LanguageTool en-US (spelling only)
  │     ▼
  │   en_errors (misspelled English terms)
  │
  ▼
Merge ca_errors + en_errors (with original offsets)
```

Note: the en-US call only happens if there are English words to check. If the text is pure Catalan, only one LT call is made.

## Preconditions

- Phase 1 complete and tested
- LanguageTool Docker running on `localhost:8010`
- Test materials with Catalan prose containing English technical terms

## Implementation Steps

### Step 1: Create `terms_en.txt`

Same as previous plan — a curated list of English technical terms, one per line, lowercase. This is the dictionary used to identify English words.

**File:** `terms_en.txt`

Start with ~200 common programming terms (same list as previous plan). **Key additions to handle ambiguous words:**

The dictionary should NOT include words that are valid in both Catalan and English unless they are overwhelmingly used as English in your teaching context. Ambiguous words to EXCLUDE from the dictionary:

```
# DO NOT include these — valid Catalan words
# canal, error, variable, local, normal, simple, port, global,
# digital, fatal, formal, general, principal, natural, visual,
# constant, element, equivalent, final, lateral, literal,
# material, minimal, nominal, optimal, original, potential,
# terminal, total, tropical, universal, virtual, vital
```

If LT flags one of these as a Catalan spelling error, something else is wrong (they're valid Catalan). If LT doesn't flag them, they pass through correctly as Catalan. The system handles them naturally.

### Step 2: Create `english_detector.py`

A simpler module than previously planned — no lingua, no Catalan lexicon.

**File:** `english_detector.py`

```python
_dictionary: set[str] | None = None

def load_dictionary(path: str = "terms_en.txt") -> set[str]:
    """Load English terms, cache in module-level variable."""
    global _dictionary
    if _dictionary is None:
        with open(path) as f:
            _dictionary = {
                line.strip().lower()
                for line in f
                if line.strip() and not line.startswith("#")
            }
    return _dictionary

def is_english_term(word: str, dictionary: set[str]) -> bool:
    """Check if a word is a known English technical term."""
    return word.lower() in dictionary
```

That's it. The heavy lifting moved to the post-filter logic.

### Step 3: Create `match_filter.py`

The core of the revised Phase 2 — partitioning LT matches.

**File:** `match_filter.py`

**Data structures:**

```python
@dataclass
class FilterResult:
    catalan_errors: list[dict]   # real Catalan errors to show to user
    english_words: list[dict]    # words to check in en-US
    # Each english_word dict: {word, offset, length} from original text
```

**Functions:**

```
partition_matches(
    matches: list[dict],
    original_text: str,
    english_dictionary: set[str]
) -> FilterResult
```

- For each LT match:
  - If rule is `MORFOLOGIK_RULE_CA_ES` (spelling):
    - Extract the flagged word from original text using offset + length
    - If `is_english_term(word, dictionary)` → move to `english_words`
    - Else → keep in `catalan_errors`
  - If rule is anything else (grammar, style, punctuation):
    - Keep in `catalan_errors`
- Returns `FilterResult`

```
build_english_check_payload(
    english_words: list[dict]
) -> tuple[str, list[dict]]
```

- Joins English words with `\n` separator (one word per line)
  - Using `\n` instead of space ensures LT treats each word independently
- Returns the joined string AND the mapping list for offset remapping
- Each entry in mapping: `{word, joined_offset, original_offset, length}`

```
remap_english_matches(
    en_matches: list[dict],
    mapping: list[dict]
) -> list[dict]
```

- Takes LT en-US matches (offsets relative to joined string)
- For each match, finds the corresponding word in the mapping
- Replaces offset with `original_offset`
- Returns matches with original-document positions

### Step 4: Update `server.py` — extend `corregir_text_mixt`

**Revised flow:**

```python
async def corregir_text_mixt(text, variant, picky, debug, format_json):
    # Phase 1: blank code
    prep = preprocess(text, debug)

    # Phase 1 LT call
    ca_raw_matches = await call_languagetool(
        prep.cleaned_text,
        lang=f"ca-{variant_code}",
        disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
    )

    # Phase 1 post-filter: remove matches inside blanked spans
    ca_matches = filter_blanking_artifacts(ca_raw_matches, prep.blanked_spans)

    # Phase 2: partition spelling errors
    dictionary = load_dictionary()
    filter_result = partition_matches(ca_matches, prep.original_text, dictionary)

    # Phase 2 en-US call (only if there are English words to check)
    en_matches = []
    if filter_result.english_words:
        payload, mapping = build_english_check_payload(filter_result.english_words)
        en_raw = await call_languagetool(
            payload,
            lang="en-US",
            enabled_rules="MORFOLOGIK_RULE_EN_US",
            enabled_only=True
        )
        en_matches = remap_english_matches(en_raw, mapping)

    # Merge and sort
    all_matches = filter_result.catalan_errors + en_matches
    all_matches.sort(key=lambda m: m["offset"])

    return format_response(all_matches, text, debug, prep)
```

**Key properties:**
- **Minimum LT calls:** 1 if no English terms, 2 if English terms found
- **No reliance on `ignoredWords`** — standard API only
- **No lingua dependency** — English dictionary + LT's own Catalan dictionary
- **Correct offsets** throughout — Phase 1 blanking preserves them, Phase 2 remaps en-US results

### Step 5: Write `test_phase2.py`

**Test cases:**

| Test | Input | Expected |
|------|-------|----------|
| Known English term | `"El callback es crida."` | `callback` flagged by ca-ES as spelling error → recognized as English → removed from ca results, no en-US error |
| Misspelled English term | `"El calback es crida."` | `calback` flagged by ca-ES → recognized as close to `callback`? → NOT in dictionary as-is → stays as ca error. **BUT SEE EDGE CASE BELOW** |
| Multiple English terms | `"El callback retorna un promise."` | Both removed from ca-ES spelling errors, both pass en-US check |
| Misspelled English + correct English | `"El calback retorna un promise."` | `promise` handled correctly. `calback` is the tricky one — see edge cases. |
| Catalan-only text | `"Els bucles permeten repetir."` | No English terms detected, single LT call, normal results |
| Ambiguous word (valid in both) | `"El canal principal funciona."` | `canal` IS a valid Catalan word → LT does NOT flag it → passes through correctly |
| Pure English sentence in Catalan text | `"El mètode retorna true or false."` | `true`, `or`, `false` — `true`/`false` in dictionary → removed. `or` is tricky — see edge cases |
| Offset correctness | `"Primer callback, després promise."` | en-US errors (if any) point to correct positions |
| No en-US call when unnecessary | `"Text completament en català correcte."` | Only 1 LT call made (ca-ES), no en-US call |
| Debug mode | Mixed text | Shows partition: which matches were moved to en-US batch |
| Performance | Large document | Max 2 LT calls, completes reasonably |
| Phase 1+2 integration | Full Markdown with code + prose + English terms | Code blanked (Phase 1), English terms handled (Phase 2), only real errors remain |

### Step 6: Edge Case Analysis

**Edge case: Misspelled English terms**

If the user writes `calback` (typo for `callback`):
- LT ca-ES flags it as `MORFOLOGIK_RULE_CA_ES`
- `is_english_term("calback")` → `False` (not in dictionary)
- It stays as a Catalan error with Catalan suggestions (wrong language suggestions!)

This is a real gap. The user wrote English but misspelled it; the system treats it as misspelled Catalan.

**Mitigation options (choose one for Phase 2, revisit others later):**

1. **Fuzzy matching against English dictionary:** if the flagged word is within edit distance 1–2 of an English term, treat it as misspelled English. Libraries: `rapidfuzz`, `thefuzz`, or simple Levenshtein.
   - Pro: catches `calback`→`callback`, `promis`→`promise`
   - Con: might catch Catalan words that happen to be close to English words
   - **Recommended for Phase 2** — edit distance 1 only, to minimize false positives

2. **Check LT's own suggestions:** if LT ca-ES suggests a word that's in our English dictionary, the original was probably English.
   - Pro: clever, uses LT's fuzzy matching
   - Con: LT's Catalan suggestions may not include English words

3. **Defer to the user:** report it as a Catalan error. If the user sees "calback: suggeriment → canal, calc..." they'll know it's wrong. Not ideal but functional.

**Implementation of option 1 (fuzzy match):**

```python
def is_likely_english_term(
    word: str,
    dictionary: set[str],
    max_distance: int = 1
) -> str | None:
    """Return the closest English term if within edit distance, else None."""
    word_lower = word.lower()
    # Exact match first
    if word_lower in dictionary:
        return word_lower
    # Fuzzy match (only for words >= 5 chars to avoid false positives)
    if len(word_lower) >= 5:
        for term in dictionary:
            if abs(len(term) - len(word_lower)) <= max_distance:
                if levenshtein(word_lower, term) <= max_distance:
                    return term
    return None
```

Note: iterating the full dictionary for each word is O(n). For ~200 terms this is fast. If the dictionary grows large, use a BK-tree or `rapidfuzz.process.extractOne`.

**Edge case: Short English words**

Words like `or`, `if`, `in`, `do`, `as`, `is` are English keywords but also common in Catalan/shared. These should NOT be in the English dictionary. If LT ca-ES doesn't flag them (they're valid Catalan), they pass through fine. If it does flag them, they're too short for reliable attribution anyway.

**Rule: minimum word length for English detection = 4 characters.**

**Edge case: English plurals**

`callbacks`, `promises`, `containers` — not in the dictionary which stores base forms. Options:
- Add common plurals to the dictionary
- Strip trailing `s` or `es` before dictionary lookup (crude stemming)
- Use fuzzy matching (edit distance 1 catches `callbacks`→`callback`)

The fuzzy matching already handles this. Adding `-s` stripping as a specific check is cheap insurance:

```python
def normalize_for_lookup(word: str) -> list[str]:
    """Generate lookup variants."""
    w = word.lower()
    variants = [w]
    if w.endswith("ies"):
        variants.append(w[:-3] + "y")  # dependencies → dependency
    if w.endswith("es"):
        variants.append(w[:-2])        # promises → promis... not great
    if w.endswith("s"):
        variants.append(w[:-1])        # callbacks → callback
    if w.endswith("ing"):
        variants.append(w[:-3])        # debugging → debug
        variants.append(w[:-3] + "e")  # caching → cache
    if w.endswith("ed"):
        variants.append(w[:-2])        # deployed → deploy
        variants.append(w[:-1])        # configured → configur... not great
    return variants
```

Combine with fuzzy matching for best coverage.

### Step 7: Refine `terms_en.txt`

After testing, update the dictionary:
- **Add** terms that appeared in your materials and weren't caught
- **Remove** terms that caused false positives (if any)
- **Never add** words shorter than 4 characters
- **Never add** words that are also valid Catalan (`canal`, `error`, `variable`, etc.)

## Files Changed / Created

| File | Action |
|------|--------|
| `terms_en.txt` | **New** — English technical term dictionary |
| `english_detector.py` | **New** — dictionary loading + exact/fuzzy lookup |
| `match_filter.py` | **New** — match partitioning + en-US payload building + offset remapping |
| `server.py` | **Modified** — Phase 2 logic added to `corregir_text_mixt` |
| `test_phase2.py` | **New** — tests |

## Done When

- [ ] ca-ES matches on English terms are correctly filtered out
- [ ] Filtered English terms are spell-checked via en-US
- [ ] Misspelled English terms caught by fuzzy matching (edit distance 1)
- [ ] English plurals and inflections handled via normalization
- [ ] Ambiguous words (valid in both languages) pass through correctly
- [ ] Only 1 LT call when no English terms present, 2 when present
- [ ] No dependency on `ignoredWords` API parameter
- [ ] No dependency on lingua-py (removed from requirements)
- [ ] Debug mode shows match partition decisions
- [ ] Minimum word length of 4 characters for English detection
- [ ] Phase 1 behavior unchanged (no regression)
- [ ] Manual validation on real teaching documents
