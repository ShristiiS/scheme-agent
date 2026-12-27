"""The team: Front Desk, Manager, Profile, Finder, Rule and Skeptic, working on one case."""
import json, queue, re, threading, time
from concurrent.futures import ThreadPoolExecutor
import agents
from agents import _plain, apply_answers, double_check, number_facts, number_scheme, result_of, rule_agent, run_agent
from cards import find_warnings
from planner import answer_question, plan
from profile import check_questions, detail_answers, join_questions, match_papers, pick_questions, read_profile, split_ticks, tick_question
from schemes import SCHEMES, STATES, TABS, find_scheme, read_scheme, search_schemes
from web import look_up, missing_rules

TOP = 5
MANAGER_TURNS = 15
FINDER_TURNS = 7
LIMIT = 150  # seconds for the reading. After this no new agent starts, and the ones already working may finish
ALL_TABS = ["General"] + list(TABS)
ORDER = ["eligible", "fits_rules", "can_be_eligible", "not_confirmed", "not_eligible"]
GOOD = ("eligible", "fits_rules", "can_be_eligible")  # fits_rules: every rule is met, and only papers are left to tick
DOUBT = ("name_and_rules", "two_rules", "not_checked")  # the scheme's own text does not fit together
SHORT = 150  # letters. Rules this short may not be the whole story
FRESH = 30  # seconds. The questions begin in a new request when this one has worked longer. Then they always have the full time
SPLIT = 110  # seconds. On the website, the questions get a new request of their own after this
FINISH_WAIT = 90  # seconds. After the answers, nobody waits longer than this for one more scheme
PATIENCE = 40  # seconds. When most schemes are ready, the Manager waits only this long for the slow ones
ROUNDS = 4  # how many times the website may go on after the time is over
WEB_CHECKS = 2  # clues that are searched for one question, 1 search each
_print = threading.Lock()


class Case:
    """Working memory for one visit. to_json and from_json keep it for the next request."""

    def __init__(self, message, tab="General", details="", papers=()):
        self.message, self.tab, self.details = message, tab, details or ""
        self.part = ""
        self.profile = None
        self.shortlist = {}
        self.first = {}
        self.reports = {}
        self.questions = {"details": [], "papers": []}
        self.answered = []
        self.asked = False
        self.unasked = []
        self.finder_calls = 0
        self.status = ""
        self.to_user = ""
        self.other_tab = ""
        self.phase = "start"
        self.new_facts_done = False
        self.deadline = 0
        self.rejected = 0
        self.warnings = {}
        self.plans = {}
        self.answer = None
        self.later = []  # slow schemes. They are checked after the user has answered
        self.matched = []  # schemes whose papers were compared with the user's
        self.running, self.done, self.turn = set(), {}, threading.Condition()  # agents that are working now
        self.more = False  # on the website: saves the work after every step
        self.split = False
        self.early = {}  # what the Skeptic already checked while other schemes were still being read
        self.rounds = 0  # how many times the work went on after the time was over
        self.web = {}  # the clues: {slug: {"clue", "words", "status", "lines"}}
        self.held = [{"name": p, "answer": "yes", "ticked": True} for p in papers]  # papers the user told us about

    def facts(self):
        text = f"The user wrote: {self.message}" + (f"\nDetails from the form: {self.details}" if self.details else "")
        ticked = [h["name"] for h in self.held if h.get("ticked")]
        if ticked:
            text += "\nPapers the user has: " + ", ".join(ticked)
        for item in self.answered:
            answer = {"": "", "not_known": "I don't know", "not_for_me": "this does not apply to me"}.get(str(item["answer"]), item["answer"])
            if answer != "":
                # one line without a sentence break, so that a question and its answer stay one fact
                question = re.sub(r"[.?!।]+(?=\s|$)", "", item["question"]).strip()
                text += f"\nAsked: {question} - the user answered: {answer}"
        return text

    def task(self):
        return self.facts() + (f"\nDo only this part: {self.part}" if self.part else "")

    def waiting(self):
        return [s for s in self.shortlist if s not in self.first and s not in self.later]

    def pending(self):
        return [s for s in self.first if s not in self.reports and s not in self.later]

    def result(self, slug):
        report = self.reports.get(slug)  # only a scheme checked by both agents has a result
        if not report:
            return "not_confirmed"
        result = report.get("result") or result_of(report)
        rules = [r.get("mark") for r in report.get("rules") or [] if r.get("mark") != "covered"]
        if result == "not_confirmed" and rules and set(rules) <= {"pass", "fixable"}:
            papers = {p.get("mark") for p in report.get("papers") or []}
            result = "can_be_eligible" if "missing" in papers or "fixable" in rules else "fits_rules"
        if result in GOOD and any(w.get("kind") in DOUBT for w in self.warnings.get(slug) or []):
            return "not_confirmed"
        return result

    def to_json(self):
        keep = ("later", "rounds", "matched", "message", "tab", "details", "part", "profile", "shortlist", "first", "reports", "questions",
                "answered", "asked", "unasked", "finder_calls", "status", "to_user", "other_tab", "phase",
                "new_facts_done", "rejected", "warnings", "plans", "answer", "held", "web")
        return json.dumps({k: getattr(self, k) for k in keep}, ensure_ascii=False)

    @classmethod
    def from_json(cls, text):
        data = json.loads(text)
        case = cls(data["message"], data.get("tab") or "General", data.get("details") or "")
        for key, value in data.items():
            setattr(case, key, value)
        for slug, item in case.web.items():
            _keep_lines(slug, item.get("lines"))
        return case


def _keep_lines(slug, lines):
    """The Rule agent and the Skeptic read these lines together with the scheme's own rules."""
    if lines:
        agents.EXTRA[slug] = [f"From the official website: {x['text']} The page says: {x['words'][:400]}" for x in lines]


def _late(case):
    return bool(case.deadline) and time.time() >= case.deadline


def _half(case):
    return bool(case.deadline) and time.time() >= case.deadline - LIMIT / 2


def _try(work, log):
    """An agent that stops with an error never stops the visit."""
    try:
        return work()
    except Exception as e:
        log(f"  [code] an agent stopped: {type(e).__name__}: {e}")
        return None


