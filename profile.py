"""Turn the user's words into facts, then check them."""
import json
from agents import _plain, run_agent
from cards import NUMBERS, WHO, _allowed, _fits, _fix_value
from match import LABELS, PAPER_LABELS

PAPER_FIELDS = ["paper:" + k for k in PAPER_LABELS]
FIELDS = list(LABELS) + PAPER_FIELDS

HELPED_IS = ["self", "father", "mother", "husband", "wife", "son", "daughter", "other"]
HELPED_GENDER = {"father": "male", "husband": "male", "son": "male",
                 "mother": "female", "wife": "female", "daughter": "female"}
PROFILE_REPORT = {"name": "report", "description": "Give the needs and the facts.", "input_schema": {
    "type": "object", "properties": {"needs": {"type": "array", "items": {"type": "object", "properties": {
        "need": {"type": "string"}, "helped_name": {"type": "string"}, "clear": {"type": "boolean"},
        "helped_is": {"type": "string", "enum": HELPED_IS,
                      "description": "who needs the help, seen from the user"},
        "helped_words": {"type": "string",
                         "description": "the user's exact words that show it, or empty for self"},
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "who": {"type": "string"}, "field": {"type": "string"},
            "value": {"type": "string"}, "words": {"type": "string"}},
            "required": ["who", "field", "value", "words"]}}},
        "required": ["need", "helped_name", "clear", "helped_is", "helped_words", "facts"]}}},
    "required": ["needs"]}}
CHECK_REPORT = {"name": "report", "description": "Say if each fact is right, and any missed facts.", "input_schema": {
    "type": "object", "properties": {
        "checks": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "right": {"type": "boolean"}, "reason": {"type": "string"}},
            "required": ["id", "right", "reason"]}},
        "missed": {"type": "array", "items": {"type": "object", "properties": {
            "need_number": {"type": "integer"}, "who": {"type": "string"}, "field": {"type": "string"},
            "value": {"type": "string"}, "words": {"type": "string"}},
            "required": ["need_number", "who", "field", "value", "words"]}}},
    "required": ["checks", "missed"]}}


def _task_lists():
    return _allowed() + "\nPaper fields: " + ", ".join(PAPER_FIELDS)


def _clean_fact(fact):
    fact["value"] = str(fact.get("value") if fact.get("value") is not None else "").strip()
    if fact["value"].lower() == "not_known":
        fact["value"] = "not_known"
        return fact
    field = fact.get("field") or ""
    if field.startswith("paper:"):
        fact["value"] = fact["value"].lower()
    else:
        fact["value"] = _fix_value(field, fact["value"])
        if field in NUMBERS:
            fact["value"] = str(fact["value"])
    return fact


def _fits_fact(field, value):
    if str(value).lower() == "not_known":
        return True
    if field.startswith("paper:"):
        return str(value).lower() in ("yes", "no")
    return _fits(field, value)


def _fact_problems(fact, message):
    problems = []
    words = fact.get("words") or ""
    if not _plain(words) or _plain(words) not in _plain(message):
        problems.append(f"These words are not in the message: {words}")
    if fact.get("who") not in WHO:
        problems.append(f"Unknown person: {fact.get('who')}")
    if fact.get("field") not in FIELDS:
        problems.append(f"Unknown field: {fact.get('field')}")
    elif not _fits_fact(fact.get("field"), fact.get("value")):
        problems.append(f"This value does not fit {fact.get('field')}: {fact.get('value')}")
    return problems


def _unique(facts):
    kept, seen = [], set()
    for fact in facts:
        key = (fact.get("who"), fact.get("field"), str(fact.get("value")).lower())
        if key in seen:
            continue
        seen.add(key)
        kept.append(fact)
    return kept


def _check_profile(report, message):
    needs = report.get("needs") or []
    if not needs:
        return ["The list of needs is empty"]
    problems = []
    for need in needs:
        words = need.get("helped_words") or ""
        kind = need.get("helped_is")
        if kind not in HELPED_IS:
            problems.append(f"Unknown helped_is: {kind}")
        if kind not in ("self", "other") and not words.strip():
            problems.append("helped_words may not be empty")
        if words and (not _plain(words) or _plain(words) not in _plain(message)):
            problems.append(f"These words are not in the message: {words}")
        for fact in need.get("facts") or []:
            _clean_fact(fact)
            problems += _fact_problems(fact, message)
        need["facts"] = _unique(need.get("facts") or [])
    return problems


