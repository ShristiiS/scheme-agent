"""Turn the user's words into facts, then check them."""
import json, re
from concurrent.futures import ThreadPoolExecutor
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
            if fact.get("who") == kind and kind not in WHO:
                fact["who"] = "helped"  # "daughter" is the person who needs the help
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
            "label": {"type": "string", "description": "only the paper's name, and whose it is. Nothing else"},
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
        tools=[JOIN_REPORT], do={}, check=lambda r: [], max_turns=3, log=log, effort="low")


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
            if item.get("type") == "yes_no" and not bad:
                # a rule that needs the other answer keeps its own question. The rest stay together
                item = {**item, "rules": [x for x in item["rules"] if by_rule[x["id"]].get("good_answer") == item.get("good_answer")]}
                ids = [x["id"] for x in item["rules"]]
                bad = not ids
            elif item.get("type") == "number":
                bad = bad or any(
                    (x.get("test") not in ("below", "at_most", "above", "at_least")
                     or not _limit_in_words(x.get("limit"), (by_rule.get(x.get("id")) or {}).get("words") or ""))
                    for x in item.get("rules") or [])
                # an upper limit and a lower limit in one question: one of them may be read the wrong way round
                bad = bad or len({x.get("test") in ("below", "at_most") for x in item.get("rules") or []}) > 1
            else:
                bad = True
            if bad or _shows_code(item.get("ask"), by_rule):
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


QUESTION_REPORT = {"name": "report", "description": "Say which questions you read, and what is wrong with them.", "input_schema": {
    "type": "object", "properties": {
        "read": {"type": "array", "items": {"type": "string"}, "description": "every question you read: Q1, Q2 and so on"},
        "problems": {"type": "array", "description": "empty when every question is right", "items": {"type": "object", "properties": {
            "question_id": {"type": "string"},
            "ids": {"type": "array", "items": {"type": "string"}, "description": "the ids your question is for. Every id under this question must be used"},
            "kind": {"type": "string", "enum": ["wrong", "hard", "unclear"], "description": "hard when it asks two things at once, or something nobody can know yet. unclear when the line can mean more than one thing"},
            "misjudged": {"type": "string", "description": "when wrong: the person this question would judge wrongly"},
            "line_allows": {"type": "string", "enum": ["yes", "no", ""], "description": "when wrong: does this line alone allow that person"},
            "old_answer": {"type": "string", "enum": ["yes", "no", ""], "description": "when wrong: that person's honest answer to the old question"},
            "meaning_1": {"type": "string", "description": "when unclear: one meaning of the line"},
            "meaning_2": {"type": "string", "description": "when unclear: another meaning that allows different people"},
            "question": {"type": "string", "description": "one better Yes/No question for all these ids. When unclear: a safe one"},
            "good_answer": {"type": "string", "enum": ["yes", "no", ""], "description": "the answer that meets the rule. When unclear: in every meaning"}},
            "required": ["question_id", "ids", "kind", "misjudged", "line_allows", "old_answer", "meaning_1", "meaning_2", "question", "good_answer"]}},
        "same": {"type": "array", "description": "questions that one answer settles. Empty when there are none", "items": {"type": "object", "properties": {
            "question_ids": {"type": "array", "items": {"type": "string"}},
            "question": {"type": "string", "description": "the one Yes/No question that is right for all their lines"},
            "good_answer": {"type": "string", "enum": ["yes", "no"], "description": "the answer that meets all their lines"}},
            "required": ["question_ids", "question", "good_answer"]}},
        "topics": {"type": "array", "description": "one for every question", "items": {"type": "object", "properties": {
            "question_id": {"type": "string"}, "topic": {"type": "string", "description": "what its answer tells us, in two to five words"}},
            "required": ["question_id", "topic"]}}},
    "required": ["read", "topics", "problems", "same"]}}


def _meets(detail, rule):
    if detail.get("type") == "number":
        return f"a number {rule.get('test')} {rule.get('limit')}"
    return rule.get("good_answer") or ""


