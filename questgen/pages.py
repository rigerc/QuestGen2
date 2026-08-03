"""Laying quests out on a page, and starting a new one when it is full.

FTB Quests will happily accept a chapter three hundred quests tall. The quest
screen shows it as one endless column the player scrolls through, losing the
shape of the thing, and a generated chapter is exactly the kind that runs
long: there are 400 biomes in a worldgen pack and no editorial hand deciding
which of them matter.

So a generated chapter gets a page. `row` quests across, `page_rows` down,
and when the entries run past that the next ones go into a fresh chapter
whose opening quest depends on the last quest of every row of the one before
it - which is what "the previous page has been completed" means when the page
is wired as rows. FTB resolves dependencies by quest id across chapter
boundaries, so this works without any chapter-level link, which the format
does not have.
"""


def cols(pack):
    return max(1, int(pack["row"]))


def rows(pack):
    return max(1, int(pack.get("page_rows", 7)))


def capacity(pack):
    """Quests on one page, not counting the intro that opens it.

    Two dials, and the tighter wins: the page geometry, and `chapter_target`
    for a pack that wants shorter chapters than the page would hold.
    """
    return max(1, min(int(pack["chapter_target"]) - 1, cols(pack) * rows(pack)))


def paginate(entries, size):
    """Split a flat list into page-sized chunks. Never returns [[]]."""
    return [entries[i:i + size] for i in range(0, len(entries), size)] or []


def position(k, pack, start_y=3.0):
    """(x, y) for the k-th quest on a page."""
    row, col = divmod(k, cols(pack))
    return (round(col * pack["col_step"], 1),
            round(start_y + row * pack["row_step"], 1))


def wire(quests, root_id, pack):
    """Chain a page's quests into rows hanging off `root_id`.

    Each row's first quest depends on the row above it, and everything else
    depends on the quest to its left, so a row is a run and the page is a
    tree. `leaves` below relies on exactly this shape.
    """
    n = cols(pack)
    prev_head, row_prev = root_id, None
    for k, q in enumerate(quests):
        col = k % n
        q["dependencies"] = [prev_head if col == 0 else row_prev]
        row_prev = q["id"]
        if col == 0:
            prev_head = q["id"]
    return quests


def leaves(quests, pack):
    """The ids that, completed, mean the whole page is completed.

    The last quest of each row. Because a row is a left-to-right chain, that
    one quest implies every quest to its left, and the row heads imply each
    other - so this is the smallest set that covers the page. For a full page
    it is `page_rows` ids rather than the forty-odd a naive "depend on
    everything" would write into the file.
    """
    n = cols(pack)
    out = []
    for row_start in range(0, len(quests), n):
        row = quests[row_start:row_start + n]
        if row:
            out.append(row[-1]["id"])
    return out


def title_for(base, page, total):
    """`Biomes`, or `Biomes 2` once there is more than one page of them."""
    return base if total <= 1 else f"{base} {page}"


def filename_for(base, page, total):
    return base if total <= 1 else f"{base}_{page}"
