import sqlite3

from fastapi import APIRouter, HTTPException, Request, Response

from backend.db import read_db, write_db
from backend.record_store import check_edit, delete, one, save, wire
from backend.records import (
    append_source,
    facts_changed,
    official_row,
    same_name_profiles,
    tenure_row,
    tenure_wire,
    write_profile,
    write_research,
    write_tenure,
)
from backend.records_models import (
    ArchiveInput,
    GroupInput,
    ManualInput,
    NoteInput,
    OfficialInput,
    ResearchInput,
    ResearchPreconditions,
    ShortName,
    new_id,
    now,
    parse,
)
from backend.relations import relation_snapshot

router = APIRouter(prefix="/api")


def detail(conn: sqlite3.Connection, identifier: str) -> dict:
    public = official_row(conn, identifier)
    private = conn.execute(
        "SELECT * FROM official_research WHERE official_id=?", (identifier,)
    ).fetchone()
    research = ResearchInput().model_dump() if private is None else wire(private)
    research.pop("official_id", None)
    return {
        **public,
        **research,
        "tenures": [
            tenure_wire(row)
            for row in conn.execute(
                "SELECT * FROM tenures WHERE official_id=? ORDER BY start_ym DESC, id",
                (identifier,),
            )
        ],
        "tenure_groups": [
            group_wire(row)
            for row in conn.execute(
                "SELECT * FROM tenure_groups WHERE official_id=? ORDER BY start_ym DESC, id",
                (identifier,),
            )
        ],
    }


def split_profile(payload: dict) -> tuple[dict, dict]:
    public, private = {}, {}
    for key, value in payload.items():
        (private if key in ResearchInput.model_fields else public)[key] = value
    return public, private


@router.get("/officials")
def list_officials(request: Request):
    with relation_snapshot(request) as conn:
        return {
            "items": [
                wire(row) for row in conn.execute("SELECT * FROM officials ORDER BY name, id")
            ]
        }


@router.post("/officials", status_code=201)
def create_official(request: Request, payload: dict, skip_recompute: bool = False):
    with write_db(request) as conn:
        identifier = new_id()
        public, private = split_profile(payload)
        write_profile(conn, identifier, public)
        if private:
            write_research(conn, identifier, private)
        if not skip_recompute:
            facts_changed(conn, same_name_profiles(conn, official_row(conn, identifier)))
        return detail(conn, identifier)


@router.get("/officials/{identifier}")
def get_official(request: Request, identifier: str):
    with relation_snapshot(request) as conn:
        return detail(conn, identifier)


@router.patch("/officials/{identifier}")
def change_official(request: Request, identifier: str, payload: dict, skip_recompute: bool = False):
    with write_db(request) as conn:
        previous = official_row(conn, identifier)
        expected_profile = payload.pop("expected", None)
        expected = parse(ResearchPreconditions, payload.pop("expected_research", {}))
        public, private = split_profile(payload)
        check_edit(previous, public, expected_profile, set(OfficialInput.model_fields))
        if private or expected.model_fields_set:
            write_research(conn, identifier, private, expected=expected)
        if public:
            write_profile(conn, identifier, public, existing=previous)
        if public and not skip_recompute:
            if public.keys() & {"name", "aliases"}:
                facts_changed(
                    conn, same_name_profiles(conn, previous, official_row(conn, identifier))
                )
            else:
                facts_changed(conn, {identifier})
        return detail(conn, identifier)


@router.post("/officials/{identifier}/topics")
def add_topic(request: Request, identifier: str, body: dict[str, ShortName]):
    if set(body) != {"topic"}:
        raise HTTPException(422, "请输入专题名称")
    with write_db(request) as conn:
        official_row(conn, identifier)
        row = conn.execute(
            "SELECT topics_json FROM official_research WHERE official_id=?",
            (identifier,),
        ).fetchone()
        topics = wire(row)["topics"] if row else []
        result = write_research(conn, identifier, {"topics": [*topics, body["topic"]]})
        return {"topics": result["topics"]}


@router.delete("/officials/{identifier}", status_code=204)
def remove_official(request: Request, identifier: str):
    with write_db(request) as conn:
        related = same_name_profiles(conn, official_row(conn, identifier))
        delete(conn, "officials", identifier)
        facts_changed(conn, related)
    return Response(status_code=204)


@router.get("/officials/{identifier}/tenures")
def list_tenures(request: Request, identifier: str):
    with relation_snapshot(request) as conn:
        return {"items": detail(conn, identifier)["tenures"]}


