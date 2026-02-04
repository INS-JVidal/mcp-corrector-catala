# CLAUDE.md — MCP Corrector de Català (Multilingual)

## Project Overview

An MCP (Model Context Protocol) server that corrects Catalan text containing English technical terms and code. Designed for teaching materials that mix Catalan prose with English programming vocabulary and code blocks.

The server preprocesses text to separate natural language from code, routes Catalan and English to their respective LanguageTool checks, and returns unified correction results with accurate character offsets.

## Architecture

```
Claude (Code CLI or claude.ai)
  → MCP Server (server.py, Python + FastMCP)
    → LanguageTool Docker (localhost:8010)
```

## Project Location

```
~/mcp-corrector-catala/
```

## Key Files

```
~/mcp-corrector-catala/
├── CLAUDE.md                # This file
├── server.py                # MCP server — tool definitions, LT API calls
├── preprocessor.py          # Phase 1: span detection + blanking pipeline
├── text_spans.py            # Span dataclass, merge, blank, overlap utilities
├── english_detector.py      # Phase 2: English dictionary loading + lookup
├── match_filter.py          # Phase 2: post-filter LT matches, partition en/ca
├── comment_extractor.py     # Phase 3: string-aware comment parser
├── comment_checker.py       # Phase 3: comment batching + LT routing
├── terms_en.txt             # English technical term dictionary (one word/line)
├── docker-compose.yml       # LanguageTool container config
├── pyproject.toml           # Python project config (uv)
├── tests/
│   ├── test_phase1.py       # Blanking tests
│   ├── test_phase2.py       # English term + dual routing tests
│   └── test_phase3.py       # Comment extraction tests
└── plans/
    ├── phase1-blanking.md
    ├── phase2-dual-routing.md
    └── phase3-comments.md
```

## MCP Tools

### Existing (from v1)
- **corregir_text(text, variant, picky, format_json)** — Single-language Catalan correction
- **obtenir_suggeriments(text, variant, max_suggeriments)** — Compact suggestion list
- **verificar_servidor()** — LanguageTool Docker health check
- **llistar_idiomes()** — List available languages

### New (multilingual)
- **corregir_text_mixt(text, variant, picky, debug, format_json)** — Full multilingual correction pipeline. Accepts prose, Markdown, or full files. Handles code blocks, inline code, English terms, and comments.

## Core Algorithm: The Three-Phase Pipeline

```
Input text
  │
  Phase 1: BLANK
  │  Find code blocks → extract comments (string-aware) → blank blocks
  │  Find inline code (backtick, func(), camelCase, etc.) → blank
  │  All patterns run on ORIGINAL text → collect spans → merge → blank once
  │
  Phase 2: CHECK + FILTER (prose)
  │  Send blanked text to LT ca-ES
  │  Post-filter: remove matches inside blanked spans
  │  Post-filter: if LT flags MORFOLOGIK_RULE_CA_ES on a word in our
  │               English dictionary → remove from ca results, route to en-US
  │  Send English terms to LT en-US (spelling only)
  │
  Phase 3: CHECK + FILTER (comments)
  │  Classify each comment line's language (Catalan chars → lingua → default ca)
  │  Route Catalan comments to LT ca-ES (+ Phase 2 English term handling)
  │  Route English comments to LT en-US (full grammar)
  │
  ▼
  Merge all matches → sort by offset → return
```

## Critical Design Decisions

### Span-based blanking (not sequential regex)
All patterns run on the ORIGINAL text. Each returns a list of (start, end) spans. Spans are merged to handle overlaps, then blanked in ONE pass. This eliminates ordering bugs.

### Post-filter (not `ignoredWords`)
LanguageTool's `/v2/check` API does NOT have a per-request `ignoredWords` parameter. Instead: let LT flag everything, then filter out matches where the flagged word is a known English term. This is API-independent and simpler.

### String-aware comment extraction (not regex)
Comments inside code blocks are extracted using a character-by-character state machine that tracks string context (`"..."`, `'...'`, `` `...` ``). This prevents false extraction of `//` from URLs or `#` from paths inside strings.

### Same-length whitespace replacement
Blanked regions are replaced with spaces of EXACTLY the same length. This preserves all character offsets — LT's returned positions map directly to the original text without any remapping table.

### Post-filter for blanking artifacts
After blanking, LT may fire on the whitespace gaps. All matches overlapping blanked spans are discarded. Additionally, `WHITESPACE_RULE` and `CONSECUTIVE_SPACES` rules are disabled in LT calls on blanked text.

## LanguageTool API Details

**Endpoint:** `POST http://localhost:8010/v2/check`

**Key parameters:**
- `text` — text to check
- `language` — `ca-ES`, `ca-ES-valencia`, `ca-ES-balear`, `en-US`
- `disabledRules` — comma-separated rule IDs to skip
- `enabledRules` — comma-separated rule IDs to enable (with `enabledOnly=true`)
- `enabledOnly` — if `true`, only run `enabledRules`

