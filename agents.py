"""The engine that runs an agent, and the Rule agent."""
import json, os, re, sys, threading, time, urllib.error, urllib.request
from schemes import read_scheme

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6  # dollars per token
spent = {"in": 0, "out": 0, "cost": 0.0}
_count = threading.Lock()


def api_key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"].strip()
    for line in open(os.path.join(HERE, ".env"), encoding="utf-8-sig"):
        if line.strip().startswith("ANTHROPIC_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("No API key found in .env")


def skill(name):
    """Procedural memory: how this agent does its job."""
    text = open(os.path.join(HERE, "skills", name, "SKILL.md"), encoding="utf-8").read()
    return text.split("---", 2)[2].strip()


def ask_ai(system, messages, tools):
    # caching: text the AI has already read is charged at a tenth of the price
    keep = {"cache_control": {"type": "ephemeral"}}
    last = messages[-1]["content"]
    last = [{"type": "text", "text": last}] if isinstance(last, str) else last
    sent = messages[:-1] + [{"role": "user", "content": last[:-1] + [{**last[-1], **keep}]}]
    body = json.dumps({"model": MODEL, "max_tokens": 8000, "system": [{"type": "text", "text": system, **keep}],
                       "messages": sent, "tools": tools}).encode()
    headers = {"content-type": "application/json", "x-api-key": api_key(), "anthropic-version": "2023-06-01"}
    for attempt in range(3):
        try:
            reply = json.load(urllib.request.urlopen(urllib.request.Request(API, body, headers), timeout=120))
            u = reply["usage"]
            new, saved = u.get("cache_creation_input_tokens") or 0, u.get("cache_read_input_tokens") or 0
            with _count:
                spent["in"] += u["input_tokens"] + new + saved
                spent["out"] += u["output_tokens"]
                spent["cost"] += (u["input_tokens"] + new * 1.25 + saved * 0.1) * PRICE_IN + u["output_tokens"] * PRICE_OUT
            return reply
        except urllib.error.HTTPError as e:
            message = e.read().decode("utf-8", "replace")
            if e.code not in (429, 500, 502, 503, 529) or attempt == 2:
                raise RuntimeError(f"AI error {e.code}: {message[:300]}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 2:
                raise RuntimeError(f"No connection to the AI: {e}")
        time.sleep(3 * (attempt + 1))


def run_agent(role, goal, uses, limits, report, skill_name, task, tools, do, check, max_turns, log=print):
    """Think, act, look, repeat. The AI chooses each action. Code only runs it and enforces the limits."""
    system = "\n".join([
        f"You are the {role} in a team that helps people in India find government schemes.",
        f"Your goal: {goal}",
        f"You can use: {uses}",
        f"Your limits: {limits}. The system enforces them. You will be told how many you have left.",
        "Decide your own next action. Act, look at what you got, and continue until your goal is reached or you hit a limit.",
        "If a tool refuses, read the reason and choose another way.",
        "Follow the skills given below.",
        f"When you finish, call report with: {report}",
        "", "# Shared skill", skill("shared"), "", f"# {role} skill", skill(skill_name)])
    messages = [{"role": "user", "content": task}]
    for turn in range(1, max_turns + 1):
        left = max_turns - turn
        reply = ask_ai(system, messages, tools)
        messages.append({"role": "assistant", "content": reply["content"]})
        results = []
        for block in reply["content"]:
            if block["type"] == "text" and block["text"].strip():
                log(f"  [{role}] thinks: {block['text'].strip()}")
            if block["type"] != "tool_use":
                continue
            if block["name"] == "report":
                problems = check(block["input"])
                if not problems:
                    log(f"  [{role}] reports")
                    return block["input"]
                log(f"  [code] report refused: {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""))
                answer = {"refused": problems}
            else:
                log(f"  [{role}] uses {block['name']} {json.dumps(block['input'], ensure_ascii=False)}")
                try:
                    answer = do[block["name"]](**block["input"])
                except Exception as e:
                    answer = {"error": f"{type(e).__name__}: {e}"}
            results.append({"type": "tool_result", "tool_use_id": block["id"], "content": json.dumps(answer, ensure_ascii=False)})
        note = {"type": "text", "text": f"Turns left: {left}." + (" You must call report now." if left == 1 else "")}
        if not results:
            note["text"] = "You have not called report yet. " + note["text"]
        messages.append({"role": "user", "content": results + [note]})
    log(f"  [code] {role} reached its limit")
    return None


# ---------------------------------------------------------------- tools
def calculator(value, test, limit, limit_2=None):
    value, limit = float(value), float(limit)
    if test == "between":
        answer = limit <= value <= float(limit_2)
    else:
        answer = {"below": value < limit, "at_most": value <= limit, "at_least": value >= limit, "above": value > limit}[test]
    return {"answer": "yes" if answer else "no"}


READ = {"name": "read_scheme", "description": "Open the full details of one scheme.",
        "input_schema": {"type": "object", "properties": {"slug": {"type": "string"}}, "required": ["slug"]}}
CALCULATOR = {"name": "calculator", "description": "Compare a number exactly. Write lakh and crore in full: 1.5 lakh is 150000.",
              "input_schema": {"type": "object", "properties": {
                  "value": {"type": "number", "description": "the person's number"},
                  "test": {"type": "string", "enum": ["below", "at_most", "at_least", "above", "between"]},
                  "limit": {"type": "number"}, "limit_2": {"type": "number", "description": "upper limit, only for between"}},
                  "required": ["value", "test", "limit"]}}


# ---------------------------------------------------------------- Rule agent
RESULTS = ["eligible", "can_be_eligible", "not_confirmed", "not_eligible"]
PROOF = ("pass", "fail", "fixable", "have", "missing")
RULE_MARKS = ("pass", "fail", "fixable", "unknown")
PAPER_MARKS = ("have", "missing", "unknown", "not_needed")
STOP = ("Rs.", "No.", "Dr.", "Mr.", "Mrs.")


def _item(words, marks):
    return {"type": "array", "items": {"type": "object", "properties": {
        "line": {"type": "string", "description": "the line number, such as E1 or P1"},
        "words": {"type": "string", "description": words}, "mark": {"type": "string", "enum": marks},
        "facts": {"type": "array", "items": {"type": "string"}, "description": "the F numbers that prove this mark"},
        "about": {"type": "string", "description": "which person this is about"},
        "why": {"type": "string", "description": "the detail that decided it, in 12 words or less"},
        "question": {"type": "string", "description": "when unknown: a short Yes/No question for the user. Otherwise leave it empty"}},
        "required": ["line", "words", "mark", "facts", "about", "why", "question"]}}


RULE_REPORT = {"name": "report", "description": "Give your final result for this scheme.", "input_schema": {
    "type": "object", "properties": {
        "rules": _item("exact words of the rule, copied from the scheme", ["pass", "fail", "fixable", "unknown"]),
        "papers": _item("exact words of the paper, copied from the scheme", ["have", "missing", "unknown", "not_needed"]),
        "clues": {"type": "array", "description": "usually empty", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["paper", "elsewhere"]},
            "words": {"type": "string", "description": "exact words from the scheme"}}, "required": ["kind", "words"]}},
        "left_out": {"type": "array", "items": {"type": "object", "properties": {
            "line": {"type": "string"}, "reason": {"type": "string"}}, "required": ["line", "reason"]}},
        "result": {"type": "string", "enum": RESULTS}},
    "required": ["rules", "papers", "clues", "left_out", "result"]}}