@router.post("/officials/{identifier}/tenures", status_code=201)
def create_tenure(request: Request, identifier: str, payload: dict, skip_recompute: bool = False):
    with write_db(request) as conn:
        official_row(conn, identifier)
        tenure_id = new_id()
        write_tenure(conn, identifier, tenure_id, payload, manual=True)
        if not skip_recompute:
            facts_changed(conn, {identifier})
        return tenure_row(conn, identifier, tenure_id)


@router.get("/officials/{identifier}/tenures/{tenure_id}")
def get_tenure(request: Request, identifier: str, tenure_id: str):
    with relation_snapshot(request) as conn:
        return tenure_row(conn, identifier, tenure_id)


@router.patch("/officials/{identifier}/tenures/{tenure_id}")
def change_tenure(request: Request, identifier: str, tenure_id: str, payload: dict):
    with write_db(request) as conn:
        previous = tenure_row(conn, identifier, tenure_id)
        write_tenure(conn, identifier, tenure_id, payload, existing=previous, manual=True)
        facts_changed(conn, {identifier})
        return tenure_row(conn, identifier, tenure_id)


@router.delete("/officials/{identifier}/tenures/{tenure_id}", status_code=204)
def remove_tenure(request: Request, identifier: str, tenure_id: str):
    with write_db(request) as conn:
        tenure_row(conn, identifier, tenure_id)
        delete(conn, "tenures", tenure_id)
        facts_changed(conn, {identifier})
    return Response(status_code=204)


def group_wire(row: sqlite3.Row | dict) -> dict:
    data = dict(row)
    data.update(is_current=bool(data["is_current"]), is_manual=bool(data["is_manual"]))
    return data


def group_row(conn: sqlite3.Connection, identifier: str, group_id: str) -> dict:
    return group_wire(
        one(
            conn,
            "SELECT * FROM tenure_groups WHERE official_id=? AND id=?",
            (identifier, group_id),
            "任期组不存在",
        )
    )


def write_group(
    conn: sqlite3.Connection,
    identifier: str,
    group_id: str,
    data: GroupInput,
    *,
    update: bool,
) -> dict:
    ids = sorted(set(data.tenure_ids))
    for tenure_id in ids:
        tenure_row(conn, identifier, tenure_id)
    save(
        conn,
        "tenure_groups",
        group_id,
        {
            **data.model_dump(exclude={"tenure_ids"}),
            "official_id": identifier,
            "is_manual": True,
        },
        update=update,
    )
    conn.execute(
        "UPDATE tenures SET tenure_group_id=NULL, group_split=1 WHERE tenure_group_id=?",
        (group_id,),
    )
    conn.executemany(
        "UPDATE tenures SET tenure_group_id=?, group_split=0 WHERE official_id=? AND id=?",
        [(group_id, identifier, tenure_id) for tenure_id in ids],
    )
    facts_changed(conn, {identifier})
    return group_row(conn, identifier, group_id)


@router.post("/officials/{identifier}/tenure-groups", status_code=201)
def create_group(request: Request, identifier: str, data: GroupInput):
    with write_db(request) as conn:
        official_row(conn, identifier)
        return write_group(conn, identifier, new_id(), data, update=False)


@router.patch("/officials/{identifier}/tenure-groups/{group_id}")
def change_group(request: Request, identifier: str, group_id: str, changes: dict):
    with write_db(request) as conn:
        previous = group_row(conn, identifier, group_id)
        ids = [
            row[0]
            for row in conn.execute(
                "SELECT id FROM tenures WHERE tenure_group_id=?",
                (group_id,),
            )
        ]
        data = parse(
            GroupInput,
            {
                "label": previous["label"],
                "rank_override": previous["rank_override"],
                "tenure_ids": ids,
                **changes,
            },
        )
        return write_group(conn, identifier, group_id, data, update=True)


@router.delete("/officials/{identifier}/tenure-groups/{group_id}", status_code=204)
def remove_group(request: Request, identifier: str, group_id: str):
    with write_db(request) as conn:
        group_row(conn, identifier, group_id)
        conn.execute("UPDATE tenures SET group_split=1 WHERE tenure_group_id=?", (group_id,))
        delete(conn, "tenure_groups", group_id)
        facts_changed(conn, {identifier})
    return Response(status_code=204)


@router.get("/officials/{identifier}/sources")
def list_sources(request: Request, identifier: str):
    with read_db(request) as conn:
        official_row(conn, identifier)
        return {
            "items": [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM source_documents WHERE official_id=? ORDER BY fetched_at DESC, id",
                    (identifier,),
                )
            ]
        }


@router.post("/officials/{identifier}/sources", status_code=201)
def create_source(request: Request, identifier: str, data: ArchiveInput):
    with write_db(request) as conn:
        official_row(conn, identifier)
        return append_source(conn, identifier, data.model_dump())