def _merge_same(details):
    """The same question with the same good answer is asked only once."""
    out, seen = [], {}
    for d in details:
        key = (_plain(d.get("ask") or ""), d.get("good_answer") or "")
        if d.get("type") == "yes_no" and key in seen:
            old = seen[key]
            old["rules"] = old["rules"] + d["rules"]
            old["slugs"] = sorted(set(old["slugs"]) | set(d["slugs"]))
            for k in ("new_ids", "careful_ids"):
                old[k] = (old.get(k) or []) + (d.get(k) or [])
            continue
        d = dict(d)
        out.append(d)
        if d.get("type") == "yes_no":
            seen[key] = d
    return out


def _one_question(text):
    """Only the question itself: everything after the first question mark is dropped, such as "Yes or No?" or a note."""
    text = re.sub(r"\s*[(\[]\s*$", "", (text or "").split("?")[0]).strip()
    return text + "?" if text else ""


def _shows_code(text, ids):
    """An id such as "ptwadw:R4" is for the agents. The user must never see it."""
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text or "") for i in ids for name in (i, i.split(":")[-1]))


def _faults(p, detail):
    """Why this correction cannot be used. A question is changed only with a proof that code can check."""
    text, old, bad = _one_question(p.get("question")), detail["ask"], []
    good = p.get("good_answer")
    if not text or good not in ("yes", "no"):
        return ["write a better question and its good_answer"]
    if _shows_code(text, [x["id"] for x in detail.get("rules") or []]):
        return ["write only the question. The user must not see an id"]
    if p.get("kind") == "unclear":
        one, two = _plain(p.get("meaning_1") or ""), _plain(p.get("meaning_2") or "")
        if not one or not two or one == two:
            bad.append("write two different meanings of the line. If you cannot, the line is clear")
        return bad
    if _plain(text) == _plain(old):
        bad.append("this is the same question, so nothing is wrong with it")
    if p.get("kind") == "hard":
        return bad
    allowed, says = p.get("line_allows"), p.get("old_answer")
    if not (p.get("misjudged") or "").strip() or allowed not in ("yes", "no") or says not in ("yes", "no"):
        bad.append("describe one person, whether the line allows them, and their answer to the old question")
    elif detail.get("type") == "yes_no" and (allowed == "yes") == (says == detail.get("good_answer")):
        bad.append("this person gets the right result from the old question, so the question is right. Leave it")
    return bad


_items = QUESTION_REPORT["input_schema"]["properties"]
ONE_REPORT = {"name": "report", "description": "Say which question you read, and what is wrong with it.", "input_schema": {
    "type": "object", "properties": {"read": _items["read"], "problems": _items["problems"]}, "required": ["read", "problems"]}}
SAME_REPORT = {"name": "report", "description": "Say which questions one answer settles, and the topic of every question.", "input_schema": {
    "type": "object", "properties": {"read": _items["read"], "same": _items["same"], "topics": _items["topics"]}, "required": ["read", "topics", "same"]}}


def _check_together(ask, rows, check_one, check_same, log, fine):
    """Every question has its own checker, and one more looks for questions that mean the same. All at the same time."""
    log(f"  [Skeptic agent] checks {len(rows)} questions")

    def one(row):
        q = row["question_id"]
        work = lambda effort: ask("Skeptic agent", "Find out if this question would judge someone wrongly.", ONE_REPORT,
                                  "the question you read, and the problems you can prove", [row], lambda r: check_one(q, r), effort)
        # an unfinished check can lose the user's answer, so only this question is checked once more, with more thinking
        return q, work("low") or fine.get(q) or work("")

    def same():
        return ask("Skeptic agent", "Find the questions that one answer settles.", SAME_REPORT, "the topic of every question, and the questions that belong together",
                   rows, check_same) if len(rows) > 1 else {"same": []}

    with ThreadPoolExecutor(len(rows) + 1) as pool:
        together, single = pool.submit(same), list(pool.map(one, rows))
    return dict(single), together.result()


