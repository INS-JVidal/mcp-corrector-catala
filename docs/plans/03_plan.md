# Phase 3: Comment Extraction & Checking from Code Blocks (REVISED)

## Goal

Phase 1 blanks entire code blocks. But comments inside code are natural language that should be grammar- and spell-checked. This phase extracts comment lines, detects their language (Catalan or English), and routes them to the appropriate LanguageTool check — reusing Phase 2's post-filter approach for consistency.

## Critical Change: String-Aware Comment Extraction

The previous plan used simple regex to find comment markers (`//`, `#`). In web development teaching materials, strings frequently contain these characters:

```javascript
const url = "https://example.com";   // ← the // in the URL is NOT a comment
const path = "C:\\Users\\#temp";      // ← the # in the string is NOT a comment
const regex = /^#[a-z]+/;            // ← the # in the regex is NOT a comment
```

**Simple regex would incorrectly extract `//example.com` and `#temp` as comments.**

This is not a rare edge case — it's common in programming courses. A mini state-machine parser is needed.

### String-Aware Parsing Strategy

Instead of regex, use a **character-by-character scanner** that tracks string context:

```
State machine states:
  NORMAL      → scanning code
  IN_STRING   → inside "..." or '...' or `...` (skip comment markers)
  IN_COMMENT  → inside // or # (extract until end of line)
  IN_BLOCK_COMMENT → inside /* ... */ (extract until */)
```

```python
def extract_comments_from_code(code: str, lang: str) -> list[CommentSegment]:
    i = 0
    state = NORMAL
    comments = []
    
    while i < len(code):
        if state == NORMAL:
            # Check for string start
            if code[i] in ('"', "'", '`'):
                state = IN_STRING
                string_char = code[i]
            # Check for comment start (language-specific)
            elif code[i:i+2] == '//' and lang in JS_FAMILY:
                state = IN_COMMENT
                comment_start = i + 2  # after the marker
            elif code[i] == '#' and lang in HASH_FAMILY:
                # But NOT shebang: #!
                if i + 1 < len(code) and code[i+1] == '!':
                    skip to end of line
                else:
                    state = IN_COMMENT
                    comment_start = i + 1
            elif code[i:i+2] == '/*':
                state = IN_BLOCK_COMMENT
                comment_start = i + 2
            elif code[i:i+4] == '<!--':
                state = IN_BLOCK_COMMENT
                comment_start = i + 4
                block_end_marker = '-->'
                
        elif state == IN_STRING:
            if code[i] == '\\':
                i += 1  # skip escaped character
            elif code[i] == string_char:
                state = NORMAL
                
        elif state == IN_COMMENT:
            if code[i] == '\n':
                comment_text = code[comment_start:i].strip()
                if comment_text:  # skip empty comments
                    comments.append(CommentSegment(...))
                state = NORMAL
                
        elif state == IN_BLOCK_COMMENT:
            if code[i:i+2] == '*/' or code[i:i+3] == '-->':
                comment_text = code[comment_start:i].strip()
                ...
                state = NORMAL
        
        i += 1
    
    return comments
```

This is more code than regex, but it's **correct** for real-world teaching materials.

### Docstrings: Special Case

Python docstrings (`"""..."""`) look like strings to the state machine. They ARE strings syntactically, but contain natural language semantically. Detection heuristic:

- A triple-quoted string that appears as the first statement in a function/class/module is a docstring
- Simplified: any triple-quoted string on its own line (not part of an assignment) is treated as a comment

```python
# This IS a docstring (own line, after def):
def process():
    """Processa els elements de la llista."""
    pass

# This is NOT (it's a string assignment):
description = """Some multiline text"""
```

The simplest reliable approach: extract ALL triple-quoted strings as potential comments. If the string is an assignment (`= """..."""`), skip it. Otherwise, treat it as a docstring/comment.

## Preconditions

- Phase 1 (span-based blanking) and Phase 2 (post-filter dual routing) complete and tested
- `lingua-py` installed: `pip install lingua-language-detector`
  - Note: lingua IS used in Phase 3 (for comment lines, which are multi-word) even though it was removed from Phase 2 (where it was unreliable for single words). Comment lines are phrases/sentences — enough signal for lingua.
- LanguageTool Docker running on `localhost:8010`

## Architecture (Revised)

```
Input text
  │
  ▼
Phase 1a (MODIFIED): Find code blocks
  │  ├── Parse each block with string-aware scanner
  │  ├── Extract comments → list[CommentSegment]
  │  └── Blank entire code block (as before)
  │
  ▼
