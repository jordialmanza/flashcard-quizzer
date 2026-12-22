# AI Edit Log

**AI tool used in every entry:** Claude Code (Claude Opus 5.5), run locally in
the Claude desktop app, with Python 3.12 and a `venv`.

**How the work was split:** I asked the agent to do the build itself and to
explain each decision to me, instead of me pasting one prompt per module. The
agent broke the work into milestones (configuration → loader → quiz engine → UI
→ statistics → CLI → tests → linters → independent review → docs), ran the
tools after each milestone, and reported problems. I reviewed the decisions and
the review findings below.

---

## Your Log Entries

### 2026-12-22 - Environment and starter dependencies

**Context:** Before writing any code I needed a working environment that meets
the project requirement of Python 3.10+.

**AI Tool Used:** Claude Code

**Prompt/Request:** "Lo quiero hacer en local (mi Mac)", then, after the agent
proposed a first prompt to trim the dependencies: "puedes hacer todo esto tu y
explicarme tus decisiones solamente?" (can you do all of this yourself and only
explain your decisions to me?)

**AI Response:** The agent cloned the starter, found that my Mac only had
Python 3.9.6, and asked me to install Python 3.12 from python.org instead of the
newest release (tools such as mypy and black lag behind brand-new Python
versions). It then created the `venv` and proposed to cut `requirements.txt`
down to the tools we actually use.

**Changes Made:**
- Installed Python 3.12 myself; the venv was created with it.
- `requirements.txt` reduced from 15 packages to 6 (pytest, pytest-cov, black,
  isort, flake8, mypy). Removed sphinx, pydantic, requests, click, safety,
  bandit and pre-commit.
- Added `.flake8` and `pyproject.toml` so black, isort, flake8, mypy, pytest and
  coverage share one configuration (88-character lines, `venv` excluded).

**Reasoning:**
- Python 3.9 would have failed the requirement and the `str | None` syntax.
- The app uses only the standard library; every unused dependency is more
  install time and more possible security alerts.
- black uses 88-character lines and flake8 defaults to 79, so without a shared
  setting the two tools contradict each other.

**Outcome:** One `pip install -r requirements.txt` sets everything up, and the
linters agree with each other.

**Lessons Learned:** Check the environment before generating code; the starter
files are not automatically right for the project.

---

### 2026-12-22 - Adaptive mode design (Strategy pattern)

**Context:** The spec only says adaptive mode should "prioritise cards the user
got wrong", which leaves the exact rules open.

**AI Tool Used:** Claude Code

**Prompt/Request:** Part of the delegated build: a `QuizMode` ABC with
`SequentialMode`, `RandomMode` and `AdaptiveMode`, plus a factory, in
`quiz_engine.py`.

**AI Response:** The agent wrote `AdaptiveMode` with a "to review" pool: a
missed card is asked again before new cards, the most-missed first, and it
leaves the pool once answered correctly. It explained three choices it made
beyond the spec.

**Changes Made / decisions:**
- The same card is never asked twice in a row while another card is available,
  so the user cannot just retype the answer that was shown in red.
- A cap of 3 × deck size questions, so someone who always answers wrong cannot
  loop forever.
- Cards are tracked by position, not by their text, so a deck with two
  identical cards still works.
- Misses saved from earlier sessions decide which unseen cards come first.

**Reasoning:** Without the "not twice in a row" rule, adaptive mode would show
the answer and immediately ask the same card, which tests memory of the last
five seconds, not learning. Without a cap, the loop has no guaranteed end.

**Outcome:** `test_adaptive_mode_behavior` checks the order card by card
(miss API → CPU → API again → DNS → end), plus separate tests for the cap,
duplicates and saved history.

**Lessons Learned:** A vague requirement needs explicit rules written down in
the docstring and in tests, otherwise "it works" cannot be checked.

---

### 2026-12-22 - CSV export opened a CSV-injection hole

**Context:** As an extra feature the agent added `--export results.csv`.

**AI Tool Used:** Claude Code

