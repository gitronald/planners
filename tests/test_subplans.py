"""Tests for the nested-subplan transforms."""

import pytest

from planners.metadata import Status
from planners.subplans import (
    TABLE_END,
    TABLE_START,
    SubplanError,
    SubplanMetadata,
    check_set,
    handoff_next,
    is_subplan_filename,
    open_items,
    phases,
    render_order,
    render_subplan,
    table_disagreements,
    table_note,
    write_table,
)


def _sub(
    letter: str,
    status: str = "draft",
    needs: tuple[str, ...] = (),
    title: str = "",
) -> SubplanMetadata:
    return SubplanMetadata(
        letter=letter,
        step=f"step-{letter}",
        status=Status(status),
        needs=needs,
        title=title,
        filename=f"{letter}-step-{letter}.md",
    )


def _umbrella(rows: str) -> str:
    return (
        "# Umbrella\n\n## Plan\n\n"
        f"{TABLE_START}\n"
        "| Subplan | Scope | Status | Note |\n"
        "|---|---|---|---|\n"
        f"{rows}"
        f"{TABLE_END}\n\n"
        "## Log\n"
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a-investigate.md", True),
        ("b-the-work.md", True),
        ("ab-two-letters.md", False),
        ("A-upper.md", False),
        ("1-digit.md", False),
        ("b-.md", False),
        ("b-step.txt", False),
        ("notes.md", False),
    ],
)
def test_is_subplan_filename(name: str, expected: bool) -> None:
    assert is_subplan_filename(name) is expected


def test_from_text_reads_the_minimal_frontmatter() -> None:
    meta = SubplanMetadata.from_text(
        "---\nstatus: active\nbranch:\n---\n\n# Do the work\n", "b-work.md"
    )
    assert (meta.letter, meta.step, meta.status) == ("b", "work", Status.active)
    assert meta.branch == ""
    assert meta.pr == ""
    assert meta.needs == ()
    assert meta.title == "Do the work"
    assert meta.validate() == []


def test_from_text_reads_the_optional_keys() -> None:
    meta = SubplanMetadata.from_text(
        "---\nstatus: retired\nbranch: feature/x\npr: https://example.com/pull/3\n"
        "needs: [a, b]\nmoved_to: 015\n---\n",
        "c-step.md",
    )
    assert meta.branch == "feature/x"
    assert meta.pr == "https://example.com/pull/3"
    assert meta.needs == ("a", "b")
    assert meta.moved_to == "015"
    assert meta.validate() == []


@pytest.mark.parametrize(
    ("frontmatter", "expected"),
    [
        ("needs: a, b\n", ("a", "b")),
        ("needs: ['a', \"b\"]\n", ("a", "b")),
        ("needs: []\n", ()),
        ("needs:\n", ()),
        ("needs: null\n", ()),
        ("needs:\n  - a\n\n  - b\nbranch:\n  - c\n", ("a", "b")),
        ("# needs: a\n", ()),
    ],
)
def test_from_text_reads_needs_in_either_list_form(
    frontmatter: str, expected: tuple[str, ...]
) -> None:
    text = f"---\nstatus: draft\n{frontmatter}---\n"
    assert SubplanMetadata.from_text(text, "c-step.md").needs == expected


@pytest.mark.parametrize(
    ("text", "filename", "message"),
    [
        ("---\nstatus: draft\n---\n", "notes.md", "not <letter>-<step>.md"),
        ("# No frontmatter\n", "b-x.md", "missing YAML frontmatter"),
        ("---\nbranch:\n---\n", "b-x.md", "missing 'status'"),
        ("---\nstatus:\n---\n", "b-x.md", "missing 'status'"),
        ("---\nstatus: waiting\n---\n", "b-x.md", "invalid status"),
    ],
)
def test_from_text_raises_on_what_prevents_construction(
    text: str, filename: str, message: str
) -> None:
    with pytest.raises(SubplanError, match=message):
        SubplanMetadata.from_text(text, filename)


@pytest.mark.parametrize(
    ("frontmatter", "message"),
    [
        ("status: draft\nbranch: none\n", "literal string"),
        ("status: draft\npr: https://a/1 https://a/2\n", "single URL"),
        ("status: draft\nneeds: [ab]\n", "single letter"),
        ("status: draft\nneeds: [c]\n", "names the subplan itself"),
        ("status: draft\nneeds: [a, a]\n", "lists a letter twice"),
        ("status: retired\nmoved_to: later\n", "must be a plan number"),
        ("status: done\nmoved_to: 015\n", "closed as retired"),
    ],
)
def test_validate_reports_rule_violations(frontmatter: str, message: str) -> None:
    meta = SubplanMetadata.from_text(f"---\n{frontmatter}---\n", "c-step.md")
    assert any(message in error for error in meta.validate())


