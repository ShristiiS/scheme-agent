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
    "type": "object", "properties": {
        "gives": {"type": "object", "properties": LINE, "required": ["text", "words"], "description": "what this user gets, in one line"},
        "asked_for": {"type": "boolean", "description": "true when the scheme gives the kind of help the user asked for"},
        "steps": {"type": "array", "items": {"type": "object", "properties": LINE, "required": ["text", "words"]}}},
    "required": ["gives", "asked_for", "steps"]}}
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


def _in(words, source):
    """Are these words in the scheme? Words from two places may be joined with "..."."""
    parts = [_plain(p) for p in re.split(r"\.{3,}|…", words or "")]
    parts = [p for p in parts if p]
    return sum(map(len, parts)) >= 8 and all(p in _plain(source) for p in parts)


def _faults(line, source):
    """Why this line cannot be shown. The scheme's own text must prove it."""
    text = (line.get("text") or "").strip()
    if not text:
        return ["a line is empty"]
    bad = []
    if not _in(line.get("words"), source):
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


def _wrong(lines, slugs, log):
    """The Skeptic reads every line against the scheme. Returns the numbers of the lines that are not true."""
    if not lines:
        return set()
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
    return set((report or {}).get("wrong") or [])


def _own_words(line, log):
    log(f"  [code] shown in the scheme's own words: {line['text']}")
    return {**line, "text": " ".join(line["words"].split())}


def plan(slug, facts, log=print):
    """What this user gets, whether it is the help they asked for, and the steps: {"gives", "asked_for", "steps"}."""
    scheme = read_scheme(slug)
    how = scheme.get("how_to_apply") or ""
    source, last = _text(slug), {}

    def check(r):
        bad = [p for s in r.get("steps") or [] for p in _faults(s, source)]
        first = _faults(r.get("gives") or {}, source)
        last.update(asked_for=r.get("asked_for") is not False, steps=[] if bad else r.get("steps") or [], gives={} if first else r["gives"])
        bad = first + bad
        return bad + ([f"At most {MOST_STEPS} steps"] if len(r.get("steps") or []) > MOST_STEPS else [])

    report = run_agent(role="Planner agent", goal="Tell this user what they get and the steps to apply.", uses="nothing, only the text in the task",
                       limits=f"{PLAN_TURNS} turns", report="what the user gets, and the steps, each with the scheme's words", skill_name="planner",
                       task=f"{facts}\n\nThis user fits the scheme: {scheme['name']}\nThe scheme's own text follows.\n\nWhat it gives:\n{scheme['benefits']}\n\nPapers it asks for:\n{scheme['papers']}"
                            f"\n\nHow to apply:\n{how}\n\n{LANGUAGE}",
                       tools=[STEPS_REPORT], do={}, check=check, max_turns=PLAN_TURNS, log=log)
    found = report or last
    gives, steps = found.get("gives") or {}, (found.get("steps") or []) if len(how) >= 30 else []
    if not gives:
        log("  [code] what you get: no line could be proven")
    first = [{**gives, "text": "(what the user gets. The rules are shown elsewhere) " + gives["text"]}] if gives else []
    wrong = _wrong(first + steps, [slug], log)
    if gives:
        if 1 in wrong:
            log(f"  [code] what you get, left out: {gives['text']}")
        gives = {} if 1 in wrong else gives  # then the page shows the scheme's own text
        wrong = {n - 1 for n in wrong}
    # a wrong step is shown in the scheme's own words, or left out when it is not about how to apply
    steps = [_own_words(s, log) if n in wrong else s for n, s in enumerate(steps, 1) if n not in wrong or _in(s["words"], how)]
    return {"gives": gives.get("text") or "", "asked_for": found.get("asked_for") is not False, "steps": steps}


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
    wrong = _wrong(report["lines"], slugs, log)
    return {**report, "lines": [_own_words(x, log) if n in wrong else x for n, x in enumerate(report["lines"], 1)], "ask": clean(report.get("ask")), "not_said": clean(report.get("not_said")), "schemes": [{k: read_scheme(s).get(k) for k in ("slug", "name", "state", "apply_link", "myscheme_link", "information_from")} for s in slugs]}
