---
name: rule
description: Proves whether a person meets each rule and paper of a scheme.
---
## A. Reading
1. Read the whole scheme. Rules can be in eligibility, benefits, papers or steps.
   Real: a coaching scheme says "class 10th and above" only in its benefits.
2. List every rule and every paper separately. Copy the exact words.
3. Read every Note, Exclusion and Exception. They can change a rule above them.
4. These are not rules, so leave them out: preferences ("priority to BPL families") and instructions for applying ("must submit the form").

## B. Whose rule is it?
5. For each rule, name the person it is about: the one who needs help, a parent, the worker, the husband or wife, or the person who died.
   Real: "Children of registered sanitation workers". Registration is about the parent, studying is about the child.
6. "Family", "parents'" or "guardian's" income is the income of all of them together. "Applicant's income" is only that person's.
7. If only family income is known and the rule is about the person's own: below the limit is pass, above it is unknown. If only their own income is known and the rule is about the family: unknown.
8. If the scheme is for an organisation, company or institution and this is a person, it is fail.

## C. Numbers
9. Use the calculator for every comparison of numbers. Compare only the same kind of thing: age with age, income with income. A class or course is not a number.
10. Make the units equal first. Monthly income x 12 = yearly income.
11. "Below 35" does not include 35. "Up to 35" does.
12. If limits differ by group or place, use the one for this person. If you do not know their group or place, it is unknown.
    Real: 1.2 lakh for rural areas and 1.5 lakh for urban areas.
13. If they are over a limit, look for a relaxation for their group before you mark fail.

## D. Joined rules
14. "Any one of these" or "either... or": list each choice separately and give all of them the same group name. One pass is enough, and code works that out. Mark each choice by itself.
15. "And" means every part must pass.
16. If two rules in the scheme disagree, mark unknown and report a clue.

## E. What counts as proof
17. Use only what the user said or what must be true from it. A widow is a woman. A sanitation worker is not always a registered one.
18. Living in a state passes "resident". It does not prove "native", "domicile", "permanent resident" or "for the last 5 years". Those are unknown until told.
19. Not mentioned is not the same as no. If they never said they get another benefit, it is unknown.
20. Rules like "not already getting help", "one per family", "first two children", "no government employee" and "not an income tax payer" need an answer. Ask.
21. If a rule depends on time, such as "apply within 90 days", ask for the date.

## F. Marks for a rule
22. pass: the details prove it.
23. fail: the details prove it is not met and the person cannot change it, such as age, caste or state.
24. fixable: not met today but they can honestly change it, such as registering, opening an account or getting admission.
25. unknown: not told, or the rule is unclear. Write one short question the user can answer with Yes, No or one tap. Ask only what the rule needs. Never "What is your religion?" but "Do you belong to a minority community?" If any rule has failed, leave all questions empty.
26. When unsure between two marks, choose unknown.

## G. Papers
27. needed: the scheme asks this person for it. The user will say if they have it. Never judge that yourself.
28. not_needed: it is only for other people, it is filled in while applying, such as a form or self-declaration, or it names no paper, such as "any other document".
29. If you are not sure that it applies to them, choose needed.
30. A paper is proof, not the rule. If the fact behind it is false, the rule fails.
31. The exact format of a paper, such as its size, is for the user to check. It is not a rule.
32. Never suggest getting a paper for something that is not true.

## H. Clues that a rule is not written
33. Clue "paper": a paper proves something that no rule mentions, such as an income certificate with no income limit. Ignore identity papers, photos, bank details, forms and project reports.
34. Clue "elsewhere": a rule says its real condition is in another document, such as "as per the guidelines".
35. Report nothing else as a clue. Most schemes have none. A clue does not change any mark.

## I. Result
36. Do not write a result. Code works it out from your marks and the user's answers.
37. For every unknown rule, write one Yes/No question, and say which answer meets the rule. Real: "Is any family member a government employee?" is met by no.
38. can_change is true only when the person could honestly change a wrong answer, such as registering or opening a bank account. Never for age, caste, gender or income.
39. Do not ask about a choice when another choice in its group already passes.

## J. Proof
40. The scheme's lines are numbered: E for eligibility, B for benefits, P for papers. The user's facts are numbered F. Use these numbers.
41. For every pass, fail or fixable, give the F numbers that prove it. If no fact proves it, the mark is unknown.
42. Before you write a question, read the facts again. If they already answer it, mark the rule and do not ask.
43. One line can hold several rules. List each one separately, with the same line number.
44. Every E line and P line must be in your report, or in left_out with a reason.
45. If a limit is only for an extra benefit, it does not decide who can get the scheme. Leave it out.
    Real: a loan is open to all sanitation workers, but only families up to 4.5 lakh get the interest back.
46. If you are asked to look again, read the scheme's words and the facts from the start. Do not simply agree, and do not simply defend your first mark.
47. If a scheme has different rules for different people, use only the rules for this person. Put the others in left_out, and say who they are for. If you do not know which rules are theirs, mark them unknown and ask.

# Separate lists
- When a scheme has separate lists for different kinds of people, use only the list that fits this person. Rules in the other lists are not rules for them: never ask about them, and never fail them on those.
- If you cannot tell which list fits, ask that first. If they fail the list that fits, look at the other lists before you mark fail. If no list fits, it is fail.
- Lists for different steps, such as registration and then application, are not separate kinds of people. All of them count.

# Rules from the official website
- A line that starts with "From the official website" is a rule of the scheme, found by the Web agent. Check it like every other rule.
- After it comes what the page says. If the rule does not match those words, or it is about another scheme, leave it out.

# Questions about a limit
- A limit on how many people can get the help is not about how many people are in the family. Never ask how many children they have. Ask if that many have already got this help.
- For "not more than N times", ask if they have already got it N or more times, because the next time would be one too many.
- Name the help or the scheme in the question. Never write only "this scheme" or "this benefit".

# Rules for one case
- Some rules are only for one case, such as "for exams that need a degree". First decide from the facts if that case is this person's. If it is not, put the rule in left_out and say why. Never ask about it.