def _room(case):
    """Before the questions: 5 schemes in all. After the answers: 5 that are still possible."""
    if case.phase == "finish":
        return max(0, TOP - sum(case.result(s) != "not_eligible" for s in case.shortlist))
    return max(0, TOP - len(case.shortlist))


ASKED = {"error": "The questions are with the user now. Call report"}


def _with_user(case):
    return case.phase == "start" and case.status == "questions"


def _state_in(case):
    if case.profile:
        for need in case.profile.get("needs") or []:
            for fact in (need.get("facts") or []) + (need.get("to_confirm") or []):
                if fact.get("field") == "state" and fact.get("value") in STATES:
                    return fact["value"]
    text = (case.message + " " + (case.details or "")).lower()
    found = [s for s in STATES if s.lower() in text]
    return max(found, key=len) if found else None


def _profile_text(case):
    if not case.profile:
        return "Profile: not done yet"
    lines = [f"State: {_state_in(case) or 'not known'}"]
    for need in case.profile.get("needs") or []:
        for fact in need.get("facts") or []:
            lines.append(f"{fact.get('who')} {fact.get('field')} {fact.get('value')} words: {fact.get('words')}")
        for fact in need.get("to_confirm") or []:
            lines.append(f"{fact.get('who')} {fact.get('field')} not sure words: {fact.get('words')}")
    return "Profile:\n" + "\n".join(lines)


# ---------------------------------------------------------------- Front Desk
FRONT_REPORT = {"name": "report", "description": "Say what should happen with this question.", "input_schema": {
    "type": "object", "properties": {
        "action": {"type": "string", "enum": ["pass", "wrong_tab", "unclear", "reply", "two_needs"]},
        "kind": {"type": "string", "enum": ["find", "about", "stuck", "choose", "date"], "description": "for pass: what the user wants. find when you are not sure"},
        "part": {"type": "string", "description": "the user's exact words for the part to do, empty when everything should be done"},
        "other_tab": {"type": "string", "enum": [""] + ALL_TABS, "description": "the right tab, or the tab for the part we leave out. Otherwise empty"},
        "needs": {"type": "array", "items": {"type": "string"}, "description": "for two_needs: each need, copied from the user's message. Otherwise empty"},
        "to_user": {"type": "string", "description": "what to tell the user. Empty when nothing needs saying"}},
    "required": ["action", "kind", "part", "other_tab", "needs", "to_user"]}}


def front_desk(case, log=print):
    def check(r):
        if r["action"] == "two_needs":
            needs = [_plain(x) for x in r.get("needs") or []]
            if len(needs) < 2 or not all(needs) or any(x not in _plain(case.message) for x in needs):
                return ["Copy each separate need from the user's own words. If there is only one, choose pass"]
            if any(a in b for n, a in enumerate(needs) for m, b in enumerate(needs) if n != m):
                return ["These needs are not separate. Choose pass"]
            return []
        if r["action"] == "wrong_tab" and case.tab == "General":
            return ["The General tab is open, so no scheme question is in the wrong tab"]
        if r["action"] == "wrong_tab" and r["other_tab"] in ("", "General", case.tab):
            return ["Name the right tab"]
        if r["action"] != "pass" and not r["to_user"].strip():
            return ["Write what to tell the user"]
        said = case.message + ("\n" + case.details if case.details else "")
        if r["part"] and r["part"] not in said:
            return ["Copy the part from the user's own words"]
        if re.search(r"https?://|www\.", r["to_user"], re.I):
            return ["Do not write a link"]
        for n in re.findall(r"\d+(?:\.\d+)?", r["to_user"]):
            if n not in said:
                return ["Do not write a number that is not in the user's message"]
        return []

    if _late(case):
        return {"action": "pass", "part": "", "other_tab": "", "to_user": ""}
    return run_agent(
        role="Front Desk agent", goal="Understand what the user wants and send it the right way.", uses="nothing, only your judgement",
        limits="3 turns", report="what should happen with this question", skill_name="front_desk",
        task=f"Open tab: {case.tab}\nAll tabs: {', '.join(ALL_TABS)}\n\n{case.facts()}",
        tools=[FRONT_REPORT], do={}, check=check, max_turns=3, log=log)


# ---------------------------------------------------------------- Profile, Finder, Rule, Skeptic
def call_profile(case, log=print):
    if _with_user(case):
        return ASKED
    if case.profile:
        return {"profile": "already done"}
    if _late(case):
        return {"error": "time is over"}
    case.profile = read_profile(case.facts(), log) or {"needs": []}
    return {"profile": "done"}


STATE = {"type": "string", "enum": [""] + STATES, "description": "the user's state, or empty if not known"}
SEARCH = {"name": "search_schemes", "description": "Search all schemes by need. Gives this state's schemes and all-India ones.",
          "input_schema": {"type": "object", "properties": {"words": {"type": "string"}, "state": STATE}, "required": ["words", "state"]}}
