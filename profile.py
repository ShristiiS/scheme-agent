"""Turn the user's words into facts, then check them."""
import json, re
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


JOIN_REPORT = {"name": "report", "description": "Join the questions that one answer can settle.", "input_schema": {
    "type": "object", "properties": {
        "details": {"type": "array", "items": {"type": "object", "properties": {
            "ask": {"type": "string"},
            "type": {"type": "string", "enum": ["yes_no", "number"]},
            "good_answer": {"type": "string", "enum": ["yes", "no", ""],
                            "description": "for yes_no: the answer that meets these rules"},
            "rules": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "string"},
                "test": {"type": "string", "enum": ["below", "at_most", "above", "at_least", ""]},
                "limit": {"type": "number", "description": "for number: the limit in full, money as rupees for one year"}},
                "required": ["id", "test", "limit"]}}},
            "required": ["ask", "type", "good_answer", "rules"]}},
        "papers": {"type": "array", "items": {"type": "object", "properties": {
            "label": {"type": "string"},
            "prefill": {"type": "string", "enum": ["yes", "no", ""]},
            "prefill_words": {"type": "string"},
            "ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["label", "prefill", "prefill_words", "ids"]}}},
    "required": ["details", "papers"]}}
UNITS = {"crore": 10000000, "lakh": 100000, "lac": 100000, "thousand": 1000, "hazaar": 1000, "hazar": 1000}


def _slug(item_id):
    return str(item_id).split(":", 1)[0]


def _numbers_in(text):
    found = []
    raw = text or ""
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(crore|lakh|lac|thousand|hazaar|hazar)", raw, re.I):
        found.append(float(m.group(1)) * UNITS[m.group(2).lower()])
    for m in re.finditer(r"\d{1,3}(?:,\d{2,3})+", raw):
        found.append(float(m.group(0).replace(",", "")))
    for m in re.finditer(r"\d+(?:\.\d+)?", raw):
        found.append(float(m.group(0)))
    return found


def _limit_in_words(limit, words):
    try:
        limit = float(limit)
    except (TypeError, ValueError):
        return False
    found = _numbers_in(words)
    return any(abs(limit - n) < 0.01 or abs(limit / 12 - n) < 0.01 for n in found)


def _own_rule(rule):
    return {"ask": rule.get("question") or rule.get("words") or "", "type": "yes_no",
            "good_answer": rule.get("good_answer") or "",
            "rules": [{"id": rule["id"], "test": "", "limit": 0, "good_answer": rule.get("good_answer") or ""}],
            "slugs": [_slug(rule["id"])]}


def _own_paper(paper):
    return {"label": paper.get("words") or "", "prefill": "", "prefill_words": "", "ids": [paper["id"]],
            "words": [{"id": paper["id"], "slug": _slug(paper["id"]), "words": paper.get("words") or "",
                       "unsure": bool(paper.get("unsure"))}]}


def _holds_number(test, got, limit):
    if test == "below":
        return got < limit
    if test == "at_most":
        return got <= limit
    if test == "above":
        return got > limit
    if test == "at_least":
        return got >= limit
    return None


def _join(message, shown_rules, shown_papers, log):
    return run_agent(
        role="Profile agent", goal="Join the questions that one answer can settle.",
        uses="nothing, only the message and the lists in the task", limits="3 turns",
        report="the joined details and papers", skill_name="profile",
        task=f"User message:\n{message}\n\nRules:\n{json.dumps(shown_rules, ensure_ascii=False)}\n\n"
             f"Papers:\n{json.dumps(shown_papers, ensure_ascii=False)}",
        tools=[JOIN_REPORT], do={}, check=lambda r: [], max_turns=3, log=log)


def join_questions(message, rules, papers, log=print):
    rules, papers = list(rules or []), list(papers or [])
    by_rule = {r["id"]: r for r in rules}
    by_paper = {p["id"]: p for p in papers}
    shown_rules = [{k: r.get(k) for k in ("id", "about", "words", "question")} for r in rules]
    shown_papers = [{k: p.get(k) for k in ("id", "about", "words")} for p in papers]
    if not rules and not papers:
        return {"details": [], "papers": []}
    try:
        report = _join(message, shown_rules, shown_papers, log)
    except Exception as e:
        log(f"  [code] the questions could not be joined: {e}")
        report = None
    details, paper_groups, used = [], [], set()
    if report:
        for item in report.get("details") or []:
            ids = [x.get("id") for x in item.get("rules") or []]
            bad = (not ids or any(i not in by_rule or i in used for i in ids) or len(ids) != len(set(ids)))
            if item.get("type") == "yes_no":
                bad = bad or any((by_rule.get(i) or {}).get("good_answer") != item.get("good_answer") for i in ids)
            elif item.get("type") == "number":
                bad = bad or any(
                    (x.get("test") not in ("below", "at_most", "above", "at_least")
                     or not _limit_in_words(x.get("limit"), (by_rule.get(x.get("id")) or {}).get("words") or ""))
                    for x in item.get("rules") or [])
                # an upper limit and a lower limit in one question: one of them may be read the wrong way round
                bad = bad or len({x.get("test") in ("below", "at_most") for x in item.get("rules") or []}) > 1
            else:
                bad = True
            if bad:
                log("  [code] this joined question is asked one by one")
                for i in ids:
                    if i in by_rule and i not in used:
                        details.append(_own_rule(by_rule[i]))
                        used.add(i)
                continue
            used.update(ids)
            details.append({"ask": item.get("ask") or "", "type": item.get("type"),
                            "good_answer": item.get("good_answer") or "",
                            "rules": [{"id": x["id"], "test": x.get("test") or "", "limit": x.get("limit") or 0,
                                       "good_answer": by_rule[x["id"]].get("good_answer") or ""} for x in item["rules"]],
                            "slugs": sorted({_slug(i) for i in ids})})
        for item in report.get("papers") or []:
            ids = item.get("ids") or []
            if not ids or any(i not in by_paper or i in used for i in ids) or len(ids) != len(set(ids)):
                log("  [code] this joined paper is asked one by one")
                for i in ids:
                    if i in by_paper and i not in used:
                        paper_groups.append(_own_paper(by_paper[i]))
                        used.add(i)
                continue
            used.update(ids)
            prefill, words = item.get("prefill") or "", item.get("prefill_words") or ""
            if prefill and (not _plain(words) or _plain(words) not in _plain(message)):
                prefill = ""
            paper_groups.append({"label": item.get("label") or "", "prefill": prefill, "prefill_words": words, "ids": ids,
                                 "words": [{"id": i, "slug": _slug(i), "words": by_paper[i].get("words") or "",
                                            "unsure": bool(by_paper[i].get("unsure"))} for i in ids]})
    for rule in rules:
        if rule["id"] not in used:
            details.append(_own_rule(rule))
            used.add(rule["id"])
    for paper in papers:
        if paper["id"] not in used:
            paper_groups.append(_own_paper(paper))
            used.add(paper["id"])
    return {"details": details, "papers": paper_groups}


QUESTION_REPORT = {"name": "report", "description": "Say for each id if the question asks exactly what the line says.", "input_schema": {
    "type": "object", "properties": {"checks": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"},
        "clear": {"type": "boolean", "description": "false when you cannot tell what the line means"},
        "right": {"type": "boolean", "description": "true when the question asks exactly what the line says"},
        "question": {"type": "string", "description": "when right is false: a better Yes/No question. Otherwise empty"},
        "good_answer": {"type": "string", "enum": ["yes", "no", ""], "description": "when right is false: the answer that meets the rule"}},
        "required": ["id", "clear", "right", "question", "good_answer"]}}}, "required": ["checks"]}}
