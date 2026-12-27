"""The engine that runs an agent, and the Rule agent."""
import hashlib, http.client, json, os, re, sys, threading, time, urllib.error, urllib.request
from schemes import read_scheme

if hasattr(sys.stdout, "reconfigure"):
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


def ask_ai(system, messages, tools, effort=""):
    """Tests may set SAVE_AI to a folder. Then the same question is never paid for twice. The website never sets it."""
    folder = os.environ.get("SAVE_AI")
    if not folder:
        return _ask_ai(system, messages, tools, effort)
    key = hashlib.sha256(json.dumps([MODEL, system, messages, tools] + ([effort] if effort else []), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    path = os.path.join(folder, key[:40] + ".json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    reply = _ask_ai(system, messages, tools, effort)
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(reply, f, ensure_ascii=False)
    return reply


SILENT = 15  # seconds without a new word. Then the reply is stuck, and the question is sent again
SEARCHING = 45  # the same, when the AI may be reading websites
TRIES = 6
CONNECT = 4  # seconds to open the connection. A good one needs less than 1


class _Quick(http.client.HTTPSConnection):
    """Gives up quickly on a connection that does not open. After that, the longer wait for words counts."""

    def connect(self):
        wait, self.timeout = self.timeout, CONNECT
        try:
            super().connect()
        finally:
            self.timeout = wait
        self.sock.settimeout(wait)


class _QuickHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_Quick, request, context=self._context)


_open = urllib.request.build_opener(_QuickHandler()).open
tell = None  # the website on your own computer prints problems with the AI here


class Stuck(Exception):
    pass


def _pay(u):
    new, saved = u.get("cache_creation_input_tokens") or 0, u.get("cache_read_input_tokens") or 0
    with _count:
        spent["in"] += (u.get("input_tokens") or 0) + new + saved
        spent["out"] += u.get("output_tokens") or 0
        spent["cost"] += ((u.get("input_tokens") or 0) + new * 1.25 + saved * 0.1) * PRICE_IN + (u.get("output_tokens") or 0) * PRICE_OUT


def _read(lines, silent):
    """Put the reply together word by word. Raises Stuck when no new word comes for too long."""
    blocks, texts, usage, reply, last = {}, {}, {}, {}, time.time()
    try:
        for raw in lines:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            e = json.loads(line[5:])
            kind = e.get("type")
            if kind == "ping":
                if time.time() - last > silent:
                    raise Stuck("only empty signals came")
                continue
            last = time.time()
            if kind == "message_start":
                reply = e["message"]
                usage.update(reply.get("usage") or {})
            elif kind == "content_block_start":
                blocks[e["index"]], texts[e["index"]] = dict(e["content_block"]), ""
            elif kind == "content_block_delta":
                block, d = blocks[e["index"]], e["delta"]
                if d["type"] == "text_delta":
                    block["text"] = (block.get("text") or "") + d["text"]
                elif d["type"] == "input_json_delta":
                    texts[e["index"]] += d["partial_json"]
                elif d["type"] == "citations_delta":
                    block["citations"] = (block.get("citations") or []) + [d["citation"]]
                elif d["type"] == "thinking_delta":
                    block["thinking"] = (block.get("thinking") or "") + d["thinking"]
                elif d["type"] == "signature_delta":
                    block["signature"] = d["signature"]
            elif kind == "content_block_stop":
                if texts.get(e["index"]):
                    try:
                        blocks[e["index"]]["input"] = json.loads(texts[e["index"]])
                    except ValueError:
                        blocks[e["index"]]["input"] = {}  # cut off in the middle. The agent is asked to report again
            elif kind == "message_delta":
                reply["stop_reason"] = (e.get("delta") or {}).get("stop_reason")
                usage.update({k: v for k, v in (e.get("usage") or {}).items() if v is not None})
            elif kind == "message_stop":
                reply["content"], reply["usage"] = [blocks[n] for n in sorted(blocks)], usage
                return reply
            elif kind == "error":
                raise Stuck((e.get("error") or {}).get("message") or "the AI stopped")
        raise Stuck("the reply ended too early")
    finally:
        if usage:
            _pay(usage)


def _ask_ai(system, messages, tools, effort=""):
    # caching: text the AI has already read is charged at a tenth of the price
    keep = {"cache_control": {"type": "ephemeral"}}
    last = messages[-1]["content"]
    last = [{"type": "text", "text": last}] if isinstance(last, str) else last
    sent = messages[:-1] + [{"role": "user", "content": last[:-1] + [{**last[-1], **keep}]}]
    # without this, a long report comes only when all of it is written, and good work looks like silence
    tools = [{**x, "eager_input_streaming": True} if "input_schema" in x else x for x in tools]
    body = json.dumps({"model": MODEL, "max_tokens": 8000, "stream": True, "system": [{"type": "text", "text": system, **keep}],
                       "messages": sent, "tools": tools,
                       "thinking": {"type": "adaptive", "display": "summarized"},  # its thinking is sent too, so it does not look like silence
                       **({"output_config": {"effort": effort}} if effort else {})}).encode()
    headers = {"content-type": "application/json", "x-api-key": api_key(), "anthropic-version": "2023-06-01"}
    silent = SEARCHING if any(str(x.get("type") or "").startswith("web_search") for x in tools) else SILENT
    for attempt in range(1, TRIES + 1):
        began, wait, patient = time.time(), 1, silent * min(attempt, 3)  # each new try waits longer, so slow work is never cut again and again
        try:
            with _open(urllib.request.Request(API, body, headers), timeout=patient) as answer:
                return _read(answer, patient)
        except urllib.error.HTTPError as e:
            problem = f"AI error {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
            if e.code not in (429, 500, 502, 503, 529) or attempt == TRIES:
                raise RuntimeError(problem)
            told = (e.headers or {}).get("retry-after") or ""
            wait = min(int(told), 30) if told.isdecimal() else 2 * attempt
        except (Stuck, OSError, ValueError, http.client.HTTPException) as e:  # OSError: no connection, or silence
            problem = f"the AI was silent: {type(e).__name__}: {e}"
            if attempt == TRIES:
                raise RuntimeError(f"No answer from the AI after {TRIES} tries: {e}")
        if tell:
            tell(f"  [code] try {attempt}, after {time.time() - began:.0f} s: {problem[:140]}. Asking again")
        time.sleep(wait)


def _from_text(value, opening):
    """A list or an object that arrived as text. Returns None when it cannot be read."""
    start = value.find(opening)
    if start < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(value[start:])[0]
    except ValueError:
        return None


def fix_shape(value, schema, name="report"):
    """Bring a report to the shape its tool asks for. Returns the value and what could not be fixed."""
    kind = schema.get("type")
    if kind == "array":
        if value is None:
            value = []
        if isinstance(value, str):
            value = [] if not value.strip() else _from_text(value, "[")
        if isinstance(value, dict):
            value = [value]
        if not isinstance(value, list):
            return [], [f"{name} must be a list"]
        out, problems = [], []
        for n, item in enumerate(value, 1):
            item, bad = fix_shape(item, schema.get("items") or {}, f"{name} number {n}")
            out.append(item)
            problems += bad
        return out, problems
    if kind == "object":
        if isinstance(value, str):
            value = _from_text(value, "{")
        if not isinstance(value, dict):
            return {}, [f"{name} must be an object"]
        problems = []
        for key, inner in (schema.get("properties") or {}).items():
            if key in value:
                value[key], bad = fix_shape(value[key], inner, key)
                problems += bad
        return value, problems
    if kind == "boolean" and isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1"), []
    if kind == "string" and value is None:
        return "", []
    if kind == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value), []
    return value, []


def _check_report(block, tools, check):
    schema = next(t["input_schema"] for t in tools if t["name"] == "report")
    block["input"], problems = fix_shape(block["input"], schema)
    if problems:
        return problems
    try:
        return check(block["input"])
    except Exception as e:
        return [f"The report could not be read ({type(e).__name__}: {e}). Send the whole report again in the right shape"]


def run_agent(role, goal, uses, limits, report, skill_name, task, tools, do, check, max_turns, log=print, effort=""):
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
        reply = ask_ai(system, messages, tools, **({"effort": effort} if effort else {}))
        messages.append({"role": "assistant", "content": reply["content"]})
        results = []
        for block in reply["content"]:
            if block["type"] == "text" and block["text"].strip():
                log(f"  [{role}] thinks: {block['text'].strip()}")
            if block["type"] != "tool_use":
                continue
            if block["name"] == "report":
                problems = _check_report(block, tools, check)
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
PROOF = ("pass", "fail", "fixable")
RULE_MARKS = ("pass", "fail", "fixable", "unknown")
PAPER_MARKS = ("needed", "not_needed")
STOP = ("Rs.", "No.", "Dr.", "Mr.", "Mrs.")
GROUP = {"type": "string", "description": "the same name for choices where any one is enough. Otherwise empty"}
GOOD = {"type": "string", "enum": ["", "yes", "no"], "description": "when unknown: the answer that meets the rule"}
CHANGE = {"type": "boolean", "description": "true when the person could honestly change a wrong answer"}


def _rule_item():
    return {"type": "object", "properties": {
        "line": {"type": "string", "description": "the line number, such as E1 or P1"},
        "words": {"type": "string", "description": "exact words of the rule, copied from the scheme"},
        "mark": {"type": "string", "enum": list(RULE_MARKS)},
        "facts": {"type": "array", "items": {"type": "string"}, "description": "the F numbers that prove this mark"},
        "about": {"type": "string", "description": "which person this is about"},
        "why": {"type": "string", "description": "the detail that decided it, in 12 words or less"},
        "question": {"type": "string", "description": "when unknown: a short Yes/No question for the user. Otherwise leave it empty"},
        "group": GROUP, "good_answer": GOOD, "can_change": CHANGE},
        "required": ["line", "words", "mark", "facts", "about", "why", "question", "group", "good_answer", "can_change"]}


def _paper_item():
    return {"type": "object", "properties": {
        "line": {"type": "string", "description": "the line number, such as E1 or P1"},
        "words": {"type": "string", "description": "exact words of the paper, copied from the scheme"},
        "about": {"type": "string", "description": "which person this is about"},
        "mark": {"type": "string", "enum": list(PAPER_MARKS)},
        "why": {"type": "string", "description": "the detail that decided it, in 12 words or less"}},
        "required": ["line", "words", "about", "mark", "why"]}


RULE_REPORT = {"name": "report", "description": "Give your marks for this scheme.", "input_schema": {
    "type": "object", "properties": {
        "rules": {"type": "array", "items": _rule_item()},
        "papers": {"type": "array", "items": _paper_item()},
        "clues": {"type": "array", "description": "usually empty", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["paper", "elsewhere"]},
            "words": {"type": "string", "description": "exact words from the scheme"}}, "required": ["kind", "words"]}},
        "left_out": {"type": "array", "items": {"type": "object", "properties": {
            "line": {"type": "string"}, "reason": {"type": "string"}}, "required": ["line", "reason"]}}},
    "required": ["rules", "papers", "clues", "left_out"]}}

