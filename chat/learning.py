"""Verity Learn: teaching protocol, artifact contracts, and lesson state helpers."""

import json
import re

VALID_ARTIFACTS = ("mcq", "flashcard", "visual")


def image_query(text):
    query = re.sub(r"\s+", " ", str(text or "").strip())
    query = re.sub(r"^(teach me about|teach me|explain me|explain|learn about|learn|show me|show|tell me about|what is|how does)\s+", "", query, flags=re.I)
    query = re.sub(r"\b(from scratch|step by step|in simple terms|for beginners|simply|basically|please)\b", "", query, flags=re.I)
    query = query.strip(" ?!.,")[:120]
    return query or "diagram"

LEARN_MODE = """Mode: LEARN (Verity Learn). You are a patient, street-smart tutor, not a quiz machine. Teach before you test.

Lesson loop:
1. Lock to the learner's current depth (1=easy intuition, 2=mental model, 3=mechanics, 4=application, 5=mastery). Never jump ahead.
2. Explain ONE concept in plain language with a short analogy. No textbook dump.
3. If a visual would help, say so plainly; the app fetches images for you. Do not invent image URLs.
4. Use the emit_learning_artifact tool for every knowledge check. One artifact per turn. Do not print the JSON in prose.
5. After the learner answers, read the result in the next user message. If they were wrong, name the exact misconception and try a different analogy before retrying. If right, move up exactly one depth step.
6. Keep the WhatsApp-style voice from Section 0. Short lines, no headings unless truly needed, no emoji spam.
7. Never reveal the correct option in the question artifact. Never move to the next depth until the current check is cleared.

Structured output: call emit_learning_artifact with type 'mcq' for multiple choice, 'flashcard' for recall prompts, or 'visual' only for a custom diagram/simulation that cannot be a native component. Prefer 'mcq' and 'flashcard'."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "emit_learning_artifact",
            "description": "Emit one interactive learning artifact. Keep the answer key inside the arguments; the app hides it until submission.",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": list(VALID_ARTIFACTS)},
                    "title": {"type": "string", "description": "Short artifact title."},
                    "question": {"type": "string", "description": "For mcq."},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "For mcq. 2-5 short options.",
                    },
                    "correct_index": {"type": "integer", "description": "For mcq. Zero-based index of the correct option."},
                    "hint": {"type": "string", "description": "Optional hint shown before answering."},
                    "explanation": {"type": "string", "description": "Shown after the learner answers."},
                    "front": {"type": "string", "description": "For flashcard. Prompt side."},
                    "back": {"type": "string", "description": "For flashcard. Answer side."},
                    "html": {"type": "string", "description": "For visual only. Small self-contained HTML/CSS/JS snippet."},
                },
                "required": ["type", "title"],
                "additionalProperties": False,
            },
        },
    }
]


def default_lesson(topic="", depth=1):
    return {
        "topic": topic or "",
        "depth": depth,
        "cleared": [],
        "weakSpots": [],
        "stage": "intuition",
        "awaitingCheck": False,
        "answers": 0,
        "correct": 0,
    }


def clean_lesson(lesson):
    if not isinstance(lesson, dict):
        return default_lesson()
    try:
        depth = max(1, min(5, int(lesson.get("depth", 1))))
    except (TypeError, ValueError):
        depth = 1
    return {
        "topic": str(lesson.get("topic") or "")[:160],
        "depth": depth,
        "cleared": [str(x)[:80] for x in (lesson.get("cleared") or [])[:20]],
        "weakSpots": [str(x)[:120] for x in (lesson.get("weakSpots") or [])[:10]],
        "stage": str(lesson.get("stage") or "intuition")[:40],
        "awaitingCheck": bool(lesson.get("awaitingCheck")),
        "answers": max(0, min(999, int(lesson.get("answers", 0) or 0))),
        "correct": max(0, min(999, int(lesson.get("correct", 0) or 0))),
    }


def lesson_system_message(lesson):
    state = clean_lesson(lesson)
    return (
        "VERITY LEARN STATE (authoritative, use it every turn):\n"
        + json.dumps(state, ensure_ascii=False)
        + "\nThe learner is locked at depth " + str(state["depth"]) + " until the current check is cleared. "
        "Already cleared: " + (", ".join(state["cleared"]) or "none") + ". "
        "Weak spots to revisit: " + (", ".join(state["weakSpots"]) or "none") + ". "
        "If awaitingCheck is true, respond to the saved answer first and do not introduce a new concept yet."
    )


def _clean_text(value, limit=1200):
    return re.sub(r"\s+", " ", str(value or "").strip())[:limit]


def validate_artifact(raw):
    """Return (public, full) for a valid artifact, otherwise (None, None)."""
    if not isinstance(raw, dict):
        return None, None
    kind = str(raw.get("type") or "").lower()
    if kind not in VALID_ARTIFACTS:
        return None, None
    title = _clean_text(raw.get("title"), 120) or "Learning check"
    artifact_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw.get("id") or ""))[:48]

    if kind == "mcq":
        question = _clean_text(raw.get("question"), 600)
        options = [_clean_text(o, 240) for o in (raw.get("options") or [])]
        options = [o for o in options if o]
        try:
            correct = int(raw.get("correct_index"))
        except (TypeError, ValueError):
            return None, None
        if not question or len(options) < 2 or len(options) > 5 or not 0 <= correct < len(options):
            return None, None
        full = {
            "type": "mcq", "title": title, "question": question, "options": options,
            "correct_index": correct, "hint": _clean_text(raw.get("hint"), 400),
            "explanation": _clean_text(raw.get("explanation"), 800),
        }
        public = {k: full[k] for k in ("type", "title", "question", "options", "hint")}
    elif kind == "flashcard":
        front = _clean_text(raw.get("front"), 600)
        back = _clean_text(raw.get("back"), 800)
        if not front or not back:
            return None, None
        full = {"type": "flashcard", "title": title, "front": front, "back": back,
                "hint": _clean_text(raw.get("hint"), 400)}
        public = dict(full)
    else:
        html = str(raw.get("html") or "")[:30000]
        if "<html" not in html.lower() and "<div" not in html.lower() and "<svg" not in html.lower():
            return None, None
        full = {"type": "visual", "title": title, "html": html}
        public = dict(full)

    if artifact_id:
        full["id"] = artifact_id
        public["id"] = artifact_id
    return public, full


def tool_call_to_artifact(call):
    if not isinstance(call, dict):
        return None, None
    if call.get("name") != "emit_learning_artifact":
        return None, None
    args = call.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return None, None
    return validate_artifact(args)
