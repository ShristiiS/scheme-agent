"""The website's server side: takes one question, streams what the agents do, and gives the questions or the answer."""
import base64, hashlib, hmac, json, queue, re, threading, time, zlib
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler
import agents
from agents import api_key
from schemes import SCHEMES, STATES
from team import ALL_TABS, Case, finish, go_on, results, start
from words import explain, language, translate

LONGEST = 1200  # letters in one message
BIGGEST = 3_000_000  # bytes in one request
VISITS, WINDOW = 25, 3600  # new questions from one address in an hour
WHO = {"me": "me", "daughter": "my daughter", "son": "my son", "wife": "my wife", "husband": "my husband", "mother": "my mother", "father": "my father", "other": "someone else"}
CHOICES = {"gender": ("female", "male", "other"), "caste": ("General", "OBC", "SC", "ST", "EWS")}
PAPERS = {"aadhaar": "Aadhaar card", "bank": "Bank passbook", "birth": "Birth certificate", "caste": "Caste certificate", "residence": "Residence proof",
          "marksheet": "Marksheet", "disability": "Disability certificate", "income": "Income certificate", "ration": "Ration card",
          "land": "Land papers", "labour": "Labour card", "death": "Death certificate"}
OWN = ("aadhaar", "bank", "birth", "caste", "residence", "marksheet", "disability")  # papers of the person who needs the help
FAMILY = ("income", "ration", "land")
SHOW = False  # True only on your own computer: the agents' log is printed in the window
_visits, _lock = {}, threading.Lock()


class Refused(Exception):
    """Something the page can explain to the user. The text is a key that the page knows."""


# ---------------------------------------------------------------- what comes in
def _clean(text, most):
    return re.sub(r"[\x00-\x08\x0b-\x1f]", " ", str(text or ""))[:most].strip()


