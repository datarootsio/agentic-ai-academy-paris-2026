---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# From laptop to launch day

## Design an assistant that survives production

---

<!-- _class: section -->

# Part 3 · Design exercise

## Groups of five · 20 minutes · a 30-second pitch

---

## Brief

A regional media company wants an assistant on its website and in its mobile app.
Readers ask questions in plain language. The assistant answers from the newsroom's
archive and from live data feeds.

You are the architects, and **Azure** is the platform.

---

## The client, in numbers

| | |
|---|---|
| **Readers** | About 50,000 a day, on the website and in the mobile app |
| **Sources** | 20 years of articles, plus live feeds for traffic, weather and local events |
| **Peaks** | The morning commute, and whenever news breaks |
| **Budget** | A fixed yearly budget for models and cloud |
| **Expectations** | An answer starts to appear within a few seconds |

---

## What you deliver

1. **One architecture diagram.** Trace one question from the reader's tap to the
   answer on screen. Draw every box it passes and say what each box stores or does.
2. **Your choices, named.** Use any building block from today, and say why.
3. **A 30-second pitch.** One diagram, and one trade-off you made on purpose.

---

## Questions to answer in your design

* How do apps reach the models? Is there a gateway, and what does it do?
* Is there a cache? What exactly goes in it, and for how long?
* Which data stores do you use, and for what kind of work?
* What does the reader see while the answer is on its way?
* What will the assistant refuse to answer, and how does it say no?
* What does the reader see when a model or a live feed is down?
* *Bonus:* a reader's phone switches from Wi-Fi to 4G mid-conversation, and the next
  question lands on another server. Does the assistant still remember the conversation?

---

## Tips

> Ask the trainer questions about the client. Some answers may change your design.

> A design you can defend beats a design with every box on the slide.

---

<!-- _class: lead -->

# Time to pitch

30 seconds per group. Then we find out what the brief did not tell you.
