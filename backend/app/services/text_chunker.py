"""Split PDF page text into overlapping chunks.

Chunks never cross page boundaries. Each chunk keeps the file name and page
number so the chat answer can cite the right page.

Chunks follow the page structure: a chunk starts at a sentence, and a short
heading starts a new chunk. Long paragraphs are packed up to ``chunk_size``
characters. Repeated page header and footer lines (for example ``07/2020``
and ``pg. 9``) are removed before chunking, because they add noise to the
embedding without carrying policy content.

Page text with no sentence structure (for example a table of digits) falls
back to fixed character windows with the same overlap, so every page is
always indexed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TypedDict

DEFAULT_CHUNK_SIZE = 700
DEFAULT_OVERLAP = 100

# Repeated header and footer lines that carry no policy content.
_NOISE_LINE = re.compile(r"^\s*(?:\d{1,2}/\d{4}|pg\.\s*\d+)\s*$", re.IGNORECASE)
# A sentence ends at . ! ? ; and the next sentence starts with a capital
# letter, a digit, a quote or an opening bracket. Semicolon clauses stay
# separate so unrelated policy rules are not packed into one unit.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“'(])|(?<=;)\s+")
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")
_HEADING_MAX_WORDS = 6
_HEADING_MAX_CHARS = 60
_TITLE_MAX_WORDS = 8
_TITLE_MAX_CHARS = 80
_MIN_CHUNK_CHARS = 120
# A table row usually has a pipe, a tab or repeated spaces between cells.
_TABLE_ROW = re.compile(r"\t|\s{3,}|\|")
# A bullet, numbered item, or lettered item starts its own line.
_LIST_ITEM = re.compile(
    r"^\s*(?:[•●▪◦·\-–—*]|\(?\d+(?:\.\d+)*[.)]|\(?[A-Za-z][.)])\s+"
)
_SMALL_TITLE_WORDS = {
    "a", "an", "and", "as", "at", "by", "for", "in", "of", "on",
    "or", "per", "the", "to", "with", "&",
}


class ChunkRecord(TypedDict):
    """One text chunk with the metadata needed for citations."""

    chunk_id: str
    filename: str
    page_number: int
    section: str
    text: str


def _validate_options(chunk_size: int, overlap: int) -> None:
    """Check the chunk options before any work starts."""
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int):
        raise ValueError("chunk_size must be an integer.")
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0.")

    if isinstance(overlap, bool) or not isinstance(overlap, int):
        raise ValueError("overlap must be an integer.")
    if overlap < 0:
        raise ValueError("overlap must be 0 or greater.")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size.")


def _validate_page_metadata(page: Mapping[str, object], index: int) -> tuple[str, int]:
    """Check the citation metadata of one page record.

    Args:
        page: One page record.
        index: Zero-based position of the record, used in error messages.

    Returns:
        The validated filename and page number.

    Raises:
        ValueError: The filename is missing or empty, or the page number is
            not a positive integer.
    """
    filename = page.get("filename")
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError(
            f"Page record at index {index} has a missing or empty filename."
        )

    page_number = page.get("page_number")
    if (
        isinstance(page_number, bool)
        or not isinstance(page_number, int)
        or page_number <= 0
    ):
        raise ValueError(
            f"Page record at index {index} has an invalid page_number "
            f"({page_number!r}). page_number must be a positive integer."
        )

    return filename, page_number


def _split_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Cut one page of text into chunks that overlap.

    The text is copied as-is; only slice positions are chosen. A page shorter
    than ``chunk_size`` gives one chunk. Whitespace-only pieces are dropped.

    This is the fallback for text without sentence structure.
    """
    chunks: list[str] = []
    step = chunk_size - overlap

    for start in range(0, len(text), step):
        piece = text[start : start + chunk_size]
        if piece.strip():
            chunks.append(piece)

        # Stop after the piece that reaches the end of the text.
        if start + chunk_size >= len(text):
            break

    return chunks


def _looks_like_title(text: str) -> bool:
    """Return True for a short title in any common document style."""
    clean = " ".join(text.strip().split())
    if not clean or len(clean) > _TITLE_MAX_CHARS:
        return False
    words = clean.split()
    if not words or len(words) > _TITLE_MAX_WORDS:
        return False
    if not (clean[0].isupper() or clean[0].isdigit() or clean[0] in "(["):
        return False
    letters = [char for char in clean if char.isalpha()]
    if letters and all(char.isupper() for char in letters):
        return True
    for index, word in enumerate(words):
        token = word.strip(".,:;()[]")
        if not token:
            continue
        if index > 0 and token.lower() in _SMALL_TITLE_WORDS:
            continue
        if not (token[0].isupper() or token[0].isdigit()):
            return False
    return True


def _is_structural_line(line: str) -> bool:
    """Return True for a table row, list item or heading without a period."""
    if _TABLE_ROW.search(line):
        return True
    if _LIST_ITEM.match(line):
        return True
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.endswith((".", "!", "?", ",", ";")):
        # Period headings are found later by the sentence splitter.
        return False
    if stripped.endswith(":"):
        return _looks_like_title(stripped[:-1])
    return _looks_like_title(stripped)


