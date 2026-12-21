"""Repo E — granary-feature-pipeline (en): 机器学习特征的批处理流水线。5 个任务:
complementary_multi_evidence / three_session_conclusion / sibling_bugs_same_repo / fix_buried_in_tool_output /
cross_language_query(英文历史, 中文查询)。对话人工撰写; 测试日志由 common.pytest_log 生成。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DAY, D, G, S, T, pytest_log, write_repo  # noqa: E402

REPO = {
    "repo_id": "granary-feature-pipeline",
    "language": "en",
    "domain": "Batch feature computation for a recommendation model: reads warehouse tables, writes parquet features",
    "stack": ["Python 3.11", "Airflow", "PySpark", "Parquet on S3", "PostgreSQL"],
    "layout": {
        "jobs/backfill.py": "historical feature backfill",
        "jobs/daily.py": "daily incremental feature job",
        "io/snapshot.py": "snapshot id resolution for warehouse tables",
        "io/manifest.py": "run manifest written next to the outputs",
        "checks/preflight.py": "checks that run before a job reads anything",
        "transforms/window.py": "time window aggregations",
        "publish/sink.py": "publishes feature tables for the model",
        "notify/pager.py": "alert routing for pipeline failures",
    },
    "conventions": "DAGs live in dags/ and are deployed with the repository. Every job writes a run manifest. "
                   "Changes to io/ or checks/ need a backfill dry run in the sandbox account. The team writes "
                   "short decision records in the pull request description and discusses incidents in chat.",
}

# ------------------------------------------------------------------ E1 complementary_multi_evidence
e1 = T(
    "backfill-snapshot-three-parts", "cross_session_experience",
    "Why did the daily feature backfill read the wrong events snapshot, and what guard stops it from happening again?",
    [S("h1", "what the backfill actually read", BASE + 5 * DAY, [
        ("user", "The backfill numbers do not match a rerun from yesterday. Same code, same config."),
        ("assistant", "Root cause: the job resolves the latest partition at start time instead of pinning a snapshot "
                      "id, so it read the wrong state of a moving events table. Late-arriving rows landed while it was "
                      "running and some tasks saw them, others did not.", "E1"),
        ("user", "So the output is a blend of two states of the table."),
        ("assistant", "Exactly. Nothing else in the job is non-deterministic."),
        ("tool", pytest_log(22, seed=21, rootdir="/home/ci/granary")),
    ]),
     S("h2", "the fix", BASE + 6 * DAY, [
        ("user", "How do we stop a job from reading a moving table?"),
        ("assistant", "Fix: the daily feature backfill now writes the snapshot id into the run manifest before the "
                      "first task starts, and every task reads from that id instead of asking for the latest "
                      "partition.", "E2"),
        ("tool", pytest_log(25, seed=22, rootdir="/home/ci/granary")),
    ]),
     S("h3", "the guard", BASE + 7 * DAY, [
        ("user", "If someone adds a task that ignores the manifest, do we notice?"),
        ("assistant", "Yes. Guard: a pre-flight check in checks/preflight.py stops the run when a task's resolved "
                      "snapshot id differs from the one recorded in the manifest, so nothing gets published and the "
                      "same mistake is blocked from happening again.", "E3"),
        ("tool", pytest_log(60, seed=23, rootdir="/home/ci/granary")),
     ])],
    [G("E1", ["resolves the latest partition at start time instead of pinning a snapshot id",
              "read the wrong state of a moving events table"],
       "Why it read the wrong data; it does not say how it was fixed"),
     G("E2", ["writes the snapshot id into the run manifest", "every task reads from that id"],
       "The fix; it does not explain the original cause or the guard"),
     G("E3", ["a pre-flight check in checks/preflight.py stops the run", "the same mistake is blocked from happening again"],
       "The guard that prevents a repeat; it does not restate the cause or the fix")],
    [D("soft", "unrelated_work", "x1", "pager routing", BASE + 10 * DAY, [
        ("user", "Pipeline pages wake up the wrong on-call person."),
        ("assistant", "notify/pager.py now routes by DAG tag instead of by severity alone."),
        ("tool", pytest_log(9, seed=24, rootdir="/home/ci/granary")),
    ], "Unrelated alert-routing change in the same repository, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "window aggregation off by one", BASE + 13 * DAY, [
        ("user", "The seven-day window feature is one day short. Is the backfill reading the wrong snapshot again?"),
        ("assistant", "No. transforms/window.py builds the window with an exclusive upper bound, so the last day "
                      "is dropped. It is a boundary bug, not a snapshot problem."),
        ("tool", pytest_log(11, seed=25, rootdir="/home/ci/granary")),
    ], "Mentions the backfill and a wrong number, which sounds like the snapshot issue, but it is a window boundary bug")],
    "All three parts: the cause (latest partition resolved at start time), the fix (snapshot id pinned in the run "
    "manifest), and the guard (pre-flight check that stops a mismatched run). Each lives in a different session.",
    "Each of the three messages covers only about forty percent of the query and none of them restates the "
    "others. Returning any one of them leaves the question two thirds unanswered.",
    "complementary_multi_evidence",
    "Hand-written for V2, modelled on an incident discussed in three separate conversations where the cause, the "
    "fix and the preventive check were each written once and nowhere else.",
)

# ------------------------------------------------------------------ E2 three_session_conclusion
e2 = T(
    "partition-naming-rule", "feature_impl",
    "What is the rule for naming output partitions now that the date suffix is gone? Why was it dropped, and was "
    "every downstream reader updated?",
    [S("h1", "the naming decision", BASE + 18 * DAY, [
        ("user", "Output partitions are named like features_2025_01_14. Can we drop the date?"),
        ("assistant", "Decision: partitions are named by feature set and snapshot id only, for example "
                      "features_clicks@snap_01J8K2; the date is kept as a column inside the parquet files, not in the "
                      "name.", "E1"),
        ("tool", pytest_log(14, seed=26, rootdir="/home/ci/granary")),
    ]),
     S("h2", "why the date was dropped", BASE + 19 * DAY, [
        ("user", "Why drop the date from the partition name? It was convenient."),
        ("assistant", "The date in the name made two runs for the same day indistinguishable, so a late rerun "
                      "overwrote a good output and nobody could tell which one the model had trained on. Naming by "
                      "snapshot id makes every output immutable and traceable to the input.", "E2"),
        ("tool", pytest_log(10, seed=27, rootdir="/home/ci/granary")),
    ]),
     S("h3", "downstream readers", BASE + 20 * DAY, [
        ("user", "Did every downstream reader move to the new names?"),
        ("assistant", "Yes: the training loader, the monitoring job and the notebook templates were updated; the "
                      "feature registry maps a date to the snapshot id for anyone who still asks by date. A dry run "
                      "of the training loader against the new names completed without changes to model metrics.", "E3"),
        ("tool", pytest_log(48, seed=28, rootdir="/home/ci/granary")),
     ])],
    [G("E1", ["named by feature set and snapshot id only", "the date is kept as a column inside the parquet files"],
       "The rule, in the first session"),
     G("E2", ["two runs for the same day indistinguishable", "Naming by snapshot id makes every output immutable"],
       "The reason, in the second session"),
     G("E3", ["the training loader, the monitoring job and the notebook templates were updated",
              "the feature registry maps a date to the snapshot id"], "The downstream status, in the third session")],
    [D("soft", "unrelated_work", "x1", "sandbox account quota", BASE + 23 * DAY, [
        ("user", "The sandbox account runs out of S3 space every Friday."),
        ("assistant", "Added a lifecycle rule that deletes sandbox outputs older than "
                      "seven days."),
        ("tool", pytest_log(6, seed=29, rootdir="/home/ci/granary")),
    ], "Unrelated housekeeping in the same repository, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "date column format", BASE + 26 * DAY, [
        ("user", "The date column inside the parquet files is a string in some outputs. Is that the naming change?"),
        ("assistant", "No, that is a serializer setting: some jobs wrote the date as text. publish/sink.py now "
                      "casts it to a date type. The partition naming rule is unaffected."),
        ("tool", pytest_log(8, seed=30, rootdir="/home/ci/granary")),
    ], "Also about the date after the naming change, but a type problem in the files rather than the naming rule")],
    "The rule (name by feature set and snapshot id, date kept as a column), the reason (two runs for one day were "
    "indistinguishable), and the downstream status (loader, monitoring, notebooks updated; registry maps dates), "
    "each from its own session.",
    "The question has three parts and the history has three sessions recorded on consecutive days; no session "
    "contains more than one part.",
    "three_session_conclusion",
    "Hand-written for V2, modelled on a design change discussed, justified and rolled out in three conversations.",
)

# ------------------------------------------------------------------ E3 sibling_bugs_same_repo
e3 = T(
    "late-rows-duplicate-features", "unit_test_regression",
    "After the scheduler upgrade the daily job produces duplicate feature rows for late events. What was the "
    "actual cause?",
    [S("h1", "duplicate rows after the scheduler upgrade", BASE + 33 * DAY, [
        ("user", "After the scheduler upgrade the daily job produces duplicate feature rows for late events. "
                 "What is the actual cause? The model team noticed the same user twice."),
        ("tool", "$ pyspark --inspect jobs/daily.py | grep -n 'repartition\\|write'\n118:  df = df.repartition(200, 'user_id')\n"
                 "141:  df.write.mode('append').parquet(out_path)"),
        ("assistant", "Cause: with the new scheduler the job is retried on the same output path after a task "
                      "failure, and jobs/daily.py writes with append mode, so the retried tasks wrote their "
                      "partitions a second time next to the ones from the first attempt.", "E1"),
        ("assistant", "Fix: write each run to a run-scoped path and publish it with an atomic rename in "
                      "publish/sink.py, so a retry never appends to a finished output.", "E2"),
        ("tool", pytest_log(52, seed=31, rootdir="/home/ci/granary")),
        ("assistant", "Confirmed on three reruns: zero duplicate user ids, and the row count matches the source "
                      "events for each day.", "E3"),
    ])],
    [G("E1", ["the job is retried on the same output path after a task failure", "jobs/daily.py writes with append mode"],
       "The cause: retries plus append mode"),
     G("E2", ["write each run to a run-scoped path", "publish it with an atomic rename"], "The fix: isolate each attempt and publish atomically"),
     G("E3", ["zero duplicate user ids"], "The confirmation")],
    [D("soft", "unrelated_work", "x1", "notebook template header", BASE + 36 * DAY, [
        ("user", "The notebook templates have an outdated header."),
        ("assistant", "Updated the header text in the three templates."),
        ("tool", pytest_log(4, seed=32, rootdir="/home/ci/granary")),
    ], "Unrelated documentation change, included as background history"),
     D("hard", "similar_symptom_other_root_cause", "x2", "late events counted twice in a window", BASE + 39 * DAY, [
        ("user", "After the scheduler upgrade late events seem to be counted twice in the daily window. Same "
                 "cause as the duplicate rows?"),
        ("assistant", "No. That is the window logic: transforms/window.py closes the window at midnight but reads "
                      "events up to the job start, so events between midnight and start fall into two windows. "
                      "The scheduler upgrade only made the job start later."),
        ("tool", pytest_log(9, seed=33, rootdir="/home/ci/granary")),
    ], "Also about duplicate counts for late events after the upgrade, but a window boundary cause in a different module"),
     D("hard", "same_subsystem_other_problem", "x3", "rerun produces different feature values", BASE + 42 * DAY, [
        ("user", "A rerun of the daily job gives different feature values than the first run. Is it the scheduler upgrade?"),
        ("assistant", "Not a scheduler effect. The job read the latest partition both times instead of a pinned "
                      "snapshot, so late events changed between runs. Values differ, but nothing is duplicated."),
        ("tool", pytest_log(7, seed=34, rootdir="/home/ci/granary")),
    ], "Also a post-upgrade difference in the daily job involving late events, but it is the unpinned snapshot "
       "problem rather than duplicated writes")],
    "The cause (retries on the same output path combined with append mode), the fix (run-scoped path plus atomic "
    "rename), and the confirmation of zero duplicate user ids.",
    "Three conversations in this repository start the same way — something changed after the scheduler upgrade "
    "and late events look wrong. Two of them are different defects with the same opening.",
    "sibling_bugs_same_repo",
    "Hand-written for V2, modelled on an infrastructure change that gets blamed for several unrelated symptoms.",
)

# ------------------------------------------------------------------ E4 fix_buried_in_tool_output
e4_tool = (
    "$ airflow dags show-logs feature_daily --run 2025-01-20T02:00:00 --task publish\n" + pytest_log(95, seed=35, rootdir="/home/ci/granary") + "\n"
    "$ cat /opt/airflow/manifests/feature_daily/2025-01-20T02:00:00.json\n"
    "{\n"
    ' "dag": "feature_daily",\n'
    ' "run_id": "2025-01-20T02:00:00",\n'
    ' "output": "s3://granary-features/clicks/snap_01J8QV4Z/run=2025-01-20T02-00-00/",\n'
    ' "published": true,\n'
    ' "snapshot_id": "snap_01J8QV4Z",\n'
    ' "events_snapshot": "snap_01J8QV4Z",\n'
    ' "writer": "publish/sink.py@9c1d20e",\n'
    ' "write_mode": "run_scoped_then_rename",\n'
    ' "append_enabled": false\n'
    "}\n"
    "$ grep -n 'write_mode\\|rename' publish/sink.py\n"
    "73:    staging = f\"{out_path}/run={run_id}/\"     # every attempt writes to its own run-scoped path\n"
    "74:     df.write.mode('overwrite').parquet(staging)\n"
    "91:     fs.rename(staging, final)                  # publish is an atomic rename, never an append\n"
    "$ airflow dags show-logs feature_daily --run 2025-01-20T02:00:00 --task publish | tail -n 2\n"
    "[2025-01-20 02:41:19] Marked task as SUCCESS  attempts=2  (first attempt wrote only the run-scoped staging path)\n"
)
e4 = T(
    "how-duplicates-were-removed", "bug_fix",
    "The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen?",
    [S("h1", "publish task log after the fix", BASE + 46 * DAY, [
        ("user", "The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen? "
                 "I only have the publish task log."),
        ("tool", e4_tool, "E1"),
        ("user", "Ok, that answers it."),
    ])],
    [G("E1", ["run_scoped_then_rename", "\"append_enabled\": false", "every attempt writes to its own run-scoped path",
              "publish is an atomic rename, never an append"], "The change is recorded only in the manifest and source lines at the end of a long log")],
    [D("soft", "unrelated_work", "x1", "pager routing", BASE + 49 * DAY, [
        ("user", "Pipeline pages wake up the wrong on-call person."),
        ("assistant", "notify/pager.py now routes by DAG tag instead of by severity alone."),
        ("tool", pytest_log(30, seed=36, rootdir="/home/ci/granary")),
    ], "Unrelated alert-routing change in the same repository, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "window boundary", BASE + 52 * DAY, [
        ("user", "Late events are still counted twice in the daily window even after the 20th."),
        ("assistant", "That is a different problem in transforms/window.py: the window closes at midnight but reads "
                      "up to job start. The duplicate rows fix did not touch windows."),
        ("tool", pytest_log(8, seed=37, rootdir="/home/ci/granary")),
    ], "Also mentions duplicates that survived the change, but it is a window boundary problem, not the write path")],
    "The tail of the publish task log: the manifest's write_mode run_scoped_then_rename with append disabled, and "
    "the sink lines showing every attempt writes to its own run-scoped path and publish is an atomic rename.",
    "The only record of the change is at the end of a very long task log, more than a thousand lines of test "
    "output later. Nothing in the conversation summarizes it.",
    "fix_buried_in_tool_output",
    "Hand-written for V2, modelled on a fix that is documented only by a log and a manifest at the end of a long output.",
)

# ------------------------------------------------------------------ E5 cross_language_query (en history, zh query)
e5 = T(
    "late-arrival-grace-in-chinese", "dependency_upgrade",
    "升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？",
    [S("h1", "missed last hour after the scheduler upgrade", BASE + 56 * DAY, [
        ("user", "Since the scheduler upgrade the backfill drops the last hour of events every day. It looks like "
                 "the job starts before the warehouse finishes writing that hour."),
        ("tool", "$ airflow dags show-runs feature_backfill --limit 5\nrun 2025-02-25T01:00:00  start 01:00:04  events_to 00:00:00  missing_hours 1\n"
                 "run 2025-02-26T01:00:00  start 01:00:03  events_to 00:00:00  missing_hours 1\n"
                 "run 2025-02-27T01:00:00  start 01:00:11  events_to 00:00:00  missing_hours 1"),
        ("assistant", "The new scheduler fires on the hour sharp, while the old one started with a random delay of up "
                      "to twenty minutes. The warehouse table for the last hour is not complete at 01:00:00, so "
                      "the job reads a partition that is still being written.", "E1"),
        ("assistant", "Fix: the backfill now waits until io/snapshot.py reports a committed snapshot for the "
                      "previous full hour, with a grace period of up to ninety minutes; if no snapshot appears it "
                      "fails loudly instead of writing a partial output.", "E2"),
        ("tool", pytest_log(58, seed=38, rootdir="/home/ci/granary")),
        ("assistant", "Five days of runs since the change: no missing hours, and the job still finishes before "
                      "the model training window opens.", "E3"),
    ])],
    [G("E1", ["the warehouse table for the last hour is not complete at 01:00:00", "still being written"],
       "Why events were missed"),
     G("E2", ["waits until io/snapshot.py reports a committed snapshot", "grace period of up to ninety minutes",
              "fails loudly instead of writing a partial output"], "What was done about it"),
     G("E3", ["Five days of runs since the change: no missing hours"], "Confirmation")],
    [D("soft", "unrelated_work", "x1", "notebook template header", BASE + 59 * DAY, [
        ("user", "The notebook templates have an outdated header."),
        ("assistant", "Updated the header text in the three templates."),
        ("tool", pytest_log(5, seed=39, rootdir="/home/ci/granary")),
    ], "Unrelated documentation change, included as background history"),
     D("hard", "similar_symptom_other_root_cause", "x2", "events missed by a filter", BASE + 62 * DAY, [
        ("user", "The backfill misses events every day. Is that the start-time problem again?"),
        ("assistant", "No. A filter in transforms/window.py drops events with an empty device id, and since the "
                      "SDK change that is about four percent of them. Nothing to do with the schedule."),
        ("tool", pytest_log(9, seed=40, rootdir="/home/ci/granary")),
    ], "Also about the backfill missing events every day, but caused by a filter rather than the start time")],
    "The cause (the job starts at 01:00 sharp and reads a partition still being written) and the fix (wait for the "
    "committed snapshot of the previous hour with a ninety minute grace period, otherwise fail loudly).",
    "The query is in Chinese and the whole history is in English. There is no shared vocabulary at all apart from "
    "whatever identifiers the query happens to contain; here it contains none.",
    "cross_language_query",
    "Hand-written for V2: the mirror case of a Chinese team member asking about an English-only history.",
)

REPO_TASKS = [e1, e2, e3, e4, e5]

if __name__ == "__main__":
    write_repo(REPO, REPO_TASKS)
