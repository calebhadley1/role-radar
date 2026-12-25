"""What each stage did in one run."""

from dataclasses import dataclass


@dataclass(frozen=True)
class IngestSummary:
    """How many boards were tried, how many jobs were new, and which boards had any failure."""

    boards: int
    new: int
    failed_boards: tuple[str, ...]

    @property
    def failed(self) -> int:
        return len(self.failed_boards)


@dataclass(frozen=True)
class EvaluateSummary:
    """What happened to the jobs selected for judging. Some are not tried if the stage gives up."""

    evaluated: int
    matched: int
    failed: int
    not_tried: int


@dataclass(frozen=True)
class NotifySummary:
    """What happened to the matches waiting to be announced in one run."""

    sent: int
    failed: int
    not_tried: int
    too_old: int
