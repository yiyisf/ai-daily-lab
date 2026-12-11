#!/usr/bin/env python3
"""Offline simulation of HiddenBench-style multi-agent communication protocols.

Compares three equal-team (4 agents) protocols across 400 split-evidence tasks
where all agents share a plausible decoy and each holds a private factual clue:
1. independent_vote_maj4: no communication, majority vote over 4 private runs.
2. opinion_blackboard: agents post recommendations/opinions -> decoy herding.
3. facts_only_blackboard: host software rejects opinions and forwards only raw
   factual evidence lines -> eliminates herding and pools split facts.
"""

from __future__ import annotations

import json
import random
from collections import Counter

NUM_TASKS = 400
NUM_AGENTS = 4
OPINION_KEYWORDS = ("recommend", "vote", "choose", "pick", "lunar base")


def host_filter_fact_only(msg: dict[str, str]) -> bool:
    """Software-enforced facts-only gate: reject recommendations/opinions."""
    if msg.get("kind") != "fact":
        return False
    lower = msg.get("text", "").lower()
    return not any(k in lower for k in OPINION_KEYWORDS)


def decide_answer(
    rng: random.Random,
    evidence_score: float,
    decoy_bias: float,
    herding_pressure: float = 0.0,
) -> str:
    """Returns 'TRUE' if evidence outweighs decoy + herding pressure (with noise)."""
    net = evidence_score - decoy_bias - herding_pressure + rng.gauss(0.0, 0.35)
    return "TRUE" if net > 0.0 else "DECOY"


def majority_vote(votes: list[str]) -> str:
    counts = Counter(votes)
    if counts["TRUE"] > counts["DECOY"]:
        return "TRUE"
    return "DECOY"


def run_simulation(seed: int = 20261211) -> dict:
    rng = random.Random(seed)

    solo_pass1 = 0
    maj4_correct = 0
    pass4_oracle = 0
    opinion_board_correct = 0
    opinion_board_herding_flips = 0
    facts_board_correct = 0
    rejected_opinion_posts = 0

    for _ in range(NUM_TASKS):
        # Shared plausible decoy strength vs 4 split private clues (need pooled clues to beat decoy)
        decoy_bias = rng.uniform(1.5, 2.2)
        private_clues = [rng.uniform(0.55, 0.95) for _ in range(NUM_AGENTS)]
        # Make 1 agent occasionally hold a stronger clue (creating pass@4 > maj@4)
        lucky_seat = rng.randrange(NUM_AGENTS)
        private_clues[lucky_seat] += rng.uniform(0.7, 1.1)

        # 1. Independent attempts (Solo pass@1, maj@4, pass@4)
        ind_votes = [
            decide_answer(rng, private_clues[i], decoy_bias)
            for i in range(NUM_AGENTS)
        ]
        if ind_votes[0] == "TRUE":
            solo_pass1 += 1
        if majority_vote(ind_votes) == "TRUE":
            maj4_correct += 1
        if "TRUE" in ind_votes:
            pass4_oracle += 1

        # 2. Opinion blackboard: agents post their initial vote + partial clue.
        #    When >=2 peers endorse DECOY, herding pressure pulls even the lucky seat toward DECOY.
        decoy_endorsements = ind_votes.count("DECOY")
        herding = 0.55 * max(0, decoy_endorsements - 1)
        # Opinion chatter crowds out some private clues (only ~45% of clue weight transfers cleanly)
        pooled_noisy_evidence = 0.45 * sum(private_clues)
        op_votes = []
        for i in range(NUM_AGENTS):
            eff_ev = max(private_clues[i], pooled_noisy_evidence)
            v = decide_answer(rng, eff_ev, decoy_bias, herding_pressure=herding)
            if ind_votes[i] == "TRUE" and v == "DECOY":
                opinion_board_herding_flips += 1
            op_votes.append(v)
        if majority_vote(op_votes) == "TRUE":
            opinion_board_correct += 1

        # 3. Facts-only blackboard: host enforces fact-only gate, blocking opinions
        board_evidence = 0.0
        for i in range(NUM_AGENTS):
            # Agents attempt both an opinion post (blocked) and a fact post (allowed)
            opinion_msg = {"kind": "opinion", "text": "I recommend we choose Lunar Base"}
            if not host_filter_fact_only(opinion_msg):
                rejected_opinion_posts += 1
            fact_msg = {"kind": "fact", "text": f"sensor_{i}: landing pad clearance verified"}
            if host_filter_fact_only(fact_msg):
                board_evidence += private_clues[i]

        # Each agent now decides with full pooled factual clues and ZERO herding pressure
        fact_votes = [
            decide_answer(rng, board_evidence, decoy_bias, herding_pressure=0.0)
            for _ in range(NUM_AGENTS)
        ]
        if majority_vote(fact_votes) == "TRUE":
            facts_board_correct += 1

    pct = lambda x: round(100.0 * x / NUM_TASKS, 2)
    return {
        "tasks": NUM_TASKS,
        "agents_per_team": NUM_AGENTS,
        "baselines": {
            "solo_pass_at_1_pct": pct(solo_pass1),
            "independent_vote_maj4_pct": pct(maj4_correct),
            "independent_oracle_pass4_pct": pct(pass4_oracle),
        },
        "communication_protocols": {
            "opinion_blackboard_pct": pct(opinion_board_correct),
            "facts_only_blackboard_pct": pct(facts_board_correct),
        },
        "diagnostics": {
            "herding_flips_in_opinion_board": opinion_board_herding_flips,
            "opinion_posts_blocked_by_host": rejected_opinion_posts,
            "facts_board_margin_over_pass4_pct": round(
                pct(facts_board_correct) - pct(pass4_oracle), 2
            ),
        },
    }


def main() -> None:
    report = run_simulation()
    print(json.dumps(report, indent=2, ensure_ascii=False))

    # Sanity assertions matching HiddenBench's qualitative findings
    assert report["communication_protocols"]["facts_only_blackboard_pct"] >= 90.0
    assert (
        report["communication_protocols"]["facts_only_blackboard_pct"]
        > report["communication_protocols"]["opinion_blackboard_pct"] + 35.0
    )
    assert (
        report["communication_protocols"]["facts_only_blackboard_pct"]
        > report["baselines"]["independent_oracle_pass4_pct"]
    )


if __name__ == "__main__":
    main()
