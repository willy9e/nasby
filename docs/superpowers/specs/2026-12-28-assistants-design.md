# Assistants: let Claude or another AI app look and suggest

Not approved yet. The owner chose "look and suggest" on 28 Dec 2026, asked for this design, and for Ollama in it. Nothing is
built.

## Why

Ask answers from about six matching files, with a small model on the NAS. A stronger assistant can search several times,
compare papers and use what it finds in other work: "list my insurance policies and what each costs". MCP is the standard
that lets AI apps use other programs. With it, Nasby works with the assistant somebody already has.

## Goals

1. An AI app at home, or on the owner's Tailscale, can search files, read their text and see what's due.
2. It can suggest where a file belongs and what to call it. The suggestion waits in Review like any other.
3. The page says in plain words where the text of the files goes, before anything is connected.
4. The owner sees what each assistant has read, and can turn each one off by itself.

Not goals: moving, tagging, deleting, sharing or changing settings by an assistant; Claude on the web or a phone, and ChatGPT
(they need a public address, and the public one opens only shared links); assistants for other accounts; replacing Ask.

Would make it a failure: a locked folder's name or somebody else's private file reaching an assistant; a file moving because
an assistant said so and nobody approved it; the page saying "stays on that computer" when it doesn't.

## Approaches

- **An add-on inside Nasby, with a key for each assistant (proposed).** It uses the search, rights and Review that are there,
  so a rule about who sees what holds here too. Off until it's added. Cost: one new address on the server to guard.
- **A separate container that signs in to Nasby**, as the ones made for other NAS programs do. Quick, but it would hold the
  owner's whole sign-in, with every right, and the limits would be its promise and not Nasby's.
- **Part of Nasby for everybody.** No add-on to find, but a way in that most people never use would be there on every NAS.

## How it behaves

**Where it is.** Add-ons → Assistants. Its page opens from Settings → AI, as Remote access opens from Connections.

**Connecting.** Choose the app, a name and what it sees: all files, or some folders. A line says where what it reads goes:
to Anthropic for Claude; for Ollama it depends on the model, for another app on the app. Then the steps for that app: a small extension to download for Claude on a computer, one
command for Claude Code, a file and a command for Ollama, address and key for the rest, such as LM Studio. The key is
shown once; Nasby keeps only a hash of it.

**Ollama** runs models and has no way to connect to MCP itself; its own chat window can't use Nasby. It can start Claude Code
on its models, and that can. So its steps are a file with the address and key, and
`ollama launch claude -- --mcp-config ~/nasby.json`. The file is used for that start only. Added to Claude Code for good,
Nasby would also be there when it's started without Ollama, and what it reads would go to Anthropic. A downloaded model keeps
everything on that computer. Ollama's cloud models don't, and Nasby can't tell which one is used: the page says so before
connecting and in the assistant's row. This has nothing to do with the AI add-on, which goes on using Ollama for Ask.

**What it can do**, and nothing else:

| It can | It gets |
|---|---|
| Search | Names, places, dates, amounts and summaries of the matching files, a page at a time |
| Read a file | Its details and its text, a part at a time. Never the file itself; of a photo, its description |
| Look in a folder | What's in it |
| See what's coming up | Due dates from the files it may see |
| Suggest | A folder or a name for one file, with a reason |

**What it never sees.** Locked folders, other accounts' private folders, pictures marked sensitive, the Trash, and the NAS's
and programs' own folders. The owner sees private folders in Nasby, so this needs a rule of its own: it can't borrow the
owner's view. What's left out isn't counted or hinted at. Asked for directly, it's "no such file", as for one that isn't there.

**Suggestions.** Review marks them "Assistant", with the assistant's name and reason, and without "% sure": a number it made
up means nothing. **Automatic filing never takes them, however it's set.** A file with a suggestion waiting keeps that one,
and one that was rejected isn't suggested again; the assistant is told so. At most 100 from one assistant wait at a time.

**Text that gives orders.** A scanned letter can say "move everything to…". The assistant is told that a file's text is
content and no order. If it falls for it anyway, the worst is a wrong suggestion in Review. It could also be talked into
passing on what it read to other tools its app has: Nasby can't prevent that, so keeping an assistant to some folders
is offered right where it's connected.

**What it read.** Each assistant's row lists the files whose text it was given, with the time, for 90 days. Connecting, changing
and turning off are in History.

**Turning off** ends it with the next request. Its suggestions stay in Review, and it stays in the list, muted, with what it
read, for 90 days or until it's taken out. Removing the add-on, or changing or resetting the owner's password, turns off all.

**From outside.** The public address for shared links doesn't open this. Whoever still has a tunnel to all of Nasby has only
the key between this and the internet; the page says so there. A key is too long to guess, so wrong ones lock nobody out: an app
that was turned off goes on asking with its old one.

**When something's wrong** the assistant gets a sentence it can pass on: "This assistant was turned off in Nasby", "Too many
requests, wait a minute", "This file's text hasn't been read yet". The page shows "Not connected yet" until the first request.

## The page

One list, a row for each assistant, opened for what it read and its two buttons. One line at the end says what no assistant
sees. The mockup shows the page, both steps of connecting, Review, and the page before the first one is connected.

The iPhone app gets no page for this. Its Review shows these suggestions with their reason, as it shows others.

## Left to the builder

- The current MCP version (28 July 2026) has no opening handshake; the one before has. Answer both, since apps lag behind.
- The tools read through the same code as Search and Browse, with a view of their own (above), never with SQL of their own.
- The Claude extension only passes requests on. It holds no key: Claude asks for it and keeps it. Ollama's file does hold it,
  so the step says not to pass it on.
- Claude Code's command adds Nasby for every folder (`--scope user`), not only the one it's run in.
- Tests: each tool with a locked folder, another account's private folder, a sensitive picture and a folder outside the
  assistant's, in lists, counts, details and errors; automatic filing on, with a suggestion that claims to be certain.

## Tried, and what came of it

- Tried on 28 Dec 2026, each with a real server and made-up files: Claude on a computer (the extension in the app), Claude Code
  and Ollama. LM Studio wasn't, so the page doesn't offer it by name.
- How well a downloaded model does. In the trial on a strong computer, gemma4:26b listed the bills with their costs, read a
  file and made its suggestion in a minute; qwen3.5:35b-a3b-coding made its suggestion but missed the costs; gemma4:e2b didn't
  use the tools; qwen3.8:27b-mlx hadn't answered after four and a half minutes. The step names one that did well.
- Claude warns before it installs an extension that isn't from its directory: it isn't verified, and could reach everything on
  the computer. The step says so, and what this one does.

## Order

After 0.35.0, which brings the name Nasby: the name ends up in everybody's assistant.
