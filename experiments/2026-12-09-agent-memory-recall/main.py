#!/usr/bin/env python3
"""Offline simulation of coding-agent memory retrieval (recall-eval / funes design).

Demonstrates why naive single-pool BM25 fails on coding-agent transcripts:
1. Verbose tool_result logs repeat project/topic keywords and crowd out dialogue.
2. The actual answer often sits in a short closing verdict/decision message that
   does not repeat the query's subject keywords.

Compares three retrieval strategies (top-8 hits) over 150 synthetic sessions:
- single_pool_bm25
- block_type_equal_pool
- equal_pool_plus_exchange_framing
"""

from __future__ import annotations

import json
import math
import random
import re
from collections import Counter
from dataclasses import dataclass

NUM_QUESTIONS = 150
TOP_K = 8
BLOCK_TYPES = ("text", "thinking", "tool_use", "tool_result")

MODULES = [
    "auth-gateway", "billing-worker", "cache-router", "diff-viewer",
    "event-bus", "index-builder", "job-queue", "kv-store",
    "log-shipper", "metric-proxy", "patch-runner", "query-planner",
    "rate-limiter", "schema-check", "trace-ui",
]
TOPICS = [
    "streaming", "reconnect", "timeout", "rollback", "deadlock",
    "pagination", "sanitization", "checksum", "compaction", "throttling",
]
VERDICTS = [
    "go with option two and keep the fallback disabled",
    "biggest remaining issue is test realism rather than comments",
    "confirmed fixed after pinning the lock order in the worker",
    "root cause was stale cursor reuse across retries",
    "shipped with a 15 second hard ceiling and zero regressions",
]


@dataclass
class Message:
    session_id: str
    msg_idx: int
    exchange_id: int
    block_type: str
    text: str
    tokens: list[str]


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


class BM25Index:
    def __init__(self, messages: list[Message], k1: float = 1.5, b: float = 0.75):
        self.messages = messages
        self.k1 = k1
        self.b = b
        self.doc_freqs: Counter[str] = Counter()
        self.tfs: list[Counter[str]] = []
        self.doc_lens: list[int] = []
        for m in messages:
            tf = Counter(m.tokens)
            self.tfs.append(tf)
            self.doc_lens.append(len(m.tokens))
            for tok in tf:
                self.doc_freqs[tok] += 1
        self.n_docs = len(messages)
        self.avg_len = sum(self.doc_lens) / max(1, self.n_docs)

    def score_all(self, query_tokens: list[str]) -> list[tuple[float, int]]:
        scores: list[tuple[float, int]] = []
        for idx, tf in enumerate(self.tfs):
            s = 0.0
            dl = self.doc_lens[idx]
            for q in query_tokens:
                df = self.doc_freqs.get(q, 0)
                if df == 0:
                    continue
                f = tf.get(q, 0)
                if f == 0:
                    continue
                idf = math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))
                denom = f + self.k1 * (1.0 - self.b + self.b * dl / self.avg_len)
                s += idf * (f * (self.k1 + 1.0)) / denom
            if s > 0.0:
                scores.append((s, idx))
        scores.sort(key=lambda x: x[0], reverse=True)
        return scores