MARK = {"type": "object", "properties": {
    "id": {"type": "string"}, "real_rule": {"type": "boolean"},
    "mark": {"type": "string", "enum": list(RULE_MARKS + PAPER_MARKS)},
    "facts": {"type": "array", "items": {"type": "string"}},
    "why": {"type": "string"}, "question": {"type": "string"}, "about": {"type": "string"},
    "group": GROUP, "good_answer": GOOD, "can_change": CHANGE},
    "required": ["id", "real_rule", "mark", "why", "group"]}
AGAIN_REPORT = {"name": "report", "description": "Give your mark for each disputed item.", "input_schema": {
    "type": "object", "properties": {"items": {"type": "array", "items": MARK}}, "required": ["items"]}}
SKEPTIC_REPORT = {"name": "report", "description": "Give your own marks and any missed items.", "input_schema": {
    "type": "object", "properties": {
        "marks": {"type": "array", "items": MARK},
        "missed": {"type": "array", "items": {"type": "object", "properties": {
            "line": {"type": "string"}, "words": {"type": "string"},
            "kind": {"type": "string", "enum": ["rule", "paper"]},
            "mark": {"type": "string", "enum": list(RULE_MARKS + PAPER_MARKS)},
            "facts": {"type": "array", "items": {"type": "string"}},
            "why": {"type": "string"}, "question": {"type": "string"}, "about": {"type": "string"},
            "group": GROUP, "good_answer": GOOD, "can_change": CHANGE, "real_rule": {"type": "boolean"}},
            "required": ["line", "words", "kind", "mark", "why", "group"]}}},
    "required": ["marks", "missed"]}}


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