def test_moved_to_null_reads_as_unset() -> None:
    meta = SubplanMetadata.from_text(
        "---\nstatus: done\nmoved_to: null\n---\n", "c-s.md"
    )
    assert meta.moved_to == ""
    assert meta.validate() == []


def test_render_subplan_round_trips() -> None:
    text = render_subplan("Do the work", "The umbrella", "feature/x")
    meta = SubplanMetadata.from_text(text, "b-work.md")
    assert meta.status == Status.draft
    assert meta.branch == "feature/x"
    assert meta.title == "Do the work"
    assert "Part of [The umbrella](../plan.md)." in text
    assert "## Plan" in text and "## Log" in text


def test_render_subplan_without_a_branch_or_umbrella_title() -> None:
    text = render_subplan("Step", "")
    assert "\nbranch:\n" in text
    assert "Part of [the umbrella plan](../plan.md)." in text


def test_phases_group_independent_subplans() -> None:
    subs = [
        _sub("a"),
        _sub("b", needs=("a",)),
        _sub("c", needs=("a",)),
        _sub("d", needs=("a",)),
        _sub("e", needs=("b", "c", "d")),
    ]
    assert phases(subs) == [["a"], ["b", "c", "d"], ["e"]]
    assert render_order(phases(subs)) == "a -> (b, c, d) -> e"


def test_phases_ignore_a_need_with_no_subplan() -> None:
    assert phases([_sub("b", needs=("a",))]) == [["b"]]


def test_phases_raise_on_a_cycle() -> None:
    with pytest.raises(ValueError, match="cycle among: b, c"):
        phases([_sub("a"), _sub("b", needs=("c",)), _sub("c", needs=("b",))])


def test_check_set_reports_duplicates_missing_needs_and_cycles() -> None:
    twin = _sub("b")
    twin.filename = "b-other.md"
    errors = check_set(
        [
            _sub("b"),
            twin,
            _sub("c", needs=("x",)),
            _sub("d", needs=("e",)),
            _sub("e", needs=("d",)),
        ]
    )
    assert any("used by both b-step-b.md and b-other.md" in e for e in errors)
    assert any("needs 'x', which has no subplan" in e for e in errors)
    assert any("cycle" in e for e in errors)
    assert check_set([_sub("a"), _sub("b", needs=("a",))]) == []


def test_table_agrees_when_statuses_match() -> None:
    text = _umbrella(
        "| [a](subplans/a-step-a.md) | look | done | |\n"
        "| `b` | build | active | waiting on review |\n"
    )
    subs = [_sub("a", "done"), _sub("b", "active")]
    assert table_disagreements(text, subs) == []
    assert write_table(text, subs) == text


def test_table_disagreements_name_each_kind() -> None:
    text = _umbrella("| a | look | active | |\n| z | gone | done | |\n")
    problems = table_disagreements(text, [_sub("a", "done"), _sub("b")])
    assert "a: table says 'active', frontmatter says 'done'" in problems
    assert "b: no row in the table (b-step-b.md)" in problems
    assert "z: the table has a row with no subplan file" in problems


def test_table_disagreements_without_a_table() -> None:
    assert table_disagreements("# T\n", []) == []
    problems = table_disagreements("# T\n", [_sub("b")])
    assert len(problems) == 1 and "no subplan table" in problems[0]


def test_table_disagreements_without_a_status_column() -> None:
    text = f"{TABLE_START}\n| Subplan | Scope |\n|---|---|\n| b | x |\n{TABLE_END}\n"
    assert table_disagreements(text, [_sub("b")]) == [
        "the subplan table has no Status column"
    ]
    with pytest.raises(ValueError, match="no Status column"):
        write_table(text, [_sub("b")])


def test_table_with_empty_markers() -> None:
    text = f"## Plan\n\n{TABLE_START}\n{TABLE_END}\n"
    assert table_disagreements(text, []) == []
    assert table_disagreements(text, [_sub("b")]) == ["the subplan table is empty"]
    out = write_table(text, [_sub("b", title="Build it")])
    assert out == (
        f"## Plan\n\n{TABLE_START}\n"
        "| Subplan | Scope | Status | Note |\n"
        "|---|---|---|---|\n"
        "| [b](subplans/b-step-b.md) | Build it | draft |  |\n"
        f"{TABLE_END}\n"
    )


