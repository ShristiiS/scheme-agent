"""Two agents turn a scheme into cards, and code checks and saves them."""
import hashlib, json, os, re
from agents import _plain, number_scheme, run_agent
from match import EDU, LABELS, OPTIONS, PAPER_LABELS, PEOPLE, YESNO
from schemes import STATES

HERE = os.path.dirname(os.path.abspath(__file__))
WHO = PEOPLE + ["family"]
FIELDS = list(LABELS) + ["other"]
TESTS = ["below", "at_most", "above", "at_least", "between", "is", "is_not", "one_of", "none_of", "yes", "no"]
PAPERS = list(PAPER_LABELS) + ["other"]
NUMBERS = {"age", "yearly_income", "marks_percent", "disability_percent", "land_acres", "children_count", "years_in_state"}
STUDY = {"education_now", "education_done"}
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}
NEED_VALUE = {"below", "at_most", "above", "at_least", "between", "is", "is_not", "one_of", "none_of"}

RULE_CARD = {"type": "object", "properties": {
    "line": {"type": "string"}, "words": {"type": "string"},
    "who": {"type": "string", "enum": WHO}, "field": {"type": "string", "enum": FIELDS},
    "test": {"type": "string", "enum": TESTS},
    "value": {"type": "string"}, "value_2": {"type": "string"},
    "values": {"type": "array", "items": {"type": "string"}},
    "either": {"type": "string"},
    "only_if": {"type": "array", "items": {"type": "object", "properties": {
        "who": {"type": "string", "enum": WHO}, "field": {"type": "string", "enum": FIELDS},
        "test": {"type": "string", "enum": TESTS}, "value": {"type": "string"}},
        "required": ["who", "field", "test", "value"]}},
    "can_change": {"type": "boolean"}, "extra": {"type": "boolean"}},
    "required": ["line", "words", "who", "field", "test", "can_change", "extra"]}
PAPER_CARD = {"type": "object", "properties": {
    "line": {"type": "string"}, "words": {"type": "string"},
    "who": {"type": "string", "enum": WHO},
    "accepts": {"type": "array", "items": {"type": "string", "enum": PAPERS}},
    "bring_along": {"type": "boolean"},
    "only_if": RULE_CARD["properties"]["only_if"]},
    "required": ["line", "words", "who", "accepts", "bring_along"]}
NOTE = {"type": "object", "properties": {
    "words": {"type": "string", "description": "exact words from the scheme, copied"},
    "reason": {"type": "string", "description": "why, in 20 words or less"}},
    "required": ["words", "reason"]}
FITS = {"type": "boolean", "description": "true when these cards together say exactly what the scheme says. false when they would change its meaning, for example when different people must follow different rules. Then code will not use the cards, and the scheme is read in full for each user. Being false is not a mistake. A rule or paper with no matching field is not a reason for false. Its card is other, and it is read later."}
WHY_NOT = {"type": "string", "description": "when fits is false: why, in 20 words or less. Otherwise empty"}
RULE_REPORT = {"name": "report", "description": "Give the cards for this scheme.", "input_schema": {
    "type": "object", "properties": {
        "rules": {"type": "array", "items": RULE_CARD},
        "papers": {"type": "array", "items": PAPER_CARD},
        "left_out": {"type": "array", "items": {"type": "object", "properties": {
            "line": {"type": "string"}, "reason": {"type": "string"}}, "required": ["line", "reason"]}},
        "fits": FITS, "why_not": WHY_NOT},
    "required": ["rules", "papers", "left_out", "fits", "why_not"]}}
SKEPTIC_CARD = {"type": "object", "properties": {
    **RULE_CARD["properties"], **PAPER_CARD["properties"],
    "id": {"type": "string"}, "kind": {"type": "string", "enum": ["rule", "paper"]},
    "not_a_card": {"type": "boolean"}},
    "required": ["id", "kind", "line", "words", "who", "not_a_card"]}
SKEPTIC_REPORT = {"name": "report", "description": "Give your own card for every id.", "input_schema": {
    "type": "object", "properties": {
        "cards": {"type": "array", "items": SKEPTIC_CARD},
        "missed": {"type": "array", "items": {"type": "object", "properties": {
            **RULE_CARD["properties"], **PAPER_CARD["properties"],
            "kind": {"type": "string", "enum": ["rule", "paper"]}},
            "required": ["line", "words", "who", "kind"]}},
        "fits": FITS, "why_not": WHY_NOT},
    "required": ["cards", "missed", "fits", "why_not"]}}
