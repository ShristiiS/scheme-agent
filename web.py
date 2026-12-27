"""Web search: only for a last date, or a scheme that is not in the file. Only lines proven by an official page are kept."""
import datetime, re
from urllib.parse import urlparse
import agents
from agents import ask_ai, skill
from planner import LANGUAGE

SEARCHES = 2
OFFICIAL = ("gov.in", "nic.in")
TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": SEARCHES}
SEARCH_PRICE = 0.01  # dollars for one search


def official(url):
    host = (urlparse(url or "").hostname or "").lower()
    return urlparse(url or "").scheme in ("http", "https") and any(host == d or host.endswith("." + d) for d in OFFICIAL)


def _numbers(text):
    return set(re.findall(r"\d+", (text or "").replace(",", "")))


def _search(system, task, log, searches=SEARCHES):
    """Government sites only. If the API does not accept the list of sites, search everywhere and keep only official pages."""
    messages, tool = [{"role": "user", "content": task}], {**TOOL, "max_uses": searches}
    try:
        return ask_ai(system, messages, [{**tool, "allowed_domains": list(OFFICIAL)}])
    except RuntimeError as e:
        if "400" not in str(e):
            raise
        log("  [code] searching without the list of sites")
        return ask_ai(system, messages, [tool])


def _proven(reply, given, log, most=6, unsure=None):
    """Only the lines that an official page proves, and one sentence about what was not found.
    unsure: a list that gets the lines from an official page whose numbers we could not check."""
    used = ((reply.get("usage") or {}).get("server_tool_use") or {}).get("web_search_requests") or 0
    agents.spent["cost"] += used * SEARCH_PRICE
    written = [["", []]]  # one entry for each line the agent wrote: its text, and the proof under it
    for block in reply.get("content") or []:
        if block.get("type") == "server_tool_use":
            log(f"  [Web agent] uses web_search {block.get('input')}")
        if block.get("type") != "text":
            continue
        for n, part in enumerate((block.get("text") or "").split("\n")):
            if n:
                written.append(["", []])
            written[-1][0] += part
            if part.strip():
                written[-1][1] += block.get("citations") or []
    lines, remark, seen = [], "", set()
    for text, proof in written:
        name, mark, said = " ".join(text.split()).strip(" -*•#").partition("::")
        name, said = name.strip(" *"), said.strip(" *")
        if not mark or len(said) < 3:
            continue
        if name.upper() == "NOT FOUND":
            if _numbers(said) <= _numbers(given) and not re.search(r"https?://|www\.", said, re.I):
                remark = said
            continue
        proof = [c for c in proof if official(c.get("url")) and (c.get("cited_text") or "").strip()]
        words = " ".join(" ".join(c["cited_text"].split()) for c in proof)
        known = _numbers(words + " " + " ".join(c.get("title") or "" for c in proof) + " " + given)
        if not proof or not name or not _numbers(said) <= known:
            if unsure is not None and proof and name:
                unsure.append({"text": said, "url": proof[0]["url"]})
            log(f"  [code] left out, not proven by an official page: {name} :: {said}"[:200])
            continue
        if (name, said) not in seen:
            seen.add((name, said))
            lines.append({"scheme": name, "text": said, "words": words, "url": proof[0]["url"], "title": proof[0].get("title") or ""})
    log(f"  [Web agent] {used} searches, {len(lines)} lines from official pages")
    return lines[:most], remark


def _system():
    return "\n".join(["You are the Web agent in a team that helps people in India find government schemes.", skill("shared"), skill("web")])


def _today():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).strftime("%d %B %Y")


def look_up(facts, log=print):
    """Lines from official pages, and one sentence about what was not found: ([{"scheme", "text", "words", "url", "title"}], remark)."""
    today = _today()
    reply = _search(_system(), f"Today is {today}. You have {SEARCHES} searches.\n\n{facts}\n\n{LANGUAGE}", log)
    return _proven(reply, facts + today, log)


def missing_rules(scheme, clue, log=print):
    """One search for the rules that our file may not have. Nothing about the user is sent. Returns the rules, and the ones to confirm."""
    today = _today()
    task = (f"Today is {today}. You have 1 search.\n\nFind the missing rules of this scheme: {scheme['name']} ({scheme['state'] or 'Central government'})\n"
            f"Why we think a rule is missing: {clue}\n\nThe rules we already have:\n{scheme['eligibility']}\n\nWrite in English.")
    unsure = []
    return _proven(_search(_system(), task, log, 1), task, log, 12, unsure)[0], unsure
