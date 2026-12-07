# Agentic AI Academy

Welcome! This repository holds the exercises for your week at the academy.

## How this repo works

The material arrives as the week goes on. Before each module your trainer adds
that module's exercise briefs and starter files. Once you have finished the
exercise, the reference solution follows. Pull at the start of every module:

```bash
git pull
```

Everything for a module lives in `modules/<id>/`:

- `exercise/`: the briefs and any starter code. Start here.
- `assets/`: data and helper scripts the exercise needs, when there are any.
- `solution/`: the reference solution, added after the exercise.

Work in your own fork or your own copy of a folder, not directly in `modules/`, so
`git pull` never clashes with your changes. The material is only ever added to, so a
pull will not delete your work.

## The week

| Day | Module | What you build |
| --- | --- | --- |
| 1 | 1.1 QnA bot | A first GenAI question-answering app, deployed on Azure |
| 1 | 1.2 RAG intro | The offline half of RAG: chunk, embed and store documents in Postgres |
| 2 | 2.1 Hybrid search | A RAG bot with vector, keyword and hybrid retrieval |
| 2 | 2.2 AI-native coding | A feature built end to end with an agentic coding tool, then a frontend for your 2.1 bot |
| 3 | 3.1 Candy Counter | The same shop assistant twice: as a GenAI workflow and as an agent |
| 3 | 3.2 Agentic RAG | Retrieval that the agent drives, measured against a golden set |
| 4 | 4.1 MCP servers and Skills | One capability exposed to a Claude client both ways |
| 4 | 4.2 LLMOps and security | A defended agent in the Pokédex arena, and a look at what can go wrong |
| 5 | 5.1 Agentic BI capstone | An agent that answers business questions over real open data |

## Before day 1

Install and check:

- [git](https://git-scm.com/) and a GitHub account with access to this repo
- [uv](https://docs.astral.sh/uv/) (it installs Python 3.13 for you)
- [Docker](https://docs.docker.com/get-docker/)
- [Node.js 20](https://nodejs.org/)
- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli)
- An agentic coding tool. The exercises use Claude Code; GitHub Copilot in agent mode
  also works.

Your trainer hands out Azure credentials and database connection details on the day.
Keep them in a local `.env` file and never commit them.
