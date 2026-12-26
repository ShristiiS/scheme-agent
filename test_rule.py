"""Step 3 test: one Rule agent, three different people."""
from agents import rule_agent, spent
from schemes import read_scheme

TESTS = [
    ("skhvc", "Ravi is the father. He works as a sanitation worker in Raipur, Chhattisgarh, but has not registered with the Labour "
              "Department. He has two children. The help is for his daughter, 17, who studies in class 12 and wants medical coaching. She gets no other "
              "help for studies. They have: her Aadhaar card, her birth certificate and last year's marksheet. No labour card."),
    ("ssws", "Farida, 34, a widow, permanent resident of Karnataka. Family income is 2 lakh rupees a year. She wants to start "
             "tailoring at home. She has Aadhaar and a bank passbook."),
    ("mpmssc", "Lalrin, 19, a student in the first year of BA, permanently settled in Mizoram. Scheduled Caste. Her parents earn "
               "3.2 lakh rupees a year together. She has Aadhaar, a bank account and her marksheet."),
]
for slug, people in TESTS:
    print("\n" + "=" * 70 + f"\nSCHEME: {read_scheme(slug)['name']}\nPERSON: {people}\n")
    r = rule_agent(slug, people)
    if not r:
        print("  RESULT: not_confirmed (the agent did not finish)")
        continue
    print(f"\n  RESULT: {r['result'].upper()}")
    for x in r["rules"] + r["papers"]:
        print(f"   {x['mark']:<10} | {x['words'][:75]} | {x['about']}: {x['why']}" + (f" | ASK: {x['question']}" if x.get("question") else ""))
    for c in r["clues"]:
        print(f"   clue       | {c['kind']}: {c['words'][:90]}")
print(f"\nCOST: {spent['in']} tokens in, {spent['out']} out = ${spent['cost']:.4f}")
