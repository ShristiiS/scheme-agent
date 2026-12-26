"""Compare rule cards with facts. Never guess: if it is not told, it is unknown."""
from agents import _plain, right_result

EDU = ["none"] + [f"class {i}" for i in range(1, 13)] + ["degree", "postgraduate", "phd", "post-doctoral"]
PEOPLE = ["helped", "father", "mother", "parent", "spouse"]
YESNO = {"citizen", "permanent_resident", "minority", "bpl", "govt_employee", "tax_payer",
         "gets_similar_help", "disabled", "owns_land", "bank_account", "unemployed", "loan_defaulter"}
LABELS = {
    "age": "Age", "yearly_income": "Yearly income (₹)", "marks_percent": "Marks (%)",
    "disability_percent": "Disability (%)", "land_acres": "Land (acres)", "children_count": "Number of children",
    "years_in_state": "Years in the state", "state": "State", "area": "Area", "gender": "Gender",
    "caste": "Caste", "marital": "Marital status", "education_now": "Education now",
    "education_done": "Education completed", "citizen": "Citizen of India",
    "permanent_resident": "Lives permanently in the state", "minority": "Belongs to a minority community",
    "bpl": "BPL", "govt_employee": "Government employee", "tax_payer": "Income tax payer",
    "gets_similar_help": "Gets similar help", "disabled": "Disabled", "owns_land": "Owns land",
    "bank_account": "Bank account", "unemployed": "Unemployed", "loan_defaulter": "Loan defaulter",
}
OPTIONS = {
    "area": ["rural", "urban"], "gender": ["female", "male", "transgender"],
    "caste": ["SC", "ST", "OBC", "EWS", "general"],
    "marital": ["unmarried", "married", "widowed", "divorced", "separated"],
    "education_now": EDU + ["iti_diploma"], "education_done": EDU + ["iti_diploma"],
}
PAPER_LABELS = {
    "aadhaar": "Aadhaar card", "bank": "Bank passbook", "residence": "Residence proof",
    "caste": "Caste certificate", "birth_age": "Birth or age proof", "income": "Income certificate",
    "ration": "Ration card", "land": "Land papers", "marksheet": "Marksheet", "identity": "Identity proof",
    "disability": "Disability certificate", "labour_card": "Labour card", "death": "Death certificate", "pan": "PAN card",
}


def _same(a, b):
    if isinstance(a, str) or isinstance(b, str):
        try:
            return float(a) == float(b)
        except (TypeError, ValueError):
            return str(a).lower() == str(b).lower()
    return a == b


def _edu(value):
    text = str(value).strip().lower()
    return EDU.index(text) if text in EDU else None


def _lookup(facts, who, field):
    rows = [f for f in facts if f["who"] == who and f["field"] == field]
    used = [f["words"] for f in rows]
    if not rows:
        return None, [], "missing"
    if any(str(f["value"]).lower() == "not_known" for f in rows):
        return None, used, "unknown"
    values = []
    for f in rows:
        if not any(_same(f["value"], v) for v in values):
            values.append(f["value"])
    if len(values) > 1:
        return None, used, "unknown"
    return values[0], used, "ok"


def get_value(facts, who, field):
    """The value code may use, including the few things it is allowed to work out."""
    if field == "education_done":
        return _education_done(facts, who)
    value, used, status = _lookup(facts, who, field)
    if status != "missing":
        return value, used, status
    if field in ("state", "area", "bpl") and who != "family":
        value, used, status = _lookup(facts, "family", field)
        if status != "missing":
            return value, used, status
    if field == "disabled":
        pct, u, st = _lookup(facts, who, "disability_percent")
        if st == "ok" and float(pct) > 0:
            return "yes", u, "ok"
    if field == "disability_percent":
        flag, u, st = _lookup(facts, who, "disabled")
        if st == "ok" and _same(flag, "no"):
            return 0, u, "ok"
    if field == "owns_land":
        acres, u, st = _lookup(facts, who, "land_acres")
        if st == "ok" and float(acres) > 0:
            return "yes", u, "ok"
    if field == "land_acres":
        owns, u, st = _lookup(facts, who, "owns_land")
        if st == "ok" and _same(owns, "no"):
            return 0, u, "ok"
    return None, [], "missing"


def _education_done(facts, who):
    done, done_used, done_st = _lookup(facts, who, "education_done")
    now, now_used, now_st = _lookup(facts, who, "education_now")
    derived, derived_used = None, []
    if now_st == "ok":
        idx = _edu(now)
        if idx is not None:
            derived, derived_used = EDU[max(idx - 1, 0)], now_used
    if done_st == "unknown":
        return None, done_used, "unknown"
    if done_st == "ok" and derived is not None and _edu(done) is not None and _edu(derived) > _edu(done):
        return derived, done_used + derived_used, "ok"
    if done_st == "ok":
        return done, done_used, "ok"
    if derived is not None:
        return derived, derived_used, "ok"
    if now_st == "unknown":
        return None, now_used, "unknown"
    return None, [], "missing"


