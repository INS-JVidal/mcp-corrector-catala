# Phase 1: Code Block & Inline Code Blanking (REVISED)

## Goal

Extend the existing `corregir_text` tool so that code blocks and inline code patterns are automatically blanked before sending text to LanguageTool. This eliminates the majority of false positives when checking teaching materials that mix Catalan prose with code.

## Preconditions

- Working `corregir_text` tool in `server.py`
- LanguageTool Docker running on `localhost:8010`
- Test materials: 3–5 real teaching documents (Markdown with code fences, inline backticks, function references)

## Architecture

```
Input text
  │
  ▼
find_code_block_spans()      ← fenced blocks, <pre>/<code>
  │
  ▼
find_inline_code_spans()     ← backtick spans, func(), obj.method, camelCase
  │
  ▼
merge_overlapping_spans()    ← consolidate all spans into non-overlapping set
  │
  ▼
blank_spans()                ← single pass: replace all spans with whitespace
  │
  ▼
suppress_whitespace_matches()← post-filter: remove LT errors caused by blanking
  │
  ▼
Return matches with correct offsets
```

## Critical Change from Previous Plan: Span Collection + Merge

The previous plan applied regex patterns sequentially, each modifying the text before the next one ran. This is fragile — pattern ordering matters silently, and one pattern can break another.

**Revised approach:** all patterns run on the ORIGINAL text. Each returns a list of `(start, end)` spans. Spans are merged (overlapping/adjacent spans consolidated), then blanked in one single pass. Order of pattern execution no longer matters.

```python
@dataclass
class Span:
    start: int
    end: int
    source: str   # "code_block", "backtick", "function_call", etc. (for debug)

def merge_spans(spans: list[Span]) -> list[Span]:
    """Merge overlapping or adjacent spans."""
    if not spans:
        return []
    sorted_spans = sorted(spans, key=lambda s: s.start)
    merged = [sorted_spans[0]]
    for span in sorted_spans[1:]:
        if span.start <= merged[-1].end:
            merged[-1] = Span(
                merged[-1].start,
                max(merged[-1].end, span.end),
                merged[-1].source  # keep first source label
            )
        else:
            merged.append(span)
    return merged
```

## Critical Change: Tightened Function Call Regex

The previous pattern `\b[a-zA-Z_][\w.]*\s*\([^)]*\)` is dangerous — it matches Catalan parenthetical expressions like `funció (que és molt important)`.

**The problem:**

| Text | Previous regex matches | Should match? |
|------|----------------------|---------------|
| `forEach(element)` | ✅ `forEach(element)` | ✅ Yes |
| `setTimeout(func, 1000)` | ✅ `setTimeout(func, 1000)` | ✅ Yes |
| `funció (que és important)` | ❌ `funció (que és important)` | ❌ NO! |
| `console.log(x)` | ✅ `console.log(x)` | ✅ Yes |

**Revised patterns — three separate, tighter rules:**

