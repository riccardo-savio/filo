"""Notes REST API and the store's ownership guarantees."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.note import Author, NoteBlock, NoteSection
from app.schemas.llm import AddBlockOp, AddSectionOp, UpdateBlockOp
from app.schemas.notes import BlockPatch
from app.services import notes_store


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