Phase 1b: Blank inline code (unchanged)
  │
  ▼
Phase 2: Post-filter ca-ES matches, route English terms to en-US (unchanged)
  │
  ▼
Phase 3: Process comment segments
  │  ├── Strip annotations (TODO:, FIXME:, NOTE:, HACK:, XXX:)
  │  ├── Detect language per comment line
  │  │     ├── Catalan-char shortcut → ca-ES
  │  │     ├── lingua-py (confidence ≥ 0.25) → detected language
  │  │     └── Below threshold → default ca-ES
  │  │
  │  ├── Catalan comments → LT ca-ES → post-filter with Phase 2 logic
  │  └── English comments → LT en-US (full grammar + spelling)
  │
  ▼
Merge all matches from all sources, sort by offset
```

### Comments Also Get Phase 2 Treatment

A Catalan comment might contain English terms: `# Recorrem el callback per validar`. When this comment is checked with ca-ES, `callback` will be flagged as a spelling error. We reuse Phase 2's partition logic (dictionary lookup → filter → en-US route) on comment matches too. No special code needed — just feed comment matches through the same `partition_matches()` function.

## Implementation Steps

### Step 1: Create `comment_extractor.py`

**File:** `comment_extractor.py`

**Data structures:**

```python
@dataclass
class CommentSegment:
    text: str                # comment text WITHOUT marker
    original_offset: int     # position of text in the ORIGINAL document
    length: int              # character length of text
    marker: str              # "//", "#", "/*", "<!--", '"""'
    lang: str | None = None  # populated after detection: "ca-ES" or "en-US"
    detection_method: str | None = None  # "catalan_chars", "lingua", "default"

# Language families for comment syntax
JS_FAMILY = {"javascript", "typescript", "java", "c", "cpp", "csharp",
             "rust", "go", "swift", "kotlin", "scala", "php"}
HASH_FAMILY = {"python", "ruby", "bash", "shell", "sh", "yaml", "yml",
               "r", "perl", "powershell", "toml"}
SQL_FAMILY = {"sql", "plsql", "tsql"}

ANNOTATION_PATTERN = re.compile(
    r'^(TODO|FIXME|NOTE|HACK|XXX|CHANGED|BUG|OPTIMIZE|WARNING)\s*:?\s*',
    re.IGNORECASE
)
```

**Functions:**

```
detect_code_language(fence_line: str) -> str | None
```

- Extracts language identifier from fence: `` ```python `` → `"python"`, `` ```js `` → `"javascript"`
- Normalizes aliases: `js`→`javascript`, `ts`→`typescript`, `sh`→`bash`, `py`→`python`
- Returns `None` if no language specified

```
extract_comments_from_code(
    code: str,
    code_lang: str | None,
    block_offset: int
) -> list[CommentSegment]
```

- **String-aware state machine parser** (as described above)
- `block_offset`: where the code block starts in the original document, used to calculate `original_offset` for each comment
- For unknown language (`None`): support both `//` and `#` comment styles
- For multi-line comments and docstrings: split into individual lines, each becomes its own segment
- Skip empty comments (only whitespace after marker)
- Skip shebangs (`#!`)
- Strip `ANNOTATION_PATTERN` from beginning of comment text before language detection (but keep the annotation in the returned text for LT checking — "TODO fix the bug" should check "fix the bug" for language detection, but LT should see the full text)

```
classify_comment_language(
    segment: CommentSegment,
    lingua_detector
) -> CommentSegment
```

- **Layer 1:** Catalan-specific characters → `ca-ES`, method `"catalan_chars"`
- **Layer 2:** Very short text (< 3 words after annotation stripping) → default `ca-ES`, method `"default_short"`
- **Layer 3:** lingua-py detection with confidence threshold 0.25
  - Above threshold → detected language, method `"lingua"`
  - Below threshold → default `ca-ES`, method `"default_low_confidence"`
- Returns segment with `lang` and `detection_method` populated

```
classify_all_comments(
    segments: list[CommentSegment],
    lingua_detector
) -> list[CommentSegment]
```

- Batch wrapper: applies `classify_comment_language` to each segment
- Returns classified segments

### Step 2: Update `preprocessor.py`

**Modify Phase 1a** — replace `find_code_block_spans` with:

```
extract_and_blank_code_blocks(text: str) -> tuple[list[Span], list[CommentSegment]]
```

- Finds all code blocks (same pattern matching as Phase 1)
- For each code block:
  1. Detect code language from fence line
  2. Extract comments using string-aware parser
  3. Record the code block as a Span (for blanking)