FIND = {"name": "find_scheme", "description": "Find a scheme by its name.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "state": STATE}, "required": ["name", "state"]}}
FINDER_REPORT = {"name": "report", "description": "Give the schemes that may fit, best first.", "input_schema": {
    "type": "object", "properties": {"slugs": {"type": "array", "items": {"type": "string"}}},
    "required": ["slugs"]}}


def finder(case, reason, log=print):
    if _with_user(case):
        return ASKED
    if case.phase == "finish":
        if case.new_facts_done:
            return {"error": "The search after the answers is already done"}
        reason = "new_facts"
        case.new_facts_done = True
    if _late(case):
        return {"error": "time is over"}
    if case.phase == "start" and case.shortlist and _half(case):
        return {"error": "Half of the time is used. Work with the schemes you have. There is another search after the answers"}
    seen = set()
    room = _room(case)
    if not room:
        return {"error": f"There are already {TOP} schemes. Work with these"}

    def cards(result):
        for s in result.get("schemes", []):
            seen.add(s["slug"])
            s["first_rules"] = SCHEMES[s["slug"]]["eligibility_text"][:200]
        return result

    def check(r):
        problems = [f"You have not seen a scheme called {s}. Report only schemes from your searches" for s in r["slugs"] if s not in seen]
        problems += [f"{s} was already checked. Leave it out" for s in r["slugs"] if s in case.first]
        if len(r["slugs"]) > room:
            problems.append(f"At most {room} schemes. Keep the best ones")
        return problems

    case.finder_calls += 1
    done = ", ".join(case.first) or "none"
    first = ""
    if reason == "first_search":
        found = cards(search_schemes(case.message, _state_in(case), case.tab, case.first))
        first = "\n\nFirst search with the user's own words:\n" + json.dumps(found, ensure_ascii=False)
    report = run_agent(
        role="Finder agent", goal="Find the schemes that may fit this need.", uses="search_schemes, find_scheme",
        limits=f"{FINDER_TURNS} turns, and {room} schemes in your report", report="the slugs of the schemes that may fit, best first",
        skill_name="finder",
        task=f"Reason: {reason}\n\n{case.task()}\n\n{_profile_text(case)}\n\nSchemes already checked: {done}{first}",
        tools=[SEARCH, FIND, FINDER_REPORT],
        do={"search_schemes": lambda words, state="": cards(search_schemes(words, state or None, case.tab, case.first)),
            "find_scheme": lambda name, state="": cards(find_scheme(name, state or None))},
        check=check, max_turns=FINDER_TURNS, log=log)
    if not report:
        return {"error": "The Finder did not finish"}
    for slug in report["slugs"][:room]:
        case.shortlist[slug] = ""
    return {"found": [{"slug": slug, "name": SCHEMES[slug]["name"]} for slug in report["slugs"][:room] if slug in SCHEMES]}


NOT_READ = "not read"  # the time was over before the agent could start


def _run_many(slugs, one, log):
    with ThreadPoolExecutor(min(TOP, len(slugs) or 1)) as pool:
        return list(pool.map(one, slugs))


def _clue(slug, report):
    """Why a rule may be missing. No clue when the user has already failed a rule."""
    if not report or result_of(report) == "not_eligible":
        return None
    scheme = read_scheme(slug)
    if "error" in scheme:
        return None
    if len((scheme.get("eligibility") or "").strip()) <= SHORT:
        return "short", "the rules in our file are very short"
    for x in report.get("clues") or []:
        if x.get("kind") == "elsewhere":
            return "elsewhere", f"the scheme says its rules are in another document: {x['words']}"
        if x.get("kind") == "paper":
            return "paper", f"the scheme asks for this paper, and no rule says why: {x['words']}"
    return None


def _follow_clue(case, slug, report, clue, log):
    """A clue starts one web search. When it finds a rule, the Rule agent reads the scheme again with it.
    Returns the report to use, and what the web search brought."""
    item = {"clue": clue[0], "words": clue[1], "status": "not_checked", "lines": [], "confirm": []}
    lines = [f"  [code] clue: {item['words']}"]
    log(f"    [Web agent] uses web_search for {slug}")
    found_now = _try(lambda: missing_rules(read_scheme(slug), item["words"], lines.append), lines.append)
    rules, confirm = found_now or ([], [])
    again = None
    if found_now is not None:
        item.update(status="found" if rules or confirm else "nothing", lines=rules, confirm=confirm)
        _keep_lines(slug, rules)
    if rules and not _late(case):
        again = _try(lambda: rule_agent(slug, case.task(), log=lines.append), lines.append)
    with _print:
        log(f"  --- {SCHEMES.get(slug, {}).get('name') or slug}")
        for line in lines:
            log("  " + line)
        for x in rules:
            log(f"    [Web agent] found a rule: {x['text']}")
    return again or report, item


def _run_most(case, slugs, one, log):
    """All together. One slow scheme never holds up the others. It keeps working, and its result is taken when it is ready."""
    name, done, turn = one.__qualname__.split(".")[0], case.done, case.turn

    def work(slug):
        try:
            result = one(slug)
        except Exception as e:
            log(f"  [code] an agent stopped: {type(e).__name__}: {e}")
            result = None
        with turn:
            done[(name, slug)] = result
            turn.notify_all()

    for slug in slugs:
        if (name, slug) not in case.running:  # never start the same work twice
            case.running.add((name, slug))
            threading.Thread(target=work, args=(slug,), daemon=True).start()
    most, until = max(2, (len(slugs) * 6 + 9) // 10), time.time() + FINISH_WAIT if case.phase == "finish" else None
    with turn:
        while True:
            ready = [s for s in slugs if (name, s) in done]
            if len(ready) == len(slugs):
                break
            if until is None and case.phase == "start" and len(ready) >= most:
                until = time.time() + PATIENCE
            if until is not None and time.time() >= until:
                break
            turn.wait(max(0.01, until - time.time()) if until else 1)
        out = [done.pop((name, s)) for s in ready]
    case.running -= {(name, s) for s in ready}
    slow = [s for s in slugs if s not in ready]
    if case.phase == "finish":  # the answer does not wait. The page says that this check was not finished
        for s in slow:
            case.first[s] = case.first.get(s)
            case.reports[s] = None
        if slow:
            log(f"  [code] not finished: {', '.join(SCHEMES.get(s, {}).get('name') or s for s in slow)}")
        return [x for x in out if x], slow
    case.later = [s for s in case.later if s not in ready] + [s for s in slow if s not in case.later]
    if slow:
        log(f"  [code] slow, checked after the answers: {', '.join(SCHEMES.get(s, {}).get('name') or s for s in slow)}")
    return [x for x in out if x], slow


def call_rule(case, slugs, log=print):
    if _with_user(case):
        return ASKED
    slugs = [s for s in dict.fromkeys(slugs) if s in case.shortlist and s not in case.first][:TOP]
    if not slugs:
        return {"error": "None of these is waiting to be checked", "waiting": case.waiting()}

    # a very short scheme always has a clue, so the best ones keep their web search. The others take what is left
    left = max(0, WEB_CHECKS - sum(x["status"] != "not_checked" for x in case.web.values()))
    kept = [s for s in case.shortlist if s in slugs and s not in case.web and (_clue(s, {"rules": []}) or ("",))[0] == "short"][:left]
    free, lock = [left - len(kept)], threading.Lock()

    def may_search(slug):
        with lock:
            if slug in kept:
                return True
            free[0] -= 1
            return free[0] >= 0

    def one(slug):
        lines = []
        report = NOT_READ
        if not _late(case):
            report = None
            try:
                report = rule_agent(slug, case.task(), log=lines.append)
            except Exception as e:
                lines.append(f"  [code] could not check this scheme: {e}")
        early = item = None
        with _print:
            log(f"  --- {SCHEMES.get(slug, {}).get('name') or slug}")
            for line in lines:
                log("  " + line)
        clue = _clue(slug, report) if report and report != NOT_READ and slug not in case.web else None
        if clue:
            item = {"clue": clue[0], "words": clue[1], "status": "not_checked", "lines": [], "confirm": []}
            if not _late(case) and may_search(slug):
                report, item = _follow_clue(case, slug, report, clue, log)
        if report and report != NOT_READ and not _late(case):  # the Skeptic does not wait for the other schemes
            log("  [Skeptic agent] starts early")
            early = _double(case, slug, report)
        return slug, report, early, item

    ready, slow = _run_most(case, slugs, one, log)
    for slug, report, early, item in ready:
        if item:
            case.web[slug] = item
        if report != NOT_READ:
            case.first[slug] = report
        if early and early[1] != NOT_READ:
            case.early[slug] = early
    told = {"checked": [x[0] for x in ready], "still_waiting": case.waiting()}
    if slow:
        told["slow"] = {"schemes": slow, "note": "Go on with the others. These are checked after the user has answered"}
    return told


def _double(case, slug, first):
    """The Skeptic checks one scheme: (slug, report, log lines)."""
    lines, report = [], NOT_READ
    if not _late(case):
        report = None
        try:
            report = double_check(slug, case.task(), first, log=lines.append,
                                  stop=lambda look: _late(case) if look == 0 else _half(case))
        except Exception as e:
            lines.append(f"  [code] could not double-check this scheme: {e}")
    return slug, report, lines


def call_skeptic(case, slugs, log=print):
    slugs = [s for s in dict.fromkeys(slugs) if s in case.first and s not in case.reports][:TOP]
    if not slugs:
        return {"error": "None of these is waiting to be double-checked"}

    def one(slug):
        if case.first[slug] is None:
            return slug, None
        _, report, lines = case.early.pop(slug, None) or _double(case, slug, case.first[slug])
        with _print:
            log(f"  --- {SCHEMES.get(slug, {}).get('name') or slug}")
            for line in lines:
                log("  " + line)
        return slug, report

    ready, slow = _run_most(case, slugs, one, log)
    slugs = [x[0] for x in ready]
    for slug, report in ready:
        if report != NOT_READ:
            case.reports[slug] = report
    done = {"double_checked": [{"slug": s, "result": case.result(s)} for s in slugs]}
    if case.phase == "finish" and not not_finished(case):
        done["next"] = "nothing is left to do. Call report"
    return done


def _line_text(slug, line):
    scheme = _try(lambda: number_scheme(slug), lambda text: None) or {}
    for key in ("eligibility", "benefits", "papers"):
        lines = scheme.get(key)
        if isinstance(lines, dict) and line in lines:
            return re.sub(r"^\s*(?:[>*\-•]\s*|\d+\.\s+)*", "", lines[line]).strip()
    return ""


def _collect(case):
    rules, papers = [], []
    for slug, report in case.reports.items():
        if not report or case.result(slug) == "not_eligible":
            continue
        for rule in report.get("rules") or []:
            if rule.get("mark") == "unknown" and rule.get("question") and rule.get("good_answer") in ("yes", "no"):
                rules.append({"id": f"{slug}:{rule['id']}", "about": rule.get("about") or "",
                              "words": rule.get("words") or "", "question": rule["question"],
                              "good_answer": rule["good_answer"],
                              "line": _line_text(slug, rule.get("line")),
                              })
        for paper in report.get("papers") or []:
            if paper.get("mark") == "needed":
                papers.append({"id": f"{slug}:{paper['id']}", "about": paper.get("about") or "",
                               "words": paper.get("words") or "", "unsure": bool(paper.get("unsure"))})
    return rules, papers


def _use_held(case, log):
    """Papers the user already told us about are not asked again."""
    if not case.held:
        return
    if all(r.get("mark") != "needed" or case.result(s) not in GOOD for s, x in case.reports.items() for r in (x or {}).get("papers") or []):
        return
    papers = [p for p in _collect(case)[1] if case.result(p["id"].split(":", 1)[0]) in GOOD and p["id"].split(":", 1)[0] not in case.matched]
    if not papers:
        return
    case.matched += sorted({p["id"].split(":", 1)[0] for p in papers})
    found = _try(lambda: match_papers(papers, case.held, case.facts(), log), log) or {}
    for slug in {i.split(":", 1)[0] for i in found}:
        mine = {i.split(":", 1)[1]: h for i, h in found.items() if i.startswith(slug + ":")}
        report = apply_answers(case.reports[slug], {}, {i: h["answer"] for i, h in mine.items()})
        for paper in report["papers"]:
            if paper["id"] in mine:
                has = mine[paper["id"]]
                paper["why"] = ("You said you have: " if has["answer"] == "yes" else "You said you do not have: ") + has["name"]
        case.reports[slug] = report


def _show_question(case, detail, answer):
    """The reason shows the question the user really saw, and the real answer."""
    for item in detail.get("rules") or []:
        slug, rule_id = item["id"].split(":", 1)
        for rule in (case.reports.get(slug) or {}).get("rules") or []:
            if rule["id"] == rule_id and (rule.get("why") or "").startswith("You answered"):
                end = " We are not sure what this line means. Ask the office" if rule["mark"] == "unknown" else ""
                rule["why"] = f"You answered {answer}: {detail.get('ask')}{end}"


def ask_user(case, log=print):
    if case.asked:
        return {"error": "ask_user works only once"}
    if not case.finder_calls:
        return {"error": "No search was done yet"}
    if case.waiting() or case.pending() or any(s not in case.reports for s in case.shortlist if s not in case.later):
        return {"error": "A scheme is not checked by both yet"}
    if not case.shortlist and case.finder_calls < 2:
        return {"error": "Nothing was found, and only one kind of search was tried"}
    rules = _collect(case)[0]  # papers are never asked here. The user ticks them inside each scheme that fits
    if not rules and case.later:
        case.later = []
        return {"error": f"There is nothing to ask yet. Check these schemes first: {', '.join(case.waiting() + case.pending())}"}
    if not rules:
        case.asked = True
        case.questions = {"details": [], "papers": []}
        return {"ask": "nothing needs an answer"}
    lines = {r["id"]: {"scheme": SCHEMES.get(r["id"].split(":")[0], {}).get("name") or "", "line": r["line"] or r["words"]} for r in rules}
    facts = case.facts()

    def questions():
        return check_questions(join_questions(facts, rules, [], log).get("details") or [], lines, log, facts)

    details, unchecked = questions()
    changed = {i: item for item in details for i in item.get("new_ids") or []}
    careful = {i for item in details for i in item.get("careful_ids") or []}
    for item_id in set(changed) | unchecked:
        slug, rule_id = item_id.split(":", 1)
        for rule in case.reports[slug]["rules"]:
            if rule["id"] == rule_id and item_id in changed:
                rule.update({"question": changed[item_id]["ask"], "good_answer": changed[item_id]["good_answer"],
                             "unsure": item_id in careful, "good_answer_differs": False})  # an unclear line can never reject
            elif rule["id"] == rule_id:
                rule["unsure"] = True  # nobody checked the question, or nobody knows what the rule means: it can never reject
    asked = {x["id"] for d in details for x in d["rules"]}
    for slug, report in case.reports.items():
        for rule in (report or {}).get("rules") or []:
            if f"{slug}:{rule['id']}" in asked - unchecked and rule.get("good_answer_differs"):
                rule.update({"good_answer_differs": False, "unsure": False})  # the question check settled which answer is good
    blocked = {s for s, report in case.reports.items() for r in (report or {}).get("rules") or []
               if r.get("mark") == "unknown" and not r.get("group") and f"{s}:{r['id']}" not in asked}
    details = tick_question(details, list(case.shortlist), blocked, log)
    details, case.unasked = pick_questions(details, list(case.shortlist), blocked)
    for item in details:  # the user sees which schemes a question is for
        item["for"] = [SCHEMES.get(s, {}).get("name") or s for s in item["slugs"]]
    case.questions = {"details": details, "papers": []}
    case.asked = True
    case.status = "questions"
    return {"asked": len(case.questions["details"]) + len(case.questions["papers"]), "next": "the user answers now. Call report"}


# ---------------------------------------------------------------- Manager
CALL_PROFILE = {"name": "call_profile", "description": "The Profile agent turns the user's words into facts.",
                "input_schema": {"type": "object", "properties": {}}}
CALL_FINDER = {"name": "call_finder", "description": "The Finder agent searches for schemes.",
               "input_schema": {"type": "object", "properties": {
                   "reason": {"type": "string", "enum": ["first_search", "try_other_words", "next_best", "new_facts"]}},
                   "required": ["reason"]}}
CALL_RULE = {"name": "call_rule", "description": "The Rule agent proves whether the person qualifies. Send all the schemes you want checked together.",
             "input_schema": {"type": "object", "properties": {"slugs": {"type": "array", "items": {"type": "string"}}}, "required": ["slugs"]}}
CALL_SKEPTIC = {"name": "call_skeptic", "description": "The Skeptic checks the Rule agent's marks. Send the schemes that are already checked.",
                "input_schema": {"type": "object", "properties": {"slugs": {"type": "array", "items": {"type": "string"}}}, "required": ["slugs"]}}
ASK_USER = {"name": "ask_user", "description": "Ask the user the open questions. Works only once, after every scheme is checked.",
            "input_schema": {"type": "object", "properties": {}}}
MANAGER_REPORT = {"name": "report", "description": "Call this when you can do nothing more now. You do not judge the result. The system does.",
                  "input_schema": {"type": "object", "properties": {}}}


def not_finished(case):
    if _late(case) or case.split:
        return []
    if case.phase == "finish" and not case.new_facts_done:
        return ["Not finished: call the Finder with reason new_facts"]
    if not case.profile and case.phase == "start":
        return ["Not finished: Profile is not done yet"]
    if case.waiting():
        return [f"Not finished: these schemes are not checked yet: {', '.join(case.waiting())}"]
    if case.pending():
        return [f"Not finished: these schemes are not double-checked yet: {', '.join(case.pending())}"]
    if case.phase == "start" and not case.shortlist and case.finder_calls < 2:
        return ["Not finished: nothing was found, and only one kind of search was tried"]
    if case.phase == "start" and not case.asked:
        return ["Not finished: call ask_user"]
    return []


def _manager_task(case, reason=""):
    done = []
    if case.profile:
        done.append("Profile")
    if case.finder_calls:
        done.append("Finder")
    if case.first:
        done.append("Rule")
    if case.reports:
        done.append("Skeptic")
    if case.asked:
        done.append("ask_user")
    open_ = not_finished(case) or ["nothing"]
    return (f"{case.task()}\n\n{_profile_text(case)}\n\nDone: {', '.join(done) or 'nothing'}\n"
            f"Still open: {'; '.join(open_)}" + (f"\nReason: {reason}" if reason else ""))


def _over(case):
    """On the website: the time of this round is over, and the work goes on in the next one."""
    return bool(case.more) and (_late(case) or case.split)


def _questions_now(case, log):
    """Choosing the questions takes a while. On the website it starts in a new request, so the time limit is never near."""
    if case.more and case.rounds < ROUNDS and time.time() > case.deadline - LIMIT + FRESH and not (case.waiting() or case.pending()):
        case.split = True
        return OVER
    ready = [s for s in case.later if ("call_rule", s) in case.done]
    if ready:  # a slow scheme is ready after all
        call_rule(case, ready, log)
        call_skeptic(case, ready, log)
    return ask_user(case, log)


def _save(case):
    if callable(case.more):
        _try(lambda: case.more(case), lambda text: None)


def _saving(case, work):
    """The website keeps the work after every step. When a request is cut off, the page goes on from there."""
    told = work()
    _save(case)
    return told


OVER = {"error": "The time of this round is over. Call report now. The work goes on in the next round"}


def manager(case, log=print, reason=""):
    if _late(case):
        return None

    return run_agent(
        role="Manager agent", goal="Get the user a correct and proven answer.",
        uses="call_profile, call_finder, call_rule, call_skeptic, ask_user",
        limits=f"{MANAGER_TURNS} turns", report="nothing in it, only when no agent has work left", skill_name="manager",
        task=_manager_task(case, reason),
        tools=[CALL_PROFILE, CALL_FINDER, CALL_RULE, CALL_SKEPTIC, ASK_USER, MANAGER_REPORT],
        do={"call_profile": lambda: call_profile(case, lambda x: log("  " + x)),
            "call_finder": lambda reason: OVER if _over(case) else _saving(case, lambda: finder(case, reason, lambda x: log("  " + x))),
            "call_rule": lambda slugs: OVER if _over(case) else _saving(case, lambda: call_rule(case, slugs, lambda x: log("  " + x))),
            "call_skeptic": lambda slugs: OVER if _over(case) and not case.early else _saving(case, lambda: call_skeptic(case, slugs, lambda x: log("  " + x))),
            "ask_user": lambda: OVER if _over(case) and (case.split or case.waiting() or case.pending()) else _questions_now(case, lambda x: log("  " + x))},
        check=lambda r: [] if case.status == "questions" else not_finished(case),
        max_turns=MANAGER_TURNS, log=log)


def check_warnings(case, log=print):
    """Before anyone is told yes: does the scheme's own text fit together?"""
    slugs = [s for s in case.shortlist if s not in case.warnings and case.result(s) in GOOD]

    def one(slug):
        lines = []  # this runs even when the time is over, because without it nobody can be told yes
        found = _try(lambda: find_warnings(number_scheme(slug), lines.append), lines.append)
        with _print:
            for line in lines:
                log("  " + line)
        if found is None:
            return slug, [{"kind": "not_checked", "words": "", "reason": "We could not check this scheme's own text"}]
        return slug, found[0] + found[1]

    for slug, warnings in _run_many(slugs, one, log):
        case.warnings[slug] = warnings


def make_plans(case, log=print):
    """The Planner writes the steps for the schemes that fit. Best three only."""
    slugs = [s for s in sorted(case.shortlist, key=lambda s: ORDER.index(case.result(s))) if case.result(s) in GOOD and s not in case.plans][:3]
    if slugs:
        log("  [Planner agent] starts")

    def one(slug):
        lines = []
        steps = _try(lambda: plan(slug, case.task(), lines.append), lines.append) or {}
        with _print:
            for line in lines:
                log("  " + line)
        return slug, steps

    for slug, steps in _run_many(slugs, one, log):
        case.plans[slug] = steps


def _safety_start(case, log):
    log("  [code] safety net: finishing the work in the normal order")
    if not case.profile:
        _try(lambda: call_profile(case, log), log)
    if not case.shortlist:
        _try(lambda: finder(case, "first_search", log), log)
    if not case.shortlist:
        _try(lambda: finder(case, "try_other_words", log), log)
    if case.waiting():
        _try(lambda: call_rule(case, case.waiting(), log), log)
    if case.pending():
        _try(lambda: call_skeptic(case, case.pending(), log), log)
    if not case.asked:
        _try(lambda: ask_user(case, log), log)


def _safety_finish(case, log):
    log("  [code] safety net: finishing the work in the normal order")
    if not case.new_facts_done:
        _try(lambda: finder(case, "new_facts", log), log)
    if case.waiting():
        _try(lambda: call_rule(case, case.waiting(), log), log)
    if case.pending():
        _try(lambda: call_skeptic(case, case.pending(), log), log)


def _fill_unchecked(case):
    for slug in list(case.shortlist):
        if slug not in case.first:
            case.first[slug] = None
        if slug not in case.reports:
            case.reports[slug] = None


def _left(case):
    """Is there still work for the agents, whatever the clock says?"""
    clock, case.deadline = case.deadline, 0
    left = not_finished(case)
    case.deadline = clock
    return left


def _go_on(case, more):
    """The website can continue in a new request. Then a slow reply never ends the work early."""
    if not more or not (_late(case) or case.split) or case.rounds >= ROUNDS:
        return False
    case.rounds += 1
    case.status = "continue"
    return True


def start(message, tab="General", details="", papers=(), log=print, more=False, menu=""):
    case = Case(message, tab, details, papers)
    case.deadline = time.time() + LIMIT
    first = _try(lambda: front_desk(case, log), log) or {"action": "pass", "part": "", "other_tab": "", "to_user": ""}
    if first.get("action") == "pass" and not first.get("part"):
        first = {**first, "to_user": "", "other_tab": ""}  # nothing was left out, so there is nothing to tell
    if first.get("action") == "two_needs" and menu:  # in the other menus a question may name two schemes
        first = {**first, "action": "pass", "part": "", "to_user": "", "other_tab": ""}
    case.to_user, case.other_tab = first.get("to_user") or "", first.get("other_tab") or ""
    case.needs = [x.strip() for x in first.get("needs") or []] if first.get("action") == "two_needs" else []
    if first.get("action") != "pass":
        case.status = first["action"]
        return case
    case.part = first.get("part") or ""
    kind = menu or first.get("kind")  # the menu the user chose counts more than a guess
    if kind in ("about", "stuck", "choose", "date"):
        case.answer = _try(lambda: answer_question(kind, case.task(), _state_in(case) or "", log), log) if kind != "date" else None
        if not (case.answer or {}).get("lines"):  # a date question, or a scheme that is not in our file
            web, remark = _try(lambda: look_up(case.task(), log), log) or ([], "")
            if web or remark or kind == "date":
                case.answer = {"lines": [], "ask": "", "not_said": remark, "schemes": [], "web": web}
        if case.answer:
            case.status = "answer"
            return case
    return _start_rest(case, log, more)


def _start_rest(case, log, more):
    case.more = more
    try:
        done = manager(case, log)
    except Exception as e:
        log(f"  [code] the Manager stopped: {e}")
        done = None
    if case.status == "questions" or _go_on(case, more):
        return case
    if done is None or not_finished(case):
        _safety_start(case, log)
    _fill_unchecked(case)
    if case.asked and (case.questions["details"] or case.questions["papers"]):
        case.status = "questions"
    else:
        if not case.asked:
            _try(lambda: ask_user(case, log), log)
        case.status = "results" if not (case.questions["details"] or case.questions["papers"]) else "questions"
        if case.status == "results":
            _use_held(case, log)
            check_warnings(case, log)
            make_plans(case, log)
    return case


def _paper_map(case, paper_answers):
    paper_answers = paper_answers or {}
    groups = paper_answers.get("groups") if isinstance(paper_answers, dict) else paper_answers
    words = paper_answers.get("words") if isinstance(paper_answers, dict) else {}
    out = {}
    for i, group in enumerate(case.questions.get("papers") or []):
        answer = groups[i] if isinstance(groups, list) and i < len(groups) else (groups or {}).get(str(i), "")
        for item in group.get("words") or []:
            out[item["id"]] = (words or {}).get(item["id"], answer)
    out.update(words or {})
    return out


def _apply_case(case, rule_map, paper_map):
    for slug, report in list(case.reports.items()):
        if not report:
            continue
        rules = {rid.split(":", 1)[1]: ans for rid, ans in rule_map.items() if rid.startswith(slug + ":")}
        papers = {pid.split(":", 1)[1]: ans for pid, ans in paper_map.items() if pid.startswith(slug + ":")}
        case.reports[slug] = apply_answers(report, rules, papers)


ANSWER_REPORT = {"name": "report", "description": "Say what every answer means for its rule.", "input_schema": {
    "type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "why": {"type": "string", "description": "one short sentence"},
        "result": {"type": "string", "enum": ["meets", "breaks", "not_settled"]}},
        "required": ["id", "why", "result"]}}}, "required": ["answers"]}}


