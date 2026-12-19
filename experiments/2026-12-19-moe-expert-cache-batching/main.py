"""Offline simulation of sparse MoE VRAM expert caching and batch PCIe amortization.

Models a 128-expert, top-8 sparse MoE layer with Zipfian expert routing skew
and compares:
  1. Naive CPU->GPU PCIe offload (no VRAM expert cache, batch=1)
  2. Pure LRU VRAM expert cache (48 resident slots, batch=1 vs batch=8)
  3. Frequency-aware (LFU-pinned) VRAM expert cache + concurrent batching (batch=1, 2, 4, 8)

Demonstrates why naive LRU thrashes under large decode batches (when unique experts
per batch approach cache capacity), whereas frequency-aware caching preserves hot
experts and amortizes cold PCIe fetches across concurrent tokens.
"""

from __future__ import annotations

import math
import random
from collections import Counter, OrderedDict


NUM_EXPERTS = 128
TOP_K = 8
CACHE_SLOTS = 48  # 37.5% of experts resident in VRAM (e.g. 24 GB GPU for ~50 GiB MoE)
EXPERT_SIZE_MIB = 20.0
ZIPF_ALPHA = 1.25
STEPS = 400
SEED = 20261219


def build_zipf_cdf(n: int, alpha: float) -> list[float]:
    weights = [1.0 / ((i + 1) ** alpha) for i in range(n)]
    total = sum(weights)
    cdf = []
    acc = 0.0
    for w in weights:
        acc += w / total
        cdf.append(acc)
    cdf[-1] = 1.0
    return cdf


def sample_unique_experts(rng: random.Random, cdf: list[float], k: int) -> list[int]:
    chosen: set[int] = set()
    while len(chosen) < k:
        u = rng.random()
        lo, hi = 0, len(cdf) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cdf[mid] < u:
                lo = mid + 1
            else:
                hi = mid
        chosen.add(lo)
    return sorted(chosen)


def simulate(batch_size: int, policy: str) -> dict[str, float]:
    rng = random.Random(SEED)
    cdf = build_zipf_cdf(NUM_EXPERTS, ZIPF_ALPHA)
    lru: OrderedDict[int, None] = OrderedDict()
    freq: Counter[int] = Counter()
    resident: set[int] = set()

    total_tokens = 0
    total_unique_requests = 0
    cache_hits = 0
    pcie_fetches = 0

    for _ in range(STEPS):
        needed: set[int] = set()
        for _ in range(batch_size):
            needed.update(sample_unique_experts(rng, cdf, TOP_K))
        total_tokens += batch_size
        total_unique_requests += len(needed)

        if policy == "none":
            pcie_fetches += len(needed)
            continue

        if policy == "lru":
            for exp_id in needed:
                if exp_id in lru:
                    cache_hits += 1
                    lru.move_to_end(exp_id)
                else:
                    pcie_fetches += 1
                    if len(lru) >= CACHE_SLOTS:
                        lru.popitem(last=False)
                    lru[exp_id] = None
        elif policy == "lfu":
            for exp_id in needed:
                freq[exp_id] += 1
                if exp_id in resident:
                    cache_hits += 1
                else:
                    pcie_fetches += 1
                    if len(resident) < CACHE_SLOTS:
                        resident.add(exp_id)
                    else:
                        victim = min(resident, key=lambda eid: (freq[eid], -eid))
                        if freq[exp_id] > freq[victim]:
                            resident.remove(victim)
                            resident.add(exp_id)
        else:
            raise ValueError(f"Unknown policy: {policy}")

    hit_rate = (cache_hits / total_unique_requests) if policy != "none" else 0.0
    mib_per_token = (pcie_fetches * EXPERT_SIZE_MIB) / total_tokens
    return {
        "batch_size": float(batch_size),
        "hit_rate_pct": round(hit_rate * 100.0, 2),
        "mib_per_token": round(mib_per_token, 2),
        "total_tokens": float(total_tokens),
    }


def main() -> None:
    baseline = simulate(batch_size=1, policy="none")
    lru_b1 = simulate(batch_size=1, policy="lru")
    lru_b8 = simulate(batch_size=8, policy="lru")
    lfu_b1 = simulate(batch_size=1, policy="lfu")
    lfu_b2 = simulate(batch_size=2, policy="lfu")
    lfu_b4 = simulate(batch_size=4, policy="lfu")
    lfu_b8 = simulate(batch_size=8, policy="lfu")

    reduction_lfu_b1 = baseline["mib_per_token"] / lfu_b1["mib_per_token"]
    reduction_lfu_b8 = baseline["mib_per_token"] / lfu_b8["mib_per_token"]

    print(f"METRIC: baseline_b1_mib_per_tok={baseline['mib_per_token']:.2f}")
    print(f"METRIC: lru_b1_hit_rate_pct={lru_b1['hit_rate_pct']:.2f}")
    print(f"METRIC: lru_b8_hit_rate_pct={lru_b8['hit_rate_pct']:.2f}")
    print(f"METRIC: lru_b8_mib_per_tok={lru_b8['mib_per_token']:.2f}")
    print(f"METRIC: lfu_b1_hit_rate_pct={lfu_b1['hit_rate_pct']:.2f}")
    print(f"METRIC: lfu_b1_mib_per_tok={lfu_b1['mib_per_token']:.2f}")
    print(f"METRIC: lfu_b2_mib_per_tok={lfu_b2['mib_per_token']:.2f}")
    print(f"METRIC: lfu_b4_mib_per_tok={lfu_b4['mib_per_token']:.2f}")
    print(f"METRIC: lfu_b8_hit_rate_pct={lfu_b8['hit_rate_pct']:.2f}")
    print(f"METRIC: lfu_b8_mib_per_tok={lfu_b8['mib_per_token']:.2f}")
    print(f"METRIC: pcie_reduction_lfu_b1_x={reduction_lfu_b1:.2f}")
    print(f"METRIC: pcie_reduction_lfu_b8_x={reduction_lfu_b8:.2f}")

    assert lfu_b1["hit_rate_pct"] >= 80.0, f"lfu b1 hit rate too low: {lfu_b1}"
    assert lfu_b8["hit_rate_pct"] > lru_b8["hit_rate_pct"], "Expected LFU to outperform LRU under batch=8"
    assert lfu_b8["mib_per_token"] < lfu_b4["mib_per_token"] < lfu_b2["mib_per_token"] < lfu_b1["mib_per_token"], (
        "Expected monotonic PCIe traffic reduction as batch size increases with LFU"
    )
    assert reduction_lfu_b8 >= 3.5, f"Expected >=3.5x PCIe reduction at batch=8, got {reduction_lfu_b8:.2f}x"
    assert math.isfinite(reduction_lfu_b8)

    print("[PASS] Frequency-aware VRAM expert cache + batch=8 amortization verified")
    print(
        f"RESULT: baseline={baseline['mib_per_token']:.2f} MiB/tok -> "
        f"lfu(b=1)={lfu_b1['mib_per_token']:.2f} MiB/tok ({lfu_b1['hit_rate_pct']:.1f}% hit) -> "
        f"lfu(b=8)={lfu_b8['mib_per_token']:.2f} MiB/tok ({reduction_lfu_b8:.2f}x PCIe reduction; "
        f"vs lru(b=8)={lru_b8['mib_per_token']:.2f} MiB/tok)"
    )


if __name__ == "__main__":
    main()
