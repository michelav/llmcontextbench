from ctxbench.util.env import resolve_plan_params, resolve_secret_params, redact_secrets


def test_api_key_is_resolved_only_at_use(monkeypatch):
    monkeypatch.delenv("TEST_PROVIDER_KEY", raising=False)
    plan = resolve_plan_params({"api_key": "${TEST_PROVIDER_KEY}"})
    monkeypatch.setenv("TEST_PROVIDER_KEY", "first-secret")
    params, secrets = resolve_secret_params(plan)
    assert params["api_key"] == "first-secret"
    assert redact_secrets(params, secrets)["api_key"] == "[REDACTED]"
    monkeypatch.setenv("TEST_PROVIDER_KEY", "rotated-secret")
    assert resolve_secret_params(plan)[0]["api_key"] == "rotated-secret"
    assert plan["api_key"] == "${TEST_PROVIDER_KEY}"


def test_explicit_environment_file(tmp_path, monkeypatch):
    from ctxbench.cli import main
    from argparse import ArgumentParser
    import ctxbench.cli as cli
    path = tmp_path / ".env"
    path.write_text("TEST_EXISTING=file\nTEST_NEW=${LITERAL}\n")
    monkeypatch.setenv("TEST_EXISTING", "process")
    monkeypatch.delenv("TEST_NEW", raising=False)
    parser = ArgumentParser()
    parser.set_defaults(func=lambda args: 0)
    monkeypatch.setattr(cli, "build_parser", lambda: parser)
    assert main(["--env-file", str(path)]) == 0
    import os
    assert os.environ["TEST_EXISTING"] == "process"
    assert os.environ["TEST_NEW"] == "${LITERAL}"
    monkeypatch.delenv("TEST_NEW")
