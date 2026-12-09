---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 3: Two ways to find a candy

---

## Brief

In Step 1 you named the ceiling.

Now build two *different* searches and see which one fixes what.

Keep them separate for now.

---

## The meaning arm

A shopper types "minty and chewy for fresh breath."

None of those words may be on the product.

- How can *meaning* be compared as numbers?
- What has to happen to the query before it can meet the stored vectors?
- What in the database makes that comparison fast across 226k rows?

---

## The words arm

A shopper types an exact brand. Or a barcode.

- Which arm nails that — meaning, or letters?
- Once you have embeddings, why keep a keyword arm at all?
- What does the database need *prepared* to rank raw text well, instead of scanning every row?

---

## The tradeoff

Take your Step 1 query list.

- For each query, which arm would you trust?
- Where does meaning help and words mislead?
- Where do words win and meaning drift?

---

## Done

Each arm returns sensible results for the query type it owns.

You can predict, before running, which arm will win a given query.