def _clean_page_text(text: str) -> str:
    """Remove repeated header and footer lines from one page.

    Line breaks inside a paragraph are kept as spaces, so a sentence that
    wraps in the PDF is still one sentence. Headings, list items and table
    rows stay on their own lines, so different rules do not merge.
    """
    lines = [line for line in text.splitlines() if not _NOISE_LINE.match(line)]
    paragraphs: list[str] = []
    buffer: list[str] = []

    def flush_buffer() -> None:
        if buffer:
            flat = " ".join(" ".join(buffer).split())
            if flat:
                paragraphs.append(flat)
            buffer.clear()

    for raw_line in lines:
        if not raw_line.strip():
            flush_buffer()
            continue
        if _is_structural_line(raw_line):
            flush_buffer()
            if _TABLE_ROW.search(raw_line):
                paragraphs.append(raw_line.strip())
            else:
                paragraphs.append(" ".join(raw_line.split()))
        else:
            buffer.append(raw_line.strip())
    flush_buffer()
    return "\n\n".join(paragraphs)


def _sentences(text: str) -> list[str]:
    """Split cleaned page text into paragraph, table, clause and sentence units."""
    units: list[str] = []
    for paragraph in text.split("\n\n"):
        if _TABLE_ROW.search(paragraph):
            row = " ".join(paragraph.splitlines()).strip()
            if row:
                units.append(row)
            continue
        flat = " ".join(paragraph.split())
        if not flat:
            continue
        if _is_heading(flat):
            units.append(flat)
            continue
        for sentence in _SENTENCE_SPLIT.split(flat):
            sentence = sentence.strip()
            if sentence:
                units.append(sentence)
    return units


def _is_heading(unit: str) -> bool:
    """Return True for a short title-like unit in a generic document.

    A heading starts a new chunk, so the policy text under it stays together
    and the heading does not sit at the end of the previous topic. This
    supports titles with or without a period, numbered headings, title case
    headings and all-caps headings.
    """
    stripped = unit.strip()
    if not stripped or len(stripped) > _TITLE_MAX_CHARS:
        return False
    if _TABLE_ROW.search(stripped):
        return False
    if _LIST_ITEM.match(stripped):
        # Numbered headings are handled below when no terminal punctuation.
        content = _LIST_ITEM.sub("", stripped, count=1).strip()
        if content.endswith((".", "!", "?")) or not content:
            return False
        stripped = content
    if stripped.endswith((".", "!", "?")):
        base = stripped[:-1].strip()
        if len(unit) > _HEADING_MAX_CHARS:
            return False
        words = base.split()
        if not words or len(words) > _HEADING_MAX_WORDS:
            return False
        if not unit[0].isupper():
            return False
        return not unit.lower().startswith(
            ("the ", "this ", "it ", "a ", "an ")
        )
    if stripped.endswith(":"):
        return _looks_like_title(stripped[:-1])
    return _looks_like_title(stripped)


def _section_title(unit: str) -> str:
    """Return a short clean section label for chunk metadata."""
    title = " ".join(unit.strip().rstrip(".:").split())
    return title[:120]


def _overlap_tail(chunk: str, overlap: int) -> str:
    """Return the end of a chunk to repeat at the start of the next chunk.

    The tail starts at a sentence start when one fits in the overlap.
    """
    if overlap <= 0 or not chunk:
        return ""
    tail = chunk[-overlap:]
    boundary = tail.find(". ")
    if 0 <= boundary < len(tail) - 2:
        candidate = tail[boundary + 2 :].strip()
        if candidate:
            return candidate
    if len(tail) < overlap:
        return tail.strip()
    # Cut at a word start, so the overlap does not begin mid-word.
    space = tail.find(" ")
    if 0 < space:
        return tail[space + 1 :].strip()
    return tail.strip()


