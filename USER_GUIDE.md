# Chat User Guide — Enterprise Knowledge Hub

> **Who is this for?** Anyone who wants to **ask questions and get answers** from the company knowledge base. You do **not** need any technical background, and you do **not** need to log in. This guide walks you through every part of the chat screen.

> **What is this product?** A private, local technical-support chatbot for your organization's documents. You type a question in plain English — and optionally attach a screenshot — and it answers using your approved internal documents, **with sources** so you can trust it. Everything stays inside your organization; nothing is sent to the public internet.

---

## 1. Before you start

- The system must already be **running** (an administrator handles this — see the [Deployment Guide](DEPLOYMENT_GUIDE.md)).
- There is **no login and no account**. Anyone who can open the page can use it.
- You open the chatbot in a web browser. The address is usually:

  ```
  http://localhost:8501
  ```

  (Your administrator will tell you the exact address if it is different.)

> If the chatbot keeps replying *"I could not find this information in the enterprise knowledge base,"* the relevant documents may simply not be loaded yet. Ask whoever manages the knowledge to add and ingest that source (see the [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md)).

---

## 2. Your journey at a glance

```mermaid
flowchart TD
    A[Open the app in your browser] --> C[Type your question]
    C --> D[Optionally attach or paste a screenshot]
    D --> E[Send]
    E --> F[Read the answer + citations + confidence]
    F --> C
```

The app is a single chat window. There is no Home, Search, Documents, Admin, or Audit page — just the conversation.

---

## 3. Opening the chat

1. Go to `http://localhost:8501` in your browser.
2. The app opens directly into the chat window — there is nothing to click or configure.

That's it — you're ready to ask. (If your administrator runs the backend on a non-default address, they set the `API_BASE_URL` environment variable before launching; you don't need to do anything.)

---

## 4. Asking a question

1. Type your question in the **"Ask anything…"** box at the bottom and press **Enter**.
2. Your message appears in the conversation, and the assistant replies just below it.

The assistant tailors the **shape** of its answer to what you asked:

- **A problem, error, or "how do I…" question** → you get a **numbered, step-by-step procedure**, grouped under short headings, with commands shown in code blocks. Great for fixing things.
- **An informational question** ("what is…", "where is…") → you get a **short, direct answer** (a paragraph or a few bullets), without invented steps.

> The exact tone and format of answers can be adjusted by your administrator, so the wording may look a little different from these examples. The assistant still only answers from your approved documents.

**Tips for better answers**

- Be specific. "How do I reset the PASOTI service after a failed deploy?" beats "fix service".
- Include the exact error text or product name when you have it.
- Ask one thing at a time; follow-up questions work well (see §7).

---

## 5. Attaching a screenshot (optional)

The chatbot can also look at an image — for example a screenshot of an error dialog.

1. Add the image in either way:
   - Click the **+ (attach)** button inside the chat box and choose a file (or drag-and-drop one). Accepted types: **PNG, JPG, JPEG, BMP, WEBP**; or
   - Copy a screenshot to your clipboard, then click **📋 Paste screenshot** above the chat box.
2. Type your question (e.g. "What does this error mean and how do I fix it?").
3. Press **Enter**.

The image is sent **only to your local backend and the local vision model** — it never leaves your environment. Large images are automatically shrunk before sending, which is normal.

---

## 6. Reading the answer

Each assistant reply can include three things:

- **The answer** — written from your documents only.
- **Citations** — click the **"Citations (N)"** expander to see the exact sources behind the answer: document title, source location, page number, section, and a relevance score. Use these to verify or read more.
- **Confidence** — a small caption like *"Confidence: 0.87"*. Higher means the supporting evidence was a strong match. Treat low confidence as "double-check with the cited source."

**The "could not find" message.** If the knowledge base has no supporting evidence, the assistant replies exactly:

> I could not find this information in the enterprise knowledge base.

This is intentional — the chatbot will **not** guess or use outside knowledge. If you expected an answer, the source may not be ingested yet; ask your knowledge administrator.

---

## 7. Having a conversation (follow-up questions)

The chat remembers the recent back-and-forth, so you can ask follow-ups naturally:

> **You:** How do I restart the indexing service?
> **Assistant:** *(numbered steps)*
> **You:** What if step 3 fails?

The most recent turns are kept as context for each new message. To start a clean topic with no carry-over, simply refresh the page.

---

## 8. Frequently asked questions

**Do I need to log in or have an account?**
No. The chatbot is anonymous — anyone who can open the page can use it.

**Can it really read my screenshot?**
Yes. Attach a PNG/JPG and ask about it; a local vision model interprets the image alongside your words.

**Is my question or image sent to the cloud?**
No. Everything runs on local servers in your environment. Nothing is sent to the public internet.

**Why did it say it couldn't find the answer?**
Because no ingested document supported an answer. The chatbot never makes things up. The source may not be loaded yet — ask whoever manages the knowledge.

**Why does an answer look incomplete or slightly off?**
Answers are only as good as the ingested documents and how well your question matches them. Check the **Citations** to see what it used, and try rephrasing with more specific terms. (An administrator can also adjust the assistant's answer style and detail level — see the [Admin Guide](ADMIN_GUIDE.md) §8.3.)

**Why was the very first answer slow?**
The first question after the system has been idle takes a little longer while the local AI model loads into memory. Follow-up questions are much faster. If responses are consistently slow, let your administrator know (they can tune this — see the [Admin Guide](ADMIN_GUIDE.md) §8.5).

**It said "Ollama rejected the request" after I attached an image — what now?**
The image could not be read (it may be corrupt, empty, or an unusual format). Re-take the screenshot and attach it as a normal PNG or JPG, then ask again.

**Can I trust the answer?**
Use the citations. Every claim should trace back to a cited source you can open and read.

---

## 9. Where to go next

- Manage what the chatbot knows: [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md).
- Full reference (features, settings, FAQ, glossary): [Help Guide](HELP_GUIDE.md).
- Install or run the system: [Deployment Guide](DEPLOYMENT_GUIDE.md).
