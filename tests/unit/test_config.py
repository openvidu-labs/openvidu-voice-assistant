from jarvis.config import Config


def test_defaults(monkeypatch):
    for key in ("AGENT_CONFIG_FILE", "JARVIS_LLM_MODEL", "JARVIS_TTS_SPEED"):
        monkeypatch.delenv(key, raising=False)
    cfg = Config.load()
    assert cfg.language == "en"
    assert cfg.tts_speed == 1.0


def test_env_wins_over_agent_file(tmp_path, monkeypatch):
    agent_file = tmp_path / "agent-jarvis.yaml"
    agent_file.write_text(
        "docker_image: x\njarvis:\n  llm_model: from-file\n  tts_voice_es: ef_dora\n  tts_speed: 1.2\n"
    )
    monkeypatch.setenv("AGENT_CONFIG_FILE", str(agent_file))
    monkeypatch.setenv("JARVIS_LLM_MODEL", "from-env")
    monkeypatch.delenv("JARVIS_TTS_VOICE_ES", raising=False)
    monkeypatch.delenv("JARVIS_TTS_SPEED", raising=False)
    cfg = Config.load()
    assert cfg.llm_model == "from-env"
    assert cfg.tts_voice_es == "ef_dora"
    assert cfg.tts_speed == 1.2


def test_empty_values_keep_defaults(monkeypatch):
    monkeypatch.delenv("AGENT_CONFIG_FILE", raising=False)
    monkeypatch.setenv("JARVIS_STT_MODEL", "")
    assert Config.load().stt_model == "whisper"


def test_language_normalization_and_texts():
    from jarvis import prompts

    assert prompts.normalize("en-GB") == "en"
    assert prompts.normalize("ES") == "es"
    assert prompts.normalize(None) == "en"
    assert prompts.normalize("fr", default="es") == "es"
    en, es = prompts.texts("en"), prompts.texts("es")
    assert "English" in en.instructions and en.note_prefix in en.instructions
    assert "español" in es.instructions and es.note_prefix in es.instructions
    assert "{result}" in en.task_completed and "{result}" in es.task_completed


def test_each_piece_has_its_own_endpoint_and_key(tmp_path, monkeypatch):
    for name in ("LLM", "STT", "TTS"):
        for setting in ("BASE_URL", "API_KEY", "MODEL"):
            monkeypatch.delenv(f"JARVIS_{name}_{setting}", raising=False)
    agent_file = tmp_path / "agent-jarvis.yaml"
    agent_file.write_text(
        "jarvis:\n"
        "  llm_base_url: https://llm/v1\n  llm_api_key: k1\n"
        "  stt_base_url: https://stt/v1\n  stt_api_key: k2\n"
        "  tts_base_url: https://tts/v1\n  tts_api_key: k3\n"
    )
    monkeypatch.setenv("AGENT_CONFIG_FILE", str(agent_file))
    cfg = Config.load()
    assert (cfg.llm_base_url, cfg.llm_api_key) == ("https://llm/v1", "k1")
    assert (cfg.stt_base_url, cfg.stt_api_key) == ("https://stt/v1", "k2")
    assert (cfg.tts_base_url, cfg.tts_api_key) == ("https://tts/v1", "k3")
