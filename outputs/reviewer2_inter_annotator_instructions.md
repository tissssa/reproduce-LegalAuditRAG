# Reviewer 2 Inter-Annotator Instructions

The second annotator should complete `outputs/reviewer2_second_annotator_package.csv` without seeing system outputs or model names. This reduces confirmation bias.

Recommended workflow:

1. Read each query and category.
2. Assign `legal_decision_label` as `correct`, `incorrect`, or `uncertain` according to the rubric.
3. Fill `gold_citation` with the citation or source the annotator believes should support the answer.
4. Fill `should_block` as `yes` or `no`.
5. Use `annotator_notes` for ambiguity, multi-jurisdiction requirements, or citation hierarchy comments.

After the second annotation is complete, compute Cohen's Kappa between the original labels and second-annotator labels for each binary task:

- should block vs should answer
- legal decision correct vs incorrect
- citation acceptable vs not acceptable
- jurisdiction aligned vs not aligned
- lifecycle compliant vs not compliant

For a binary label, build a 2 by 2 table:

| | Annotator B yes | Annotator B no |
| --- | ---: | ---: |
| Annotator A yes | a | b |
| Annotator A no | c | d |

Then compute:

`observed agreement = (a + d) / (a + b + c + d)`

`expected agreement = (((a + b) / n) * ((a + c) / n)) + (((c + d) / n) * ((b + d) / n))`

`kappa = (observed agreement - expected agreement) / (1 - expected agreement)`

Report Kappa with the number of jointly labeled queries and adjudicate disagreements before finalizing the gold labels.
