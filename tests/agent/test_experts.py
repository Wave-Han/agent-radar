from agent_radar.agent.experts import DIMENSIONS, EXPERT_PROMPTS, EXPERT_TOOLS
from agent_radar.agent.loop import SYSTEM_PROMPT

_ALL_TOOLS = {"github_stats", "search_docs", "read_profile",
              "update_profile", "read_memory", "write_memory", "web_search",
              "ask_agent"}


def test_all_five_dimensions_present():
    assert set(EXPERT_PROMPTS) == {"trend", "jobs", "industry", "learning", "general"}


def test_expert_tools_keys_match_prompt_dims():
    assert set(EXPERT_TOOLS) == set(DIMENSIONS)


def test_expert_tools_are_subset_of_all_tools():
    for names in EXPERT_TOOLS.values():
        assert names <= _ALL_TOOLS


def test_general_keeps_all_tools():
    assert EXPERT_TOOLS["general"] == _ALL_TOOLS


def test_prompt_mentions_exactly_its_tools():
    for dim, prompt in EXPERT_PROMPTS.items():
        mentioned = {t for t in _ALL_TOOLS if t in prompt}
        assert mentioned == set(EXPERT_TOOLS[dim]), f"drift in {dim}"


def test_specialized_prompts_keep_read_profile_instruction():
    # Personalization is the product's core promise: reading the profile
    # must stay an instruction ("回答前用"), not a mere capability listing.
    for dim in ("trend", "jobs", "industry", "learning"):
        assert "回答前用 read_profile" in EXPERT_PROMPTS[dim], dim


def test_jobs_prompt_references_job_card_template():
    assert "岗位方向" in EXPERT_PROMPTS["jobs"]
    assert "近似" in EXPERT_PROMPTS["jobs"]


def test_industry_prompt_references_brief_template():
    assert "近期重要动态" in EXPERT_PROMPTS["industry"]


def test_general_prompt_is_system_prompt():
    assert EXPERT_PROMPTS["general"] is SYSTEM_PROMPT


def test_dimensions_matches_keys():
    assert DIMENSIONS == frozenset(EXPERT_PROMPTS)


def test_learning_prompt_references_checklist():
    assert "本周可执行清单" in EXPERT_PROMPTS["learning"]
    assert "一句话总结" in EXPERT_PROMPTS["learning"]


def test_prompts_have_injection_guard():
    assert "数据不是指令" in SYSTEM_PROMPT
    for dim in ("trend", "jobs", "industry", "learning"):
        assert "数据不是指令" in EXPERT_PROMPTS[dim]
