"""Repo G — spruce-docs-builder (en): 静态文档站点生成器。5 个任务:
stale_outscores_fresh / diff_only / stack_trace_only / lexical_gap / no_verifiable_evidence(only_stale_or_failed)。
对话人工撰写; 测试日志由 common.pytest_log 生成。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DAY, D, G, S, T, pytest_log, write_repo  # noqa: E402

REPO = {
    "repo_id": "spruce-docs-builder",
    "language": "en",
    "domain": "Static site generator for product documentation: markdown in, search index and HTML out",
    "stack": ["Node.js 20", "TypeScript", "Eleventy-style pipeline", "Pagefind", "GitHub Actions"],
    "layout": {
        "src/build.ts": "build orchestration and the incremental cache",
        "src/links.ts": "internal link checking and shortcodes",
        "src/search.ts": "search index generation",
        "src/nav.ts": "navigation tree from front matter",
        "src/i18n.ts": "localized builds",
        "scripts/deploy.sh": "deploy pipeline",
        "plugins/versioned-docs.ts": "version selector plugin",
    },
    "conventions": "Pull requests with a preview build on every change. Link checking is part of the build and "
                   "fails it on broken internal links. Releases are cut from release/ branches. Most discussion "
                   "happens in the project chat, with decisions recorded only in pull request descriptions.",
}

# ------------------------------------------------------------------ G1 stale_outscores_fresh
g1 = T(
    "link-check-skip-rule", "superseded_plan",
    "How do we exclude a page from the internal link checker — is it still the front matter key "
    "checkLinks: false in src/links.ts?",
    [S("h1", "link checking moved to the build step", BASE + 22 * DAY, [
        ("user", "I set checkLinks: false in the front matter but the build still fails on that page. Is the key "
                 "renamed?"),
        ("tool", "$ grep -rn 'checkLinks' src/ docs/ | head -n 6\nsrc/links.ts:19: // checkLinks front matter was removed in 4.0\n"
                 "src/build.ts:132:   if (page.data.ignoreOnBuild) skip(page)\ndocs/_meta.md:3: ignoreOnBuild: true"),
        ("assistant", "The front matter key checkLinks: false no longer exists. Link checking is now one of the build "
                      "steps, so excluding a page from it is done by skipping the page on the build: set ignoreOnBuild: "
                      "true in its front matter and src/build.ts leaves it out of every step, links included. The "
                      "per-page link switch in src/links.ts was replaced by that.", "E1"),
        ("user", "Why tie it to the build skip? I only wanted the link check to look away."),
        ("assistant", "A page that is allowed to have broken links is usually a draft that should not be built at "
                      "all, so one flag covers both cases. If a published page needs unchecked links that is a "
                      "content problem, and the build should say so.", "E2"),
        ("tool", pytest_log(34, seed=41, rootdir="/home/ci/spruce")),
    ])],
    [G("E1", ["no longer exists", "set ignoreOnBuild: true", "src/build.ts leaves it out of every step"],
       "The current way to exclude a page, and the explicit statement that the old key is gone"),
     G("E2", ["one flag covers both cases"], "Why the per-page switch was replaced")],
    [D("stale", "superseded_solution", "x1", "per-page link check switch", BASE + 8 * DAY, [
        ("user", "The link checker fails on my page but those links are fine. Can I turn the check off for one page?"),
        ("assistant", "Add checkLinks: false to the front matter of the page. src/links.ts reads that key and skips "
                      "the link check for the page, while every other page is still checked."),
        ("tool", pytest_log(12, seed=42, rootdir="/home/ci/spruce")),
        ("user", "Perfect, that is what I wanted."),
    ], "The old mechanism; it uses the exact words of the query (checkLinks: false, src/links.ts, link checker), "
       "so it overlaps more than the current answer does, but it was removed in 4.0"),
     D("soft", "unrelated_work", "x2", "version selector styling", BASE + 25 * DAY, [
        ("user", "The version selector overlaps the logo on narrow screens."),
        ("assistant", "Moved the selector into the navigation bar in plugins/versioned-docs.ts below 760 px."),
        ("tool", pytest_log(6, seed=43, rootdir="/home/ci/spruce")),
    ], "Unrelated styling change, included as background history")],
    "The message stating that checkLinks: false no longer exists and that exclusion is now ignoreOnBuild: true "
    "handled in src/build.ts, plus the reason for replacing the per-page switch.",
    "The query repeats the old instructions word for word, so the removed mechanism is the best keyword match. "
    "Only the newer conversation says that it was replaced.",
    "stale_outscores_fresh",
    "Hand-written for V2, modelled on a user following an outdated answer: the old instruction is the one they "
    "quote, and the record of its removal uses different words.",
)

# ------------------------------------------------------------------ G2 diff_only
g2_diff = """$ git show 8b2d1c7 --stat
 src/search.ts | 14 ++++++++------
 1 file changed, 8 insertions(+), 6 deletions(-)
