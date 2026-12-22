# Architecture

The app is split into small modules, each with one job. Arrows mean "uses".

```mermaid
flowchart TD
    main["main.py<br/>argparse, wiring, exit codes"]
    loader["data_loader.py<br/>Flashcard, load + validate decks"]
    fh["utils/file_handler.py<br/>read/write JSON, friendly errors"]
    engine["quiz_engine.py<br/>QuizMode strategies, factory,<br/>LimitedMode, QuizSession, run_quiz"]
    ui["ui.py<br/>ConsoleUI, colours, tables"]
    stats["stats.py<br/>StatsRepository (JSON history)"]
    exporter["exporter.py<br/>CSV export"]
    decks[("data/*.json")]
    statsfile[("~/.flashcard_quizzer/stats.json")]

    main --> loader --> fh --> decks
    main --> engine
    main --> ui
    main --> stats --> fh --> statsfile
    main --> exporter
    engine -. "talks to the user only through<br/>the QuizUI protocol" .-> ui
```

## Quiz modes (Strategy + Factory + Decorator)

```mermaid
classDiagram
    class QuizMode {
        <<abstract>>
        +next_card() Flashcard | None
        +record_result(card, correct)
    }
    class SequentialMode
    class RandomMode {
        -rng: Random
    }
    class AdaptiveMode {
        -to_review: dict
        -max_questions: int
    }
    class LimitedMode {
        -inner: QuizMode
        -limit: int
    }
    QuizMode <|-- SequentialMode
    QuizMode <|-- RandomMode
    QuizMode <|-- AdaptiveMode
    QuizMode <|-- LimitedMode
    LimitedMode o-- QuizMode : wraps
    class create_quiz_mode {
        <<factory>>
        MODE_REGISTRY
    }
    create_quiz_mode ..> QuizMode : builds
    QuizSession --> QuizMode : asks for next card
```

## One quiz, step by step

1. `main.py` parses the flags and loads the deck with `load_flashcards()`.
   Any problem becomes a `FlashcardLoadError`, printed as one line (exit code 1).
2. `create_quiz_mode()` picks the strategy by name. In adaptive mode it also
   receives the misses saved by `StatsRepository` from earlier sessions.
   `--limit` wraps the strategy in `LimitedMode`.
3. `run_quiz()` asks `QuizSession` for the next card, shows it through the UI,
   checks the answer and tells the strategy the result. `exit`, Ctrl+C and
   Ctrl+D stop the loop.
4. The summary table is printed, the session is saved to the statistics file
   (unless `--no-save`), and the answers are exported if `--export` was given.

## Why this split

* `quiz_engine.py` never prints or reads input, so every mode can be tested
  without a terminal.
* `ui.py` takes its input function and output stream as parameters, so the
  integration tests drive the whole app with scripted answers.
* Only `utils/file_handler.py` touches the disk for JSON, so error messages for
  missing, unreadable or malformed files are written once.
