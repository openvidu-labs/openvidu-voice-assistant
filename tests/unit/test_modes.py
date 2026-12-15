"""The two start modes: what scripts/dev-config.sh exports, and when demo.sh refuses."""

import http.server
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
API = {
    "JARVIS_API_LLM_URL": "https://llm/v1", "JARVIS_API_LLM_KEY": "k-llm", "JARVIS_API_LLM_MODEL": "m-llm",
    "JARVIS_API_STT_URL": "https://stt/v1", "JARVIS_API_STT_KEY": "k-stt", "JARVIS_API_STT_MODEL": "m-stt",
    "JARVIS_API_TTS_URL": "https://tts/v1", "JARVIS_API_TTS_KEY": "k-tts", "JARVIS_API_TTS_MODEL": "m-tts",
    "JARVIS_API_TTS_VOICE_EN": "v-en",
}


@pytest.fixture
def repo(tmp_path):
    """The scripts alone, with a docker that records its calls instead of running them."""
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    (tmp_path / "bin").mkdir()
    stub(tmp_path, "docker", f'echo "$*" >> {tmp_path}/docker.log')
    return tmp_path


def stub(repo: Path, name: str, body: str) -> None:
    path = repo / "bin" / name
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def run(repo: Path, command: str, env: dict | None = None) -> subprocess.CompletedProcess:
    base = {"PATH": f"{repo / 'bin'}:/usr/bin:/bin", "HOME": str(repo)}
    return subprocess.run(["bash", "-c", command], cwd=repo, env=base | (env or {}),
                          capture_output=True, text=True, timeout=60, check=False)


def config(repo: Path, env: dict | None = None, before: str = "") -> dict[str, str]:
    out = run(repo, f"{before} source scripts/dev-config.sh && env", env)
    assert out.returncode == 0, out.stderr
    return dict(line.split("=", 1) for line in out.stdout.splitlines() if line.startswith("JARVIS_"))


def test_local_is_the_default_and_ignores_the_api_settings(repo):
    cfg = config(repo, API)
    assert cfg["JARVIS_MODELS"] == "local" and cfg["JARVIS_LANGUAGE"] == "en"
    for name in ("LLM", "STT", "TTS"):
        assert cfg[f"JARVIS_{name}_BASE_URL"].startswith("http://localhost:")
        assert cfg[f"JARVIS_{name}_API_KEY"] == "local"
    assert cfg["JARVIS_EXECUTOR_WARM_UP"] == "1"


def test_api_mode_keeps_the_three_endpoints_apart(repo):
    cfg = config(repo, API | {"JARVIS_MODELS": "api"})
    for name in ("LLM", "STT", "TTS"):
        assert cfg[f"JARVIS_{name}_BASE_URL"] == f"https://{name.lower()}/v1"
        assert cfg[f"JARVIS_{name}_API_KEY"] == f"k-{name.lower()}"
        assert cfg[f"JARVIS_{name}_MODEL"] == f"m-{name.lower()}"
    # Hermes shares the LLM's API, and Spanish falls back to the only voice there is.
    assert cfg["JARVIS_EXECUTOR_BASE_URL"] == "https://llm/v1"
    assert (cfg["JARVIS_EXECUTOR_API_KEY"], cfg["JARVIS_EXECUTOR_MODEL"]) == ("k-llm", "m-llm")
    assert cfg["JARVIS_TTS_VOICE_ES"] == "v-en"
    assert cfg["JARVIS_EXECUTOR_WARM_UP"] == "0"  # it would be billed


def test_switching_modes_in_one_shell_leaves_nothing_behind(repo):
    before = "source scripts/dev-config.sh; export JARVIS_MODELS=api; source scripts/dev-config.sh; export JARVIS_MODELS=local;"
    assert config(repo, API, before) == config(repo, API | {"JARVIS_MODELS": "local"})