def _holds(test, got, value, value_2, field):
    if field in ("education_now", "education_done") and test not in ("is", "is_not", "one_of", "none_of"):
        if str(got).lower() == "iti_diploma" or str(value).lower() == "iti_diploma":
            return None
        gi, vi, v2 = _edu(got), _edu(value), _edu(value_2) if value_2 is not None else None
        if gi is None or vi is None or (test == "between" and v2 is None):
            return None
        got, value, value_2 = gi, vi, v2
    if test == "below":
        return float(got) < float(value)
    if test == "at_most":
        return float(got) <= float(value)
    if test == "above":
        return float(got) > float(value)
    if test == "at_least":
        return float(got) >= float(value)
    if test == "between":
        return float(value) <= float(got) <= float(value_2)
    if test == "is":
        return _same(got, value)
    if test == "is_not":
        return not _same(got, value)
    if test == "one_of":
        return any(_same(got, x) for x in value)
    if test == "none_of":
        return not any(_same(got, x) for x in value)
    if test == "yes":
        return _same(got, "yes")
    if test == "no":
        return _same(got, "no")
    return None


def _apply(card, got, used):
    ok = _holds(card["test"], got, card.get("value"), card.get("value_2"), card["field"])
    if ok is None:
        return "unknown", used
    return ("pass" if ok else "fail"), used


def _family_income(card, facts):
    total, used, known = 0.0, [], False
    for who in PEOPLE:
        value, u, status = get_value(facts, who, "yearly_income")
        used += u
        if status == "ok":
            total += float(value)
            known = True
    if not known:
        return "unknown", used
    test, limit = card["test"], float(card["value"])
    if test == "below":
        return ("fail" if total >= limit else "unknown"), used
    if test == "at_most":
        return ("fail" if total > limit else "unknown"), used
    if test == "above":
        return ("pass" if total > limit else "unknown"), used
    if test == "at_least":
        return ("pass" if total >= limit else "unknown"), used
    return "unknown", used


def _own_income(card, facts):
    value, used, status = get_value(facts, card["who"], "yearly_income")
    if status == "ok":
        return _apply(card, value, used)
    if status == "unknown":
        return "unknown", used
    family, fu, fs = get_value(facts, "family", "yearly_income")
    if fs == "ok" and card["test"] in ("below", "at_most"):
        ok = float(family) < float(card["value"]) if card["test"] == "below" else float(family) <= float(card["value"])
        return ("pass" if ok else "unknown"), fu
    return "unknown", used


def _parent(card, facts):
    marks, used = {}, []
    for who in ("father", "mother", "parent"):
        value, u, status = get_value(facts, who, card["field"])
        used += u
        if status == "ok":
            marks[who] = _apply(card, value, u)[0]
        elif status == "unknown":
            marks[who] = "unknown"
    if "pass" in marks.values():
        return "pass", used
    if marks.get("father") == "fail" and marks.get("mother") == "fail":
        return "fail", used
    return "unknown", used


def _family_no(card, facts):
    used, family_no = [], False
    for who in PEOPLE + ["family"]:
        value, u, status = get_value(facts, who, card["field"])
        used += u
        if status == "ok" and _same(value, "yes"):
            return "fail", used
        if who == "family" and status == "ok" and _same(value, "no"):
            family_no = True
    return ("pass" if family_no else "unknown"), used


def _check_rule(card, facts):
    who, field = card["who"], card["field"]
    if who == "parent":
        return _parent(card, facts)
    if who == "family" and field in YESNO and card["test"] == "no":
        return _family_no(card, facts)
    if who == "family" and field == "yearly_income":
        value, used, status = get_value(facts, "family", "yearly_income")
        if status == "ok":
            return _apply(card, value, used)
        if status == "unknown":
            return "unknown", used
        return _family_income(card, facts)
    if field == "yearly_income":
        return _own_income(card, facts)
    if who == "family" and card["test"] == "yes":
        value, used, status = get_value(facts, "family", field)
        return _apply(card, value, used) if status == "ok" else ("unknown", used)
    value, used, status = get_value(facts, who, field)
    if status != "ok":
        return "unknown", used
    return _apply(card, value, used)


def _only_if(card, facts):
    used, unknown = [], False
    for cond in card.get("only_if") or []:
        value, u, status = get_value(facts, cond["who"], cond["field"])
        used += u
        if status != "ok":
            unknown = True
            continue
        ok = _holds(cond["test"], value, cond.get("value"), cond.get("value_2"), cond["field"])
        if ok is False:
            return "false", used
        if ok is None:
            unknown = True
    return ("unknown" if unknown else "hold"), used


