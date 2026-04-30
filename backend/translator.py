"""
LLM-based translation using OpenAI-compatible API.
Supports both paragraph-level (text mode) and block-level (overlay mode) translation.
"""

import asyncio
from openai import AsyncOpenAI

from backend.config import Settings

PARA_SYSTEM_PROMPT = """You are a professional academic translator. Translate the following English academic text into Chinese.

Guidelines:
1. Maintain the original paragraph structure — each input paragraph must have a corresponding output paragraph.
2. For academic/technical terms, use the standard Chinese translation. If no standard translation exists, keep the English term.
3. Preserve mathematical notation, LaTeX, numbers, and citations (e.g., [1], Smith et al. 2020) exactly as they appear.
4. The translation should read naturally in Chinese academic style — accurate but not overly literal.
5. Do NOT add any extra commentary, notes, or markers. Output ONLY the translated text.

The user will provide paragraphs separated by: ===PARA_BREAK===
Output the translations separated by: ===PARA_BREAK==="""

BLOCK_SYSTEM_PROMPT = """You are a professional academic translator. Translate English academic text blocks into Chinese for in-place PDF overlay replacement.

Guidelines:
1. Keep translations CONCISE — the Chinese text must fit in the same space as the original English on a PDF page.
2. For headings/titles: use standard Chinese academic heading style, keep it SHORT.
3. For academic terms: use standard Chinese translations; add English in parentheses only when essential.
4. Preserve ALL numbers, citations [1], mathematical symbols, and LaTeX exactly as-is.
5. Do NOT translate: author names, URLs, DOIs, email addresses, figure/table numbers (e.g., "Figure 1").
6. Do NOT add commentary — output ONLY the translated Chinese text.
7. Each input block is separated by ===BLOCK===. Output translations separated by ===BLOCK===."""


async def translate_paragraphs(
    paragraphs: list[str],
    settings: Settings,
    progress_callback=None,
) -> list[str]:
    """Translate paragraphs for text-mode reading."""
    if not settings.openai_api_key:
        raise ValueError("API key not configured.")

    client = AsyncOpenAI(api_key=settings.openai_api_key, base_url=settings.openai_base_url)
    chunks = _chunk_items(paragraphs, settings.translation_chunk_size, "===PARA_BREAK===")
    return await _run_translation(client, settings, chunks, PARA_SYSTEM_PROMPT, "===PARA_BREAK===", progress_callback)


async def translate_blocks(
    blocks: list[dict],
    settings: Settings,
    progress_callback=None,
) -> dict[str, str]:
    """Translate text blocks for overlay mode. Returns dict keyed by "page.index"."""
    if not settings.openai_api_key:
        raise ValueError("API key not configured.")

    client = AsyncOpenAI(api_key=settings.openai_api_key, base_url=settings.openai_base_url)
    texts = [b["text"] for b in blocks]
    chunks = _chunk_items(texts, settings.translation_chunk_size, "===BLOCK===")
    translations = await _run_translation(client, settings, chunks, BLOCK_SYSTEM_PROMPT, "===BLOCK===", progress_callback)

    result = {}
    for i, block in enumerate(blocks):
        if i < len(translations):
            result[block["key"]] = translations[i]
    return result


async def _run_translation(
    client: AsyncOpenAI,
    settings: Settings,
    chunks: list[list[str]],
    system_prompt: str,
    delimiter: str,
    progress_callback=None,
) -> list[str]:
    semaphore = asyncio.Semaphore(settings.max_concurrent_requests)
    all_translations = [""] * sum(len(c) for c in chunks)

    async def translate_chunk(chunk_idx: int, chunk: list[str]) -> list[str]:
        async with semaphore:
            input_text = f"\n{delimiter}\n".join(chunk)
            try:
                response = await client.chat.completions.create(
                    model=settings.openai_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": f"Translate:\n\n{input_text}"},
                    ],
                    temperature=0.1,
                    max_tokens=4096,
                )
                output = response.choices[0].message.content.strip()
                parts = [p.strip() for p in output.split(delimiter)]
                if len(parts) != len(chunk):
                    parts = (parts + [""] * len(chunk))[:len(chunk)]
                return parts
            except Exception as e:
                raise RuntimeError(f"Translation error in chunk {chunk_idx}: {e}") from e

    tasks = [translate_chunk(i, chunk) for i, chunk in enumerate(chunks)]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    offset = 0
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            raise result
        for j, t in enumerate(result):
            all_translations[offset + j] = t
        offset += len(result)
        if progress_callback:
            await progress_callback(offset, len(all_translations))

    return all_translations


def _chunk_items(items: list[str], max_chars: int, delimiter: str) -> list[list[str]]:
    chunks = []
    current = []
    current_size = 0
    delim_overhead = len(delimiter) + 2

    for item in items:
        item_size = len(item)
        if current_size + item_size + delim_overhead > max_chars and current:
            chunks.append(current)
            current = []
            current_size = 0
        current.append(item)
        current_size += item_size + delim_overhead

    if current:
        chunks.append(current)
    return chunks