- Returns both the spans (for blanking) AND the comment segments (for Phase 3 checking)

**Update `PreprocessResult`:**

```python
@dataclass
class PreprocessResult:
    cleaned_text: str
    original_text: str
    blanked_spans: list[Span]              # Phase 1
    comment_segments: list[CommentSegment]  # NEW — Phase 3
```

**Update `preprocess()`:**

```python
def preprocess(text: str, debug: bool = False) -> PreprocessResult:
    # Phase 1a: extract comments, then blank code blocks
    code_spans, comments = extract_and_blank_code_blocks(text)
    
    # Phase 1b: blank inline code (unchanged)
    inline_spans = find_inline_code_spans(text, code_spans)
    
    # Merge and blank
    all_spans = merge_spans(code_spans + inline_spans)
    cleaned = blank_spans(text, all_spans)
    
    return PreprocessResult(
        cleaned_text=cleaned,
        original_text=text,
        blanked_spans=all_spans,
        comment_segments=comments,
    )
```

### Step 3: Create `comment_checker.py`

Orchestrates comment checking — builds batches, calls LT, remaps offsets.

**File:** `comment_checker.py`

```
build_comment_batch(
    segments: list[CommentSegment],
    lang: str
) -> tuple[str, list[CommentSegment]] | None
```

- Filters segments by language
- Joins their text with `\n\n` separator (prevents cross-sentence grammar rules)
- Returns joined text + filtered segments for offset remapping
- Returns `None` if no segments match the language

```
remap_comment_matches(
    matches: list[dict],
    segments: list[CommentSegment],
    joined_text: str
) -> list[dict]
```

- Maps LT match offsets from the joined string back to original document positions
- For each match: find which segment it falls in (based on cumulative position in joined string), then compute `segment.original_offset + (match_offset - segment_start_in_joined)`

```
async def check_comments(
    segments: list[CommentSegment],
    english_dictionary: set[str],
    call_languagetool  # async callable
) -> list[dict]
```

- Build ca-ES batch from Catalan comments
- Build en-US batch from English comments
- Call LT for each batch (parallel with `asyncio.gather`)
- For ca-ES comment results: apply Phase 2's `partition_matches()` to handle English terms inside Catalan comments
- Remap all match offsets
- Return merged list

### Step 4: Update `server.py` — final `corregir_text_mixt`

**Complete flow:**

```python
async def corregir_text_mixt(text, variant, picky, debug, format_json):
    # Preprocessing (Phase 1 + comment extraction)
    prep = preprocess(text, debug)
    dictionary = load_dictionary()
    
    # Initialize lingua detector (once, cached)
    lingua_detector = get_lingua_detector()
    
    # Phase 3 prep: classify comment languages
    classified_comments = classify_all_comments(
        prep.comment_segments, lingua_detector
    )
    
    # === LT CALLS (parallel where possible) ===
    
    # Call 1: ca-ES on prose
    ca_prose_task = call_languagetool(
        prep.cleaned_text, lang=f"ca-{variant}",
        disabled_rules="WHITESPACE_RULE,CONSECUTIVE_SPACES"
    )
    
    # Call 2: ca-ES on Catalan comments
    ca_comment_batch = build_comment_batch(classified_comments, "ca-ES")
    ca_comment_task = (
        call_languagetool(ca_comment_batch[0], lang=f"ca-{variant}")
        if ca_comment_batch else async_noop()
    )
    
    # Call 3: en-US on English comments
    en_comment_batch = build_comment_batch(classified_comments, "en-US")
    en_comment_task = (
        call_languagetool(en_comment_batch[0], lang="en-US")
        if en_comment_batch else async_noop()
    )
    
    # Execute in parallel
    ca_prose_raw, ca_comment_raw, en_comment_raw = await asyncio.gather(
        ca_prose_task, ca_comment_task, en_comment_task
    )
    
    # === POST-PROCESSING ===
    
    # Phase 1 filter: remove matches inside blanked spans
    ca_prose_matches = filter_blanking_artifacts(ca_prose_raw, prep.blanked_spans)
    
    # Phase 2 filter: partition English terms from prose
    prose_partition = partition_matches(ca_prose_matches, prep.original_text, dictionary)
    
    # Phase 2 en-US call for English terms in prose (if any)
    en_term_matches = []
    if prose_partition.english_words:
        payload, mapping = build_english_check_payload(prose_partition.english_words)
        en_term_raw = await call_languagetool(
            payload, lang="en-US",
            enabled_rules="MORFOLOGIK_RULE_EN_US", enabled_only=True
        )
        en_term_matches = remap_english_matches(en_term_raw, mapping)
    
    # Phase 2 filter on Catalan comments (they may contain English terms too)
    ca_comment_matches = []
    if ca_comment_batch:
        ca_comment_remapped = remap_comment_matches(
            ca_comment_raw, ca_comment_batch[1], ca_comment_batch[0]
        )
        comment_partition = partition_matches(
            ca_comment_remapped, prep.original_text, dictionary
        )
        ca_comment_matches = comment_partition.catalan_errors
        # English terms found in Catalan comments → check en-US
        if comment_partition.english_words:
            payload, mapping = build_english_check_payload(comment_partition.english_words)
            en_in_comments = await call_languagetool(
                payload, lang="en-US",
                enabled_rules="MORFOLOGIK_RULE_EN_US", enabled_only=True
            )
            en_term_matches += remap_english_matches(en_in_comments, mapping)
    
    # English comments: remap offsets
    en_comment_matches = []
    if en_comment_batch:
        en_comment_matches = remap_comment_matches(
            en_comment_raw, en_comment_batch[1], en_comment_batch[0]
        )
    
    # === MERGE ALL ===
    all_matches = (
        prose_partition.catalan_errors +
        en_term_matches +
        ca_comment_matches +
        en_comment_matches
    )
    all_matches.sort(key=lambda m: m["offset"])
    
    return format_response(all_matches, text, debug, prep, classified_comments)
```