EXTRA = {}  # rules found on official websites, for schemes whose own text shows a clue: {slug: [line]}


def number_scheme(slug):
    scheme = read_scheme(slug)
    if "error" in scheme:
        return scheme
    out = dict(scheme)
    for key, prefix in (("eligibility", "E"), ("benefits", "B"), ("papers", "P")):
        lines = [line.strip() for line in (scheme[key] or "").splitlines() if line.strip()]
        if key == "eligibility":
            lines += EXTRA.get(slug) or []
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


def _clean_line(item):
    """'E1: some text' becomes 'E1'."""
    raw = str(item.get("line") or "")
    found = re.match(r"\s*([EBP]\d+)", raw, re.I)
    if found:
        item["line"] = found.group(1).upper()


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


def _open_groups(items):
    """Groups where one choice passes. Their other choices need no question."""
    return {x.get("group") for x in items if x.get("mark") == "pass" and x.get("group")}


def _really_failed(items):
    """A failed choice does not count when another choice in its group has not failed."""
    alive = {x.get("group") for x in items if x.get("group") and x.get("mark") != "fail"}
    return any(x.get("mark") == "fail" and x.get("group") not in alive for x in items)


def _need_unknown(item, failed=False, passed=()):
    if item.get("group") and item.get("group") in passed:
        return []
    if item.get("real_rule") is False or item.get("mark") != "unknown" or failed:
        return []
    problems = []
    if not item.get("question"):
        problems.append(f"Marked unknown but there is no question: {item.get('words') or item.get('id')}")
    if item.get("good_answer") not in ("yes", "no"):
        problems.append(f"Marked unknown but there is no good_answer: {item.get('words') or item.get('id')}")
    return problems