MARK = {"type": "object", "properties": {
    "id": {"type": "string"}, "real_rule": {"type": "boolean"},
    "mark": {"type": "string", "enum": list(RULE_MARKS + PAPER_MARKS)},
    "facts": {"type": "array", "items": {"type": "string"}},
    "why": {"type": "string"}, "question": {"type": "string"}},
    "required": ["id", "real_rule", "mark", "facts", "why", "question"]}
AGAIN_REPORT = {"name": "report", "description": "Give your mark for each disputed item.", "input_schema": {
    "type": "object", "properties": {"items": {"type": "array", "items": MARK}}, "required": ["items"]}}
SKEPTIC_REPORT = {"name": "report", "description": "Give your own marks, any missed items, and any conflict.", "input_schema": {
    "type": "object", "properties": {
        "marks": {"type": "array", "items": MARK},
        "missed": {"type": "array", "items": {"type": "object", "properties": {
            "line": {"type": "string"}, "words": {"type": "string"},
            "kind": {"type": "string", "enum": ["rule", "paper"]},
            "mark": {"type": "string", "enum": list(RULE_MARKS + PAPER_MARKS)},
            "facts": {"type": "array", "items": {"type": "string"}},
            "why": {"type": "string"}, "question": {"type": "string"}},
            "required": ["line", "words", "kind", "mark", "facts", "why", "question"]}},
        "conflict": {"type": "string"}},
    "required": ["marks", "missed", "conflict"]}}


