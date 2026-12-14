When all fact judges return valid verdicts and disagree on whether the fact
holds, the grader asks each judge twice more. Every judge must vote that the
fact holds on at least two of its three draws. The grader uses each judge's
first holding quote that passes quote verification, then checks the chosen
quotes for rejected evidence.

Each `fact_judgments` entry has `appeal_rule_version` and `escalated` fields.
For escalated appeals, the existing judge records include `draws` in ask order.
Each failed ask gets one retry. A judge still missing a verdict has an error
record, and the appeal is incomplete. The grader finishes the current round
and skips any remaining round. The evidence retains every draw made.

The `fact-judgments.jsonl` cache key includes the appeal rule version. Each
complete record stores the verdicts in round order, with one verdict per judge
in each round. A cache hit replays all recorded draws and checks the quotes
before deciding whether to upgrade the fact.