def judge_answers(case, asked, log=print):
    """An answer that the app would not accept is never refused before the Skeptic reads the rule with it. asked: [(question, "yes" or "no", [rule ids])]. Returns {rule id: "meets", "breaks" or "not_settled"}."""
    rows, ids = [], {}
    for question, answer, rule_ids in asked:
        for rule_id in rule_ids:
            slug, number = rule_id.split(":", 1)
            rule = next((r for r in (case.reports.get(slug) or {}).get("rules") or [] if r["id"] == number and r.get("mark") == "unknown"), None)
            if rule and rule.get("good_answer") != answer:  # an accepted answer stays accepted
                ids[f"A{len(rows) + 1}"] = rule_id
                rows.append({"id": f"A{len(rows) + 1}", "scheme": SCHEMES.get(slug, {}).get("name") or "",
                             "rule": _line_text(slug, rule.get("line")) or rule.get("words") or "", "question": question, "users_answer": answer})
    if not rows:
        return {}

    def check(r):
        got = [x.get("id") for x in r.get("answers") or []]
        return [] if sorted(got, key=str) == sorted(ids) else ["Give every id exactly once"]

    for _ in range(2):
        report = _try(lambda: run_agent(
            role="Skeptic agent", goal="Find out what each answer of the user means for its rule.", uses="nothing, only the task", limits="3 turns",
            report="every id once, with why and the result", skill_name="answers",
            task=f"{case.facts()}\n\nAnswers:\n{json.dumps(rows, ensure_ascii=False)}",
            tools=[ANSWER_REPORT], do={}, check=check, max_turns=3, log=log), log)
        if report:
            for x in report["answers"]:
                log(f"  [code] {ids[x['id']]}: {x['result']}. {x['why']}")
            return {ids[x["id"]]: x["result"] for x in report["answers"]}
    return {}


