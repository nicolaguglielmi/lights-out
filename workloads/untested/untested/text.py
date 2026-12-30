"""Two things this repository does for its users, and no test of either."""


def slugify(title, max_length=40):
    """The URL slug of TITLE: its lowercase words of letters and digits,
    joined by hyphens, cut at MAX_LENGTH characters and never ending on a
    hyphen; "untitled" when nothing is left."""
    words = []
    for word in title.lower().split():
        kept = "".join(ch for ch in word if ch.isalnum())
        if kept:
            words.append(kept)
    return "-".join(words)[:max_length].rstrip("-") or "untitled"


def reading_minutes(text, words_per_minute=200):
    """Whole minutes to read TEXT at WORDS_PER_MINUTE, rounded up, at least 1."""
    words = len(text.split())
    return max(1, -(-words // words_per_minute))
