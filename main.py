"""Entry point for the Flashcard Quizzer command-line app.

Examples::

    python main.py --help
    python main.py -f data/glossary.json
    python main.py -m adaptive -f data/python_basics.json
    python main.py --stats
"""

from __future__ import annotations

import argparse
import logging
import random
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

from data_loader import FlashcardLoadError, load_flashcards
from exporter import export_results_csv
from quiz_engine import (
    AdaptiveMode,
    LimitedMode,
    QuizMode,
    QuizSession,
    available_modes,
    create_quiz_mode,
    run_quiz,
)
from stats import StatsRepository, default_stats_path
from ui import ConsoleUI, format_history
from utils.file_handler import FileHandlerError

__version__ = "1.0.0"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INTERRUPTED = 130

logger = logging.getLogger("flashcard_quizzer")


def positive_int(text: str) -> int:
    """Parse a command-line value that must be a whole number of at least 1.

    Args:
        text: The raw argument.

    Returns:
        The parsed number.

    Raises:
        argparse.ArgumentTypeError: If ``text`` is not a positive integer.
    """
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser; ``--help`` lists every option.

    Returns:
        The configured parser.
    """
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Quiz yourself with flashcards loaded from a JSON file.",
        epilog=(
            'Type "exit" or press Ctrl+C during a quiz to stop early. '
            "Example: python main.py -m adaptive -f data/python_basics.json"
        ),
    )
    parser.add_argument(
        "-f",
        "--file",
        metavar="PATH",
        help="JSON deck to quiz on (required unless --stats is used)",
    )
    parser.add_argument(
        "-m",
        "--mode",
        choices=available_modes(),
        default="sequential",
        type=str.lower,
        help="question order: sequential (file order), random (shuffled) or "
        "adaptive (repeats the cards you miss). Default: %(default)s",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="show saved statistics from earlier sessions and exit "
        "(only for the deck given with -f, if any)",
    )
    parser.add_argument(
        "-n",
        "--limit",
        type=positive_int,
        metavar="N",
        help="ask at most N questions",
    )
    parser.add_argument(
        "--seed",
        type=int,
        help="seed for random mode, to repeat the same order",
    )
    parser.add_argument(
        "--export",
        metavar="CSV",
        help="save every answer of this session to a CSV file",
    )
    parser.add_argument(
        "--stats-file",
        metavar="PATH",
        help=f"where statistics are stored (default: {default_stats_path()})",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="do not save this session's statistics",
    )
    parser.add_argument(
        "--no-reveal",
        action="store_true",
        help="do not show the right answer after a wrong one (test yourself)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable coloured output",
    )
    parser.add_argument(
        "--log-file",
        metavar="PATH",
        help="write a detailed log to this file",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="include debug details in the log file",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def configure_logging(log_file: str | None, verbose: bool) -> None:
    """Send warnings to stderr and, optionally, a full log to a file.

    Args:
        log_file: File for the detailed log, or ``None`` for no file.
        verbose: Log DEBUG messages to the file instead of INFO.

    Raises:
        OSError: If the log file cannot be opened.
    """
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.WARNING)
    console.setFormatter(logging.Formatter("Warning: %(message)s"))
    handlers: list[logging.Handler] = [console]
    if log_file:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        handlers.append(file_handler)
    logging.basicConfig(level=logging.DEBUG, handlers=handlers, force=True)


def show_stats(repository: StatsRepository, deck: str | None, output: TextIO) -> int:
    """Print the saved session history.

    Args:
        repository: Where statistics are stored.
        deck: Only show this deck's sessions, if given.
        output: Stream to print to.

    Returns:
        The process exit code.
    """
    entries = repository.get_sessions(deck)
    print(format_history(entries), file=output)
    return EXIT_OK


def play(
    args: argparse.Namespace,
    repository: StatsRepository,
    ui: ConsoleUI,
    error_stream: TextIO,
) -> int:
    """Load the deck, run the quiz, then save and export the results.

    Args:
        args: Parsed command-line options; ``args.file`` must be set.
        repository: Where statistics are stored.
        ui: The console interface.
        error_stream: Stream for error messages.

    Returns:
        The process exit code.
    """
    deck_path: str = args.file
    try:
        cards = load_flashcards(deck_path)
    except FlashcardLoadError as exc:
        print(f"Error: {exc}", file=error_stream)
        return EXIT_ERROR
    logger.info("Loaded %d cards from %s", len(cards), deck_path)

    prior_misses = (
        repository.get_card_misses(deck_path) if args.mode == AdaptiveMode.name else {}
    )
    rng = random.Random(args.seed) if args.seed is not None else None
    mode: QuizMode = create_quiz_mode(
        args.mode, cards, rng=rng, prior_misses=prior_misses
    )
    if args.limit:
        mode = LimitedMode(mode, args.limit)

    session = QuizSession(mode)
    ui.show_welcome(Path(deck_path).name, len(cards), args.mode)
    summary = run_quiz(session, ui)
    ui.show_summary(summary)

    if summary.total and not args.no_save:
        try:
            repository.record_session(
                deck_path,
                args.mode,
                summary.total,
                summary.correct,
                summary.missed_terms,
                session.miss_counts(),
                interrupted=summary.interrupted,
            )
        except FileHandlerError as exc:
            ui.show_warning(f"Statistics were not saved: {exc}")

    if args.export:
        try:
            written = export_results_csv(args.export, session.records)
            ui.show_message(f"Answers exported to {written}")
        except FileHandlerError as exc:
            ui.show_warning(f"Export failed: {exc}")
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    input_func: Callable[[str], str] = input,
    output: TextIO | None = None,
    error_stream: TextIO | None = None,
) -> int:
    """Run the command-line app.

    The input and output parameters exist so tests can run the whole app
    without a terminal.

    Args:
        argv: Arguments without the program name; defaults to ``sys.argv``.
        input_func: Function used to read answers.
        output: Stream for normal output; defaults to ``sys.stdout``.
        error_stream: Stream for errors; defaults to ``sys.stderr``.

    Returns:
        The process exit code: 0 on success (including quitting a quiz with
        "exit", Ctrl+C or Ctrl+D, which still shows the summary), 1 if the
        deck or log file cannot be used, 130 for Ctrl+C outside a question.
    """
    out = output if output is not None else sys.stdout
    err = error_stream if error_stream is not None else sys.stderr
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        configure_logging(args.log_file, args.verbose)
    except OSError as exc:
        print(f"Error: cannot open log file {args.log_file}: {exc}", file=err)
        return EXIT_ERROR

    repository = StatsRepository(args.stats_file)
    try:
        if args.stats:
            return show_stats(repository, args.file, out)
        if not args.file:
            parser.error("the -f/--file option is required (or use --stats)")
        ui = ConsoleUI(
            input_func=input_func,
            output=out,
            use_color=False if args.no_color else None,
            reveal_answers=not args.no_reveal,
        )
        return play(args, repository, ui, err)
    except KeyboardInterrupt:
        print("\nInterrupted. Goodbye!", file=err)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