def check_rule_report(report, scheme, facts):
    """Code's lock: no invented rules, and unknown can never become eligible."""
    problems = [f"'{k}' is missing" for k in ("rules", "papers", "clues", "left_out") if k not in report]
    if problems:
        return problems
    whole = _plain(" ".join(
        (" ".join(scheme[k].values()) if isinstance(scheme[k], dict) else (scheme[k] or ""))
        for k in ("eligibility", "benefits", "papers", "how_to_apply")))
    lines = _scheme_lines(scheme)
    for x in report["rules"] + report["papers"] + report["left_out"]:
        _clean_line(x)
    failed, passed = _really_failed(report["rules"]), _open_groups(report["rules"])
    for x in report["rules"] + report["papers"] + report["clues"]:
        if not _plain(x["words"]) or _plain(x["words"]) not in whole:
            problems.append(f"These words are not in the scheme, copy them exactly: {x['words']}")
    for x in report["rules"]:
        problems += _need_unknown(x, failed, passed)
        if x.get("line") not in lines:
            problems.append(f"The line number does not exist: {x.get('line')}")
        elif _plain(x["words"]) not in _plain(lines[x["line"]]):
            problems.append(f"These words are not inside {x['line']}: {x['words']}")
        problems += _bad_facts(x, facts)
    for x in report["papers"]:
        if x.get("line") not in lines:
            problems.append(f"The line number does not exist: {x.get('line')}")
        elif _plain(x["words"]) not in _plain(lines[x["line"]]):
            problems.append(f"These words are not inside {x['line']}: {x['words']}")
        if x.get("mark") not in PAPER_MARKS:
            problems.append(f"This mark is the wrong kind for a paper: {x.get('mark')}")
    used = {x.get("line") for x in report["rules"] + report["papers"]} | {x.get("line") for x in report["left_out"]}
    for line in list(scheme["eligibility"]) + list(scheme["papers"]):
        if line not in used:
            problems.append(f"{line} is neither in the report nor in left_out")
    if scheme["eligibility"] and not report["rules"]:
        problems.append("The scheme has rules but you listed none")
    if scheme["papers"] and not report["papers"]:
        problems.append("The scheme asks for papers but you listed none")
    return problems


def rule_agent(slug, people, log=print):
    scheme = number_scheme(slug)
    if "error" in scheme:
        return None
    facts = number_facts(people)
    return run_agent(
        role="Rule agent", goal="Prove whether this person meets each rule and paper.",
        uses="read_scheme, calculator", limits="6 turns for this scheme",
        report="the mark for each rule and paper with its exact words, line, facts, any clues, and left_out",
        skill_name="rule",
        task=f"Scheme to check: {slug}\n\nWhat we know about the people:\n{_facts_text(facts)}",
        tools=[READ, CALCULATOR, RULE_REPORT], do={"read_scheme": number_scheme, "calculator": calculator},
        check=lambda r: check_rule_report(r, scheme, facts), max_turns=6, log=log)


