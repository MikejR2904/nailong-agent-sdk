---
name: ic-design-help
description: Look up an IC design question or an EDA tool message (Synopsys, Cadence) in the IC design wiki and answer from its pages, with the confidence tag of each fact
argument-hint: <error message, tool command or design question>
allowed-tools: wiki_search wiki_read read_file grep glob
---
Question or message: $ARGUMENTS

1. `wiki_search` with the exact message ID or the distinctive words of the log line (for example
   `IMPCCOPT-4082`, `LINK-5`, `Unresolved modules`), then again with the tool name plus the
   symptom. If nothing comes back and the wiki has no pages named like `synopsys/...` or
   `cadence/...`, say that the pack is not installed and that `/wiki install ic-design` installs it.
2. `wiki_read` the hit with the highest score for the exact message ID first (the page named
   `...-errors` for a tool message), then the tool's guide page or a `debug/` page. Read them in
   full. Start from `start-here` or `reference/symptom-index` when the first searches are weak.
3. Find the FIRST error in the user's log before using a page; later errors are usually fallout.
4. Answer from the pages: the cause, the check that confirms it, the fix, and end with a line
   `Sources: page-name, page-name` naming the wiki pages you read. Keep each tool message's confidence tag: `[V]` means confirmed in a public source, `[R]`
   means recalled and must be confirmed with the tool's own help (`man ID`, `xmhelp tool code`)
   before you rely on it.
5. When the wiki does not cover it, say so and name what you searched. Do not invent a message ID
   or a command flag. If the log shows a license, permission or missing-executable problem, say it
   is an environment problem and do not suggest design changes.
6. Finish with the next command to run and what result would confirm or reject your answer.
