#!/usr/bin/env python3
"""Small offline-first RF lab assistant. Requires Python 3.7 or newer."""

import argparse
import json
import math
import os
import re
import sys
from http.client import HTTPException
from pathlib import Path
from urllib import error, parse, request


NOTES_PATH = Path(__file__).with_name("rf_notes.json")
MODEL_CONFIG = {
    "board": ("RF_LAB_BOARD_", "smollm2", 60, 32),
    "mac": ("RF_LAB_MAC_", "rf-lab-mac", 15, 256),
    "gpu": ("RF_LAB_", "Qwen/Qwen2.5-1.5B-Instruct", 6, 256),
}
ABSTENTION = "INSUFFICIENT_EVIDENCE"
MIN_BOARD_TERMS = 2
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
MEASUREMENT = re.compile(
    r"\b(?P<kind>s11(?: log)?(?: magnitude)?|return loss)"
    r"(?:\s+(?:reading|measurement|value|in db))?\s*"
    r"(?:(?:is|of|at|reads|equals)\s+|[:=]\s*)?"
    rf"(?P<value>{NUMBER})\s*dB\b",
    re.IGNORECASE,
)
REVERSE_MEASUREMENT = re.compile(
    rf"(?<![\w.])(?P<value>{NUMBER})\s*dB\s+(?P<kind>s11|return loss)\b",
    re.IGNORECASE,
)
DB_VALUE = re.compile(rf"(?<![\w.]){NUMBER}\s*dB\b", re.IGNORECASE)
CALC_INTENT = re.compile(
    r"\b(?:reflect(?:ed|s)?|reflection coefficient|vswr|standing wave ratio|convert|"
    r"calculate|compute|equates?|equivalent)\b|\bwhat(?:['’]s| is) (?:the )?(?:return loss|s11)\b",
    re.IGNORECASE,
)
EXPLANATION_INTENT = re.compile(r"\b(?:why|causes?|shift(?:s|ed)?|design)\b", re.IGNORECASE)


class ModelError(Exception):
    pass


