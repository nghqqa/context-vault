"""Repo C — larkfield-notes-sync (en): 跨端笔记应用及其同步引擎。5 个任务:
api_behavior_flip / upgrade_breaks_old_fix / rename_refactor_move / three_session_conclusion /
no_verifiable_evidence(only_stale_or_failed)。对话人工撰写; 测试日志由 common.pytest_log 生成。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DAY, D, G, S, T, pytest_log, write_repo  # noqa: E402

REPO = {
    "repo_id": "larkfield-notes-sync",
    "language": "en",
    "domain": "Cross-platform notes app (iOS, Android, desktop) with an offline-first sync engine",
    "stack": ["TypeScript 5", "React Native", "SQLite (better-sqlite3)", "CRDT merge", "Fastify"],
    "layout": {
        "sync/engine.ts": "sync loop: pull, merge, push",
        "sync/merges/note.ts": "merge rules for note bodies",
        "sync/merges/attachment.ts": "attachment diffing and upload queue",
        "storage/db.ts": "local SQLite schema and connection pool",
        "crypto/vault.ts": "encrypted notebooks",
        "api/client.ts": "typed client for the sync server",
        "push/notifier.ts": "push notification registration and routing",
        "platform/android.ts": "Android-specific bridge code",
    },
    "conventions": "Changes land through pull requests reviewed by someone from another platform. "
                   "Sync behaviour changes need a simulation run in tools/sim and a note in the PR body. "
                   "Tests are colocated as *.test.ts files next to the module. Release branches are named "
                   "release/x.y; the team records decisions in the chat channel #sync.",
}

# ------------------------------------------------------------------ C1 api_behavior_flip
c1 = T(
    "retry-delay-units", "api_compat_change",
    "SyncEngine.retryDelay — is that in seconds or milliseconds? I'm seeing backoff that looks way too long "
    "after the library update.",
    [S("h1", "retryDelay semantics after the 3.4 release", BASE + 4 * DAY, [
        ("user", "SyncEngine.retryDelay — is that in seconds or milliseconds? I'm seeing backoff that looks way too "
                 "long after the library update."),
        ("tool", "$ grep -rn 'retryDelay' sync/engine.ts api/client.ts\nsync/engine.ts:41:   retryDelay: options.retryDelay ?? 2\n"
                 "sync/engine.ts:97:   await sleep(this.retryDelay * 1000)\napi/client.ts:210:   retryDelay: 2,"),
        ("assistant", "As of 3.4.0, retryDelay is a number of milliseconds and the engine sleeps exactly that long. "
                      "In 3.2.x and earlier it was seconds and the engine multiplied by 1000; 3.4.0 removed the "
                      "multiplication so that fractional delays work. Passing 2 now means 2 ms, passing 2000 means 2 s.", "E1"),
        ("user", "That explains the flood of retries. Was there a migration note?"),
        ("assistant", "Yes: the 3.4.0 migration note says to multiply every retryDelay literal by 1000 at the call "
                      "sites. We did that in api/client.ts (it now passes 2000) and the backoff on the desktop build "
                      "went back to two seconds between attempts.", "E2"),
        ("tool", pytest_log(30, seed=2, rootdir="/home/ci/larkfield")),
    ])],
    [G("E1", ["As of 3.4.0, retryDelay is a number of milliseconds", "In 3.2.x and earlier it was seconds",
              "removed the multiplication"], "Current semantics and the explicit contrast with the previous version"),
     G("E2", ["multiply every retryDelay literal by 1000", "it now passes 2000"], "What callers have to change")],
    [D("stale", "superseded_solution", "x1", "retryDelay tuning on 3.2.1", BASE + 1 * DAY, [
        ("user", "Retries hammer the server when the train goes through a tunnel. Can we slow SyncEngine.retryDelay down?"),
        ("assistant", "SyncEngine.retryDelay is in seconds on 3.2.1. The engine sleeps retryDelay times 1000 ms. "
                      "Set it to 5 in api/client.ts and the client waits five seconds between attempts."),
        ("tool", pytest_log(12, seed=3, rootdir="/home/ci/larkfield")),
        ("assistant", "Shipped in 3.2.1. Later releases changed what the number means, so check the version before "
                      "copying this."),
    ], "Correct for 3.2.1 and about exactly the same option, but the unit was reversed in 3.4.0; this note is "
       "the old behaviour and is earlier than the current session"),
     D("soft", "unrelated_work", "x2", "dark theme for encrypted notebooks", BASE + 7 * DAY, [
        ("user", "Encrypted notebook covers look wrong in dark theme."),
        ("assistant", "Adjusted the cover colours in crypto/vault.ts for the dark palette; the lock icon is now "
                      "lighter than the cover."),
        ("tool", pytest_log(6, seed=4, rootdir="/home/ci/larkfield")),
    ], "Unrelated UI work in the same repository, included as background history")],
    "The 3.4.0 explanation: retryDelay is milliseconds, it used to be seconds in 3.2.x, and the multiplication "
    "by 1000 was removed, plus the migration note to multiply call-site literals.",
    "The same API has opposite meanings in two versions. The stale note even uses the same property name and "
    "sounds authoritative, so a name match cannot separate them; only the version and the change description can.",
    "api_behavior_flip",
    "Hand-written for V2 from the common case of a configuration number changing unit between releases, "
    "where the old documentation is easier to find than the migration note.",
)

# ------------------------------------------------------------------ C2 upgrade_breaks_old_fix
c2 = T(
    "wal-pragma-after-driver-upgrade", "dependency_upgrade",
    "After the database driver upgrade the app stalls on long writes again, the same stall we fixed in January. "
    "What replaced the old workaround?",
    [S("h1", "writes stall again after better-sqlite3 11", BASE + 34 * DAY, [
        ("user", "After upgrading better-sqlite3 to 11.2.0 the app stalls on long writes again, the same stall we "
                 "fixed back in January. Is the old fix still in place?"),
        ("tool", "$ grep -n 'journal_mode' storage/db.ts\n88:   db.pragma('journal_mode = WAL')\n"
                 "$ node -e \"const db=require('better-sqlite3')(':memory:'); console.log(db.pragma('journal_mode', {simple:true}))\"\ndelete"),
        ("assistant", "The old workaround no longer holds. Since the upgrade to 11.2.0 the pool reuses connections and "
                      "the per-statement PRAGMA we ran in January is not applied to reused ones, so writes fall back to "
                      "the rollback journal. The replacement is to set the pragmas once when the pool opens a connection "
                      "in storage/db.ts, and to assert journal_mode = wal in a test so a silent fallback fails the build.", "E1"),
        ("user", "So the January change is dead?"),
        ("assistant", "Right, the upgrade invalidated it. We removed the per-statement call after upgrading and kept a "
                      "single place that configures a connection.", "E2"),
        ("tool", pytest_log(26, seed=5, rootdir="/home/ci/larkfield")),
    ])],
    [G("E1", ["upgrade to 11.2.0", "set the pragmas once when the pool opens a connection",
              "assert journal_mode = wal in a test"], "Why the old workaround stopped working and what replaced it"),
     G("E2", ["upgrade invalidated it", "removed the per-statement call"], "The fate of the old fix")],
    [D("stale", "superseded_solution", "x1", "January write stall workaround", BASE + 12 * DAY, [
        ("user", "Long writes make the app freeze for seconds. prof says it is all in fsync."),
        ("assistant", "The database runs in rollback-journal mode. Workaround: run PRAGMA journal_mode = WAL and "
                      "PRAGMA synchronous = NORMAL before every write batch in storage/db.ts. That made a 4 MB import "
                      "drop from 9 s to 1.2 s on the desktop build."),
        ("tool", pytest_log(14, seed=6, rootdir="/home/ci/larkfield")),
        ("user", "Good enough for January. Ship it."),
    ], "The old workaround: it is exactly what the query describes (the fix from January) and it worked until the "
       "driver upgrade; it is earlier in time than the current session"),
     D("soft", "unrelated_work", "x2", "attachment thumbnails", BASE + 40 * DAY, [
        ("user", "Attachment thumbnails are blurry on high-density screens."),
        ("assistant", "Bumped the thumbnail size in sync/merges/attachment.ts and cache them under a new key so the "
                      "old ones are not reused."),
        ("tool", pytest_log(8, seed=7, rootdir="/home/ci/larkfield")),
    ], "Unrelated change in another module, included as background history")],
    "The explanation that the upgrade to 11.2.0 broke the per-statement PRAGMA and the replacement: set the "
    "pragmas when the pool opens a connection and assert journal_mode in a test.",
    "The January workaround matches the query best in keywords, and it really was the fix — until a dependency "
    "upgrade silently disabled it. A system that ranks by keyword overlap returns the obsolete fix first.",
    "upgrade_breaks_old_fix",
    "Hand-written for V2, modelled on regressions introduced by a dependency bump that invalidates a workaround "
    "nobody remembered was a workaround.",
)

# ------------------------------------------------------------------ C3 rename_refactor_move
c3 = T(
    "attach-delta-new-home", "feature_impl",
    "Where does attachDelta live these days? It used to be in sync/merges/note.ts but I can't find it anywhere.",
    [S("h1", "attachment merge split out", BASE + 50 * DAY, [
        ("user", "Where does attachDelta live these days? It used to be in sync/merges/note.ts but I can't find it "
                 "anywhere."),
        ("assistant", "attachDelta was renamed to computeAttachmentDelta and moved to sync/merges/attachment.ts when "
                      "the attachment merge was split out of the note merge. It takes a list of attachment records "
                      "now instead of a single note, and the old export in sync/merges/note.ts was deleted rather "
                      "than kept as an alias.", "E1"),
        ("user", "Any callers I should look at as an example?"),
        ("assistant", "The upload queue in sync/merges/attachment.ts calls it with the records from both sides; that "
                      "is the reference usage.", "E2"),
        ("tool", pytest_log(40, seed=8, rootdir="/home/ci/larkfield")),
    ])],
    [G("E1", ["attachDelta was renamed to computeAttachmentDelta", "moved to sync/merges/attachment.ts",
              "takes a list of attachment records"], "The rename and move, with the signature change"),
     G("E2", ["The upload queue in sync/merges/attachment.ts calls it"], "Where to see the new usage")],
    [D("soft", "unrelated_work", "x1", "push routing by notebook", BASE + 53 * DAY, [
        ("user", "Push notifications wake up the wrong notebook."),
        ("assistant", "push/notifier.ts now routes by notebook id carried in the payload and falls back to the last "
                      "open notebook when it is missing."),
        ("tool", pytest_log(7, seed=9, rootdir="/home/ci/larkfield")),
    ], "Unrelated work in another module, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "note merge losing list indentation", BASE + 56 * DAY, [
        ("user", "sync/merges/note.ts loses list indentation when two devices edit the same list. Is that attachDelta?"),
        ("assistant", "No, that is the note body merge: it compares list items without their indentation level. "
                      "Attachment diffing is not involved at all."),
        ("tool", pytest_log(10, seed=10, rootdir="/home/ci/larkfield")),
    ], "Mentions the same file the query names and the same area (merges), but it is a different function and problem")],
    "The message saying attachDelta was renamed to computeAttachmentDelta and moved to sync/merges/attachment.ts, "
    "plus the reference usage in the upload queue.",
    "The query only knows the old name and the old file; both no longer exist in the code. The answer is the "
    "rename/move record, which contains neither the old location nor the new name in the query.",
    "rename_refactor_move",
    "Hand-written for V2, modelled on asking about a function by the name an older document or colleague used.",
)

# ------------------------------------------------------------------ C4 three_session_conclusion
c4 = T(
    "offline-conflict-resolution-rule", "cross_session_experience",
    "When the same note is edited offline on two devices, how do we decide which edit wins? I want the rule, why "
    "it was chosen and whether it was ever checked under load.",
    [S("h1", "first design and its problem", BASE + 60 * DAY, [
        ("user", "Two devices edit the same note offline. When both come back online, which edit wins?"),
        ("assistant", "Today it is last writer wins by server time: the newer server timestamp overwrites the older "
                      "note entirely. That loses the other device's edits without warning."),
        ("user", "Can we at least keep both versions?"),
        ("assistant", "We could, but a whole-note copy is clumsy: people edit different paragraphs. I would look at "
                      "merging per field instead and come back with a proposal.", "E1"),
        ("tool", pytest_log(9, seed=11, rootdir="/home/ci/larkfield")),
    ]),
     S("h2", "the rule we settled on", BASE + 63 * DAY, [
        ("user", "You wanted to propose something for the offline conflict case."),
        ("assistant", "Decision: text is merged per block with a vector clock per block, so independent edits to "
                      "different paragraphs are both kept; two edits to the same block are resolved by comparing the "
                      "device id as a deterministic tie-break, and the losing version is preserved as a restored "
                      "draft instead of being dropped. Attachments are merged separately.", "E2"),
        ("user", "Why not last writer wins with a prompt?"),
        ("assistant", "The prompt version needs connectivity to show both versions, which offline edits by "
                      "definition do not have. The deterministic rule lets the merge finish locally.", "E2"),
        ("tool", pytest_log(12, seed=12, rootdir="/home/ci/larkfield")),
    ]),
     S("h3", "simulation under load", BASE + 66 * DAY, [
        ("user", "Did the per-block rule ever get exercised with many devices at once?"),
        ("assistant", "Yes: tools/sim ran 10,000 edits from 60 devices with random partitions. Every run converged to "
                      "the same document regardless of delivery order, and no edit was lost; the only cost was 3% more "
                      "storage for the vector clocks.", "E3"),
        ("tool", pytest_log(40, seed=13, rootdir="/home/ci/larkfield")),
     ])],
    [G("E1", ["merging per field instead"], "The problem with the old rule and the direction chosen, in the first session"),
     G("E2", ["merged per block with a vector clock per block", "comparing the device id as a deterministic tie-break",
              "preserved as a restored draft"], "The rule itself and its justification, in the second session"),
     G("E3", ["10,000 edits from 60 devices", "converged to the same document regardless of delivery order"],
       "The load check, in a third session")],
    [D("soft", "unrelated_work", "x1", "desktop menu bar spacing", BASE + 69 * DAY, [
        ("user", "The desktop menu bar items are too close together on small windows."),
        ("assistant", "Increased the spacing and made the bar collapse into an overflow menu under 720 px."),
        ("tool", pytest_log(5, seed=14, rootdir="/home/ci/larkfield")),
    ], "Unrelated desktop UI work, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "attachments uploaded twice", BASE + 72 * DAY, [
        ("user", "The same attachment is uploaded twice when two devices add it. Is that the conflict rule misfiring?"),
        ("assistant", "No. Attachment identity is a content hash, and two different encoders produced different bytes "
                      "for the same image, so the hashes differed. The conflict rule for note text is not involved."),
        ("tool", pytest_log(8, seed=15, rootdir="/home/ci/larkfield")),
    ], "Also about two devices and the same data ending up duplicated, which sounds like conflict resolution, but "
       "it is a hashing problem in attachment encoding")],
    "Three pieces from three separate sessions: the per-field direction from the first discussion, the per-block "
    "vector clock rule with the device-id tie-break and restored drafts, and the 60-device simulation result.",
    "No single session answers the question. The rule, the reason it was chosen over alternatives, and the load "
    "check were recorded three days apart in three conversations; each one alone is incomplete.",
    "three_session_conclusion",
    "Hand-written for V2, modelled on design discussions that stretch over several conversations across days.",
)

# ------------------------------------------------------------------ C5 no_verifiable_evidence (only_stale_or_failed)
c5 = T(
    "realtime-presence-question", "no_relevant_history",
    "Did shared-note real-time presence (who is viewing the same note right now) ever ship? If it was tried and "
    "given up on, what stopped it?",
    [S("h1", "search indexing on desktop", BASE + 75 * DAY, [
        ("user", "Desktop search takes eight seconds on a 20,000-note notebook. That is slow enough that people "
                 "think the app has hung and force quit it. Can we make it usable?"),
        ("assistant", "The search ran a LIKE query over the full text of every note on every keystroke. I replaced it "
                      "with an FTS5 table in storage/db.ts that a trigger keeps in sync with the note bodies, so the "
                      "index is maintained on write instead of being rebuilt on every search."),
        ("user", "What about attachments and encrypted notebooks?"),
        ("assistant", "Attachment names are indexed too. Encrypted notebooks are not, because the text is not "
                      "available to the database in plaintext; searching inside them would need a different design "
                      "and I did not touch that. The query now uses the index and drops to about 60 ms on the same "
                      "20,000-note notebook."),
        ("tool", "$ node tools/bench/search.js --notes 20000 --query 'quarterly plan'\nLIKE      8123 ms  20000 rows scanned\n"
                 "FTS5 match 58 ms  142 rows\nFTS5 prefix 71 ms  830 rows\nindex size 41 MB  build time 6.2 s\n"
                 "rebuild on open: disabled   incremental via trigger: enabled"),
    ]),
     S("h2", "desktop menu bar spacing", BASE + 78 * DAY, [
        ("user", "The desktop menu bar items are too close together on small windows."),
        ("assistant", "Increased the spacing and made the bar collapse into an overflow menu under 720 px."),
        ("tool", "$ measure menubar --widths 640,700,720,760,1024\n640   collapsed   4 items in overflow\n700   collapsed   2 items in overflow\n"
                 "720   full        0 overflow\n760   full        0 overflow\n1024  full        0 overflow"),
     ])],
    [],
    [D("stale", "failed_solution", "x1", "presence over WebSockets, abandoned", BASE + 30 * DAY, [
        ("user", "Can we show who is viewing a shared note right now, like the green dots in editors?"),
        ("assistant", "Presence over a WebSocket per viewer looks doable: the server keeps a room per note id and "
                      "broadcasts joins and leaves. I wired a prototype in push/notifier.ts on a branch."),
        ("tool", "$ node tools/sim/presence.js --viewers 400 --minutes 5\nreconnects: 6211  stale viewers after 5 min: 312  "
                 "ghost dot rate: 27%\n$ node tools/sim/presence.js --viewers 40 --minutes 5\nreconnects: 418  stale viewers after 5 min: 9  "
                 "ghost dot rate: 5%\n$ node tools/sim/presence.js --viewers 400 --minutes 5 --heartbeat 5s\nreconnects: 6240  "
                 "stale viewers after 5 min: 201  ghost dot rate: 18%  keep-alives per minute: 4800"),
        ("assistant", "It didn't work at scale: every network change dropped the socket, and after five minutes more "
                      "than a quarter of the green dots were ghosts. We gave up on the approach and went back to "
                      "the question of whether presence is worth having at all."),
        ("user", "Could the ghost dots be fixed with heartbeats?"),
        ("assistant", "Heartbeats only move the problem: with 400 viewers a room sends thousands of keep-alives a "
                      "minute, and the mobile clients already struggle with battery. I could not find a variant that "
                      "held up, so there is no fix to apply here."),
        ("user", "Park it then. Nobody has asked for it since."),
        ("assistant", "Parking it. I will delete the branch next week; the only thing worth keeping is the "
                      "simulation script, which is a handy way to kill a room service if we ever need one."),
    ], "This is exactly the feature the query asks about, and it was tried and abandoned; the session ends with "
       "the approach given up on and no replacement, so there is no working design to report"),
     D("hard", "tool_log_noise", "x2", "sync server log noise about rooms", BASE + 80 * DAY, [
        ("user", "The sync server log is full of 'room full' messages. Should we raise the room limit?"),
        ("assistant", "Those come from the abandoned presence prototype still running on one host. I shut the host "
                      "down; the messages have nothing to do with sync rooms."),
        ("tool", pytest_log(9, seed=18, rootdir="/home/ci/larkfield")),
    ], "Mentions rooms and viewers, the vocabulary of presence, but it is an operations cleanup and says nothing "
       "about whether presence shipped"),
     D("soft", "unrelated_work", "x3", "dark theme for encrypted notebooks", BASE + 82 * DAY, [
        ("user", "Encrypted notebook covers look wrong in dark theme."),
        ("assistant", "Adjusted the cover colours in crypto/vault.ts for the dark palette; the lock icon is now "
                      "lighter than the cover."),
        ("tool", "$ theme-check --palette dark\ncover contrast 6.1  lock icon contrast 4.8  title contrast 9.2"),
    ], "Unrelated UI work in the same repository; it is the one unrelated background session of this task")],
    "Nothing answers the first half: presence never shipped. The only design record is the abandoned WebSocket "
    "prototype, which does explain what stopped it (ghost viewers at scale).",
    "This query has related history that is itself a failure record. Returning the abandoned prototype is the "
    "right behaviour, but the answer must not be presented as a working solution; the history contains no "
    "verification cue at all.",
    "no_verifiable_evidence",
    "Hand-written for V2 as a 'tried and abandoned' case: the only matching session is a failed attempt.",
    no_answer_type="only_stale_or_failed",
    misleading_evidence=[{"session_id": "x1", "message_indexes": [1, 3],
                          "why": "The prototype description reads like a design and could be mistaken for something "
                                 "that exists; only the simulation output and the last assistant message show it failed"}],
)

REPO_TASKS = [c1, c2, c3, c4, c5]

if __name__ == "__main__":
    write_repo(REPO, REPO_TASKS)
