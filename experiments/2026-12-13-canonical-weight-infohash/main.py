#!/usr/bin/env python3
"""Offline verification of PirateFace Canonical Packing Standard v1 for open-weight models.

Implements:
- Exact piece_length(total_size) formula from PACKING_SPEC.md
- Component-wise UTF-8 byte path sorting (`a/b` before `a.txt`)
- BEP 47 zero padding alignment to piece boundaries
- BEP 52 16 KiB SHA-256 Merkle root computation
- Canonical bencoding + 6-key `info` dictionary hashing (v1 btih + v2 btmh)

Compares naive multi-node packing (divergent OS walk order / piece sizes) against
canonical packing across 20 simulated independent mirror nodes.
"""

from __future__ import annotations

import hashlib
import json
import random

BLOCK = 16_384
MIN_EXP, MAX_EXP, TARGET_PIECES, MAX_PIECES = 18, 26, 2000, 57_000


def piece_length(total_size: int) -> int:
    exp = MIN_EXP
    while exp < MAX_EXP and total_size / (1 << exp) > TARGET_PIECES:
        exp += 1
    while total_size / (1 << exp) > MAX_PIECES and exp < MAX_EXP + 2:
        exp += 1
    return 1 << exp


def bencode(obj: object) -> bytes:
    if isinstance(obj, int):
        return f"i{obj}e".encode("ascii")
    if isinstance(obj, bytes):
        return f"{len(obj)}:".encode("ascii") + obj
    if isinstance(obj, str):
        raw = obj.encode("utf-8")
        return f"{len(raw)}:".encode("ascii") + raw
    if isinstance(obj, list):
        return b"l" + b"".join(bencode(x) for x in obj) + b"e"
    if isinstance(obj, dict):
        items = []
        for k, v in obj.items():
            kb = k.encode("utf-8") if isinstance(k, str) else k
            items.append((kb, v))
        items.sort(key=lambda kv: kv[0])
        return b"d" + b"".join(bencode(k) + bencode(v) for k, v in items) + b"e"
    raise TypeError(f"Unsupported type for bencode: {type(obj)}")


def merkle_root_16k(data: bytes) -> bytes:
    if not data:
        return b""
    leaves = [
        hashlib.sha256(data[i : i + BLOCK]).digest()
        for i in range(0, len(data), BLOCK)
    ]
    # Pad leaf count to next power of two with 32-byte zero hashes (BEP 52)
    n = 1
    while n < len(leaves):
        n <<= 1
    zero_hash = b"\x00" * 32
    leaves.extend([zero_hash] * (n - len(leaves)))
    level = leaves
    while len(level) > 1:
        level = [
            hashlib.sha256(level[i] + level[i + 1]).digest()
            for i in range(0, len(level), 2)
        ]
    return level[0]


def build_canonical_info(model_name: str, files: list[tuple[str, bytes]]) -> dict:
    # Component-wise UTF-8 byte sort: a/b ([b"a", b"b"]) < a.txt ([b"a.txt"])
    sorted_files = sorted(
        files, key=lambda item: [p.encode("utf-8") for p in item[0].split("/")]
    )
    total_size = sum(len(data) for _, data in sorted_files)
    plen = piece_length(total_size)

    v1_files: list[dict] = []
    file_tree: dict = {}
    stream = bytearray()

    for idx, (rel_path, data) in enumerate(sorted_files):
        parts = rel_path.split("/")
        v1_files.append({"length": len(data), "path": parts})
        stream.extend(data)

        # Insert into BEP 52 nested file tree
        node = file_tree
        for comp in parts[:-1]:
            node = node.setdefault(comp, {})
        entry: dict = {"length": len(data)}
        if len(data) > 0:
            entry["pieces root"] = merkle_root_16k(data)
        node[parts[-1]] = {"": entry}

        # BEP 47 zero padding for multi-file torrents so each file ends on piece edge
        if len(sorted_files) > 1 and idx < len(sorted_files) - 1:
            rem = len(data) % plen
            if rem != 0:
                pad_len = plen - rem
                v1_files.append({"attr": "p", "length": pad_len, "path": [".pad", str(pad_len)]})
                stream.extend(b"\x00" * pad_len)

    pieces = b"".join(
        hashlib.sha1(stream[i : i + plen]).digest()
        for i in range(0, len(stream), plen)
    )

    return {
        "file tree": file_tree,
        "files": v1_files,
        "meta version": 2,
        "name": model_name,
        "piece length": plen,
        "pieces": pieces,
    }


