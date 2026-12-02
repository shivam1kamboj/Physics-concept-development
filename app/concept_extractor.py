import os
import logging
import re
import mimetypes
from pathlib import Path
from typing import Iterable, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError

load_dotenv()

# Only configure logging if nothing else has done so (avoid overriding gunicorn logging)
if not logging.getLogger().hasHandlers():
    logging.basicConfig(level=logging.INFO)

# ---------- Gemini client ----------
_API_KEY = os.getenv("GEMINI_API_KEY")
if not _API_KEY:
    logging.warning("GEMINI_API_KEY is not set; Gemini calls will fail.")
client = genai.Client(api_key=_API_KEY)

# ---------- Config ----------
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-pro")
DEFAULT_TEMPERATURE = float(os.getenv("GEMINI_TEMPERATURE", "0.0"))
THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "1024"))

ANALOGY_MODEL = os.getenv("GEMINI_ANALOGY_MODEL", DEFAULT_MODEL)
ANALOGY_TEMPERATURE = float(os.getenv("GEMINI_ANALOGY_TEMPERATURE", "0.7"))

# Raised from 5000. A typed problem plus a 4000-char PDF excerpt plus a pasted
# code snippet exceeds 5000 routinely, and truncation is silent and mid-problem.
MAX_INPUT_LEN = int(os.getenv("MAX_INPUT_LEN", "12000"))

SANITIZE_STRICT = os.getenv("SANITIZE_STRICT", "1") == "1"

# Setup prompts directory
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

# ---------- Input sanitization ----------
# Rationale (ISO penetration test, 2025-08-01):
#
# Findings 5 (HTML Injection) and 6 (Self-reflected XSS) are addressed on the
# OUTPUT side, per report recommendation 3. app/static/script.js builds every
# node with document.createElement and assigns every string via textContent;
# there is no innerHTML, outerHTML, insertAdjacentHTML, document.write, or eval
# anywhere in the client. Strings assigned via textContent are never parsed as
# markup, so no injection sink exists to filter.
#
# This function therefore only NARROWS tag-like input rather than stripping the
# character class < > " ' / wholesale. That strip corrupted ordinary physics
# notation -- "dy/dt = -y for t < 10" arrived at the model as
# "dydt = -y for t  10" -- which is unusable in a numerical methods course.
#
# If a Markdown or MathJax/KaTeX renderer is ever introduced, an innerHTML sink
# appears and DOMPurify must be added at that point.

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")

# Matches "<" only when it begins something tag-shaped: <img, </div, <!--, <?php.
# Leaves inequalities and derivatives untouched: "t < 10", "x <= 0", "dy/dt".
_TAG_LIKE = re.compile(r"<(?=/?[a-zA-Z!?])")


def sanitize_input(text: str) -> str:
    if not isinstance(text, str):
        text = str(text or "")

    text = _CONTROL_CHARS.sub("", text)

    if SANITIZE_STRICT:
        # Insert a space so the sequence can no longer open a tag, while the
        # surrounding physics or code remains readable to the model.
        text = _TAG_LIKE.sub("< ", text)

    text = text.strip()
    if len(text) > MAX_INPUT_LEN:
        text = text[:MAX_INPUT_LEN]
    return text


def _allowed_subjects() -> set:
    """Valid subjects are the .txt files present in prompts/.

    Deriving the allow-list from the directory means dropping in a new prompt
    file is enough to enable it, while an attacker-supplied value such as
    '../../../etc/passwd' cannot match a stem returned by glob(). Without this,
    `subject` flows straight into a filesystem path in get_system_prompt().
    """
    try:
        return {p.stem for p in PROMPTS_DIR.glob("*.txt")}
    except Exception as e:
        logging.error(f"Could not list prompts directory {PROMPTS_DIR}: {e}")
        return set()


def _join_context_tags(context_tags: Optional[Iterable[str]]) -> str:
    if not context_tags:
        return ""
    tags = ", ".join(sorted(set(str(t) for t in context_tags if t)))
    return f"\n\nContext tags: {tags}" if tags else ""


