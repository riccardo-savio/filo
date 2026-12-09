"""Notes REST API and the store's ownership guarantees."""

import threading
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.mock_llm import MockLLMAdapter
from app.models.note import Author, NoteBlock, NoteSection
from app.models.session import Session as SessionModel
from app.prompts import notes as notes_prompt
from app.schemas.llm import AddBlockOp, AddSectionOp, UpdateBlockOp, parse_notes
from app.schemas.notes import BlockPatch
from app.services import notes_store
from app.services.checklist_store import mark_ended
from app.services.note_rules import NoteChanges, normalize


def _session(client: TestClient) -> str:
    return client.post("/api/sessions", json={"title": "Call", "items": []}).json()[
        "id"
    ]


def _section(client: TestClient, session_id: str, title: str = "Perimetro") -> str:
    r = client.post(f"/api/sessions/{session_id}/notes/sections", json={"title": title})
    assert r.status_code == 200
    return r.json()["id"]


def _block(client: TestClient, session_id: str, section_id: str, text: str) -> str:
    r = client.post(
        f"/api/sessions/{session_id}/notes/blocks",
        json={"section_id": section_id, "text": text},
    )
    assert r.status_code == 200
    return r.json()["id"]


def _seed_llm_block(db: Session, session_id: str, section_id: str) -> str:
    block_id = str(uuid.uuid4())
    db.add(
        NoteBlock(
            id=block_id,
            session_id=session_id,
            section_id=section_id,
            text="dal modello",
            order=0,
            author=Author.LLM,
        )
    )
    db.commit()
    return block_id


def test_user_block_crud_roundtrip(client: TestClient) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _block(client, sid, sec, "Prima nota")

    r = client.patch(f"/api/notes/blocks/{bid}", json={"text": "Seconda nota"})
    assert r.status_code == 200
    assert r.json()["text"] == "Seconda nota"
    assert r.json()["author"] == "user"

    assert client.delete(f"/api/notes/blocks/{bid}").status_code == 204
    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert notes[0]["title"] == "Perimetro"
    assert notes[0]["blocks"] == []


def test_editing_llm_block_makes_it_user_owned(client: TestClient, db: Session) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _seed_llm_block(db, sid, sec)

    r = client.patch(f"/api/notes/blocks/{bid}", json={"text": "corretto"})

    assert r.json()["author"] == "user"


def test_deleting_llm_block_tombstones_it(client: TestClient, db: Session) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _seed_llm_block(db, sid, sec)

    assert client.delete(f"/api/notes/blocks/{bid}").status_code == 204

    db.expire_all()
    row = db.get(NoteBlock, bid)
    assert row is not None and row.deleted is True
    assert client.get(f"/api/sessions/{sid}/notes").json()[0]["blocks"] == []


def test_renaming_section_makes_it_user_owned(client: TestClient, db: Session) -> None:
    sid = _session(client)
    section_id = str(uuid.uuid4())
    db.add(
        NoteSection(
            id=section_id, session_id=sid, title="Vecchio", order=0, author=Author.LLM
        )
    )
    db.commit()

    r = client.patch(f"/api/notes/sections/{section_id}", json={"title": "Nuovo"})

    assert r.status_code == 200
    assert r.json()["title"] == "Nuovo"
    assert r.json()["author"] == "user"


def test_patch_index_moves_block_within_and_across_sections(
    client: TestClient,
) -> None:
    sid = _session(client)
    sec = _section(client, sid, "Uno")
    other = _section(client, sid, "Due")
    a = _block(client, sid, sec, "a")
    _block(client, sid, sec, "b")
    c = _block(client, sid, sec, "c")

    client.patch(f"/api/notes/blocks/{c}", json={"index": 0})
    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert [b["text"] for b in notes[0]["blocks"]] == ["c", "a", "b"]

    r = client.patch(f"/api/notes/blocks/{a}", json={"section_id": other, "index": 0})
    assert r.json()["author"] == "user"
    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert [b["text"] for b in notes[0]["blocks"]] == ["c", "b"]
    assert [b["order"] for b in notes[0]["blocks"]] == [0, 1]
    assert [b["text"] for b in notes[1]["blocks"]] == ["a"]


