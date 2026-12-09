---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 7: Prove it's better

---

## Brief

You believe hybrid + rerank beats plain keyword search.

Convince a skeptic with numbers, not vibes.

---

## Ground truth

- What is the "right answer" for a query?
- Where does a trustworthy answer key come from, and who decides what belongs in it?
- How many queries do you need, and how varied?

---

## How to score

- Is it enough that the right candy is *somewhere* in the top results? Or does its *position* matter?
- How would you score "found it" differently from "found it first"?
- Which numbers capture each idea?

---

## A fairer judge

226k rows. Noisy names, near-duplicates, several languages.

- Matching on exact product codes is brutal here. Why?
- What could grade "is this a good match?" more like a human would?
- What new risk does that kind of judge introduce, and how would you keep it honest?

---

## Spread the difficulty

Mix easy queries with very hard ones: allergen filters, weekday availability, other languages.

- Why include both?
- What does splitting the score *by difficulty* reveal that one average hides?

---

## The bake-off

Same queries. Three configs:

- keyword only
- hybrid
- hybrid + rerank

---

## Done

A table — recall, rank quality, latency — across the three configs.

A recommendation you can defend.