AGREE_REPORT = {"name": "report", "description": "Say for each id if the new question is right.", "input_schema": {
    "type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "agree": {"type": "boolean"}}, "required": ["id", "agree"]}}}, "required": ["answers"]}}


def _meets(detail, rule):
    if detail.get("type") == "number":
        return f"a number {rule.get('test')} {rule.get('limit')}"
    return rule.get("good_answer") or ""


def check_questions(details, lines, log=print):
    """The Skeptic reads every question before the user does. Rule must agree with each new one.
    lines: {id: {"scheme", "line"}}. Returns the details, and the ids that cannot be asked or were not checked."""
    rows = [{"id": x["id"], **(lines.get(x["id"]) or {}), "question": d["ask"], "answer_that_meets_the_rule": _meets(d, x)}
            for d in details for x in d["rules"]]
    if not rows:
        return details, set(), set()
    ids = {r["id"] for r in rows}

    def check(r):
        problems = [f"This id is missing: {i}" for i in ids - {c.get("id") for c in r.get("checks") or []}]
        return problems + [f"Write a better question and its good_answer: {c.get('id')}" for c in r.get("checks") or []
                           if c.get("clear") and not c.get("right") and (not c.get("question") or c.get("good_answer") not in ("yes", "no"))]

    def ask(role, goal, tool, report, task, check):
        try:
            return run_agent(role=role, goal=goal, uses="nothing, only the list in the task", limits="3 turns", report=report,
                             skill_name="questions", task=task, tools=[tool], do={}, check=check, max_turns=3, log=log)
        except Exception as e:
            log(f"  [code] the questions could not be checked: {e}")
            return None

    found = ask("Skeptic agent", "Check that each question asks exactly what the scheme's line says.", QUESTION_REPORT,
                "a check for each id", json.dumps(rows, ensure_ascii=False), check)
    if not found:
        return details, set(), ids
    checks = {c["id"]: c for c in found["checks"] if c.get("id") in ids}
    new = {i: c for i, c in checks.items() if c.get("clear") and not c.get("right")}
    unclear = {i for i, c in checks.items() if not c.get("clear")}
    if new:
        shown = [{"id": i, **(lines.get(i) or {}), "question": c["question"], "answer_that_meets_the_rule": c["good_answer"]} for i, c in new.items()]
        reply = ask("Rule agent", "Check each new question against the scheme's line. Do not simply agree.", AGREE_REPORT,
                    "agree true or false for each id", json.dumps(shown, ensure_ascii=False),
                    lambda r: [f"This id is missing: {i}" for i in set(new) - {a.get("id") for a in r.get("answers") or []}])
        agreed = {a["id"] for a in (reply or {}).get("answers") or [] if a.get("agree")}
        unclear |= set(new) - agreed
        new = {i: c for i, c in new.items() if i in agreed}
    kept = []
    for d in details:
        rules = [x for x in d["rules"] if x["id"] not in new and x["id"] not in unclear]
        if rules:
            kept.append({**d, "rules": rules, "slugs": sorted({_slug(x["id"]) for x in rules})})
    for i, c in new.items():
        old = next(r["question"] for r in rows if r["id"] == i)
        log(f"  [code] question changed: {old} -> {c['question']} (met by {c['good_answer']})")
        kept.append({"ask": c["question"], "type": "yes_no", "good_answer": c["good_answer"], "new": True,
                     "rules": [{"id": i, "test": "", "limit": 0, "good_answer": c["good_answer"]}], "slugs": [_slug(i)]})
    for i in unclear:
        log(f"  [code] the agents do not agree what this rule means, so it is not asked: {i}")
    return kept, unclear, set()


def detail_answers(detail, answer):
    """Turn one user answer into yes, no or not_known for each rule id."""
    ids = [r["id"] for r in detail.get("rules") or []]
    if answer in (None, "", "not_known"):
        return {i: "not_known" for i in ids}
    if detail.get("type") != "number":
        value = answer if answer in ("yes", "no") else "not_known"
        return {i: value for i in ids}
    try:
        got = float(answer)
    except (TypeError, ValueError):
        return {i: "not_known" for i in ids}
    out = {}
    for rule in detail.get("rules") or []:
        met = _holds_number(rule.get("test"), got, float(rule.get("limit") or 0))
        good = rule.get("good_answer") or "yes"
        other = "no" if good == "yes" else "yes"
        out[rule["id"]] = "not_known" if met is None else (good if met else other)
    return out