**Prompt/Request:** Part of the delegated build ("at least 3 features beyond
the basics").

**AI Response:** The first version of `exporter.py` wrote the user's answers
straight into the CSV with `csv.writer`.

**Changes Made:** On review the agent flagged that an answer such as `=1+1` (or
any text starting with `=`, `+`, `-`, `@`) is executed as a formula when the
CSV is opened in Excel or Google Sheets. It added `sanitize_cell()`, which
prefixes a single quote, and tests for it (`test_export_csv` answers `=1+1`
and checks the cell is `'=1+1`).

**Reasoning:** A CSV is meant to be opened in a spreadsheet. Text typed by a
user, or written by whoever made a deck, must not run as a formula there.

**Outcome:** Exported files are safe to open; the fix is covered by tests.

**Lessons Learned:** "Correct" output is not the same as "safe" output. The
happy-path test passed before the fix.

---

### 2026-12-22 - `isort .` would have rewritten the course's `.claude` files

**Context:** Running the quality tools for the first time.

**AI Tool Used:** Claude Code

**Prompt/Request:** Part of the delegated build: make black, flake8 and mypy
pass.

**AI Response:** mypy passed straight away. black wanted to reformat 8 files,
and flake8 found one line that was too long. isort reported "incorrectly sorted
imports" in `.claude/commands/debug-help`, `review-code`, `generate-function`
and `refactor-code`, which are Markdown prompt files from the starter, not
Python.

**Changes Made:** Added `.claude` to isort's `skip` list *before* running
`isort .`, then ran isort and black, and checked with `diff` that the `.claude`
folder was identical to the starter.

**Reasoning:** Running the formatter blindly would have silently edited the
course's prompt files, because isort treats files without an extension as
possible Python.

**Outcome:** black, isort, flake8 (0 errors) and mypy `--strict` all pass;
the `.claude` files are unchanged.

**Lessons Learned:** Run a tool in `--check` mode first and read what it wants
to change before letting it write.

---

### 2026-12-22 - Statistics file robustness and a table that was too wide

**Context:** Testing the "saved statistics" extra (`--stats`).

**AI Tool Used:** Claude Code

**Prompt/Request:** Part of the delegated build.

**AI Response:** `StatsRepository` saved every session to a JSON file. Two
problems came up while writing and smoke-testing it:
1. If the per-deck miss table in the file was not an object (a hand-edited or
   half-corrupt file), `record_session` would crash with a traceback.
2. Running `python main.py --stats` printed a table wider than the terminal,
   because the "Missed" column held whole questions from `python_basics.json`.

**Changes Made:**
- A corrupt stats file is ignored on read and moved to `stats.json.corrupt`
  before writing, instead of being overwritten; a bad per-deck table is reset.
- Writes go to a temp file and are moved into place (`os.replace`), so Ctrl+C
  during a save cannot leave half a file.
- Long cells in the history table are shortened with "...".

**Reasoning:** Statistics are the user's data; losing them silently, or
crashing because of them, is worse than ignoring one bad file.

**Outcome:** Tests cover corrupt files, malformed entries, a failed backup and
an unwritable location; in every case the quiz still finishes.

**Lessons Learned:** Persistence needs the same "never a traceback" rule as
the deck loader.

---

### 2026-12-22 - Independent review of the finished code

**Context:** All 99 tests passed with 99% coverage. I wanted a review that was
not influenced by the agent's own reasoning.

**AI Tool Used:** Claude Code (a separate sub-agent that only saw the code and
the spec)

**Prompt/Request:** "Find genuine bugs, crashes, spec violations or weak tests;
actually run the app with odd inputs; do not report style nits."

**AI Response:** The reviewer confirmed that the existing checks passed, then
reproduced 7 problems by running the app, and found 2 weak tests by reading
them:
1. A deck containing a lone surrogate (`"\ud800"`) is valid JSON but crashed
   with `UnicodeEncodeError` when the card was printed.
2. A JSON file nested 200,000 levels deep crashed with `RecursionError`
   (only `JSONDecodeError` was caught).
3. An answer containing a byte that is not valid UTF-8 crashed `--export`.
4. A number like `1e400` in the stats file crashed `--stats` (`OverflowError`).
5. `--stats-file` pointing at a **folder** renamed the user's folder to
   `mydir.corrupt`, because it was treated as a corrupt stats file.
6. A card whose answer is "exit" could never be answered.
7. Two cards with the same front ("bank" / "bank") shared their saved misses.
8. Test `assert len([a, b]) == 2` was always true.
9. The colour test passed even if green and red were swapped.
Smaller notes: blank Enter counted as wrong, BOM files were rejected, and the
docstring of `main()` promised exit code 130 for Ctrl+C when it really
returns 0 after showing the summary.

**Changes Made:**
- Loader rejects text that cannot be encoded ("invalid characters in front").
- `read_json` turns `RecursionError` into "nested too deeply"; reads with
  `utf-8-sig` so BOM files load.
- CSV export uses `errors="backslashreplace"`; `write_json` turns encoding
  errors into a friendly `FileHandlerError`.
- `OverflowError` added to the skipped-entry errors.
- `record_session` refuses a path that is not a regular file — it never
  renames a folder.
- If the card's answer is "exit", typing it answers the card; Ctrl+C still
  quits.
- Saved misses use `Flashcard.key` (front + back) instead of the front.
- Blank answers are asked again instead of scored.
- Fixed both weak tests; corrected the `main()` docstring and README.
- Added one test per bug (99 → 109 tests).

**Reasoning:** Every one of 1–5 broke the spec's "never a traceback" rule or
could damage user files; #5 was the most serious because it moved a folder the
user owns. #6 and #7 were behaviour the README/docstring promised but the code
did not deliver.

**Outcome:** I re-ran the reviewer's exact commands: every one now gives a
one-line message or works. 109 tests pass, coverage 99%, black, isort, flake8
and mypy clean.

**Lessons Learned:** High coverage says which lines ran, not whether the
behaviour is right; a second reviewer finds different things.

---

### 2026-12-22 - Playing the game myself: should a wrong answer reveal the right one?

**Context:** After the build I played a full adaptive game on
`data/python_basics.json` to check it myself. The game felt fine, but I noticed
that after a wrong answer it prints the right answer, and I asked whether it
should work that way.

**AI Tool Used:** Claude Code

**Prompt/Request:** "siento que el juego está bien, no se siente raro ni nada.
Solo que cuando fallamos en una respuesta te dice la correcta, ¿eso debe de ir
así?" (the game feels fine; but when we fail it tells you the right answer —
is that how it should be?)

