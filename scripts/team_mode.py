"""查看、校验和切换 ZFundPilot 协作模式；不修改 DSH 设置。"""

import argparse
import json
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parents[1] / ".agents" / "team.toml"
ACTORS = {
    "lead": ("root",),
    "implementer": ("root", "subagent"),
    "reviewer": ("root", "subagent", "root+subagent"),
    "architect": ("subagent",),
    "light_implementer": ("subagent",),
}
OPTIONAL_ROLES = ("architect", "light_implementer")
EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
POLICY_FLAGS = (
    "root_writes_code",
    "independent_review",
    "require_written_plan",
    "require_tests",
    "commit",
    "gpt_design_partner",
    "gpt_project_access",
    "gpt_network_access",
    "gpt_runs_checks",
)
ACTIVE_LINE = re.compile(
    r"""^[ \t]*(?:active_mode|"active_mode"|'active_mode')[ \t]*=[ \t]*"""
    r"""(?P<value>"(?:[^"\\\r\n]|\\.)*"|'[^'\r\n]*')(?=[ \t]*(?:#[^\r\n]*)?\r?$)""",
    re.MULTILINE,
)


def require_table(value, path: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{path} 必须是 TOML 表")
    return value


def require_string(value, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} 必须是非空字符串")
    return value


def validate_role(role: dict, name: str, path: str) -> None:
    if role.get("actor") not in ACTORS[name]:
        raise ValueError(f"{path}.actor 必须是 {' 或 '.join(ACTORS[name])}")
    require_string(role.get("provider"), f"{path}.provider")
    model = require_string(role.get("model"), f"{path}.model")
    if role.get("reasoning_effort", "") not in EFFORTS:
        raise ValueError(f"{path}.reasoning_effort 必须为空或 {'/'.join(EFFORTS[1:])}")
    if "purpose" in role:
        require_string(role["purpose"], f"{path}.purpose")

    fallbacks = role.get("fallback_models", [])
    if not isinstance(fallbacks, list):
        raise ValueError(f"{path}.fallback_models 必须是字符串列表")
    seen = {model.strip()}
    for fallback in fallbacks:
        candidate = require_string(fallback, f"{path}.fallback_models").strip()
        if candidate in seen:
            raise ValueError(f"{path}.fallback_models 存在重复模型")
        seen.add(candidate)


def validate(config: dict) -> None:
    version = config.get("version")
    if type(version) is not int or version != 2:
        raise ValueError("version 必须是整数 2")
    active = require_string(config.get("active_mode"), "active_mode")
    modes = require_table(config.get("modes"), "modes")
    if active not in modes:
        raise ValueError(f"active_mode 指向不存在的模式：{active}")

    for key, value in modes.items():
        require_string(key, "模式名")
        path = f"modes.{key}"
        mode = require_table(value, path)
        require_string(mode.get("label"), f"{path}.label")
        for name in ACTORS:
            if name in OPTIONAL_ROLES and name not in mode:
                continue
            role = require_table(mode.get(name), f"{path}.{name}")
            validate_role(role, name, f"{path}.{name}")

        policy = require_table(mode.get("policy"), f"{path}.policy")
        for flag in POLICY_FLAGS:
            if not isinstance(policy.get(flag), bool):
                raise ValueError(f"{path}.policy.{flag} 必须是布尔值")
        rounds = policy.get("max_rework_rounds")
        if type(rounds) is not int or rounds < 0:
            raise ValueError(f"{path}.policy.max_rework_rounds 必须是非负整数")

        writer = "root" if policy["root_writes_code"] else "subagent"
        if mode["implementer"]["actor"] != writer:
            raise ValueError(
                f"{path}.policy.root_writes_code={str(policy['root_writes_code']).lower()} 时，"
                f"implementer.actor 必须是 {writer}"
            )
        reviewers = ("subagent", "root+subagent") if policy["independent_review"] else ("root",)
        if mode["reviewer"]["actor"] not in reviewers:
            raise ValueError(
                f"{path}.policy.independent_review={str(policy['independent_review']).lower()} 时，"
                f"reviewer.actor 必须是 {' 或 '.join(reviewers)}"
            )
        for name in ("implementer", "reviewer"):
            role = mode[name]
            if role["actor"] == "root":
                for field in ("provider", "model"):
                    if role[field] != mode["lead"][field]:
                        raise ValueError(f"{path}.{name}.{field} 必须与 {path}.lead.{field} 一致")


def list_modes(config: dict) -> None:
    active = config["active_mode"]
    print(f"active_mode = {active}")
    for key, mode in config["modes"].items():
        marker = "* 当前" if key == active else " "
        print(f"\n{marker} {key}：{mode['label']}")
        for name in ACTORS:
            if name not in mode:
                continue
            role = mode[name]
            route = f"{role['provider']}/{role['model']}"
            effort = role.get("reasoning_effort") or "default"
            print(f"  {name} ({role['actor']}): {route} reasoning_effort={effort}")
            if "purpose" in role:
                print(f"    purpose: {role['purpose']}")
            if "fallback_models" in role:
                models = ", ".join(role["fallback_models"]) or "[]"
                print(f"    fallback_models: {models}")
        policy = mode["policy"]
        flags = ", ".join(f"{key}={str(policy[key]).lower()}" for key in POLICY_FLAGS)
        print(f"  policy: {flags}, max_rework_rounds={policy['max_rework_rounds']}")


def replace_active(text: str, target: str) -> str:
    # 正则只定位单行值；回读确认实际切换的是顶层字段，而非子表或多行字符串。
    for match in ACTIVE_LINE.finditer(text):
        value = json.dumps(target, ensure_ascii=False).replace("\x7f", r"\u007f")
        if match["value"].startswith("'") and "'" not in target and target.isprintable():
            value = f"'{target}'"
        start, end = match.span("value")
        updated = text[:start] + value + text[end:]
        if tomllib.loads(updated).get("active_mode") == target:
            return updated
    raise ValueError("未找到可安全替换的顶层 active_mode 单行赋值")


def atomic_write(path: Path, text: str) -> None:
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(text.encode("utf-8"))
        os.replace(tmp.name, path)  # Windows 上必须先关闭再替换。
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def main() -> None:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--file", type=Path, default=argparse.SUPPRESS, help="协作模式 TOML 文件")
    parser = argparse.ArgumentParser(description=__doc__, parents=[common])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="列出模式", parents=[common])
    commands.add_parser("check", help="校验配置", parents=[common])
    switch = commands.add_parser("set", help="切换模式", parents=[common])
    switch.add_argument("mode")
    args = parser.parse_args(namespace=argparse.Namespace(file=DEFAULT_FILE))

    try:
        text = args.file.read_bytes().decode("utf-8")  # 保留原文件的换行符。
        config = tomllib.loads(text)
        validate(config)
        modes = config["modes"]
        if args.command == "list":
            list_modes(config)
        elif args.command == "check":
            print(f"校验通过：{len(modes)} 个模式，active_mode = {config['active_mode']}")
        else:
            if args.mode not in modes:
                raise ValueError(f"未知模式：{args.mode}，可选：{', '.join(modes)}")
            if args.mode != config["active_mode"]:
                atomic_write(args.file, replace_active(text, args.mode))
            lead = modes[args.mode]["lead"]
            print(f"已切换到 {args.mode}。脚本不会修改 DSH 模型设置。")
            print(f"请新开 DSH 会话，并把根会话模型设为 {lead['provider']}/{lead['model']}。")
    except (OSError, ValueError) as exc:
        parser.error(f"{args.file}: {exc}")


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    main()
