"""Remove blocks that a CV template repeats on every page (header, sidebar).

Design templates print the same contact block or skills sidebar on each page, and the parser
interleaves the copy with that page's experience. A copy adds nothing, costs tokens and can
split a bullet in two, so its quote could never be verified. Only *blocks* go: a single line
can repeat for real (the same city under two jobs, a page footer), while a run of several
lines identical to earlier pages is a copy. Language-agnostic: lines are compared as text.
"""

# Shortest run of consecutive repeated lines treated as a copied block. A repeated header
# (name, phone, email, address) is four lines; no real content repeated that much.
MIN_REPEATED_RUN = 4


def drop_repeated_blocks(pages: list[str]) -> list[str]:
    """The pages with every block already printed on an earlier page removed from later ones."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for page in pages:
        lines = page.splitlines()
        drop = _repeated_runs(lines, seen)
        seen.update(line.strip() for line in lines if line.strip())
        if drop:
            page = "\n".join(line for i, line in enumerate(lines) if i not in drop)
        cleaned.append(page)  # a page with nothing to drop stays byte for byte the same
    return cleaned


def _repeated_runs(lines: list[str], seen: set[str]) -> set[int]:
    """Indexes of the lines in runs of at least MIN_REPEATED_RUN lines that are all in `seen`.

    Blank lines are skipped, not counted: the parser puts them between its text boxes, so a
    copied block arrives with blank lines inside it.
    """
    drop: set[int] = set()
    run: list[int] = []
    for i, line in enumerate(lines + [""]):  # the sentinel closes a run at the end
        text = line.strip()
        if text and text in seen:
            run.append(i)
        elif text or i == len(lines):
            if len(run) >= MIN_REPEATED_RUN:
                drop.update(run)
            run = []
    return drop