def get_system_prompt(subject: str, tags: set) -> str:
    """Dynamically loads the base prompt from the prompts folder."""
    subject = (subject or "").strip()

    if subject not in _allowed_subjects():
        logging.warning(f"Subject {subject!r} unavailable; falling back to mechanics.")
        subject = "mechanics"

    prompt_file = PROMPTS_DIR / f"{subject}.txt"

    if not prompt_file.exists():
        logging.warning(f"Prompt file {prompt_file} not found. Falling back to mechanics.txt")
        prompt_file = PROMPTS_DIR / "mechanics.txt"

    try:
        base_guidance = prompt_file.read_text(encoding="utf-8")
    except Exception as e:
        logging.error(f"Error reading prompt file: {e}")
        base_guidance = "You are a physics assistant. Guide the student without solving the problem."

    generic_graph_guidance = """
If a figure/graph is provided (image or PDF), infer the graph type from axis labels/units first, then apply relevant conventions:
- Axes & units: explicitly state what each axis represents.
- Slope ≈ rate of change. Area under the curve ≈ integral.
- x–t: slope = velocity; curvature = acceleration sign.
- v–t: slope = acceleration; signed area = displacement.
- F–x: area under curve = work.
Do not hallucinate unreadable labels. Do not produce numeric results from the figure.
"""

    system_prompt = base_guidance
    if {"image-upload", "pdf-upload", "figure-provided"}.intersection(tags):
        system_prompt += f"\n\n{generic_graph_guidance}"

    return system_prompt


def extract_concepts_with_ai(
    problem_text: str,
    context_tags: Optional[Iterable[str]] = None,
    image_path: Optional[str] = None,
    model: Optional[str] = None,
    subject: str = "mechanics"  # New argument to handle dynamic subjects
) -> str:
    problem_text = sanitize_input(problem_text)
    tags = set(str(t).lower() for t in (context_tags or []) if t)

    system_prompt = get_system_prompt(subject, tags)
    system_prompt += _join_context_tags(tags)

    try:
        contents = []

        if image_path:
            mime_type, _ = mimetypes.guess_type(image_path)
            with open(image_path, "rb") as f:
                contents.append(
                    types.Part.from_bytes(
                        data=f.read(),
                        mime_type=mime_type or "image/jpeg",
                    )
                )

        safe_text = problem_text or "Use the attached figure and describe the physics it represents."
        contents.append(safe_text)

        primary_model = model or DEFAULT_MODEL
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=DEFAULT_TEMPERATURE,
            # Token budget for internal reasoning, not a quality tier.
            thinking_config=types.ThinkingConfig(thinking_budget=THINKING_BUDGET),
        )

        try:
            response = client.models.generate_content(
                model=primary_model,
                contents=contents,
                config=config,
            )
            return response.text or ""
        except APIError as api_err:
            if getattr(api_err, "code", None) in {429, 503} and primary_model != FALLBACK_MODEL:
                logging.warning(
                    f"Primary model {primary_model} encountered {api_err.code}; attempting fallback to {FALLBACK_MODEL}."
                )
                try:
                    fallback_response = client.models.generate_content(
                        model=FALLBACK_MODEL,
                        contents=contents,
                        config=config,
                    )
                    return fallback_response.text or ""
                except Exception as fb_err:
                    logging.error(f"Fallback model {FALLBACK_MODEL} also failed: {fb_err}")
                    raise api_err
            raise
    except Exception as e:
        logging.error(f"AI extraction failed: {e}")
        raise


def extract_analogy_from_ai(problem: str, model: Optional[str] = None) -> str:
    problem = sanitize_input(problem)

    system_prompt = (
        "You are a helpful physics tutor who explains concepts through analogies.\n"
        "You must NOT solve the problem or provide formulas or step-by-step calculations."
    )
    user_prompt = (
        "Create a short analogy for the following problem to make it easier to understand. "
        "Make it vivid, intuitive, and suitable for an undergraduate student. "
        "Do not solve the problem, do not give formulas, and do not perform any calculations.\n\n"
        f"Problem: {problem}\n\n"
        "Respond with only the analogy in 2–3 sentences."
    )

    primary_model = model or ANALOGY_MODEL
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=ANALOGY_TEMPERATURE,
        # Reasoning tokens count against max_output_tokens. At 150 with
        # thinking enabled the budget was consumed before any visible
        # text was produced, so response.text came back empty and the
        # user saw the generic failure string. Thinking is unnecessary
        # for a two-sentence analogy.
        thinking_config=types.ThinkingConfig(thinking_budget=0),
        max_output_tokens=800,
    )

    try:
        try:
            response = client.models.generate_content(
                model=primary_model,
                contents=user_prompt,
                config=config,
            )
        except APIError as api_err:
            if getattr(api_err, "code", None) in {429, 503} and primary_model != FALLBACK_MODEL:
                logging.warning(
                    f"Primary analogy model {primary_model} encountered {api_err.code}; attempting fallback to {FALLBACK_MODEL}."
                )
                response = client.models.generate_content(
                    model=FALLBACK_MODEL,
                    contents=user_prompt,
                    config=config,
                )
            else:
                raise
        return response.text.strip() if response.text else "Sorry, I couldn't generate an analogy at the moment."
    except Exception as e:
        logging.error(f"Gemini analogy generation failed: {e}")
        return "Sorry, something went wrong while generating the analogy."