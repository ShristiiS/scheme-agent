"""The team: Front Desk, Manager (master), Finder, Rule and Skeptic, working on one case."""
import json, re, threading
from concurrent.futures import ThreadPoolExecutor
from agents import double_check, rule_agent, run_agent
from schemes import SCHEMES, STATES, TABS, find_scheme, search_schemes

TOP = 10             # schemes the Finder may put forward each time it is called
MANAGER_TURNS = 15
FINDER_TURNS = 7
ALL_TABS = ["General"] + list(TABS)


class Case:
    """Working memory: everything about this one visit. It is gone when the visit ends."""

    def __init__(self, message, tab="General", details=""):
        self.message, self.tab, self.details = message, tab, details
        self.part = ""         # the user's exact words for the part to do, from the Front Desk
        self.shortlist = {}    # slug -> ""
        self.checked = {}      # slug -> the Rule agent's report, or None if it could not finish
        self.double_checked = set()
        self.finder_calls = 0

    def facts(self):
        return f"The user wrote: {self.message}" + (f"\nDetails from the form: {self.details}" if self.details else "")

    def task(self):
        return self.facts() + (f"\nDo only this part: {self.part}" if self.part else "")

    def waiting(self):
        return [s for s in self.shortlist if s not in self.checked]

    def result(self, slug):
        return self.checked[slug]["result"] if self.checked.get(slug) else "not_confirmed"


# ---------------------------------------------------------------- Front Desk
FRONT_REPORT = {"name": "report", "description": "Say what should happen with this question.", "input_schema": {
    "type": "object", "properties": {
        "action": {"type": "string", "enum": ["pass", "wrong_tab", "unclear", "reply"]},
        "part": {"type": "string", "description": "the user's exact words for the part to do, empty when everything should be done"},
        "other_tab": {"type": "string", "enum": [""] + ALL_TABS, "description": "the right tab, or the tab for the part we leave out. Otherwise empty"},
        "to_user": {"type": "string", "description": "what to tell the user. Empty when nothing needs saying"}},
    "required": ["action", "part", "other_tab", "to_user"]}}


def front_desk(case, log=print):
    def check(r):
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

    return run_agent(
        role="Front Desk agent", goal="Understand what the user wants and send it the right way.", uses="nothing, only your judgement",
        limits="3 turns", report="what should happen with this question", skill_name="front_desk",
        task=f"Open tab: {case.tab}\nAll tabs: {', '.join(ALL_TABS)}\n\n{case.facts()}",
        tools=[FRONT_REPORT], do={}, check=check, max_turns=3, log=log)


# ---------------------------------------------------------------- Finder
STATE = {"type": "string", "enum": [""] + STATES, "description": "the user's state, or empty if not known"}
SEARCH = {"name": "search_schemes", "description": "Search all schemes by need. Gives this state's schemes and all-India ones.",
          "input_schema": {"type": "object", "properties": {"words": {"type": "string"}, "state": STATE}, "required": ["words", "state"]}}