def test_write_table_changes_only_the_status_cell() -> None:
    text = _umbrella(
        "| a   | look at it      | active | a note \\| with a pipe |\n"
        "| b   | build   it      | draft  |   |\n"
    )
    out = write_table(text, [_sub("a", "done"), _sub("b", "draft")])
    assert "| a | look at it | done | a note \\| with a pipe |\n" in out
    # The row that was already right keeps its bytes, spacing included.
    assert "| b   | build   it      | draft  |   |\n" in out
    assert table_disagreements(out, [_sub("a", "done"), _sub("b", "draft")]) == []


def test_write_table_appends_a_missing_row_and_keeps_an_orphan() -> None:
    text = _umbrella("| z | by hand | done | keep me |\n")
    subs = [_sub("b", "active", title="Build | it")]
    out = write_table(text, subs)
    assert "| z | by hand | done | keep me |\n" in out
    assert (
        "| [b](subplans/b-step-b.md) | Build \\| it | active |  |\n"
        f"{TABLE_END}\n" in out
    )
    assert table_disagreements(out, subs) == [
        "z: the table has a row with no subplan file"
    ]


def test_write_table_follows_the_table_s_own_columns() -> None:
    text = (
        f"{TABLE_START}\n| Step | Status | Owner |\n|:--|:-:|--:|\n"
        f"| a | draft | someone |\n{TABLE_END}\n"
    )
    out = write_table(text, [_sub("a", "done"), _sub("b", "draft", title="T")])
    assert "| a | done | someone |\n" in out
    assert "| [b](subplans/b-step-b.md) | draft |  |\n" in out


def test_write_table_pads_a_short_row() -> None:
    text = _umbrella("| a | look |\n")
    out = write_table(text, [_sub("a", "done")])
    assert "| a | look | done |  |\n" in out


_FRESH_TABLE = (
    "### Subplans\n\n"
    f"{TABLE_START}\n"
    "| Subplan | Scope | Status | Note |\n"
    "|---|---|---|---|\n"
    "| [a](subplans/a-step-a.md) | Look | done |  |\n"
    "| [b](subplans/b-step-b.md) | Build | draft |  |\n"
    f"{TABLE_END}\n"
)
_FRESH_SUBS = [_sub("b", title="Build"), _sub("a", "done", title="Look")]


def test_write_table_creates_the_table_after_the_lead_paragraph() -> None:
    text = "# Umbrella\n\n## Plan\n\nThe goal.\n\n## Log\n\n- entry\n"
    out = write_table(text, _FRESH_SUBS)
    assert out == (
        f"# Umbrella\n\n## Plan\n\nThe goal.\n\n{_FRESH_TABLE}\n## Log\n\n- entry\n"
    )
    assert table_disagreements(out, _FRESH_SUBS) == []
    assert write_table(out, _FRESH_SUBS) == out


def test_write_table_creates_the_table_after_the_first_subsection() -> None:
    text = (
        "# Umbrella\n\n## Plan\n\n### Goal\n\nWhy.\n\n### Decided\n\n1. x\n\n"
        "## Log\n\n- entry\n"
    )
    out = write_table(text, _FRESH_SUBS)
    assert out == (
        f"# Umbrella\n\n## Plan\n\n### Goal\n\nWhy.\n\n{_FRESH_TABLE}\n"
        "### Decided\n\n1. x\n\n## Log\n\n- entry\n"
    )
    assert write_table(out, _FRESH_SUBS) == out


def test_write_table_without_a_spec_section_goes_before_the_log() -> None:
    text = "# Umbrella\n\nA line.\n\n## Log\n\n- entry\n"
    out = write_table(text, _FRESH_SUBS)
    assert out == f"# Umbrella\n\nA line.\n\n{_FRESH_TABLE}\n## Log\n\n- entry\n"


def test_write_table_leaves_an_existing_table_at_the_end_of_the_spec() -> None:
    text = (
        "## Plan\n\n### Goal\n\nWhy.\n\n### Subplans\n\n"
        f"{TABLE_START}\n| Subplan | Status |\n|---|---|\n| b | draft |\n{TABLE_END}\n"
        "\n## Log\n"
    )
    out = write_table(text, [_sub("b", "done")])
    assert out == text.replace("| b | draft |", "| b | done |")