def _plain(text):
    return re.sub(r"[\W_]+", "", text.lower())


def right_result(report):
    """What the marks add up to."""
    rules, papers = [r["mark"] for r in report["rules"]], [p["mark"] for p in report["papers"]]
    if "fail" in rules:
        return "not_eligible"
    if "unknown" in rules + papers:
        return "not_confirmed"
    return "can_be_eligible" if "fixable" in rules or "missing" in papers else "eligible"


def number_facts(people):
    """Split the user's words into numbered facts. Never change the words."""
    facts, buf, i = [], [], 0
    text = people or ""
    while i < len(text):
        ch = text[i]
        if ch == "\n":
            piece = "".join(buf).strip()
            if piece:
                facts.append(piece)
            buf = []
            i += 1
            continue
        buf.append(ch)
        sofar = "".join(buf)
        split = ch == "।"
        if ch in ".?!":
            abbrev = ch == "." and any(sofar.endswith(a) for a in STOP)
            inside = ch == "." and i > 0 and i + 1 < len(text) and text[i - 1].isdigit() and text[i + 1].isdigit()
            split = not abbrev and not inside
        if split:
            piece = sofar.strip()
            if piece:
                facts.append(piece)
            buf = []
        i += 1
    piece = "".join(buf).strip()
    if piece:
        facts.append(piece)
    return {f"F{n}": fact for n, fact in enumerate(facts, 1)}


def number_scheme(slug):
    scheme = read_scheme(slug)
    if "error" in scheme:
        return scheme
    out = dict(scheme)
    for key, prefix in (("eligibility", "E"), ("benefits", "B"), ("papers", "P")):
        lines = [line.strip() for line in (scheme[key] or "").splitlines() if line.strip()]
        out[key] = {f"{prefix}{n}": line for n, line in enumerate(lines, 1)}
    return out


def _scheme_lines(scheme):
    lines = {}
    for key in ("eligibility", "benefits", "papers"):
        value = scheme[key]
        if isinstance(value, dict):
            lines.update(value)
    return lines


def _scheme_text(scheme, how=True):
    parts = [scheme.get("name") or "", scheme.get("about") or ""]
    for key in ("eligibility", "benefits", "papers"):
        value = scheme[key]
        parts.append(" ".join(value.values()) if isinstance(value, dict) else (value or ""))
    if how:
        parts.append(scheme.get("how_to_apply") or "")
    return " ".join(parts)


def _facts_text(facts):
    return "\n".join(f"{k}: {v}" for k, v in facts.items()) or "(none)"


def _clean_fact(value):
    """'F1: some text' becomes 'F1'."""
    return str(value).split(":", 1)[0].strip()


def _clean_facts(item):
    item["facts"] = [_clean_fact(f) for f in item.get("facts") or []]


