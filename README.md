# Flashcard Quizzer

A command-line app that loads flashcards from a JSON file and quizzes you in
sequential, random or adaptive order, with coloured feedback, a summary table
at the end, and statistics saved between sessions.

Built for the Udacity project "The Flashcard Quizzer" by directing an AI coding
agent (Claude Code) and reviewing what it produced. See
[`docs/ai_edit_log.md`](docs/ai_edit_log.md) for the prompts and review decisions.

## Features

* **Two deck formats**: a JSON array of `{"front", "back"}` cards, or an object
  `{"cards": [...]}`.
* **Friendly errors**: a missing file, malformed JSON, a folder instead of a
  file, a non-UTF-8 file or a card without `front`/`back` prints one clear line
  (with the card number or JSON line), never a traceback.
* **Three quiz modes** (Strategy pattern):
  * `sequential`: every card once, in file order
  * `random`: every card once, shuffled (`--seed` makes it repeatable)
  * `adaptive`: cards you miss come back until you answer them correctly, the
    most-missed first; cards you missed in earlier sessions are asked first.
* **Coloured feedback**: green for correct, red for incorrect (with the right
  answer). Answers are compared ignoring case and extra spaces. Colours turn off
  automatically when output is not a terminal, with `NO_COLOR`, or with `--no-color`.
* **Summary table**: total questions, correct, incorrect, accuracy % and the
  missed terms.
* **Quit at any time**: type `exit`, press Ctrl+C or Ctrl+D. You still get the
  summary of the answers given so far. Pressing Enter on an empty line does not
  count as a wrong answer; the card is asked again.

### Extra features

* **Saved statistics** (`--stats`): every session is saved to
  `~/.flashcard_quizzer/stats.json`. `--stats` shows the history and overall
  accuracy; `--stats -f deck.json` shows one deck only. A corrupt stats file is
  set aside as `stats.json.corrupt`, not lost. Use `--stats-file` or the
  `FLASHCARD_QUIZZER_STATS` environment variable to store it elsewhere, and
  `--no-save` to skip saving.
* **Adaptive memory across sessions**: adaptive mode reads the saved misses and
  asks your weakest cards first.
* **CSV export** (`--export results.csv`): one row per answer, ready for Excel
  or Google Sheets (formula-like text is neutralised against CSV injection).
* **Question limit** (`-n/--limit N`): works with every mode (Decorator pattern).
* **Test-yourself mode** (`--no-reveal`): after a wrong answer, only "Incorrect."
  is shown, so you cannot just retype the answer when the card comes back.
* **Logging** (`--log-file quiz.log`, `-v` for debug detail).

## Requirements

* Python 3.10 or newer
* No third-party packages are needed to run the app. The packages in
  `requirements.txt` are development tools (tests, formatting, linting).

## Installation

```bash
git clone <your-repo-url> flashcard-quizzer
cd flashcard-quizzer
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
python -m pip install -r requirements.txt
```

## Usage

```bash
python main.py --help
python main.py -f data/glossary.json                      # sequential (default)
python main.py --mode random --file data/glossary.json --seed 7
python main.py -m adaptive -f data/python_basics.json
python main.py -m adaptive -f data/ai_concepts.json -n 5
python main.py -f data/glossary.json --export results.csv
python main.py -m adaptive -f data/ai_concepts.json --no-reveal
python main.py --stats
python main.py --stats -f data/python_basics.json
```

| Option | Meaning |
| --- | --- |
| `-f, --file PATH` | JSON deck to quiz on (required unless `--stats`) |
| `-m, --mode MODE` | `sequential` (default), `random` or `adaptive` |
| `--stats` | Show saved statistics and exit |
| `-n, --limit N` | Ask at most N questions |
| `--seed N` | Seed for random mode |
| `--no-reveal` | Do not show the right answer after a wrong one |
| `--export CSV` | Save every answer to a CSV file |
| `--stats-file PATH` | Where statistics are stored |
| `--no-save` | Do not save this session |
| `--no-color` | Plain output without colours |
| `--log-file PATH` | Write a log file |
| `-v, --verbose` | Debug detail in the log file |
| `--version` | Show the version |

Exit codes: `0` success (also after quitting a quiz with `exit`, Ctrl+C or
Ctrl+D), `1` the deck or log file could not be used, `2` invalid command-line
options, `130` Ctrl+C outside a question.

### Example session

```text
$ python main.py -m adaptive -f data/glossary.json -n 3
Flashcard Quizzer
Deck: glossary.json (10 cards) | Mode: adaptive
Type your answer and press Enter. Type "exit" or press Ctrl+C to stop.

Q1: API
> application programming interface
Correct!

Q2: CDN
> content network
Incorrect. The answer is: Content Delivery Network

Q3: CPU
> exit
Exiting the quiz. Here is how you did so far.

+-----------------+-------+
| Session summary |       |
+-----------------+-------+
| Total questions | 2     |
| Correct         | 1     |
| Incorrect       | 1     |
| Accuracy        | 50.0% |
| Missed terms    | CDN   |
+-----------------+-------+
```

## Writing your own deck

Create a `.json` file in `data/` in either format:

```json
{"cards": [{"front": "Which pattern wraps an object to add behaviour?", "back": "Decorator"}]}
```

Every card needs a non-empty `front` and `back`. Extra keys are ignored.

If a card's answer is literally `exit`, typing it answers that card (use
Ctrl+C to quit on that card). Files saved with a UTF-8 BOM are accepted.

## Project structure

```text
main.py                 argparse, wiring and exit codes
data_loader.py          Flashcard dataclass, deck loading and validation
quiz_engine.py          QuizMode strategies, factory, LimitedMode, session, quiz loop
ui.py                   console interface, colours, summary and history tables
stats.py                StatsRepository: statistics saved between sessions
exporter.py             CSV export
utils/file_handler.py   JSON read/write with friendly errors (atomic writes)
data/                   decks (glossary, python_basics, ai_concepts)
tests/                  pytest suite
docs/                   architecture, AI interaction log, report
```

The architecture diagram is in [`docs/architecture.md`](docs/architecture.md).

## Design patterns

* **Strategy**: `QuizMode` (abstract) with `SequentialMode`, `RandomMode` and
  `AdaptiveMode`; the quiz loop never checks which mode it runs.
* **Factory**: `create_quiz_mode(name, cards, ...)` builds the mode from the
  `--mode` name through a registry.
* **Decorator**: `LimitedMode` wraps any mode to add `--limit`.
* **Repository**: `StatsRepository` hides how statistics are stored.

## Quality checks

```bash
python -m pytest tests/
python -m pytest --cov=. --cov-report=html   # report in htmlcov/index.html
python -m black --check .
python -m isort --check-only .
python -m flake8 .
python -m mypy .
```

A text copy of the latest coverage report is kept in
[`docs/coverage.txt`](docs/coverage.txt).
