# Letting an AI agent use the app

[← Back to the README](../../README.md)

An AI agent that supports MCP servers (Claude Desktop, Claude Code, Cursor,
VS Code and others) can use the app for you while it is open: "replace all
the ADVANCE TANKS sounds with the files in this folder", "clear every video
replacement", "build the card". It works the open window the way clicks do,
through the same checks, so whatever it changes shows in the window and in
your project like your own edits.

## Setting it up

**Settings** (the gear) > **AI agents** > **Connect an agent…** walks you
through it. You don't need to know what MCP is.

1. Tick **Let AI agents control PAD**.
2. Pick your agent and press **Add PAD to…**. The app adds itself to that
   agent's MCP servers and leaves the others there alone. It can do this for
   Claude Desktop, Claude Code, Cursor, VS Code (Copilot) and Codex.
3. Restart the agent, as the window says. Keep the app open. The window
   shows **Connected** and the agent's name once it is there.
4. Ask it for something.

The first time the app changes an agent's settings file it keeps the old one
beside it, ending in `.before-pad`. **Remove** takes the app out again.

An AI chat in a web browser can't connect. It has to be an app on this PC.

### By hand, or another agent

**Do it by hand instead** shows the lines or the command to copy. For any
other agent, pick **Another agent**. For a Windows install the lines look
like this:

```json
{
  "mcpServers": {
    "pinball-asset-decryptor": {
      "command": "C:\\Program Files\\Pinball Asset Decryptor\\python\\python.exe",
      "args": ["-m", "pinball_decryptor.mcp"]
    }
  }
}
```

On macOS and Linux the command is the app itself with `--mcp`. Copy the
lines the app shows, because they name your install's own paths.

Untick **Let AI agents control PAD** to stop it: agents can no longer reach
the app.

## The agent panel: the chat inside the app

Tick **Settings** (the gear) > **AI agents** > **Agent panel** to chat with
your agent beside the tabs, so you don't have to switch windows. It is off by
default.

1. Pick your agent. The panel lists the ones it finds on this PC: Claude
   Code, Codex (ChatGPT), Gemini CLI, GitHub Copilot CLI, OpenCode, Goose,
   Qwen Code and Cursor CLI. **Another agent** takes the command of any agent
   that supports the Agent Client Protocol (ACP).
2. Press **Start chatting**. This also ticks **Let AI agents control PAD**.
   You don't need **Connect an agent…** for the panel.
3. Write what you want. Enter sends, Shift+Enter starts a new line. A message
   you send while the agent works waits its turn. The square button stops the
   agent.

The robot button in the top bar opens and closes the panel. The agent goes on
while it is closed, and a dot on the button means it is waiting for an answer.
The chat is still there the next time you open the app. **+** starts a new one.

You need the agent's own program on this PC and an account with its maker,
whose prices and terms apply. The app holds no keys and never sees your
password: when the agent is not signed in, the panel shows the command to run
in a terminal. What you write and what the agent looks up in the app goes to
the agent's maker.

The agent uses the app without asking each time. For anything else on the PC
(running a command, changing a file) it follows your own settings for that
agent, and the panel shows its questions with **Allow** and **Don't allow**
buttons. It starts in an empty folder of the app's own, not in your project.

These are programs that run in a terminal. A chat app such as Claude Desktop
or ChatGPT can't run in the panel. Use **Connect an agent…** for Claude
Desktop.

## A light show from an agent

**Write with AI…** on the Expression lights tab has **Copy the request for
the agent** once an agent is connected. Give it to the agent and it writes
the show in the app itself. There is nothing to paste back. With the agent
panel switched on, **Ask in the agent panel** sends the request there.

## What the agent gets

| Tool | What it does |
| --- | --- |
| `pad_status` | What is open: manufacturer, project folder, tabs, a job running, questions waiting, the last log lines |
| `pad_find_calls` | Finds the app's actions by words ("video replace", "scan") with their parameters and help |
| `pad_call` | Runs an action, like a click |
| `pad_answer` | Answers a question the app asks (Yes / No, OK, a file) |
| `pad_result` | Waits for a long action (an extract, a build) to finish |
| `pad_state`, `pad_search` | Reads what a tab shows, or finds rows in its list ("advance tank" on the Video tab) |
| `pad_use_files` | Hands the next Browse... / Choose... the files to use, the way dropping files on the button does |
| `pad_log` | The last lines of the log |

Every action the window has is there: pictures, sounds, videos, text,
scenes, defaults, extract, write, multi-boot and the rest.

## Safety

- It is off until you turn it on, and only programs running as you on this
  PC can reach it. The app writes `agent.json` (the local address and a
  key that changes every time the app starts) beside `settings.json`
  while the setting is on, and removes it when you untick it or close the
  app.
- The agent changes your project the way you would, and **Change
  history…** (the folder button) lists each change with its time. Keep a
  copy of a project you can't redo before handing it over (**Save project
  as…**).