```python
INLINE_CODE_PATTERNS = [
    # 1. Backtick spans (highest confidence — explicit markup)
    (r'`[^`\n]+`', "backtick"),

    # 2. Dot notation: obj.method or obj.prop (strong code signal)
    (r'\b[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+', "dot_notation"),

    # 3. Function calls: word( immediately after, NO space before (
    #    Content inside parens limited to 80 chars, no nested parens
    #    The identifier must look like code: starts with lowercase ASCII
    #    or contains dots
    (r'\b[a-z_][\w.]*\([^()\n]{0,80}\)', "function_call"),

    # 4. camelCase identifiers: myVariable, forEach, getElementById
    #    Must have at least one lowercase-to-uppercase transition
    (r'\b[a-z]+[A-Z][a-zA-Z]*\b', "camel_case"),

    # 5. SCREAMING_SNAKE_CASE: MAX_VALUE, HTTP_STATUS
    #    At least one underscore, all caps, minimum 4 chars
    (r'\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b', "screaming_snake"),
]
```

**Key tightening on function calls:**
- **No space before `(`** — `funció (que...)` no longer matches because of the space
- **Starts with lowercase** — Catalan nouns/proper nouns start with uppercase, code identifiers typically don't
- **Limited content length** (80 chars) — real function args are short, Catalan parentheticals can be long
- **No nested parens** `[^()]` — code args rarely have nested parens, but Catalan text might
- **No newlines** `[^()\n]` — single-line only

**Remaining false positive risk:** Catalan words followed immediately by `(` without space — this is extremely rare in natural prose. Catalan grammar virtually always places a space before `(`.

## Critical Change: Post-Filter for Whitespace Artifacts

Same-length blanking replaces code with spaces. This can trigger LanguageTool errors:
- Multiple consecutive spaces
- Sentence structure errors from missing words

**Solution: post-filter.** After getting LT results, remove any match that overlaps with a blanked span:

```python
def filter_blanking_artifacts(
    matches: list[dict],
    blanked_spans: list[Span]
) -> list[dict]:
    """Remove LT matches caused by blanked regions."""
    filtered = []
    for match in matches:
        match_start = match["offset"]
        match_end = match_start + match["length"]
        # Keep the match only if it doesn't overlap with any blanked span
        overlaps = any(
            span.start <= match_start < span.end or
            span.start < match_end <= span.end
            for span in blanked_spans
        )
        if not overlaps:
            filtered.append(match)
    return filtered
```

This also handles the whitespace-rule problem — any error LT reports inside a blanked region is discarded.

**But what about grammar errors ADJACENT to blanked regions?** For example, if blanking creates "Cridem          aquí", LanguageTool might flag "Cridem" or "aquí" for agreement issues they don't actually have. To handle this conservatively:

- Expand each blanked span by a small margin (e.g., 2 characters on each side) for the purpose of filtering
- OR: additionally disable the `WHITESPACE_RULE` and `CONSECUTIVE_SPACES` rules in the LT request

Both are included in the implementation plan below.

## Implementation Steps

### Step 1: Create `text_spans.py`

A utility module for span operations, used across all phases.

**File:** `text_spans.py`

```python
@dataclass
class Span:
    start: int
    end: int
    source: str  # what pattern generated this span

def merge_spans(spans: list[Span]) -> list[Span]: ...
def blank_spans(text: str, spans: list[Span]) -> str: ...
def overlaps_any_span(offset: int, length: int, spans: list[Span]) -> bool: ...
```

**`blank_spans`** replaces each span's characters with spaces, preserving text length.

**`overlaps_any_span`** checks if a given offset+length range touches any span (with optional margin parameter for adjacency tolerance).

### Step 2: Create `preprocessor.py`

**File:** `preprocessor.py`

**Functions:**

```
find_code_block_spans(text: str) -> list[Span]
```

- Finds fenced code blocks: `` ```...``` `` (including the fences themselves)
- Finds HTML code blocks: `<pre>...</pre>`, `<code>...</code>`
- Returns list of Spans with `source="code_block"`
- **Safeguard for unclosed fences:** if a `` ``` `` has no closing fence, match only to the end of the next blank line or a maximum of 200 lines — do NOT eat the rest of the document

```
find_inline_code_spans(text: str, code_block_spans: list[Span]) -> list[Span]
```

- Runs the five INLINE_CODE_PATTERNS (see above) on the ORIGINAL text
- **Skips any match that falls inside an already-identified code block span** — avoids double-matching
- Returns list of Spans with appropriate source labels

```
preprocess(text: str, debug: bool = False) -> PreprocessResult
```

- Orchestrator:
  1. `code_spans = find_code_block_spans(text)`
  2. `inline_spans = find_inline_code_spans(text, code_spans)`
  3. `all_spans = merge_spans(code_spans + inline_spans)`
  4. `cleaned = blank_spans(text, all_spans)`
  5. Return result

```python
@dataclass
class PreprocessResult:
    cleaned_text: str
    original_text: str
    blanked_spans: list[Span]  # merged list, for post-filtering
```

### Step 3: Add `corregir_text_mixt` tool to `server.py`

**New MCP tool:**

```python
@mcp.tool()
async def corregir_text_mixt(
    text: str,
    variant: str = "general",
    picky: bool = False,
    debug: bool = False,
    format_json: bool = True
) -> str:
    """Corregeix text mixt català/anglès amb termes tècnics.

    Accepta text en prosa, Markdown amb blocs de codi,
    o fitxers sencers. Els blocs de codi i el codi en línia
    es filtren automàticament.
    Límit recomanat: 20.000 caràcters per crida.
    Per fitxers grans, dividiu per seccions.

    Args:
        text: Text a corregir (prosa, Markdown o fitxer sencer)
        variant: "general", "valencia" o "balear"
        picky: Mode estricte amb més regles d'estil
        debug: Retorna info de depuració del preprocessament
        format_json: Retorna JSON estructurat o text pla
    """
```

**Internal flow:**

1. `prep = preprocess(text, debug)`
2. Call LanguageTool ca-ES with `prep.cleaned_text`
   - Include `disabledRules: "WHITESPACE_RULE,CONSECUTIVE_SPACES"` to suppress blanking artifacts
3. Post-filter: `filter_blanking_artifacts(matches, prep.blanked_spans)`
4. If `debug`, include blanked spans info in response
5. Return filtered matches applied to `prep.original_text`

### Step 4: Write `test_phase1.py`

**Test cases:**

| Test | Input | Expected |
|------|-------|----------|
| Pure Catalan | `"Els bucles permeten repetir instruccions."` | No blanking, normal check |
| Fenced code block | `"Text.\n```js\nconsole.log('hola')\n```\nMés text."` | Code block blanked, prose checked |
| Inline backtick | `` "Usem `forEach` per recórrer." `` | Backtick span blanked |
| Function call (no space) | `"Cridem setTimeout(func, 1000) aquí."` | `setTimeout(func, 1000)` blanked |
| **Catalan parenthetical (CRITICAL)** | `"La funció (que és important) retorna."` | **NOT blanked** — space before `(` |
| **Catalan parenthetical 2** | `"L'expressió (a + b) és correcta."` | **NOT blanked** — space before `(` |
| camelCase | `"La variable getElementById retorna."` | `getElementById` blanked |
| Dot notation | `"Usem console.log per depurar."` | `console.log` blanked |
| SCREAMING_SNAKE | `"El valor MAX_VALUE és 255."` | `MAX_VALUE` blanked |
| Overlapping spans | `` "Usem `console.log(x)` aquí." `` | Backtick catches it, dot/func patterns don't double-blank |
| Unclosed fence | `` "Text.\n```js\nconsole.log('hola')\nMés text." `` | Doesn't eat entire rest of document |
| Post-filter works | Any blanked text | No LT errors reported inside blanked regions |
| **Adjacent grammar (CRITICAL)** | `"Usem setTimeout(f, 1) per esperar."` | After blanking, grammar of surrounding Catalan is not falsely flagged |
| Offset preservation | Any blanked text | `len(cleaned) == len(original)` always |
| No false blanking | `"El canal principal és molt ample."` | Nothing blanked |
| Debug mode | Mixed text | Returns list of blanked spans with source labels |
| Large input | Full teaching document (~5000 chars) | Completes within timeout |

### Step 5: Manual Validation

Run against 3 real teaching documents. Specifically check:

1. **No Catalan parenthetical expressions are blanked** — review every `(...)` in your materials
2. Blanked regions are all genuinely code
3. Post-filtering removes blanking artifacts without hiding real errors
4. Remaining errors are all legitimate Catalan issues

## Edge Cases to Watch

- **Markdown links:** `[text](url)` — the `(url)` could be caught by function call regex. But since the char before `(` is `]`, not a word character, `\b` prevents this. Verify with test.
- **Emoticons/parentheses in informal text:** `:)` or `(hehe)` — unlikely in teaching materials but worth noting
- **LaTeX in materials:** `\frac{a}{b}` — not caught by current patterns, which is correct (it's not code in your context)
- **Multiple backtick levels:** ``` `` `code` `` ``` — nested backticks. The simple pattern handles single-level. If you use double backticks, extend the pattern.
- **Indented code blocks** (4 spaces, no fence): decide whether to support. Recommendation: don't, since your Markdown likely uses fences. Simpler.

## Files Created / Changed

| File | Action |
|------|--------|
| `text_spans.py` | **New** — span operations (merge, blank, overlap check) |
| `preprocessor.py` | **New** — pattern detection + preprocessing pipeline |
| `server.py` | **Modified** — add `corregir_text_mixt` tool |
| `test_phase1.py` | **New** — tests including critical parenthetical tests |

## Done When

- [ ] Code blocks and inline code patterns detected via span collection
- [ ] Spans merged correctly (no double-blanking, no ordering dependency)
- [ ] Function call regex does NOT match Catalan parenthetical expressions
- [ ] Post-filter removes LT errors that overlap with blanked regions
- [ ] `WHITESPACE_RULE` and `CONSECUTIVE_SPACES` disabled in LT call
- [ ] Offsets preserved: `len(cleaned) == len(original)` always
- [ ] Debug mode shows blanked spans with source labels
- [ ] All test cases pass, especially the Catalan parenthetical tests
- [ ] Manual validation on 3 real documents
- [ ] Original `corregir_text` tool still works unchanged