def check_questions(details, lines, log=print, facts=""):
    """The Skeptic reads each question once, with every line it belongs to. When it proves a question wrong, its question is asked.
    No question is ever dropped. lines: {id: {"scheme", "line"}}. Returns the details, and the ids nobody checked."""
    details = _merge_same([{**d, "ask": _one_question(d.get("ask"))} for d in details])
    if not details:
        return details, set()
    by_q = {f"Q{n}": d for n, d in enumerate(details, 1)}
    rows = [{"question_id": q, "question": d["ask"], "belongs_to": [
        {"id": x["id"], **(lines.get(x["id"]) or {}), "answer_that_meets_the_rule": _meets(d, x)} for x in d["rules"]]} for q, d in by_q.items()]

    fine = {}  # the last report of each checker that was in order

    def check_one(q, r):
        bad, used, own = [] if q in (r.get("read") or []) else ["you did not read this question"], set(), {x["id"] for x in by_q[q]["rules"]}
        mine = [p for p in r.get("problems") or [] if p.get("question_id") == q]  # each checker speaks only about its own question
        for p in mine:
            ids = p.get("ids") or []
            if not ids or any(i not in own or i in used for i in ids):
                bad.append("use only the ids under this question, each one once")
            used.update(ids)
            bad += _faults(p, by_q[q])
        rest = [i for i in own if i not in used]
        if mine and rest:
            bad.append(f"your question replaces the old one for every line under it. Add these ids too: {', '.join(sorted(rest))}")
        if not bad:
            fine[q] = r
        return bad

    def check_same(r):
        other, joined = [], set()
        for group in r.get("same") or []:
            qs = group.get("question_ids") or []
            if len(set(qs)) < 2 or any(q not in by_q or q in joined for q in qs) or not _one_question(group.get("question")) or group.get("good_answer") not in ("yes", "no"):
                other.append("In same, use two or more real question ids, each one once, with one question and its good_answer")
            elif _shows_code(group.get("question"), [x["id"] for q in qs for x in by_q[q]["rules"]]):
                other.append("Write only the question. The user must not see an id")
            joined.update(qs)
        by_topic = {}
        for x in r.get("topics") or []:
            by_topic.setdefault(_plain(x.get("topic") or ""), set()).add(x.get("question_id"))
        together = [set(g.get("question_ids") or []) for g in r.get("same") or []]
        for qs in by_topic.values():
            qs = qs & set(by_q)
            if len(qs) > 1 and not any(qs <= g for g in together):
                other.append(f"{', '.join(sorted(qs))} have the same topic. Put them together in same, or give them different topics")
        if not other:
            fine["same"] = r
        return other

    def ask(role, goal, tool, report, rows, check, effort="low"):
        try:
            return run_agent(role=role, goal=goal, uses="nothing, only the task", limits="2 turns", report=report,
                             skill_name="questions", task=f"{facts}\n\nQuestions:\n{json.dumps(rows, ensure_ascii=False)}",
                             tools=[tool], do={}, check=check, max_turns=2, log=log, effort=effort)
        except Exception as e:
            log(f"  [code] the questions could not be checked: {e}")
            return None

    single, together = _check_together(ask, rows, check_one, check_same, log, fine)
    single, together = {q: single.get(q) or fine.get(q) for q in by_q}, together or fine.get("same")
    # a question whose checker did not finish stays as it is, and its answer can never reject anyone
    skip = {q for q in by_q if not single.get(q)}
    unchecked = {x["id"] for q in skip for x in by_q[q]["rules"]}
    problems = [{**p, "question": _one_question(p.get("question"))} for q in by_q if q not in skip for p in single[q].get("problems") or [] if p.get("question_id") == q]
    same = [g for g in (together or {}).get("same") or [] if not set(g["question_ids"]) & skip]
    unclear = {i for p in problems if p["kind"] == "unclear" for i in p["ids"]}
    joined = {q for g in same for q in g["question_ids"]}
    problems = [p for p in problems if p["question_id"] not in joined]  # one question for all of them replaces the single corrections
    for g in same:
        ids = [x["id"] for q in g["question_ids"] for x in by_q[q]["rules"]]
        problems.append({"question_id": g["question_ids"][0], "ids": ids, "kind": "same", "question": _one_question(g["question"]),
                         "good_answer": g["good_answer"]})
    gone = {i for p in problems for i in p["ids"]}
    kept = []
    for d in details:
        rules = [x for x in d["rules"] if x["id"] not in gone]
        if rules:
            kept.append({**d, "rules": rules, "slugs": sorted({_slug(x["id"]) for x in rules})})
    for p in problems:  # the Skeptic's question is the one we ask
        log(f"  [code] {'safe question' if p['kind'] == 'unclear' else 'one question for all' if p['kind'] == 'same' else 'question changed'}: {by_q[p['question_id']]['ask']} -> {p['question']} (met by {p['good_answer']})")
        kept.append({"ask": p["question"], "type": "yes_no", "good_answer": p["good_answer"], "new_ids": list(p["ids"]),
                     "careful_ids": [i for i in p["ids"] if i in unclear],
                     "rules": [{"id": i, "test": "", "limit": 0, "good_answer": p["good_answer"]} for i in p["ids"]],
                     "slugs": sorted({_slug(i) for i in p["ids"]})})
    return _merge_same(kept), unchecked