**LT call count analysis:**

| Scenario | Calls |
|----------|-------|
| Pure Catalan prose, no code | 1 |
| Catalan prose + English terms, no code | 2 |
| Prose + code with Catalan comments | 2 |
| Prose + code with English comments | 2 |
| Prose + code with both language comments | 3 |
| Prose with English terms + code with both language comments + English terms in Catalan comments | 5 (worst case) |

With `asyncio.gather`, the first 3 calls run in parallel. The post-partition en-US calls are sequential but only fire when needed and are fast (short text).

### Step 5: Initialize lingua detector properly

Create a module-level cached detector:

```python
# In a new file or at top of comment_extractor.py
import lingua

_detector = None

def get_lingua_detector():
    global _detector
    if _detector is None:
        _detector = (
            lingua.LanguageDetectorBuilder
            .from_languages(lingua.Language.CATALAN, lingua.Language.ENGLISH)
            .with_minimum_relative_distance(0.25)
            .build()
        )
    return _detector
```

Only built once, reused across all requests.

### Step 6: Write `test_phase3.py`

| Test | Input | Expected |
|------|-------|----------|
| Python comment, Catalan | `` ```python\n# Recorrem l'array\nfor x in arr:\n    pass\n``` `` | Extracted, checked as ca-ES |
| Python comment, English | `` ```python\n# Iterate over the array\nfor x in arr:\n    pass\n``` `` | Extracted, checked as en-US |
| **String with // (CRITICAL)** | `` ```js\nconst url = "https://example.com";\n``` `` | `//example.com` NOT extracted as comment |
| **String with # (CRITICAL)** | `` ```python\npath = "/tmp/#backup"\n``` `` | `#backup` NOT extracted as comment |
| JS comment after string | `` ```js\nconst url = "https://x.com"; // la URL\n``` `` | Only `la URL` extracted, not the URL |
| Mixed language comments | `` ```python\n# Recorrem els elements\n# Returns the result\n``` `` | First → ca-ES, second → en-US |
| Catalan chars shortcut | `# La funció calcula l'àrea` | ca-ES without calling lingua |
| Short comment | `# valor` | Defaults to ca-ES |
| Docstring | `` ```python\ndef f():\n    """Retorna l'element."""\n    pass\n``` `` | Extracted and checked as ca-ES |
| Shebang skipped | `` ```bash\n#!/bin/bash\n# Script principal\necho "hola"\n``` `` | Shebang ignored, `Script principal` extracted |
| TODO annotation | `# TODO: implementar validació` | `implementar validació` used for language detection (→ ca-ES), full text checked |
| Multi-line comment | `` ```js\n/* Això és\n   un comentari\n   llarg */\ncode();\n``` `` | Each line extracted separately, all ca-ES |
| HTML comment | `` ```html\n<!-- Capçalera principal -->\n<h1>Hola</h1>\n``` `` | `Capçalera principal` extracted, ca-ES |
| English term in Catalan comment | `# Recorrem el callback` | Checked as ca-ES, `callback` handled by Phase 2 post-filter |
| Typo in Catalan comment | `# Recoerem l'array` | ca-ES flags `Recoerem` |
| Typo in English comment | `# Retunrs the value` | en-US flags `Retunrs` |
| Code block with no comments | `` ```js\nconsole.log('hello')\n``` `` | No comments extracted |
| Comment offset correctness | Full document with code block at known position | Errors point to correct offset in original document |
| Unknown code language | `` ```\n// a comment\n# also a comment\n``` `` | Both comment styles recognized |
| **Regex literal (edge case)** | `` ```js\nconst re = /^#[a-z]/; // match hash\n``` `` | `#[a-z]` not extracted, `match hash` extracted |
| Regression: prose still works | Full document with all cases | Phase 1 + 2 behavior unchanged |
| Debug mode | Mixed document | Shows each comment, language, detection method |