def note_row(conn: sqlite3.Connection, identifier: str, note_id: str) -> dict:
    return one(
        conn,
        "SELECT * FROM research_notes WHERE official_id=? AND id=?",
        (identifier, note_id),
        "研判笔记不存在",
    )


@router.get("/officials/{identifier}/notes")
def list_notes(request: Request, identifier: str):
    with read_db(request) as conn:
        official_row(conn, identifier)
        return {
            "items": [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM research_notes WHERE official_id=? ORDER BY created_at DESC, rowid DESC",
                    (identifier,),
                )
            ]
        }


@router.get("/officials/{identifier}/notes/{note_id}")
def get_note(request: Request, identifier: str, note_id: str):
    with read_db(request) as conn:
        return note_row(conn, identifier, note_id)


@router.post("/officials/{identifier}/notes", status_code=201)
def create_note(request: Request, identifier: str, data: NoteInput):
    with write_db(request) as conn:
        official_row(conn, identifier)
        note_id = new_id()
        stamp = now()
        save(
            conn,
            "research_notes",
            note_id,
            {
                "official_id": identifier,
                "content_md": data.content_md,
                "created_at": stamp,
                "updated_at": stamp,
            },
            update=False,
        )
        return note_row(conn, identifier, note_id)


@router.patch("/officials/{identifier}/notes/{note_id}")
def change_note(request: Request, identifier: str, note_id: str, data: NoteInput):
    with write_db(request) as conn:
        note_row(conn, identifier, note_id)
        save(
            conn,
            "research_notes",
            note_id,
            {
                "content_md": data.content_md,
                "updated_at": now(),
            },
            update=True,
        )
        return note_row(conn, identifier, note_id)


@router.delete("/officials/{identifier}/notes/{note_id}", status_code=204)
def remove_note(request: Request, identifier: str, note_id: str):
    with write_db(request) as conn:
        note_row(conn, identifier, note_id)
        delete(conn, "research_notes", note_id)
    return Response(status_code=204)


def relation_row(conn: sqlite3.Connection, identifier: str) -> dict:
    return one(conn, "SELECT * FROM manual_relations WHERE id=?", (identifier,), "人工关系不存在")


def write_relation(
    conn: sqlite3.Connection,
    identifier: str,
    data: ManualInput,
    *,
    previous: dict | None = None,
) -> dict:
    a, b = data.official_a_id, data.official_b_id
    direction = data.direction
    if a == b:
        raise HTTPException(422, "请为人工关系选择两位不同的人物")
    if a > b:
        a, b = b, a
        direction = {"a_to_b": "b_to_a", "b_to_a": "a_to_b", "undirected": "undirected"}[direction]
    affected = {a, b}
    if previous:
        affected.update((previous["official_a_id"], previous["official_b_id"]))
    for official_id in affected:
        official_row(conn, official_id)
    try:
        save(
            conn,
            "manual_relations",
            identifier,
            {
                **data.model_dump(),
                "official_a_id": a,
                "official_b_id": b,
                "direction": direction,
                "updated_at": now(),
            },
            update=previous is not None,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "该人物对已存在同类型人工关系") from None
    return relation_row(conn, identifier)


@router.get("/manual-relations")
def list_relations(request: Request, official_id: str | None = None):
    with read_db(request) as conn:
        if official_id:
            official_row(conn, official_id)
            rows = conn.execute(
                "SELECT * FROM manual_relations WHERE official_a_id=? OR official_b_id=? "
                "ORDER BY updated_at DESC, id",
                (official_id, official_id),
            )
        else:
            rows = conn.execute("SELECT * FROM manual_relations ORDER BY updated_at DESC, id")
        return {"items": [dict(row) for row in rows]}


@router.post("/manual-relations", status_code=201)
def create_relation(request: Request, data: ManualInput):
    with write_db(request) as conn:
        return write_relation(conn, new_id(), data)


@router.patch("/manual-relations/{identifier}")
def change_relation(request: Request, identifier: str, changes: dict):
    with write_db(request) as conn:
        previous = relation_row(conn, identifier)
        data = parse(
            ManualInput,
            {
                **{k: v for k, v in previous.items() if k in ManualInput.model_fields},
                **changes,
            },
        )
        return write_relation(conn, identifier, data, previous=previous)


@router.delete("/manual-relations/{identifier}", status_code=204)
def remove_relation(request: Request, identifier: str):
    with write_db(request) as conn:
        delete(conn, "manual_relations", identifier)
    return Response(status_code=204)