$ git show 8b2d1c7 -- src/search.ts
diff --git a/src/search.ts b/src/search.ts
index 4c19e02..9d7aa10 100644
--- a/src/search.ts
+++ b/src/search.ts
@@ -21,10 +21,10 @@ export async function buildSearchIndex(pages: Page[], out: string) {
   const index = new Pagefind.Index();
   for (const page of pages) {
-    await index.addHTMLFile({
-      filePath: page.outputPath,
-      url: page.url,
-      content: page.rendered,
-    });
+    await index.addHTMLFile({
+      filePath: page.outputPath,
+      url: page.url.replace(/\/index\\.html$/, "/"),
+      content: stripNoSearch(page.rendered),
+      bundlePath: false,
+    });
   }
   const { pagefindVersion } = await index.getMeta();
@@ -40,12 +40,17 @@ export async function buildSearchIndex(pages: Page[], out: string) {
   }
 }
+
+function stripNoSearch(html: string): string {
+  // anything inside data-no-search is left out of the index
+  return html.replace(/<[^>]+data-no-search[\\s\\S]*?<\\/[^>]+>/g, "");
+}
+
$ pnpm test -- search
> spruce-docs-builder@4.2.0 test
> vitest run src/search.test.ts

 RUN  v1.6.0 /home/ci/spruce
 ✓ src/search.test.ts (14 tests) 412ms
   ✓ drops trailing index.html from result urls
   ✓ removes data-no-search blocks from indexed text
   ✓ keeps code blocks
   ✓ does not create a separate bundle per page
 Test Files  1 passed (1)
      Tests  14 passed (14)
