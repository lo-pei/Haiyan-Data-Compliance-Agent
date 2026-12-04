#!/usr/bin/env python3
"""Docker Compose 编排静态校验。

不依赖 Docker 守护进程：只读 compose 文件与引用的 Dockerfile，检查

1. 每个 build 服务的 context / dockerfile 存在；
2. 宿主端口映射中的容器端口在 Dockerfile 里有 EXPOSE；
3. depends_on 里 condition=service_healthy 的依赖声明了 healthcheck；
4. 服务引用的命名卷都在顶层 volumes 中声明；
5. Dockerfile 声明的 NEXT_PUBLIC_* 构建参数由 compose 的 build.args 传入
   （Next.js 在构建期把 NEXT_PUBLIC_* 内联进前端产物，只在运行时传环境变量不生效）。

用法：python scripts/check_compose.py [compose 文件]
退出码：0 通过；1 存在问题。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COMPOSE = ROOT / "deploy" / "compose" / "docker-compose.yml"

EXPOSE_RE = re.compile(r"^\s*EXPOSE\s+(.+)$", re.MULTILINE)
ARG_RE = re.compile(r"^\s*ARG\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)


def _mapped_container_ports(service: dict) -> list[str]:
    """宿主:容器 端口映射中的容器端口。"""
    ports: list[str] = []
    for entry in service.get("ports") or []:
        if isinstance(entry, dict):
            target = entry.get("target")
            if target is not None:
                ports.append(str(target))
            continue
        text = str(entry)
        container = text.split(":")[-1]
        ports.append(container.split("/")[0])
    return ports


def _exposed_ports(dockerfile_text: str) -> set[str]:
    exposed: set[str] = set()
    for match in EXPOSE_RE.finditer(dockerfile_text):
        for token in match.group(1).split():
            exposed.add(token.split("/")[0])
    return exposed


def _build_fields(build) -> tuple[str, str, dict]:
    if isinstance(build, str):
        return build, "Dockerfile", {}
    return (
        str(build.get("context", ".")),
        str(build.get("dockerfile", "Dockerfile")),
        build.get("args") or {},
    )


def _check_service_build(name: str, service: dict, compose_dir: Path, problems: list[str]) -> None:
    context_rel, dockerfile_rel, args = _build_fields(service["build"])
    context_dir = (compose_dir / context_rel).resolve()
    if not context_dir.is_dir():
        problems.append(f"服务 {name} 的构建上下文不存在：{context_rel}")
        return
    dockerfile = (context_dir / dockerfile_rel).resolve()
    if not dockerfile.is_file():
        problems.append(f"服务 {name} 的 Dockerfile 不存在：{context_rel}/{dockerfile_rel}")
        return

    dockerfile_text = dockerfile.read_text(encoding="utf-8")
    exposed = _exposed_ports(dockerfile_text)
    for port in _mapped_container_ports(service):
        if port not in exposed:
            problems.append(
                f"服务 {name} 映射容器端口 {port}，但 {dockerfile_rel} 没有 EXPOSE {port}"
            )

    provided_args = set(args.keys()) if isinstance(args, dict) else set()
    for arg in ARG_RE.findall(dockerfile_text):
        if arg.startswith("NEXT_PUBLIC_") and arg not in provided_args:
            problems.append(
                f"服务 {name} 的 {dockerfile_rel} 声明构建参数 {arg}，但 build.args 未传入；"
                "Next.js 在构建期内联 NEXT_PUBLIC_*，运行时再传环境变量不生效"
            )


def _check_depends(name: str, service: dict, services: dict, problems: list[str]) -> None:
    depends = service.get("depends_on") or {}
    if not isinstance(depends, dict):
        return
    for dep_name, dep in depends.items():
        if not isinstance(dep, dict) or dep.get("condition") != "service_healthy":
            continue
        target = services.get(dep_name)
        if not isinstance(target, dict) or "healthcheck" not in target:
            problems.append(
                f"服务 {name} 以 service_healthy 依赖 {dep_name}，但 {dep_name} 没有 healthcheck"
            )


def _check_volumes(name: str, service: dict, declared: set[str], problems: list[str]) -> None:
    for entry in service.get("volumes") or []:
        if not isinstance(entry, str):
            continue
        source = entry.split(":", 1)[0]
        if not source or source.startswith((".", "/", "~", "$")):
            continue
        if source not in declared:
            problems.append(f"服务 {name} 引用的命名卷 {source} 未在顶层 volumes 声明")


def check(compose_path: Path) -> list[str]:
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8")) or {}
    services = data.get("services") or {}
    if not services:
        return [f"{compose_path} 中没有 services"]

    declared_volumes = set((data.get("volumes") or {}).keys())
    problems: list[str] = []
    for name, service in services.items():
        if not isinstance(service, dict):
            problems.append(f"服务 {name} 定义不是映射")
            continue
        if service.get("build"):
            _check_service_build(name, service, compose_path.parent, problems)
        _check_depends(name, service, services, problems)
        _check_volumes(name, service, declared_volumes, problems)
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="静态校验 docker compose 编排")
    parser.add_argument(
        "compose", nargs="?", default=str(DEFAULT_COMPOSE), help="compose 文件路径"
    )
    options = parser.parse_args(argv)
    compose_path = Path(options.compose)
    if not compose_path.is_absolute():
        compose_path = (ROOT / compose_path).resolve()
    if not compose_path.is_file():
        print(f"compose 校验失败：文件不存在 {compose_path}")
        return 1
    problems = check(compose_path)
    if problems:
        print(f"compose 校验失败（{len(problems)} 项）：")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"compose 校验通过：{compose_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())