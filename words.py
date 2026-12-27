"""The last words the user reads: simple reasons, and the user's own language. It never changes a result."""
import json, re
from agents import run_agent

ITEM = {"type": "object", "properties": {
    "slug": {"type": "string"}, "short_name": {"type": "string"}, "why": {"type": "string"},
    "next": {"type": "string", "description": "empty for a scheme that fits"},
    "gives": {"type": "string", "description": "only when the task shows what_it_gives: what this user gets, in one simple line. Otherwise empty"}},
    "required": ["slug", "short_name", "why", "next", "gives"]}
EXPLAIN = {"name": "report", "description": "Say every result in simple words.", "input_schema": {
    "type": "object", "properties": {"schemes": {"type": "array", "items": ITEM}}, "required": ["schemes"]}}
SAY = {"name": "report", "description": "Give every line in the user's language.", "input_schema": {
    "type": "object", "properties": {"lines": {"type": "array", "items": {"type": "object", "properties": {
        "n": {"type": "integer"}, "text": {"type": "string"}}, "required": ["n", "text"]}}}, "required": ["lines"]}}
FITS = ("eligible", "fits_rules")
SAID = {"eligible": "fits", "fits_rules": "fits", "can_be_eligible": "can fit after one thing is done", "not_confirmed": "not sure", "not_eligible": "not eligible"}


def language(message, lang):
    """English when the user wrote in English. Otherwise which language to write in."""
    if re.search(r"[^\W\d_a-zA-Z]", message or ""):
        return "the same language and letters as the user's message"
    return "Hindi, in Devanagari letters" if lang == "hi" else ""


def _numbers(text):
    return set(re.findall(r"\d+", (text or "").replace(",", "")))


def explain(message, details, rows, write_in, log=print):
    """{slug: {"short_name", "why", "next"}}. Empty when it could not be written, and then the page shows the scheme's own words."""
    if not rows:
        return {}
    shown = []
    for r in rows:
        mark = {"not_eligible": "fail", "not_confirmed": "unknown", "can_be_eligible": "fixable"}.get(r["result"], "pass")
        rules = [x for x in r["rules"] if x["mark"] == mark][:6]
        item = {"slug": r["slug"], "name": r["name"], "result": SAID.get(r["result"], "not sure"),
                "rules": [{"rule": (x["words"] or "")[:300], "from_the_user": (x["said"] or "")[:200]} for x in rules]}
        if r["result"] == "not_confirmed" and r["warnings"]:
            item["why_not_sure"] = [w.get("reason") or w.get("words") or "" for w in r["warnings"]]
        elif not r["rules"]:
            item["why_not_sure"] = ["We could not finish checking the rules of this scheme"]
        if r["result"] in FITS and not r["gives"]:
            item["what_it_gives"] = (r.get("benefits") or "")[:1500]
        shown.append(item)
    slugs = {r["slug"] for r in rows}
    fits = {r["slug"] for r in rows if r["result"] in FITS}
    given = f"{message}\n{details}\n" + json.dumps(shown, ensure_ascii=False)

    def check(report):
        items, bad = report.get("schemes") or [], []
        if {x.get("slug") for x in items} != slugs or len(items) != len(slugs):
            bad.append("Write every scheme once, with its own slug")
        for x in items:
            text = " ".join(x.get(k) or "" for k in ("short_name", "why", "next", "gives"))
            if not (x.get("short_name") or "").strip() or not (x.get("why") or "").strip():
                bad.append(f"{x.get('slug')}: short_name or why is empty")
            if x.get("slug") not in fits and not (x.get("next") or "").strip():
                bad.append(f"{x.get('slug')}: next is empty")
            if re.search(r"https?://|www\.", text, re.I):
                bad.append(f"{x.get('slug')}: do not write a link")
            if _numbers(text) - _numbers(given):
                bad.append(f"{x.get('slug')}: these numbers are not in the task: {', '.join(sorted(_numbers(text) - _numbers(given)))}")
        return bad

    try:
        report = run_agent(role="Planner agent", goal="Say every result in words that anyone understands.", uses="nothing, only the task",
                           limits="3 turns", report="every scheme once", skill_name="words",
                           task=f"The user wrote: {message}\nDetails from the form: {details or 'none'}\n\nThe final results:\n"
                                f"{json.dumps(shown, ensure_ascii=False)}\n\nWrite in {write_in or 'simple English'}.",
                           tools=[EXPLAIN], do={}, check=check, max_turns=3, log=log)
    except Exception as e:
        log(f"  [code] the simple words could not be written: {e}")
        report = None
    return {x["slug"]: x for x in (report or {}).get("schemes") or []}


def translate(message, lines, write_in, log=print):
    """The same lines in the user's language. A line that could not be translated stays as it is."""
    lines = list(lines)
    if not write_in or not any(lines):
        return lines

    def check(report):
        got = {x.get("n"): (x.get("text") or "").strip() for x in report.get("lines") or []}
        bad = [] if set(got) == set(range(1, len(lines) + 1)) else ["Give every line once, with its number n"]
        for n, text in got.items():
            if isinstance(n, int) and 0 < n <= len(lines) and (not text or _numbers(text) != _numbers(lines[n - 1])):
                bad.append(f"Line {n} is empty, or its numbers changed. Write numbers with the digits 0 to 9")
        return bad

    try:
        report = run_agent(role="Translator agent", goal="Say every line in the user's language, with exactly the same meaning.", uses="nothing, only the task",
                           limits="3 turns", report="every line once", skill_name="words",
                           task=f"The user wrote: {message}\n\nWrite in {write_in}.\n\nLines:\n" + "\n".join(f"{n}. {x}" for n, x in enumerate(lines, 1)),
                           tools=[SAY], do={}, check=check, max_turns=3, log=log)
    except Exception as e:
        log(f"  [code] the lines could not be translated: {e}")
        report = None
    got = {x["n"]: x["text"].strip() for x in (report or {}).get("lines") or []}
    return [got.get(n) or x for n, x in enumerate(lines, 1)]