def _use_judged(case, asked, judged):
    """Write each decision into its rule. An answer that settles nothing, or that nobody could judge, never rejects anyone."""
    for _, answer, rule_ids in asked:
        other = "no" if answer == "yes" else "yes"
        for rule_id in rule_ids:
            slug, number = rule_id.split(":", 1)
            for rule in (case.reports.get(slug) or {}).get("rules") or []:
                if rule["id"] != number or rule.get("mark") != "unknown" or rule.get("good_answer") == answer:
                    continue
                result = judged.get(rule_id)
                if result == "meets":
                    rule.update({"good_answer": answer, "good_answer_differs": False})
                elif result == "breaks":
                    rule.update({"good_answer": other, "good_answer_differs": False})
                elif result == "not_settled":
                    rule.update({"good_answer": other, "good_answer_differs": False, "unsure": True})
                else:  # the check itself did not work
                    rule["unsure"] = True


def _copy_papers(case, paper_map):
    known = {}
    for slug, report in case.reports.items():
        if not report:
            continue
        for paper in report.get("papers") or []:
            key = ((paper.get("about") or ""), (paper.get("words") or ""))
            ans = paper_map.get(f"{slug}:{paper['id']}")
            if ans:
                known[key] = ans
    for slug, report in case.reports.items():
        if not report:
            continue
        papers = {}
        for paper in report.get("papers") or []:
            key = ((paper.get("about") or ""), (paper.get("words") or ""))
            if paper.get("mark") == "needed" and key in known:
                papers[paper["id"]] = known[key]
        if papers:
            case.reports[slug] = apply_answers(report, {}, papers)


