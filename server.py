"""MCP Server — Corrector de Català (Multilingual)."""

import os
import sys
import json
import httpx
from fastmcp import FastMCP

from preprocessor import preprocess
from text_spans import filter_matches_in_spans
from english_detector import load_dictionary
from match_filter import (
    partition_matches,
    build_english_check_payload,
    remap_english_matches,
    merge_and_sort_matches,
)

# --- Config ---
LT_URL = os.environ.get("LANGUAGETOOL_URL", "http://localhost:8011")
DEFAULT_LANG = os.environ.get("CORRECTOR_LANG", "ca-ES")
TIMEOUT = int(os.environ.get("CORRECTOR_TIMEOUT", "30"))

VARIANTS = {
    "general": "ca-ES",
    "valencia": "ca-ES-valencia",
    "balear": "ca-ES-balear",
}

mcp = FastMCP(
    "Corrector de Català",
    instructions="Corregeix text en català amb suport per termes tècnics en anglès",
)


# --- Helper ---
async def call_languagetool(
    text: str,
    language: str = DEFAULT_LANG,
    disabled_rules: str = "",
    enabled_rules: str = "",
    enabled_only: bool = False,
    picky: bool = False,
) -> list[dict]:
    """Send text to LanguageTool and return matches."""
    params = {
        "text": text,
        "language": language,
    }
    if disabled_rules:
        params["disabledRules"] = disabled_rules
    if enabled_rules:
        params["enabledRules"] = enabled_rules
    if enabled_only:
        params["enabledOnly"] = "true"
    if picky:
        params["level"] = "picky"

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.post(f"{LT_URL}/v2/check", data=params)
        response.raise_for_status()
        return response.json().get("matches", [])


def apply_corrections(text: str, matches: list[dict]) -> str:
    """Apply corrections right-to-left to preserve offsets."""
    corrected = text
    for match in sorted(matches, key=lambda m: m["offset"], reverse=True):
        if match.get("replacements"):
            start = match["offset"]
            end = start + match["length"]
            replacement = match["replacements"][0]["value"]
            corrected = corrected[:start] + replacement + corrected[end:]
    return corrected


def format_matches(matches: list[dict], text: str) -> str:
    """Format matches as readable text."""
    if not matches:
        return "✓ Cap error trobat."

    lines = [f"Errors trobats: {len(matches)}\n"]
    for m in matches:
        word = text[m["offset"]:m["offset"] + m["length"]]
        suggestions = [r["value"] for r in m.get("replacements", [])[:3]]
        sug_str = ", ".join(suggestions) if suggestions else "(sense suggeriments)"
        lines.append(f"  • «{word}» → {sug_str}")
        lines.append(f"    {m['message']}")
        lines.append(f"    Regla: {m['rule']['id']} (posició {m['offset']})\n")
    return "\n".join(lines)


# --- MCP Tools ---

@mcp.tool()
async def verificar_servidor() -> str:
    """Comprova si el servidor LanguageTool està funcionant.

    Retorna l'estat del servidor i les llengües disponibles.
    """
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(f"{LT_URL}/v2/languages")
            response.raise_for_status()
            langs = response.json()
            ca_langs = [l for l in langs if l["longCode"].startswith("ca")]
            return json.dumps({
                "status": "ok",
                "url": LT_URL,
                "total_languages": len(langs),
                "catalan_variants": ca_langs,
            }, indent=2, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "message": str(e)})


@mcp.tool()
async def llistar_idiomes() -> str:
    """Llista tots els idiomes disponibles al servidor LanguageTool."""
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(f"{LT_URL}/v2/languages")
        response.raise_for_status()
        langs = response.json()
        lines = [f"{l['longCode']:20s} {l['name']}" for l in langs]
        return "\n".join(lines)


@mcp.tool()
async def corregir_text(
    text: str,
    variant: str = "general",
    picky: bool = False,
    format_json: bool = False,
) -> str:
    """Corregeix un text en català (correcció monolingüe).

    Per a textos amb termes tècnics en anglès o blocs de codi,
    useu corregir_text_mixt en lloc d'aquesta eina.

    Args:
        text: Text en català a corregir.
        variant: "general", "valencia" o "balear".
        picky: Mode estricte amb més regles d'estil.
        format_json: Retorna JSON estructurat en lloc de text pla.
    """
    lang = VARIANTS.get(variant, DEFAULT_LANG)
    matches = await call_languagetool(text, language=lang, picky=picky)

    if format_json:
        corrected = apply_corrections(text, matches)
        return json.dumps({
            "original": text,
            "corrected": corrected,
            "num_errors": len(matches),
            "matches": matches,
        }, indent=2, ensure_ascii=False)

    return format_matches(matches, text)


