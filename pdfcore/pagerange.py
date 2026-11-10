"""Turn typed page ranges like "1-3, 7, 9-" into 0-based page numbers."""


def parse_ranges(text: str, page_count: int) -> list[int]:
    """Blank or "all" = every page. Order as typed, duplicates kept."""
    text = text.strip().lower()
    if text in ("", "all"):
        return list(range(page_count))
    pages = []
    for part in text.split(","):
        part = part.strip()
        first, dash, last = part.partition("-")
        try:
            a = int(first)
            b = (int(last) if last.strip() else page_count) if dash else a
        except ValueError:
            raise ValueError(
                f'"{part}" is not a page number or range. Type pages like 1-3, 7, 9-.'
            ) from None
        for n in (a, b):
            if not 1 <= n <= page_count:
                raise ValueError(f"Page {n} does not exist. This file has {page_count} pages.")
        if a > b:
            raise ValueError(f'"{part}" runs backwards. Type the lower page first, like {b}-{a}.')
        pages.extend(range(a - 1, b))
    return pages


def format_ranges(pages: list[int]) -> str:
    """0-based page numbers back to typed form: [0, 1, 2, 4] -> "1-3, 5" (what parse_ranges reads)."""
    out, pages = [], sorted(set(pages))
    i = 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        out.append(str(pages[i] + 1) if i == j else f"{pages[i] + 1}-{pages[j] + 1}")
        i = j + 1
    return ", ".join(out)