def finish(case, detail_answers_in, paper_answers, log=print, more=False):
    case.deadline = time.time() + LIMIT
    case.phase = "finish"
    case.later = []  # now the slow ones are checked too
    rule_map, asked_now = {}, []
    if any(d.get("type") == "ticks" for d in case.questions.get("details") or []):
        asked = case.questions["details"]
        given = detail_answers_in if isinstance(detail_answers_in, list) else [(detail_answers_in or {}).get(str(i), "not_known") for i in range(len(asked))]
        case.questions["details"], detail_answers_in = split_ticks(asked, given + ["not_known"] * (len(asked) - len(given)))
    for i, detail in enumerate(case.questions.get("details") or []):
        answer = detail_answers_in[i] if isinstance(detail_answers_in, list) and i < len(detail_answers_in) else (
            (detail_answers_in or {}).get(str(i), "not_known") if isinstance(detail_answers_in, dict) else "not_known")
        rule_map.update(detail_answers(detail, answer))
        if detail.get("type") != "number" and answer in ("yes", "no"):  # limits in numbers are checked by code
            asked_now.append((detail.get("ask") or "", answer, [r["id"] for r in detail.get("rules") or []]))
        case.answered.append({"question": detail.get("ask") or "", "answer": answer})
    paper_map = _paper_map(case, paper_answers)
    for group in case.questions.get("papers") or []:
        case.answered.append({"question": group.get("label") or "", "answer": paper_map.get((group.get("ids") or [""])[0], "")})
        if group.get("label") and case.answered[-1]["answer"] in ("yes", "no"):
            case.held.append({"name": group["label"], "answer": case.answered[-1]["answer"]})
    _use_judged(case, asked_now, judge_answers(case, asked_now, log))
    _apply_case(case, rule_map, paper_map)
    for detail, item in zip(case.questions.get("details") or [], case.answered):
        _show_question(case, detail, item["answer"])
    case.rejected = sum(1 for s in case.shortlist if case.result(s) == "not_eligible")
    return _finish_rest(case, log, more, paper_map)


