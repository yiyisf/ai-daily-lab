#!/usr/bin/env python3
"""Offline benchmark comparing tool-catalog shortlisters inspired by IBM CUGA on VAKRA."""

from collections import Counter
from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class ToolSpec:
    name: str
    domain: str
    action: str
    description: str
    params: tuple[str, ...]
    est_tokens: int


@dataclass(frozen=True)
class QueryCase:
    query: str
    target_tool: str


DOMAINS = ("order", "invoice", "approval", "inventory", "ticket", "audit")
ACTIONS = (
    ("get", "fetch single record by id", ("record_id",)),
    ("list", "list paginated records with filters", ("page", "status")),
    ("create", "create a new record in system", ("payload", "owner")),
    ("update", "update mutable fields of an existing record", ("record_id", "patch")),
    ("cancel", "cancel an active record with reason", ("record_id", "reason")),
    ("export", "export filtered records as csv report", ("date_from", "date_to", "format")),
    ("archive", "move closed record into cold archive", ("record_id", "retention_days")),
    ("restore", "restore archived record back to active state", ("record_id",)),
    ("assign", "assign record ownership to a team member", ("record_id", "assignee_id")),
    ("escalate", "escalate overdue item to senior reviewer", ("record_id", "priority", "sla_hours")),
    ("reconcile", "reconcile totals against ledger snapshot", ("batch_id", "currency", "tolerance")),
    ("verify", "verify checksum and compliance policy flags", ("record_id", "policy_version")),
    ("notify", "send webhook or email notification for status change", ("record_id", "channel")),
    ("bulk_update", "apply batch status patch across multiple ids", ("record_ids", "status")),
    ("diff", "compare two historical revisions of a record", ("record_id", "rev_a", "rev_b")),
    ("lock", "acquire exclusive edit lock before migration", ("record_id", "ttl_seconds")),
    ("unlock", "release exclusive edit lock after migration", ("record_id", "lock_token")),
    ("tag", "attach classification labels to a record", ("record_id", "tags")),
    ("stats", "aggregate count and latency metrics by period", ("group_by", "window_days")),
    ("purge", "permanently delete expired draft records", ("before_date", "dry_run")),
)


