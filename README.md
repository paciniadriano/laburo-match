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