def _last_steps(case, log):
    """For every scheme that fits: the user's papers, the scheme's own text, and the steps. All at the same time, and each one only once."""
    with ThreadPoolExecutor(3) as pool:
        for work in [pool.submit(step, case, log) for step in (_use_held, check_warnings, make_plans)]:
            _try(work.result, log)


def _finish_rest(case, log, more, paper_map=None):
    case.more = more
    done = True
    if _left(case):
        # the schemes that already fit do not wait for the last search
        ahead = threading.Thread(target=_last_steps, args=(case, log), daemon=True)
        ahead.start()
        try:
            done = manager(case, log, reason="new answers came")
        except Exception as e:
            log(f"  [code] the Manager stopped: {e}")
            done = None
        ahead.join()
        _save(case)
    case.split = bool(more) and time.time() > case.deadline - LIMIT + SPLIT + 60  # the last steps need time too
    if _go_on(case, more):
        return case
    if done is None or not_finished(case):
        _safety_finish(case, log)
    _copy_papers(case, paper_map or {})
    _fill_unchecked(case)
    _last_steps(case, log)
    case.status = "results"
    return case


def go_on(case, log=print, more=True):
    """The next round, with a new clock. Everything that was already checked is kept."""
    case.deadline = time.time() + LIMIT
    case.status, case.split = "", False
    return _finish_rest(case, log, more) if case.phase == "finish" else _start_rest(case, log, more)


