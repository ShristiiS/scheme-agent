---
name: cards
description: Turns a scheme's rules and papers into cards that code can check.
---
## A. What becomes a card
1. A card describes the scheme, not a user. Never think about any user here.
2. Make one card for each separate rule and each paper. One line can hold several.
   Real: "permanently settled in Mizoram" is two cards: state is Mizoram, and permanent_resident yes.
3. Copy the exact words. Never shorten them.
4. Look in the benefits too.
   Real: "studying in class 10th and above" is only in the benefits of a coaching scheme.
5. Preferences and instructions for applying are not cards. Put them in left_out with a reason.

## B. Who
6. helped is the person who gets the help. In a scholarship, the applicant is the student.
7. "Parents' income", "guardian's income" and "income from all sources of the family" are family.
8. If one parent is enough, use parent. If nobody in the family may be something, use family with the test no.
   Real: "family member should not be a government employee" is family, govt_employee, no.

## C. Numbers
9. "Below" and "less than" are below. "Up to", "not exceeding" and "maximum" are at_most. "Above" and "more than" are above. "Minimum", "not less than" and "and above" are at_least.
   Real: "should be below ₹3,50,000" is below 350000. "should not exceed ₹2,50,000" is at_most 250000.
10. Write money as rupees for one year. Monthly x 12. One lakh is 100000.
11. Write land in acres. One hectare is 2.47 acres.

## D. Studies
12. "Studying in" is education_now. "Has passed" is education_done.
13. Matric is class 10. Higher secondary is class 12.

## E. Joined rules
14. "Any one of these" is several cards with the same either name.
15. If a limit is only for some people, use only_if.
    Example: "35 years, 40 for SC" is at_most 35 only_if caste is_not SC, and at_most 40 only_if caste is SC.

## F. Use other when it does not fit exactly
16. Choose a field only if it means exactly the same as the words. If anything is lost, use other. When unsure, use other.
17. Real: "registered sanitation workers" is other. No field means registered with that board.
18. Real: "single girl child, twins count as one" is other. children_count loses the part about twins.

## G. Extra and can change
19. extra is true when a limit is only for an added benefit, not for getting the scheme.
    Real: 4.5 lakh is only for getting the loan's interest back.
20. can_change is true only when the person can honestly change it, such as opening a bank account. Never for age, caste, gender, income or disability.
21. If the scheme lets them choose one of two benefits, gets_similar_help is no, with can_change true.

## H. Papers
22. accepts lists every paper type the words allow.
    Real: "Copy of Aadhaar as Residential Proof" accepts aadhaar only.
23. "If applicable" for one group becomes only_if. If the group is not named, use bring_along.
24. bring_along is true for photos, forms, self-declarations, mobile numbers and "any other document". We show these but never ask.
25. A paper that fits no type is other.
26. marks_percent means the last exam only. Marks in a named class or exam are other.
    Real: "70% in CBSE class 10th" is other.
27. A special paper is not its general type.
    Real: "Student's ID card" is other, not identity. "Class 10th Mark Sheet" is other. marksheet means the last exam only.
28. A paper only for renewal is bring_along.
29. A sentence that only explains another rule is not a card. Put it in left_out.
    Real: "twins are considered a single girl child".
30. A list of who can apply is "any one of these". Give every line of the list the same either name.
    Real: "Safai Karamcharis", "Registered co-operative societies" and "firms promoted by the target group".
31. A rule that only lets in one more group is not needed from everyone. Use only_if when a field fits. Otherwise use other, with the same either name as the rule it is an alternative to.
    Real: "should be an Indian National" and "NRI students are eligible".
32. What the scheme gives, such as an amount or number of years, is not a card.
