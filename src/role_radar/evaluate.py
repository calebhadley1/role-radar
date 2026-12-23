"""Judge stored jobs against the owner's criteria."""

from role_radar.claude import ClaudeJudge
from role_radar.criteria import Criteria, recent, title_matches
from role_radar.failures import FailureGuard
from role_radar.storage import Store
from role_radar.text import printable


class Evaluator:
    def __init__(self, store: Store, judge: ClaudeJudge, criteria: Criteria) -> None:
        self._store = store
        self._judge = judge
        self._criteria = criteria

    def run(self, limit: int | None = None) -> int:
        """Judge open jobs that pass the title and age filters and have no verdict.

        A job is judged again only if its posting changes. New criteria, a new model or new
        instructions leave saved verdicts alone. Each verdict is saved as it arrives. Returns
        the number of jobs that failed.
        """
        pending = self._store.unevaluated_jobs()
        titled = [job for job in pending if title_matches(job.title, self._criteria.titles)]
        jobs = recent(titled, self._criteria.max_posting_age_days)
        undated = sum(job.posted_at is None for job in titled)
        selected = jobs[:limit]
        print(
            f"{len(selected)} to evaluate, {len(pending) - len(titled)} skipped by title, "
            f"{len(titled) - len(jobs)} skipped as too old, "
            f"{len(jobs) - len(selected)} left for later, {undated} without a posting date"
        )

        evaluated = matches = 0
        guard = FailureGuard()
        for job in selected:
            with guard.attempt(job.label):
                verdict = self._judge.judge(job)
                self._store.save_evaluation(
                    job, self._judge.model, verdict.match, verdict.score, verdict.reason
                )
                evaluated += 1
                if verdict.match:
                    matches += 1
                    print(
                        f"MATCH {verdict.score}: {printable(job.title)} "
                        f"({printable(job.company)}) {printable(job.url)}\n"
                        f"  {printable(verdict.reason)}"
                    )
            if guard.stopped:
                break
        print(f"{evaluated} evaluated, {matches} matched, {guard.failures} failed")
        return guard.failures
