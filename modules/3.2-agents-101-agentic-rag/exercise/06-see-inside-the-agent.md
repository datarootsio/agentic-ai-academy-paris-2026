---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 6: See inside the agent

---

## Brief

Your pipeline now has many steps:

- embed, fuse, rerank, reason, answer.

When the wrong candy shows up, which step is to blame?

---

## Probe

Right now, after a bad result, can you tell whether the embedding, the fusion, the reranker, or the model picked it?

- What would you need to capture at each step to answer "why this result?" without re-running and guessing?
- Where does that record need to live so you can look at it later?

---

## Stitch it together

One shopper. Many turns. Many tool calls inside each turn.

- How do you tie every step of one conversation into a single thread you can open and read top to bottom?
- What links a tool call back to the message that caused it?

---

## What to record

Inputs, outputs, the query, the candidates, the scores, token cost, latency.

- What is worth keeping?
- What is just noise?

---

## Done

You can open one trace and follow a single question from message to answer — step by step, without guessing.