def mark_rule(card, facts):
    if card.get("extra"):
        return {"mark": "not_counted", "used": []}
    if card.get("field") == "other":
        return {"mark": "needs_ai", "used": []}
    gate, gate_used = _only_if(card, facts)
    if gate == "false":
        return {"mark": "not_counted", "used": gate_used}
    mark, used = _check_rule(card, facts)
    used = gate_used + used
    if gate == "unknown":
        return {"mark": "pass" if mark == "pass" else "unknown", "used": used}
    if mark == "fail" and card.get("can_change"):
        mark = "fixable"
    if card.get("unsure") and mark in ("fail", "fixable"):
        mark = "unknown"
    return {"mark": mark, "used": used}


def _paper_field(card):
    return "paper:words:" + _plain(card.get("words") or "")


def _prefill(card, facts):
    accepts = card.get("accepts") or []
    saw_yes, saw_no = False, 0
    for kind in accepts:
        value, _, status = _lookup(facts, card["who"], "paper:" + kind)
        if status == "ok" and _same(value, "yes"):
            saw_yes = True
        elif status == "ok" and _same(value, "no"):
            saw_no += 1
    if saw_yes:
        return "yes"
    if saw_no == len(accepts) and accepts:
        return "no"
    return ""


def mark_paper(card, facts):
    if card.get("bring_along"):
        return {"mark": "not_needed", "used": [], "prefill": ""}
    gate, gate_used = _only_if(card, facts)
    if gate == "false":
        return {"mark": "not_needed", "used": gate_used, "prefill": ""}
    value, used, status = _lookup(facts, card["who"], _paper_field(card))
    used = gate_used + used
    prefill = _prefill(card, facts)
    if status == "ok" and _same(value, "yes"):
        mark = "have"
    elif status == "ok" and _same(value, "no"):
        mark = "missing"
    elif status == "ok" and _same(value, "not_for_me") and card.get("unsure"):
        mark = "not_needed"
    else:
        mark = "unknown"
    if gate == "unknown" and mark != "have":
        mark = "unknown"
    return {"mark": mark, "used": used, "prefill": prefill}


def _either_mark(marks):
    if "pass" in marks:
        return "pass"
    if marks and all(m == "fail" for m in marks):
        return "fail"
    if "fixable" in marks and "unknown" not in marks and "needs_ai" not in marks:
        return "fixable"
    if "needs_ai" in marks:
        return "needs_ai"
    return "unknown"


def _row(card, mark, used, unsure=None):
    return {"id": card["id"], "line": card["line"], "words": card["words"], "mark": mark, "used": used,
            "unsure": bool(card.get("unsure") if unsure is None else unsure)}


def match(slug, rules, papers, facts):
    marked = [(card, mark_rule(card, facts)) for card in rules]
    rows, seen = [], set()
    for card, _ in marked:
        key = card.get("either")
        if not key or key in seen:
            continue
        seen.add(key)
        group = [(c, m) for c, m in marked if c.get("either") == key]
        used = [w for _, m in group for w in m["used"]]
        row = _row(card, _either_mark([m["mark"] for _, m in group]), used,
                   any(c.get("unsure") for c, _ in group))
        row["words"] = " / ".join(c["words"] for c, _ in group)
        rows.append(row)

    plain = [(c, m) for c, m in marked if not c.get("either")]
    by_line = {}
    for card, result in plain:
        by_line.setdefault(card["line"], []).append((card, result))
    collapsed = set()
    for line, group in by_line.items():
        if group and all(c.get("only_if") for c, _ in group) and all(m["mark"] == "not_counted" for _, m in group):
            used = [w for _, m in group for w in m["used"]]
            rows.append(_row(group[0][0], "unknown", used))
            collapsed.add(line)
    for card, result in plain:
        if card["line"] in collapsed:
            continue
        rows.append(_row(card, result["mark"], result["used"]))

    paper_rows = []
    for card in papers:
        marked_paper = mark_paper(card, facts)
        row = _row(card, marked_paper["mark"], marked_paper["used"])
        row["prefill"] = marked_paper.get("prefill") or ""
        paper_rows.append(row)
    kept_rules = [{"mark": "unknown" if r["mark"] == "needs_ai" else r["mark"]} for r in rows if r["mark"] != "not_counted"]
    result = "not_confirmed" if not kept_rules else right_result({"rules": kept_rules, "papers": paper_rows})
    return {"slug": slug, "result": result, "rules": rows, "papers": paper_rows}


def _told(facts, who, field):
    _, _, status = _lookup(facts, who, field)
    return status in ("ok", "unknown")


