"""The engine that runs an agent, and the Rule agent."""
import json, os, re, sys, time, urllib.error, urllib.request
from schemes import read_scheme

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6  # dollars per token
spent = {"in": 0, "out": 0, "cost": 0.0}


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


def _item(words, marks):
    return {"type": "array", "items": {"type": "object", "properties": {
        "words": {"type": "string", "description": words}, "mark": {"type": "string", "enum": marks},
        "about": {"type": "string", "description": "which person this is about"},
        "why": {"type": "string", "description": "the detail that decided it, in 12 words or less"},
        "question": {"type": "string", "description": "when unknown: a short Yes/No question for the user. Otherwise leave it empty"}},
        "required": ["words", "mark", "about", "why", "question"]}}


RULE_REPORT = {"name": "report", "description": "Give your final result for this scheme.", "input_schema": {
    "type": "object", "properties": {
        "rules": _item("exact words of the rule, copied from the scheme", ["pass", "fail", "fixable", "unknown"]),
        "papers": _item("exact words of the paper, copied from the scheme", ["have", "missing", "unknown", "not_needed"]),
        "clues": {"type": "array", "description": "usually empty", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["paper", "elsewhere"]},
            "words": {"type": "string", "description": "exact words from the scheme"}}, "required": ["kind", "words"]}},
        "result": {"type": "string", "enum": RESULTS}},
    "required": ["rules", "papers", "clues", "result"]}}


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


def check_rule_report(report, scheme):
    """Code's lock: no invented rules, and unknown can never become eligible."""
    problems = [f"'{k}' is missing" for k in ("rules", "papers", "clues", "result") if k not in report]
    if problems:
        return problems
    whole = _plain(" ".join(scheme[k] for k in ("eligibility", "benefits", "papers", "how_to_apply")))
    failed = any(r["mark"] == "fail" for r in report["rules"])
    for x in report["rules"] + report["papers"] + report["clues"]:
        if not _plain(x["words"]) or _plain(x["words"]) not in whole:
            problems.append(f"These words are not in the scheme, copy them exactly: {x['words']}")
        if x.get("mark") == "unknown" and not x.get("question") and not failed:
            problems.append(f"Marked unknown but there is no question: {x['words']}")
    if scheme["eligibility"] and not report["rules"]:
        problems.append("The scheme has rules but you listed none")
    if scheme["papers"] and not report["papers"]:
        problems.append("The scheme asks for papers but you listed none")
    if not problems and report["result"] != right_result(report):
        problems.append(f"Your marks add up to {right_result(report)}, but you wrote {report['result']}. Check the marks again, then fix what is wrong")
    return problems


def rule_agent(slug, people, log=print):
    scheme = read_scheme(slug)
    if "error" in scheme:
        return None
    return run_agent(
        role="Rule agent", goal="Prove whether this person meets each rule and paper.",
        uses="read_scheme, calculator", limits="6 turns for this scheme",
        report="the result for each rule and paper with its exact words, any clues, and the final result",
        skill_name="rule", task=f"Scheme to check: {slug}\n\nWhat we know about the people:\n{people}",
        tools=[READ, CALCULATOR, RULE_REPORT], do={"read_scheme": read_scheme, "calculator": calculator},
        check=lambda r: check_rule_report(r, scheme), max_turns=6, log=log)
