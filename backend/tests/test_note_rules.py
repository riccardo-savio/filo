"""Ownership rules for live notes: the LLM never touches what the user touched."""

from app.models.note import Author
from app.schemas.llm import (
    AddBlockOp,
    AddSectionOp,
    DeleteBlockOp,
    NoteOp,
    UpdateBlockOp,
)
from app.services.note_rules import (
    BlockState,
    NewBlock,
    NewSection,
    NotesState,
    SectionState,
    TextUpdate,
    normalize,
    resolve_llm_ops,
)

S = SectionState(id="S", title="Perimetro", order=0, author=Author.LLM)
L = BlockState("L", "S", "Testo LLM.", 0, Author.LLM, False)
L2 = BlockState("L2", "S", "Altro testo LLM.", 1, Author.LLM, False)
U = BlockState("U", "S", "Testo utente.", 2, Author.USER, False)
D = BlockState("D", "S", "Go-live a marzo.", 3, Author.LLM, True)
ALIASES = {"b1": "L", "b2": "L2", "b3": "U", "b4": "D", "s1": "S"}


def state(*blocks: BlockState) -> NotesState:
    return NotesState(sections=[S], blocks=list(blocks))


def test_llm_can_update_and_delete_its_own_block() -> None:
    ops: list[NoteOp] = [
        UpdateBlockOp(op="update_block", block="b1", text="nuovo"),
        DeleteBlockOp(op="delete_block", block="b2"),
    ]
    changes = resolve_llm_ops(state(L, L2), ops, ALIASES)
    assert changes.updates == [TextUpdate("L", "nuovo")]
    assert changes.removals == ["L2"]
    assert changes.dropped == []


def test_ops_on_user_deleted_or_unknown_blocks_are_dropped() -> None:
    ops: list[NoteOp] = [
        UpdateBlockOp(op="update_block", block="b3", text="x"),
        UpdateBlockOp(op="update_block", block="b4", text="y"),
        DeleteBlockOp(op="delete_block", block="b3"),
        UpdateBlockOp(op="update_block", block="b99", text="z"),
    ]
    changes = resolve_llm_ops(state(L, U, D), ops, ALIASES)
    assert changes.empty()
    assert len(changes.dropped) == 4


def test_add_block_appends_after_last_block_of_section() -> None:
    ops: list[NoteOp] = [
        AddBlockOp(op="add_block", section="s1", text="Uno."),
        AddBlockOp(op="add_block", section="s1", text="Due."),
    ]
    changes = resolve_llm_ops(state(L, U), ops, ALIASES)
    assert changes.new_blocks == [
        NewBlock("S", "Uno.", 3),
        NewBlock("S", "Due.", 4),
    ]


def test_add_block_into_new_section_ref() -> None:
    ops: list[NoteOp] = [
        AddSectionOp(op="add_section", ref="n1", title="Tempi"),
        AddBlockOp(op="add_block", section="n1", text="Consegna a giugno."),
    ]
    changes = resolve_llm_ops(state(L), ops, ALIASES)
    assert changes.new_sections == [NewSection("n1", "Tempi", 1)]
    assert changes.new_blocks == [NewBlock("n1", "Consegna a giugno.", 0)]


def test_add_section_matching_existing_title_reuses_it() -> None:
    ops: list[NoteOp] = [
        AddSectionOp(op="add_section", ref="n1", title="perimetro"),
        AddBlockOp(op="add_block", section="n1", text="Nuovo."),
    ]
    changes = resolve_llm_ops(state(L), ops, ALIASES)
    assert changes.new_sections == []
    assert changes.new_blocks == [NewBlock("S", "Nuovo.", 1)]


def test_readding_user_deleted_text_is_dropped() -> None:
    ops: list[NoteOp] = [
        AddBlockOp(op="add_block", section="s1", text="go-live a  marzo"),
    ]
    changes = resolve_llm_ops(state(D), ops, ALIASES)
    assert changes.empty()
    assert len(changes.dropped) == 1


def test_duplicate_of_existing_block_is_dropped() -> None:
    ops: list[NoteOp] = [AddBlockOp(op="add_block", section="s1", text="TESTO utente")]
    changes = resolve_llm_ops(state(U), ops, ALIASES)
    assert changes.empty()
    assert len(changes.dropped) == 1


def test_update_after_delete_in_same_batch_is_dropped() -> None:
    ops: list[NoteOp] = [
        DeleteBlockOp(op="delete_block", block="b1"),
        UpdateBlockOp(op="update_block", block="b1", text="tardi"),
    ]
    changes = resolve_llm_ops(state(L), ops, ALIASES)
    assert changes.removals == ["L"]
    assert changes.updates == []
    assert len(changes.dropped) == 1


def test_normalize() -> None:
    assert normalize("  Perché,  così! ") == "perche cosi"


def test_normalize_ignores_internal_punctuation() -> None:
    assert normalize("Go-live a marzo.") == normalize("go live, a  marzo")


def test_tombstone_blocks_text_differing_in_punctuation() -> None:
    ops: list[NoteOp] = [
        AddBlockOp(op="add_block", section="s1", text="go live, a marzo")
    ]
    changes = resolve_llm_ops(state(D), ops, ALIASES)
    assert changes.empty()
    assert len(changes.dropped) == 1


def test_text_that_normalizes_to_empty_is_dropped() -> None:
    ops: list[NoteOp] = [
        AddBlockOp(op="add_block", section="s1", text="..."),
        UpdateBlockOp(op="update_block", block="b1", text="?!"),
    ]
    changes = resolve_llm_ops(state(L), ops, ALIASES)
    assert changes.empty()
    assert len(changes.dropped) == 2


def test_tombstone_text_stays_blocked_after_twin_block_is_updated() -> None:
    twin = BlockState("L", "S", "go-live a marzo", 0, Author.LLM, False)
    ops: list[NoteOp] = [
        UpdateBlockOp(op="update_block", block="b1", text="Altro."),
        AddBlockOp(op="add_block", section="s1", text="Go-live a marzo."),
    ]
    changes = resolve_llm_ops(state(twin, D), ops, ALIASES)
    assert changes.updates == [TextUpdate("L", "Altro.")]
    assert changes.new_blocks == []
    assert len(changes.dropped) == 1


def test_add_section_with_a_previous_title_maps_to_the_renamed_section() -> None:
    renamed = SectionState(
        id="S",
        title="Note mie",
        order=0,
        author=Author.USER,
        previous_titles=("Appunti",),
    )
    ops: list[NoteOp] = [
        AddSectionOp(op="add_section", ref="n1", title="appunti"),
        AddBlockOp(op="add_block", section="n1", text="Nuovo."),
    ]
    changes = resolve_llm_ops(NotesState(sections=[renamed], blocks=[L]), ops, {})
    assert changes.new_sections == []
    assert changes.new_blocks == [NewBlock("S", "Nuovo.", 1)]


def test_current_title_wins_over_another_sections_previous_title() -> None:
    renamed = SectionState("R", "Note mie", 0, Author.USER, ("Appunti",))
    fresh = SectionState("A", "Appunti", 1, Author.USER)
    ops: list[NoteOp] = [
        AddSectionOp(op="add_section", ref="n1", title="Appunti"),
        AddBlockOp(op="add_block", section="n1", text="Nuovo."),
    ]
    changes = resolve_llm_ops(NotesState(sections=[renamed, fresh], blocks=[]), ops, {})
    assert changes.new_sections == []
    assert changes.new_blocks == [NewBlock("A", "Nuovo.", 0)]
