import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "deploy" / "vllm" / "docker-compose.vllm.yml"
ENV_EXAMPLE = ROOT / "deploy" / "compose" / ".env.example"


def _overlay() -> dict:
    return yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))


def _command_value(service: dict, flag: str) -> str:
    command = service["command"]
    return command[command.index(flag) + 1]


def test_overlay_only_defines_vllm_and_api():
    assert set(_overlay()["services"]) == {"vllm", "api"}


def test_api_wired_to_vllm():
    services = _overlay()["services"]
    vllm = services["vllm"]
    env = services["api"]["environment"]

    assert env["IDCA_LLM_ENABLED"] == "true"
    assert env["IDCA_LLM_BASE_URL"] == "http://vllm:8000/v1"
    assert env["IDCA_LLM_MODEL"] == _command_value(vllm, "--served-model-name")
    assert env["IDCA_LLM_API_KEY"] == _command_value(vllm, "--api-key")

    assert services["api"]["depends_on"]["vllm"]["condition"] == "service_healthy"
    assert "healthcheck" in vllm


def test_gpu_reservation_and_readonly_model_mount():
    vllm = _overlay()["services"]["vllm"]
    devices = vllm["deploy"]["resources"]["reservations"]["devices"]
    assert devices[0]["driver"] == "nvidia"
    assert devices[0]["count"] == 1
    assert devices[0]["capabilities"] == ["gpu"]
    assert any(str(volume).endswith(":/models:ro") for volume in vllm["volumes"])


def test_host_port_8001():
    vllm = _overlay()["services"]["vllm"]
    assert "8001:8000" in [str(port) for port in vllm["ports"]]


def test_all_overlay_variables_documented_in_env_example():
    used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", OVERLAY.read_text(encoding="utf-8")))
    assert used

    documented = set(
        re.findall(r"^([A-Z][A-Z0-9_]*)=", ENV_EXAMPLE.read_text(encoding="utf-8"), re.MULTILINE)
    )
    missing = used - documented
    assert not missing, f"以下变量未在 deploy/compose/.env.example 记录：{sorted(missing)}"