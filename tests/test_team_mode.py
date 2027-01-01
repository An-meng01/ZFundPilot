"""通过临时仓库中的真实 CLI 验证协作模式管理，隔离工作区配置。"""

import os
import runpy
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/team_mode.py")
CONFIG = Path(".agents/team.toml")


@pytest.fixture
def config(tmp_path):
    repo = tmp_path / "repo"
    for source in (SCRIPT, CONFIG):
        (repo / source).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / source, repo / source)
    return repo / CONFIG


def cli(config, *args):
    repo = config.parents[1]
    return subprocess.run(
        [sys.executable, "-X", "utf8", repo / SCRIPT, *args],
        cwd=repo.parent,  # 从临时仓库外启动，默认配置必须相对脚本定位。
        capture_output=True,
        encoding="utf-8",
        timeout=10,
    )


def test_list_from_other_directory(config):
    text = config.read_bytes()
    active = tomllib.loads(text.decode())["active_mode"]
    result = cli(config, "list")
    assert result.returncode == 0, result.stderr
    assert f"active_mode = {active}" in result.stdout
    assert f"* 当前 {active}" in result.stdout
    assert "GPT 主导实现 / DeepSeek 独立审查" in result.stdout
    assert "lead (root): tianjin/gpt-6.3-astra" in result.stdout
    assert "implementer (subagent): tianjin/gpt-6.3-astra" in result.stdout
    assert "reviewer (root+subagent): aliyun/deepseek-v4.1-flash-1214" in result.stdout
    assert "reasoning_effort=high" in result.stdout
    assert "require_written_plan=true" in result.stdout
    assert "max_rework_rounds=0" in result.stdout
    assert config.read_bytes() == text


def test_check(config):
    before = config.read_bytes()
    result = cli(config, "check", "--file", config)
    assert result.returncode == 0, result.stderr
    assert "校验通过" in result.stdout
    assert config.read_bytes() == before


def test_set_only_changes_top_level_value(config):
    text = config.read_text(encoding="utf-8")
    active = tomllib.loads(text)["active_mode"]
    original = '  active_mode\t=  "deepseek-solo"  # 保留中文与空白'
    text = text.replace(f'active_mode = "{active}"', original, 1)
    text = 'notes = """\nactive_mode = "deepseek-solo"\n"""\n' + text
    text = text.rstrip() + '\n[metadata]\nactive_mode = "deepseek-solo"'
    custom = config.with_name("临时配置.toml")
    custom.write_bytes(text.replace("\n", "\r\n").encode())
    before = custom.read_bytes()
    target = "gpt-lead-deepseek-reviewer"
    result = cli(config, "--file", custom, "set", target)
    assert result.returncode == 0, result.stderr
    assert "已切换" in result.stdout and "新开 DSH 会话" in result.stdout
    assert "tianjin/gpt-6.3-astra" in result.stdout
    assert "不会修改 DSH 模型设置" in result.stdout
    expected = original.replace("deepseek-solo", target)
    assert custom.read_bytes() == before.replace(original.encode(), expected.encode())
    assert config.read_bytes() == (ROOT / CONFIG).read_bytes()


def test_unknown_mode_does_not_write(config):
    before = config.read_bytes()
    result = cli(config, "set", "missing", "--file", config)
    assert result.returncode == 2 and "未知模式" in result.stderr
    assert config.read_bytes() == before


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("version = 1", "version = true", "version"),
        ('active_mode = "', 'active_mode = "missing-', "active_mode"),
        ('label = "', 'other = "', "label"),
        ('actor = "root"', 'actor = "subagent"', "actor"),
        ('actor = "subagent"', 'actor = "root+subagent"', "actor"),
        ('actor = "root+subagent"', 'actor = "other"', "actor"),
        ('model = "gpt-6.3-astra"', 'model = "  "', "model"),
        ('provider = "aliyun"', "provider = []", "provider"),
        ('reasoning_effort = "high"', 'reasoning_effort = "auto"', "reasoning_effort"),
        ("max_rework_rounds = 0", "max_rework_rounds = -1", "max_rework_rounds"),
        ("max_rework_rounds = 0", "max_rework_rounds = true", "max_rework_rounds"),
        ("require_written_plan = true", "", "require_written_plan"),
        ("require_written_plan = true", "require_written_plan = 1", "require_written_plan"),
        ("require_tests = true", "require_tests = 1", "require_tests"),
        ("commit = false", "", "commit"),
        ('"gpt-6.2-sol"', '"gpt-6.2-astra"', "fallback_models"),
        ('"gpt-6.2-sol"', '""', "fallback_models"),
        ('"gpt-6.2-sol"', "42", "fallback_models"),
        ("fallback_models = [", "fallback_models = true #", "fallback_models"),
    ],
)
def test_invalid_config_rejected_by_check_and_set(config, old, new, field):
    text = config.read_text(encoding="utf-8")
    assert old in text
    invalid = text.replace(old, new, 1).encode()
    assert_rejected(config, invalid, field)


@pytest.mark.parametrize(
    ("mode", "flag", "actor_field"),
    [
        ("deepseek-lead-gpt-implementer", "root_writes_code", "implementer.actor"),
        ("gpt-lead-deepseek-reviewer", "root_writes_code", "implementer.actor"),
        ("deepseek-lead-gpt-implementer", "independent_review", "reviewer.actor"),
        ("gpt-lead-deepseek-reviewer", "independent_review", "reviewer.actor"),
        ("deepseek-solo", "independent_review", "reviewer.actor"),
    ],
)
def test_inconsistent_policy_rejected_by_check_and_set(config, mode, flag, actor_field):
    text = config.read_text(encoding="utf-8")
    current = tomllib.loads(text)["modes"][mode]["policy"][flag]
    prefix, header, rest = text.partition(f"[modes.{mode}.policy]")
    assert header
    rest = rest.replace(
        f"{flag} = {str(current).lower()}", f"{flag} = {str(not current).lower()}", 1
    )
    invalid = (prefix + header + rest).encode()
    assert_rejected(config, invalid, f"modes.{mode}.policy.{flag}", actor_field)


def assert_rejected(config, invalid, *fields):
    config.write_bytes(invalid)
    for args in (("check",), ("set", "deepseek-solo")):
        result = cli(config, "--file", config, *args)
        assert result.returncode == 2, result.stderr
        assert "Traceback" not in result.stderr
        for field in fields:
            assert field in result.stderr, result.stderr
        assert config.read_bytes() == invalid


def test_failed_replace_preserves_original_and_cleans_temp(config, monkeypatch):
    atomic_write = runpy.run_path(str(ROOT / SCRIPT))["atomic_write"]
    before = config.read_bytes()

    def fail_replace(src, dst):
        assert Path(src).parent == config.parent and Path(dst) == config
        assert Path(src).read_bytes() == b"updated"
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        atomic_write(config, "updated")
    assert config.read_bytes() == before
    assert list(config.parent.iterdir()) == [config]
