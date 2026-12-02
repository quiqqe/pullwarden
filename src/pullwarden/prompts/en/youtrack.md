## Step: YouTrack, project {youtrack.project}

Use the youtrack tools `search_issues` and `get_issue`. Change nothing in the issues.
Queries (YouTrack syntax): substitute the project, statuses (`tracker.statuses`) and fields (`tracker.fields`) from the config. Skip an item whose status or field is not in the config and name it in "Run problems":
1. Stuck: `project: {project} State: {active} updated: * .. {today - stuck_days}`: issues unchanged for longer than `stuck_days` days. For each: the assignee, the status, how many days it has been stuck.
2. No assignee: `project: {project} State: {active} has: -Assignee`.
3. In progress without an estimate: `project: {project} State: {active} has: -{fields.estimate}`.
4. Overdue: `project: {project} State: {active} Due Date: * .. {today - 1}`.
5. In review without a PR: issues in `in_review` with no PR link in the description and comments, and no branch with their ID among open PRs. Check against the result of the PR step.
6. Ready to merge: the `ready_to_merge` list with the PR, if found.
7. Last day: `project: {project} resolved: {yesterday} .. Today` and `created: {yesterday} .. Today`.

In the summary: a short list per item, `ID — title — assignee — how many days`. Skip empty items. Issue links are full.
Match the assignee with people from `team.people` by the tracker login (`tracker`) or name, so that one person is one row in the "People" table. Show project people who are not in `team.people` as a separate row marked "not in the team".
Output the "Ready to merge" list only if something in it changed since the previous report (compare with the `morning-*.md` file of the previous working day in the working directory, it is the reports folder, if there is one); otherwise one line "no changes, N issues".
