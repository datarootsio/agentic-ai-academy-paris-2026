---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# MCPs & Skills

## Agents 102 · Debrief

---

<!-- _class: section -->

# Two doors, one room

## You opened the shelf — now, named

---

## The two doors, named

You all exposed the *same* search. Some of you built a process. Some shared files.

Here they are, named:

- an **MCP server** — a process (or URL) your client *connects to*
- an **Agent Skill** — files your client *reads*

Both worked. They are not the same tool — and they fail differently.

---

## Tell them apart

- One is a *process* you run; the other is *files* you share. Which was which?
- Which travels better to a teammate who isn't on your machine?
- Which one is your client already good at, today?

---

## Same search, two doors

![w:1000](../assets/architecture.svg)

Both doors run the *same* retrieval against the *same* Postgres `chunks` corpus.
Neither ships a model of its own; each holds the credentials and does the search
itself.

---

## The honest comparison

|                | MCP server | Agent Skill |
|----------------|------------|-------------|
| You ship       | a process / URL | files |
| Lives          | hosted, versioned by you | on the client's disk |
| Loads          | tool defs, up front | description first, body on demand |
| Needs          | a client that speaks MCP | a place to run code |
| Travels by     | adding a URL | copying a folder |
| Credentials    | stay with you (the host) | go to whoever runs the files |

---

## Different failure modes

- An **MCP server** is **always-on context**: its tool defs are in the prompt
  before you type a word. Ten servers, and the room is half-full already.
- An **Agent Skill** is **progressive**: cheap until used — but it leans on code
  execution, so Claude Desktop can't run it.

Which failure would *you* rather debug?

---

## The deploy asymmetry

![w:1100](../assets/deploy-asymmetry.svg)

An **MCP server** travels as a *URL they add* and keeps the Postgres (and Azure)
credentials on your side; an **Agent Skill** travels as *files they copy* — but
they need somewhere to run it, and the credentials too.

---

## So, when?

- Many clients, you control the version, want it remote → **MCP server**.
- Quick, local, code execution available, want it cheap until used → **Agent
  Skill**.
- Need it in Claude Desktop with no code execution → **MCP server** — the skill
  has nowhere to run.

---

## Whole-agent seed

You exposed a *tool* — `search_books`. You could have exposed the *whole agent* —
`ask_rag_bot`, reachable as one call that reasons for the caller.

That's the **agent-to-agent / nested-agent** idea: agents calling agents. A seed
for later — not today's rabbit hole.

---

<!-- _class: lead -->

# Two doors. One database.

Pick well — and know what each one costs you.