def _bad_facts(item, facts):
    _clean_facts(item)
    problems = [f"This fact number does not exist: {f}" for f in item.get("facts") or [] if f not in facts]
    if item.get("mark") in PROOF and not item.get("facts"):
        problems.append(f"This mark needs the F numbers that prove it: {item.get('words') or item.get('id')}")
    return problems


def _rule_not_needed(item, kind):
    """A rule marked not_needed is not a real rule. Code fixes it and does not send the report back."""
    if kind == "rule" and item.get("mark") == "not_needed":
        item["real_rule"] = False
        item["mark"] = "unknown"


def _wrong_kind(kind, mark):
    if kind == "rule" and mark not in RULE_MARKS:
        return True
    if kind == "paper" and mark not in PAPER_MARKS:
        return True
    return False


def check_rule_report(report, scheme, facts):
    """Code's lock: no invented rules, and unknown can never become eligible."""
    problems = [f"'{k}' is missing" for k in ("rules", "papers", "clues", "left_out", "result") if k not in report]
    if problems:
        return problems
    whole = _plain(" ".join(
        (" ".join(scheme[k].values()) if isinstance(scheme[k], dict) else (scheme[k] or ""))
        for k in ("eligibility", "benefits", "papers", "how_to_apply")))
    lines = _scheme_lines(scheme)
    failed = any(r["mark"] == "fail" for r in report["rules"])
    for x in report["rules"] + report["papers"] + report["clues"]:
        if not _plain(x["words"]) or _plain(x["words"]) not in whole:
            problems.append(f"These words are not in the scheme, copy them exactly: {x['words']}")
        if x.get("mark") == "unknown" and not x.get("question") and not failed:
            problems.append(f"Marked unknown but there is no question: {x['words']}")
    for x in report["rules"] + report["papers"]:
        if x.get("line") not in lines:
            problems.append(f"The line number does not exist: {x.get('line')}")
        elif _plain(x["words"]) not in _plain(lines[x["line"]]):
            problems.append(f"These words are not inside {x['line']}: {x['words']}")
        problems += _bad_facts(x, facts)
    used = {x.get("line") for x in report["rules"] + report["papers"]} | {x.get("line") for x in report["left_out"]}
    for line in list(scheme["eligibility"]) + list(scheme["papers"]):
        if line not in used:
            problems.append(f"{line} is neither in the report nor in left_out")
    if scheme["eligibility"] and not report["rules"]:
        problems.append("The scheme has rules but you listed none")
    if scheme["papers"] and not report["papers"]:
        problems.append("The scheme asks for papers but you listed none")
    if not problems and report["result"] != right_result(report):
        problems.append(f"Your marks add up to {right_result(report)}, but you wrote {report['result']}. Check the marks again, then fix what is wrong")
    return problems


def rule_agent(slug, people, log=print):
    scheme = number_scheme(slug)
    if "error" in scheme:
        return None
    facts = number_facts(people)
    return run_agent(
        role="Rule agent", goal="Prove whether this person meets each rule and paper.",
        uses="read_scheme, calculator", limits="6 turns for this scheme",
        report="the result for each rule and paper with its exact words, line, facts, any clues, left_out, and the final result",
        skill_name="rule",
        task=f"Scheme to check: {slug}\n\nWhat we know about the people:\n{_facts_text(facts)}",
        tools=[READ, CALCULATOR, RULE_REPORT], do={"read_scheme": number_scheme, "calculator": calculator},
        check=lambda r: check_rule_report(r, scheme, facts), max_turns=6, log=log)


