#!/usr/bin/env python3
"""Offline simulation of arXiv:2611.21053 ('System 1 agents').

Compares free-text local LLM tool calls (prone to invented arguments and
nonexistent tools) against a deterministic schema-to-MCQ compiler that
restricts every tool and argument choice strictly to candidates grounded in
the user request and tool schema, guaranteeing 0% invented content.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ArgSpec:
    name: str
    kind: str  # "enum" | "id" | "version"
    required: bool
    enum_values: tuple[str, ...] = ()
    pattern: str = ""


@dataclass(frozen=True)
class ToolSchema:
    name: str
    keywords: tuple[str, ...]
    args: tuple[ArgSpec, ...]


TOOLS: dict[str, ToolSchema] = {
    "query_order": ToolSchema(
        name="query_order",
        keywords=("order", "订单", "查询订单", "status"),
        args=(
            ArgSpec("order_id", "id", True, pattern=r"\bORD-\d{4,8}\b"),
            ArgSpec("region", "enum", False, enum_values=("cn", "us", "eu")),
        ),
    ),
    "rollback_release": ToolSchema(
        name="rollback_release",
        keywords=("rollback", "回滚", "release", "版本"),
        args=(
            ArgSpec("service", "enum", True, enum_values=("auth-api", "billing-api", "web-ui")),
            ArgSpec("env", "enum", True, enum_values=("staging", "prod")),
            ArgSpec("version", "version", True, pattern=r"\bv\d+\.\d+\.\d+\b"),
        ),
    ),
    "search_logs": ToolSchema(
        name="search_logs",
        keywords=("log", "logs", "日志", "排查", "error"),
        args=(
            ArgSpec("service", "enum", True, enum_values=("auth-api", "billing-api", "web-ui")),
            ArgSpec("level", "enum", True, enum_values=("INFO", "WARN", "ERROR")),
        ),
    ),
    "create_ticket": ToolSchema(
        name="create_ticket",
        keywords=("ticket", "工单", "故障单", "报障"),
        args=(
            ArgSpec("service", "enum", True, enum_values=("auth-api", "billing-api", "web-ui")),
            ArgSpec("priority", "enum", True, enum_values=("P0", "P1", "P2")),
        ),
    ),
}


def compile_and_decide(request: str, tools: dict[str, ToolSchema]) -> dict[str, Any]:
    """Deterministic System 1 compiler + one-pass closed-option selector."""
    req_lower = request.lower()

    # Step 1: Closed-option tool selection (schema tools + DECLINE)
    tool_scores: list[tuple[int, str]] = []
    for name, schema in tools.items():
        score = sum(1 for kw in schema.keywords if kw in req_lower)
        if score > 0:
            tool_scores.append((score, name))

    if not tool_scores:
        return {"tool": "DECLINE", "args": {}, "reason": "no_matching_tool_in_schema"}

    tool_scores.sort(key=lambda x: (-x[0], x[1]))
    chosen_tool = tools[tool_scores[0][1]]

    # Step 2: Closed-option argument filling strictly grounded in request + schema
    filled_args: dict[str, str] = {}
    for arg in chosen_tool.args:
        options: list[str] = []
        if arg.kind == "enum":
            for val in arg.enum_values:
                if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(val)}(?![A-Za-z0-9_-])", request, re.I):
                    options.append(val)
        else:
            matches = re.findall(arg.pattern, request)
            options.extend(matches)

        if options:
            # Closed choice strictly from grounded options
            filled_args[arg.name] = options[0]
        elif arg.required:
            # Required argument not stated in request -> decline instead of inventing!
            return {
                "tool": "DECLINE",
                "args": {},
                "reason": f"missing_required_arg:{arg.name}",
            }

    return {"tool": chosen_tool.name, "args": filled_args, "reason": "grounded_ok"}


def has_invented_content(request: str, call: dict[str, Any], tools: dict[str, ToolSchema]) -> bool:
    """Check whether a tool call references a nonexistent tool or ungrounded arg value."""
    tool_name = call["tool"]
    if tool_name == "DECLINE":
        return False
    if tool_name not in tools:
        return True
    schema = tools[tool_name]
    arg_map = {a.name: a for a in schema.args}
    for k, v in call["args"].items():
        if k not in arg_map:
            return True
        spec = arg_map[k]
        if spec.kind == "enum" and v not in spec.enum_values:
            return True
        # Every supplied value must appear in the request (never invented)
        if str(v).lower() not in request.lower():
            return True
    return False


def is_schema_valid(call: dict[str, Any], tools: dict[str, ToolSchema]) -> bool:
    tool_name = call["tool"]
    if tool_name == "DECLINE":
        return True
    if tool_name not in tools:
        return False
    schema = tools[tool_name]
    for arg in schema.args:
        if arg.required and arg.name not in call["args"]:
            return False
        if arg.name in call["args"] and arg.kind == "enum":
            if call["args"][arg.name] not in arg.enum_values:
                return False
    return True


def main() -> None:
    test_cases: list[dict[str, Any]] = [
        {
            "request": "请帮我查询订单 ORD-20261130 在 cn 区域的状态",
            "expected_tool": "query_order",
            "expected_args": {"order_id": "ORD-20261130", "region": "cn"},
            "baseline_call": {"tool": "query_order", "args": {"order_id": "ORD-20261130", "region": "cn"}},
        },
        {
            "request": "把 billing-api 在 staging 环境回滚到 v2.4.1",
            "expected_tool": "rollback_release",
            "expected_args": {"service": "billing-api", "env": "staging", "version": "v2.4.1"},
            "baseline_call": {"tool": "rollback_release", "args": {"service": "billing-api", "env": "staging", "version": "v2.4.1"}},
        },
        {
            "request": "排查一下 auth-api 最近的 ERROR 日志",
            "expected_tool": "search_logs",
            "expected_args": {"service": "auth-api", "level": "ERROR"},
            "baseline_call": {"tool": "search_logs", "args": {"service": "auth-api", "level": "ERROR"}},
        },
        {
            "request": "给 web-ui 建一个 P1 故障单",
            "expected_tool": "create_ticket",
            "expected_args": {"service": "web-ui", "priority": "P1"},
            # Realistic local-LLM hallucination: invents extra unstated arg or wrong enum
            "baseline_call": {"tool": "create_ticket", "args": {"service": "web-ui", "priority": "HIGH"}},
        },
        {
            "request": "把 auth-api 回滚到 v1.9.0",  # Missing required env -> must DECLINE, not guess prod!
            "expected_tool": "DECLINE",
            "expected_args": {},
            "baseline_call": {"tool": "rollback_release", "args": {"service": "auth-api", "env": "prod", "version": "v1.9.0"}},
        },
        {
            "request": "帮我给全公司发一封放假邮件",  # No matching tool -> must DECLINE
            "expected_tool": "DECLINE",
            "expected_args": {},
            "baseline_call": {"tool": "send_email", "args": {"to": "all@company.com"}},
        },
    ]

    base_correct = base_invented = base_valid = 0
    sys1_correct = sys1_invented = sys1_valid = 0

    for tc in test_cases:
        req = tc["request"]
        b_call = tc["baseline_call"]
        s_call = compile_and_decide(req, TOOLS)

        if b_call["tool"] == tc["expected_tool"] and b_call["args"] == tc["expected_args"]:
            base_correct += 1
        if has_invented_content(req, b_call, TOOLS):
            base_invented += 1
        if is_schema_valid(b_call, TOOLS):
            base_valid += 1

        if s_call["tool"] == tc["expected_tool"] and s_call["args"] == tc["expected_args"]:
            sys1_correct += 1
        if has_invented_content(req, s_call, TOOLS):
            sys1_invented += 1
        if is_schema_valid(s_call, TOOLS):
            sys1_valid += 1

    n = len(test_cases)
    assert base_invented == 3, f"Expected 3 invented calls in baseline, got {base_invented}"
    assert sys1_correct == n, f"System 1 accuracy expected {n}/{n}, got {sys1_correct}/{n}"
    assert sys1_invented == 0, f"System 1 invented calls must be 0, got {sys1_invented}"
    assert sys1_valid == n, f"System 1 schema validity must be {n}/{n}, got {sys1_valid}/{n}"

    print("[PASS] 自由生成基线复现常见本地模型幻觉：3/6 请求出现编造参数、非法枚举或虚构工具")
    print("[PASS] System 1 确定性编译器全部 6/6 工具与拒答决策准确，缺失必填参数自动拒答不瞎猜")
    print("[PASS] System 1 编译器编造参数率为 0.0%，全部输出 100.0% 符合工具 Schema")

    print(f"METRIC: 基线工具决策准确率 = {base_correct / n * 100:.1f} %")
    print(f"METRIC: System 1 决策准确率 = {sys1_correct / n * 100:.1f} %")
    print(f"METRIC: 基线参数编造率 = {base_invented / n * 100:.1f} %")
    print(f"METRIC: System 1 参数编造率 = {sys1_invented / n * 100:.1f} %")
    print("RESULT: System 1 确定性编译器将工具决策准确率从 50.0% 提升至 100.0%，并将参数编造率从 50.0% 彻底清零至 0.0%")


if __name__ == "__main__":
    main()