PAPER_MATCH = {"name": "report", "description": "Say for each paper which H paper is the same.", "input_schema": {
    "type": "object", "properties": {"papers": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "same_as": {"type": "string", "description": "the H number, or empty when no H paper is the same"}},
        "required": ["id", "same_as"]}}}, "required": ["papers"]}}


def match_papers(papers, held, facts="", log=print):
    """Which needed papers did the user already tell us about? Two agents answer alone, and only what both say counts.
    held: [{"name", "answer": "yes" or "no"}]. Returns {id: held paper}."""
    held = {f"H{n}": h for n, h in enumerate((h for h in held if h.get("answer") in ("yes", "no")), 1)}
    if not papers or not held:
        return {}
    ids = {p["id"] for p in papers}
    task = (f"{facts}\n\nH list, papers the user told us about:\n" + "\n".join(f"{k}: {h['name']}" for k, h in held.items())
            + "\n\nPapers the schemes ask for:\n" + json.dumps([{k: p.get(k) for k in ("id", "about", "words")} for p in papers], ensure_ascii=False))

    def check(r):
        got = {x.get("id"): x.get("same_as") for x in r.get("papers") or []}
        return [f"This id is missing: {i}" for i in ids if i not in got] + [
            f"There is no {v}" for v in got.values() if v and v not in held]

    def one(role):
        try:
            report = run_agent(role=role, goal="Find the papers the user already told us about.", uses="nothing, only the task",
                               limits="3 turns", report="same_as for each id", skill_name="papers", task=task,
                               tools=[PAPER_MATCH], do={}, check=check, max_turns=3, log=log)
        except Exception as e:
            log(f"  [code] the papers could not be matched: {e}")
            report = None
        return {x["id"]: x["same_as"] for x in (report or {}).get("papers") or []}

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(one, ("Rule agent", "Skeptic agent"))
    return {i: held[a[i]] for i in ids if a.get(i) and a[i] in held and a[i] == b.get(i)}


TICK_REPORT = {"name": "report", "description": "Say the category of every question, and its line for the tick box.", "input_schema": {
    "type": "object", "properties": {"questions": {"type": "array", "items": {"type": "object", "properties": {
        "question_id": {"type": "string"},
        "category": {"type": "string", "description": "the title of its category. Exactly the same words for every question of that category"},
        "line": {"type": "string", "description": "a short line that is true exactly when the answer is Yes. Not a question"}},
        "required": ["question_id", "category", "line"]}}}, "required": ["questions"]}}


