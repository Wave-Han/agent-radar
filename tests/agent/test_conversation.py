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


def test_compacts_on_char_overflow_dropping_oldest():
    # Char budget with multiple pairs: oldest dropped into the summary,
    # latest pair kept verbatim (floor of 1 in the char path).
    h = ConversationHistory(max_pairs=100, keep_pairs=1, max_chars=50,
                           summarizer=None)
    h.append_turn("short", "ok")          # 8 chars — under budget alone
    h.append_turn("x" * 40, "y" * 40)     # view now 88 > 50 → compact
    msgs = h.messages()
    assert msgs[0]["content"].startswith("[历史摘要]")
    assert [m["content"] for m in msgs[1:]] == ["x" * 40, "y" * 40]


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


def test_single_huge_pair_is_kept_verbatim():
    # Char-budget floor: a single oversized pair must stay verbatim
    # (never summarized away) — the latest exchange is the most relevant
    # context for "接着刚才说". Overshoot is bounded by one turn.
    h = ConversationHistory(max_pairs=100, keep_pairs=1, max_chars=50,
                           summarizer=None)
    h.append_turn("x" * 40, "y" * 40)
    assert h.messages() == [
        {"role": "user", "content": "x" * 40},
        {"role": "assistant", "content": "y" * 40},
    ]
    assert h.stats()["compactions"] == 0


def test_empty_llm_summary_degrades_to_mechanical_note():
    # An LLM returning empty must not produce an empty "[历史摘要] " that
    # silently drops the compacted turns — mechanical note instead.
    h = ConversationHistory(max_pairs=2, keep_pairs=1,
                           summarizer=lambda t: "")
    for i in range(3):
        h.append_turn(f"q{i}", f"a{i}")
    msgs = h.messages()
    assert "已省略" in msgs[0]["content"]