### Step 7: Manual Validation

Run against 3-5 real teaching documents containing code blocks with comments. Specifically verify:

1. **No false comment extraction from strings** — check every URL, file path, and regex in your code examples
2. Language detection accuracy — especially short comments and comments with mixed-language terms
3. Offset correctness for comment errors
4. Integration: prose errors + comment errors + English term handling all work together
5. Performance: typical document completes within acceptable time (~3-5s)

## Edge Cases to Watch

- **Template literals (JS):** `` `hello ${name}` `` — the backtick confuses the string state machine. The state machine needs to handle template literals specially: `` ` `` opens a template, `${` pauses it for an expression, `}` resumes it, `` ` `` closes it. For Phase 3 MVP, this is acceptable to skip — template literals rarely contain comment markers.

- **Raw strings (Python):** `r"path\to\file"` — the `\` is not an escape character in raw strings. The scanner should check for `r"` or `r'` prefix. For MVP: treat `\` as escape always; a `\\` in a raw string becomes two skipped characters, which still works correctly.

- **Regex literals (JS):** `/pattern/flags` — these can contain `//` or `#`. Full regex literal detection requires understanding JS parsing context (is `/` division or regex start?). For MVP: accept this as a known limitation and document it.

- **Multi-line strings in Python:** triple-quoted strings that are NOT docstrings but contain natural language. The heuristic (assignment check) handles most cases, but edge cases exist. Accept some false positives here.

- **Comment inside inline code in prose:** `` "Escriu `// això és un comentari` al codi" `` — this is already blanked by Phase 1's backtick pattern. No issue.

## Files Changed / Created

| File | Action |
|------|--------|
| `comment_extractor.py` | **New** — string-aware parser, language detection |
| `comment_checker.py` | **New** — batch building, LT calls, offset remapping |
| `preprocessor.py` | **Modified** — integrates comment extraction |
| `server.py` | **Modified** — full pipeline with comment checking |
| `test_phase3.py` | **New** — tests with emphasis on string/comment distinction |

## Done When

- [ ] Comments extracted using string-aware parser (NOT regex)
- [ ] Strings containing `//` or `#` do NOT produce false comment extractions
- [ ] Shebangs and common annotations (TODO, FIXME) handled
- [ ] Language detected per comment line (Catalan-char shortcut → lingua → default)
- [ ] Catalan comments checked with ca-ES + Phase 2 English term handling
- [ ] English comments checked with en-US (full grammar + spelling)
- [ ] All offsets correct throughout the pipeline
- [ ] Debug mode shows full pipeline: blanked spans, comment extractions, language classifications, match partitions
- [ ] Performance acceptable for typical teaching documents
- [ ] All three phases integrate cleanly: prose + code blanking + English terms + comments
- [ ] Phase 1 and Phase 2 behavior unchanged (no regression)
- [ ] Manual validation on real teaching documents with code blocks passes

## Final Architecture: The Complete Pipeline

```
Input text (any blob: prose, Markdown, source code)
  │
  ▼
┌─ Phase 1a: Find code blocks, extract comments (string-aware parser)
│  Phase 1b: Find inline code patterns (5 regex patterns on original text)
│  Merge all spans → blank with whitespace
│
├─ Phase 2: Send cleaned prose to ca-ES
│  Post-filter: remove matches in blanked spans
│  Post-filter: partition English terms (dictionary + fuzzy match)
│  Route English terms to en-US (spelling only)
│
├─ Phase 3: Classify comment language (per line)
│  Route Catalan comments to ca-ES (+ Phase 2 English term handling)
│  Route English comments to en-US (full grammar)
│
▼
Merge all matches → sort by offset → return
```

Every piece of natural language is checked in the right language.
Code is ignored. Offsets are always correct.