def look_again(slug, people, disputes, log=print):
    scheme = number_scheme(slug)
    if "error" in scheme:
        return None
    facts = number_facts(people)
    kinds = {d["id"]: d["kind"] for d in disputes}
    lines = []
    for d in disputes:
        lines.append(
            f"id: {d['id']}\nline: {d['line']}\nwords: {d['words']}\n"
            f"Rule mark: {d.get('rule_mark') or '(none)'}\nSkeptic mark: {d.get('skeptic_mark') or '(none)'}\n"
            f"Rule facts: {', '.join(d.get('rule_facts') or []) or '(none)'}\n"
            f"Skeptic facts: {', '.join(d.get('skeptic_facts') or []) or '(none)'}")
    wanted = set(kinds)

    def check(r):
        problems, seen = [], set()
        for x in r.get("items") or []:
            if kinds.get(x.get("id")) == "paper":
                x["real_rule"] = True
            _rule_not_needed(x, kinds.get(x.get("id")))
            if x.get("id") not in wanted:
                problems.append(f"This id is not in the disputes: {x.get('id')}")
            seen.add(x.get("id"))
            problems += _bad_facts(x, facts)
            if _wrong_kind(kinds.get(x.get("id")), x.get("mark")):
                problems.append(f"This mark is the wrong kind for {x.get('id')}: {x.get('mark')}")
            if x.get("real_rule") is not False and x.get("mark") == "unknown" and not x.get("question"):
                problems.append(f"Marked unknown but there is no question: {x.get('id')}")
        for i in wanted:
            if i not in seen:
                problems.append(f"This dispute id is missing: {i}")
        return problems

    return run_agent(
        role="Rule agent", goal="Look again at the disputed rules and papers, from the scheme and the facts.",
        uses="read_scheme, calculator", limits="4 turns",
        report="one entry per dispute id, with real_rule, mark, facts, why and question",
        skill_name="rule",
        task=f"Scheme to check: {slug}\n\nWhat we know about the people:\n{_facts_text(facts)}\n\nLook again only at these disputed items:\n\n"
             + "\n\n".join(lines),
        tools=[READ, CALCULATOR, AGAIN_REPORT], do={"read_scheme": number_scheme, "calculator": calculator},
        check=check, max_turns=4, log=log)


def skeptic_agent(slug, people, items, log=print):
    scheme = number_scheme(slug)
    if "error" in scheme:
        return None
    facts = number_facts(people)
    kinds = {x["id"]: x["kind"] for x in items}
    listed = "\n".join(f"id: {x['id']}  line: {x['line']}  kind: {x['kind']}  words: {x['words']}" for x in items)
    lines = _scheme_lines(scheme)
    named = _plain(_scheme_text(scheme, how=True))

    def check(r):
        problems, seen = [], set()
        for x in r.get("marks") or []:
            if kinds.get(x.get("id")) == "paper":
                x["real_rule"] = True
            _rule_not_needed(x, kinds.get(x.get("id")))
            if x.get("id") not in kinds:
                problems.append(f"This id is not in the list: {x.get('id')}")
            seen.add(x.get("id"))
            problems += _bad_facts(x, facts)
            if _wrong_kind(kinds.get(x.get("id")), x.get("mark")):
                problems.append(f"This mark is the wrong kind for {x.get('id')}: {x.get('mark')}")
            if x.get("real_rule") and x.get("mark") == "unknown" and not x.get("question"):
                problems.append(f"Marked unknown but there is no question: {x.get('id')}")
        for i in kinds:
            if i not in seen:
                problems.append(f"This id is missing: {i}")
        for x in r.get("missed") or []:
            if x.get("kind") == "paper":
                x["real_rule"] = True
            _rule_not_needed(x, x.get("kind"))
            if x.get("line") not in lines:
                problems.append(f"The line number does not exist: {x.get('line')}")
            elif not _plain(x.get("words") or "") or _plain(x["words"]) not in _plain(lines[x["line"]]):
                problems.append(f"These missed words are not inside {x.get('line')}: {x.get('words')}")
            problems += _bad_facts(x, facts)
            if _wrong_kind(x.get("kind"), x.get("mark")):
                problems.append(f"This mark is the wrong kind for a {x.get('kind')}: {x.get('mark')}")
            if x.get("real_rule") is not False and x.get("mark") == "unknown" and not x.get("question"):
                problems.append(f"Marked unknown but there is no question: {x.get('words')}")
        conflict = (r.get("conflict") or "").strip()
        if conflict and _plain(conflict) not in named:
            log(f"  [code] dropped conflict words that are not exact: {conflict}")
            r["conflict"] = ""
        return problems

    return run_agent(
        role="Skeptic agent", goal="Mark every listed rule and paper yourself, from the scheme and the facts.",
        uses="read_scheme, calculator", limits="6 turns for this scheme",
        report="your marks for each id, any missed rules or papers, and any conflict",
        skill_name="skeptic",
        task=f"Scheme to check: {slug}\n\nWhat we know about the people:\n{_facts_text(facts)}\n\n"
             f"Mark these rules and papers. They have no marks yet:\n{listed or '(none)'}",
        tools=[READ, CALCULATOR, SKEPTIC_REPORT], do={"read_scheme": number_scheme, "calculator": calculator},
        check=check, max_turns=6, log=log)