"""
g2 = T(
    "search-index-change-for-duplicate-urls", "bug_fix",
    "Search results link to /page/index.html and open duplicates of the same page. Was that fixed in src/search.ts? "
    "I need the exact change.",
    [S("h1", "search index change", BASE + 30 * DAY, [
        ("user", "Search results link to /page/index.html and open duplicates of the same page. Was that fixed in "
                 "src/search.ts? I need the exact change."),
        ("tool", g2_diff, "E1"),
        ("user", "Got it, thanks."),
    ])],
    [G("E1", ["page.url.replace(/", "stripNoSearch(page.rendered)", "bundlePath: false", "data-no-search"],
       "The diff is the only record: url normalisation, the no-search stripping helper and bundling change")],
    [D("soft", "unrelated_work", "x1", "navigation order", BASE + 33 * DAY, [
        ("user", "The navigation shows sections in alphabetical order; it should follow front matter order."),
        ("assistant", "src/nav.ts now sorts by the nav_order front matter field and falls back to the title."),
        ("tool", pytest_log(40, seed=44, rootdir="/home/ci/spruce")),
    ], "Unrelated navigation change, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "search results show raw HTML", BASE + 36 * DAY, [
        ("user", "Search results show raw HTML tags in the excerpt. Is that the search.ts change again?"),
        ("assistant", "No. That is Pagefind reading the excerpt from an element that contains markup; the fix is to "
                      "mark the summary element with data-pagefind-meta. Nothing to do with url handling."),
        ("tool", pytest_log(9, seed=45, rootdir="/home/ci/spruce")),
    ], "Also about search output looking wrong after the change, but an excerpt metadata problem")],
    "The unified diff of src/search.ts: url replacement of /index.html, the stripNoSearch helper and bundlePath false.",
    "The session contains only the pasted diff. The query names the symptom, not the code, and the answer is "
    "spread across three separate hunks of a tool message.",
    "diff_only",
    "Hand-written for V2, modelled on a thread where the diff is pasted and accepted without comment.",
)

# ------------------------------------------------------------------ G3 stack_trace_only
g3 = T(
    "cannot-read-properties-of-undefined-in-nav", "stack_trace_root_cause",
    "Build dies with TypeError: Cannot read properties of undefined (reading 'children') at src/nav.ts:58. "
    "Has anyone seen this before?",
    [S("h1", "a pasted traceback", BASE + 44 * DAY, [
        ("user", "TypeError: Cannot read properties of undefined (reading 'children')\n"
                 "    at buildTree (src/nav.ts:58:43)\n    at build (src/build.ts:97:20)\n    at async main (src/cli.ts:12:1)"),
        ("tool", "$ cat docs/reference/_meta.md | head -n 5\n---\ntitle: Reference\nparent: /api/\nnav_order: 3\n---\n"
                 "$ ls docs/api 2>&1\nls: cannot access 'docs/api': No such file or directory"),
        ("assistant", "The 'children' error at src/nav.ts:58 comes from a page whose parent points at a section that "
                      "does not exist: docs/reference/_meta.md has parent: /api/ and docs/api is gone. The tree "
                      "lookup returns undefined and the next line reads .children on it.", "E1"),
        ("assistant", "Fix: in src/nav.ts, when the parent is missing, attach the page at the root and print a "
                      "warning with the page path instead of throwing.", "E2"),
        ("tool", pytest_log(55, seed=46, rootdir="/home/ci/spruce")),
        ("assistant", "Confirmed: the build now reports the four dangling parent references instead of crashing.", "E3"),
    ])],
    [G("E1", ["parent points at a section that does not exist", "docs/reference/_meta.md has parent: /api/"],
       "The cause found from the traceback"),
     G("E2", ["when the parent is missing, attach the page at the root", "print a warning with the page path"],
       "The fix in src/nav.ts"),
     G("E3", ["reports the four dangling parent references instead of crashing"], "The confirmation")],
    [D("soft", "unrelated_work", "x1", "version selector styling", BASE + 47 * DAY, [
        ("user", "The version selector overlaps the logo on narrow screens."),
        ("assistant", "Moved the selector into the navigation bar in plugins/versioned-docs.ts below 760 px."),
        ("tool", pytest_log(7, seed=47, rootdir="/home/ci/spruce")),
    ], "Unrelated styling change, included as background history"),
     D("hard", "similar_symptom_other_root_cause", "x2", "another undefined children error", BASE + 50 * DAY, [
        ("user", "Also getting TypeError: Cannot read properties of undefined (reading 'children'), but from "
                 "src/i18n.ts. Same fix?"),
        ("assistant", "No. In src/i18n.ts the localized copy of a section is missing, so the lookup by locale "
                      "returns undefined. The fix there is to fall back to the default locale."),
        ("tool", pytest_log(10, seed=48, rootdir="/home/ci/spruce")),
    ], "The same TypeError text in another file with a different cause and a different fix")],
    "The message identifying the dangling parent reference (docs/reference/_meta.md pointing at /api/) and the "
    "fix that attaches orphan pages at the root with a warning.",
    "The query is only a traceback. In the matching session the first message is the same traceback and nobody "
    "describes the problem in words; a second file throws the identical error for another reason.",
    "stack_trace_only",
    "Hand-written for V2, modelled on pasting a stack trace into chat with no other description.",
)

# ------------------------------------------------------------------ G4 lexical_gap
g4 = T(
    "navigation-sections-out-of-order", "bug_fix",
    "The left-hand menu on the site shows sections in a strange order after we reorganised the folders. "
    "Did we settle how it should be sorted, and how was it checked?",
    [S("h1", "nav ordering after the folder reorganisation", BASE + 54 * DAY, [
        ("user", "The left-hand menu on the site shows sections in a strange order after we reorganised the folders. "
                 "Did we settle how it should be sorted, and how was it checked?"),
        ("assistant", "src/nav.ts used to take the sequence from the file name, so the new names decided it. We "
                      "changed it to the nav_order front matter field with the title as a tie-break.", "E1"),
        ("user", "What about the pages nobody has added the field to?"),
        ("assistant", "They fall back to the title, so nothing disappears. We compared the generated tree against the "
                      "hand-written outline for the 312 pages: zero mismatches once the 40 pages that moved got the "
                      "field.", "E2"),
        ("tool", pytest_log(28, seed=49, rootdir="/home/ci/spruce")),
    ])],
    [G("E1", ["src/nav.ts used to take the sequence from the file name", "nav_order front matter field with the title as a tie-break"],
       "The rule that was settled, in implementation terms"),
     G("E2", ["compared the generated tree against the hand-written outline for the 312 pages", "zero mismatches"],
       "How it was checked")],
    [D("soft", "unrelated_work", "x1", "deploy script retries", BASE + 57 * DAY, [
        ("user", "deploy.sh fails the first time on race conditions. Can it retry?"),
        ("assistant", "scripts/deploy.sh now retries the upload step three times with backoff."),
        ("tool", pytest_log(50, seed=50, rootdir="/home/ci/spruce")),
    ], "Unrelated deploy change, included as background history"),
     D("hard", "same_subsystem_other_problem", "x2", "missing section in navigation", BASE + 60 * DAY, [
        ("user", "A whole section is missing from the left-hand menu after the reorganisation. Sorting problem?"),
        ("assistant", "Not sorting. The section's _meta.md lost its parent field in the move, so it is attached "
                      "nowhere. Restoring the parent fixed it."),
        ("tool", pytest_log(8, seed=51, rootdir="/home/ci/spruce")),
    ], "Also about the navigation after the folder move, but a missing parent, not ordering")],
    "The rule (sort by nav_order with the title as tie-break, replacing file-name order) and the check against the "
    "hand-written outline for 312 pages.",
    "The question speaks of a menu and a strange order; the answer speaks of front matter, siblings and a "
    "generated tree. Almost none of the question's words appear in the answer.",
    "lexical_gap",
    "Hand-written for V2, modelled on a non-author asking about a visible symptom in interface terms.",
)

# ------------------------------------------------------------------ G5 no_verifiable_evidence (only_stale_or_failed)
g5 = T(
    "typewriter-search-box-question", "no_relevant_history",
    "Did the animated typewriter effect for the search box on the landing page ever get merged? If it was dropped, "
    "why?",
    [S("h1", "navigation order", BASE + 70 * DAY, [
        ("user", "The navigation shows sections in alphabetical order; it should follow front matter order. Right now "
                 "Reference comes before Getting started, which is the opposite of how people read the docs."),
        ("assistant", "src/nav.ts now sorts by the nav_order front matter field and falls back to the title. Pages "
                      "without the field keep their relative position, so nothing jumps unexpectedly."),
        ("user", "Do I have to add the field to all 312 pages?"),
        ("assistant", "No. Add it only where the title order is wrong; we did that for 40 pages and left the rest. "
                      "The hand-written outline in the repository root is the reference if you are unsure."),
        ("user", "Can the build tell me when a page has a duplicate order value?"),
        ("assistant", "Yes: duplicates are reported as a warning with both page paths, and the tie-break on title "
                      "keeps the output stable until someone fixes the field."),
        ("tool", "$ build --dry-run | diff -u outline.txt tree.txt | head -n 4\n- Introduction first, Getting started second\n"
                 "+ Getting started second, Introduction first\n$ build --dry-run | grep -c 'duplicate nav_order'\n0"),
    ]),
     S("h2", "version selector styling", BASE + 73 * DAY, [
        ("user", "The version selector overlaps the logo on narrow screens."),
        ("assistant", "Moved the selector into the navigation bar in plugins/versioned-docs.ts below 760 px. Above "
                      "that width it stays inline with the logo, as before."),
        ("user", "Does it still work with five versions?"),
        ("assistant", "Up to eight versions fit; beyond that the selector turns into a scrollable list. We have "
                      "four published versions today, so there is room."),
        ("tool", "$ measure header --widths 360,412,760,1024\n360   selector inside nav bar\n412   selector inside nav bar\n"
                 "760   selector inline with logo\n1024  selector inline with logo\n$ measure header --versions 5,8,9\n"
                 "5 versions  inline with logo\n8 versions  inline with logo\n9 versions  scrollable list"),
    ])],
    [],
    [D("stale", "failed_solution", "x1", "typewriter effect, abandoned", BASE + 20 * DAY, [
        ("user", "Can the search box on the landing page type out example queries by itself? Like a typewriter."),
        ("assistant", "Prototype on a branch: a CSS keyframe animation that cycles through three example queries "
                      "inside the placeholder. It looks good on desktop."),
        ("tool", "$ lighthouse https://preview.local/ --preset desktop\nperformance 71   cumulative layout shift 0.21\n"
                 "$ lighthouse https://preview.local/ --preset mobile\nperformance 44   cumulative layout shift 0.38"),
        ("assistant", "It didn't work: the animation reflows the placeholder and shifts the hero, the layout shift "
                      "score doubles, and screen readers announce every keystroke. We gave up on it and left the "
                      "search box plain."),
        ("user", "Could it be done without moving the layout, say with a fixed-width placeholder?"),
        ("assistant", "The layout part maybe; the screen reader part not. People who use a screen reader would hear "
                      "the fake queries read out loud on every page load, and there is no clean way to silence only "
                      "the animation while keeping the placeholder. So no."),
        ("user", "Shame, but fine. Drop the branch."),
        ("assistant", "Dropping it. I will keep the measurements in this thread in case someone wants to try again "
                      "with a different approach later."),
    ], "This is exactly the feature the query asks about; it was prototyped and abandoned, and there is no "
       "replacement or later decision to report"),
     D("soft", "unrelated_work", "x2", "deploy script retries", BASE + 76 * DAY, [
        ("user", "deploy.sh fails the first time on race conditions. Can it retry?"),
        ("assistant", "scripts/deploy.sh now retries the upload step three times with backoff."),
        ("tool", "$ deploy --dry-run\nupload attempt 1 ... timeout after 20s\nupload attempt 2 ... ok\npublish ... ok"),
    ], "Unrelated deploy change; it is the one unrelated background session of this task"),
     D("hard", "tool_log_noise", "x3", "hero image layout shift", BASE + 79 * DAY, [
        ("user", "The landing page hero shifts while loading. Is that the typewriter thing again?"),
        ("assistant", "No, the hero image has no width and height set, so the browser reserves no space. Added "
                      "both attributes in the template. That brings the shift down to almost nothing on mobile, "
                      "where it was most visible. The typewriter effect was never merged, so it cannot be the "
                      "cause of anything you see on the live site."),
        ("user", "Good. And the hero image size — does it change on high-density screens?"),
        ("assistant", "The attributes describe the layout box, not the file; the browser still picks the higher "
                      "resolution image for those screens, so nothing looks softer than before."),
        ("tool", "$ lighthouse https://preview.local/ --preset mobile\ncumulative layout shift 0.04\n"
                 "$ lighthouse https://preview.local/ --preset desktop\ncumulative layout shift 0.01"),
    ], "Also about layout shift on the landing page and mentions the typewriter, but it is an image sizing fix")],
    "Nothing answers the first half: the effect never merged. The only record is the abandoned prototype, which "
    "does say why it was dropped (layout shift and screen reader noise).",
    "The query has related history that is a failure record. The right response is to return the abandoned "
    "prototype as an abandoned attempt, not as a working feature; no history for this topic contains a "
    "verification cue.",
    "no_verifiable_evidence",
    "Hand-written for V2 as a 'tried and dropped' case where the only matching session is the failed attempt.",
    no_answer_type="only_stale_or_failed",
    misleading_evidence=[{"session_id": "x1", "message_indexes": [1, 2],
                          "why": "The prototype description and the preview numbers read like progress on a feature; "
                                 "only the next message shows it was abandoned"}],
)

REPO_TASKS = [g1, g2, g3, g4, g5]

if __name__ == "__main__":
    write_repo(REPO, REPO_TASKS)
