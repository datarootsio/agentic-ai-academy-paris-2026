---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 5: Let a model be the judge

---

## Brief

Fusion blends two cheap signals.

It still cannot read a query the way a person can.

What if something *did*?

---

## The funnel

A model could reorder candidates by what the shopper actually meant.

- Would you hand it your top 5, or a wider net? Why pull more than you'll show?
- How many candidates is worth the extra latency and tokens?
- What does the model see about each candidate to make a fair call?

---

## What the judge returns

Imagine it scores each candidate and gives a reason.

- Why ask for a reason at all?
- What does that reason buy you two steps from now, when you are debugging a bad result?

---

## When it fails

The reranker is one more call to a model over the network.

- What should the shopper see if it times out or returns nonsense?
- Should one flaky call ever break search?
- What is the safe thing to fall back to?

---

## Done

Intent-heavy queries look cleaner at the top.

Search still works when the reranker does not.