def compare(report, skeptic):
    """Items where the marks differ, where real_rule is false, or that the Skeptic found missing."""
    by_id = {}
    for x in report.get("rules") or []:
        by_id[x["id"]] = {**x, "kind": "rule"}
    for x in report.get("papers") or []:
        by_id[x["id"]] = {**x, "kind": "paper"}
    disputes = []
    for m in skeptic.get("marks") or []:
        item = by_id.get(m["id"])
        if not item:
            continue
        if m["mark"] != item["mark"] or not m.get("real_rule"):
            disputes.append({
                "id": m["id"], "line": item.get("line", ""), "words": item["words"], "kind": item["kind"],
                "rule_mark": item["mark"], "skeptic_mark": m["mark"],
                "rule_facts": item.get("facts") or [], "skeptic_facts": m.get("facts") or [],
                "rule_real": True, "skeptic_real": m.get("real_rule"),
                "rule_question": item.get("question") or "", "skeptic_question": m.get("question") or "",
                "rule_why": item.get("why") or "", "skeptic_why": m.get("why") or "", "missed": False})
    for n, m in enumerate(skeptic.get("missed") or [], 1):
        disputes.append({
            "id": f"M{n}", "line": m.get("line", ""), "words": m["words"], "kind": m["kind"],
            "rule_mark": "", "skeptic_mark": m["mark"],
            "rule_facts": [], "skeptic_facts": m.get("facts") or [],
            "rule_real": True, "skeptic_real": True,
            "rule_question": "", "skeptic_question": m.get("question") or "",
            "rule_why": "", "skeptic_why": m.get("why") or "", "missed": True,
            "about": "", "mark": m["mark"], "facts": m.get("facts") or [], "why": m.get("why") or "",
            "question": m.get("question") or ""})
    return disputes


def _ask(words, *questions):
    for q in questions:
        if q:
            return q
    return f"Can you confirm this: {words}?"


