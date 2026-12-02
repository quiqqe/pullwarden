## Step: weekly metrics (only on {weekly_day})

Period: the previous calendar week, Mon–Sun. Compare with the week before it.
For each of `team.devs` and `team.senior`:

GitHub (for each repository in the config: `gh pr list --repo <repo> --label <label> --state merged --search "merged:>=<mon> author:<login>" --json number,createdAt,mergedAt,additions,deletions,reviews,commits,title`):
- number of merged PRs
- median time from creation to the first review by a person (the first element of reviews, authors from `team.bots` do not count), hours
- median time from creation to merge, hours
- median size, additions+deletions
- share of PRs with a CHANGES_REQUESTED review (rounds of edits)
- PRs with `fix`/`hotfix`/`revert` in the title, count

YouTrack (`search_issues`: `project: {project} Assignee: <tracker login (field tracker) from team.people> resolved: <mon> .. <sun>`; if the tracker field is empty, search by the name from name and write in the problems that the mapping is not filled in, then `get_issue` with the fields from `tracker.fields`: estimate, spent (actual time), returns (returns from review), cycle_time, review_time; skip a metric without a field in the config):
- closed issues
- estimate versus actual: median of actual/estimate
- median cycle time
- total returns from review

Do not use lines of code or the number of commits as a measure.
In the summary: a person × metric table with a trend arrow against the previous week, then 2–3 observations in words, without judging people, only facts and where the bottleneck is (review, testing, estimating).
