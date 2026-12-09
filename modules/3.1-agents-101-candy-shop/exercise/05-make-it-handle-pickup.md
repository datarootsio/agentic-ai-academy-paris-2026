---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 5: Make it handle pickup

---

## Brief

Browsing is fun, but a shop needs an outcome.

Move the shopper from looking to booking a pickup.

---

## Ask yourself

- What has to be *true* before a pickup is valid — stock, dates, quantities?
- Who should check those — the model, or code?
- What is the cost of getting it wrong?

---

## The dangerous part

Confirming an order changes the world.

- Should a model ever be the thing that commits it?
- What is the model's job here, and where does the real decision and validation live?

---

## Done

The flow can reach a valid pickup outcome — safely, every time.