def tick_question(details, order, blocked=(), log=print, most=5):
    """When the best scheme has more questions than fit, the ones of one category become one question with tick boxes. Every box keeps its own answer.
    Only questions where Yes means "not for you" can be boxes. Everything else stays as it is."""
    best = next((s for s in order if s not in blocked and any(s in d["slugs"] for d in details)), None)
    if not best or sum(best in d["slugs"] for d in details) <= most:
        return details
    rows = {f"Q{n}": d for n, d in enumerate((d for d in details if d["slugs"] == [best] and d.get("type") == "yes_no" and d.get("good_answer") == "no"), 1)}
    if len(rows) < 2:
        return details
    ids = [x["id"] for d in rows.values() for x in d["rules"]] + list(rows)

    def check(r):
        got = [x.get("question_id") for x in r.get("questions") or []]
        bad = [] if sorted(got, key=str) == sorted(rows) else ["Give every question exactly once"]
        for x in r.get("questions") or []:
            line, q = (x.get("line") or "").strip(), x.get("question_id")
            if not line or not (x.get("category") or "").strip() or "?" in line:
                bad.append(f"{q}: write its category and one line that is not a question")
            elif _shows_code(line, ids) or _shows_code(x["category"], ids):
                bad.append(f"{q}: the user must not see an id")
            elif q in rows and set(re.findall(r"\d+", line.replace(",", ""))) != set(re.findall(r"\d+", rows[q]["ask"].replace(",", ""))):
                bad.append(f"{q}: the line must keep the same numbers as the question")
        return bad

    try:
        report = run_agent(role="Profile agent", goal="Find the questions that belong to one category, and write a line for each tick box.",
                           uses="nothing, only the questions in the task", limits="3 turns", report="every question once, with its category and its line",
                           skill_name="ticks", task="Questions:\n" + "\n".join(f"{q}. {d['ask']}" for q, d in rows.items()),
                           tools=[TICK_REPORT], do={}, check=check, max_turns=3, log=log)
    except Exception as e:
        log(f"  [code] the tick boxes could not be written: {e}")
        report = None
    groups = {}
    for x in (report or {}).get("questions") or []:
        groups.setdefault(_plain(x["category"]), []).append(x)
    group = max(groups.values(), key=len, default=[])
    if len(group) < 2:
        return details
    parts = [rows[x["question_id"]] for x in group]
    log(f"  [code] one question with {len(parts)} tick boxes: {group[0]['category']}")
    one = {"ask": group[0]["category"].strip(), "type": "ticks", "good_answer": "no", "lines": [x["line"].strip() for x in group], "parts": parts,
           "rules": [x for d in parts for x in d["rules"]], "slugs": [best]}
    return [one] + [d for d in details if not any(d is p for p in parts)]


def split_ticks(details, answers):
    """Every tick box becomes its own question again, with its own answer. answers: "0,2" for the ticked boxes, "none", or "not_known"."""
    out, given = [], []
    for d, a in zip(details, answers):
        if d.get("type") != "ticks":
            out.append(d)
            given.append(a)
            continue
        on = {int(n) for n in str(a or "").split(",") if n.isdecimal()}
        for n, part in enumerate(d["parts"]):
            out.append(part)
            given.append("yes" if n in on else "no" if on or a == "none" else "not_known")
    return out, given


def pick_questions(details, order, blocked=(), most=5):
    """Choose the questions that fully settle the best schemes: the first one, then the next one, while there is room. order: the schemes, best first.
    blocked: schemes that no answer can settle."""
    needs = {s: {n for n, d in enumerate(details) if s in d["slugs"]} for s in order}
    can = [s for s in order if needs[s] and s not in blocked and len(needs[s]) <= most]
    best = set()
    for s in can:
        if len(best | needs[s]) <= most:
            best |= needs[s]
    shared = sorted(range(len(details)), key=lambda n: -len(details[n]["slugs"]))
    picked = [n for n in shared if n in best]
    picked += [n for n in shared if n not in best][:most - len(picked)]
    return [details[n] for n in picked], [details[n] for n in shared if n not in picked]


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
