from agent_radar.config import ensure_utf8_stdout, load_config


def test_ensure_utf8_stdout_fixes_gbk_console():
    import io
    import sys

    # Simulate a GBK stdout that cannot encode the warning emoji.
    fake = io.TextIOWrapper(io.BytesIO(), encoding="gbk")
    original = sys.stdout
    sys.stdout = fake
    try:
        raised = False
        try:
            sys.stdout.write("switch ⚠️\n")
        except UnicodeEncodeError:
            raised = True
        assert raised, "GBK stream should reject the emoji before the fix"

        ensure_utf8_stdout()
        sys.stdout.write("switch ⚠️ ok\n")  # must not raise now
    finally:
        sys.stdout = original
        fake.close()


def test_load_config_reads_env(monkeypatch):
    monkeypatch.setenv("ZHIPU_API_KEY", "k")
    monkeypatch.setenv("GITHUB_TOKEN", "g")
    monkeypatch.setenv("AGENT_RADAR_MODEL", "glm-4-plus")
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.zhipu_api_key == "k"
    assert cfg.github_token == "g"
    assert cfg.model == "glm-4-plus"
    assert cfg.max_iterations == 8


def test_load_config_default_models_are_current_generation(monkeypatch):
    # Defaults must track the live API lineup (glm-5.x era, V4.1-era
    # DeepSeek); stale ids silently degrade or fail server-side.
    monkeypatch.delenv("AGENT_RADAR_MODEL", raising=False)
    monkeypatch.delenv("AGENT_RADAR_DEEPSEEK_MODEL", raising=False)
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.model == "glm-5.3"
    assert cfg.deepseek_model == "deepseek-flash"


def test_load_config_reads_deepseek(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "ds-key")
    monkeypatch.setenv("AGENT_RADAR_DEEPSEEK_MODEL", "deepseek-v4-pro")
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.deepseek_api_key == "ds-key"
    assert cfg.deepseek_model == "deepseek-v4-pro"


def test_load_config_deepseek_defaults_to_none(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.deepseek_api_key is None
    assert cfg.deepseek_model == "deepseek-flash"


def test_load_config_reads_smtp(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.qq.com")
    monkeypatch.setenv("SMTP_PORT", "465")
    monkeypatch.setenv("SMTP_USER", "u@q.com")
    monkeypatch.setenv("SMTP_PASS", "pass")
    monkeypatch.setenv("EMAIL_TO", "to@x.com")
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.smtp_host == "smtp.qq.com"
    assert cfg.smtp_port == 465
    assert cfg.smtp_user == "u@q.com"
    assert cfg.smtp_pass == "pass"
    assert cfg.email_to == "to@x.com"


def test_load_config_smtp_defaults_none(monkeypatch):
    for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"):
        monkeypatch.delenv(k, raising=False)
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.smtp_host is None
    assert cfg.smtp_port == 0
    assert cfg.email_to is None


def test_load_config_route_model(monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_ROUTE_MODEL", "glm-4-flash")
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.route_model == "glm-4-flash"
    monkeypatch.delenv("AGENT_RADAR_ROUTE_MODEL", raising=False)
    cfg = load_config(env_file="/does/not/exist")
    assert cfg.route_model == ""