AGAIN_REPORT = {"name": "report", "description": "Give a new card, or not_a_card, for each dispute id.", "input_schema": {
    "type": "object", "properties": {
        "cards": {"type": "array", "items": SKEPTIC_CARD}},
    "required": ["cards"]}}
WARNING_KINDS = ["other_scheme", "name_and_rules", "two_rules", "other_document"]
WARNING_REPORT = {"name": "report", "description": "Give the warnings. Usually an empty list.", "input_schema": {
    "type": "object", "properties": {"warnings": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": WARNING_KINDS}, **NOTE["properties"]}, "required": ["kind", "words", "reason"]}}},
    "required": ["warnings"]}}
AGREE_REPORT = {"name": "report", "description": "Say for each warning if you agree.", "input_schema": {
    "type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "agree": {"type": "boolean"}}, "required": ["id", "agree"]}}},
    "required": ["answers"]}}


def _lines(scheme):
    lines = {}
    for key in ("eligibility", "benefits", "papers"):
        lines.update(scheme[key])
    return lines


def _hash(scheme):
    text = json.dumps({k: scheme[k] for k in ("name", "eligibility", "benefits", "papers")}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _allowed():
    values = {k: OPTIONS[k] for k in OPTIONS}
    values.update({k: ["yes", "no"] for k in YESNO})
    values["state"] = STATES
    values["education_now"] = EDU + ["iti_diploma"]
    values["education_done"] = EDU + ["iti_diploma"]
    return ("Allowed who: " + ", ".join(WHO) +
            "\nAllowed fields and values: " + json.dumps(values, ensure_ascii=False) +
            "\nNumber fields: " + ", ".join(sorted(NUMBERS)) +
            "\nTests: " + ", ".join(TESTS) +
            "\nPaper types: " + ", ".join(PAPERS) + ', or other:<words>' +
            "\nEducation order: " + ", ".join(EDU) + ", and iti_diploma is not in the order")


def _scheme_task(scheme):
    keep = ("name", "state", "for", "about", "eligibility", "benefits", "papers")
    return "Scheme:\n" + json.dumps({k: scheme[k] for k in keep}, ensure_ascii=False) + "\n\n" + _allowed()


def _fix_line(item, lines):
    raw = str(item.get("line") or "")
    found = re.match(r"\s*([EBP]\d+)", raw, re.I)
    if found:
        item["line"] = found.group(1).upper()
    words = item.get("words") or ""
    here = item.get("line")
    if here in lines and _plain(words) and _plain(words) in _plain(lines[here]):
        return
    hits = [k for k, text in lines.items() if _plain(words) and _plain(words) in _plain(text)]
    if len(hits) == 1:
        item["line"] = hits[0]


def _money(value):
    text = str(value).replace("₹", "").replace(",", "").replace("/-", "").strip()
    try:
        number = float(text)
        return str(int(number)) if number == int(number) else str(number)
    except ValueError:
        return str(value).strip()


def _study(value):
    text = str(value).strip().lower().replace(".", "")
    text = re.sub(r"^class\s+", "", text)
    text = re.sub(r"(st|nd|rd|th)$", "", text).strip()
    if text in ROMAN:
        return f"class {ROMAN[text]}"
    if text.isdigit() and 1 <= int(text) <= 12:
        return f"class {int(text)}"
    low = str(value).strip().lower()
    if re.match(r"post[\s-]*doc", low):
        return "post-doctoral"
    return low if low in EDU + ["iti_diploma"] else str(value).strip()


def _fix_value(field, value):
    if value in (None, ""):
        return ""
    if field in NUMBERS:
        return _money(value)
    if field in STUDY:
        return _study(value)
    if field == "state":
        for state in STATES:
            if state.lower() == str(value).strip().lower():
                return state
    return str(value).strip()


def repair_rule(card, lines):
    _fix_line(card, lines)
    field = card.get("field")
    card["value"] = _fix_value(field, card.get("value"))
    card["value_2"] = _fix_value(field, card.get("value_2"))
    card["values"] = [_fix_value(field, v) for v in card.get("values") or []]
    for cond in card.get("only_if") or []:
        cond["value"] = _fix_value(cond.get("field"), cond.get("value"))
    card["can_change"] = bool(card.get("can_change"))
    card["extra"] = bool(card.get("extra"))
    card["either"] = card.get("either") or ""
    card["only_if"] = card.get("only_if") or []
    return card


def repair_paper(card, lines):
    _fix_line(card, lines)
    accepts = []
    for kind in card.get("accepts") or []:
        kind = str(kind).strip()
        if kind == "other" or kind.startswith("other:"):
            words = kind.split(":", 1)[1] if ":" in kind else (card.get("words") or "paper")
            accepts.append("other:" + words)
        else:
            accepts.append(kind)
    card["accepts"] = accepts
    card["bring_along"] = bool(card.get("bring_along"))
    card["only_if"] = card.get("only_if") or []
    for cond in card["only_if"]:
        cond["value"] = _fix_value(cond.get("field"), cond.get("value"))
    return card


def _fits(field, value):
    if field == "other" or value in (None, ""):
        return True
    if field in NUMBERS:
        try:
            float(value)
            return True
        except (TypeError, ValueError):
            return False
    if field == "state":
        return value in STATES
    allowed = OPTIONS.get(field) or (["yes", "no"] if field in YESNO else None)
    if field in STUDY:
        allowed = EDU + ["iti_diploma"]
    if allowed:
        return str(value).lower() in [str(x).lower() for x in allowed]
    return True


def check_rule(card, lines):
    problems = []
    line = card.get("line")
    if line not in lines:
        problems.append(f"The line number does not exist: {line}")
    elif not _plain(card.get("words") or "") or _plain(card["words"]) not in _plain(lines[line]):
        problems.append(f"These words are not inside {line}: {card.get('words')}")
    if card.get("who") not in WHO:
        problems.append(f"Unknown person: {card.get('who')}")
    if card.get("field") not in FIELDS:
        problems.append(f"Unknown field: {card.get('field')}")
    if card.get("field") != "other":
        if card.get("test") not in TESTS:
            problems.append(f"Unknown test: {card.get('test')}")
        if card.get("test") in NEED_VALUE and not (card.get("values") if card.get("test") in ("one_of", "none_of") else card.get("value")):
            problems.append(f"This test needs a value: {card.get('words')}")
        if card.get("test") == "between" and not card.get("value_2"):
            problems.append(f"between needs a second value: {card.get('words')}")
        for value in ([card.get("value"), card.get("value_2")] + list(card.get("values") or [])):
            if value and not _fits(card.get("field"), value):
                problems.append("Unknown state: " + str(value) if card.get("field") == "state" else f"This value does not fit {card.get('field')}: {value}")
    for cond in card.get("only_if") or []:
        if cond.get("field") == "state" and cond.get("value") not in STATES:
            problems.append(f"Unknown state: {cond.get('value')}")
        elif cond.get("value") and not _fits(cond.get("field"), cond.get("value")):
            problems.append(f"This value does not fit {cond.get('field')}: {cond.get('value')}")
    return problems


def check_paper(card, lines):
    problems = []
    line = card.get("line")
    if line not in lines:
        problems.append(f"The line number does not exist: {line}")
    elif not _plain(card.get("words") or "") or _plain(card["words"]) not in _plain(lines[line]):
        problems.append(f"These words are not inside {line}: {card.get('words')}")
    if card.get("who") not in WHO:
        problems.append(f"Unknown person: {card.get('who')}")
    for kind in card.get("accepts") or []:
        if kind not in PAPER_LABELS and kind != "other" and not str(kind).startswith("other:"):
            problems.append(f"Unknown paper type: {kind}")
    if not card.get("bring_along") and not card.get("accepts"):
        problems.append(f"A paper needs accepts or bring_along: {card.get('words')}")
    return problems


def _need_lines(report, scheme):
    used = {x.get("line") for x in report.get("rules") or []} | {x.get("line") for x in report.get("papers") or []}
    used |= {x.get("line") for x in report.get("left_out") or []}
    return [f"{line} is not in the report" for line in list(scheme["eligibility"]) + list(scheme["papers"]) if line not in used]


def _scheme_blob(scheme, how=False):
    parts = [scheme.get("name") or "", scheme.get("about") or ""] + list(_lines(scheme).values())
    if how:
        parts.append(scheme.get("how_to_apply") or "")
    return _plain(" ".join(parts))


def _exact(text, scheme, how=False):
    return (not text) or (_plain(text) and _plain(text) in _scheme_blob(scheme, how))


def keep_notes(entries, scheme, log=print, how=False):
    """Drop only the notes whose words are not in the scheme. Do not send the report back."""
    kept = []
    for item in entries or []:
        words = (item.get("words") if isinstance(item, dict) else item) or ""
        if _exact(words, scheme, how):
            kept.append(item if isinstance(item, dict) else {"words": words, "reason": ""})
        else:
            log(f"  [code] dropped words that are not in the scheme: {words}")
    return kept


def _is_paper(card):
    """An empty accepts on a rule does not make it a paper."""
    return card["kind"] == "paper" if card.get("kind") else "field" not in card


def _paper_token(text):
    text = str(text).lower().strip()
    return "other" if text.startswith("other") else text


def _paper_accepts(card):
    accepts = {_paper_token(x) for x in card.get("accepts") or []}
    return sorted(accepts - {"other"} or accepts)


def same_form(card):
    """Bring a rule card to the form used for comparing."""
    if _is_paper(card):
        return {"who": card.get("who"), "accepts": _paper_accepts(card),
                "bring_along": bool(card.get("bring_along")), "only_if": card.get("only_if") or [],
                "not_a_card": bool(card.get("not_a_card"))}
    field, test = card.get("field"), card.get("test")
    raw = card.get("value")
    if isinstance(raw, list):
        values, value = list(card.get("values") or raw), ""
    else:
        values, value = list(card.get("values") or []), raw or ""
    value_2 = card.get("value_2") or ""
    if field == "other":
        return {"who": card.get("who"), "field": "other", "only_if": card.get("only_if") or [],
                "extra": bool(card.get("extra")), "can_change": bool(card.get("can_change")),
                "not_a_card": bool(card.get("not_a_card"))}
    if test == "is" and value:
        test, values = "one_of", [value]
    if test == "is_not" and value:
        test, values = "none_of", [value]
    if field in STUDY and test == "between" and value and value_2:
        if str(value_2).lower() == EDU[-1]:
            test, values, value_2 = "at_least", [], ""
        elif value in EDU and value_2 in EDU:
            values = EDU[EDU.index(value):EDU.index(value_2) + 1]
            test, value, value_2 = "one_of", values, ""
    if test in ("one_of", "none_of"):
        values = sorted({str(v).lower() for v in (values or ([value] if value else []))})
        value = ""
    return {"who": card.get("who"), "field": field, "test": test, "value": str(value).lower(),
            "value_2": str(value_2).lower(), "values": values, "only_if": card.get("only_if") or [],
            "extra": bool(card.get("extra")), "can_change": bool(card.get("can_change")),
            "not_a_card": bool(card.get("not_a_card"))}


def _either_sets(cards):
    groups = {}
    for card in cards:
        name = card.get("either") or ""
        if name:
            groups.setdefault(name, set()).add(card["id"])
    return {card["id"]: frozenset(groups.get(card.get("either") or "", {card["id"]})) for card in cards}


def cards_differ(a, b, either_a=None, either_b=None):
    if bool(a.get("not_a_card")) != bool(b.get("not_a_card")):
        return True
    if a.get("not_a_card") and b.get("not_a_card"):
        return False
    if _is_paper(a) and _is_paper(b):
        if a.get("bring_along") and b.get("bring_along"):
            return False
    fa, fb = same_form(a), same_form(b)
    fa.pop("can_change", False)
    fb.pop("can_change", False)
    if fa != fb:
        return True
    if either_a is not None and either_b is not None and either_a != either_b:
        return True
    return False  # only can_change may differ


def bind(card, item):
    """Kind, line and words come from the id and never change."""
    out = dict(card)
    out["id"], out["kind"], out["line"], out["words"] = item["id"], item["kind"], item["line"], item["words"]
    return out


def same_word_groups(rule_cards, skeptic_cards):
    """When several items have the same words, the same set of cards is no dispute."""
    disputed = []
    used = set()
    for card in rule_cards:
        key = _plain(card.get("words") or "")
        group_r = [c for c in rule_cards if _plain(c.get("words") or "") == key]
        group_s = [c for c in skeptic_cards if _plain(c.get("words") or "") == key]
        if card["id"] in used:
            continue
        if len(group_r) > 1 or len(group_s) > 1:
            used.update(c["id"] for c in group_r)
            forms_r = sorted(json.dumps(same_form(c), sort_keys=True) for c in group_r)
            forms_s = sorted(json.dumps(same_form(c), sort_keys=True) for c in group_s)
            if forms_r != forms_s:
                disputed.extend(group_r)
            continue
        other = next((c for c in skeptic_cards if c.get("id") == card["id"]), {"not_a_card": True})
        if cards_differ(card, other):
            disputed.append(card)
        used.add(card["id"])
    return disputed


def settle(rule_card, skeptic_card, kind):
    """Unresolved result. A rule stays a rule with field other."""
    words = rule_card.get("words") or skeptic_card.get("words") or ""
    if kind == "rule":
        return {"id": rule_card.get("id"), "line": rule_card.get("line"), "words": words,
                "who": rule_card.get("who") or skeptic_card.get("who") or "helped",
                "field": "other", "test": "yes", "value": "", "value_2": "", "values": [],
                "either": "", "only_if": [], "can_change": False, "extra": False, "kind": "rule", "unsure": True}
    if (skeptic_card and not rule_card.get("not_a_card") and not skeptic_card.get("not_a_card")
            and _paper_accepts(rule_card) == _paper_accepts(skeptic_card)):
        # both agree on the paper: keep it, and use the safe choice only for the part that differs
        same_who = rule_card.get("who") == skeptic_card.get("who")
        same_if = (rule_card.get("only_if") or []) == (skeptic_card.get("only_if") or [])
        return {**rule_card, "who": rule_card.get("who") if same_who else "family", "kind": "paper",
                "bring_along": bool(rule_card.get("bring_along") and skeptic_card.get("bring_along")),
                "only_if": (rule_card.get("only_if") or []) if same_if else [], "unsure": True}
    return {"id": rule_card.get("id"), "line": rule_card.get("line"), "words": words,
            "who": rule_card.get("who") or "helped", "accepts": ["other:" + words],
            "bring_along": False, "only_if": [], "kind": "paper", "unsure": True}


def take_again(report, wanted):
    """Ignore extra ids. Keep only the asked ids."""
    cards = [c for c in report.get("cards") or [] if c.get("id") in wanted]
    conflicts = [c for c in report.get("conflicts") or [] if c.get("id") in wanted]
    return {"cards": cards, "conflicts": conflicts}


def kept_conflicts(conflicts, answers):
    agreed = {a["id"] for a in answers or [] if a.get("agree")}
    return [c for c in conflicts if c.get("id") in agreed]


def to_match_rule(card, n):
    test = card.get("test")
    value = card.get("values") if test in ("one_of", "none_of") else card.get("value")
    if card.get("field") in NUMBERS or (card.get("field") in STUDY and test == "between"):
        if test not in ("one_of", "none_of") and value not in ("", None):
            try:
                value = int(value) if float(value) == int(float(value)) else float(value)
            except (TypeError, ValueError):
                pass
    value_2 = card.get("value_2") or None
    if value_2 not in (None, "") and card.get("field") in NUMBERS:
        try:
            value_2 = int(value_2) if float(value_2) == int(float(value_2)) else float(value_2)
        except (TypeError, ValueError):
            pass
    out = {"id": card.get("id") or f"R{n}", "line": card["line"], "words": card["words"], "who": card["who"],
           "field": card["field"], "test": test, "value": value, "value_2": value_2,
           "either": card.get("either") or "", "only_if": card.get("only_if") or [],
           "can_change": bool(card.get("can_change")), "extra": bool(card.get("extra")),
           "unsure": bool(card.get("unsure"))}
    return out


def to_match_paper(card, n):
    accepts = []
    for kind in card.get("accepts") or []:
        accepts.append("other:" + card["words"] if kind == "other" else kind)
    return {"id": card.get("id") or f"P{n}", "line": card["line"], "words": card["words"], "who": card["who"],
            "accepts": accepts, "bring_along": bool(card.get("bring_along")), "only_if": card.get("only_if") or [],
            "unsure": bool(card.get("unsure"))}


def _rule_agent(scheme, log, task, report, turns, check):
    return run_agent(
        role="Rule agent", goal="Turn this scheme into cards that code can check.",
        uses="nothing, only the scheme in the task", limits=f"{turns} turns",
        report="the cards for every rule and paper, and left_out", skill_name="cards", task=task,
        tools=[report], do={}, check=check, max_turns=turns, log=log)


def find_warnings(scheme, log=print):
    """A small separate check, so it is not lost inside the long card work."""
    keep = ("name", "about", "eligibility", "how_to_apply")
    task = "Scheme:\n" + json.dumps({k: scheme[k] for k in keep}, ensure_ascii=False)
    found = run_agent(
        role="Skeptic agent", goal="Find where this scheme's own text is wrong or incomplete.",
        uses="nothing, only the scheme in the task", limits="2 turns", report="the warnings, or an empty list",
        skill_name="warnings", task=task, tools=[WARNING_REPORT], do={}, check=lambda r: [], max_turns=2, log=log)
    if not found:
        return None
    warnings = keep_notes(found.get("warnings"), scheme, log, how=True)
    for n, item in enumerate(warnings, 1):
        item["id"] = f"C{n}"
    ask = [w for w in warnings if w.get("kind") != "other_document"]
    agreed = []
    if ask:
        ids = {w["id"] for w in ask}
        reply = run_agent(
            role="Rule agent", goal="Check each warning against the scheme's words. Do not simply agree.",
            uses="nothing, only the scheme in the task", limits="2 turns", report="agree true or false for each id",
            skill_name="warnings", task=task + "\n\nWarnings to check:\n" + json.dumps(ask, ensure_ascii=False),
            tools=[AGREE_REPORT], do={}, max_turns=2, log=log,
            check=lambda r: [f"This id is missing: {i}" for i in ids - {a.get("id") for a in r.get("answers") or []}])
        agreed = (reply or {}).get("answers") or []
    kept = kept_conflicts(ask, agreed)
    for w in ask:
        log(f"  [code] warning {w['kind']}: {w['words'][:80]} | Rule agrees: {w in kept}")
    return kept, [w for w in warnings if w.get("kind") == "other_document"]


def make_cards(slug, log=print, fresh=False):
    scheme = number_scheme(slug)
    if "error" in scheme:
        return None
    path = os.path.join(HERE, "cards", f"{slug}.json")
    digest = _hash(scheme)
    if not fresh and os.path.exists(path):
        saved = json.load(open(path, encoding="utf-8"))
        if saved.get("hash") == digest:
            return saved

    lines = _lines(scheme)
    calls = {"Rule agent": 0, "Skeptic agent": 0, "refused": 0}

    def note(text):
        if "report refused" in text:
            calls["refused"] += 1
        log(text)

    def check_first(r):
        if r.get("fits") is False:
            return [] if (r.get("why_not") or "").strip() else ["why_not may not be empty"]
        problems = []
        for card in r.get("rules") or []:
            problems += check_rule(repair_rule(card, lines), lines)
        for card in r.get("papers") or []:
            problems += check_paper(repair_paper(card, lines), lines)
        for item in r.get("left_out") or []:
            _fix_line(item, lines)
        return problems + _need_lines(r, scheme)

    def save_unfit(why, who):
        note(f"  [code] fits: no | {who}: {why}")
        warnings = find_warnings(scheme, note)
        if warnings is None:
            return None
        conflicts, elsewhere = warnings
        saved = {
            "slug": slug, "hash": digest, "fits": False, "why_not": why,
            "rules": [], "papers": [], "left_out": first.get("left_out") or [],
            "conflict": conflicts, "elsewhere": elsewhere, "disputes": [],
        }
        os.makedirs(os.path.join(HERE, "cards"), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(saved, f, ensure_ascii=False, indent=2)
        return saved

    calls["Rule agent"] += 1
    first = _rule_agent(scheme, note, _scheme_task(scheme), RULE_REPORT, 4, check_first)
    if not first:
        return None
    if first.get("fits") is False:
        return save_unfit(first.get("why_not") or "", "Rule agent")
    for card in first["rules"]:
        repair_rule(card, lines)
    for card in first["papers"]:
        repair_paper(card, lines)
    for n, card in enumerate(first["rules"], 1):
        card["id"], card["kind"] = f"R{n}", "rule"
    for n, card in enumerate(first["papers"], 1):
        card["id"], card["kind"] = f"D{n}", "paper"
    items = [{"id": c["id"], "line": c["line"], "words": c["words"], "kind": c["kind"]} for c in first["rules"] + first["papers"]]
    by_item = {x["id"]: x for x in items}
    wanted = set(by_item)

    def check_skeptic(r):
        if r.get("fits") is False:
            return [] if (r.get("why_not") or "").strip() else ["why_not may not be empty"]
        problems, seen = [], set()
        for card in r.get("cards") or []:
            if card.get("id") not in wanted:
                problems.append(f"This id is not in the list: {card.get('id')}")
                continue
            seen.add(card.get("id"))
            card = bind(card, by_item[card["id"]])
            if card.get("not_a_card"):
                continue
            if card["kind"] == "paper":
                problems += check_paper(repair_paper(card, lines), lines)
            else:
                problems += check_rule(repair_rule(card, lines), lines)
        for i in wanted:
            if i not in seen:
                problems.append(f"This id is missing: {i}")
        for card in r.get("missed") or []:
            if card.get("kind") == "paper":
                problems += check_paper(repair_paper(card, lines), lines)
            else:
                problems += check_rule(repair_rule(card, lines), lines)
        return problems

    listed = "\n".join(f"id: {x['id']}  line: {x['line']}  kind: {x['kind']}  words: {x['words']}" for x in items)
    calls["Skeptic agent"] += 1
    skeptic = run_agent(
        role="Skeptic agent", goal="Write your own card for every listed rule and paper.",
        uses="nothing, only the scheme in the task", limits="4 turns",
        report="your card for every id, and any missed cards", skill_name="cards",
        task=_scheme_task(scheme) + "\n\nWrite your own card for each of these. They have no card yet:\n" + listed,
        tools=[SKEPTIC_REPORT], do={}, check=check_skeptic, max_turns=4, log=note)
    if not skeptic:
        return None
    if skeptic.get("fits") is False:
        return save_unfit(skeptic.get("why_not") or "", "Skeptic agent")

    warnings = find_warnings(scheme, note)
    if warnings is None:
        return None
    conflicts, elsewhere = warnings

    sk = {}
    for card in skeptic["cards"]:
        if card.get("id") not in by_item:
            continue
        card = bind(card, by_item[card["id"]])
        if not card.get("not_a_card"):
            (repair_paper if card["kind"] == "paper" else repair_rule)(card, lines)
        sk[card["id"]] = card
    missed = []
    for n, card in enumerate(skeptic.get("missed") or [], 1):
        (repair_paper if card.get("kind") == "paper" else repair_rule)(card, lines)
        card["id"] = f"M{n}"
        missed.append(card)
        sk[card["id"]] = card
        by_item[card["id"]] = {"id": card["id"], "line": card["line"], "words": card["words"], "kind": card["kind"]}

    def disputes_now(rule_cards):
        waiting = {m["id"] for m in missed}
        skeptic_cards = [sk[i] for i in sk if i not in waiting]
        either_r, either_s = _either_sets(rule_cards), _either_sets(skeptic_cards)
        grouped = {c["id"] for c in same_word_groups(rule_cards, skeptic_cards)}
        out = []
        for card in rule_cards:
            other = sk.get(card["id"]) or {"not_a_card": True, "id": card["id"]}
            same_words = sum(1 for c in rule_cards if _plain(c.get("words") or "") == _plain(card.get("words") or "")) > 1
            differ = cards_differ(card, other, either_r.get(card["id"]), either_s.get(card["id"]))
            if same_words:
                if card["id"] in grouped or differ:
                    out.append({"id": card["id"], "words": card["words"], "kind": card["kind"],
                                "rule": card, "skeptic": other})
            elif card["id"] not in sk or differ:
                out.append({"id": card["id"], "words": card["words"], "kind": card["kind"],
                            "rule": card, "skeptic": other})
        for card in missed:
            out.append({"id": card["id"], "words": card["words"], "kind": card["kind"],
                        "rule": {"not_a_card": True, "id": card["id"], "kind": card["kind"],
                                 "line": card["line"], "words": card["words"]}, "skeptic": card})
        return out

    current = [dict(c) for c in first["rules"] + first["papers"]]
    disputes = disputes_now(current)
    first_disputes = list(disputes)
    look_ids = {d["id"] for d in disputes}
    for look in range(2):
        if not look_ids:
            break
        shown = []
        for d in disputes:
            if d["id"] in look_ids:
                shown.append(f"id: {d['id']}\nwords: {d['words']}\nRule card: {json.dumps(d['rule'], ensure_ascii=False)}\n"
                             f"Skeptic card: {json.dumps(d['skeptic'], ensure_ascii=False)}")
        asked = set(look_ids)

        def check_again(r, asked=asked):
            problems, seen = [], set()
            for card in r.get("cards") or []:
                if card.get("id") not in asked:
                    continue  # extra ids are ignored
                seen.add(card.get("id"))
                if card.get("id") in by_item:
                    card = bind(card, by_item[card["id"]])
                if card.get("not_a_card"):
                    continue
                if card.get("kind") == "rule" and card.get("accepts") and not card.get("field"):
                    continue
                if card.get("kind") == "paper":
                    problems += check_paper(repair_paper(card, lines), lines)
                else:
                    problems += check_rule(repair_rule(card, lines), lines)
            for i in asked:
                if i not in seen:
                    problems.append(f"This dispute id is missing: {i}")
            return problems

        calls["Rule agent"] += 1
        again = _rule_agent(
            scheme, note,
            _scheme_task(scheme) + "\n\nRead the scheme's words again from the start. Do not simply agree, and do not simply defend your first card.\n\n"
            + "\n\n".join(shown),
            AGAIN_REPORT, 3, check_again)
        if not again:
            break
        again = take_again(again, asked)
        got = {}
        before = {c["id"]: dict(c) for c in current}
        for card in again["cards"]:
            if card.get("id") not in by_item:
                continue
            card = bind(card, by_item[card["id"]])
            if not card.get("not_a_card"):
                (repair_paper if card["kind"] == "paper" else repair_rule)(card, lines)
            got[card["id"]] = card
        for i, card in enumerate(current):
            if card["id"] in got:
                current[i] = got[card["id"]]
        for d in disputes:
            if d["id"].startswith("M") and d["id"] in got and not got[d["id"]].get("not_a_card"):
                current.append(got[d["id"]])
                missed = [m for m in missed if m["id"] != d["id"]]
        disputes = disputes_now(current)
        if look == 0:
            look_ids = {d["id"] for d in disputes
                        if d["id"] in got and cards_differ(before.get(d["id"]) or d["rule"], got[d["id"]])}
        else:
            break

    final_rules, final_papers, seen_ids, seen_cards = [], [], set(), set()
    still = {d["id"]: d for d in disputes}
    for card in current:
        if card.get("id") in seen_ids:
            continue
        other = sk.get(card["id"]) or {}
        if card.get("not_a_card") and other.get("not_a_card"):
            continue
        kind = card.get("kind") or ("paper" if "accepts" in card else "rule")
        if card["id"] in still:
            either_r = _either_sets([c for c in current if c.get("kind") != "paper"])
            either_s = _either_sets([sk[i] for i in sk if i not in {m["id"] for m in missed} and sk[i].get("kind") != "paper"])
            only_either = (kind == "rule" and other and not card.get("not_a_card") and not other.get("not_a_card")
                           and not cards_differ(card, other)
                           and cards_differ(card, other, either_r.get(card["id"]), either_s.get(card["id"])))
            card = {**card, "either": "", "unsure": True} if only_either else settle(card, other, kind)
        elif not card.get("not_a_card") and other and not other.get("not_a_card"):
            if bool(card.get("can_change")) != bool(other.get("can_change")):
                card = {**card, "can_change": False}
        if card.get("not_a_card"):
            continue
        mark = json.dumps(same_form(card), sort_keys=True) + "|" + (card.get("line") or "") + "|" + (card.get("words") or "")
        if mark in seen_cards:
            continue
        seen_ids.add(card.get("id"))
        seen_cards.add(mark)
        (final_papers if kind == "paper" else final_rules).append(card)

    for m in missed:  # the Skeptic found it and Rule did not agree: never drop it silently
        chosen = final_papers if m["kind"] == "paper" else final_rules
        same = [c for c in chosen if _plain(c["words"]) == _plain(m["words"])]
        if not any(c.get("field", "other") == "other" for c in same):
            chosen.append(settle({"id": m["id"], "line": m["line"], "who": m.get("who"), "not_a_card": True}, m, m["kind"]))
    saved = {
        "slug": slug, "hash": digest, "fits": True, "why_not": "",
        "rules": [to_match_rule(c, n) for n, c in enumerate(final_rules, 1)],
        "papers": [to_match_paper(c, n) for n, c in enumerate(final_papers, 1)],
        "left_out": first.get("left_out") or [],
        "conflict": conflicts,
        "elsewhere": elsewhere,
        "disputes": [{"words": d["words"], "rule": d["rule"], "skeptic": d["skeptic"],
                      "final": next((c for c in final_rules + final_papers if c.get("id") == d["id"]), None)}
                     for d in first_disputes],
    }
    log(f"  [code] {slug}: Rule agent {calls['Rule agent']}, Skeptic agent {calls['Skeptic agent']}, "
        f"refused {calls['refused']}, disputes {len(first_disputes)}")
    os.makedirs(os.path.join(HERE, "cards"), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(saved, f, ensure_ascii=False, indent=2)
    return saved
