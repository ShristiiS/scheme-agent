"""The Planner: the steps to apply, and answers to questions about a scheme. Every line needs the scheme's own words."""
import json, re
from agents import _plain, run_agent
from schemes import SCHEMES, STATES, find_scheme, read_scheme

PLAN_TURNS = 3
ANSWER_TURNS = 6
MOST_STEPS = 7
LANGUAGE = "Write every line, and anything you ask, in the same language and the same letters that the user wrote in. The copied words stay as they are."
LINE = {"text": {"type": "string", "description": "one short line for the user"},
        "words": {"type": "string", "description": "the scheme's exact words that prove this line, copied"}}
STEPS_REPORT = {"name": "report", "description": "Give the steps for this user.", "input_schema": {
    "type": "object", "properties": {"steps": {"type": "array", "items": {
        "type": "object", "properties": LINE, "required": ["text", "words"]}}}, "required": ["steps"]}}
ANSWER_REPORT = {"name": "report", "description": "Answer the user's question.", "input_schema": {
    "type": "object", "properties": {
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "slug": {"type": "string", "description": "the scheme this line is about"}, **LINE}, "required": ["slug", "text", "words"]}},
        "ask": {"type": "string", "description": "one question for the user, only when you cannot answer without it. Otherwise empty"},
        "not_said": {"type": "string", "description": "what the scheme does not say and the office must confirm. Otherwise empty"}},
    "required": ["lines", "ask", "not_said"]}}
READ = {"name": "read_scheme", "description": "Open the full details of one scheme.",
        "input_schema": {"type": "object", "properties": {"slug": {"type": "string"}}, "required": ["slug"]}}
FIND = {"name": "find_scheme", "description": "Find a scheme by its name.", "input_schema": {
    "type": "object", "properties": {"name": {"type": "string"}, "state": {"type": "string", "enum": [""] + STATES}}, "required": ["name", "state"]}}


def _text(slug):
    s = read_scheme(slug)
    return "\n".join(str(s.get(k) or "") for k in ("name", "state", "about", "eligibility", "benefits", "papers", "how_to_apply"))


def _faults(line, source):
    """Why this line cannot be shown. The scheme's own text must prove it."""
    text, words = (line.get("text") or "").strip(), _plain(line.get("words") or "")
    if not text:
        return ["a line is empty"]
    bad = []
    if len(words) < 8 or words not in _plain(source):
        bad.append(f"These words are not in the scheme, copy them exactly: {(line.get('words') or '')[:120]}")
    if re.search(r"https?://|www\.", text, re.I):
        bad.append(f"Do not write a link. The page shows the official one: {text[:80]}")
    numbers = set(re.findall(r"\d+", source.replace(",", "")))
    for n in re.findall(r"\d+", text.replace(",", "")):
        if n not in numbers:
            bad.append(f"The number {n} is not in the scheme")
    return bad


CHECK_REPORT = {"name": "report", "description": "Say which lines are wrong.", "input_schema": {
    "type": "object", "properties": {
        "read": {"type": "array", "items": {"type": "integer"}, "description": "the number of every line you read"},
        "wrong": {"type": "array", "items": {"type": "integer"}, "description": "the numbers of the wrong lines. Empty when all are right"}},
    "required": ["read", "wrong"]}}


def _second_look(lines, slugs, log):
    """The Skeptic reads every line. Where the simple line is wrong, the user sees the scheme's own words instead."""
    if not lines:
        return lines
    shown = "\n\n".join(f"{n}. LINE: {x['text']}\nWORDS: {x['words']}" for n, x in enumerate(lines, 1))
    source = "\n\n".join(f"Scheme text:\n{_text(slug)}" for slug in slugs)
    numbers = set(range(1, len(lines) + 1))
    try:
        report = run_agent(role="Skeptic agent", goal="Find the lines that are not true to the scheme.", uses="nothing, only the task",
                           limits="2 turns", report="the lines you read, and the wrong ones", skill_name="planner", task=f"{source}\n\nLines to check:\n{shown}", tools=[CHECK_REPORT],
                           do={}, check=lambda r: [] if numbers <= set(r.get("read") or []) and set(r.get("wrong") or []) <= numbers else
                           ["Read every line, and use only their numbers"], max_turns=2, log=log)
    except Exception as e:
        log(f"  [code] the lines could not be checked: {e}")
        report = None
    wrong = set((report or {}).get("wrong") or [])
    for n in sorted(wrong):
        log(f"  [code] shown in the scheme's own words: {lines[n - 1]['text']}")
    return [{**x, "text": " ".join(x["words"].split())} if n in wrong else x for n, x in enumerate(lines, 1)]


