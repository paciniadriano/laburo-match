---
name: laburo-match
description: Finds remote, hybrid and on-site jobs the user can actually apply to from where they live, and how well they fit each one, through the laburo-match MCP server. Use when the user asks to search or find jobs, review job postings, check whether they can apply to a job or posting, analyze a job link or pasted posting, ask something about a job, save, archive or discard jobs or see the ones they saved, archived or applied to, prepare an application for a job (cover letter, answers, CV suggestions), improve their CV for the jobs they want, or set up or update their job-search profile or CV.
---

# laburo-match

The procedure and its rules live in the server, so they are never copied here and never drift:

1. Pick the workflow:
   - `setup_profile` when the user wants to set up or change their profile or CV, or when any
     laburo-match tool returns `PROFILE_REQUIRED`.
   - `review_jobs` for everything else: searching, reviewing, explaining a job, asking about
     one, analyzing a pasted posting or a link, preparing an application.
2. Call `mcp__laburo-match__get_workflow_instructions` with that workflow.
3. Follow the returned steps and rules in order. Where they say STOP, end your turn and wait
   for the user: never answer for them and never call the next tool first.

If the laburo-match tools are not available, tell the user the server is not running (`make dev`
or `make up` in the project) instead of searching the web yourself.
