"""Round 25: session store — persistence contract tests."""

from agent_radar.store.db import get_connection, init_db
from agent_radar.store.sessions import (
    append_pair, create_session, delete_session, get_session,
    list_sessions, load_messages,
)


def _db(tmp_path):
    conn = get_connection(str(tmp_path / "s.db"))
    init_db(conn)
    return conn


def test_create_list_order_and_get(tmp_path):
    conn = _db(tmp_path)
    s1 = create_session(conn)
    s2 = create_session(conn)
    append_pair(conn, s1, "第一问", "答一")  # titles make both visible
    append_pair(conn, s2, "第二问", "答二")
    items = list_sessions(conn)
    assert len(items) == 2
    assert {i["id"] for i in items} == {s1, s2}
    assert get_session(conn, s1) is not None
    assert get_session(conn, "nope") is None


def test_append_pair_generates_title_and_advances_updated_at(tmp_path):
    conn = _db(tmp_path)
    sid = create_session(conn)
    append_pair(conn, sid, "我是 Java 后端想做 agent 开发,这是很长的第一条消息", "答")
    session = get_session(conn, sid)
    assert session["title"] == "我是 Java 后端想做 agent 开发,这是很长的第一条消息"[:40]
    msgs = load_messages(conn, sid)
    assert msgs == [
        {"role": "user", "content": "我是 Java 后端想做 agent 开发,这是很长的第一条消息"},
        {"role": "assistant", "content": "答"},
    ]
    # a second pair updates updated_at but not the title
    append_pair(conn, sid, "2", "2答")
    session2 = get_session(conn, sid)
    assert session2["title"] == session["title"]
    assert session2["updated_at"] >= session["updated_at"]


def test_delete_cascades_messages(tmp_path):
    conn = _db(tmp_path)
    sid = create_session(conn)
    append_pair(conn, sid, "q", "a")
    delete_session(conn, sid)
    assert get_session(conn, sid) is None
    assert load_messages(conn, sid) == []


def test_list_sessions_hides_untitled_rows(tmp_path):
    # Round 25 cleanup: a first-turn disconnect leaves an untitled
    # session row behind — list_sessions filters them (they would show
    # as "(无标题)" ghosts in the drawer).
    conn = _db(tmp_path)
    empty1 = create_session(conn)  # untitled (first-turn disconnect)
    sid = create_session(conn)
    append_pair(conn, sid, "有标题的会话", "答")
    items = list_sessions(conn)
    assert {i["id"] for i in items} == {sid}  # untitled row filtered


def test_append_pair_strictly_advances_updated_at(tmp_path, monkeypatch):
    # Round 25 cleanup: the old `>=` assertion never failed at second
    # resolution — pin the time source and assert a strict increase.
    import agent_radar.store.sessions as sessions_mod

    # The store stamps via time.strftime — pin THAT function.
    clock = {"t": 0}
    monkeypatch.setattr(
        sessions_mod.time, "strftime",
        lambda fmt: f"2027-01-02T10:00:{clock['t']:02d}")
    conn = _db(tmp_path)
    sid = create_session(conn)
    before = get_session(conn, sid)["updated_at"]
    clock["t"] = 1  # advance the pinned clock
    append_pair(conn, sid, "2", "2答")
    after = get_session(conn, sid)["updated_at"]
    assert after > before  # strict increase, not >=