def _private(text):
    """Aadhaar, PAN, bank or phone numbers must not be sent to anyone."""
    return bool(re.search(r"(?<!\d)\d(?:[ -]?\d){8,}(?!\d)", text) or re.search(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b", text))


MENUS = ("about", "stuck", "choose", "date")


def read_form(data):
    """The user's message, the form as one line of facts, and the ticked papers. Only known fields are used."""
    message = _clean(data.get("message"), LONGEST + 1)
    form = data.get("form") if isinstance(data.get("form"), dict) else {}
    if len(message) < 5:
        raise Refused("empty")
    if len(message) > LONGEST:
        raise Refused("long")
    work = _clean(form.get("work"), 60).replace(".", " ")
    if _private(message) or _private(work):
        raise Refused("private")
    who, facts = WHO.get(str(form.get("who"))), []
    if who:
        facts.append(f"Help is for: {who}")
    if form.get("state") in STATES:
        facts.append(f"State: {form['state']}")
    if str(form.get("age") or "").isdecimal() and int(form["age"]) <= 120:
        facts.append(f"Age: {int(form['age'])}")
    if form.get("gender") in CHOICES["gender"]:
        facts.append(f"Gender: {form['gender']}")
    if form.get("caste") in CHOICES["caste"]:
        facts.append(f"Caste category: {form['caste']}")
    if str(form.get("income") or "").isdecimal() and len(str(form["income"])) <= 9:
        facts.append(f"Family income in a year: {int(form['income'])} rupees")
    if work:
        facts.append(f"My work: {work}")
    papers = []
    for key in PAPERS:
        if key in (data.get("papers") or []):
            of = f" of {who}" if who and who != "me" and key in OWN else " of the family" if key in FAMILY else ""
            papers.append(PAPERS[key] + of)
    tab = data.get("tab") if data.get("tab") in ALL_TABS else "General"
    return message, ". ".join(facts) + ("." if facts else ""), papers, tab


def allowed(address):
    now = time.time()
    with _lock:
        for key in [k for k, v in _visits.items() if v[-1] < now - WINDOW]:
            del _visits[key]
        times = [t for t in _visits.get(address, []) if t > now - WINDOW]
        if len(times) >= VISITS:
            return False
        _visits[address] = times + [now]
    return True


# ---------------------------------------------------------------- the case goes to the browser and comes back, and nobody can change it
def _sign(body):
    return hmac.new(hashlib.sha256(b"scheme-agent case" + api_key().encode()).digest(), body, hashlib.sha256).hexdigest()


def pack(case, extra):
    body = base64.urlsafe_b64encode(zlib.compress(json.dumps({"case": case.to_json(), "at": time.time(), **extra}).encode()))
    return _sign(body) + "." + body.decode()


def pack_to_go_on(case, extra):
    """The work so far. When a request is cut off, the page sends this back and the agents go on from there."""
    kept = json.loads(case.to_json())
    kept["status"] = "continue"
    body = base64.urlsafe_b64encode(zlib.compress(json.dumps({"case": json.dumps(kept, ensure_ascii=False), "at": time.time(), **extra}).encode()))
    return _sign(body) + "." + body.decode()


def unpack(token):
    sign, _, body = str(token or "").partition(".")
    if not body or not hmac.compare_digest(sign.encode(), _sign(body.encode()).encode()):
        raise Refused("expired")
    data = json.loads(zlib.decompress(base64.urlsafe_b64decode(body)))
    if data["at"] < time.time() - 86400:
        raise Refused("expired")
    return Case.from_json(data["case"]), data


# ---------------------------------------------------------------- what goes out
def progress(line):
    """One line of the agents' log as something the page can show. None when it is not for the user."""
    text = line.strip()
    call = re.match(r"\[Manager agent\] uses call_(\w+) (.*)$", text)
    if call:
        try:
            told = json.loads(call[2])
        except ValueError:
            told = {}
        n = len(told.get("slugs") or [])
        return {"profile": {"agent": "manager", "key": "profile"}, "finder": {"agent": "finder", "key": "again" if told.get("reason") != "first_search" else "search"},
                "rule": {"agent": "rule", "key": "rule", "n": n}, "skeptic": {"agent": "skeptic", "key": "skeptic", "n": n}}.get(call[1])
    if text.startswith("[Manager agent] uses ask_user"):
        return {"agent": "skeptic", "key": "questions"}
    found = re.match(r"\[Finder agent\] uses (?:search_schemes|find_scheme) (.*)$", text)
    if found:
        try:
            told = json.loads(found[1])
        except ValueError:
            return None
        return {"agent": "finder", "key": "words", "text": str(told.get("words") or told.get("name") or "")[:120]}
    if re.match(r"\[Skeptic agent\] checks \d+ questions", text):
        return {"agent": "skeptic", "key": "each", "n": int(re.search(r"\d+", text)[0])}
    if text.startswith("[Skeptic agent] starts early"):
        return {"agent": "skeptic", "key": "early"}
    if text.startswith("[code] slow, checked after the answers:"):
        return {"key": "slow", "text": text.split(":", 1)[1].strip()[:200]}
    if text.startswith("--- "):
        return {"key": "read", "text": text[4:][:160]}
    if text.startswith("[Web agent] uses web_search"):
        return {"agent": "web", "key": "web"}
    if text.startswith("[Web agent] found a rule:"):
        return {"agent": "web", "key": "web_rule", "text": text.split(":", 1)[1].strip()[:160]}
    if text.startswith("[code] question changed") or text.startswith("[code] one question"):
        return {"agent": "skeptic", "key": "better"}
    if text.startswith("[Planner agent] starts"):
        return {"agent": "planner", "key": "plan"}
    return None


def _link(*urls):
    return next((u for u in urls if re.match(r"https?://", u or "")), "")


def show_results(case, write_in, log):
    rows = results(case)
    papers = list(dict.fromkeys(p["words"] for r in rows for p in r["papers"] if p.get("words") and p.get("mark") in ("have", "needed", "missing") and r["result"] in ("eligible", "fits_rules", "can_be_eligible")))
    with ThreadPoolExecutor(2) as pool:
        said = pool.submit(explain, case.message, case.details, rows, write_in, log)
        named = pool.submit(translate, case.message, papers, write_in, log)
        said, named = said.result(), dict(zip(papers, named.result()))
    out = []
    for r in rows:
        simple = said.get(r["slug"]) or {}
        fits = r["result"] in ("eligible", "fits_rules")
        passed = [x["said"] for x in r["rules"] if x["mark"] == "pass" and x["said"]]
        own = r["reason"] or next(iter(r["still_needed"]["rules"]), "") or next((w.get("reason") or "" for w in r["warnings"]), "")
        out.append({
            "name": simple.get("short_name") or r["name"], "full_name": r["name"], "state": r["state"],
            "result": "eligible" if fits else r["result"], "asked_for": r["asked_for"],
            "gives": r["gives"] or simple.get("gives") or re.sub(r"[*#>]+", "", r["benefits"])[:500].strip(),
            "why": simple.get("why") or (" ".join(dict.fromkeys(passed))[:300] if fits else own), "next": simple.get("next") or "",
            "have": [named.get(p["words"], p["words"]) for p in r["papers"] if p.get("mark") == "have"],
            "need": [named.get(p["words"], p["words"]) for p in r["papers"] if p.get("mark") in ("needed", "missing")],
            "steps": [s["text"] for s in r["steps"]], "link": _link(r["myscheme_link"], r["apply_link"]), "from": r["information_from"],
            "rules": [{"words": x["words"], "mark": x["mark"], "said": x["said"]} for x in r["rules"] if x["mark"] != "covered"],
            "web": {"status": r["web"].get("status") or "", "lines": [{"text": x["text"], "url": _link(x["url"])} for x in r["web"].get("lines") or []],
                    "confirm": [{"text": x["text"], "url": _link(x["url"])} for x in r["web"].get("confirm") or []]}})
    return {"type": "results", "rows": out}


def last_event(case, lang, papers, log):
    """What the page shows when the agents stop."""
    write_in = language(case.message, lang)
    if case.status == "questions":
        asks = case.questions["details"]
        said = translate(case.message, [x for d in asks for x in [d["ask"], *(d.get("lines") or [])]], write_in, log)
        rows, at = [], 0
        for d in asks:
            size = len(d.get("lines") or [])
            rows.append({"ask": said[at], "kind": d["type"] if d["type"] in ("number", "ticks") else "yes_no", "for": d.get("for") or [], **({"lines": said[at + 1:at + 1 + size]} if size else {})})
            at += 1 + size
        return {"type": "questions", "state": pack(case, {"lang": lang}), "questions": rows}
    if case.status == "two_needs":
        return {"type": "two_needs", "needs": case.needs}
    if case.status == "continue":
        return {"type": "continue", "state": pack(case, {"lang": lang})}
    if case.status == "results":
        return show_results(case, write_in, log)
    if case.status == "answer":
        a = case.answer or {}
        return {"type": "answer", "ask": a.get("ask") or "", "not_said": a.get("not_said") or "",
                "lines": [{"text": x["text"], "name": SCHEMES.get(x.get("slug"), {}).get("name") or ""} for x in a.get("lines") or []],
                "web": [{"text": x["text"], "name": x["scheme"], "url": _link(x["url"])} for x in a.get("web") or []],
                "schemes": [{"name": s["name"], "state": s["state"] or "Central", "link": _link(s["myscheme_link"], s["apply_link"]), "from": s["information_from"]} for s in a.get("schemes") or []]}
    return {"type": "message", "status": case.status, "text": case.to_user, "tab": case.other_tab}


def work(data, address, send):
    """One request from start to end. send gets every event."""
    began = time.time()

    def log(line):
        if SHOW:
            print(f"{time.time() - began:5.0f}s {str(line).strip()[:170]}")
            agents.tell = lambda text: print(f"{time.time() - began:5.0f}s {text.strip()}")
        event = progress(str(line))
        if event:
            send({"type": "step", **event})

    lang = "hi" if data.get("lang") == "hi" else "en"
    save = lambda case: send({"type": "saved", "state": pack_to_go_on(case, {"lang": lang})})
    if data.get("state"):
        case, kept = unpack(data["state"])
        lang = kept.get("lang") or lang
        if case.status == "continue":
            go_on(case, log, more=save)
            return last_event(case, lang, None, log)
        given = data.get("answers") if isinstance(data.get("answers"), list) else []
        answers = []
        for n, d in enumerate(case.questions["details"]):
            a = str(given[n]) if n < len(given) else ""
            if d["type"] == "ticks":
                ticked = a.split(",")
                fine = a == "none" or (len(a) < 60 and all(x.isdecimal() and int(x) < len(d["lines"]) for x in ticked))
            else:
                fine = a.isdecimal() and len(a) <= 9 if d["type"] == "number" else a in ("yes", "no")
            answers.append(a if fine else "not_known")
        send({"type": "step", "agent": "manager", "key": "answers"})
        finish(case, answers, {}, log=log, more=save)
    else:
        message, details, papers, tab = read_form(data)
        if not allowed(address):
            raise Refused("busy")
        if language(message, lang) and not language(message, "en"):
            details = (details + " Write to the user in Hindi.").strip()
        send({"type": "step", "agent": "manager", "key": "start"})
        menu = {"menu": data["menu"]} if data.get("menu") in MENUS else {}  # the user already said what they want by choosing a menu
        case = start(message, tab, details, papers, log=log, more=save, **menu)
    return last_event(case, lang, None, log)


class handler(BaseHTTPRequestHandler):
    def _send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, json.dumps({"ok": True, "schemes": len(SCHEMES)}).encode())

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if size > BIGGEST:
            return self._send(413, b'{"type":"error","key":"long"}')
        try:
            data = json.loads(self.rfile.read(size))
            assert isinstance(data, dict)
        except Exception:
            return self._send(400, b'{"type":"error","key":"broken"}')
        address = (self.headers.get("x-real-ip") or self.headers.get("x-forwarded-for") or self.client_address[0]).split(",")[0].strip()
        events = queue.Queue()

        def run():
            try:
                events.put(work(data, address, events.put))
            except Refused as e:
                events.put({"type": "error", "key": str(e)})
            except BaseException as e:  # the user always gets an answer
                print(f"the visit stopped: {type(e).__name__}: {e}")
                events.put({"type": "error", "key": "broken"})
            events.put(None)

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        threading.Thread(target=run, daemon=True).start()
        while True:
            try:
                event = events.get(timeout=8)
            except queue.Empty:
                event = {"type": "wait"}  # keeps the line open
            if event is None:
                return
            try:
                self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
                self.wfile.flush()
            except OSError:
                return  # the user closed the page

    def log_message(self, *args):
        pass  # never write a user's question into the logs
