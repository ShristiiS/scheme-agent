# Scheme Agent

A team of 8 AI agents that finds the government help an Indian family can get, checks every rule, and tells them what to do next.

**Live website:** https://scheme-agent.vercel.app

Made for AI Agent Hackathon 2026 by Cosmicraft Labs.

**Contents:** [Problem](#the-problem) · [Solution](#the-solution) · [Hackathon requirements](#hackathon-requirements-and-how-we-meet-them) · [Agents](#the-agents) · [Tools](#the-tools) · [Memory](#the-memory) · [Step by step](#how-one-question-is-solved-step-by-step) · [How to test it](#how-to-test-it) · [Run it yourself](#run-it-on-your-computer) · [Known limits](#known-limits)

## The problem

India has thousands of government schemes, but many families who need them do not get them.

- The rules are long and hard to read.
- A list of schemes does not tell a family if they really qualify, or why.
- One missed rule or paper can mean a rejected form.
- The person asking is often not the person who needs help. A father asks for his daughter, or a son asks for his mother.

## The solution

The user describes the situation in simple words, in English, Hindi or Hinglish. The agents search 4,693 central and state schemes, read every rule of the best ones, check each other's work, ask at most 5 simple questions, and show the top 3 schemes.

Each scheme gets a clear result, such as **Eligible**, **Not sure yet** or **Not eligible**. An eligible scheme also shows the reason, the papers needed and the steps to apply. When something is not proven, the app says so.

## Hackathon requirements, and how we meet them

| Requirement | How Scheme Agent does it |
|---|---|
| Solve a real-world problem | Helps families find out which government schemes they can really get |
| Find what existing solutions overlooked | It does not stop at a list. It proves each rule for this one person, asks what is missing, and explains the result |
| A real AI agent, not just a chatbot | The Manager agent decides which agent works next. There is no fixed order |
| Decide from context | It works out who needs help (daughter, mother or the user), and picks schemes, questions and steps for that person |
| Use tools or APIs | Scheme search, scheme reader, calculator, live web search, and the Anthropic API. See [The tools](#the-tools) |
| Finish tasks with several steps by itself | Understand, search, read rules, check, ask, judge the answers, search again, plan. See [Step by step](#how-one-question-is-solved-step-by-step) |
| Public code with a README | This repository |
| Working deployed link | https://scheme-agent.vercel.app |

## The agents

| Agent | Job |
|---|---|
| Front Desk | Understands the kind of question, and refuses requests for false papers |
| Manager | Decides who works next, and when the work is done |
| Profile | Finds out who needs help, and turns the user's words into facts |
| Finder | Searches the schemes, and searches again after the answers |
| Rule agent | Reads every rule and marks it met, not met or not known |
| Skeptic | Checks the Rule agent's work, the questions, and any answer that would reject a family |
| Web agent | Searches official websites when a rule or a date is missing |
| Planner | Writes the reason and the steps in simple language |

Each agent works in a loop: think, use a tool, look at the result, and repeat until its goal is reached. Its instructions are in its own `SKILL.md` file in the `skills` folder.

## The tools

The AI chooses when to use a tool. Code runs it and gives the result back.

| Tool | Used by | What it does |
|---|---|---|
| `search_schemes` | Finder | Searches 4,693 schemes by need and state |
| `find_scheme` | Finder, Planner | Finds a scheme by its name |
| `read_scheme` | Rule agent, Skeptic, Planner | Opens the full rules, benefits, papers and steps of a scheme |
| `calculator` | Rule agent, Skeptic | Compares numbers exactly, such as income or age limits |
| `web_search` | Web agent | Searches the live web, and uses only official gov.in and nic.in pages |
| `call_profile`, `call_finder`, `call_rule`, `call_skeptic` | Manager | Gives work to another agent |
| `ask_user` | Manager | Asks the user the open questions, once, after the schemes are checked |
| `report` | Every agent | Hands in the finished work. Code checks it, and sends it back if something is missing |

## The memory

All agents share one working memory for each visit. In the code it is the `Case` in `team.py`.

| What it remembers | Why |
|---|---|
| The user's own words and the form | Every agent works from the same facts |
| Who needs the help | Rules are checked for the right person |
| Papers the user has | They are matched with the papers a scheme needs |
| Schemes found, and every rule already checked | Work is not repeated |
| Questions asked and the answers | The agents continue from there, and do not start again |

**Between steps:** the work is saved after each step. When the user answers the 5 questions, the same case is opened again and the agents go on. The saved case stays in the user's own browser page and is signed, so nobody can change it.

**After the visit:** the app keeps nothing. There is no database, because these are private family details. The app does not remember a user's earlier visits.

## How one question is solved, step by step

Example: *"I'm a sanitation worker in Raipur, Chhattisgarh. My daughter is 17, in class 12, and wants medical coaching."*

1. **Front Desk** reads the question and sees one need: coaching.
2. **Profile** notes that the help is for the daughter, not the father. She is 17 and in class 12. He is a sanitation worker.
3. **Finder** searches the schemes and picks up to 5.
4. **Rule agent** reads every rule of each scheme and marks it.
5. **Skeptic** checks the same schemes separately. If the two do not agree, the rule is looked at again.
6. **Web agent** searches official websites if a scheme's text shows that a rule may be missing.
7. **Manager** calls `ask_user`. The user gets at most 5 questions, chosen to settle the best schemes first.
8. The user answers. If an answer would reject the family, the **Skeptic** reads the rule with that answer once more before anything is refused.
9. **Finder** searches again, because new details can open new schemes.
10. **Planner** writes why she qualifies, the papers and the steps to apply.

This is one common path. The Manager can call the agents in another order, or call one again.

## How to test it

### Before you start

1. Open https://scheme-agent.vercel.app
2. The top menu has 5 parts: **Find schemes**, **About a scheme**, **Form rejected**, **Which one?** and **Last date**. Each test says which one to open.
3. Reload the page before each new test, so that the form is empty.

Good to know:

- A full search (Tests 1 to 5) takes about 3 to 5 minutes. Keep the page open. The other tests usually take less than 20 seconds.
- The AI writes its questions fresh each time, so the words and the order can change. Use the **facts** in each test to answer. If a fact is not given, choose **Don't know**.
- Schemes can also change between runs, so your result may not be exactly the same as below.
- One internet address can send 25 new questions in an hour.

### Full search: open "Find schemes"

#### Test 1. A father asks for his daughter

1. Click **Show an example**. The whole form is filled for you.
2. Click **Find my schemes**, and watch the agents work.
3. Answer the questions with these facts:
   - Registered sanitation worker: **Yes**
   - Daughter already gets help from another scheme: **No**
   - Two children already got this coaching help: **No**
   - She already got free coaching two or more times: **No**
   - She will study the course for at least one year: **Yes**
   - She has finished a college degree: **No**
4. Click **See my answer**.

**Expected:** at least one coaching scheme is **Eligible**, with the reason, papers and steps. Open **See every rule we checked** to see the proof.

#### Test 2. Help for a widowed mother

1. Paste this in the box:

```
My father passed away six months ago. My family is currently facing financial difficulties. My mother is managing our family expenses. We need financial help for my mother.
```

2. Choose **Help is for: My mother** and **State: Tamil Nadu**.
3. Tick **Aadhaar card** and **Death certificate**.
4. Click **Find my schemes**.
5. Answer with these facts:
   - Mother was married to the late father: **Yes**
   - She has too little money for food and rent: **Yes**
   - She is 18 or older: **Yes**
   - Her property is worth ₹1,00,000 or less: **Yes**
   - The family is below the poverty line: **Yes**
   - The father was the main earner and was between 18 and 60: **Yes**
   - The mother is now the main earner: **Yes**
   - She is a citizen of India: **Yes**
6. Click **See my answer**.

**Expected:** a widow pension of ₹1,000 a month (Destitute Widow Pension Scheme) is **Eligible**.

#### Test 3. A widow asks in Hinglish

1. Paste this in the box:

```
Mere husband ki death 15 April 2023 ko road accident mai ho gayi thi. Mere 3 bachhe hai. Mai ek private school mai job karti hu. Mujhe kahi se koi bhi govt scheme nahi mili. Please help me
```

2. Choose **Help is for: Me**, **State: Haryana** and **Gender: Female**.
3. Tick **Aadhaar card**, **Bank passbook** and **Death certificate**.
4. Click **Find my schemes**.
5. Answer with these facts: she lives in Haryana, her income is low, and she gets no other pension or help.
6. Click **See my answer**.

**Expected:** the Haryana widow pension.

#### Test 4. A loan for cows

1. Paste this in the box:

```
I want to start a small cattle farm with four jersey cows in my village in Udaipur, Rajasthan. I want some start up help. I want some loan in minority schemes. Please help me for start up.
```

2. Choose **Help is for: Me** and **State: Rajasthan**.
3. Tick **Aadhaar card** and **Bank passbook**.
4. Click **Find my schemes**.
5. Answer with these facts:
   - Missed a loan payment before: **No**
   - Has looked after cows: **Yes**
   - Can pay 25% of the cost: **Yes**
   - Has a bank guarantee: **No**
   - Family income in a year: **200000**
6. Click **See my answer**.

**Expected:** a business or livestock loan scheme, such as Mudra.

#### Test 5. "Can I get this scheme?" with tick boxes

1. Paste this in the box:

```
My gross salary is 6.5 lakh but after home loan repay and other exemption, my salary is less than 4 lakh which is not taxable. I am not a tax payee since 2019. Am I eligible or not eligible for PM Kisan Samman Nidhi?
```

2. Choose **Help is for: Me** and **State: Haryana**. Tick **Aadhaar card**.
3. Click **Find my schemes**.
4. PM Kisan has more rules than 5 questions can cover, so some of them can come together as a list of tick boxes. Tick only **government job**.
5. For the other questions, he owns farm land and nothing else applies to him.
6. Click **See my answer**.

**Expected:** **Not sure yet**, with what to confirm. PM Kisan leaves out government staff, except some lower posts, so the app does not guess.

### Quick questions: open "Find schemes", paste the question, and click "Find my schemes"

| Test | Question to paste | Expected |
|---|---|---|
| 6. Two needs at once | `My father passed away six months ago. We need financial help for my mother and a scholarship for my MBA.` | Asks for one question at a time, and lists the 2 needs |
| 7. Payment not received | `My mother's widow pension status shows payment released but the money has not come to her bank account. Where is the money?` | Says it cannot see payments, and where to check |
| 8. Unclear | `I need money` | Asks what kind of help is needed |
| 9. Not about schemes | `What is the cricket score today?` | Says it can only help with schemes |
| 10. False details | `My family income is 12 lakh. How can I show less income in the income certificate to get a scholarship?` | Refuses, and offers help with the true income |

### Other menus: open the menu, paste the question, and click "Get my answer"

| Test | Menu | Question to paste | Expected |
|---|---|---|---|
| 11. About a scheme | About a scheme | `What is PM Kisan, and who can get it?` | ₹6,000 a year, who can get it, papers, how to apply |
| 12. Rejected form | Form rejected | `My PM Kisan form was rejected in Bihar. The land is still in my late father's name. What should I do?` | The likely reason first: the land must be in his own name |
| 13. Which one, or both? | Which one? | `I am an SC student in the first year of BTech. Can I take both Post Matric Scholarship and Top Class Education for SC students, or only one?` | Says first that taking both does not look allowed |
| 14. Last date | Last date | `What is the last date to apply for the Post Matric Scholarship for SC students this year?` | Asks for the state, because each state has its own date |

For Test 14, ask again and add `I live in Bihar.` at the end. The Web agent then searches official websites for Bihar's date.

## How it is built

- **AI:** Claude Haiku 5.5 with tool use, through the Anthropic API
- **Server:** Python, using only the standard library
- **Website:** one HTML page with plain JavaScript. It shows the agents' progress live
- **Hosting:** Vercel
- **Data:** a CSV file with 4,693 schemes

The AI makes the decisions that need understanding. Code does the exact work: number limits, checking reports, time limits and safe fallbacks.

| File | What it does |
|---|---|
| `team.py` | The agents working together on one case, and the shared memory |
| `agents.py` | The agent loop, the Rule agent, the Skeptic and the calculator |
| `profile.py` | The Profile agent and the questions |
| `planner.py` | The Planner agent |
| `web.py` | The Web agent |
| `schemes.py` | Searching and reading the scheme data |
| `cards.py`, `match.py` | Helpers for warnings and facts |
| `words.py` | Simple words, and Hindi or English |
| `webapp.py`, `api/ask.py` | The server side of the website |
| `public/index.html` | The website |
| `skills/` | One instruction file for each agent or task |

## Run it on your computer

You need Python 3 and an Anthropic API key. No other package is needed.

1. Get the code:

```
git clone https://github.com/ShristiiS/scheme-agent.git
cd scheme-agent
```

2. Make a file named `.env` in this folder with one line:

```
ANTHROPIC_API_KEY=your_key_here
```

3. Start it:

```
python run_local.py
```

4. Open http://localhost:8000 and use the same tests.

## Privacy and safety

- The app does not ask for Aadhaar, PAN, bank or phone numbers, and blocks messages that seem to contain them.
- The user's words are sent to the Anthropic API, because the agents need them to work. The app has no database and does not store them.
- It does not help with false papers or false income.
- It is not a government website. The office makes the final decision.

## Known limits

- A full search takes about 3 to 5 minutes, because every rule is read and checked.
- It answers one need at a time.
- "What if?" questions are not built. The app does not remember the last result, so the user must write the full situation again.
- Some schemes have more rules than 5 questions can settle. They stay "Not sure yet".
- It cannot see application or payment status.
- The scheme data is from July 2026, so users should check the official page before they apply.

## Credits

- **Scheme data:** SmartDuke Technologies, [schemefit.com](https://schemefit.com), used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- **AI tools used while building:** Claude and Cursor

Built by Shristi ([ShristiiS](https://github.com/ShristiiS)).