@mcp.tool()
async def obtenir_suggeriments(
    text: str,
    variant: str = "general",
    max_suggeriments: int = 3,
) -> str:
    """Retorna una llista compacta de suggeriments per a cada error.

    Args:
        text: Text en català a revisar.
        variant: "general", "valencia" o "balear".
        max_suggeriments: Nombre màxim de suggeriments per error.
    """
    lang = VARIANTS.get(variant, DEFAULT_LANG)
    matches = await call_languagetool(text, language=lang)

    if not matches:
        return "✓ Cap error trobat."

    lines = []
    for m in matches:
        word = text[m["offset"]:m["offset"] + m["length"]]
        sugs = [r["value"] for r in m.get("replacements", [])[:max_suggeriments]]
        if sugs:
            lines.append(f"«{word}» → {' | '.join(sugs)}")
        else:
            lines.append(f"«{word}» — {m['message']}")
    return "\n".join(lines)


# --- Phase 1: Mixed text correction ---

@mcp.tool()
async def corregir_text_mixt(
    text: str,
    variant: str = "general",
    picky: bool = False,
    debug: bool = False,
    format_json: bool = True,
) -> str:
    """Corregeix text mixt català/anglès amb termes tècnics.

    Accepta text en prosa, Markdown amb blocs de codi,
    o fitxers sencers. Els blocs de codi i el codi en línia
    es filtren automàticament. Els termes tècnics en anglès
    es detecten i es comproven amb el corrector anglès.

    Límit recomanat: 20.000 caràcters per crida.
    Per fitxers grans, dividiu per seccions.

    Args:
        text: Text a corregir (prosa, Markdown o fitxer sencer)
        variant: "general", "valencia" o "balear"
        picky: Mode estricte amb més regles d'estil
        debug: Retorna info de depuració del preprocessament
        format_json: Retorna JSON estructurat o text pla
    """
    # Phase 1: Preprocess - blank code regions
    prep = preprocess(text, debug=debug)

    # Phase 1: Call LanguageTool ca-ES with blanked text
    # Disable whitespace rules to avoid false positives from blanking
    lang = VARIANTS.get(variant, DEFAULT_LANG)
    disabled = "WHITESPACE_RULE,CONSECUTIVE_SPACES"

    ca_raw_matches = await call_languagetool(
        prep.cleaned_text,
        language=lang,
        disabled_rules=disabled,
        picky=picky,
    )

    # Phase 1: Post-filter - remove matches inside blanked regions
    ca_matches = filter_matches_in_spans(ca_raw_matches, prep.blanked_spans)

    # Phase 2: Partition spelling errors - detect English terms
    dictionary = load_dictionary()
    filter_result = partition_matches(ca_matches, text, dictionary)

    # Phase 2: en-US call (only if there are English words to check)
    en_matches = []
    if filter_result.english_words:
        payload, mapping = build_english_check_payload(filter_result.english_words)
        en_raw = await call_languagetool(
            payload,
            language="en-US",
            enabled_rules="MORFOLOGIK_RULE_EN_US",
            enabled_only=True,
        )
        en_matches = remap_english_matches(en_raw, mapping)

    # Merge and sort all matches
    all_matches = merge_and_sort_matches(filter_result.catalan_errors, en_matches)

    # Format response
    if format_json:
        corrected = apply_corrections(text, all_matches)
        response = {
            "original": text,
            "corrected": corrected,
            "num_errors": len(all_matches),
            "matches": all_matches,
        }

        if debug:
            response["debug"] = {
                "blanked_spans": [
                    {"start": s.start, "end": s.end, "source": s.source}
                    for s in prep.blanked_spans
                ],
                "cleaned_text_preview": prep.cleaned_text[:500] + "..."
                    if len(prep.cleaned_text) > 500
                    else prep.cleaned_text,
                "phase2": {
                    "english_words_detected": [
                        {
                            "word": ew.word,
                            "offset": ew.offset,
                            "matched_term": ew.matched_term,
                        }
                        for ew in filter_result.english_words
                    ],
                    "catalan_errors_count": len(filter_result.catalan_errors),
                    "english_errors_count": len(en_matches),
                    "removed_as_english_count": len(filter_result.removed_matches),
                },
            }

        return json.dumps(response, indent=2, ensure_ascii=False)

    return format_matches(all_matches, text)


# --- Entry point ---
if __name__ == "__main__":
    transport = "stdio"
    port = None

    if "--transport" in sys.argv:
        idx = sys.argv.index("--transport")
        transport = sys.argv[idx + 1]
    if "--port" in sys.argv:
        idx = sys.argv.index("--port")
        port = int(sys.argv[idx + 1])

    if transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport=transport, port=port)
