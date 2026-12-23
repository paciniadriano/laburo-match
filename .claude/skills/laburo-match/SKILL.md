---
name: laburo-match
description: Finds remote, hybrid and on-site jobs the user can actually apply to from where they live, and how well they fit each one, through the laburo-match MCP server. Use when the user asks to search or find jobs, review job postings, check whether they can apply to a job or posting, analyze a pasted posting or a job link, ask something about one job or one question across all their jobs (which ones have a social impact, which ones pay in dollars), save, archive or discard jobs or see the ones they saved, archived or applied to, prepare an application for a job (cover letter, answers, CV suggestions), improve their CV for the jobs they want, ask which roles suit them, set up or update their job-search profile or CV, or delete their data.
---

# laburo-match

The procedure and its rules live in the server, so they are never copied here and never drift:

1. Pick the workflow:
   - `setup_profile` when the user wants to set up or change their profile or CV, or when any
     laburo-match tool returns `PROFILE_REQUIRED`.
   - `review_jobs` for everything else: searching, reviewing, explaining a job, asking about
     one or about all of them, analyzing a pasted posting or a link, preparing an application.
   - Deleting their data needs no workflow: call `delete_my_data` and follow its result.
2. Call the laburo-match server's `get_workflow_instructions` tool with that workflow. Hosts
   prefix it with the name the server was added under; in Claude Code it is
   `mcp__laburo-match__get_workflow_instructions` for the project's local server and
   `mcp__laburo-match-azure__get_workflow_instructions` for the hosted one. Use whichever is
   connected.
3. Follow the returned steps and rules in order. Where they say STOP, end your turn and wait
   for the user: never answer for them and never call the next tool first.

If no laburo-match tools are available, tell the user instead of searching the web yourself:
the local server is not running (`make dev` or `make up` in the project), or the hosted one
needs a login (`/mcp` in Claude Code, then Authenticate).
