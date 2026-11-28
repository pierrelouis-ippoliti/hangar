"""
The seed set: the questions a seed run answers, checked before any is asked.
"""

from collections.abc import Collection
from pathlib import Path

from hangar.core.errors import HangarError
from hangar.core.questions import QuestionRecord, check_questions, read_questions


class SeedQuestionsError(HangarError):
    """A seed questions file that is missing, or isn't a complete, valid set."""


def load_seed_questions(
    path: Path, document_ids: Collection[str]
) -> list[QuestionRecord]:
    """
    Read the seed questions, refusing a set that isn't complete and valid.

    The whole set is checked as ``check_questions`` checks it, the target
    mix included, so a seed run never answers a set still being written.

    Args:
        path: The questions file, such as ``eval/seed/questions.jsonl``.
        document_ids: The IDs of the documents in the snapshot.

    Returns:
        The questions, in file order.

    Raises:
        SeedQuestionsError: If the file is missing, or has any problem.
            The message lists every problem, each starting with its
            question ID and line, such as ``q-0003 (line 3):
            evidence[0].grade: ...``.
    """
    if not path.is_file():
        raise SeedQuestionsError(
            f"{path} is missing; the seed questions are written by hand (#30)"
        )

    text = path.read_text(encoding="utf-8")
    problems = check_questions(text, document_ids)

    if problems:
        listed = "\n".join(f"  {problem}" for problem in problems)
        raise SeedQuestionsError(f"{path} is not a complete, valid seed set:\n{listed}")

    questions, _ = read_questions(text)

    return questions
