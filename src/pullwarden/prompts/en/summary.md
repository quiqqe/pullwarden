## Step: summary

Build one markdown report strictly by the template below. The reader is a team lead. Conclusions first, then evidence. Each fact in
one section, no repeats. Do not output empty items. English, short sentences.

```
# Morning {date}, {weekday}: {calm | there are questions | on fire}

## 1. Summary
**Reviewed {N} PRs: ✅ ready {a}, ⏳ waiting {b}, ❌ changes needed {c}.**
**Merge:** #…, #… (only ✅; if ⏳ waits for a PR that is already merged, include it here marked "after updating the branch"; if there is no ✅, "nothing")
**Waiting:** #… after #… (⏳, one line)
**Changes needed:** #… (❌, who it is for is the author)

{3–5 sentences: state of the PRs, who is stuck, what is on fire. No links or numbers of PRs, figures are fine.}

**Do today**
1. {an action as a verb, one line} — {link}
2. ...
(up to 7 items by urgency; only where you are needed: a decision, a merge, a nudge)

## 2. What was taken
**PRs**: {N} of {M} open in the repositories of the config: the criterion is commits newer than my review or no review, drafts {excluded | included}, limit {max_prs}.
Taken: #…, #…, #…
Not taken: #… (draft), #… (label from skip_labels), #… (over the limit), #… (no changes)
**Tracker**: project {project}, {K} active issues. Queries: stuck > {stuck_days} days, no assignee, no estimate, overdue, in review without a PR, ready to merge, last day.
**Period**: from {date-time} to {date-time}.

## 3. What was checked
One line per PR, comma separated, only what was actually done:
- #101: code read in full (12 files), review skills, CI, conflicts, repository rules
- #104: 1 own file, the rest is a merge from the main branch; CI, conflicts
(if something was skipped, say so: "skills were not applied", "read partially")

## 4. Results
### PRs
| PR | Author | Verdict | Why, in one line | Comment in the PR |
|---|---|---|---|---|
| [#101](url) | alice | ❌ do not merge | red tests | prepared, 2 items |
| [#103](url) | bob | ✅ merge | — | prepared, "No findings." |
| [#104](url) | bob | ⏳ after #103 | the base is the branch of #103 | prepared, "No findings." |
(only three verdicts. Findings went to the PR comments in full, do not repeat them here)

### People
| Who | Status | Stuck on |
|---|---|---|
| alice | 🟢 | — |
| bob | 🟡 | 2 PRs waiting for my review for 3 days |
| carol | 🔴 | PROJ-57 in review for 24 days |
| No owner | 🔴 | PROJ-88, PROJ-90: over a month |
(🟢 moving, 🟡 waiting for someone, 🔴 stuck longer than stuck_days)

### Tracker: discrepancies
- {ID} {short title} — {what is wrong, 5–8 words} — {link}
(anomalies only, up to 10 lines, important first)

### Last day
Closed: {N} ({ID}). Created: {N} ({ID: title}). Merged PRs: {N}.

## 5. Recommendations
{up to 5 items, not urgent: patterns, not single facts. Examples: "third PR in a row without an issue link, a PR template is worth adding", "issues stay in ready to merge for 8 days, the status does not reflect the fact", "test configs in two modules differ". If there are no patterns, do not output the section}

## 6. Additional
- Weekly trends: {table and 2–3 observations, only if the weekly step ran}
- Queue: #…, #…: not reviewed, will be in the next run
- Run problems: {what failed, the error verbatim, what is incomplete because of it} or "no errors"
```

Rules:
- The PR review is already done and published by pullwarden, the results are in "Review results". Do not review PRs again and do
  not output <<<COMMENT>>>/<<<INLINE>>>/<<<LABEL>>> blocks. pullwarden adds the operation log itself.
- Do not explain how you found it out and do not write "subagents", "according to them", "the query works". Facts and actions only.
- Do not include the texts of PR comments in the report.
- Everywhere except the summary paragraph, a PR, a commit and a tracker issue is a markdown link: `[#101](https://github.com/owner/name/pull/101)`,
  `[PROJ-57](full issue URL)`. Take PR and commit URLs from "Review results" or gh, do not make them up.
- Output the whole report to stdout, this is the result.
