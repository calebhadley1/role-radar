"""What happened in one full run, and how to say so in a line."""

from dataclasses import dataclass

from role_radar.models.summaries import EvaluateSummary, IngestSummary, NotifySummary

# Enough to act on. The log has the rest.
MAX_BOARDS_NAMED = 10


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


@dataclass(frozen=True)
class RunSummary:
    """Each stage's summary, or None for a stage that crashed."""

    ingest: IngestSummary | None
    evaluate: EvaluateSummary | None
    notify: NotifySummary | None

    @property
    def problems(self) -> list[str]:
        problems = []
        if self.ingest is None:
            problems.append("ingest crashed")
        elif self.ingest.failed:
            named = ", ".join(self.ingest.failed_boards[:MAX_BOARDS_NAMED])
            more = self.ingest.failed - MAX_BOARDS_NAMED
            rest = f" and {more} more" if more > 0 else ""
            problems.append(f"{_count(self.ingest.failed, 'board')} had problems ({named}{rest})")
        if self.evaluate is None:
            problems.append("evaluate crashed")
        elif self.evaluate.failed:
            problems.append(
                f"{_count(self.evaluate.failed, 'evaluation')} failed, "
                f"{self.evaluate.not_tried} not tried"
            )
        if self.notify is None:
            problems.append("notify crashed")
        elif self.notify.failed:
            problems.append(
                f"{_count(self.notify.failed, 'match message')} failed, "
                f"{self.notify.not_tried} not tried"
            )
        return problems

    def describe(self) -> str:
        done = []
        if self.ingest:
            done.append(_count(self.ingest.new, "new job"))
        if self.evaluate:
            done.append(f"{self.evaluate.evaluated} evaluated")
        if self.notify:
            done.append(f"{self.notify.sent} sent")
        text = f"Run finished: {', '.join(done) or 'nothing done'}."
        if self.problems:
            text += f" Problems: {'; '.join(self.problems)}."
        return text
