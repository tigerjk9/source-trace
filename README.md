<div align="center">

# Source Trace

**A skill that makes Claude check a finished text against its source PDF, sentence by sentence, and show you the line.**

[English](README.md) | [한국어](README.ko.md)

<img src="docs/report.png" width="820" alt="Report with three sentences from an article on the left and the matching lines of the paper, highlighted in yellow, on the right. The first has a wrong effect size, the second has two groups swapped, the third credits another study's 31% to this one">

</div>

An AI summary is mostly right, and its one wrong number sounds just like the right ones. Skimming will not find it. With this skill, Claude gives every sentence a verdict, and a "matches" only counts with the words and the page that prove it.

```bash
npx skills add tigerjk9/source-trace
```

Put the text and the PDF in one folder and say:

> Check summary.md against paper.pdf before I post it.

## What it finds

The picture above comes from the sample in [`examples`](examples): an invented two-page paper and a summary with nine errors planted in it. A fresh Claude, given only the skill and those two files, found all nine, plus one exaggeration nobody had planted.

| In the summary | In the paper |
|---|---|
| 178 pupils finished | 187 |
| d = 0.58 | 0.38 |
| classes were randomly assigned | they were not |
| strongly related | weakly related |
| "often enough to start a discussion" | "not enough" |
| eight out of ten teachers said | nothing of the kind |
| those with no answer scored 15.0 | the two groups are swapped |
| it raised recall by 31% | another study did, with adults |
| the study shows that it improves | it went together with |

The last three have no wrong number in them. A search finds them "in the source" and calls it done, so the skill has Claude go through direction, strength, scope and whose finding it is in a separate pass.

## How it keeps Claude honest

- **Evidence is checked word for word.** If the quoted passage is not on the page Claude names, the script writes no report.
- **No sentence is skipped.** A missing verdict stops the report too.
- **Sentences passed as "the writer's own words" are listed again**, because claims about the source like to hide there.
- **Nothing changes in your text** until you say so.

The result is one HTML file that opens offline: your sentence on the left, the source with the line in yellow on the right, what to fix first. See the [sample report](examples/report.html) (download it and open it in a browser).

## Things to ask for

- Is this quote really in the paper?
- Check the numbers in my talk script against these three PDFs.
- An AI wrote this review. Find what it made up.
- 이 논문 리뷰, 원문이랑 맞는지 봐 줘.

## Install as a Claude Code plugin

```text
/plugin marketplace add tigerjk9/source-trace
/plugin install source-trace@source-trace
```

You need Python 3.9+ and poppler: `brew install poppler` on a Mac, `apt install poppler-utils` on Ubuntu.

## Use the script by hand

```bash
git clone https://github.com/tigerjk9/source-trace && cd source-trace
T=skills/source-trace/scripts/trace.py
python3 $T scan examples/summary.md examples/paper.pdf --out trace    # every number, quote and name, most suspicious first
python3 $T find trace "not randomly assigned"                         # claims without numbers
cp examples/verdicts.json trace/ && python3 $T report trace           # the report
```

The script runs on your computer and sends nothing anywhere. Claude itself reads the text and the PDF, as it does with any file you give it.

## What it was tried on, and where it stops

- Two Korean reviews of real English papers, one of them judged to the end. With eight errors planted in it, the scan flagged seven. The eighth, 43 instead of 33, matched a page number, and only reading the context catches that.
- English and Korean sources, two-column pages and several PDFs at once are covered by the tests (`python3 -m unittest discover tests`).
- Scans without a text layer and text inside figures cannot be searched.
- It checks your text against the source. Whether the source is right is another question.

## License

[MIT](LICENSE). The sample paper is invented; no such study exists.

Made by [Dot_Connector](https://tigerjk9.github.io/), a primary school teacher who works on question-centred lessons and the science of learning.