FIND = {"name": "find_scheme", "description": "Find a scheme by its name.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "state": STATE}, "required": ["name", "state"]}}
FINDER_REPORT = {"name": "report", "description": "Give the schemes that may fit, best first.", "input_schema": {
    "type": "object", "properties": {"slugs": {"type": "array", "items": {"type": "string"}}},
    "required": ["slugs"]}}


def _state_in(case):
    text = (case.message + " " + (case.details or "")).lower()
    found = [s for s in STATES if s.lower() in text]
    return max(found, key=len) if found else None


def finder(case, reason, log=print):
    seen = set()

    def cards(result):
        for s in result.get("schemes", []):
            seen.add(s["slug"])
            s["first_rules"] = SCHEMES[s["slug"]]["eligibility_text"][:200]
        return result

    def check(r):
        problems = [f"You have not seen a scheme called {s}. Report only schemes from your searches" for s in r["slugs"] if s not in seen]
        problems += [f"{s} was already checked. Leave it out" for s in r["slugs"] if s in case.checked]
        if len(r["slugs"]) > TOP:
            problems.append(f"At most {TOP} schemes. Keep the best ones")
        return problems

    case.finder_calls += 1
    done = ", ".join(case.checked) or "none"
    first = ""
    if reason == "first_search":
        found = cards(search_schemes(case.message, _state_in(case), case.tab, case.checked))
        first = "\n\nFirst search with the user's own words:\n" + json.dumps(found, ensure_ascii=False)
    report = run_agent(
        role="Finder agent", goal="Find the schemes that may fit this need.", uses="search_schemes, find_scheme",
        limits=f"{FINDER_TURNS} turns, and {TOP} schemes in your report", report="the slugs of the schemes that may fit, best first",
        skill_name="finder",
        task=f"Reason: {reason}\n\n{case.task()}\n\nSchemes already checked: {done}{first}",
        tools=[SEARCH, FIND, FINDER_REPORT],
        do={"search_schemes": lambda words, state="": cards(search_schemes(words, state or None, case.tab, case.checked)),
            "find_scheme": lambda name, state="": cards(find_scheme(name, state or None))},
        check=check, max_turns=FINDER_TURNS, log=log)
    if not report:
        return {"error": "The Finder did not finish"}
    for slug in report["slugs"]:
        case.shortlist[slug] = ""
    return {"found": [{"slug": slug, "name": SCHEMES[slug]["name"]} for slug in report["slugs"]]}


# ---------------------------------------------------------------- Rule, for several schemes at the same time
_print = threading.Lock()


def check_schemes(case, slugs, log=print):
    slugs = [s for s in dict.fromkeys(slugs) if s in case.shortlist and s not in case.checked][:TOP]
    if not slugs:
        return {"error": "None of these is waiting to be checked", "waiting": case.waiting()}

    def one(slug):
        lines = []
        try:
            report = rule_agent(slug, case.task(), log=lines.append)
        except Exception as e:
            lines.append(f"  [code] could not check this scheme: {e}")
            report = None
        with _print:
            log(f"  --- {SCHEMES[slug]['name']}")
            for line in lines:
                log("  " + line)
        return slug, report

    with ThreadPoolExecutor(5) as pool:
        case.checked.update(pool.map(one, slugs))
    answer = []
    for slug in slugs:
        r = case.checked[slug] or {"rules": [], "papers": []}
        answer.append({"slug": slug, "result": case.result(slug),
                       "failed": [x["words"][:120] for x in r["rules"] if x["mark"] == "fail"],
                       "missing": [x["words"][:80] for x in r["rules"] + r["papers"] if x["mark"] in ("fixable", "missing")],
                       "unknown": [x["question"] for x in r["rules"] + r["papers"] if x["mark"] == "unknown" and x["question"]]})
    return {"checked": answer, "still_waiting": case.waiting()}


def double_check_schemes(case, slugs, log=print):
    slugs = [s for s in dict.fromkeys(slugs) if s in case.checked and s not in case.double_checked]
    if not slugs:
        return {"error": "None of these is waiting to be double-checked"}

    def one(slug):
        if case.checked[slug] is None:
            return slug, None
        lines = []
        try:
            report = double_check(slug, case.task(), case.checked[slug], log=lines.append)
        except Exception as e:
            lines.append(f"  [code] could not double-check this scheme: {e}")
            report = None
        with _print:
            log(f"  --- {SCHEMES[slug]['name']}")
            for line in lines:
                log("  " + line)
        return slug, report

    with ThreadPoolExecutor(5) as pool:
        for slug, report in pool.map(one, slugs):
            case.checked[slug] = report
            case.double_checked.add(slug)
    answer = []
    for slug in slugs:
        r = case.checked[slug] or {"rules": [], "papers": []}
        answer.append({"slug": slug, "result": case.result(slug),
                       "failed": [x["words"][:120] for x in r["rules"] if x["mark"] == "fail"],
                       "missing": [x["words"][:80] for x in r["rules"] + r["papers"] if x["mark"] in ("fixable", "missing")],
                       "unknown": [x["question"] for x in r["rules"] + r["papers"] if x["mark"] == "unknown" and x["question"]]})
    return {"double_checked": answer}


# ---------------------------------------------------------------- Manager, the master
CALL_FINDER = {"name": "call_finder", "description": "The Finder agent searches for schemes.",
               "input_schema": {"type": "object", "properties": {
                   "reason": {"type": "string", "enum": ["first_search", "try_other_words", "next_best"]}}, "required": ["reason"]}}
CALL_RULE = {"name": "call_rule", "description": "The Rule agent proves whether the person qualifies. Send all the schemes you want checked together.",
             "input_schema": {"type": "object", "properties": {"slugs": {"type": "array", "items": {"type": "string"}}}, "required": ["slugs"]}}
CALL_SKEPTIC = {"name": "call_skeptic", "description": "The Skeptic checks the Rule agent's marks. Send the schemes that are already checked.",
                "input_schema": {"type": "object", "properties": {"slugs": {"type": "array", "items": {"type": "string"}}}, "required": ["slugs"]}}
MANAGER_REPORT = {"name": "report", "description": "Say that the work is finished.", "input_schema": {
    "type": "object", "properties": {"finished": {"type": "boolean"}}, "required": ["finished"]}}


def not_finished(case):
    """Code's lock: the Manager cannot stop while something is unproven."""
    if case.waiting():
        return [f"Not finished: these schemes are not checked yet: {', '.join(case.waiting())}"]
    pending = [s for s in case.checked if s not in case.double_checked]
    if pending:
        return [f"Not finished: these schemes are not double-checked yet: {', '.join(pending)}"]
    if not case.shortlist and case.finder_calls < 2:
        return ["Not finished: nothing was found, and only one kind of search was tried"]
    return []


def manager(case, log=print):
    return run_agent(
        role="Manager agent", goal="Get the user a correct and proven answer.", uses="call_finder, call_rule, call_skeptic",
        limits=f"{MANAGER_TURNS} turns", report="finished true, only when the work is finished", skill_name="manager",
        task=f"{case.task()}\n\nIn the team today: Finder, Rule and Skeptic. Questions for the user are collected for later, so do not wait for answers.",
        tools=[CALL_FINDER, CALL_RULE, CALL_SKEPTIC, MANAGER_REPORT],
        do={"call_finder": lambda reason: finder(case, reason, lambda x: log("  " + x)),
            "call_rule": lambda slugs: check_schemes(case, slugs, lambda x: log("  " + x)),
            "call_skeptic": lambda slugs: double_check_schemes(case, slugs, lambda x: log("  " + x))},
        check=lambda r: (["The work is not finished"] if not r.get("finished") else []) + not_finished(case),
        max_turns=MANAGER_TURNS, log=log)


def answer(message, tab="General", details="", log=print):
    """One question from start to end."""
    case = Case(message, tab, details)
    first = front_desk(case, log) or {"action": "pass", "part": "", "other_tab": "", "to_user": ""}
    if first["action"] != "pass":
        return {"kind": first["action"], "to_user": first["to_user"], "other_tab": first["other_tab"], "case": case}
    case.part = first["part"]
    try:
        done = manager(case, log)
    except Exception as e:
        log(f"  [code] the Manager stopped: {e}")
        done = None
    if not done:
        log("  [code] safety net: finishing the work in the normal order")
        if not case.shortlist:
            finder(case, "first_search", log)
        if case.waiting():
            check_schemes(case, case.waiting(), log)
        pending = [s for s in case.checked if s not in case.double_checked]
        if pending:
            double_check_schemes(case, pending, log)
    return {"kind": "schemes", "to_user": first["to_user"], "other_tab": first["other_tab"], "case": case}
