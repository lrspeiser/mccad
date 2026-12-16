"""The desktop, STEP and sketch chat share the signed-in Codex default."""

import os

import pytest

from mccad.codex_chat import cli_arguments
from mccad.studio.providers import launch
from mccad.studio.session import MODELS


@pytest.mark.parametrize("mode", [{}, {"workflow_only": True}, {"placement": True}])
@pytest.mark.parametrize("model", [None, "", "gpt-6.3-astra"])
def test_default_astra(tmp_path, mode, model):
    args = cli_arguments(tmp_path, "sample", None, tmp_path, model=model, **mode)
    assert args[args.index("--model") + 1] == "gpt-6.3-astra"
    assert 'model_reasoning_effort="xhigh"' in args


def test_fast_choices_and_model_validation(tmp_path):
    for name in ("gpt-6.1-terra", "gpt-6-luna", "gpt-6.2-sol"):
        args = cli_arguments(tmp_path, "sample", None, tmp_path, model=name)
        assert args[args.index("--model") + 1] == name
        assert 'model_reasoning_effort="low"' in args
    with pytest.raises(ValueError):
        cli_arguments(tmp_path, "sample", None, tmp_path, model="other")


def test_studio_astra(monkeypatch, tmp_path):
    monkeypatch.setattr("shutil.which", lambda *args, **kwargs: "/test/codex")
    args = launch("gpt", MODELS["gpt"], {"env": {}}, tmp_path, os.environ)
    assert args[args.index("-m") + 1] == "gpt-6.3-astra"
    assert 'model_reasoning_effort="xhigh"' in args
