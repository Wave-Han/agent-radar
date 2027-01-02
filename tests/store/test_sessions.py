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