def _as_helped(need):
    """Turn the helped person's own facts into helped, and fill gender when the relation gives it."""
    kind = need.get("helped_is")
    rename = kind if kind in ("father", "mother") else ("spouse" if kind in ("husband", "wife") else None)
    facts = []
    for fact in need.get("facts") or []:
        fact = dict(fact)
        if rename and fact.get("who") == rename:
            fact["who"] = "helped"
        facts.append(fact)
    if kind in HELPED_GENDER and not any(f.get("who") == "helped" and f.get("field") == "gender" for f in facts):
        facts.append({"who": "helped", "field": "gender", "value": HELPED_GENDER[kind],
                      "words": need.get("helped_words") or ""})
    need["facts"] = _unique(facts)
    return need


def read_profile(message, log=print):
    first = run_agent(
        role="Profile agent", goal="Turn the user's words into facts about the right person.",
        uses="nothing, only the message in the task", limits="4 turns",
        report="each need, who is helped, and the facts with the user's words",
        skill_name="profile",
        task=f"User message:\n{message}\n\n{_task_lists()}",
        tools=[PROFILE_REPORT], do={}, check=lambda r: _check_profile(r, message), max_turns=4, log=log)
    if not first:
        return None
    needs = [_as_helped(need) for need in first["needs"]]
    listed, by_id, n = [], {}, 1
    for i, need in enumerate(needs, 1):
        for fact in need.get("facts") or []:
            fact["id"] = f"F{n}"
            by_id[fact["id"]] = (i, fact)
            listed.append(f"id: {fact['id']}  need: {i}  who: {fact['who']}  field: {fact['field']}  "
                          f"value: {fact['value']}  words: {fact['words']}")
            n += 1
    ids = set(by_id)
    skeptic = run_agent(
        role="Skeptic agent", goal="Check if the user's words really prove each fact, for the right person.",
        uses="nothing, only the message and the facts in the task", limits="3 turns",
        report="right true or false for each id, and any missed facts",
        skill_name="profile",
        task=f"User message:\n{message}\n\nNeeds:\n{json.dumps(needs, ensure_ascii=False)}\n\nFacts:\n"
             + ("\n".join(listed) or "(none)"),
        tools=[CHECK_REPORT], do={}, max_turns=3, log=log,
        check=lambda r: [f"This id is missing: {i}" for i in ids - {c.get("id") for c in r.get("checks") or []}])
    if not skeptic:
        return None
    checks = {c["id"]: c for c in skeptic.get("checks") or [] if c.get("id") in by_id}
    missed = []
    for item in skeptic.get("missed") or []:
        _clean_fact(item)
        bad = _fact_problems(item, message)
        try:
            number = int(item.get("need_number"))
        except (TypeError, ValueError):
            number = 0
        item["need_number"] = number
        if bad or number not in range(1, len(needs) + 1):
            log(f"  [code] dropped missed fact: {item.get('words') or item}")
            continue
        missed.append(item)
    out = []
    for i, need in enumerate(needs, 1):
        facts, confirm = [], []
        for fact in need.get("facts") or []:
            check = checks.get(fact.get("id")) or {}
            row = {k: fact[k] for k in ("who", "field", "value", "words")}
            if not check.get("right"):
                confirm.append({**row, "reason": check.get("reason") or ""})
                continue
            if row["field"] == "state" and _plain(row["value"]) not in _plain(row["words"]):
                row["confirm"] = True
            facts.append(row)
        for item in missed:
            if item.get("need_number") == i:
                confirm.append({"who": item["who"], "field": item["field"], "value": item["value"],
                                "words": item["words"], "reason": "missed"})
        out.append({"need": need.get("need"), "helped_name": need.get("helped_name"),
                    "clear": bool(need.get("clear")), "facts": facts, "to_confirm": confirm})
    return {"needs": out}
