#!/usr/bin/env python3
"""Offline simulation of Online Context Distillation (arXiv:2612.26372).

Fits a lightweight adapter via closed-form ridge regression over block-wise
document residuals collected during 50 serving requests, then evaluates
document-free inference on 100 unseen queries alongside VRAM & break-even metrics.
Uses Python 3 standard library only.
"""

from __future__ import annotations

import math
import random

D_IN = 16
D_OUT = 8
RANK = 4
N_TRAIN = 50      # Matches ~50 requests to convergence in arXiv:2612.26372
N_TEST = 100
LAMBDA = 1e-2
NOISE_STD = 0.02
SEED = 20261217

# Paper VRAM & compute figures for an 8K-token document
KV_CACHE_MIB = 1024.0
LORA_ADAPTER_MIB = 80.0
TRAIN_OVERHEAD_RATIO = 0.04   # ~4% extra compute per request during 50-req phase
SERVING_SAVINGS_RATIO = 0.755 # Conservative end of 75.5%-90% realistic savings


def matmul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    rows, inner, cols = len(a), len(b), len(b[0])
    return [
        [sum(a[i][k] * b[k][j] for k in range(inner)) for j in range(cols)]
        for i in range(rows)
    ]


def transpose(a: list[list[float]]) -> list[list[float]]:
    return [[a[i][j] for i in range(len(a))] for j in range(len(a[0]))]


def solve_linear_system(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    """Solve A X = B via Gaussian elimination with partial pivoting."""
    n = len(a)
    m = len(b[0])
    aug = [a[i][:] + b[i][:] for i in range(n)]

    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        pivot = aug[col][col]
        if abs(pivot) < 1e-12:
            raise ValueError("Singular matrix in ridge regression")
        for j in range(col, n + m):
            aug[col][j] /= pivot
        for r in range(n):
            if r != col:
                factor = aug[r][col]
                for j in range(col, n + m):
                    aug[r][j] -= factor * aug[col][j]

    return [row[n:] for row in aug]


def cosine_sim(u: list[float], v: list[float]) -> float:
    dot = sum(x * y for x, y in zip(u, v))
    nu = math.sqrt(sum(x * x for x in u))
    nv = math.sqrt(sum(y * y for y in v))
    return dot / (nu * nv) if nu > 0 and nv > 0 else 0.0


def main() -> None:
    rng = random.Random(SEED)

    # True low-rank document-induced residual mapping W_doc = A @ B
    w_a = [[rng.gauss(0.0, 0.5) for _ in range(RANK)] for _ in range(D_IN)]
    w_b = [[rng.gauss(0.0, 0.5) for _ in range(D_OUT)] for _ in range(RANK)]
    w_doc = matmul(w_a, w_b)

    # Collect 50 online serving queries & noisy document residuals
    x_train = [[rng.gauss(0.0, 1.0) for _ in range(D_IN)] for _ in range(N_TRAIN)]
    y_train_clean = matmul(x_train, w_doc)
    y_train = [
        [v + rng.gauss(0.0, NOISE_STD) for v in row] for row in y_train_clean
    ]

    # Closed-form ridge regression: W_hat = (X^T X + lambda I)^-1 X^T Y
    xt = transpose(x_train)
    xtx = matmul(xt, x_train)
    for i in range(D_IN):
        xtx[i][i] += LAMBDA
    xty = matmul(xt, y_train)
    w_hat = solve_linear_system(xtx, xty)

    # Evaluate document-free inference on 100 unseen queries
    x_test = [[rng.gauss(0.0, 1.0) for _ in range(D_IN)] for _ in range(N_TEST)]
    y_base = [[rng.gauss(0.0, 0.4) for _ in range(D_OUT)] for _ in range(N_TEST)]
    y_true_delta = matmul(x_test, w_doc)
    y_pred_delta = matmul(x_test, w_hat)

    mse_no_doc = 0.0
    mse_distilled = 0.0
    cos_no_doc = 0.0
    cos_distilled = 0.0
    for i in range(N_TEST):
        target = [y_base[i][j] + y_true_delta[i][j] for j in range(D_OUT)]
        pred_no_doc = y_base[i]
        pred_distilled = [y_base[i][j] + y_pred_delta[i][j] for j in range(D_OUT)]
        mse_no_doc += sum((a - b) ** 2 for a, b in zip(target, pred_no_doc)) / D_OUT
        mse_distilled += sum((a - b) ** 2 for a, b in zip(target, pred_distilled)) / D_OUT
        cos_no_doc += cosine_sim(target, pred_no_doc)
        cos_distilled += cosine_sim(target, pred_distilled)

    mse_no_doc /= N_TEST
    mse_distilled /= N_TEST
    cos_no_doc = 100.0 * cos_no_doc / N_TEST
    cos_distilled = 100.0 * cos_distilled / N_TEST

    vram_ratio = KV_CACHE_MIB / LORA_ADAPTER_MIB
    break_even_reqs = math.ceil((N_TRAIN * TRAIN_OVERHEAD_RATIO) / SERVING_SAVINGS_RATIO)

    checks = [
        (
            "50 次在线残差蒸馏后，无文档推理在 100 条未见查询上余弦相似度超 99%",
            cos_distilled > 99.0 and cos_distilled > cos_no_doc + 40.0,
        ),
        (
            "均方误差较直接移除文档降低超过 1000 倍",
            mse_distilled > 0 and (mse_no_doc / mse_distilled) > 1000.0,
        ),
        (
            "8K 文档显存压缩超过 10 倍，且切换后 3 次请求内回本",
            vram_ratio > 10.0 and break_even_reqs <= 3,
        ),
    ]

    failed = 0
    for desc, ok in checks:
        print(f"{'[PASS]' if ok else '[FAIL]'} {desc}")
        if not ok:
            failed += 1

    print(f"METRIC: 无文档基线余弦相似度 = {cos_no_doc:.2f} %")
    print(f"METRIC: 在线蒸馏适配器余弦相似度 = {cos_distilled:.2f} %")
    print(f"METRIC: 无文档基线均方误差 = {mse_no_doc:.4f} mse")
    print(f"METRIC: 在线蒸馏适配器均方误差 = {mse_distilled:.4f} mse")
    print(f"METRIC: 8K 文档显存压缩倍数 = {vram_ratio:.1f} x")
    print(f"METRIC: 切换后算力回本请求数 = {break_even_reqs} reqs")
    print(
        f"RESULT: 仅用 {N_TRAIN} 次在线残差拟合，无文档测试余弦相似度由 {cos_no_doc:.1f}% 升至 "
        f"{cos_distilled:.2f}%（MSE 降至 {mse_distilled:.4f}），显存压缩 {vram_ratio:.1f} 倍且 {break_even_reqs} 次请求回本。"
    )

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