**Key response fields per match:**
- `offset` — character position in submitted text
- `length` — length of the error span
- `rule.id` — e.g. `MORFOLOGIK_RULE_CA_ES` (spelling), grammar rules, etc.
- `replacements` — list of suggested corrections

**Corrections must be applied RIGHT-TO-LEFT** (descending offset) to preserve positions.

**Spelling rule IDs:**
- Catalan: `MORFOLOGIK_RULE_CA_ES`
- English: `MORFOLOGIK_RULE_EN_US`

## Inline Code Detection Patterns

These patterns identify code fragments in prose. They run on the original text and produce spans to blank.

1. **Backtick spans:** `` `anything` `` — highest confidence, explicit markup
2. **Dot notation:** `console.log`, `array.length` — strong code signal
3. **Function calls:** `forEach(x)` — NO space before `(`, starts lowercase, content ≤80 chars, no nested parens
4. **camelCase:** `myVariable`, `getElementById` — lowercase-to-uppercase transition
5. **SCREAMING_SNAKE:** `MAX_VALUE`, `HTTP_STATUS` — all caps with underscore, ≥4 chars

**CRITICAL: The function call pattern must NOT match Catalan parenthetical expressions.** `funció (que és important)` has a space before `(` — the regex requires no space. This is the primary defense against false blanking.

## English Term Detection

Uses a curated dictionary (`terms_en.txt`) NOT lingua-py for isolated words. The detection works by cross-referencing LT's own output:

1. LT ca-ES flags a word with `MORFOLOGIK_RULE_CA_ES` → word is not valid Catalan
2. Word is in our English dictionary → it's an English term → remove from ca errors
3. Word is NOT in dictionary but within edit distance 1 of a term (≥5 chars) → likely misspelled English
4. Word is in neither → genuine spelling error → keep as ca error

**Do NOT add ambiguous words to `terms_en.txt`** (words valid in both languages: `canal`, `error`, `variable`, `local`, `simple`). LT won't flag these as Catalan spelling errors, so they pass through correctly.

## Comment Language Detection

For comment lines (multi-word, enough signal for ML):
1. Contains Catalan-specific chars (`ç`, `à`, `è`, `ò`, `í`, `ï`, `ü`, `é`, `l·l`) → Catalan
2. Fewer than 3 words → default Catalan
3. lingua-py detection with confidence ≥ 0.25 → detected language
4. Below threshold → default Catalan

Default is always Catalan (matrix language). A Catalan comment wrongly sent to en-US is worse than vice versa.

## Development Commands

```bash
# Start LanguageTool Docker
cd ~/mcp-corrector-catala && docker compose up -d

# Verify LT is running
curl http://localhost:8010/v2/languages | python3 -m json.tool | head

# Run MCP server (stdio, for Claude Code)
uv run server.py

# Run MCP server (HTTP, for claude.ai via ngrok)
uv run server.py --transport streamable-http --port 8000

# Run tests
cd ~/mcp-corrector-catala && uv run pytest tests/ -v

# Run a specific test phase
uv run pytest tests/test_phase1.py -v

# Register with Claude Code CLI
claude mcp add corrector-catala -- uv run --directory ~/mcp-corrector-catala server.py

# Quick test against LT API
curl -X POST http://localhost:8010/v2/check \
  -d "text=El calback es crida quan el promis es resol." \
  -d "language=ca-ES" | python3 -m json.tool
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LANGUAGETOOL_URL` | `http://localhost:8010` | LT server URL |
| `CORRECTOR_LANG` | `ca-ES` | Default language variant |
| `CORRECTOR_TIMEOUT` | `30` | HTTP timeout in seconds |

## Dependencies

- Python 3.11+
- `fastmcp` — MCP server framework
- `httpx` — async HTTP client for LT API calls
- `lingua-language-detector` — comment language detection (Phase 3 only)
- `rapidfuzz` — fuzzy matching for misspelled English terms (Phase 2)

## Implementation Phases

Development follows three incremental phases. Each is independently testable and deployable.

- **Phase 1:** Code block + inline code blanking (span-based)
- **Phase 2:** English term detection + dual-language routing (post-filter)
- **Phase 3:** Comment extraction from code blocks (string-aware parser)

Detailed plans are in `plans/`. Start with Phase 1 — it delivers value immediately.

## Testing Philosophy

- Tests run against the LIVE LanguageTool Docker — no mocking
- Each phase has its own test file
- Critical tests: Catalan parentheticals NOT blanked, string URLs NOT extracted as comments
- Manual validation on real teaching documents after each phase

## Common Pitfalls

- **Never assume `ignoredWords` exists** in the LT API — use post-filtering instead
- **Never apply regex patterns sequentially** on modified text — collect spans on original, merge, blank once
- **Never use lingua for single words** — it's unreliable. Use dictionary + LT's own spelling rules
- **Always disable `WHITESPACE_RULE`** when sending blanked text to LT
- **Always check that `len(cleaned) == len(original)`** after blanking — offset integrity depends on it
- **Apply corrections right-to-left** when modifying text based on LT offsets
