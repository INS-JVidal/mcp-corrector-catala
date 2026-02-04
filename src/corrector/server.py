"""MCP Server — Corrector de Català (Multilingual)."""

import os
import sys
import json
import httpx
from fastmcp import FastMCP

from corrector.preprocessor import preprocess
from corrector.text_spans import filter_matches_in_spans
from corrector.english_detector import load_dictionary
from corrector.match_filter import (
    partition_matches,
    build_english_check_payload,
    remap_english_matches,
    merge_and_sort_matches,
)
from corrector.comment_extractor import (
    classify_all_comments,
    get_lingua_detector,
)
from corrector.comment_checker import (
    build_comment_batch,
    remap_comment_matches,
    filter_comment_matches_in_segment_bounds,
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


# --- Mixed text correction (Phases 1-3) ---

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
    Els comentaris dins dels blocs de codi també es revisen.

    Límit recomanat: 20.000 caràcters per crida.
    Per fitxers grans, dividiu per seccions.

    Args:
        text: Text a corregir (prosa, Markdown o fitxer sencer)
        variant: "general", "valencia" o "balear"
        picky: Mode estricte amb més regles d'estil
        debug: Retorna info de depuració del preprocessament
        format_json: Retorna JSON estructurat o text pla
    """
    import asyncio

    # Phase 1: Preprocess - blank code regions and extract comments
    prep = preprocess(text, debug=debug)

    # Load resources
    dictionary = load_dictionary()
    lingua_detector = get_lingua_detector()
    lang = VARIANTS.get(variant, DEFAULT_LANG)
    disabled = "WHITESPACE_RULE,CONSECUTIVE_SPACES"

    # Phase 3 prep: Classify comment languages
    classified_comments = classify_all_comments(
        prep.comment_segments,
        lingua_detector,
    )

    # Build comment batches
    ca_comment_batch = build_comment_batch(classified_comments, "ca-ES")
    en_comment_batch = build_comment_batch(classified_comments, "en-US")

    # === PARALLEL LT CALLS ===

    # Call 1: ca-ES on prose (blanked text)
    async def check_prose():
        return await call_languagetool(
            prep.cleaned_text,
            language=lang,
            disabled_rules=disabled,
            picky=picky,
        )

    # Call 2: ca-ES on Catalan comments
    async def check_ca_comments():
        if not ca_comment_batch:
            return []
        joined, _ = ca_comment_batch
        return await call_languagetool(joined, language=lang, picky=picky)

    # Call 3: en-US on English comments
    async def check_en_comments():
        if not en_comment_batch:
            return []
        joined, _ = en_comment_batch
        return await call_languagetool(joined, language="en-US")

    # Execute in parallel
    ca_prose_raw, ca_comment_raw, en_comment_raw = await asyncio.gather(
        check_prose(),
        check_ca_comments(),
        check_en_comments(),
    )

    # === POST-PROCESSING ===

    # Phase 1: Post-filter - remove matches inside blanked regions
    ca_prose_filtered = filter_matches_in_spans(ca_prose_raw, prep.blanked_spans)

    # Phase 2: Partition English terms from prose
    prose_partition = partition_matches(ca_prose_filtered, text, dictionary)

    # Phase 2: en-US call for English terms in prose (if any)
    en_prose_term_matches = []
    if prose_partition.english_words:
        payload, mapping = build_english_check_payload(prose_partition.english_words)
        en_prose_raw = await call_languagetool(
            payload,
            language="en-US",
            enabled_rules="MORFOLOGIK_RULE_EN_US",
            enabled_only=True,
        )
        en_prose_term_matches = remap_english_matches(en_prose_raw, mapping)

    # Phase 3: Process Catalan comment matches
    ca_comment_matches = []
    en_comment_term_matches = []
    if ca_comment_batch:
        joined, mappings = ca_comment_batch

        # Filter matches spanning segment boundaries
        bounded = filter_comment_matches_in_segment_bounds(ca_comment_raw, mappings)

        # Remap offsets
        remapped = remap_comment_matches(bounded, mappings, joined)

        # Apply Phase 2 to Catalan comments (handle English terms)
        for match in remapped:
            # Find which segment this match belongs to
            for mapping in mappings:
                seg = mapping.segment
                if seg.original_offset <= match["offset"] < seg.original_offset + seg.length:
                    offset_in_seg = match["offset"] - seg.original_offset
                    word = seg.text[offset_in_seg:offset_in_seg + match["length"]]

                    rule_id = match.get("rule", {}).get("id", "")
                    if rule_id == "MORFOLOGIK_RULE_CA_ES":
                        from corrector.english_detector import is_likely_english_term
                        is_english, matched_term = is_likely_english_term(word, dictionary)
                        if is_english:
                            from corrector.match_filter import EnglishWord
                            # Add to English terms to check
                            en_word = EnglishWord(
                                word=word,
                                offset=match["offset"],
                                length=match["length"],
                                matched_term=matched_term,
                            )
                            # Check this single term
                            payload, mapping_en = build_english_check_payload([en_word])
                            en_raw = await call_languagetool(
                                payload,
                                language="en-US",
                                enabled_rules="MORFOLOGIK_RULE_EN_US",
                                enabled_only=True,
                            )
                            en_comment_term_matches.extend(
                                remap_english_matches(en_raw, mapping_en)
                            )
                        else:
                            ca_comment_matches.append(match)
                    else:
                        ca_comment_matches.append(match)
                    break
            else:
                ca_comment_matches.append(match)

    # Phase 3: Process English comment matches
    en_comment_matches = []
    if en_comment_batch:
        joined, mappings = en_comment_batch
        bounded = filter_comment_matches_in_segment_bounds(en_comment_raw, mappings)
        en_comment_matches = remap_comment_matches(bounded, mappings, joined)

    # === MERGE ALL MATCHES ===
    all_matches = (
        prose_partition.catalan_errors +
        en_prose_term_matches +
        ca_comment_matches +
        en_comment_term_matches +
        en_comment_matches
    )
    all_matches.sort(key=lambda m: m["offset"])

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
                        for ew in prose_partition.english_words
                    ],
                    "catalan_errors_count": len(prose_partition.catalan_errors),
                    "english_errors_count": len(en_prose_term_matches),
                    "removed_as_english_count": len(prose_partition.removed_matches),
                },
                "phase3": {
                    "comments_extracted": len(classified_comments),
                    "comments_catalan": len([c for c in classified_comments if c.lang == "ca-ES"]),
                    "comments_english": len([c for c in classified_comments if c.lang == "en-US"]),
                    "comment_details": [
                        {
                            "text": c.text[:50] + "..." if len(c.text) > 50 else c.text,
                            "lang": c.lang,
                            "method": c.detection_method,
                            "offset": c.original_offset,
                        }
                        for c in classified_comments
                    ],
                    "ca_comment_errors": len(ca_comment_matches),
                    "en_comment_errors": len(en_comment_matches),
                    "en_terms_in_ca_comments": len(en_comment_term_matches),
                },
            }

        return json.dumps(response, indent=2, ensure_ascii=False)

    return format_matches(all_matches, text)


# --- Entry point ---
def main():
    """Entry point for the MCP server."""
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


if __name__ == "__main__":
    main()
