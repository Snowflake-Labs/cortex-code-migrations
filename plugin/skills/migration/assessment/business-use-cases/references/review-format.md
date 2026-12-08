# `review.json`

The agent writes this file and nothing else writes it. It sits beside `candidates.json` in
`<project_dir>/artifacts/assessment/use-cases/`. `scai assessment use-cases check` validates it against
`candidates.json` and `built.json`.

```json
{
  "schemaVersion": 1,
  "reviews": [
    {
      "candidateId": "g-0123456789",
      "decision": "useCase",
      "name": "Daily sales summary",
      "narrative": "Loads the day's bookings from the booking system into three summary tables that finance reads each morning. ...",
      "status": "proposed",
      "confidence": "medium",
      "evidence": [
        {"unitId": "<id>", "note": "load_sales.bteq header: 'daily sales for finance'"},
        {"note": "ETL.Elements: mapping M_load_sales has a SQL override reading two tables"}
      ],
      "openQuestions": ["LOOKUP_REGION is not in the drop: who owns it?"]
    },
    {"candidateId": "g-9876543210", "decision": "rejected", "rejectionReason": "A staging copy of g-0123456789: same sources, loaded the hour before.", "mergedInto": "g-0123456789"},
    {"candidateId": "r-5555555555", "decision": "listed"},
    {
      "candidateId": "u-gdpr-anonymisation",
      "decision": "useCase",
      "name": "GDPR anonymisation",
      "narrative": "Masks the personal data of customers who asked to be forgotten. ...",
      "status": "proposed",
      "confidence": "medium",
      "definition": {"seeds": ["<entry job id>", "<ending id>"], "depth": 2, "stopAt": ["<calendar table id>"], "exclude": ["<other use case job id>"]}
    }
  ],
  "ambiguities": [
    {"unitId": "<missing unit id>", "resolvedTo": "<present unit id>", "evidence": "The mapping writes schema SALES and the only SALES table of that name is <name>."},
    {"unitId": "<missing unit id>", "askUser": true, "question": "Does mapping M_X read SALES.ORDERS or HR.ORDERS?"}
  ]
}
```

## Fields

| Field | Rule |
|---|---|
| `schemaVersion` | `1` |
| `reviews[].candidateId` | An `id` from `candidates.json`, or the id of a use case you define: `u-` and lowercase words joined by dashes, at most 40 characters, never a candidate id. Each id appears at most once |
| `definition` | Only on a use case you define (`decision` `useCase`): `seeds` (unit ids, at least one), and optionally `depth` (steps from the seeds, 0 or more), `stopAt` and `exclude` (unit ids). Never members: `scai assessment use-cases build` computes them into `built.json`, and `check` reports a definition that was not built or changed after the build |
| `decision` | `useCase`, `rejected` or `listed` |
| `name` | Required for `useCase`. A business name a reader recognises, not a table or job name |
| `narrative` | Required for `useCase`. As long as it needs to be to be useful to a reader who does not know the code. No fixed length |
| `status` | Required for `useCase`: `confirmed` (evidence from outside the structure) or `proposed` |
| `confidence` | Required for `useCase`: `high`, `medium` or `low` |
| `evidence` | Optional list of `{unitId?, note}`. Every `unitId` must exist in `candidates.json` (or in a use case you defined) |
| `openQuestions` | Optional list of plain questions for the user |
| `addedAt` | Only on a `useCase` the user asked for after the run: a UTC time like `2026-12-03T18:21:00Z`. It is not counted toward the five and the pages list it first, newest first |
| `rejectionReason` | Required for `rejected` |
| `mergedInto` | Optional, for `rejected`: the id of the candidate it is part of |
| `ambiguities[].unitId` | A missing unit listed in `candidates.json` under `health.ambiguousReferences` |
| `resolvedTo` + `evidence` | A resolution: one of that unit's `matches`, with the evidence written out |
| `askUser` + `question` | The alternative to a resolution: the question for the user |

At most five reviews may be `useCase` without an `addedAt`: they are ideas to start from, and every other
candidate you read and could be one stays `listed`. You stop once five are named, replacing a rejected candidate with the next; the candidates you did not read are not in the file. A use case the user asks for later is added with `addedAt` and does not
count toward the five, so adding one never demotes another. No cap is fixed on evidence items or narrative length. The API and your context are the limits.

## Writing the file

1. Write it in one pass after review, or add to it between passes; never leave an entry half written.
2. Keep `reviews` in a stable order (decision, then candidate id) so a rerun diffs cleanly.
3. After a re-run of discovery, `candidates.json` changes only if the CUR changed; candidate ids are
   stable for the same endings. A review whose candidate id no longer exists is reported by the check:
   re-review that candidate, do not edit the id.

## Presenting the result

Present in this order, in plain language, with no ids:

1. **The workload.** Dialect, how many units, how much SQL, ETL and BI, how many objects are missing, the
   subject areas. Say plainly where the recorded settings disagreed with what the CUR holds.
2. **The use cases you named**, grouped by subject area, each with the fields above in plain words.
3. **The other potential use cases**: the `listed`
   candidates you read, grouped by subject area with a count and a few example names. Say how many candidates
   exist in total and that you read only a sample, and that the user can ask to explore more.
4. **What is wrong or missing in the CUR**, from `health`: each anomaly kind with a count, what it means and
   what to do; the ambiguous references, which you resolved with what evidence, and which you need the user
   to answer (each as one question).
5. A closing line: the user can ask for a focused search around a report, a process, a table or a
   description of a use case.