def _question(who, field):
    if field.startswith("paper:"):
        kind = field.split(":", 1)[1]
        label = kind.split(":", 1)[1] if kind.startswith("other:") else PAPER_LABELS.get(kind, kind)
        return {"who": who, "field": field, "label": label, "type": "yes_no",
                "options": ["yes", "no"], "slugs": []}
    kind = "number" if field in {"age", "yearly_income", "marks_percent", "disability_percent", "land_acres",
                                 "children_count", "years_in_state"} else (
        "yes_no" if field in YESNO else ("choice" if field in OPTIONS else "text"))
    options = ["yes", "no"] if kind == "yes_no" else list(OPTIONS.get(field, []))
    label = LABELS.get(field, field)
    if who != "helped":
        label = f"{who}: {label}"
    return {"who": who, "field": field, "label": label, "type": kind, "options": options, "slugs": []}


def _ask(store, who, field, slug, facts):
    if _told(facts, who, field):
        return
    key = (who, field)
    store.setdefault(key, _question(who, field))
    if slug not in store[key]["slugs"]:
        store[key]["slugs"].append(slug)


def _need_only_if(card, facts, slug, store):
    unknown = False
    for cond in card.get("only_if") or []:
        value, _, status = get_value(facts, cond["who"], cond["field"])
        if status != "ok":
            unknown = True
            _ask(store, cond["who"], cond["field"], slug, facts)
            continue
        if _holds(cond["test"], value, cond.get("value"), cond.get("value_2"), cond["field"]) is False:
            return "false"
    return "unknown" if unknown else "hold"


def questions(schemes, facts):
    details, papers = {}, {}
    for sch in schemes:
        report = match(sch["slug"], sch["rules"], sch["papers"], facts)
        if report["result"] == "not_eligible":
            continue
        groups = {}
        for card in sch["rules"]:
            if card.get("either"):
                groups.setdefault(card["either"], []).append(card)
        skip = set()
        for group in groups.values():
            if _either_mark([mark_rule(c, facts)["mark"] for c in group]) == "pass":
                skip.update(id(c) for c in group)
        for card in sch["rules"]:
            if id(card) in skip or card.get("extra") or card.get("field") == "other":
                continue
            marked = mark_rule(card, facts)
            if marked["mark"] != "unknown":
                continue
            gate = _need_only_if(card, facts, sch["slug"], details)
            if gate == "false":
                continue
            if gate == "unknown":
                continue
            _ask(details, card["who"], card["field"], sch["slug"], facts)
        for card in sch["papers"]:
            if card.get("bring_along"):
                continue
            marked = mark_paper(card, facts)
            if marked["mark"] != "unknown":
                continue
            gate = _need_only_if(card, facts, sch["slug"], details)
            if gate != "hold":
                continue
            if _told(facts, card["who"], _paper_field(card)):
                continue
            accepts = tuple(sorted(str(x) for x in card.get("accepts") or []))
            other = any(x == "other" or x.startswith("other:") for x in accepts)
            key = (card["who"], card.get("words"), sch["slug"]) if other else (card["who"], accepts)
            group = papers.setdefault(key, {"who": card["who"], "label": _paper_label(card),
                                            "prefill": marked.get("prefill") or "", "slugs": [], "words": []})
            if sch["slug"] not in group["slugs"]:
                group["slugs"].append(sch["slug"])
            group["words"].append({"words": card.get("words") or "", "slug": sch["slug"],
                                   "unsure": bool(card.get("unsure"))})
            if marked.get("prefill") == "yes" or (marked.get("prefill") == "no" and group["prefill"] != "yes"):
                group["prefill"] = marked.get("prefill")
    detail_list = sorted(details.values(), key=lambda q: -len(q["slugs"]))[:5]
    paper_list = sorted(papers.values(), key=lambda q: -len(q["slugs"]))
    return {"details": detail_list, "papers": paper_list}


def _paper_label(card):
    labels = []
    for kind in card.get("accepts") or []:
        kind = str(kind)
        labels.append(kind.split(":", 1)[1] if kind.startswith("other:") else PAPER_LABELS.get(kind, kind))
    return ", ".join(labels) or (card.get("words") or "")


def confirm(group, answer, changes):
    """Confirmed facts for every scheme wording in the group."""
    changed = {(_plain(c.get("words") or ""), c.get("slug")): c.get("answer") for c in changes or []}
    facts = []
    for item in group.get("words") or []:
        value = changed.get((_plain(item.get("words") or ""), item.get("slug")), answer)
        facts.append({"who": group["who"], "field": "paper:words:" + _plain(item.get("words") or ""),
                      "value": value, "words": item.get("words") or ""})
    return facts