def plan(slug, facts, log=print):
    """The steps for this user, or an empty list when the scheme does not say."""
    scheme = read_scheme(slug)
    how = scheme.get("how_to_apply") or ""
    if len(how) < 30:
        return []
    source, last = _text(slug), {}

    def check(r):
        bad = [p for s in r.get("steps") or [] for p in _faults(s, source)]
        last["steps"] = [] if bad else r.get("steps") or []
        return bad + ([f"At most {MOST_STEPS} steps"] if len(r.get("steps") or []) > MOST_STEPS else [])

    report = run_agent(role="Planner agent", goal="Tell this user the steps to apply.", uses="nothing, only the text in the task",
                       limits=f"{PLAN_TURNS} turns", report="the steps, each with the scheme's words", skill_name="planner",
                       task=f"{facts}\n\nThis user fits the scheme: {scheme['name']}\nThe scheme's own text follows.\n\nWhat it gives:\n{scheme['benefits']}\n\nPapers it asks for:\n{scheme['papers']}"
                            f"\n\nHow to apply:\n{how}\n\n{LANGUAGE}",
                       tools=[STEPS_REPORT], do={}, check=check, max_turns=PLAN_TURNS, log=log)
    return _second_look((report or last).get("steps") or [], [slug], log)


def answer_question(kind, facts, state="", log=print):
    """About a scheme, a rejected form, or which one to take. None when it could not be answered."""
    seen = set()

    def read(slug):
        seen.add(slug)
        return read_scheme(slug)

    def check(r):
        bad = []
        for line in r.get("lines") or []:
            if line.get("slug") not in seen or line.get("slug") not in SCHEMES:
                bad.append(f"Read the scheme before you write about it: {line.get('slug')}")
            else:
                bad += _faults(line, _text(line["slug"]))
        if not r.get("lines") and not (r.get("ask") or "").strip():
            bad.append("Give an answer, or ask the user one question")
        return bad

    def clean(text):
        """No link, and no number that neither the user nor the scheme wrote. Then the whole remark is left out."""
        known = set(re.findall(r"\d+", (facts + " ".join(_text(s) for s in seen if s in SCHEMES)).replace(",", "")))
        bad = re.search(r"https?://|www\.", text or "", re.I) or set(re.findall(r"\d+", (text or "").replace(",", ""))) - known
        return "" if bad else (text or "").strip()

    names = {"about": "The user wants to understand a scheme.", "stuck": "The user's form was rejected or is stuck.",
             "choose": "The user wants to know which scheme to take, or whether both are possible."}
    report = run_agent(role="Planner agent", goal="Answer the user's question about schemes.", uses="find_scheme, read_scheme",
                       limits=f"{ANSWER_TURNS} turns", report="the lines of your answer, each with the scheme's words", skill_name="planner",
                       task=f"{names[kind]}\nThe user's state: {state or 'not known'}\n\n{facts}\n\n{LANGUAGE}", tools=[FIND, READ, ANSWER_REPORT],
                       do={"find_scheme": lambda name, state="": find_scheme(name, state or None), "read_scheme": read},
                       check=check, max_turns=ANSWER_TURNS, log=log)
    if not report or not (report.get("lines") or clean(report.get("ask"))):
        return None
    slugs = list(dict.fromkeys(line["slug"] for line in report["lines"]))
    return {**report, "lines": _second_look(report["lines"], slugs, log), "ask": clean(report.get("ask")), "not_said": clean(report.get("not_said")), "schemes": [{k: read_scheme(s).get(k) for k in ("slug", "name", "state", "apply_link", "myscheme_link", "information_from")} for s in slugs]}