**AI Response:** The agent explained that the spec only requires immediate
correct/incorrect feedback; showing the answer was its own design choice. It
helps you learn, like turning a real flashcard over, but in adaptive mode the
missed card comes back soon, so you might get it right only because you just
saw it. It offered three options: keep it, add an opt-in `--no-reveal` flag, or
never show the answer, and recommended the flag.

**Changes Made:** I chose the `--no-reveal` flag. `ConsoleUI` got a
`reveal_answers` option; with `--no-reveal`, a wrong answer prints only
"Incorrect.". Showing the answer stays the default. Added
`test_no_reveal_hides_the_right_answer` and the flag to the `--help` test, and
documented it in the README.

**Reasoning:** Both behaviours are useful: revealing is better while learning a
deck, hiding is better for testing yourself, especially in adaptive mode. A
flag keeps the default the spec expects and lets each user choose.

**Outcome:** 110 tests pass, coverage 99%, linters clean.

**Lessons Learned:** Playing the app as a user found a design question that no
test or code review raised, because nothing was "broken". Some decisions are
about how people learn, not about correctness, and they are mine to make.

---

## Summary Statistics

- **Total AI interactions:** about 15 messages from me to the agent, plus one independent review agent; 7 log entries
- **Lines of AI-generated code used:** about 1,600 lines of application code and 1,200 lines of tests (all generated by the agent, then changed after review)
- **Lines of AI-generated code modified after review:** about 150 lines after the independent review (7 bug fixes, 2 rewritten tests, 10 new tests)
- **Most helpful AI interaction:** the independent review, because it ran the app with strange inputs and proved each problem with a command
- **Most challenging AI interaction:** deciding the adaptive mode rules, because the spec left them open
- **Biggest lesson learned:** tests that cannot fail give false confidence; green tests and high coverage are not proof that the code is right