def _pack_units(
    units: Sequence[str],
    chunk_size: int,
    overlap: int,
    initial_section: str = "",
) -> tuple[list[tuple[str, str]], str]:
    """Pack sentence units into chunks, starting a new chunk at a heading."""
    chunks: list[tuple[str, str]] = []
    current = ""
    section = initial_section
    current_section = initial_section

    for unit in units:
        if _is_heading(unit):
            if current:
                chunks.append((current, current_section))
            section = _section_title(unit)
            current = unit
            current_section = section
            continue

        if not current:
            current = unit
            current_section = section
            continue

        if len(current) + 1 + len(unit) <= chunk_size:
            current = f"{current} {unit}"
            continue

        chunks.append((current, current_section))
        tail = _overlap_tail(current, overlap)
        combined = f"{tail} {unit}" if tail else unit
        current = combined if len(combined) <= chunk_size else unit
        current_section = section

    if current:
        chunks.append((current, current_section))

    # A chunk that is only a heading is useful with the text that follows it.
    merged: list[tuple[str, str]] = []
    carry = ""
    carry_section = ""
    for chunk, chunk_section in chunks:
        if carry:
            combined = f"{carry} {chunk}"
            carry_is_heading = (
                _is_heading(carry) and _section_title(carry) == carry_section
            )
            can_merge = carry_section == chunk_section or carry_is_heading
            if can_merge and len(combined) <= chunk_size:
                chunk = combined
                chunk_section = chunk_section or carry_section
                carry = ""
            else:
                merged.append((carry, carry_section))
                carry = ""
        if len(chunk) < _MIN_CHUNK_CHARS:
            carry = chunk
            carry_section = chunk_section
            continue
        merged.append((chunk, chunk_section))
    if carry:
        previous_same_section = bool(
            merged and merged[-1][1] == carry_section
        )
        carry_is_heading = (
            _is_heading(carry) and _section_title(carry) == carry_section
        )
        if (
            merged
            and (previous_same_section or carry_is_heading)
            and len(merged[-1][0]) + 1 + len(carry) <= chunk_size
        ):
            previous_text, previous_section = merged[-1]
            merged[-1] = (
                f"{previous_text} {carry}",
                previous_section or carry_section,
            )
        else:
            merged.append((carry, carry_section))

    clean = [(text, value) for text, value in merged if text.strip()]
    return clean, section


def _chunk_page_with_sections(
    text: str,
    chunk_size: int,
    overlap: int,
    initial_section: str = "",
) -> tuple[list[tuple[str, str]], str]:
    """Chunk one page and keep the section label with each chunk."""
    cleaned = _clean_page_text(text)
    units = _sentences(cleaned)
    if not units:
        return [], initial_section

    # Text without usable sentence structure keeps the fixed-window behavior.
    if not any(len(unit) <= chunk_size for unit in units):
        windows = _split_text(text, chunk_size, overlap)
        return [(window, initial_section) for window in windows], initial_section

    # One overlong sentence (for example a long run of text with no full
    # stop) is cut into windows. The other sentences stay whole.
    expanded: list[str] = []
    for unit in units:
        if len(unit) > chunk_size:
            expanded.extend(_split_text(unit, chunk_size, overlap))
        else:
            expanded.append(unit)
    return _pack_units(expanded, chunk_size, overlap, initial_section)


def _chunk_page(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Chunk one page, returning only the chunk texts."""
    chunks, _ = _chunk_page_with_sections(text, chunk_size, overlap)
    return [chunk for chunk, _ in chunks]


def chunk_pages(
    pages: Sequence[Mapping[str, object]],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[ChunkRecord]:
    """Chunk page records from ``extract_text_from_pdf()``.

    Args:
        pages: Page records with ``filename``, ``page_number`` and ``text``.
            Extra keys, such as ``needs_ocr``, are ignored.
        chunk_size: Target chunk length in characters. Default 700.
        overlap: Shared characters between two chunks of the same page.
            Default 100. Must be smaller than ``chunk_size``.

    Returns:
        Chunk records with ``chunk_id``, ``filename``, ``page_number`` and
        ``text``. Chunk IDs are unique within one call.

    Raises:
        ValueError: ``chunk_size`` is not positive, ``overlap`` is negative,
            or ``overlap`` is not smaller than ``chunk_size``.
    """
    _validate_options(chunk_size, overlap)

    records: list[ChunkRecord] = []
    last_section = ""

    for index, page in enumerate(pages):
        # Validate metadata first, even for pages that will be skipped.
        filename, page_number = _validate_page_metadata(page, index)
        text = page.get("text") or ""

        if not isinstance(text, str) or not text.strip():
            # A page with no text has nothing to chunk. Do not make empty chunks.
            continue

        # Chunk this page only. The next page starts a new chunk sequence.
        page_chunks, last_section = _chunk_page_with_sections(
            text, chunk_size, overlap, last_section
        )
        for chunk_number, (chunk_text, section) in enumerate(
            page_chunks, start=1
        ):
            records.append(
                ChunkRecord(
                    chunk_id=f"{filename}::p{page_number}::c{chunk_number}",
                    filename=filename,
                    page_number=page_number,
                    section=section,
                    text=chunk_text,
                )
            )

    return records


class TextChunker:
    """Class wrapper that holds the chunk options."""

    def __init__(
        self,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap: int = DEFAULT_OVERLAP,
    ):
        _validate_options(chunk_size, overlap)
        self.chunk_size = chunk_size
        self.overlap = overlap

    def split(self, text: str) -> list[str]:
        """Split plain text into chunk strings, without metadata."""
        if not text.strip():
            return []
        return _split_text(text, self.chunk_size, self.overlap)

    def chunk_pages(
        self, pages: Sequence[Mapping[str, object]]
    ) -> list[ChunkRecord]:
        """Chunk page records with the options from the constructor."""
        return chunk_pages(pages, self.chunk_size, self.overlap)
