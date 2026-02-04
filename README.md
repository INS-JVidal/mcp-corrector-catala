# MCP Corrector de Català (Multilingual)

An MCP (Model Context Protocol) server that corrects Catalan text containing English technical terms and code. Designed for teaching materials that mix Catalan prose with English programming vocabulary and code blocks.

## Features

- **Mixed Language Support**: Handles Catalan prose with embedded English technical terms
- **Code-Aware**: Automatically detects and skips code blocks, inline code, and programming patterns
- **Comment Checking**: Extracts and spell-checks comments inside code blocks
- **Language Detection**: Classifies comment language (Catalan/English) for proper routing
- **Accurate Offsets**: All corrections map precisely to original document positions
- **Catalan Variants**: Supports general, Valencian, and Balearic variants

## Quick Start

```bash
# Install and setup
uv sync && uv pip install -e .
docker compose up -d

# Run the MCP server
uv run python -m corrector.server

# Run tests
uv run pytest tests/ -v
```

## Architecture

```
Claude (Code CLI or claude.ai)
  → MCP Server (src/corrector/server.py, Python + FastMCP)
    → LanguageTool Docker (localhost:8011)
```

### Three-Phase Pipeline

1. **Phase 1 - Blanking**: Detects code blocks and inline code patterns, blanks them to prevent false positives
2. **Phase 2 - Dual Routing**: Routes Catalan text to ca-ES and detected English terms to en-US
3. **Phase 3 - Comments**: Extracts comments from code blocks, classifies language, checks separately

## Installation

### Prerequisites

- Python 3.11+
- Docker (for LanguageTool)
- [uv](https://github.com/astral-sh/uv) package manager

### Setup

```bash
# Clone the repository
git clone <repository-url>
cd mcp-corrector-dual-cat-en

# Install dependencies
uv sync

# Start LanguageTool Docker
docker compose up -d

# Verify LanguageTool is running
curl http://localhost:8011/v2/languages | head
```

### Register with Claude Code

```bash
claude mcp add corrector-catala -- uv run python -m corrector.server
```

## Usage

### MCP Tools

#### `corregir_text_mixt` (Recommended)

Full multilingual correction for mixed Catalan/English text with code.

```python
corregir_text_mixt(
    text: str,           # Text to correct (prose, Markdown, or full files)
    variant: str = "general",  # "general", "valencia", or "balear"
    picky: bool = False,       # Enable strict style rules
    debug: bool = False,       # Include debug info in response
    format_json: bool = True   # Return JSON or plain text
)
```

**Example input:**
```markdown
El `callback` es crida quan el *promis* es resol.

```javascript
// Això carrega les dades
fetch(url).then(data => {
    console.log(data);  // Log the respons
});
```
```

**Detected errors:**
- `promis` → `promise` (English term, checked with en-US)
- `Això` in comment → checked with ca-ES
- `respons` → `response` (English comment typo)

#### `corregir_text`

Simple monolingual Catalan correction (no code handling).

#### `verificar_servidor`

Check if LanguageTool Docker is running.

#### `llistar_idiomes`

List available languages on the LanguageTool server.

### Running the Server

```bash
# stdio transport (for Claude Code CLI)
uv run python -m corrector.server

# HTTP transport (for claude.ai via ngrok)
uv run python -m corrector.server --transport streamable-http --port 8000
```

## Configuration

| Environment Variable | Default | Description |
|---------------------|---------|-------------|
| `LANGUAGETOOL_URL` | `http://localhost:8011` | LanguageTool server URL |
| `CORRECTOR_LANG` | `ca-ES` | Default language variant |
| `CORRECTOR_TIMEOUT` | `30` | HTTP timeout in seconds |

## Code Detection Patterns

The preprocessor detects and blanks these patterns to prevent false positives:

| Pattern | Example | Detection |
|---------|---------|-----------|
| Backticks | `` `variable` `` | Explicit markup |
| Dot notation | `console.log` | Object access |
| Function calls | `forEach(x)` | No space before `(` |
| camelCase | `myVariable` | Case transition |
| SCREAMING_SNAKE | `MAX_VALUE` | Constants |

**Important**: Catalan parenthetical expressions like `funció (que és important)` are NOT blanked because they have a space before the parenthesis.

## English Term Dictionary

The `data/terms_en.txt` file contains ~980 technical terms. The system:

1. Lets LanguageTool flag unknown words
2. Checks if flagged word is in the English dictionary
3. If yes: routes to en-US for spell checking
4. If no: keeps as Catalan error

Fuzzy matching (edit distance 1) catches misspelled English terms like `calback` → `callback`.

## Development

### Running Tests

```bash
# Run all tests (requires LanguageTool Docker running)
uv run pytest tests/ -v

# Run specific phase tests
uv run pytest tests/test_phase1.py -v
uv run pytest tests/test_phase2.py -v
uv run pytest tests/test_phase3.py -v
```

### Project Structure

```
├── src/
│   └── corrector/
│       ├── __init__.py           # Package exports
│       ├── server.py             # MCP server and tool definitions
│       ├── preprocessor.py       # Phase 1: code detection and blanking
│       ├── text_spans.py         # Span utilities (merge, blank, filter)
│       ├── english_detector.py   # Phase 2: English dictionary and fuzzy matching
│       ├── match_filter.py       # Phase 2: match partitioning and remapping
│       ├── comment_extractor.py  # Phase 3: string-aware comment parser
│       └── comment_checker.py    # Phase 3: comment batching and routing
├── data/
│   └── terms_en.txt              # English technical terms dictionary
├── tests/
│   ├── conftest.py               # pytest configuration
│   ├── test_phase1.py            # Blanking tests
│   ├── test_phase2.py            # English term routing tests
│   ├── test_phase3.py            # Comment extraction tests
│   └── test_document_phases.py   # Integration tests
├── docs/
│   ├── CLAUDE.md                 # Project instructions
│   └── plans/                    # Implementation design documents
├── pyproject.toml
├── docker-compose.yml            # LanguageTool Docker config
└── README.md
```

## Dependencies

- `fastmcp` - MCP server framework
- `httpx` - Async HTTP client
- `lingua-language-detector` - Comment language detection
- `rapidfuzz` - Fuzzy string matching

## License

MIT

## Acknowledgments

- [LanguageTool](https://languagetool.org/) for the grammar/spell checking engine
- [FastMCP](https://github.com/jlowin/fastmcp) for the MCP server framework
- [Anthropic](https://anthropic.com) for Claude and the MCP protocol
