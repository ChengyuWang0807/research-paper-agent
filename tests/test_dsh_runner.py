import sys
import types
from pathlib import Path

import pytest
import yaml

from research_paper_agent.core.dsh_runner import DeepSeekHarnessRunner, DshSettings
from research_paper_agent.core.models import AgentContract, RunStatus


def test_dsh_runner_uses_workspace_and_reads_structured_outputs(tmp_path: Path, monkeypatch) -> None:
    class FakeResult:
        session_id = "session-test"
        finish_reason = "completed"
        events = [{"type": "turn/end"}]
        notifications = []
        session_root = "session-root"
        final_response = "done"

    class FakeHarness:
        received = None

        def __init__(self, **kwargs):
            FakeHarness.received = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def run(self, _prompt):
            (Path(FakeHarness.received["cwd"]) / "output" / "result.json").write_text("{}", encoding="utf-8")
            return FakeResult()

    fake_module = types.SimpleNamespace(DeepSeekHarness=FakeHarness)
    monkeypatch.setitem(sys.modules, "deepseek_harness", fake_module)
    workspace = tmp_path / "workspace"
    for name in ("input", "scratch", "output", "logs"):
        (workspace / name).mkdir(parents=True)
    contract = AgentContract("fake", ["test"], ["payload"], ["result.json"], [], ["result.json"], "never")

    result = DeepSeekHarnessRunner(DshSettings(model="test-model")).run(contract, "role", workspace, {"x": 1}, "run-1")

    assert result.status is RunStatus.SUCCEEDED
    assert FakeHarness.received["cwd"] == str(workspace.resolve())
    assert FakeHarness.received["env"]["DSH_CWD"] == str(workspace.resolve())
    assert FakeHarness.received["env"]["DSH_SESSION_ROOT"] == str((workspace / "dsh_session").resolve())
    assert FakeHarness.received["dsh_home"] == str((workspace / "dsh_home").resolve())
    assert (workspace / "logs" / "dsh_result.json").exists()


def test_dsh_settings_support_generic_provider_environment(monkeypatch) -> None:
    monkeypatch.setenv("RPA_DSH_PROVIDER", "qwen-vllm")
    monkeypatch.setenv("RPA_DSH_MODEL", "qwen36-35b-a3b")
    monkeypatch.setenv("RPA_DSH_API_KEY_ENV", "RPA_VLLM_API_KEY")
    monkeypatch.setenv("RPA_DSH_BASE_URL", "https://gateway.example/v1")
    monkeypatch.setenv("RPA_DSH_CORDIS", "config/dsh/qwen-vllm.cordis.yml")
    monkeypatch.setenv("RPA_DSH_PATCH", "config/dsh/qwen-vllm.patch.yml")

    settings = DshSettings.from_environment()

    assert settings.provider == "qwen-vllm"
    assert settings.model == "qwen36-35b-a3b"
    assert settings.api_key_env == "RPA_VLLM_API_KEY"
    assert settings.base_url == "https://gateway.example/v1"
    assert settings.cordis == "config/dsh/qwen-vllm.cordis.yml"
    assert settings.patch == "config/dsh/qwen-vllm.patch.yml"


@pytest.mark.parametrize("case", ["valid", "missing", "unsupported", "conflicting"])
def test_dsh_sdk_patch_forwarding(tmp_path: Path, monkeypatch, case: str) -> None:
    patch = tmp_path / "provider.patch.yml"
    if case != "missing":
        patch.write_text("[]\n", encoding="utf-8")

    class FakeConfig:
        __annotations__ = {} if case == "unsupported" else {"patches": tuple}

    class FakeHarness:
        received = None

        def __init__(self, **kwargs):
            FakeHarness.received = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def run(self, _prompt, session_id=None):
            return types.SimpleNamespace(finish_reason="completed")

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(
        DeepSeekHarness=FakeHarness, DeepSeekHarnessConfig=FakeConfig,
    ))
    workspace = tmp_path / "worker"
    (workspace / "logs").mkdir(parents=True)
    contract = AgentContract("fake", ["test"], [], [], [], [], "never")
    settings = DshSettings(
        provider="qwen-vllm", model="custom-vision-model", patch=str(patch),
        api_key_env="TEST_KEY", base_url="https://gateway.example/v1",
        cordis="legacy.yml" if case == "conflicting" else None,
    )
    result = DeepSeekHarnessRunner(settings).run(contract, "role", workspace, {}, "run-1")
    if case == "valid":
        assert result.status is RunStatus.SUCCEEDED
        assert FakeHarness.received["patches"] == (str(patch.resolve()),)
        assert FakeHarness.received["provider"] == "qwen-vllm"
        env = FakeHarness.received["env"]
        assert env["RPA_DSH_MODEL"] == "custom-vision-model"
        assert env["RPA_DSH_API_KEY_ENV"] == "TEST_KEY"
        assert env["RPA_DSH_BASE_URL"] == "https://gateway.example/v1"
    else:
        assert result.status is RunStatus.FAILED
        assert FakeHarness.received is None
        expected = {"missing": "not found", "unsupported": "does not support patches", "conflicting": "not both"}
        assert expected[case] in result.issues[0]["message"]


def test_qwen_patch_declares_image_without_replacing_sdk_tools() -> None:
    class ConfigLoader(yaml.SafeLoader):
        pass

    ConfigLoader.add_constructor("tag:yaml.org,2002:js", lambda loader, node: loader.construct_scalar(node))
    root = Path(__file__).resolve().parents[1]
    rows = yaml.load((root / "config/dsh/qwen-vllm.patch.yml").read_text(encoding="utf-8"), Loader=ConfigLoader)
    assert len(rows) == 1
    assert rows[0]["id"] == "llm-pi-ai"
    provider = rows[0]["config"]["providers"]["qwen-vllm"]
    assert provider["api"] == "openai-completions"
    assert provider["models"][0]["input"] == ["text", "image"]
