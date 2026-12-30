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

Press the robot button in the top bar to chat with your agent beside the
tabs, so you don't have to switch windows. No agent starts until you pick one
and write to it. Don't want it? **Hide the robot button** takes it away, and
**Settings** (the gear) > **AI agents** > **Agent panel** brings it back.

1. Pick your agent. The panel lists the ones it finds on this PC: Claude
   Code, Codex (ChatGPT), Gemini CLI, GitHub Copilot CLI, OpenCode, Goose,
   Qwen Code and Cursor CLI. **Another agent** takes the command of any agent
   that supports the Agent Client Protocol (ACP).
2. Press **Start chatting**. This also ticks **Let AI agents control PAD**.
   You don't need **Connect an agent…** for the panel.
3. Write what you want. Enter sends, Shift+Enter starts a new line.
   While the agent works, a new message waits its turn and the square button
   stops the agent.
4. To show it a screenshot or a photo, copy it and paste it in the message
   box (Ctrl+V, or Cmd+V on a Mac). It shows above the box until you send it, up
   to 8 to a message. An agent that can't take pictures gets your words only,
   and the chat says so.

The robot button in the top bar opens and closes the panel. The agent goes on
while it is closed, and a dot on the button means it is waiting for an answer.
The chat is still there the next time you open the app. **+** starts a new one.

### Watching it work

What the agent changes is shown on its own tab. The tab opens, the row lights
up, and the new value takes the place of the old one.

- **You are busy?** While you type or click in a tab, PAD leaves you there. The
  other tab's button lights up instead, and the changes are shown when you open
  that tab.
- **Many changes at once** are counted on the tab's button.
- **Click a line in the chat** to go back to what that step changed or looked
  at.
- **A mode you have open** takes in the blocks the agent adds. **Undo** in the
  block editor takes them out again.

With reduced motion on in your system, the row is lit without the movement.
An agent you connected yourself is shown the same way.

### Asking it for help

Ask it how something is done, or why something went wrong. It looks in PAD's
own guide and tips first and names the page it used. It can also see your
project and the log, which a guide can't.

- **Ask your agent** in the Tips window (the **?** in the top bar) hands over
  what you typed in the search box.
- **Ask why** on an error message asks about that error.
- Not solved? **Take this to Discord**, below the chat, makes a short post:
  your question, the PAD version, the game, the last error and what the agent
  tried. File paths, your account name and private links are left out.
- The Discord post is yours to send: read it, change what you like, and paste
  it yourself. PAD posts nothing.

No agent? The search box in the Tips window finds the same help without one.
**Find anything** (Ctrl+K) lists it too.

You need the agent's own program on this PC and an account with its maker,
whose prices and terms apply.

### Your account and your passwords

- **You sign in inside the agent's own program.** The app never asks for your
  password or key, and doesn't look for the ones the agent has saved. When the
  agent is not signed in, the panel shows the command to run in a terminal.
- **It is your own copy that runs.** The panel shows the full path of the
  program it starts.
- **What the agent is told goes to its maker.** That is what you write, the
  pictures you paste and what the agent looks up in the app.
- **The app's tools hide what is private.** An agent sees "(hidden from
  agents)" in place of the smart plug password, the Home Assistant token, the
  phone page's link, the phone alerts' topic and the online co-op key. A saved
  password is only ever sent to the address you saved it for.
- **Chats stay on this PC.** The app keeps the last chat with each agent.
  **Agent and privacy** (the gear in the panel) has buttons to open that folder
  and to delete the chats. The agent's own program may keep its own history.

An agent is a program running as you. If you allow it to read files on this
PC, it can read what you can, so read its question before you press **Allow**.
You can check all of this: the app's code is public, and the panel's part is in
`core/agent_drivers.py` and `webui/tabs/agent_panel.py`.

The agent uses the app without asking each time. For anything else on the PC
(running a command, changing a file) it follows your own settings for that
agent, and the panel shows its questions with **Allow** and **Don't allow**
buttons. It starts in an empty folder of the app's own, not in your project.

**Tired of pressing Allow?** Tick **Always allow everything** in **Settings**
(the gear) > **AI agents**, or on the panel's **Agent and privacy** page, or
press it on one of those questions. Every agent in the panel can then run any
command and change any file on this PC without asking you, also after you
restart the app. It is off by default.

A line above the message box says so for as long as it is on, and **Ask me
again** in that line turns it off. Agents you use in their own window (Claude
Desktop, Cursor) have their own setting for this.

**Only in some folders?** Press **Always allow in a folder…** on a question, or
**Folders…** on the **Agent and privacy** page, and add the folder. Agents in
the panel can then read and change the files in it, and in the folders inside
it, without asking you. They still ask about anything else. The line above the
message box shows it, and **Folders…** there adds or removes one at any time.

- **Codex** also runs commands without asking. They can read other files on
  this PC, but can only change files in these folders.
- **On Windows**, Codex adds an entry to the folder's permissions for this. If
  Codex can't limit itself on your PC, the line says so and Codex still asks.
- **Claude Code and other agents** still ask before each command.
- If Codex is working when you add or remove a folder, the app stops it and
  tells it to go on with the new folders.
- Files and folders inside whose name starts with a dot (such as `.git`) are
  left out for Claude Code and other agents. They still ask about those.
- You can't add a whole drive, your user folder, or a folder that Windows, a
  program or the app itself uses.

**ChatGPT:** the ChatGPT app for Windows and Mac brings its agent, Codex,
along, and the panel uses that one. Open ChatGPT and sign in once, then pick
**Codex (ChatGPT)**. The older app, ChatGPT Classic, has no agent, so the
panel can't use it.

**Your agent is not in the list?** Press **Look again** after installing it. If
it still isn't there, press **Choose its folder…** and pick the folder the
agent is installed in. The app remembers it.

Claude Desktop can't run in the panel. Use **Connect an agent…** for it.

## A light show from an agent

**Write with AI…** on the Expression lights tab has **Copy the request for
the agent** once an agent is connected. Give it to the agent and it writes
the show in the app itself. There is nothing to paste back. Once you
have picked an agent in the panel, **Ask in the agent panel** sends the request there.

On Stern Spike 2 and Spike 3 the agent can also set the color of single
lights, frame by frame. The app keeps those as patterns under **Patterns**,
where you can edit them.

## What the agent gets

| Tool | What it does |
| --- | --- |
| `pad_status` | What is open: manufacturer, project folder, tabs, a job running, questions waiting, the last log lines |
| `pad_find_calls` | Finds the app's actions by words ("video replace", "scan") with their parameters and help |
| `pad_call` | Runs an action, like a click |
| `pad_answer` | Answers a question the app asks (Yes / No, OK, a file) |
| `pad_result` | Waits for a long action (an extract, a build) to finish |
| `pad_state`, `pad_search` | Reads what a tab shows, or finds rows in its list ("advance tank" on the Video tab) |
| `pad_help` | Searches PAD's guide and tips, so that the agent answers questions from them |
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