def double_check(slug, people, report, log=print):
    report = {"rules": [dict(x) for x in report.get("rules") or []],
              "papers": [dict(x) for x in report.get("papers") or []],
              "clues": list(report.get("clues") or []),
              "left_out": list(report.get("left_out") or []),
              "result": report.get("result")}
    for n, x in enumerate(report["rules"], 1):
        x["id"] = f"R{n}"
    for n, x in enumerate(report["papers"], 1):
        x["id"] = f"P{n}"
    items = [{"id": x["id"], "line": x.get("line", ""), "words": x["words"], "kind": "rule"} for x in report["rules"]]
    items += [{"id": x["id"], "line": x.get("line", ""), "words": x["words"], "kind": "paper"} for x in report["papers"]]
    skeptic = skeptic_agent(slug, people, items, log)
    if not skeptic:
        for x in report["rules"] + report["papers"]:
            if x["mark"] in PROOF:
                x["mark"] = "unknown"
                if not x.get("question"):
                    x["question"] = _ask(x["words"])
        report["result"] = right_result(report)
        return report

    disputes = compare(report, skeptic)
    first = list(disputes)
    sk = {m["id"]: m for m in skeptic["marks"]}
    agreed_fail = any(r["mark"] == "fail" and sk.get(r["id"], {}).get("mark") == "fail" and sk.get(r["id"], {}).get("real_rule")
                      for r in report["rules"])
    now = {d["id"]: {"mark": d["rule_mark"], "facts": d["rule_facts"], "why": d["rule_why"],
                     "question": d["rule_question"], "real_rule": True} for d in disputes}
    if not agreed_fail:
        for _ in range(2):
            if not disputes:
                break
            again = look_again(slug, people, disputes, log)
            if not again:
                break
            got = {x["id"]: x for x in again["items"]}
            now.update(got)
            nxt = []
            for d in disputes:
                a, s_mark, s_real = got.get(d["id"]), d["skeptic_mark"], d["skeptic_real"]
                if not a:
                    nxt.append(d)
                    continue
                if a["mark"] != s_mark or bool(a.get("real_rule")) != bool(s_real):
                    nxt.append({**d, "rule_mark": a["mark"], "rule_facts": a.get("facts") or [],
                                "rule_question": a.get("question") or "", "rule_why": a.get("why") or "",
                                "rule_real": a.get("real_rule")})
            disputes = nxt

    def decide(d):
        a = now.get(d["id"]) or {}
        rule_mark, skeptic_mark = a.get("mark") or d["rule_mark"], d["skeptic_mark"]
        rule_real, skeptic_real = a.get("real_rule", True), d["skeptic_real"]
        if rule_real is False and skeptic_real is False:
            return None
        if rule_mark and rule_mark == skeptic_mark:
            return {"mark": rule_mark, "facts": a.get("facts") or d["rule_facts"],
                    "why": a.get("why") or d["rule_why"], "question": a.get("question") or d["rule_question"],
                    "real_rule": rule_real}
        return {"mark": "unknown", "facts": [], "why": a.get("why") or d["skeptic_why"] or d["rule_why"],
                "question": _ask(d["words"], a.get("question"), d["skeptic_question"], d["rule_question"]),
                "real_rule": True}

    keep_r, keep_p = [], []
    decided = {d["id"]: decide(d) for d in first if not d["missed"]}
    for x in report["rules"]:
        if x["id"] in decided:
            choice = decided[x["id"]]
            if choice is None:
                continue
            x.update(choice)
        keep_r.append(x)
    for x in report["papers"]:
        if x["id"] in decided:
            choice = decided[x["id"]]
            if choice is None:
                continue
            x.update(choice)
        keep_p.append(x)
    report["rules"], report["papers"] = keep_r, keep_p
    for d in first:
        if not d["missed"]:
            continue
        choice = decide(d)
        if choice is None:
            continue
        item = {"line": d["line"], "words": d["words"], "about": "", **choice}
        (report["rules"] if d["kind"] == "rule" else report["papers"]).append(item)

    conflict = (skeptic.get("conflict") or "").strip()
    if conflict:
        report["clues"].append({"kind": "conflict", "words": conflict})
    report["result"] = right_result(report)
    if any(r["mark"] == "fail" for r in report["rules"]):
        for x in report["rules"] + report["papers"]:
            x["question"] = ""
    if conflict and report["result"] in ("eligible", "can_be_eligible"):
        report["result"] = "not_confirmed"

    final = {x["id"]: x["mark"] for x in report["rules"] + report["papers"] if x.get("id")}
    for d in first:
        if d["missed"]:
            end = next((x["mark"] for x in report["rules"] + report["papers"] if x["words"] == d["words"] and x.get("line") == d["line"]), "removed")
        else:
            end = final.get(d["id"], "removed")
        log(f"  [code] dispute: {d['words'][:80]} | Rule: {d['rule_mark'] or '(none)'} | Skeptic: {d['skeptic_mark']} | final: {end}")
    return report