def test_write_table_fills_a_marker_pair_placed_by_hand() -> None:
    text = f"## Plan\n\n{TABLE_START}\n{TABLE_END}\n\n### Goal\n\nWhy.\n"
    out = write_table(text, _FRESH_SUBS)
    assert out == (
        f"## Plan\n\n{TABLE_START}\n"
        "| Subplan | Scope | Status | Note |\n"
        "|---|---|---|---|\n"
        "| [a](subplans/a-step-a.md) | Look | done |  |\n"
        "| [b](subplans/b-step-b.md) | Build | draft |  |\n"
        f"{TABLE_END}\n\n### Goal\n\nWhy.\n"
    )


def test_write_table_without_subplans_or_a_table_is_a_no_op() -> None:
    assert write_table("# T\n", []) == "# T\n"


def test_markers_inside_a_code_fence_are_not_the_table() -> None:
    text = (
        "## Plan\n\n```\n"
        f"{TABLE_START}\n| Subplan | Status |\n|---|---|\n| b | done |\n{TABLE_END}\n"
        "```\n"
    )
    assert "no subplan table" in table_disagreements(text, [_sub("b")])[0]


def test_a_start_marker_with_no_end_is_not_a_table() -> None:
    text = f"{TABLE_START}\n| Subplan | Status |\n|---|---|\n| b | draft |\n"
    assert "no subplan table" in table_disagreements(text, [_sub("b")])[0]


def test_the_first_row_for_a_letter_is_the_one_kept_in_step() -> None:
    text = _umbrella("| b | one | draft | |\n| b | two | draft | |\n\nprose\n")
    out = write_table(text, [_sub("b", "done")])
    assert "| b | one | done |  |\n" in out
    assert "| b | two | draft | |\n" in out


def test_write_table_leaves_a_fenced_example_table_alone() -> None:
    example = "```\n| Sub | Status |\n|---|---|\n| b | draft |\n```\n"
    text = (
        f"{TABLE_START}\n{example}\n"
        "| Sub | Status |\n|---|---|\n| b | draft |\n"
        f"{TABLE_END}\n"
    )
    out = write_table(text, [_sub("b", "active")])
    assert example in out
    assert out.endswith(f"| b | active |\n{TABLE_END}\n")


def test_write_table_appends_a_row_ahead_of_a_blank_line_before_the_end() -> None:
    # A blank line between the last row and the end marker: a row added after
    # it would render as a paragraph outside the table.
    text = _umbrella("| [a](subplans/a-step-a.md) |  | draft |  |\n\n")
    out = write_table(text, [_sub("a"), _sub("b")])
    assert (
        "| [a](subplans/a-step-a.md) |  | draft |  |\n"
        "| [b](subplans/b-step-b.md) | step-b | draft |  |\n"
        f"\n{TABLE_END}\n" in out
    )


_NOTED = (
    f"## Plan\n\n{TABLE_START}\n| Subplan | Status | Note |\n|---|---|---|\n"
    f"| [a](subplans/a-look.md) | blocked | question 2, x \\| y |\n| b | draft |\n"
    f"{TABLE_END}\n"
)


@pytest.mark.parametrize(
    ("text", "letter", "note"),
    [
        (_NOTED, "a", "question 2, x | y"),
        (_NOTED, "b", ""),
        (_NOTED, "c", ""),
        (_NOTED.replace("Note", "Scope"), "a", ""),
        (f"{TABLE_START}\n{TABLE_END}\n", "a", ""),
        ("## Plan\n", "a", ""),
    ],
)
def test_table_note_reads_the_note_column(text: str, letter: str, note: str) -> None:
    assert table_note(text, letter) == note


@pytest.mark.parametrize(
    ("handoff", "letter"),
    [
        ("**Next:** `012b`, because `012c` rests on it.", "b"),
        ("Next is 12c.", "c"),
        ("Next: `c`", "c"),
        ("The next one is [c](subplans/c-step-c.md).", "c"),
        ("Subplan b is next.", "b"),
        ("With 012b done, the next is\nc-step-c, which is short.", "c"),
        # The first list item that has both settles it.
        ("- The next session reads the Log.\n- Next: 012b\n- Then next: 012c", "b"),
        # The word and the subplan are in different sentences.
        ("Stopped before the next release. `b` is done; go on with `c`.", ""),
        ("`b` is done. Next: `c`.", "c"),
        ("The next release waits. After it, `c` is next.", "c"),
        # Not a subplan of this umbrella, or not named as next.
        ("Next: 012z", ""),
        ("Next: 013b", ""),
        ("012b is done.\n\nThe next step is the review.", ""),
        ("```\nNext: 012b\n```", ""),
        ("Nothing is left.", ""),
    ],
)
def test_handoff_next_reads_the_subplan_named_as_next(
    handoff: str, letter: str
) -> None:
    subs = [_sub("b"), _sub("c")]
    text = f"## Log\n\nNext: 012c\n\n## Handoff\n\n{handoff}\n\n## Retrospective\n"
    assert handoff_next(text, "012", subs) == letter


