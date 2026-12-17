# laburo-match

> *"Laburo" is Argentine slang for "job".*

An MCP server that finds remote, hybrid and on-site jobs, tells you which ones you can actually apply to from where you live, measures how well you fit each one with cited evidence, and helps you prepare the application without inventing anything.

Work in progress. See `specs/system.md` for the system specification.

## Terminal client

`make client` opens a chat with the server (it must be running: `make up`, or `make db` + `make dev`). Enter sends; Alt+Enter adds a line break; a pasted posting stays one message, shown as `[Pasted text #1: 62 lines, …]` until it is sent; `/prompt review_jobs` runs the review workflow.

Terminals send the same keys for Enter and Shift+Enter. To break lines with Shift+Enter in VS Code or Cursor, add this to the editor's `keybindings.json`:

```json
{
  "key": "shift+enter",
  "command": "workbench.action.terminal.sendSequence",
  "args": { "text": "\u001b\r" },
  "when": "terminalFocus"
}
```

## Privacy

laburo-match assists; you decide. It never applies to a job, never sends an email and never contacts an employer or recruiter: marking a job "applied" is only your own record, and a letter is a draft you send yourself.

Whether you can apply to a job is an estimate read from the posting's text, not legal advice. The employer has the final word.

**What the server keeps about you**, in its database, until you delete it:
- your profile and what was read from your CV (contact details such as email, phone and address are left out of it);
- the CV files you uploaded, as PDFs, with their full text;
- your searches and verdicts, the jobs you saved, archived or applied to, your letters, and the postings you pasted (those are visible to you only);
- the email you log in with, as your login provider gives it.

**Who else sees what:**
- **OpenAI** receives the text the model works on: your CV when it is read and each time a letter is written, the postings, your questions and your letters. It processes them under its API terms, which say how long it keeps them and whether they are used for training.
- **Descope** runs the login and keeps your email and login details.
- **Opik**, where the server's traces go, receives timings, costs and a code that stands for you (a keyed hash), never your text, while `OBS_CAPTURE_PII` is off, as it is in production.
- **Whoever runs the server** can read its database. Ask them before you share a CV you would not show them.
- **Your own computer:** an assistant that can write files (Claude Code, for one) also saves each letter in `~/laburo-cartas/` so you can edit it there. Your assistant writes those files, never the server, and deleting your data does not remove them: delete the folder yourself when you no longer need it.

**Deleting your data:** ask the assistant to delete your data. It shows what is stored and a 6-character code; when you type the code, everything listed above that the server keeps is deleted at once. What stays: the jobs from Get on Board and Google Jobs, which are public and shared by every user; your daily usage counters and the server's traces, which name you only by that hash; the database's automatic backups until they expire; and your Descope login, which the person who runs the server can remove.
