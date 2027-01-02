# Does a new conversation know where the last one stopped?

A scripted agent does part of a job in the real app: six blocks to write, of which it writes two to four. It
keeps its task list, writes files and runs a command that fails. Then the conversation ends, or its process is
killed in the middle of the turn. A person edits one of the files. A second scripted agent starts a new
conversation in the same project with "What is left to do?", and its first request is scored on nine facts: the
goal, the decision, all tasks left, no finished task among them, all tasks done, which files are as written,
which one was changed, the command that fails, and whether the work was cut off.

`python -m benchmarks.project_state.handover --jobs 5` costs nothing, because no model is called.

2 January 2027:

| Conversation | Other decisions in the project | Jobs | Facts known, without | Facts known, with | Tokens, with |
| --- | --- | --- | --- | --- | --- |
| ended | 0 | 5 | 0% | 100% | 326 |
| ended | 100 | 5 | not run | 100% | 1486 |
| killed | 0 | 5 | 0% | 100% | 330 |
| killed | 100 | 5 | not run | 100% | 1477 |

"Without" is the app with `project_state_tokens = 0`, which sends what it sent before there was a project state.
Its agent could still search earlier conversations, but nothing tells it that there is something to find.

What this does not show: whether a real model uses the facts well. The jobs and the scoring were written together
with the feature, so 100% says that the mechanism holds under a kill and under load, and not that it will keep
every fact of real work. A decision nobody proposes and a task nobody lists are not in the state.

This test found three faults, which are fixed: files written in a killed turn were missing, a decision was
crowded out by others that shared only common words with the message, and a failed command was cut so short
under load that it could not be recognised.
