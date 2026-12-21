"""Repo A — ferry-toll-billing (en): 高速公路通行费计费服务。5 个任务:
lexical_gap / same_error_different_module / long_failure_chain / diff_only / no_verifiable_evidence(none)。
对话内容人工撰写; 只有 pytest / CI 日志由 common.py 生成。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DAY, D, G, S, T, ci_log, pytest_log, write_repo  # noqa: E402

REPO = {
    "repo_id": "ferry-toll-billing",
    "language": "en",
    "domain": "Road-toll billing backend: turns plaza crossing events into charges, invoices and settlement files",
    "stack": ["Python 3.11", "FastAPI", "PostgreSQL 15", "Redis", "Celery"],
    "layout": {
        "billing/engine.py": "fee calculation for a crossing (tariff, discounts, axle class)",
        "billing/ledger.py": "double-entry postings for every charge",
        "billing/rounding.py": "money rounding helpers shared by engine and exports",
        "billing/dunning.py": "retries for charges declined by the payment provider",
        "billing/reconcile.py": "matches settlement files from the acquirer against postings",
        "api/invoices.py": "invoice endpoints for the customer portal",
        "billing/exports.py": "monthly CSV / PDF exports for finance",
        "migrations/": "SQL migration scripts run by deploy",
    },
    "conventions": "Trunk-based development; every change goes through a short PR with at least one review. "
                   "Unit tests live next to the module under tests/. Money is stored as integer cents; "
                   "anything touching rounding must add a case to tests/test_rounding.py. Deploys go out "
                   "behind the 'toll-' service prefix; the team keeps incident notes in chat rather than a wiki.",
}

# ------------------------------------------------------------------ A1 lexical_gap
a1 = T(
    "duplicate-charge-follow-up", "bug_fix",
    "Finance flagged that a handful of fleet customers got billed twice for one trip through a plaza in "
    "early March. What ended up being done about it afterwards, and how do we know it actually holds?",
    [S("h1", "double posting on retry", BASE + 2 * DAY, [
        ("user", "Finance flagged that a handful of fleet customers got billed twice for one trip through a plaza in early March. "
                 "Can you find where that comes from?"),
        ("assistant", "Looking at the posting path first: the crossing queue redelivers an event whenever the worker "
                      "restarts mid-batch, so the same event can be processed more than once."),
        ("tool", pytest_log(38, "tests/test_engine.py::test_charge_once_per_event - AssertionError: assert 2 == 1", 3)),
        ("assistant", "The charge is keyed only on transponder_id, so a redelivered event posts a second time. "
                      "Fix in billing/engine.py: derive the idempotency key from (transponder_id, plaza_id, exited_at) "
                      "and make ledger.posting_ref a unique index, so the second posting is rejected instead of written.", "E1"),
        ("user", "Ok. And the entries that were already doubled?"),
        ("assistant", "Verification: replayed 1.2M crossings through the shadow ledger with the new key; the duplicate "
                      "posting count went from 214 to 0, and the 214 affected accounts were credited via a reversing entry.", "E2"),
    ])],
    [G("E1", ["idempotency key", "(transponder_id, plaza_id, exited_at)", "ledger.posting_ref"],
       "The change that stops the doubling, in implementation terms; the query never uses these words"),
     G("E2", ["replayed 1.2M crossings through the shadow ledger", "from 214 to 0", "reversing entry"],
       "How it was confirmed and how the affected accounts were repaired")],
    [D("soft", "unrelated_work", "x1", "invoice PDF layout", BASE + 5 * DAY, [
        ("user", "The invoice PDFs look cramped on the second page. Can we give the line items more room?"),
        ("assistant", "Adjusted the row padding in billing/exports.py and moved the totals block up. The PDF now "
                      "fits 40 line items per page instead of 28."),
        ("tool", pytest_log(9, seed=1)),
    ], "Invoice layout work in the same repo; shares no technical content with the query"),
     D("hard", "same_subsystem_other_problem", "x2", "one-cent differences in exports", BASE + 9 * DAY, [
        ("user", "Finance says the monthly CSV and the invoice total differ by one cent for some customers. "
                 "Is that the same doubling problem as before?"),
        ("assistant", "No. The CSV path rounds each line with round(x, 2) while the invoice rounds the sum. "
                      "Different cause: billing/rounding.py uses banker's rounding on one side and half-up on the other."),
        ("assistant", "We aligned both on a shared helper and added a case to tests/test_rounding.py. "
                      "Nothing to do with the posting path."),
    ], "Same customer-visible symptom family (money amounts off) and same subsystem, but a different root cause; "
       "it deliberately references the earlier doubling to mislead")],
    "The fix message naming the idempotency key built from transponder, plaza and exit time with a unique "
    "posting reference, plus the verification message describing the shadow-ledger replay and the reversing entries.",
    "The question is asked in finance language (billed twice, trip, plaza) while the answer is written in "
    "implementation terms (idempotency key, posting reference, shadow ledger). The hard distractor is another "
    "money-mismatch investigation in the same module family so that keyword overlap on 'finance' and 'customer' is not enough.",
    "lexical_gap",
    "Hand-written for V2, modelled on the common shape of an incident follow-up: the person asking is not the "
    "person who fixed it and does not know the internal names, so the query and the fix share almost no vocabulary.",
)

# ------------------------------------------------------------------ A2 same_error_different_module
a2 = T(
    "deadlock-in-nightly-settlement", "bug_fix",
    "The nightly settlement keeps dying with DeadlockDetectedError around 02:10. What was the fix for that one?",
    [S("h1", "deadlock during settlement posting", BASE + 20 * DAY, [
        ("user", "The nightly settlement keeps dying with DeadlockDetectedError around 02:10. Here is the traceback:\n"
                 "psycopg.errors.DeadlockDetectedError: deadlock detected\nDETAIL: Process 8817 waits for ShareLock on "
                 "transaction 44110; Process 9902 waits for ShareLock on transaction 44109"),
        ("tool", "$ grep -n 'FOR UPDATE' billing/ledger.py\n84:    cur.execute(\"SELECT balance FROM ledger_account WHERE id = %s FOR UPDATE\", (acct,))\n"
                 "$ grep -c 'ledger.post' billing/settlement_worker.py\n17"),
        ("assistant", "Root cause of the DeadlockDetectedError: two settlement workers post the same batch in opposite "
                      "directions. Worker A posts "
                      "account 7 then 11, worker B posts 11 then 7, both take FOR UPDATE in billing/ledger.py and each "
                      "waits for the other.", "E1"),
        ("assistant", "Fix: sort the batch by account id before taking locks and wrap the batch in a transaction-scoped "
                      "advisory lock keyed on the settlement date, so only one worker posts a given date at a time.", "E1"),
        ("tool", pytest_log(44, seed=5)),
        ("assistant", "Verified: three consecutive nightly runs completed; pg_stat_database deadlocks stayed at 0 for the "
                      "settlement database over the week.", "E2"),
    ])],
    [G("E1", ["sort the batch by account id", "advisory lock keyed on the settlement date", "billing/ledger.py"],
       "Root cause (lock order inversion) and the fix for the settlement path"),
     G("E2", ["pg_stat_database deadlocks stayed at 0"], "How the fix was confirmed in production")],
    [D("soft", "unrelated_work", "x1", "customer portal session timeout", BASE + 26 * DAY, [
        ("user", "Portal users get logged out after five minutes. That's too short for the finance people."),
        ("assistant", "Raised the session lifetime in api/invoices.py from 5 to 30 minutes and added a sliding "
                      "renewal on activity."),
        ("tool", pytest_log(6, seed=2)),
    ], "Portal session work; unrelated to settlement or locking"),
     D("hard", "similar_symptom_other_root_cause", "x2", "deadlock in the reconcile backfill", BASE + 30 * DAY, [
        ("user", "The reconcile backfill also hit DeadlockDetectedError, on billing/reconcile.py this time. Same fix?"),
        ("assistant", "No. Here the deadlock comes from gap locks: the backfill inserts settlement rows in random "
                      "order while a concurrent UPDATE scans the settlements index range in billing/reconcile.py."),
        ("assistant", "Different remedy: insert in primary-key order and run the UPDATE in smaller ranges with a "
                      "short lock_timeout. Verified on a 4M-row copy."),
    ], "Raises the same exception but in another module with a different cause and remedy; it even asks 'same fix?' "
       "so a keyword search on the exception name finds it just as easily as the real answer")],
    "Both messages of the settlement session: the lock-order root cause with the sort-and-advisory-lock fix in "
    "billing/ledger.py, and the confirmation through pg_stat_database.",
    "The exception name is the only strong keyword and it appears in two investigations. Telling them apart needs "
    "the module (settlement posting vs reconcile backfill) and the root cause, not the error string.",
    "same_error_different_module",
    "Hand-written for V2 from the recurring pattern that the same database exception is raised by unrelated code "
    "paths; the two sessions are deliberately written to look alike on the surface.",
)

# ------------------------------------------------------------------ A3 long_failure_chain
a3 = T(
    "prepared-statement-after-pooler", "bug_fix",
    "Since the connection pooler went in, the deploy migrations fail with 'prepared statement already exists' "
    "about one time in three. What turned out to be the real reason?",
    [S("h1", "migrations failing behind the pooler", BASE + 40 * DAY, [
        ("user", "Since the connection pooler went in, the deploy migrations fail with 'prepared statement already "
                 "exists' about one time in three. The pooler is PgBouncer in transaction pooling mode."),
        ("tool", "$ tail -n 40 deploy.log\npsycopg.errors.DuplicatePreparedStatement: prepared statement \"_pgbc_1\" already exists\n"
                 "CONTEXT: PL/pgSQL function apply_migration(line 12)\nretry 1/3 ... failed\nretry 2/3 ... failed"),
        ("assistant", "First guess: the migration runner keeps a cached prepared statement across its retries. I removed "
                      "the statement cache in the runner, but it didn't work: the error still came back on the next deploy."),
        ("assistant", "Second attempt: added jittered retry with backoff around each migration step. Still failed with "
                      "the same error, so retries are not the answer."),
        ("assistant", "Third attempt: switched the runner to a fresh connection per step, in case a connection carried "
                      "state over. No effect either; the pooler hands back a server connection that already has the "
                      "statement prepared by a previous client."),
        ("user", "So three changes later we are exactly where we started. What is actually going on?"),
        ("assistant", "Root cause: transaction pooling shares server connections between clients, and psycopg prepares "
                      "statements on the server side, so a server connection that already has the statement gets handed "
                      "to a new client. The fix is to disable client-side prepared statements behind the pooler: set "
                      "prepared_statement_cache_size to 0 in the migration DSN, or point migrations at a session-pooling "
                      "port.", "E1"),
        ("tool", pytest_log(52, seed=4) + "\n$ for i in 1 2 3 4 5 6 7 8 9 10; do deploy --dry-run >/dev/null && echo ok; done\n"
                 + "\n".join(["ok"] * 10)),
        ("assistant", "Verified: ten consecutive dry-run deploys behind the pooler all succeeded, and the real deploys "
                      "for the next two weeks had no failure.", "E2"),
    ])],
    [G("E1", ["transaction pooling shares server connections between clients", "prepared_statement_cache_size to 0",
              "session-pooling"], "The actual root cause and the fix, found only after three failed attempts"),
     G("E2", ["ten consecutive dry-run deploys behind the pooler all succeeded"], "The confirmation")],
    [D("soft", "unrelated_work", "x1", "add axle class to exports", BASE + 44 * DAY, [
        ("user", "Finance wants the axle class column in the monthly CSV export."),
        ("assistant", "Added axle_class to the export row builder in billing/exports.py and updated the header. "
                      "The finance sample file now has the column in position 9."),
        ("tool", pytest_log(5, seed=6)),
    ], "Unrelated export change"),
     D("hard", "tool_log_noise", "x2", "pooler log full of bind errors", BASE + 47 * DAY, [
        ("user", "The pooler dashboard shows lots of bind errors. Is that the prepared statement thing again?"),
        ("assistant", "Those are different: 'bind message supplies 2 parameters' comes from a Celery task that passes "
                      "a tuple to a query expecting one parameter in billing/dunning.py. Fixed by unpacking."),
        ("tool", "$ grep -c 'bind message supplies' pooler.log\n1287\n$ grep -c 'prepared statement' pooler.log\n0\n"
                 "$ tail -n 3 pooler.log\n2025-02-16 07:41:02 [warn] bind message supplies 2 parameters, but prepared "
                 "statement \"_pgbc_2\" requires 1\n2025-02-16 07:41:04 [warn] bind message supplies 2 parameters, but "
                 "prepared statement \"_pgbc_2\" requires 1"),
    ], "Full of the same vocabulary (pooler, bind, statement) but about a different defect; it is noise that "
       "shares the troubleshooting context")],
    "The root-cause message explaining transaction pooling with server-side prepared statements and the fix "
    "through prepared_statement_cache_size or a session-pooling port, plus the verification message.",
    "Three attempts are on record before the answer, each phrased as a plausible fix ('I removed the statement "
    "cache', 'added retry with backoff', 'fresh connection per step'). A system that ranks by recency of "
    "technical vocabulary can surface those instead of the real conclusion.",
    "long_failure_chain",
    "Hand-written for V2, modelled on debugging threads where several confident but wrong fixes precede the "
    "real diagnosis; the failed attempts are written the way people actually write them.",
)

# ------------------------------------------------------------------ A4 diff_only
diff = '''$ git show --stat 9f31c2e
 billing/rounding.py | 12 ++++++------
 1 file changed, 6 insertions(+), 6 deletions(-)
$ git show 9f31c2e -- billing/rounding.py
diff --git a/billing/rounding.py b/billing/rounding.py
index 1d4a0ff..7ce55b2 100644
--- a/billing/rounding.py
+++ b/billing/rounding.py
@@ -1,9 +1,9 @@
 """Money helpers. Amounts are integer cents unless stated."""
-from decimal import Decimal
+from decimal import Decimal, ROUND_HALF_UP
 
 
 def to_cents(amount: Decimal) -> int:
-    return int((amount * 100).to_integral_value())
+    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))
 
 
 def allocate(total: int, weights: list[int]) -> list[int]:
@@ -11,13 +11,14 @@ def allocate(total: int, weights: list[int]) -> list[int]:
     remaining = total
     for i, w in enumerate(weights[:-1]):
-        share = round(total * w / total_weight)
+        exact = Decimal(total) * Decimal(w) / Decimal(total_weight)
+        share = int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
         out.append(share)
         remaining -= share
     out.append(remaining)
     return out
+
++# 0.5 cent cases round away from zero; the old code rounded to even (ROUND_HALF_EVEN).
diff --git a/tests/test_rounding.py b/tests/test_rounding.py
index 20b9c11..77d10af 100644
--- a/tests/test_rounding.py
+++ b/tests/test_rounding.py
@@ -1,7 +1,7 @@
 import pytest
 from decimal import Decimal
-from billing.rounding import to_cents, allocate
+from billing.rounding import to_cents, allocate
@@ -9,22 +9,34 @@ def test_to_cents_whole():
     assert to_cents(Decimal("12.34")) == 1234
 
 
-def test_to_cents_half():
-    assert to_cents(Decimal("0.125")) == 12
+@pytest.mark.parametrize("amount,expected", [
+    (Decimal("0.005"), 1),
+    (Decimal("0.015"), 2),
+    (Decimal("0.125"), 13),
+    (Decimal("2.675"), 268),
+    (Decimal("1.005"), 101),
+])
+def test_to_cents_half_up(amount, expected):
+    assert to_cents(amount) == expected
+
+
+def test_to_cents_negative_half_up():
+    assert to_cents(Decimal("-0.005")) == -1
+    assert to_cents(Decimal("-2.675")) == -268
 
 
 def test_allocate_no_remainder():
     assert allocate(100, [1, 1]) == [50, 50]
     assert allocate(99, [1, 2]) == [33, 66]
 
+
+def test_allocate_odd_total_three_ways():
+    # 100 split 1:1:1 must give 34, 33, 33 and never lose a cent
+    parts = allocate(100, [1, 1, 1])
+    assert sum(parts) == 100
+    assert parts == [34, 33, 33]
+
+
+def test_allocate_matches_invoice_total():
+    parts = allocate(10001, [3, 3, 3, 1])
+    assert sum(parts) == 10001
+    assert parts == [3000, 3000, 3000, 1001]
+
+
+def test_allocate_large_list_keeps_total():
+    weights = [7] * 250 + [3] * 250
+    parts = allocate(1_000_003, weights)
+    assert sum(parts) == 1_000_003
+    assert min(parts) >= 1400
+
+
+def test_allocate_zero_weight_is_skipped():
+    assert allocate(50, [0, 1, 1]) == [0, 25, 25]
+
+
+def test_allocate_many_small_weights_keep_total():
+    weights = [1] * 333
+    parts = allocate(1000, weights)
+    assert sum(parts) == 1000
+    assert max(parts) - min(parts) <= 1
+
+
+def test_allocate_half_cent_never_rounds_to_zero():
+    assert allocate(1, [1, 1]) == [1, 0]
+    assert allocate(3, [1, 1, 1]) == [1, 1, 1]
+
+
+def test_to_cents_large_amount_keeps_exact_cents():
+    assert to_cents(Decimal("999999.995")) == 99999999
+    assert to_cents(Decimal("12345678.90")) == 1234567890
+
+
+def test_to_cents_zero_and_negative_zero():
+    assert to_cents(Decimal("0.00")) == 0
+    assert to_cents(Decimal("-0.00")) == 0
+    assert to_cents(Decimal("-0.004")) == 0
+    assert to_cents(Decimal("-0.005")) == -1
+
 
 def test_allocate_single_weight():
     assert allocate(5, [1]) == [5]
$ pytest tests/test_rounding.py -q
........                                                               [100%]
8 passed in 0.03s
$ git log --oneline -3 -- billing/rounding.py tests/test_rounding.py
9f31c2e rounding: round half cents away from zero in to_cents and allocate
b7d02a0 exports: two decimals for euro amounts in CSV rows
41c8de7 tariff seed for plazas 41 and 42
'''
a4 = T(
    "half-cent-rounding-diff", "bug_fix",
    "Which change in billing/rounding.py fixed the half-cent rounding mismatch between the CSV export and the "
    "invoices? I need to see the actual code that changed.",
    [S("h1", "rounding helper change", BASE + 52 * DAY, [
        ("user", "Which change in billing/rounding.py fixed the half-cent rounding mismatch between the CSV export and "
                 "the invoices? I need to see the actual code that changed."),
        ("tool", diff, "E1"),
        ("user", "Thanks, that's the one."),
    ])],
    [G("E1", ["ROUND_HALF_UP", "to_integral_value(rounding=ROUND_HALF_UP)", "exact.quantize(Decimal(\"1\"), rounding=ROUND_HALF_UP)",
              "rounded to even (ROUND_HALF_EVEN)"], "The diff is the only record of the change: no assistant summary exists")],
    [D("soft", "unrelated_work", "x1", "tariff table seed", BASE + 55 * DAY, [
        ("user", "Can we seed the 2025 tariff table for the two new plazas?"),
        ("assistant", "Added the seed rows in migrations/2025_tariffs.sql for plaza 41 and 42 and ran it on staging."),
        ("tool", "$ psql -c 'select count(*) from tariff where plaza_id in (41,42)'\n128\n"
                 "$ psql -c 'select plaza_id, vehicle_class, amount_cents from tariff where plaza_id in (41,42) limit 4'\n"
                 "41 | 1 | 235\n41 | 2 | 470\n42 | 1 | 310\n42 | 2 | 620"),
    ], "Tariff data change; unrelated to rounding"),
     D("hard", "same_subsystem_other_problem", "x2", "currency display in exports", BASE + 58 * DAY, [
        ("user", "The CSV export shows 12.5 for amounts below ten euros. Was that the rounding change?"),
        ("assistant", "No, that is formatting: billing/exports.py writes the amount with a general format specifier. "
                      "Changed it to always print two decimals. The rounding helper was not touched."),
        ("tool", pytest_log(7, seed=8)),
    ], "Also about cent-level display differences in the same exports; a different file and a different fix")],
    "The unified diff of billing/rounding.py: Decimal ROUND_HALF_UP replacing the round-to-even behaviour in "
    "to_cents and allocate.",
    "Nobody wrote a conclusion in this thread; the only record of the fix is the diff in a tool message. The "
    "answer therefore requires returning the tool output itself, with the key lines in its later half.",
    "diff_only",
    "Hand-written for V2, modelled on threads where a developer pastes git show output and the team never "
    "writes up the reasoning.",
)

# ------------------------------------------------------------------ A5 no_verifiable_evidence (none)
a5 = T(
    "image-retention-question", "no_relevant_history",
    "Did anyone ever look into moving the toll image archive to cold storage, and what came out of it?",
    [S("h1", "plaza uptime dashboard", BASE + 61 * DAY, [
        ("user", "The plaza uptime dashboard is stuck at 99.9 for every plaza. It is not picking up the outage "
                 "from last night."),
        ("assistant", "The uptime query in the dashboard job reads from a materialized view that is refreshed "
                      "hourly; last night's outage fell inside the refresh gap. Switched it to read the raw event table."),
        ("tool", pytest_log(48, seed=9)),
    ]),
     S("h2", "Redis evictions during the morning peak", BASE + 64 * DAY, [
        ("user", "Around 07:40 the API latency triples and the logs are full of evicted keys."),
        ("tool", "$ redis-cli info stats | grep -E 'evicted_keys|keyspace_hits|keyspace_misses'\n"
                 "evicted_keys:1841132\nkeyspace_hits:41200318\nkeyspace_misses:9184402\n"
                 "$ redis-cli config get maxmemory-policy\nmaxmemory-policy\nallkeys-lru"),
        ("assistant", "The lane cache and the session store share one Redis instance with allkeys-lru, so sessions "
                      "were evicted first and every request re-authenticated. Moved sessions to their own instance "
                      "with volatile-lru and a lower maxmemory."),
        ("tool", pytest_log(50, seed=11)),
     ])],
    [],
    [D("soft", "unrelated_work", "x1", "deploys are slow", BASE + 63 * DAY, [
        ("user", "Deploys take nine minutes now. They took three in January."),
        ("tool", ci_log(["checkout", "unit tests", "build wheel", "push image", "migrate", "rollout blue",
                         "smoke check", "rollout green"], seed=3)),
        ("assistant", "Most of it is the migration step waiting on the pooler. Parallelised the index builds and "
                      "brought it back to four minutes."),
        ("tool", ci_log(["checkout", "unit tests", "build wheel", "push image", "migrate", "rollout blue",
                         "smoke check", "rollout green"], seed=4)),
    ], "Unrelated performance work"),
     D("hard", "tool_log_noise", "x2", "disk usage on the archive host", BASE + 66 * DAY, [
        ("user", "The archive host is at 91% disk. Do we have room until the next quarter?"),
        ("assistant", "Growth is 40 GB a month, so about four months of headroom. The simplest answer is a bigger "
                      "volume next quarter; nobody has proposed changing how the files are kept."),
        ("tool", "$ df -h /archive\nFilesystem      Size  Used Avail Use% Mounted on\n/dev/nvme2n1     4.0T  3.6T  380G  91% /archive\n"
                 "$ du -sh /archive/*/ | sort -h | tail -n 6\n48G  /archive/2024-09/\n51G  /archive/2024-10/\n"
                 "55G  /archive/2024-11/\n61G  /archive/2024-12/\n67G  /archive/2025-01/\n73G  /archive/2025-02/"),
    ], "Mentions the archive and storage growth, so it looks related to a retention question, but nobody "
       "evaluated cold storage or any retention change")],
    "There is nothing to return: no session evaluated cold storage or changed retention. The disk-usage session "
    "is the only one that touches the archive, and it only reports growth.",
    "The query is a genuine unknown for this tenant. The hard distractor shares 'archive' and storage vocabulary "
    "so that keyword matching returns it, which would tempt an agent into treating a capacity report as a decision.",
    "no_verifiable_evidence",
    "Hand-written for V2 as a true negative: the topic was never discussed, and the nearest-looking session "
    "stops at a capacity observation.",
    no_answer_type="none",
    misleading_evidence=[{"session_id": "x2", "message_indexes": [0, 1],
                          "why": "Talks about the archive host filling up; an agent could mistake the growth estimate "
                                 "for a retention decision, but no evaluation of cold storage happened"}],
)

REPO_TASKS = [a1, a2, a3, a4, a5]

if __name__ == "__main__":
    write_repo(REPO, REPO_TASKS)