class NoRedirects(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def reflection_from_s11(s11_db):
    if not math.isfinite(s11_db) or s11_db > 0:
        raise ValueError("passive S11 log magnitude must be finite and at or below 0 dB")
    exponent = s11_db * (math.log(10) / 20)
    magnitude = math.exp(exponent)
    reflected_percent = 100 * math.exp(2 * exponent)
    denominator = -math.expm1(exponent)
    vswr = (1 + magnitude) / denominator if denominator else math.inf
    return magnitude, reflected_percent, abs(s11_db), vswr


def parse_db(value):
    return float(value.replace("−", "-"))


def calculation_in(question):
    question = question.replace("−", "-")
    if not CALC_INTENT.search(question) or EXPLANATION_INTENT.search(question):
        return None
    if len(DB_VALUE.findall(question)) != 1:
        return None
    match = MEASUREMENT.search(question) or REVERSE_MEASUREMENT.search(question)
    if match is None:
        return None
    kind = "s11" if match["kind"].lower().startswith("s11") else "return_loss"
    return kind, parse_db(match["value"])


def calculate(kind, value):
    if kind == "return_loss" and (not math.isfinite(value) or value < 0):
        raise ValueError("return loss must be finite and at or above 0 dB")
    s11_db = value if kind == "s11" else -value
    magnitude, reflected, return_loss, vswr = reflection_from_s11(s11_db)
    s11_db = 0 if s11_db == 0 else s11_db
    vswr_label = "infinite" if math.isinf(vswr) else f"{vswr:.6g}:1"
    print(f"S11 log magnitude: {s11_db:.6g} dB")
    print(f"Reflection coefficient magnitude: {magnitude:.6g}")
    print(f"Reflected incident power: {reflected:.6g}%")
    print(f"Return loss: {return_loss:.6g} dB")
    print(f"VSWR: {vswr_label}")


def lookup_notes(question, notes):
    normalized = " ".join(re.findall(r"[a-z0-9]+", question.lower()))
    padded = f" {normalized} "
    direct = []
    related = []
    for note in notes:
        if any(re.search(pattern, normalized) for pattern in note["answer_patterns"]):
            direct.append(note)
        score = sum(f" {term} " in padded for term in note["terms"])
        if score:
            related.append((score, note))
    related.sort(key=lambda item: item[0], reverse=True)
    # A single shared term (for example "vswr" in a noise-figure question) is weak evidence:
    # Qwen3.5-0.8B answered such questions confidently and wrongly instead of abstaining.
    strong = [note for score, note in related if score >= MIN_BOARD_TERMS]
    return direct, [note for _, note in related[:2]], strong[:2]


def show_notes(notes):
    for index, note in enumerate(notes):
        if index:
            print()
        print(f"[{note['id']}] {note['title']}")
        print(note["text"])
        print(f"Source: {note['source']}")


def ask_model(base, model, question, notes, timeout, api_key, max_tokens, on_board):
    url = parse.urlsplit(base)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or url.path.rstrip("/") != "/v1"
    ):
        raise ModelError("use an HTTP(S) base URL ending in /v1")
    if on_board and url.hostname not in ("127.0.0.1", "::1"):
        raise ModelError("the board model requires a loopback IP address")

    if on_board:
        instructions = (
            "Using only the RF notes below, answer in one short sentence. Preserve "
            f"values and units. If the notes do not answer, reply {ABSTENTION}."
        )
    else:
        instructions = (
            "You are an RF bench assistant. Give a concise, technically grounded answer. "
            "Distinguish measurements from hypotheses, suggest a test when useful, and "
            "cite supplied notes by [id] only when they support your claim. "
            f"If you cannot answer reliably, reply {ABSTENTION}."
        )

    context = "\n\n".join(f"[{note['id']}] {note['text']}" for note in notes)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": f"Question:\n{question}\n\nRF notes:\n{context or '(none)'}"},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "stream": False,
        # llama-server enables thinking by default for hybrid models such as Qwen3.5,
        # which spends the whole token budget on hidden reasoning and returns no content.
        "chat_template_kwargs": {"enable_thinking": False},
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = request.Request(
        f"{base.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    # Keep traffic on the configured host, including loopback requests in offline mode.
    opener = request.build_opener(request.ProxyHandler({}), NoRedirects())
    try:
        with opener.open(req, timeout=timeout) as response:
            body = response.read(256 * 1024 + 1)
        if len(body) > 256 * 1024:
            raise ModelError("response was too large")
        choice = json.loads(body)["choices"][0]
        answer = choice["message"]["content"]
    except error.HTTPError as exc:
        exc.close()
        raise ModelError(f"endpoint returned HTTP {exc.code}") from exc
    except (OSError, HTTPException, OverflowError) as exc:
        raise ModelError("connection failed or timed out") from exc
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ModelError("endpoint returned an invalid chat response") from exc
    if not isinstance(answer, str) or not answer.strip():
        raise ModelError("endpoint returned an empty chat response")
    if choice.get("finish_reason") == "length":
        raise ModelError("response reached the output limit")
    return answer.strip()


def log_route(route, reason):
    print(f"route={route} reason={reason}", file=sys.stderr)


def try_model(route, question, notes):
    prefix, default_model, default_timeout, max_tokens = MODEL_CONFIG[route]
    base = os.getenv(prefix + "API_BASE_URL", "").strip()
    if not base:
        return None
    model = os.getenv(prefix + "MODEL", "").strip() or default_model
    label = {"board": "DragonBoard", "mac": "Mac", "gpu": "GPU"}[route]
    try:
        timeout = float(os.getenv(prefix + "TIMEOUT", str(default_timeout)))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError
    except ValueError:
        print(f"{label} unavailable: {prefix}TIMEOUT must be a finite positive number", file=sys.stderr)
        return f"{route}_unavailable"

    try:
        answer = ask_model(
            base, model, question, notes, timeout, os.getenv(prefix + "API_KEY"),
            max_tokens, on_board=(route == "board"),
        )
    except (ModelError, ValueError) as exc:
        print(f"{label} unavailable: {exc}", file=sys.stderr)
        return f"{route}_unavailable"
    if answer.strip("`*. ").upper() == ABSTENTION:
        print(f"{label} model reported insufficient evidence", file=sys.stderr)
        return f"{route}_abstained"

    log_route(route, "answered")
    print(f"{label} explanation ({model})\n{answer}")
    if notes:
        print("\nNotes supplied to the model")
        for note in notes:
            print(f"[{note['id']}] {note['source']}")
    return "answered"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("question", nargs="?", help="RF question, quoted as a single argument")
    inputs.add_argument("--s11-db", type=parse_db, help="signed passive S11 log magnitude in dB")
    inputs.add_argument("--return-loss-db", type=parse_db, help="positive-convention return loss in dB")
    parser.add_argument("--offline", action="store_true", help="limit inference to the board's loopback model")
    args = parser.parse_args()

    question = (args.question or "").strip()
    if args.question is not None and not question:
        parser.error("a question must contain text")
    calc = calculation_in(question)
    if args.s11_db is not None:
        calc = ("s11", args.s11_db)
    if args.return_loss_db is not None:
        calc = ("return_loss", args.return_loss_db)
    if calc is not None:
        try:
            calculate(*calc)
        except ValueError as exc:
            parser.error(str(exc))
        log_route("calculation", f"recognized_{calc[0]}")
        return 0

    with NOTES_PATH.open(encoding="utf-8") as source:
        direct, related, strong = lookup_notes(question, json.load(source))
    local_evidence = (direct or strong)[:2]
    if local_evidence:
        status = try_model("board", question, local_evidence)
        if status == "answered":
            return 0
    if direct:
        log_route("notes", "direct_match:" + ",".join(note["id"] for note in direct))
        show_notes(direct)
        return 0

    reason = "offline_requested" if args.offline else "no_fallback_configured"
    if not args.offline:
        for route in ("mac", "gpu"):
            status = try_model(route, question, related)
            if status == "answered":
                return 0
            if status:
                reason = status

    log_route("unanswered", reason)
    print("The local calculations and notes do not answer this question.")
    if related:
        print("\nRelated reading")
        show_notes(related)
    return 1


if __name__ == "__main__":
    sys.exit(main())
