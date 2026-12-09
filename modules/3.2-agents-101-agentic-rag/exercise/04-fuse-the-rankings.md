---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 4: Fuse the two rankings

---

## Brief

Two arms. Two ranked lists.

The shopper sees one list.

How do you merge them?

---

## The problem

A meaning-distance and a text-rank are not on the same scale.

- If you cannot trust the raw numbers against each other, what *can* you trust about each list?
- What if you ranked by a candidate's *position* in each list instead of its score?
- What happens to an item that ranks high in both?

---

## The knobs

- Should both arms count equally? Your Step 1 notes hint which to weight more.
- A small constant can soften how much the top rank dominates the next. What happens as you make it bigger? Smaller?
- A candidate found by only one arm — should it still survive?

---

## Test it

Re-run your hardest Step 1 queries against the fused list.

- Does it beat either arm alone?
- Did anything get worse? Why?

---

## Done

One ranked list, better than its parts.

You can explain why a given candy landed where it did.
