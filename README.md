# Physics Concept Finder (PCAT)

An AI-powered web application designed to help undergraduate students engage more deeply with physics problems by clarifying **key concepts** involved, without providing direct solutions.

Developed by: Shivam Kamboj
Affiliation: UC Merced, Physics Department
Powered by: Google Gemini (`gemini-3.8-flash` primary, `gemini-2.5-pro` fallback) via the `google-genai` SDK

---

## 🎬 Demo & Self-Evaluation

- **60-second walkthrough video:** [`demo/pcat_demo.mp4`](demo/pcat_demo.mp4) (rendered directly from live PCAT outputs)
- **Automated 16-case evaluation report:** [`EVALUATION.md`](EVALUATION.md) — **16/16 (100%)** guardrail pass rate, **6.67 s** median latency, **1,680** avg tokens/problem (~$0.48 per 100-student section)

![PCAT Concept Cards Output](demo/pcat_cards_preview.png)

![PCAT Automated Evaluation Summary](demo/pcat_eval_summary.png)

---

## 🔍 Purpose

Traditional problem-solving tools tend to provide final answers, which may hinder conceptual understanding. This application instead mimics the guidance style of a **tutor**, offering:

- Relevant **physics concepts**
- Context on **why** each concept applies
- Helpful **modeling advice**
- Common **pitfalls** to avoid
- **Assessment** checks for units, convergence, and sense-making
- Optionally, a **simple analogy** to aid intuition

PCAT is not a chatbot. Students paste a problem statement; PCAT returns structured concept blocks. It does not hold a conversation and does not answer follow-up questions.

---

## 🎯 Core Features

- 💡 **Concept Extraction**
  Identifies and explains the concepts behind a submitted problem, broken into `Concept:` blocks.

- 📚 **Subject-Specific Prompts**
  Each subject has its own system prompt in `app/prompts/`. Selecting a subject in the UI selects the prompt.

- 🧠 **AI-Generated Analogies**
  Users can request a simple analogy to further understand the problem context.

- 🎙️ **Voice Input Support**
  Speech-to-text for problem submission via microphone, using the browser Web Speech API.

- 📎 **Optional Attachments**
  A PDF with selectable text, or an image of a figure. See the limits below.

- 🧭 **Non-solution-Oriented Design**
  Withholds equations, numeric answers, convergence orders, and stability thresholds, telling students how to measure those instead.

---

## 💻 Tech Stack

- **Frontend**: HTML, CSS, JavaScript (no framework, no build step)
- **Backend**: Flask (Python 3.11)
- **AI Integration**: Google Gemini via `google-genai`
- **PDF text extraction**: pdfplumber, with pypdf as fallback
- **Voice Recognition**: Web Speech API
- **Hosting**: Google App Engine Standard, access controlled by Identity-Aware Proxy (IAP)

---

## 📎 Attachment Behavior

| Submitted | Result |
| --- | --- |
| Text only | Analyzed normally |
| Text + PDF | PDF text is extracted and appended to the typed text |
| PDF only (selectable text) | PDF text is used as the problem |
| PDF only (scanned/image-only) | 422 — no text could be extracted; paste the text instead |
| Text + image | Image is sent to Gemini as figure context |
| Image only | 422 — type or paste the problem text as well |

Accepted extensions: `png`, `jpg`, `jpeg`, `gif`, `pdf`. SVG is deliberately excluded because it can carry scripts. Maximum request size is 10 MB, enforced both in `routes.py` and via `MAX_CONTENT_LENGTH`.

Uploads are written to a per-instance temporary directory and purged when the module loads. They are not durable storage. Note that on App Engine with more than one instance, a file saved by one instance is not visible to another, so an "Attached file" link may 404.

---

## 🧩 Adding a Subject

1. Create `app/prompts/<subject>.txt`.
2. Add a matching `<option value="<subject>">` to the `#subject_select` element in `app/templates/index.html`.

No Python changes are needed. `_allowed_subjects()` in `concept_extractor.py` derives the valid subject list from the files present in `app/prompts/`, which also prevents a crafted `subject` value from escaping that directory. An unrecognized subject falls back to `mechanics`.

Prompt files must preserve the exact section headings — `Concept:`, `Why it applies:`, `Modeling Advice:`, `Pitfalls:`, `Assess:` — because `renderConcepts()` in `script.js` matches on those strings to build the cards.

