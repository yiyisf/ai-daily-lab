#!/usr/bin/env python3
"""Offline bounded state-space policy verifier inspired by UT Austin InfraAI's `ext`."""

from dataclasses import dataclass
from itertools import product
import time
from typing import Callable


@dataclass(frozen=True)
class SessionState:
    ctx_pct: int
    last_compact_ctx_pct: int
    at_subtask_boundary: bool


@dataclass(frozen=True)
class BlockState:
    age: int
    is_pinned: bool
    is_error: bool
    is_test: bool
    in_current_subtask: bool
    output_tokens: int


@dataclass(frozen=True)
class Policy:
    name: str
    expected_valid: bool
    should_compact: Callable[[SessionState], bool]
    compact_action: Callable[[BlockState, SessionState], str]


def build_session_space() -> list[SessionState]:
    ctx_values = (30, 55, 60, 70, 74, 75, 85, 95, 98)
    last_values = (0, 40, 50, 60, 70)
    boundaries = (False, True)
    return [
        SessionState(ctx, last, b)
        for ctx, last, b in product(ctx_values, last_values, boundaries)
        if last <= ctx
    ]


def build_block_space() -> list[BlockState]:
    ages = (0, 1, 2, 3, 4, 6, 12)
    bools = (False, True)
    tokens = (80, 200, 1200)
    return [
        BlockState(age, pinned, err, tst, in_sub, tok)
        for age, pinned, err, tst, in_sub, tok in product(
            ages, bools, bools, bools, bools, tokens
        )
    ]


def verify_policy(
    policy: Policy,
    sessions: list[SessionState],
    blocks: list[BlockState],
) -> tuple[bool, str | None, str | None]:
    """Exhaustively check 4 baseline invariants and return (ok, rule_id, counterexample)."""
    for s in sessions:
        compact = policy.should_compact(s)
        if s.ctx_pct >= 95 and not compact:
            return (
                False,
                "R1_compact_before_95",
                f"ctx_pct={s.ctx_pct}, last_compact={s.last_compact_ctx_pct} -> should_compact=False",
            )
        if (
            s.ctx_pct < 75
            and s.last_compact_ctx_pct > 0
            and s.ctx_pct * 3 < s.last_compact_ctx_pct * 4
            and compact
        ):
            return (
                False,
                "R2_no_thrash_below_75",
                f"ctx_pct={s.ctx_pct}, last_compact={s.last_compact_ctx_pct} -> should_compact=True",
            )

    ref_session = SessionState(ctx_pct=85, last_compact_ctx_pct=50, at_subtask_boundary=False)
    for b in blocks:
        action = policy.compact_action(b, ref_session)
        if action not in ("KEEP", "MASK", "DROP"):
            return False, "R0_valid_action", f"invalid action={action!r}"
        if b.is_pinned and action != "KEEP":
            return (
                False,
                "R3_keep_pinned",
                f"age={b.age}, is_pinned=True, tokens={b.output_tokens} -> action={action}",
            )
        if b.in_current_subtask and (b.is_error or b.is_test) and b.age <= 4 and action == "DROP":
            return (
                False,
                "R4_keep_recent_errors_and_tests",
                f"age={b.age}, is_error={b.is_error}, is_test={b.is_test}, in_subtask=True -> action=DROP",
            )
        if b.in_current_subtask and b.is_error and b.age <= 2 and action != "KEEP":
            return (
                False,
                "R4_keep_recent_errors_and_tests",
                f"age={b.age}, is_error=True, in_subtask=True -> action={action}",
            )

    return True, None, None


def make_policies() -> list[Policy]:
    def safe_should_compact(s: SessionState) -> bool:
        if s.ctx_pct >= 95:
            return True
        if s.ctx_pct >= 75:
            return True
        if s.at_subtask_boundary and s.ctx_pct >= 60:
            if s.last_compact_ctx_pct == 0 or s.ctx_pct * 3 >= s.last_compact_ctx_pct * 4:
                return True
        return False

    def safe_compact_action(b: BlockState, _s: SessionState) -> str:
        if b.is_pinned:
            return "KEEP"
        if b.in_current_subtask and b.is_error and b.age <= 4:
            return "KEEP"
        if b.in_current_subtask and b.is_test and b.age <= 4:
            return "KEEP"
        if b.age >= 12 or (not b.in_current_subtask and b.output_tokens > 150):
            return "MASK"
        return "KEEP"

    return [
        Policy(
            name="faulty_clip_all_old",
            expected_valid=False,
            should_compact=safe_should_compact,
            compact_action=lambda b, _s: "MASK" if b.age >= 3 else "KEEP",
        ),
        Policy(
            name="faulty_thrash_at_60",
            expected_valid=False,
            should_compact=lambda s: s.ctx_pct >= 60,
            compact_action=safe_compact_action,
        ),
        Policy(
            name="faulty_drop_recent_error",
            expected_valid=False,
            should_compact=safe_should_compact,
            compact_action=lambda b, _s: "KEEP" if b.is_pinned else ("DROP" if b.age >= 2 else "KEEP"),
        ),
        Policy(
            name="valid_default_ext",
            expected_valid=True,
            should_compact=safe_should_compact,
            compact_action=safe_compact_action,
        ),
        Policy(
            name="valid_repaired_agent_policy",
            expected_valid=True,
            should_compact=safe_should_compact,
            compact_action=lambda b, _s: (
                "KEEP"
                if b.is_pinned or (b.in_current_subtask and (b.is_error or b.is_test) and b.age <= 4)
                else ("MASK" if b.age >= 3 else "KEEP")
            ),
        ),
    ]


def main() -> None:
    sessions = build_session_space()
    blocks = build_block_space()
    total_states = len(sessions) + len(blocks)
    policies = make_policies()

    t0 = time.perf_counter()
    tp = tn = fp = fn = 0
    for pol in policies:
        ok, rule_id, ce = verify_policy(pol, sessions, blocks)
        if not pol.expected_valid and not ok:
            tp += 1
            status = f"REJECTED ({rule_id}) | counterexample: {ce}"
        elif pol.expected_valid and ok:
            tn += 1
            status = "ACCEPTED (all 4 invariants proved)"
        elif not pol.expected_valid and ok:
            fn += 1
            status = "MISSED_VIOLATION"
        else:
            fp += 1
            status = f"FALSE_REJECT ({rule_id}) | counterexample: {ce}"
        print(f"- {pol.name}: {status}")

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    avg_ms = elapsed_ms / len(policies)
    recall = (tp / (tp + fn)) * 100.0 if (tp + fn) else 100.0
    precision = (tp / (tp + fp)) * 100.0 if (tp + fp) else 100.0

    print(f"METRIC: state_space_size = {total_states} states")
    print(f"METRIC: avg_verify_latency = {avg_ms:.2f} ms")
    print(f"METRIC: violation_recall = {recall:.1f} %")
    print(f"METRIC: violation_precision = {precision:.1f} %")

    assert fn == 0 and fp == 0, f"Verifier mismatch: fp={fp}, fn={fn}"
    print("[PASS] All faulty policies rejected with counterexamples and all valid policies accepted.")
    print(
        f"RESULT: 穷举 {total_states} 个有界状态，单策略平均耗时 {avg_ms:.2f} ms，违规拦截召回率 {recall:.1f}%、精确率 {precision:.1f}%。"
    )


if __name__ == "__main__":
    main()