def test_local_file_is_read_parsed_and_overridden_by_the_environment(repo):
    (repo / "jarvis.local").write_text(
        "# comment\nJARVIS_MODELS=api\n"
        'JARVIS_API_LLM_KEY="quoted=key"\nexport JARVIS_API_STT_KEY=from-file\n'
        f"JARVIS_API_TTS_KEY=$(touch {repo}/executed)\nPATH=/nowhere\n"
    )
    cfg = config(repo, {"JARVIS_API_STT_KEY": "from-env"})
    assert cfg["JARVIS_MODELS"] == "api"
    assert cfg["JARVIS_LLM_API_KEY"] == "quoted=key"
    assert cfg["JARVIS_STT_API_KEY"] == "from-env"
    assert not (repo / "executed").exists()
    # Sourced again after an edit: the file's new value counts.
    edit = "source scripts/dev-config.sh; echo JARVIS_API_LLM_KEY=new > jarvis.local;"
    assert config(repo, before=edit)["JARVIS_API_LLM_KEY"] == "new"


def gpu(repo: Path, free: int, used: str = "") -> None:
    stub(repo, "nvidia-smi", f'case "$*" in *query-gpu*) echo {free} ;; *) printf "{used}" ;; esac')


def meminfo(repo: Path, mib: int) -> dict[str, str]:
    (repo / "meminfo").write_text(f"MemAvailable: {mib * 1024} kB\n")
    return {"JARVIS_MEMINFO": str(repo / "meminfo")}


@pytest.mark.parametrize(("vram", "ram", "reason"), [
    (6000, 64000, "not enough GPU memory: 6000 MiB free"),
    (24000, 8000, "not enough RAM: 8000 MiB available"),
])
def test_local_mode_refuses_what_does_not_fit_and_points_to_api_mode(repo, vram, ram, reason):
    gpu(repo, vram)
    out = run(repo, "scripts/demo.sh up local", meminfo(repo, ram))
    assert out.returncode == 1
    assert reason in out.stderr and "scripts/demo.sh up api" in out.stderr
    started = (repo / "docker.log").read_text() if (repo / "docker.log").exists() else ""
    assert "up" not in started.split() and "build" not in started.split()


def test_local_mode_without_a_gpu(repo):
    stub(repo, "nvidia-smi", "exit 9")
    out = run(repo, "scripts/demo.sh up", meminfo(repo, 64000))
    assert out.returncode == 1 and "sees no NVIDIA GPU" in out.stderr


def test_memory_of_a_running_demo_counts_as_free(repo):
    gpu(repo, 600, used="111, 2600\\n222, 4400\\n333, 500\\n")
    stub(repo, "docker", 'case "$2" in jarvis-speech) printf "PID\\n111\\n" ;; jarvis-llama) printf "PID\\n222\\n" ;; esac')
    out = run(repo, "scripts/check-local.sh --no-files", meminfo(repo, 64000))
    assert "GPU memory:" not in out.stderr  # 600 + 2600 + 4400 is enough; 333 is not ours


def test_api_mode_lists_what_is_missing(repo):
    env = {k: v for k, v in API.items() if k != "JARVIS_API_TTS_KEY"}
    out = run(repo, "scripts/demo.sh up api", env)
    assert out.returncode == 1
    assert out.stderr.count("is not set") == 1 and "JARVIS_API_TTS_KEY is not set" in out.stderr


def test_api_mode_refuses_a_rejected_key_and_never_prints_it(repo):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.headers["Authorization"] == "Bearer good"
            self.send_response(200 if ok else 401)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{os.uname().nodename}:{server.server_port}/v1"
    stub(repo, "curl", f'exec /usr/bin/curl --resolve "*:{server.server_port}:127.0.0.1" "$@"')
    env = API | {f"JARVIS_API_{n}_URL": url for n in ("LLM", "STT", "TTS")}
    env |= {"JARVIS_API_LLM_KEY": "good", "JARVIS_API_STT_KEY": "s3cret", "JARVIS_API_TTS_KEY": "good",
            "JARVIS_API_TTS_URL": "http://localhost:1/v1"}
    out = run(repo, "scripts/demo.sh up api", env)
    server.shutdown()
    assert out.returncode == 1
    assert "JARVIS_API_STT_KEY is not accepted" in out.stderr and "s3cret" not in out.stderr + out.stdout
    assert "JARVIS_API_TTS_URL is http://localhost:1/v1" in out.stderr  # unreachable from a container
    assert "JARVIS_API_LLM" not in out.stderr
