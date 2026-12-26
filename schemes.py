"""Tools that read the government schemes file: search_schemes and read_scheme."""
import csv, difflib, html, math, os, re
from collections import Counter

csv.field_size_limit(10**7)
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Schemes.csv")

# tab name on the screen -> category name in the file
TABS = {
    "Education": "Education & Learning",
    "Social welfare": "Social welfare & Empowerment",
    "Farming": "Agriculture,Rural & Environment",
    "Business": "Business & Entrepreneurship",
    "Women & children": "Women and Child",
    "Skills & jobs": "Skills & Employment",
    "Health": "Health & Wellness",
    "Housing": "Housing & Shelter",
    "Banking": "Banking,Financial Services and Insurance",
    "Sports": "Sports & Culture",
}
COMMON = set("a an and any are as at be by for from has have he her his i if in is it its me my no not of on or our "
             "she should the their them they this to under up was we who will with you your scheme government india "
             "applicant need want help get".split())


def _clean(text):
    text = text or ""
    for _ in range(60):
        nxt = html.unescape(text)
        if nxt == text:
            break
        text = nxt
    text = re.sub(r"<br\s*/?>|&nbsp;", "\n", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return "" if text.lower() == "null" else text


def _words(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in COMMON:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


def _load():
    schemes, index, lengths, names = {}, {}, {}, {}
    with open(FILE, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            s = {k: _clean(v) for k, v in r.items()}
            schemes[s["slug"]] = s
            # a word in the name counts more than a word deep in the text
            count = Counter()
            for field, weight in (("name", 4), ("description", 2), ("eligibility_text", 2), ("category", 1), ("benefits", 1)):
                for w in _words(s[field]):
                    count[w] += weight
            lengths[s["slug"]] = sum(count.values())
            names[s["slug"]] = set(_words(s["name"]))
            for w, n in count.items():
                index.setdefault(w, {})[s["slug"]] = n
    return schemes, index, lengths, names


SCHEMES, _INDEX, _LENGTHS, _NAMES = _load()
_NAME_WORDS = sorted({w for words in _NAMES.values() for w in words if len(w) > 3})
_AVERAGE = sum(_LENGTHS.values()) / len(_LENGTHS)
STATES = sorted({s["state"] for s in SCHEMES.values()} - {"Central"})


def _rare(word):
    n = len(_INDEX.get(word, {}))
    return math.log(1 + (len(SCHEMES) - n + 0.5) / (n + 0.5))


def _query(words):
    """Words to look for. A word that is in no scheme is corrected to the nearest word used in a scheme name."""
    wanted, corrected = set(), {}
    for w in _words(words):
        if w not in _INDEX and len(w) > 3:
            near = difflib.get_close_matches(w, _NAME_WORDS, 1, 0.8)
            if near:
                corrected[w] = near[0]
                w = near[0]
        wanted.add(w)
    return wanted, corrected


def _result(slugs, total, corrected):
    out = {"total_found": total, "schemes": [
        {"slug": slug, "name": SCHEMES[slug]["name"], "state": SCHEMES[slug]["state"],
         "category": SCHEMES[slug]["category"], "for": SCHEMES[slug]["beneficiary_type"],
         "about": SCHEMES[slug]["description"]} for slug in slugs]}
    if corrected:
        out["spelling_corrected"] = corrected
    return out


def _allowed(slug, state, category, skip):
    s = SCHEMES[slug]
    return slug not in skip and (not state or s["state"] in (state, "Central")) and (not category or category in s["category"])


def _check(state, tab):
    if state and state not in STATES:
        return {"error": f"Unknown state: {state}", "allowed_states": STATES}
    if tab and tab != "General" and tab not in TABS:
        return {"error": f"Unknown tab: {tab}", "allowed_tabs": ["General"] + list(TABS)}


def search_schemes(words, state=None, tab=None, skip=(), limit=15):
    """Schemes that fit a need. Gives the user's state plus all-India schemes."""
    problem = _check(state, tab)
    if problem:
        return problem
    wanted, corrected = _query(words)
    skip, category, score = set(skip), TABS.get(tab), Counter()
    for w in wanted:
        for slug, n in _INDEX.get(w, {}).items():
            if _allowed(slug, state, category, skip):
                score[slug] += _rare(w) * n * 2.5 / (n + 1.5 * (0.25 + 0.75 * _LENGTHS[slug] / _AVERAGE))
    best = sorted(score, key=lambda x: (-score[x], x))
    return _result(best[:limit], len(best), corrected)


def find_scheme(name, state=None, limit=5):
    """Schemes whose NAME matches, for when the user names a scheme."""
    problem = _check(state, None)
    if problem:
        return problem
    wanted, corrected = _query(name)
    total = sum(_rare(w) for w in wanted) or 1
    found = {}
    for slug, words in _NAMES.items():
        same = sum(_rare(w) for w in wanted & words) / total
        if same >= 0.6 and _allowed(slug, state, None, ()):
            found[slug] = (same, SCHEMES[slug]["state"] == (state or "Central"), len(wanted & words) / len(words))
    best = sorted(found, key=lambda x: (found[x], x), reverse=True)
    return _result(best[:limit], len(best), corrected)


def read_scheme(slug):
    """Every detail of one scheme. The rules can be in eligibility, benefits or papers."""
    s = SCHEMES.get(slug)
    if not s:
        return {"error": f"No scheme called {slug}"}
    return {
        "slug": slug, "name": s["name"], "state": s["state"], "for": s["beneficiary_type"],
        "about": s["description"], "eligibility": s["eligibility_text"], "benefits": s["benefits"],
        "papers": s["documents_required"], "how_to_apply": s["application_process"],
        "apply_link": s["apply_url"], "myscheme_link": s["official_url"], "information_from": "July 2026",
    }


if __name__ == "__main__":
    def show(title, result):
        print(f"\n{title}  ->  {result['total_found']} found", result.get("spelling_corrected", ""))
        for x in result["schemes"][:3]:
            print("   ", x["state"], "|", x["name"].encode("ascii", "replace").decode()[:90])

    print(len(SCHEMES), "schemes loaded\n\n=== BY NEED ===")
    show("coaching, sanitation workers' children, Chhattisgarh", search_schemes("coaching children of sanitation workers", "Chhattisgarh", "Education"))
    show("widow pension, Bihar", search_schemes("widow pension", "Bihar"))
    show("buy cow, Gujarat, Farming tab", search_schemes("subsidy to buy cow dairy", "Gujarat", "Farming"))
    show("tailoring loan, Tamil Nadu", search_schemes("loan to start tailoring business women", "Tamil Nadu", "Business"))
    print("\n=== BY NAME ===")
    for name, state in (("PM Kisan", None), ("Ayushman Bharat", None), ("ayushmaan bharat", None), ("Ladli Behna", "Madhya Pradesh"),
                        ("Mudra loan", None), ("widow pension", "Punjab"), ("Sukanya Samriddhi", None)):
        show(f"{name} ({state or 'no state'})", find_scheme(name, state))