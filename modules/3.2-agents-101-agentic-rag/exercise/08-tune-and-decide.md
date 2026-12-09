---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 8: Tune and decide

---

## Brief

You now have a dial board, and two ways to watch it:

- the traces from Step 6
- the benchmark from Step 7

---

## The dials

- how much each arm counts
- the fusion constant
- how wide a net you rerank
- rerank on, or off

Which dial moves quality the most? Which buys quality at the worst latency or cost?

---

## Read the evidence

Change one dial. Re-run the benchmark. Open a trace.

- Did quality move where you expected?
- Did latency?
- Did a "fix" for hard queries quietly hurt the easy ones?

---

## The real question

- Where is "good enough" for a candy shop?
- Would your answer change for a pharmacy? A legal search?
- When is plain keyword search the right call?
- When is the reranker not worth it?

---

## Output

- recommended settings
- a short note on the tradeoffs you chose, and why

---

## Done

You can defend every dial's setting with either a trace or a benchmark number.

You can say out loud when *not* to reach for any of this.