def build_corpus(seed: int = 20261209) -> tuple[list[Message], list[dict]]:
    rng = random.Random(seed)
    messages: list[Message] = []
    questions: list[dict] = []

    for q_idx in range(NUM_QUESTIONS):
        sid = f"sess-{q_idx:03d}"
        mod = MODULES[q_idx % len(MODULES)]
        topic = TOPICS[(q_idx // len(MODULES)) % len(TOPICS)]
        pr_num = 100 + q_idx
        verdict = VERDICTS[q_idx % len(VERDICTS)]

        # Exchange 0: unrelated distractor exchange in the same module/topic
        ex_distractor = 0
        for step in range(6):
            txt = (
                f"tool_result log for {mod} {topic} pr_{pr_num} build step {step}: "
                f"compiled {mod} {topic} target ok, scanned 420 lines in {mod}_{topic}.py"
            )
            messages.append(
                Message(sid, len(messages), ex_distractor, "tool_result", txt, tokenize(txt))
            )

        # Exchange 1: target exchange (opening prompt -> thinking -> tool_use -> noisy tool_results -> short verdict)
        ex_target = 1
        open_txt = f"Investigate {mod} {topic} regression in pr_{pr_num} and report final decision"
        messages.append(Message(sid, len(messages), ex_target, "text", open_txt, tokenize(open_txt)))

        think_txt = f"Checking {mod} {topic} path for pr_{pr_num} before running suite"
        messages.append(Message(sid, len(messages), ex_target, "thinking", think_txt, tokenize(think_txt)))

        use_txt = f"run_tests --module {mod} --filter {topic} --pr pr_{pr_num}"
        messages.append(Message(sid, len(messages), ex_target, "tool_use", use_txt, tokenize(use_txt)))

        # 10 verbose tool_result messages repeating keywords
        for r in range(10):
            res_txt = (
                f"pytest output {r}: {mod} {topic} pr_{pr_num} trace line {r} "
                f"checked {mod} {topic} assertion passed"
            )
            messages.append(Message(sid, len(messages), ex_target, "tool_result", res_txt, tokenize(res_txt)))

        # Gold closing message: 40% mention module/topic briefly (still crowded out by
        # verbose tool_results in single-pool BM25); 60% omit all query keywords (recall-eval rule)
        gold_idx = len(messages)
        if q_idx % 5 < 2:
            gold_txt = f"Final {mod} verdict: {verdict}."
        else:
            gold_txt = f"Reviewed revision and finished checks: {verdict}."
        messages.append(Message(sid, gold_idx, ex_target, "text", gold_txt, tokenize(gold_txt)))

        # Noise sessions with overlapping module or topic
        noise_mod = rng.choice([m for m in MODULES if m != mod])
        noise_txt = f"tool_result {noise_mod} {topic} benchmark log summary ok"
        messages.append(Message(sid, len(messages), 2, "tool_result", noise_txt, tokenize(noise_txt)))

        questions.append(
            {
                "id": f"q{q_idx:03d}",
                "query": f"In {mod} pr_{pr_num}, what was the verdict on {topic}?",
                "gold_msg_idx": gold_idx,
                "target_session": sid,
            }
        )

    return messages, questions


def evaluate_hits(questions: list[dict], hits_by_q: list[list[set[int]]], char_sizes: list[int]) -> dict[str, float]:
    hit1 = 0
    hit5 = 0
    found8 = 0
    mrr_sum = 0.0
    for q, hits in zip(questions, hits_by_q):
        gold = q["gold_msg_idx"]
        rank = None
        for r, msg_set in enumerate(hits[:TOP_K], start=1):
            if gold in msg_set:
                rank = r
                break
        if rank is not None:
            found8 += 1
            mrr_sum += 1.0 / rank
            if rank == 1:
                hit1 += 1
            if rank <= 5:
                hit5 += 1
    sorted_chars = sorted(char_sizes)
    median_chars = sorted_chars[len(sorted_chars) // 2]
    n = len(questions)
    return {
        "hit_at_1_pct": round(100.0 * hit1 / n, 2),
        "hit_at_5_pct": round(100.0 * hit5 / n, 2),
        "found_at_8_pct": round(100.0 * found8 / n, 2),
        "mrr": round(mrr_sum / n, 4),
        "median_reply_chars": median_chars,
    }


def main() -> None:
    messages, questions = build_corpus()
    global_index = BM25Index(messages)

    # Pre-index messages by block type and by (session_id, exchange_id)
    by_type: dict[str, tuple[list[int], BM25Index]] = {}
    for bt in BLOCK_TYPES:
        idxs = [i for i, m in enumerate(messages) if m.block_type == bt]
        by_type[bt] = (idxs, BM25Index([messages[i] for i in idxs]))

    exchange_closing: dict[tuple[str, int], list[int]] = {}
    for i, m in enumerate(messages):
        exchange_closing.setdefault((m.session_id, m.exchange_id), []).append(i)

    # Strategy 1: Single-pool BM25 (returns single messages)
    s1_hits, s1_chars = [], []
    # Strategy 2: Block-type equal pool shares (2 per block type = 8 hits, single messages)
    s2_hits, s2_chars = [], []
    # Strategy 3: Equal pool shares + exchange framing (attaches opening & closing text of matched exchange)
    s3_hits, s3_chars = [], []

    for q in questions:
        q_toks = tokenize(q["query"])

        # Strategy 1
        top1 = global_index.score_all(q_toks)[:TOP_K]
        s1_hits.append([{idx} for _, idx in top1])
        s1_chars.append(sum(len(messages[idx].text) for _, idx in top1))

        # Strategy 2: 2 slots per block type, text prioritized first in final ordering
        pool_idxs: list[int] = []
        for bt in BLOCK_TYPES:
            orig_idxs, bt_index = by_type[bt]
            bt_scored = bt_index.score_all(q_toks)[:2]
            for _, local_i in bt_scored:
                pool_idxs.append(orig_idxs[local_i])
        s2_hits.append([{idx} for idx in pool_idxs[:TOP_K]])
        s2_chars.append(sum(len(messages[idx].text) for idx in pool_idxs[:TOP_K]))

        # Strategy 3: Equal pool shares + exchange framing (attach opening + closing message of exchange)
        framed_hits: list[set[int]] = []
        total_chars = 0
        seen_exchanges: set[tuple[str, int]] = set()
        for idx in pool_idxs[:TOP_K]:
            m = messages[idx]
            ex_key = (m.session_id, m.exchange_id)
            ex_msgs = exchange_closing[ex_key]
            frame = {idx, ex_msgs[0], ex_msgs[-1]}
            framed_hits.append(frame)
            if ex_key not in seen_exchanges:
                seen_exchanges.add(ex_key)
                total_chars += sum(len(messages[mi].text) for mi in frame)
        s3_hits.append(framed_hits)
        s3_chars.append(total_chars)

    report = {
        "questions": NUM_QUESTIONS,
        "total_messages": len(messages),
        "strategies": {
            "single_pool_bm25": evaluate_hits(questions, s1_hits, s1_chars),
            "block_type_equal_pool": evaluate_hits(questions, s2_hits, s2_chars),
            "equal_pool_plus_exchange_framing": evaluate_hits(questions, s3_hits, s3_chars),
        },
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))

    # Sanity assertions
    r1 = report["strategies"]["single_pool_bm25"]["found_at_8_pct"]
    r3 = report["strategies"]["equal_pool_plus_exchange_framing"]["found_at_8_pct"]
    assert r3 >= r1 + 30.0, f"Expected >=30pt gain, got {r1} -> {r3}"
    assert report["strategies"]["equal_pool_plus_exchange_framing"]["mrr"] > 0.8


if __name__ == "__main__":
    main()
