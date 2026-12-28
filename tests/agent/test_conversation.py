from agent_radar.agent.conversation import ConversationHistory


def test_appends_and_messages_round_trip():
    h = ConversationHistory()
    h.append_turn("q1", "a1")
    assert h.messages() == [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "a1"},
    ]


def test_compacts_on_pair_overflow_with_summary():
    h = ConversationHistory(max_pairs=3, keep_pairs=2,
                           summarizer=lambda text: "SUM:" + text[:10])
    for i in range(4):
        h.append_turn(f"q{i}", f"a{i}")
    msgs = h.messages()
    # summary message first, then the 2 kept pairs verbatim
    assert msgs[0]["role"] == "user"
    assert msgs[0]["content"].startswith("[历史摘要] SUM:")
    assert [m["content"] for m in msgs[1:]] == ["q2", "a2", "q3", "a3"]
    assert h.stats()["compactions"] == 1


def test_compacts_on_char_overflow_even_with_single_pair():
    h = ConversationHistory(max_pairs=100, keep_pairs=1, max_chars=50,
                           summarizer=None)
    h.append_turn("x" * 40, "y" * 40)   # single pair already over budget
    msgs = h.messages()
    assert "[历史摘要]" in msgs[0]["content"]


def test_summarizer_failure_degrades_mechanically():
    def boom(text):
        raise RuntimeError("llm down")

    h = ConversationHistory(max_pairs=2, keep_pairs=1, summarizer=boom)
    for i in range(3):
        h.append_turn(f"q{i}", f"a{i}")
    msgs = h.messages()  # must not raise
    assert msgs[0]["content"].startswith("[历史摘要]")
    assert "已省略" in msgs[0]["content"]


def test_repeated_compaction_does_not_run_away():
    h = ConversationHistory(max_pairs=4, keep_pairs=2, max_chars=10_000,
                           summarizer=lambda text: "摘要" * 300)
    for i in range(12):
        h.append_turn(f"q{i}", f"a{i}")
    msgs = h.messages()
    summary_len = len(msgs[0]["content"])
    assert summary_len <= 300 + len("[历史摘要] ")  # summary truncated to 300
    # Invariant: summary + at most max_pairs pairs kept (compaction fires
    # on EXCEEDING max_pairs; terminal state holds keep..max_pairs).
    assert len(msgs) <= 1 + 2 * 4
    assert len(msgs) >= 1 + 2 * 2
    assert h.stats()["compactions"] >= 2


def test_stats_counts_current_view():
    h = ConversationHistory()
    h.append_turn("ab", "cd")
    assert h.stats()["pairs"] == 1
    assert h.stats()["chars"] == 4  # current-view chars, not lifetime total