---

## Setup Instructions

1. Clone the repository:
   ```
   git clone git@github.com:shivam1kamboj/Physics-concept-development.git
   cd Physics-concept-development
   ```

2. Create a virtual environment on **Python 3.11** (matching `runtime` in `app.yaml`):
   ```
   python3.11 -m venv venv
   source venv/bin/activate
   ```

3. Install dependencies:
   ```
   pip install -r requirements.txt
   ```

4. Create your `.env` file:
   ```
   cp .env.example .env
   ```
   Then insert your actual Gemini API key. Keys are created in Google AI Studio or in the Cloud Console under APIs & Services → Credentials, and should be restricted to the Generative Language API.

5. Run the app:
   ```
   python run.py
   ```

### Deployment

`app.yaml` is gitignored because it carries the API key in `env_variables`, so it must exist locally before deploying:

```
gcloud app deploy
```

Keep `GEMINI_MODEL` identical in `.env` and `app.yaml`. Access is restricted through IAP; users authenticate with their Google accounts and no application-level login exists.

---

## ✅ Security Posture

The Information Security Office at UC Merced completed a white-box penetration test on 2025-07-25 (report dated 2025-08-01). Status of the six findings:

| Finding | Severity | Status |
| --- | --- | --- |
| 1. Missing authentication | High | Addressed — IAP fronts the deployed app |
| 2. Prompt injection | Low | Mitigated — every prompt file carries an injection guard instructing the model to ignore embedded instructions, including instructions inside attachments |
| 3. CSP not explicitly defined | Low | Addressed — explicit CSP set in `app/__init__.py` |
| 4. Lack of SSL | Low | Addressed — App Engine terminates TLS; HSTS sent on secure requests |
| 5. HTML injection | Moderate | Addressed — see below |
| 6. Self-reflected XSS | Moderate | Addressed — see below |

Findings 5 and 6 are handled on the output side, per report recommendation 3. `app/static/script.js` constructs every DOM node with `document.createElement` and assigns all text via `textContent`; there is no `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, or `eval` anywhere in the client. Strings assigned through `textContent` are never parsed as markup, so no injection sink exists. This is a stronger guarantee than filtering strings with DOMPurify.

**If a Markdown, MathJax, or KaTeX renderer is ever added, that guarantee is void** — an `innerHTML` sink appears, and DOMPurify must be introduced at the same time.

Input sanitization (`sanitize_input`) neutralizes tag-like sequences but deliberately does not strip `< > " ' /` wholesale, because doing so corrupted ordinary physics notation: `dy/dt = -y for t < 10` reached the model as `dydt = -y for t  10`.

Other notes:

- The Web Speech API transcribes student audio using a third-party service (Google, in Chrome). Voice input sends student speech off-campus and should be disclosed wherever the tool's privacy practices are described.
- CORS is disabled by default. The previous wildcard on `/extract_ai` allowed any origin to drive the Gemini-backed endpoint.
- `automatic_scaling.max_instances` in `app.yaml` bounds cost. App Engine defaults to 10 concurrent requests per instance, so raise it before a large discussion section.

---

## 🧪 Testing Notes

Run locally with `python run.py`. Regression checks worth repeating after prompt or model changes:

1. Paste `dy/dt = -y for t < 10 with y(0) = 1` with **Computational Physics** selected. Notation must survive intact, and the response must not walk through separation of variables.
2. Attach a text-based PDF with **Computational Physics** selected and confirm the advice is numerical rather than analytic, which verifies `subject` reaches the extractor on the upload path.
3. Request an analogy and confirm real text returns rather than the fallback message.

## Future Improvements

- Role-based instructor controls
- Data analytics for student engagement
- OCR for scanned PDFs and image-only submissions
- Feedback system to improve AI responses
- Move inline `style` attributes from `index.html` into `style.css` so `'unsafe-inline'` can be dropped from the CSP `style-src`

Feel free to open issues or contact the developer for collaboration or suggestions.

## License

Copyright (c) 2025-2026 Shivam Kamboj. Released under the [PolyForm Noncommercial License 1.0.0](LICENSE.md).

You may use, study, and modify PCAT for noncommercial purposes, including personal use, research, and teaching at educational institutions. Selling PCAT, offering it as a paid service, or any other commercial use is not permitted without a separate written license. For commercial licensing, contact the author.