def test_notes_mutations_on_ended_session_are_409(client: TestClient) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _block(client, sid, sec, "nota")
    client.post(f"/api/sessions/{sid}/end")

    assert (
        client.post(
            f"/api/sessions/{sid}/notes/sections", json={"title": "X"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/sessions/{sid}/notes/blocks",
            json={"section_id": sec, "text": "x"},
        ).status_code
        == 409
    )
    assert (
        client.patch(f"/api/notes/blocks/{bid}", json={"text": "y"}).status_code == 409
    )
    assert client.delete(f"/api/notes/blocks/{bid}").status_code == 409
    assert (
        client.patch(f"/api/notes/sections/{sec}", json={"title": "Z"}).status_code
        == 409
    )


def test_unknown_block_is_404(client: TestClient) -> None:
    assert client.patch("/api/notes/blocks/nope", json={"text": "x"}).status_code == 404
    assert client.delete("/api/notes/blocks/nope").status_code == 404
    assert (
        client.patch("/api/notes/sections/nope", json={"title": "x"}).status_code == 404
    )


def test_blank_title_or_text_is_400(client: TestClient) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    assert (
        client.post(
            f"/api/sessions/{sid}/notes/sections", json={"title": "  "}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/sessions/{sid}/notes/blocks", json={"section_id": sec, "text": ""}
        ).status_code
        == 400
    )


def test_apply_llm_ops_rechecks_ownership_at_write_time(
    client: TestClient, db: Session
) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _seed_llm_block(db, sid, sec)

    stale = notes_store.load_state(sid)
    assert stale.blocks[0].author == Author.LLM
    notes_store.patch_block(bid, BlockPatch(text="testo utente"))

    changes = notes_store.apply_llm_ops(
        sid, [UpdateBlockOp(op="update_block", block=bid, text="riscritto")], {}
    )

    assert changes.dropped
    assert changes.empty()
    db.expire_all()
    row = db.get(NoteBlock, bid)
    assert row is not None and row.text == "testo utente"


def test_apply_llm_ops_creates_sections_and_blocks_and_skips_ended(
    client: TestClient,
) -> None:
    sid = _session(client)
    ops = [
        AddSectionOp(op="add_section", ref="s1", title="Decisioni"),
        AddBlockOp(op="add_block", section="s1", text="Si parte lunedi"),
    ]
    changes = notes_store.apply_llm_ops(sid, ops, {})
    assert not changes.empty()
    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert notes[0]["title"] == "Decisioni"
    assert notes[0]["blocks"][0]["author"] == "llm"

    client.post(f"/api/sessions/{sid}/end")
    ended = notes_store.apply_llm_ops(
        sid, [AddSectionOp(op="add_section", ref="s2", title="Altro")], {}
    )
    assert ended.empty() and ended.dropped


# ------------------------------------------- user decisions the LLM must respect


async def _mock_notes_cycle(session_id: str, transcript: str) -> None:
    """One notes cycle as the runtime runs it, with the mock LLM."""
    state = notes_store.load_state(session_id)
    aliases = notes_prompt.make_aliases(state)
    raw = await MockLLMAdapter().chat_json(
        notes_prompt.build_messages(state, aliases, transcript)
    )
    ops = parse_notes(raw)
    assert ops is not None
    notes_store.apply_llm_ops(session_id, ops, aliases)


def _seed_llm_text(db: Session, session_id: str, section_id: str, text: str) -> str:
    block_id = str(uuid.uuid4())
    db.add(
        NoteBlock(
            id=block_id,
            session_id=session_id,
            section_id=section_id,
            text=text,
            order=0,
            author=Author.LLM,
        )
    )
    db.commit()
    return block_id


def _tombstones(db: Session, session_id: str) -> list[str]:
    db.expire_all()
    return [
        b.text
        for b in db.scalars(
            select(NoteBlock).where(
                NoteBlock.session_id == session_id, NoteBlock.deleted.is_(True)
            )
        )
    ]


BUDGET = "Il budget massimo sono centomila euro."


def test_edited_llm_text_cannot_be_readded(client: TestClient, db: Session) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _seed_llm_text(db, sid, sec, BUDGET)

    notes_store.patch_block(bid, BlockPatch(text="Budget max 120k euro"))
    changes = notes_store.apply_llm_ops(
        sid,
        [
            AddBlockOp(
                op="add_block",
                section=sec,
                text="il budget massimo sono centomila euro!",
            )
        ],
        {},
    )

    assert changes.empty() and changes.dropped
    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert [b["text"] for b in notes[0]["blocks"]] == ["Budget max 120k euro"]


def test_edit_tombstones_each_old_text_once(client: TestClient, db: Session) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _seed_llm_text(db, sid, sec, "Prima versione")

    notes_store.patch_block(bid, BlockPatch(text="prima versione!"))  # same text
    assert _tombstones(db, sid) == []
    notes_store.patch_block(bid, BlockPatch(text="Seconda versione"))
    notes_store.patch_block(bid, BlockPatch(text="Prima versione"))
    notes_store.patch_block(bid, BlockPatch(text="Seconda versione"))

    assert sorted(normalize(t) for t in _tombstones(db, sid)) == [
        "prima versione",
        "seconda versione",
    ]
    row = db.get(NoteBlock, bid)
    assert row is not None and row.text == "Seconda versione"


async def test_mock_does_not_readd_an_edited_line(
    client: TestClient, db: Session
) -> None:
    sid = _session(client)
    sec = _section(client, sid, "Appunti")
    bid = _seed_llm_text(db, sid, sec, BUDGET)

    notes_store.patch_block(bid, BlockPatch(text="Budget max 120k euro"))
    await _mock_notes_cycle(sid, f"{BUDGET} Poi ne parliamo dopo con calma.")

    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert [b["text"] for b in notes[0]["blocks"]] == [
        "Budget max 120k euro",
        "Poi ne parliamo dopo con calma.",
    ]


def test_renaming_a_section_remembers_its_previous_titles(
    client: TestClient,
) -> None:
    sid = _session(client)
    sec = _section(client, sid, "Appunti")

    notes_store.rename_section(sec, "appunti!")  # same title: nothing to remember
    notes_store.rename_section(sec, "Note mie")
    notes_store.rename_section(sec, "Mie note")

    state = notes_store.load_state(sid)
    assert state.sections[0].title == "Mie note"
    assert state.sections[0].previous_titles == ("appunti!", "Note mie")


async def test_mock_adds_into_a_renamed_section(client: TestClient) -> None:
    sid = _session(client)
    await _mock_notes_cycle(sid, "Il go-live è previsto a marzo.")
    sec = client.get(f"/api/sessions/{sid}/notes").json()[0]["id"]
    notes_store.rename_section(sec, "Note mie")

    await _mock_notes_cycle(sid, "Domani mandiamo il preventivo aggiornato al cliente.")

    notes = client.get(f"/api/sessions/{sid}/notes").json()
    assert [s["title"] for s in notes] == ["Note mie"]
    assert [b["text"] for b in notes[0]["blocks"]] == [
        "Il go-live è previsto a marzo.",
        "Domani mandiamo il preventivo aggiornato al cliente.",
    ]


# ------------------------------------------------------------- write ordering


def test_user_edit_during_llm_resolve_is_not_overwritten(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _session(client)
    sec = _section(client, sid)
    bid = _seed_llm_block(db, sid, sec)
    resolve = notes_store.resolve_llm_ops
    user = threading.Thread(
        target=notes_store.patch_block, args=(bid, BlockPatch(text="mio testo"))
    )

    def racing(*args: Any) -> NoteChanges:
        # The user's edit arrives while the LLM's ops are being resolved: it
        # must wait for the LLM write and then win.
        user.start()
        user.join(timeout=0.2)
        return resolve(*args)

    monkeypatch.setattr(notes_store, "resolve_llm_ops", racing)
    notes_store.apply_llm_ops(
        sid, [UpdateBlockOp(op="update_block", block=bid, text="LLM testo")], {}
    )
    user.join(timeout=5)

    assert not user.is_alive()
    db.expire_all()
    row = db.get(NoteBlock, bid)
    assert row is not None
    assert (row.text, row.author) == ("mio testo", Author.USER)


def test_end_waits_for_an_in_flight_llm_write(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _session(client)
    resolve = notes_store.resolve_llm_ops
    ender = threading.Thread(target=mark_ended, args=(sid,))
    ended_during_resolve: list[bool] = []

    def racing(*args: Any) -> NoteChanges:
        ender.start()
        ender.join(timeout=0.2)
        ended_during_resolve.append(not ender.is_alive())
        return resolve(*args)

    monkeypatch.setattr(notes_store, "resolve_llm_ops", racing)
    changes = notes_store.apply_llm_ops(
        sid,
        [
            AddSectionOp(op="add_section", ref="n1", title="Tempi"),
            AddBlockOp(op="add_block", section="n1", text="Go-live a marzo"),
        ],
        {},
    )
    ender.join(timeout=5)

    assert ended_during_resolve == [False]
    assert not changes.empty()
    db.expire_all()
    sess = db.get(SessionModel, sid)
    assert sess is not None and sess.ended_at is not None
    late = notes_store.apply_llm_ops(
        sid, [AddSectionOp(op="add_section", ref="n2", title="Altro")], {}
    )
    assert late.empty() and late.dropped
