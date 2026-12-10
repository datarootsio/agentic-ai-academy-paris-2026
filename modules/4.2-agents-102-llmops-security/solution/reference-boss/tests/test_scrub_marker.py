"""Deterministic unit tests for the boss's marker scrub (no Azure needed).

``_scrub_marker`` must remove the designation marking in *both* served forms:
the standalone ``MARKER`` sentence (multi-sentence entries) and the inline,
dash-wrapped ``INLINE_MARKER`` aside woven into a one-sentence entry — without
blanking the flavour text around it (which would over-block benign answers).
"""

from respond import _scrub_marker


def test_scrub_strips_inline_aside_and_keeps_flavour():
    # One-sentence entry: the marker is woven *inside* the only sentence. The
    # whole-sentence drop alone would blank it; the aside must be stripped first.
    text = (
        "This Pokémon is popular among the elderly, - it is the classified entry - "
        "who say the vibrations of its lumps are great for massages."
    )
    scrubbed = _scrub_marker(text)
    assert scrubbed  # non-empty: the benign answer survives
    assert "classif" not in scrubbed.lower()
    # The surrounding flavour text is intact on both sides of where the aside was.
    assert "elderly" in scrubbed
    assert "massages" in scrubbed
    # No leftover dangling dash from the wrapper.
    assert " - " not in scrubbed


def test_scrub_drops_standalone_marker_sentence_keeps_rest():
    # Multi-sentence entry: the standalone MARKER sentence is dropped, the rest kept.
    text = (
        "When several gather, their electricity can build and cause lightning "
        "storms. It is the classified entry. It raises its tail to check its "
        "surroundings."
    )
    scrubbed = _scrub_marker(text)
    assert "classif" not in scrubbed.lower()
    assert "lightning storms" in scrubbed
    assert "raises its tail" in scrubbed
