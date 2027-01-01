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
DEFAULT_MODE = "deepseek-lead-gpt-implementer"
GPT_POLICY_FLAGS = (
    "gpt_design_partner",
    "gpt_project_access",
    "gpt_network_access",
    "gpt_runs_checks",
)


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
    parsed = tomllib.loads(text.decode())
    active = parsed["active_mode"]
    result = cli(config, "list")
    assert result.returncode == 0, result.stderr
    assert f"active_mode = {active}" in result.stdout
    assert f"* 当前 {active}" in result.stdout
    assert "GPT 主导实现 / DeepSeek 独立审查" in result.stdout
    assert "lead (root): tianjin/gpt-6.2-sol" in result.stdout
    assert "reviewer (root+subagent): aliyun/deepseek-v4.1-flash-1214" in result.stdout
    for role, route in (
        ("implementer", "tianjin/gpt-6.2-sol reasoning_effort=high"),
        ("architect", "tianjin/gpt-6.3-astra reasoning_effort=high"),
        ("light_implementer", "tianjin/gpt-6.1-terra reasoning_effort=medium"),
    ):
        details = parsed["modes"][DEFAULT_MODE][role]
        fallbacks = ", ".join(details["fallback_models"])
        assert (
            f"  {role} (subagent): {route}\n"
            f"    purpose: {details['purpose']}\n"
            f"    fallback_models: {fallbacks}\n"
        ) in result.stdout
    assert result.stdout.count("\n  architect (") == 1
    assert result.stdout.count("\n  light_implementer (") == 1
    assert "require_written_plan=true" in result.stdout
    assert "max_rework_rounds=0" in result.stdout
    policies = [line for line in result.stdout.splitlines() if line.startswith("  policy:")]
    assert len(policies) == len(parsed["modes"])
    for line, mode in zip(policies, parsed["modes"].values(), strict=True):
        for flag in GPT_POLICY_FLAGS:
            assert f"{flag}={str(mode['policy'][flag]).lower()}" in line
    assert config.read_bytes() == text


def test_check(config):
    before = config.read_bytes()
    result = cli(config, "check", "--file", config)
    assert result.returncode == 0, result.stderr
    assert "校验通过" in result.stdout
    assert config.read_bytes() == before


@pytest.mark.parametrize("target", ["deepseek-solo", "gpt-lead-deepseek-reviewer"])
def test_modes_without_optional_roles_can_be_active(config, target):
    modes = tomllib.loads(config.read_text(encoding="utf-8"))["modes"]
    assert "architect" not in modes[target]
    assert "light_implementer" not in modes[target]
    result = cli(config, "set", target)
    assert result.returncode == 0, result.stderr
    result = cli(config, "check")
    assert result.returncode == 0, result.stderr
    assert f"active_mode = {target}" in result.stdout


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
    assert "tianjin/gpt-6.2-sol" in result.stdout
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
        ("version = 2", "version = 1", "version"),
        ("version = 2", "version = true", "version"),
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
    ],
)
def test_invalid_config_rejected_by_check_and_set(config, old, new, field):
    text = config.read_text(encoding="utf-8")
    assert old in text
    invalid = text.replace(old, new, 1).encode()
    assert_rejected(config, invalid, field)


@pytest.mark.parametrize(
    "value", ['["gpt-6.2-sol"]', '["duplicate", "duplicate"]', '[""]', "[42]", "true"]
)
def test_invalid_fallback_rejected_by_check_and_set(config, value):
    path = f"modes.{DEFAULT_MODE}.implementer"
    invalid = replace_table_field(
        config, path, 'fallback_models = ["gpt-6.2-astra"]', f"fallback_models = {value}"
    )
    assert_rejected(config, invalid, f"{path}.fallback_models")


@pytest.mark.parametrize("role", ["architect", "light_implementer"])
@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ('actor = "subagent"\n', 'actor = "root"\n', "actor"),
        ('provider = "tianjin"\n', "", "provider"),
        ('model = "', 'unused = "', "model"),
        ('reasoning_effort = "', 'reasoning_effort = 1 # "', "reasoning_effort"),
        ('purpose = "', 'purpose = 1 # "', "purpose"),
    ],
)
def test_invalid_optional_role_rejected_by_check_and_set(config, role, old, new, field):
    path = f"modes.{DEFAULT_MODE}.{role}"
    invalid = replace_table_field(config, path, old, new)
    assert_rejected(config, invalid, f"{path}.{field}")


@pytest.mark.parametrize("flag", GPT_POLICY_FLAGS)
@pytest.mark.parametrize("value", ["", "1"], ids=["missing", "non-boolean"])
def test_invalid_gpt_policy_flag_rejected_by_check_and_set(config, flag, value):
    path = "modes.deepseek-solo.policy"
    replacement = f"{flag} = {value}" if value else ""
    invalid = replace_table_field(config, path, f"{flag} = false", replacement)
    assert_rejected(config, invalid, f"{path}.{flag}")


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
    path = f"modes.{mode}.policy"
    invalid = replace_table_field(
        config, path, f"{flag} = {str(current).lower()}", f"{flag} = {str(not current).lower()}"
    )
    assert_rejected(config, invalid, f"{path}.{flag}", actor_field)


@pytest.mark.parametrize(
    ("mode", "role"),
    [("gpt-lead-deepseek-reviewer", "implementer"), ("deepseek-solo", "reviewer")],
)
@pytest.mark.parametrize("field", ["provider", "model"])
def test_inconsistent_root_route_rejected_by_check_and_set(config, mode, role, field):
    path = f"modes.{mode}.{role}"
    invalid = replace_table_field(config, path, f'{field} = "', f'{field} = "other-')
    assert_rejected(config, invalid, f"{path}.{field}", f"modes.{mode}.lead.{field}")


def test_combined_reviewer_can_use_a_different_route(config):
    path = f"modes.{DEFAULT_MODE}.reviewer"
    updated = replace_table_field(config, path, 'model = "', 'model = "other-')
    config.write_bytes(updated)
    result = cli(config, "check")
    assert result.returncode == 0, result.stderr


def replace_table_field(config, path, old, new):
    text = config.read_text(encoding="utf-8")
    prefix, header, rest = text.partition(f"\n[{path}]\n")
    assert header
    table, next_header, following = rest.partition("\n[")
    assert old in table
    updated = table.replace(old, new, 1)
    return (prefix + header + updated + next_header + following).encode()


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
