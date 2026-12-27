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


def _search(system, task, log):
    """Government sites only. If the API does not accept the list of sites, search everywhere and keep only official pages."""
    messages = [{"role": "user", "content": task}]
    try:
        return ask_ai(system, messages, [{**TOOL, "allowed_domains": list(OFFICIAL)}])
    except RuntimeError as e:
        if "400" not in str(e):
            raise
        log("  [code] searching without the list of sites")
        return ask_ai(system, messages, [TOOL])


def look_up(facts, log=print):
    """Lines from official pages, and one sentence about what was not found: ([{"scheme", "text", "words", "url", "title"}], remark)."""
    system = "\n".join(["You are the Web agent in a team that helps people in India find government schemes.", skill("shared"), skill("web")])
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).strftime("%d %B %Y")
    reply = _search(system, f"Today is {today}.\n\n{facts}\n\n{LANGUAGE}", log)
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
            if _numbers(said) <= _numbers(facts + today) and not re.search(r"https?://|www\.", said, re.I):
                remark = said
            continue
        proof = [c for c in proof if official(c.get("url")) and (c.get("cited_text") or "").strip()]
        words = " ".join(" ".join(c["cited_text"].split()) for c in proof)
        known = _numbers(words + " " + " ".join(c.get("title") or "" for c in proof) + " " + facts)
        if not proof or not name or not _numbers(said) <= known:
            log(f"  [code] left out, not proven by an official page: {name} :: {said}"[:200])
            continue
        if (name, said) not in seen:
            seen.add((name, said))
            lines.append({"scheme": name, "text": said, "words": words, "url": proof[0]["url"], "title": proof[0].get("title") or ""})
    log(f"  [Web agent] {used} searches, {len(lines)} lines from official pages")
    return lines[:6], remark