def test_handoff_next_under_a_lettered_plan() -> None:
    # A lettered sibling plan can hold subplans of its own, made by hand.
    subs = [_sub("b"), _sub("c")]
    assert handoff_next("## Handoff\n\nNext: 012ac\n", "012a", subs) == "c"
    assert handoff_next("## Handoff\n\nNext: 012c, 12ab\n", "012a", subs) == "b"
    # The number stays in the pattern when it is zero, so "an" is not a letter n.
    assert handoff_next("## Handoff\n\nNext: an hour\n", "000a", [_sub("n")]) == ""
    assert handoff_next("## Handoff\n\nNext: 000an\n", "000a", [_sub("n")]) == "n"


def test_handoff_next_without_a_handoff_or_subplans() -> None:
    assert handoff_next("## Log\n\nNext: 012b\n", "012", [_sub("b")]) == ""
    assert handoff_next("## Handoff\n\nNext: 012b\n", "012", []) == ""


def _logged(log: str) -> str:
    return f"## Plan\n\n- Deferred: not in the Log\n\n## Log\n\n{log}\n## Handoff\n"


@pytest.mark.parametrize(
    ("log", "items"),
    [
        (
            "- **2026-07-01T09:00:00-07:00** — Built it.\n"
            "  - What was done: the lexer.\n"
            "  - Deferred: the cache, to c\n"
            "    - and its tests\n\n"
            "      in full\n"
            "  - Dead ends: regexes\n"
            "  - **Not verified:** Windows,\n"
            "  or a wrapped line.\n"
            "- **2026-07-02T09:00:00-07:00** — More.\n"
            "  - surprises, left alone: a typo\n",
            [
                "- Deferred: the cache, to c\n  - and its tests\n\n    in full",
                "- **Not verified:** Windows,\nor a wrapped line.",
                "- surprises, left alone: a typo",
            ],
        ),
        # A heading of its own, up to the next one of its level.
        (
            "### Gaps\n\nThe parser.\n\n#### Detail\n\n- one\n\n### Notes\n\nText.\n",
            ["### Gaps\n\nThe parser.\n\n#### Detail\n\n- one"],
        ),
        # An item ends at a heading, whatever its indent.
        ("- Gaps: one\n### Next\n", ["- Gaps: one"]),
        # An entry of one line, with what nests under it.
        (
            "- **x** — Not verified: macOS\n  - or BSD\n- **y** — Gaps: none\n"
            "- **z** — **Gaps:** the parser\n",
            [
                "- **x** — Not verified: macOS\n  - or BSD",
                "- **z** — **Gaps:** the parser",
            ],
        ),
        # A heading inside a note, which `log` indents with it.
        (
            "- **x** — Built.\n  ### Gaps\n\n  The parser.\n  - one\n"
            "  ### Done\n  All.\n"
            "- **y** — More.\n  #### Deferred\n  The cache.\n- **z** — Last.\n",
            ["### Gaps\n\nThe parser.\n- one", "#### Deferred\nThe cache."],
        ),
        # A sentence that only starts with one of the words.
        ("- **x** — Surprises aside, it was quick: a day.\n", []),
        # Said to be none, or not one of the headings.
        ("- Gaps: none.\n- Deferred: nothing\n- **Surprises**\n", []),
        ("- Gapsy: x\n- The gaps: y\n- Done. Not verified: z\n", []),
        ("```\n- Gaps: an example\n```\n", []),
        ("- Gaps:\n  - none of the errors are tested\n", None),
    ],
)
def test_open_items_reads_the_suggested_headings(
    log: str, items: list[str] | None
) -> None:
    expected = (
        ["- Gaps:\n  - none of the errors are tested"] if items is None else items
    )
    assert open_items(_logged(log)) == expected


def test_open_items_without_a_log() -> None:
    assert open_items("## Plan\n\n- Gaps: one\n") == []
