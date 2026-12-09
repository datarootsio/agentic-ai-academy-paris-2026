---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 2: Connect the real shelf

---

## Brief

The curated catalog was training wheels.

The real shelf is ~226k candies, already embedded and indexed in a vector database.

Point the agent at it.

---

## The seam

Your tools, cart, and booking all call one thing to find candy.

- If the data moves from a file to a database, how much of the agent should *know*?
- Where is the thinnest seam to cut, so only the search implementation changes?
- What would have to stay identical for the tools to not notice the swap?

---

## Reality check

The real rows have names, brands, categories, allergens.

They do **not** have price, stock, or pickup availability.

- Where should those values come from?
- How do you keep the number a shopper sees identical across search, cart, and checkout — every time?

---

## Keep control

- a product's price and stock should not change between two glances
- the cart total must match what booking validates against
- the agent's contract with its tools should not move

---

## Done

Same chat. Same flow. The real catalog underneath.

The agent never noticed the shelf was swapped.
