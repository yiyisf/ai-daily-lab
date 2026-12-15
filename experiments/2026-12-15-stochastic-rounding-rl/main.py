#!/usr/bin/env python3
"""Offline simulation: Round-to-Nearest (RTN) vs Stochastic Rounding (SR) in 4-bit RL.

Demonstrates the core mechanism from arXiv:2612.18291 ("Stochastic Rounding Enables
End-to-End Low-Precision Asynchronous RL"): small RL updates vanish under RTN at
4-bit quantization grids, while stochastic rounding preserves unbiased parameter drift.
Uses Python 3 standard library only.
"""

from __future__ import annotations

import math
import random

NUM_WEIGHTS = 2048
GRID_STEP = 0.25          # Coarse 4-bit quantization grid spacing
RL_STEP = 0.002           # Small per-step RL update (<< GRID_STEP / 2 = 0.125)
NUM_STEPS = 200           # Total target drift = 0.40 (= 1.6 grid steps)
SUB_THRESHOLD_STEPS = 50  # Total target drift = 0.10 (< half grid step 0.125)
SEED = 42


def rtn_quantize(x: float, step: float) -> float:
    return round(x / step) * step


def sr_quantize(x: float, step: float, rng: random.Random) -> float:
    scaled = x / step
    lo = math.floor(scaled)
    prob_up = scaled - lo
    q = lo + (1 if rng.random() < prob_up else 0)
    return q * step


def main() -> None:
    rng = random.Random(SEED)

    # Scenario A: Sub-threshold RL drift (50 steps -> +0.10, less than half grid step 0.125)
    # Master weights start on grid points 0.0 and drift by +0.10.
    target_sub = SUB_THRESHOLD_STEPS * RL_STEP
    rtn_sub = [rtn_quantize(target_sub, GRID_STEP) for _ in range(NUM_WEIGHTS)]
    sr_sub = [sr_quantize(target_sub, GRID_STEP, rng) for _ in range(NUM_WEIGHTS)]

    rtn_sub_mean = sum(rtn_sub) / NUM_WEIGHTS
    sr_sub_mean = sum(sr_sub) / NUM_WEIGHTS
    rtn_sub_moved_pct = 100.0 * sum(1 for w in rtn_sub if w != 0.0) / NUM_WEIGHTS
    sr_sub_moved_pct = 100.0 * sum(1 for w in sr_sub if w != 0.0) / NUM_WEIGHTS

    # Scenario B: Iterative low-precision updates (200 steps of +0.002 each -> +0.40 total)
    # In-place quantized weights updated each step via RTN vs SR.
    w_master = 0.0
    w_rtn = [0.0] * NUM_WEIGHTS
    w_sr = [0.0] * NUM_WEIGHTS

    for _ in range(NUM_STEPS):
        w_master += RL_STEP
        w_rtn = [rtn_quantize(w + RL_STEP, GRID_STEP) for w in w_rtn]
        w_sr = [sr_quantize(w + RL_STEP, GRID_STEP, rng) for w in w_sr]

    rtn_iter_mean = sum(w_rtn) / NUM_WEIGHTS
    sr_iter_mean = sum(w_sr) / NUM_WEIGHTS
    rtn_capture_pct = 100.0 * rtn_iter_mean / w_master
    sr_capture_pct = 100.0 * sr_iter_mean / w_master

    rtn_abs_err = abs(w_master - rtn_iter_mean)
    sr_abs_err = abs(w_master - sr_iter_mean)

    # Assertions & structured checks
    checks = [
        (
            "半步长内同步：最近舍入捕获 0% 更新，随机舍入保留接近真实漂移",
            rtn_sub_moved_pct == 0.0 and abs(sr_sub_mean - target_sub) < 0.01,
        ),
        (
            "200 步低精度迭代：最近舍入完全卡死（捕获率 0%），随机舍入捕获率超 95%",
            rtn_capture_pct == 0.0 and 95.0 <= sr_capture_pct <= 105.0,
        ),
        (
            "群体均值误差：随机舍入相比最近舍入降低超过 20 倍",
            sr_abs_err > 0 and (rtn_abs_err / sr_abs_err) > 20.0,
        ),
    ]

    failed = 0
    for desc, ok in checks:
        tag = "[PASS]" if ok else "[FAIL]"
        print(f"{tag} {desc}")
        if not ok:
            failed += 1

    print(f"METRIC: 半步长内权重移动比例 (RTN) = {rtn_sub_moved_pct:.1f} %")
    print(f"METRIC: 半步长内权重移动比例 (随机舍入) = {sr_sub_moved_pct:.1f} %")
    print(f"METRIC: 200 步更新捕获率 (RTN) = {rtn_capture_pct:.1f} %")
    print(f"METRIC: 200 步更新捕获率 (随机舍入) = {sr_capture_pct:.1f} %")
    print(f"METRIC: 200 步均值绝对误差 (RTN) = {rtn_abs_err:.4f} units")
    print(f"METRIC: 200 步均值绝对误差 (随机舍入) = {sr_abs_err:.4f} units")
    print(
        f"RESULT: 4-bit 网格下最近舍入吞噬 100% 微小 RL 更新（误差 {rtn_abs_err:.4f}），"
        f"随机舍入无偏捕获 {sr_capture_pct:.1f}% 目标漂移（误差仅 {sr_abs_err:.4f}）。"
    )

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