def build_naive_info(model_name: str, files: list[tuple[str, bytes]], plen: int) -> dict:
    # Naive tool: preserves OS walk order (or whole-string sort) and arbitrary piece size
    v1_files = [{"length": len(data), "path": rel.split("/")} for rel, data in files]
    stream = b"".join(data for _, data in files)
    pieces = b"".join(
        hashlib.sha1(stream[i : i + plen]).digest()
        for i in range(0, len(stream), plen)
    )
    return {"files": v1_files, "name": model_name, "piece length": plen, "pieces": pieces}


def main() -> None:
    rng = random.Random(20261213)
    # Synthetic open-weight folder including tricky component-vs-string sort pair (`a/b.json` vs `a.txt`)
    base_files = [
        ("config.json", b'{"architectures":["LlamaForCausalLM"],"hidden_size":2048}\n'),
        ("tokenizer.json", b'{"version":"1.0","vocab_size":32000}\n' * 120),
        ("model-00001-of-00002.safetensors", bytes([i % 251 for i in range(300_000)])),
        ("model-00002-of-00002.safetensors", bytes([(i * 7) % 251 for i in range(280_000)])),
        ("a/b.json", b'{"nested":true}\n'),
        ("a.txt", b"readme note\n"),
    ]

    # Verify component-wise sort order (`a/b.json` MUST precede `a.txt`)
    comp_sorted = [
        p for p, _ in sorted(base_files, key=lambda x: [s.encode() for s in x[0].split("/")])
    ]
    str_sorted = [p for p, _ in sorted(base_files, key=lambda x: x[0])]

    naive_btihs: set[str] = set()
    canon_btihs: set[str] = set()
    canon_btmhs: set[str] = set()

    for node_id in range(20):
        shuffled = list(base_files)
        rng.shuffle(shuffled)
        naive_plen = rng.choice([262_144, 524_288, 1_048_576])

        naive_raw = bencode(build_naive_info("demo-model-7b", shuffled, naive_plen))
        naive_btihs.add(hashlib.sha1(naive_raw).hexdigest())

        canon_raw = bencode(build_canonical_info("demo-model-7b", shuffled))
        canon_btihs.add(hashlib.sha1(canon_raw).hexdigest())
        canon_btmhs.add(hashlib.sha256(canon_raw).hexdigest())

    report = {
        "mirror_nodes_simulated": 20,
        "canonical_piece_length_bytes": piece_length(sum(len(d) for _, d in base_files)),
        "sort_order_check": {
            "component_sort_a_slash_b_before_a_dot_txt": comp_sorted.index("a/b.json") < comp_sorted.index("a.txt"),
            "whole_string_sort_reverses_them": str_sorted.index("a.txt") < str_sorted.index("a/b.json"),
        },
        "swarm_convergence": {
            "naive_unique_infohashes": len(naive_btihs),
            "canonical_unique_v1_btih": len(canon_btihs),
            "canonical_unique_v2_btmh": len(canon_btmhs),
            "canonical_btih": next(iter(canon_btihs)),
            "canonical_btmh": next(iter(canon_btmhs)),
        },
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))

    assert report["sort_order_check"]["component_sort_a_slash_b_before_a_dot_txt"] is True
    assert report["sort_order_check"]["whole_string_sort_reverses_them"] is True
    assert report["swarm_convergence"]["naive_unique_infohashes"] > 10
    assert report["swarm_convergence"]["canonical_unique_v1_btih"] == 1
    assert report["swarm_convergence"]["canonical_unique_v2_btmh"] == 1


if __name__ == "__main__":
    main()