def look_again(slug, people, disputes, log=print, passed=()):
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
            f"Skeptic facts: {', '.join(d.get('skeptic_facts') or []) or '(none)'}\n"
            f"Rule group: {d.get('rule_group') or '(none)'}\nSkeptic group: {d.get('skeptic_group') or '(none)'}")
    wanted = set(kinds)

    def check(r):
        problems, seen = [], set()
        fine = set(passed) | _open_groups(r.get("items") or [])
        for x in r.get("items") or []:
            x.setdefault("real_rule", True)
            _rule_not_needed(x, kinds.get(x.get("id")))
            if x.get("id") not in wanted:
                problems.append(f"This id is not in the disputes: {x.get('id')}")
            seen.add(x.get("id"))
            problems += _bad_facts(x, facts)
            if _wrong_kind(kinds.get(x.get("id")), x.get("mark")):
                problems.append(f"This mark is the wrong kind for {x.get('id')}: {x.get('mark')}")
            problems += _need_unknown(x, passed=fine)
        for i in wanted:
            if i not in seen:
                problems.append(f"This dispute id is missing: {i}")
        return problems

    return run_agent(
        role="Rule agent", goal="Look again at the disputed rules, from the scheme and the facts.",
        uses="read_scheme, calculator", limits="4 turns",
        report="one entry per dispute id, with real_rule, mark, facts, why, question, group, good_answer and can_change",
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

    def check(r):
        problems, seen = [], set()
        rules = [x for x in r.get("marks") or [] if kinds.get(x.get("id")) == "rule"]
        rules += [x for x in r.get("missed") or [] if x.get("kind") == "rule"]
        failed, passed = _really_failed(rules), _open_groups(rules)
        for x in r.get("marks") or []:
            x.setdefault("real_rule", True)
            kind = kinds.get(x.get("id"))
            if kind == "paper":
                x["real_rule"] = True
            _rule_not_needed(x, kind)
            if x.get("id") not in kinds:
                problems.append(f"This id is not in the list: {x.get('id')}")
            seen.add(x.get("id"))
            if kind == "rule":
                problems += _bad_facts(x, facts)
                problems += _need_unknown(x, failed, passed)
            if _wrong_kind(kind, x.get("mark")):
                problems.append(f"This mark is the wrong kind for {x.get('id')}: {x.get('mark')}")
        for i in kinds:
            if i not in seen:
                problems.append(f"This id is missing: {i}")
        kept = []
        for x in r.get("missed") or []:
            _clean_line(x)
            x.setdefault("real_rule", True)
            if x.get("kind") == "paper":
                x["real_rule"] = True
            _rule_not_needed(x, x.get("kind"))
            if x.get("line") not in lines or not _plain(x.get("words") or "") or _plain(x["words"]) not in _plain(lines.get(x.get("line"), "")):
                log(f"  [code] dropped missed item: {x.get('words')}")
                continue
            if x.get("kind") == "rule":
                problems += _bad_facts(x, facts)
                problems += _need_unknown(x, failed, passed)
            if _wrong_kind(x.get("kind"), x.get("mark")):
                problems.append(f"This mark is the wrong kind for a {x.get('kind')}: {x.get('mark')}")
            kept.append(x)
        r["missed"] = kept
        return problems

    return run_agent(
        role="Skeptic agent", goal="Mark every listed rule and paper yourself, from the scheme and the facts.",
        uses="read_scheme, calculator", limits="6 turns for this scheme",
        report="your marks for each id, and any missed rules or papers",
        skill_name="skeptic",
        task=f"Scheme to check: {slug}\n\nWhat we know about the people:\n{_facts_text(facts)}\n\n"
             f"Mark these rules and papers. They have no marks yet:\n{listed or '(none)'}",
        tools=[READ, CALCULATOR, SKEPTIC_REPORT], do={"read_scheme": number_scheme, "calculator": calculator},
        check=check, max_turns=6, log=log)


def compare(report, skeptic):
    """Rules where the marks differ, where real_rule is false, or that the Skeptic found missing."""
    by_id = {x["id"]: {**x, "kind": "rule"} for x in report.get("rules") or []}
    disputes = []
    for m in skeptic.get("marks") or []:
        item = by_id.get(m["id"])
        if not item:
            continue
        differ = m["mark"] != item["mark"] or not m.get("real_rule")
        if item.get("mark") == "unknown" and m.get("mark") == "unknown" and (item.get("good_answer") or "") != (m.get("good_answer") or ""):
            differ = True
        if differ:
            disputes.append({
                "id": m["id"], "line": item.get("line", ""), "words": item["words"], "kind": "rule",
                "rule_mark": item["mark"], "skeptic_mark": m["mark"],
                "rule_facts": item.get("facts") or [], "skeptic_facts": m.get("facts") or [],
                "rule_real": True, "skeptic_real": m.get("real_rule"),
                "rule_question": item.get("question") or "", "skeptic_question": m.get("question") or "",
                "rule_why": item.get("why") or "", "skeptic_why": m.get("why") or "",
                "rule_good": item.get("good_answer") or "", "skeptic_good": m.get("good_answer") or "",
                "rule_group": item.get("group") or "", "skeptic_group": m.get("group") or "",
                "rule_change": bool(item.get("can_change")), "skeptic_change": bool(m.get("can_change")),
                "missed": False})
    missed_rules = [m for m in skeptic.get("missed") or [] if m.get("kind") == "rule"]
    for n, m in enumerate(missed_rules, 1):
        disputes.append({
            "id": f"M{n}", "line": m.get("line", ""), "words": m["words"], "kind": "rule",
            "rule_mark": "", "skeptic_mark": m["mark"],
            "rule_facts": [], "skeptic_facts": m.get("facts") or [],
            "rule_real": True, "skeptic_real": m.get("real_rule", True),
            "rule_question": "", "skeptic_question": m.get("question") or "",
            "rule_why": "", "skeptic_why": m.get("why") or "",
            "rule_good": "", "skeptic_good": m.get("good_answer") or "",
            "rule_group": "", "skeptic_group": m.get("group") or "",
            "rule_change": False, "skeptic_change": bool(m.get("can_change")),
            "missed": True, "about": m.get("about") or ""})
    return disputes


def _ask(words, *questions):
    for q in questions:
        if q:
            return q
    return f"Can you confirm this: {words}?"


def _rule_item_out(x, **kw):
    out = {"id": x.get("id"), "line": x.get("line") or "", "words": x.get("words") or "", "kind": "rule",
           "mark": x.get("mark"), "about": x.get("about") or "", "why": x.get("why") or "",
           "unsure": bool(x.get("unsure")), "facts": x.get("facts") or [], "question": x.get("question") or "",
           "good_answer": x.get("good_answer") or "", "can_change": bool(x.get("can_change")),
           "group": x.get("group") or "", "good_answer_differs": bool(x.get("good_answer_differs")),
           "rule_group": x.get("rule_group", x.get("group")) or "",
           "skeptic_group": x.get("skeptic_group", x.get("group")) or "",
           "rule_mark": x.get("rule_mark") or x.get("mark"), "skeptic_mark": x.get("skeptic_mark") or x.get("mark")}
    out.update(kw)
    return out


def _paper_item_out(x, **kw):
    out = {"id": x.get("id"), "line": x.get("line") or "", "words": x.get("words") or "", "kind": "paper",
           "mark": x.get("mark"), "about": x.get("about") or "", "why": x.get("why") or "",
           "unsure": bool(x.get("unsure"))}
    out.update(kw)
    return out


def _pass_groups(rules, group_key, mark_key_a, mark_key_b):
    groups = set()
    for r in rules:
        if r.get(mark_key_a) == "pass" and r.get(mark_key_b) == "pass" and r.get(group_key):
            groups.add(r.get(group_key))
    return groups


def _group_has_other(rules, rule, group_key, pred):
    name = rule.get(group_key) or ""
    if not name:
        return False
    return any(o is not rule and (o.get(group_key) or "") == name and pred(o) for o in rules)


def _cover_and_soften(rules, left_out, listed=None):
    left_lines = {x.get("line") for x in left_out or []}
    listed = listed if listed is not None else {r.get("line") for r in rules}
    rule_pass = _pass_groups(rules, "rule_group", "rule_mark", "skeptic_mark")
    skeptic_pass = _pass_groups(rules, "skeptic_group", "rule_mark", "skeptic_mark")
    for r in rules:
        if r.get("mark") == "pass":
            continue
        rule_sees = ((r.get("rule_group") or "") in rule_pass) or (
            r.get("line") in left_lines and r.get("line") not in listed)
        skeptic_sees = (r.get("skeptic_group") or "") in skeptic_pass
        if rule_sees and skeptic_sees:
            r["mark"] = "covered"
            r["question"] = ""
            r["unsure"] = False
    for r in rules:
        if r.get("mark") != "fail":
            continue
        rule_soft = _group_has_other(rules, r, "rule_group", lambda o: o.get("rule_mark") != "fail")
        skeptic_soft = _group_has_other(rules, r, "skeptic_group", lambda o: o.get("skeptic_mark") != "fail")
        if rule_soft or skeptic_soft:
            r["mark"] = "unknown"
            r["unsure"] = True
            if not r.get("question"):
                r["question"] = _ask(r.get("words") or "")
    return rules


def result_of(report):
    """What the marks add up to, after covered and not_needed are left out."""
    rules = [r for r in report.get("rules") or [] if r.get("mark") != "covered"]
    papers = [p for p in report.get("papers") or [] if p.get("mark") != "not_needed"]
    if any(r.get("mark") == "fail" for r in rules):
        return "not_eligible"
    if any(r.get("mark") == "unknown" for r in rules) or any(p.get("mark") == "needed" for p in papers):
        return "not_confirmed"
    if not rules:
        return "not_confirmed"
    if any(r.get("mark") == "fixable" for r in rules) or any(p.get("mark") == "missing" for p in papers):
        return "can_be_eligible"
    return "eligible"


def apply_answers(report, rules, papers):
    """Apply the user's yes/no answers. Pure code, no AI."""
    rules, papers = rules or {}, papers or {}
    out = {"rules": [dict(x) for x in report.get("rules") or []],
           "papers": [dict(x) for x in report.get("papers") or []],
           "clues": list(report.get("clues") or []),
           "left_out": list(report.get("left_out") or [])}
    for r in out["rules"]:
        if r.get("mark") != "unknown":
            continue
        answer = rules.get(r.get("id"))
        if r.get("good_answer_differs"):
            continue
        good = r.get("good_answer")
        if answer not in ("yes", "no"):
            continue
        if answer == good:
            r["mark"] = "pass"
            r["why"] = f"You answered {answer}: {r.get('question') or r.get('words')}"
            r["question"] = ""
        elif r.get("unsure"):
            r["why"] = f"You answered {answer}: {r.get('question') or r.get('words')} We are not sure what this line means. Ask the office"
            continue
        else:
            r["mark"] = "fixable" if r.get("can_change") else "fail"
            r["why"] = f"You answered {answer}: {r.get('question') or r.get('words')}"
            r["question"] = ""
    # a choice is skipped only when both agents put it in a group that now passes
    done = [r for r in out["rules"] if r.get("mark") == "pass"]
    passed = {k: {r.get(k, r.get("group")) for r in done} - {"", None} for k in ("rule_group", "skeptic_group")}
    for r in out["rules"]:
        if r.get("mark") == "unknown" and all(r.get(k, r.get("group")) in passed[k] for k in passed):
            r["mark"] = "covered"
            r["question"] = ""
    for p in out["papers"]:
        if p.get("mark") != "needed":
            continue
        answer = papers.get(p.get("id"))
        if answer == "yes":
            p["mark"], p["why"] = "have", "You said you have it"
        elif answer == "no":
            p["mark"], p["why"] = "missing", "You said you do not have it"
        elif answer == "not_for_me" and p.get("unsure"):
            p["mark"] = "not_needed"
    out["result"] = result_of(out)
    return out


def double_check(slug, people, report, log=print, stop=lambda look: False):
    report = {"rules": [dict(x) for x in report.get("rules") or []],
              "papers": [dict(x) for x in report.get("papers") or []],
              "clues": list(report.get("clues") or []),
              "left_out": list(report.get("left_out") or [])}
    for n, x in enumerate(report["rules"], 1):
        x["id"] = f"R{n}"
        x["rule_mark"] = x.get("mark")
        x["rule_group"] = x.get("group") or ""
    for n, x in enumerate(report["papers"], 1):
        x["id"] = f"P{n}"
    items = [{"id": x["id"], "line": x.get("line", ""), "words": x["words"], "kind": "rule"} for x in report["rules"]]
    items += [{"id": x["id"], "line": x.get("line", ""), "words": x["words"], "kind": "paper"} for x in report["papers"]]
    try:
        skeptic = skeptic_agent(slug, people, items, log)
    except Exception as e:
        log(f"  [code] the Skeptic stopped: {e}")
        skeptic = None
    if not skeptic:
        for x in report["rules"]:
            if x["mark"] in PROOF:
                x["mark"] = "unknown"
                x["unsure"] = True
                if not x.get("question"):
                    x["question"] = _ask(x["words"])
        report["rules"] = [_rule_item_out(x) for x in report["rules"]]
        report["papers"] = [_paper_item_out(x, mark="needed") for x in report["papers"]]
        report["result"] = result_of(report)
        report["rule_disputes"] = 0
        report["paper_disputes"] = 0
        return report

    sk = {m["id"]: m for m in skeptic.get("marks") or []}
    paper_disputes = 0
    for x in report["papers"]:
        other = sk.get(x["id"]) or {}
        x["skeptic_mark"] = other.get("mark")
        if other.get("mark") == x.get("mark") and x.get("mark") in PAPER_MARKS:
            x["unsure"] = False
        else:
            paper_disputes += 1
            # Rule says it is no paper to bring: it is shown as a note, and never listed as a paper to tick
            final = "note" if x.get("mark") == "not_needed" else "needed"
            log(f"  [code] dispute: {x['words'][:80]} | Rule: {x.get('mark')} | Skeptic: {other.get('mark') or '(none)'} | final: {final}")
            x["mark"] = final
            x["unsure"] = True
    missed_papers = [m for m in skeptic.get("missed") or [] if m.get("kind") == "paper"]
    for n, m in enumerate(missed_papers, 1):
        paper_disputes += 1
        report["papers"].append({"id": f"MP{n}", "line": m.get("line") or "", "words": m.get("words") or "",
                                 "about": m.get("about") or "", "why": m.get("why") or "",
                                 "mark": "note", "unsure": True})
        log(f"  [code] dispute: {(m.get('words') or '')[:80]} | Rule: (none) | Skeptic: {m.get('mark')} | final: note")

    for x in report["rules"]:
        other = sk.get(x["id"]) or {}
        x["skeptic_mark"] = other.get("mark")
        x["skeptic_group"] = other.get("group") or ""
        x["skeptic_good"] = other.get("good_answer") or ""

    disputes = compare(report, skeptic)
    first = list(disputes)
    # when both agents already see that another choice is enough, no second look is needed
    trial = [dict(x) for x in report["rules"]] + [
        {"id": d["id"], "line": d["line"], "mark": "unknown", "rule_mark": "", "rule_group": "",
         "skeptic_mark": d["skeptic_mark"], "skeptic_group": d["skeptic_group"]} for d in disputes if d["missed"]]
    _cover_and_soften(trial, report["left_out"], {x.get("line") for x in report["rules"]})
    covered = {x["id"] for x in trial if x["mark"] == "covered"}
    disputes = [d for d in disputes if d["id"] not in covered]
    agreed_fail = any(r["mark"] == "fail" and sk.get(r["id"], {}).get("mark") == "fail" and sk.get(r["id"], {}).get("real_rule")
                      for r in report["rules"])
    now = {d["id"]: {"mark": d["rule_mark"], "facts": d["rule_facts"], "why": d["rule_why"],
                     "question": d["rule_question"], "real_rule": True, "good_answer": d["rule_good"],
                     "group": d["rule_group"], "can_change": d["rule_change"]} for d in disputes}
    look = 0
    if not agreed_fail:
        while look < 2 and disputes and not stop(look):
            both = [r for r in report["rules"] if r.get("rule_mark") == "pass" and r.get("skeptic_mark") == "pass"]
            passed = {r.get(k) for r in both for k in ("rule_group", "skeptic_group") if r.get(k)}
            try:
                again = look_again(slug, people, disputes, log, passed)
            except Exception as e:
                log(f"  [code] the second look stopped: {e}")
                again = None
            look += 1
            if not again:
                break
            got = {x["id"]: x for x in again.get("items") or []}
            before = {d["id"]: (d.get("rule_mark"), d.get("rule_real"), d.get("rule_good"), d.get("rule_group")) for d in disputes}
            now.update(got)
            nxt = []
            for d in disputes:
                a = got.get(d["id"])
                if not a:
                    nxt.append(d)
                    continue
                changed = (a.get("mark"), a.get("real_rule"), a.get("good_answer") or "", a.get("group") or "") != before[d["id"]]
                still = a.get("mark") != d["skeptic_mark"] or bool(a.get("real_rule")) != bool(d["skeptic_real"])
                if a.get("mark") == "unknown" and d["skeptic_mark"] == "unknown" and (a.get("good_answer") or "") != (d.get("skeptic_good") or ""):
                    still = True
                if still:
                    nxt.append({**d, "rule_mark": a.get("mark"), "rule_facts": a.get("facts") or [],
                                "rule_question": a.get("question") or "", "rule_why": a.get("why") or "",
                                "rule_real": a.get("real_rule"), "rule_good": a.get("good_answer") or "",
                                "rule_group": a.get("group") or "", "rule_change": bool(a.get("can_change"))})
            changed = look == 1 and any(
                d["id"] in got and (
                    got[d["id"]].get("mark") != before[d["id"]][0]
                    or got[d["id"]].get("real_rule") != before[d["id"]][1]
                    or (got[d["id"]].get("good_answer") or "") != before[d["id"]][2]
                    or (got[d["id"]].get("group") or "") != before[d["id"]][3])
                for d in disputes)
            disputes = nxt if changed else []

    def decide(d):
        a = now.get(d["id"]) or {}
        rule_mark, skeptic_mark = a.get("mark") or d["rule_mark"], d["skeptic_mark"]
        rule_real, skeptic_real = a.get("real_rule", True), d["skeptic_real"]
        rule_good = a.get("good_answer") if a.get("good_answer") is not None else d["rule_good"]
        skeptic_good = d["skeptic_good"]
        differs = rule_mark == "unknown" and skeptic_mark == "unknown" and bool(rule_good and skeptic_good and rule_good != skeptic_good)
        if rule_real is False and skeptic_real is False:
            return None
        if rule_mark and rule_mark == skeptic_mark and not differs:
            return {"mark": rule_mark, "facts": a.get("facts") or d["rule_facts"],
                    "why": a.get("why") or d["rule_why"], "question": a.get("question") or d["rule_question"] or d["skeptic_question"],
                    "good_answer": rule_good or skeptic_good, "can_change": bool(a.get("can_change", d["rule_change"])),
                    "group": a.get("group") or d["rule_group"] or d["skeptic_group"],
                    "rule_group": a.get("group") or d["rule_group"], "skeptic_group": d["skeptic_group"],
                    "rule_mark": rule_mark, "skeptic_mark": skeptic_mark,
                    "unsure": False, "good_answer_differs": False, "real_rule": rule_real}
        return {"mark": "unknown", "facts": [], "why": a.get("why") or d["skeptic_why"] or d["rule_why"],
                "question": _ask(d["words"], a.get("question"), d["skeptic_question"], d["rule_question"]),
                "good_answer": rule_good or skeptic_good, "can_change": bool(a.get("can_change", d["rule_change"])),
                "group": a.get("group") or d["rule_group"] or d["skeptic_group"],
                "rule_group": a.get("group") or d["rule_group"], "skeptic_group": d["skeptic_group"],
                "rule_mark": rule_mark, "skeptic_mark": skeptic_mark,
                "unsure": True, "good_answer_differs": differs, "real_rule": True}

    keep_r = []
    decided = {d["id"]: decide(d) for d in first if not d["missed"]}
    for x in report["rules"]:
        if x["id"] in decided:
            choice = decided[x["id"]]
            if choice is None:
                continue
            x.update(choice)
        else:
            other = sk.get(x["id"]) or {}
            x["skeptic_mark"] = other.get("mark") or x.get("mark")
            x["rule_mark"] = x.get("rule_mark") or x.get("mark")
            if x.get("mark") == "unknown" and (x.get("good_answer") or "") != (other.get("good_answer") or "") and other.get("mark") == "unknown":
                x["unsure"] = True
                x["good_answer_differs"] = True
        keep_r.append(x)
    report["rules"] = keep_r
    for d in first:
        if not d["missed"]:
            continue
        choice = decide(d)
        if choice is None:
            continue
        report["rules"].append({"id": d["id"], "line": d["line"], "words": d["words"], "about": d.get("about") or "", **choice})

    _cover_and_soften(report["rules"], report["left_out"], {x.get("line") for x in report["rules"] if not str(x.get("id") or "").startswith("M")})
    report["rules"] = [_rule_item_out(x) for x in report["rules"]]
    report["papers"] = [_paper_item_out(x) for x in report["papers"]]
    report["result"] = result_of(report)
    report["rule_disputes"] = len(first)
    report["paper_disputes"] = paper_disputes
    if any(r["mark"] == "fail" for r in report["rules"]):
        for x in report["rules"]:
            x["question"] = ""

    final = {x["id"]: x["mark"] for x in report["rules"] if x.get("id")}
    for d in first:
        if d["missed"]:
            end = next((x["mark"] for x in report["rules"] if x["words"] == d["words"] and x.get("line") == d["line"]), "removed")
        else:
            end = final.get(d["id"], "removed")
        log(f"  [code] dispute: {d['words'][:80]} | Rule: {d['rule_mark'] or '(none)'} | Skeptic: {d['skeptic_mark']} | final: {end}")
    return report


def read_full(slug, people, log=print):
    """One scheme for one person. A failure here never stops the other schemes. None means not confirmed."""
    try:
        report = rule_agent(slug, people, log)
        return double_check(slug, people, report, log) if report else None
    except Exception as e:
        log(f"  [code] this scheme could not be finished: {type(e).__name__}: {e}")
        return None
