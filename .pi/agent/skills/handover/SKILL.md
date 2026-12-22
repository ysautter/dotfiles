---
name: handover
description: Hand the current session over to a fresh pi session (same model) that seamlessly continues the work, and close this one. Use only when the user explicitly asks for a handover, e.g. "hand over", "Übergabe", "continue this in a new session".
---

# Handover

You write a brief and pass it to the `handover` tool. The extension `~/.pi/agent/extensions/handover.ts`
then replaces this session with a new one, which receives the brief as its first message and carries on
by itself. The new agent sees nothing of this conversation except the brief. Text after the skill call is
the user's focus for the new session; it takes priority when you choose the next step.

## 1. Check the state

Finish or undo a half-made edit, but start no new work, and do not commit or push for the sake of the
handover. Look up what you do not know for certain, for example `git status` in the repos you touched, or
whether a server, tmux session or remote job you started is still running.

## 2. Write the brief

Write for a capable colleague who has never seen this work. Use the language of the conversation, these
headings (leave out empty ones), and bullets instead of numbered lists, because lines starting with `1.` are
read as answers to threads.

- **Goal**: what the user wants and why, and what counts as done. Quote the user where the wording matters.
- **State**: what is done and how it was verified, what is half done, and what is untested. Keep verified facts
  and assumptions apart.
- **Next step**: the concrete next action, then what remains after it. If the work is finished or waiting for the
  user, say that here.
- **Decisions and constraints**: what was decided and why, the user's preferences and corrections, and approaches
  that failed, with the reason.
- **Permissions**: what the user explicitly allowed or forbade (deploy, push, credentials, access to a system), with
  its exact scope. Never widen it; if something was not approved, say so.
- **Open questions**: what the user still has to answer, with the thread number. The thread board itself is
  carried over automatically.
- **Where things are**: working directory, full paths, branches and commits, uncommitted changes (and whose they
  are), hosts, URLs, commands to build and test, skills to read, and anything still running, including background
  subagents (their results arrive in the new session).

Include exact error messages, values and names the next step depends on. Point to files instead of pasting them.
Spell out abbreviations and labels you made up during this session. Never include passwords or tokens; say where
they are configured.

## 3. Hand over

Call `handover` with the brief, alone and as the last action. Do not repeat the brief in a reply and do not ask for
confirmation: the user already asked for the handover. If the tool reports a queued user message, handle that first,
then call it again with an updated brief.

If the `handover` tool does not exist, the extension is not loaded: ask the user to run `/reload` and try again.
