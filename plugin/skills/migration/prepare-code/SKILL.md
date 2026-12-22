---
name: prepare-code
description: After the assessment and Continue, fix file problems and missing references in a durable loop, then refresh the migration plan.
license: Proprietary. See License-Skills for complete terms
---

# Prepare code

Setup's import, conversion and assessment ran as usual and the user continued
into migration. Start from what they left: now everything delivered must be readable and converted or set aside with their
yes, with nothing in scope needing a missing piece. The main agent owns this
loop; the server decides when it is done. Inspect, diagnose, import and convert
without asking leave to continue. Ask only for a choice the files cannot settle.

## Each round

Call `progress_setup()` and reread `preparation.file_problems`,
`missing_dependencies`, saved settings (`configure()`), the decisions at
`decisions_path`, and `artifacts/prepare-code/`. Reuse saved inputs and answers
on resume; a chat summary is not state. Say briefly what this round is doing.

1. **Respect what import settled.** Matching object identity alone is not
   evidence of approval, even when an unregistered file defines only one object
   already registered elsewhere. Reuse a saved user answer only when its evidence
   identifies the excluded input path and checksum and the kept file's path and
   definition; confirm that this evidence still matches the delivered files.
   Record that checksum-specific exclusion in `excluded_files`, citing the saved
   answer and kept file, with reason "duplicate settled at import"; never ask
   again for an unchanged, evidenced decision. If approval is absent, ambiguous
   or the input/definition changed, include the duplicate choice in this round's
   user questions; do not exclude or replace either definition without their yes.
   Read unreadable callers before treating their garbled references as missing.
2. **Fix what the delivery proves.** Reuse the "Work through the list" section
   of `../workload-prep/SKILL.md`. Search all delivered inputs, including saved
   input snapshots and `unknown_type/`. Fetch every truncated search page; a
   failed or incomplete search is not evidence of absence. Link another spelling
   only when exactly one object in the same database matches. Import delivered
   definitions that were missed. A customer typo needs their yes. Files that
   define no object and contain only layout metadata can be left outside the
   import automatically: record a checksum-specific exclusion with that evidence,
   and say so; this is not permission to set aside real code without asking.
3. **Ask what remains.** Finish reviewing every already known file problem and
   missing group before opening the first card. Put all remaining known choices
   on that card, including damaged files, duplicates, typos and "not included"
   inputs; never hold a known damaged file for a later card. A new round is only
   for problems newly revealed by applying the answers or adding files.
   Merge decisions with identical choices and consequences into one question,
   listing every affected item and caller. Compare the actual options before
   opening the card; different databases alone do not require separate questions.
   Different file names, counts or sets of callers are details to list, not
   different consequences. If all groups offer supplying definitions or taking
   their callers out of scope, ask once for the combined
   set, including missing objects in both delivered and undelivered databases.
   Each distinct decision is its own question with its own options, all asked in
   the same round; with `ask_in_chat`, that is one call per question, made before
   waiting for any answer. Never fold several decisions into one question or one
   combined option. When an unreadable file's error is a clear typo (an unclosed
   bracket or quote), offer "Fix the typo (recommended)": import a corrected copy,
   keeping the original as delivered. Do not ask whether to inspect, diagnose,
   propose or continue. Recommend only what the evidence supports and you can carry out.
   Never recommend more files; a customer folder marked "not included" has no
   recommendation. Never offer a stub, mock or placeholder object for a missing
   object, a linked-server reference included: the user provides the real one,
   or its callers change.
   Save the actual questions, answers and evidence **before** applying them:

   ```
   progress_setup(preparation={
     "answers": [{"question":"<question>","answer":"<chosen answer>","evidence":"<files and affected ids>"}],
     "excluded_files": [{"path":"<path from file_problems>","checksum":"<checksum>","reason":"<answer or layout-only evidence>"}]
   })
   ```

   Omit arrays that do not apply. The server appends the records on disk; do not
   rewrite the decisions file. For a registered exclusion use prep's scope rules
   after saving the answer, retaining the file. For a failed input the user leaves
   out, record `excluded_inputs: [{"input_path":"<saved path>","reason":"<answer>"}]`.
   Take all in-scope callers out with
   it when that is what the user chose. Accept files added at any round.
4. **Import and convert changes.** Reuse add-code-units Steps 2–3 and convert's
   saved flags as operations, through `preparation.command_runner` every time:

   ```bash
   python3 "<command_runner>" --project "<project_dir>" --operation import --input "<input_path>" -- scai code add -i "<input_path>" --json
   python3 "<command_runner>" --project "<project_dir>" --operation convert -- scai code convert <SETTINGS_FLAGS> --json
   ```

   The runner saves pending state, a separate input snapshot and every command's
   result, preserving earlier attempts and other inputs, including `/tmp` inputs.
   For a byte-identical relocated retry, keep the runner's `--input` at the
   original saved `input_path` and change only the CLI's `-i` folder, as the
   register skill explains. An unrelated delivery remains a separate input.
   Wait for each command to finish. Use `python` when that is the host's command.
   Only replace an existing definition with the user's saved yes; never repeat
   an unchanged failed import. Reconvert after imports or source corrections,
   not after scope/edge-only edits. Reuse normal conversion without
   `--overwrite-working-directory`; it may reread the project. Do not claim a
   per-file conversion the engine cannot do. Imports recompute links, so recheck
   earlier edge repairs and scope decisions. No assessment report in this loop.
5. **Check and refresh.** Call `progress_setup()`. If `material_ready` is false,
   continue from the disk state; if nothing changed, explain what needs an answer
   or more files without spinning. When `material_ready` is true and the loop
   changed the code (`refresh_required`), refresh the migration plan as
   workload-prep's "Finish" section says, preserving its planning mode, seeds and
   inputs, through the same runner (add `--json`). Take the material signature
   from the latest `progress_setup()` response before starting the waves command:
   pass `--operation waves --material-signature "<preparation.signature>"` to
   the runner before `--` and each scai waves command: execution waves first,
   then the business plan when that is the chosen mode. The runner saves that
   signature with each attempt before executing it, and keeps execution-wave
   evidence in `.scai/prepare-code/execution-waves.json` when the business plan
   replaces the latest `waves.json`. On resume, acknowledge successful saved
   attempts only if both `material_signature` values match the current
   `preparation.signature`; otherwise rerun the missing or stale refresh with
   the current signature. A business-plan command alone cannot finish prep.
   Do not relabel an earlier attempt with a newer signature. Then call
   `progress_setup(preparation={"plan_refreshed":true})`. Do not regenerate the
   assessment report. The server passes only when preparation and any needed
   refresh are done. Continue to the returned setup step in this turn.

Ordinary conversion warnings can remain for migration; unreadable source needs
correction or the user's saved exclusion. Never erase files to silence the check.