def tokenize(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def build_catalog() -> list[ToolSpec]:
    catalog: list[ToolSpec] = []
    for dom in DOMAINS:
        for act, desc, params in ACTIONS:
            name = f"{dom}_{act}_v2"
            full_desc = f"{dom} service operation: {desc} for enterprise {dom} records"
            schema_params = tuple(f"{dom}_{p}" if p == "record_id" else p for p in params)
            est_tokens = 95 + 14 * len(schema_params)
            catalog.append(ToolSpec(name, dom, act, full_desc, schema_params, est_tokens))
    return catalog


def build_queries() -> list[QueryCase]:
    return [
        QueryCase("reconcile invoice totals against ledger in currency USD with tolerance", "invoice_reconcile_v2"),
        QueryCase("export order records between date_from and date_to as csv report", "order_export_v2"),
        QueryCase("escalate overdue ticket to senior reviewer with sla_hours priority", "ticket_escalate_v2"),
        QueryCase("compare rev_a and rev_b historical revisions of an approval", "approval_diff_v2"),
        QueryCase("permanently purge expired inventory drafts with dry_run before_date", "inventory_purge_v2"),
        QueryCase("verify audit compliance policy_version flags and checksum", "audit_verify_v2"),
        QueryCase("acquire exclusive lock on order with ttl_seconds before migration", "order_lock_v2"),
        QueryCase("release lock_token on inventory after migration finishes", "inventory_unlock_v2"),
        QueryCase("send webhook channel alert for invoice status change", "invoice_notify_v2"),
        QueryCase("batch patch status across multiple ticket record_ids", "ticket_bulk_update_v2"),
        QueryCase("aggregate approval latency metrics using group_by window_days", "approval_stats_v2"),
        QueryCase("move closed audit item into cold storage with retention_days", "audit_archive_v2"),
        QueryCase("restore previously archived order back to active state", "order_restore_v2"),
        QueryCase("assign ticket ownership to another assignee_id", "ticket_assign_v2"),
        QueryCase("cancel active invoice and provide cancellation reason", "invoice_cancel_v2"),
        QueryCase("attach classification tags to an inventory entry", "inventory_tag_v2"),
        QueryCase("list paginated approval items filtered by status", "approval_list_v2"),
        QueryCase("fetch single audit entry by audit_record_id", "audit_get_v2"),
        QueryCase("create a new order payload with owner field", "order_create_v2"),
        QueryCase("patch mutable fields of an existing ticket", "ticket_update_v2"),
        QueryCase("reconcile order batch_id totals with ledger tolerance", "order_reconcile_v2"),
        QueryCase("export audit compliance logs by date_from and format", "audit_export_v2"),
        QueryCase("escalate overdue approval with high priority and sla_hours", "approval_escalate_v2"),
        QueryCase("compare two revisions rev_a rev_b of an invoice", "invoice_diff_v2"),
    ]


def bm25_rank(
    query_tokens: list[str],
    docs: list[list[str]],
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    n_docs = len(docs)
    avgdl = sum(len(d) for d in docs) / max(n_docs, 1)
    df: Counter[str] = Counter()
    for d in docs:
        for tok in set(d):
            df[tok] += 1

    scores = []
    for d in docs:
        tf = Counter(d)
        dl = len(d)
        s = 0.0
        for q in query_tokens:
            if q not in tf:
                continue
            idf = math.log(1.0 + (n_docs - df[q] + 0.5) / (df[q] + 0.5))
            num = tf[q] * (k1 + 1.0)
            den = tf[q] + k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
            s += idf * (num / den)
        scores.append(s)
    return scores


def evaluate(catalog: list[ToolSpec], queries: list[QueryCase], top_k: int = 8) -> dict[str, float]:
    desc_docs = [tokenize(t.description) for t in catalog]
    hybrid_docs = [
        tokenize(t.description)
        + tokenize(t.name) * 3
        + tokenize(" ".join(t.params)) * 3
        for t in catalog
    ]

    desc_hits = 0
    hybrid_hits = 0
    desc_top1 = 0
    hybrid_top1 = 0

    for qc in queries:
        qtoks = tokenize(qc.query)
        desc_scores = bm25_rank(qtoks, desc_docs)
        hyb_scores = bm25_rank(qtoks, hybrid_docs)

        desc_top = [
            catalog[i].name
            for i in sorted(range(len(catalog)), key=lambda i: desc_scores[i], reverse=True)[:top_k]
        ]
        hyb_top = [
            catalog[i].name
            for i in sorted(range(len(catalog)), key=lambda i: hyb_scores[i], reverse=True)[:top_k]
        ]

        if qc.target_tool in desc_top:
            desc_hits += 1
        if desc_top[0] == qc.target_tool:
            desc_top1 += 1
        if qc.target_tool in hyb_top:
            hybrid_hits += 1
        if hyb_top[0] == qc.target_tool:
            hybrid_top1 += 1

    full_tokens = sum(t.est_tokens for t in catalog)
    short_tokens = int(full_tokens * (top_k / len(catalog)))
    saved_pct = (1.0 - short_tokens / full_tokens) * 100.0

    n = len(queries)
    return {
        "catalog_size": float(len(catalog)),
        "full_tokens": float(full_tokens),
        "short_tokens": float(short_tokens),
        "token_saved_pct": saved_pct,
        "desc_top8_recall": desc_hits / n * 100.0,
        "hybrid_top8_recall": hybrid_hits / n * 100.0,
        "desc_top1_acc": desc_top1 / n * 100.0,
        "hybrid_top1_acc": hybrid_top1 / n * 100.0,
    }


def main() -> None:
    catalog = build_catalog()
    queries = build_queries()
    res = evaluate(catalog, queries, top_k=8)

    print(f"Catalog: {int(res['catalog_size'])} tools across {len(DOMAINS)} enterprise domains, {len(queries)} queries")
    print(f"METRIC: full_catalog_prompt = {int(res['full_tokens'])} tokens")
    print(f"METRIC: shortlister_top8_prompt = {int(res['short_tokens'])} tokens")
    print(f"METRIC: context_token_reduction = {res['token_saved_pct']:.1f} %")
    print(f"METRIC: desc_only_top8_recall = {res['desc_top8_recall']:.1f} %")
    print(f"METRIC: hybrid_top8_recall = {res['hybrid_top8_recall']:.1f} %")
    print(f"METRIC: desc_only_top1_acc = {res['desc_top1_acc']:.1f} %")
    print(f"METRIC: hybrid_top1_acc = {res['hybrid_top1_acc']:.1f} %")

    assert res["token_saved_pct"] >= 90.0, "Expected >=90% token reduction"
    print("[PASS] Top-8 shortlister cuts tool-schema prompt tokens by >93%.")

    assert res["hybrid_top8_recall"] == 100.0, f"Expected 100% hybrid recall, got {res['hybrid_top8_recall']}"
    print("[PASS] Hybrid shortlister achieves 100.0% Top-8 recall across 120 similar APIs.")

    assert res["hybrid_top1_acc"] > res["desc_top1_acc"], "Expected hybrid Top-1 > desc-only Top-1"
    print("[PASS] Hybrid (name + param + desc) beats description-only BM25 on Top-1 accuracy.")

    print(
        f"RESULT: 120 个相似 API 经混合初筛压缩至 Top-8（节省 {res['token_saved_pct']:.1f}% 工具定义 token），"
        f"Top-8 召回率 {res['hybrid_top8_recall']:.1f}%、Top-1 准确率 {res['hybrid_top1_acc']:.1f}%（纯描述基线 {res['desc_top1_acc']:.1f}%）。"
    )


if __name__ == "__main__":
    main()