def tick(case, slug, papers):
    """The user ticks papers inside one scheme: {paper id: "yes" or "no"}. No AI, so it is instant."""
    report = case.reports.get(slug)
    if report:
        report = {**report, "papers": [{**p, "mark": "needed"} if p.get("id") in papers and p.get("mark") in ("have", "missing") else p
                                       for p in report.get("papers") or []]}
        case.reports[slug] = apply_answers(report, {}, papers)
    return case.result(slug)


def _said(case, rule):
    """The user's own words that decided this rule. Never the agent's own explanation."""
    if (rule.get("why") or "").startswith("You answered"):
        return rule["why"]
    facts, out = number_facts(case.task()), []
    for key in rule.get("facts") or []:
        words = re.sub(r"^(The user wrote|Details from the form):\s*", "", facts.get(key) or "")
        asked = re.match(r"Asked: (.*) - the user answered: (.*)$", words)
        out.append(f"You answered {asked[2]}: {asked[1]}" if asked else words)
    return " | ".join(w for w in out if w)


def results(case):
    """What the user sees for each scheme, best first."""
    rows = []
    for slug in case.shortlist:
        report = case.reports.get(slug) or {"rules": [], "papers": [], "result": "not_confirmed"}
        scheme = read_scheme(slug) if slug in SCHEMES else {}
        rules, papers = report.get("rules") or [], report.get("papers") or []
        rows.append({
            "slug": slug, "name": scheme.get("name") or slug, "state": scheme.get("state") or "Central",
            "result": case.result(slug),
            "steps": (case.plans.get(slug) or {}).get("steps") or [],
            "gives": (case.plans.get(slug) or {}).get("gives") or "", "asked_for": (case.plans.get(slug) or {}).get("asked_for") is not False,
            "benefits": re.sub(r"(?m)^[ \t]*>[ \t]*", "", scheme.get("benefits") or ""), "how_to_apply": scheme.get("how_to_apply") or "",
            "apply_link": scheme.get("apply_link") or "", "myscheme_link": scheme.get("myscheme_link") or "",
            "information_from": scheme.get("information_from") or "",
            "rules": [{"words": r.get("words"), "mark": r.get("mark"), "facts": r.get("facts") or [], "why": r.get("why") or "",
                       "said": _said(case, r)} for r in rules],
            "papers": papers,
            "get_papers": [p.get("words") for p in papers if p.get("mark") == "missing"],
            "still_needed": {"rules": [r.get("words") for r in rules if r.get("mark") == "unknown"],
                             "papers": [p.get("words") for p in papers if p.get("mark") == "needed"]},
            "reason": next((r.get("words") for r in rules if r.get("mark") == "fail"), ""),
            "web": case.web.get(slug) or {},
            "warnings": case.warnings.get(slug) or [],
            "check": [r.get("words") for r in rules if r.get("mark") == "unknown"],
        })
    rows.sort(key=lambda r: (ORDER.index(r["result"]) if r["result"] in ORDER else 9, not r["asked_for"]))
    return rows


def answer(message, tab="General", details="", log=print):
    """Old entry: start only."""
    case = start(message, tab, details, log=log)
    return {"kind": case.status, "to_user": case.to_user, "other_tab": case.other_tab, "case": case}
