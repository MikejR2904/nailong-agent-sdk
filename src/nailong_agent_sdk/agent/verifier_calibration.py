# Copyright (c) 2026 David Michael Indraputra

"""A signed record of how far a verifier can be trusted, and a gate that refuses one without it.

A verdict from a gate is worth what the gate is worth. The record says, from labelled items: how
well the people who labelled them agreed (so whether the reference is usable at all), how often
the verifier accepted what a person judged a failure, rejected what a person judged a success, or
declined to decide, how stable it is when run again, and how well its scores are calibrated. It
carries the digest of the verifier it describes, so a changed verifier needs a new record. The
host sets the standard in ``CalibrationRequirements``; nothing is assumed. ``CalibratedGate``
turns a verifier that does not meet it into an ``unknown`` verdict, which is never accepted.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..foundations.agreement import (
    accept_threshold,
    alpha_interval,
    brier_score,
    cohen_kappa,
    dawid_skene,
    error_correlation,
    expected_calibration_error,
    krippendorff_alpha,
    mean_pairwise,
    modal_share,
)
from ..foundations.atomic_io import replace_atomic, unique_temporary_path
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash, canonical_json
from ..foundations.jcs import jcs_bytes
from ..foundations.proportions import wilson_interval
from ..observability.signers import CheckpointSigner
from .verification import (
    VerificationContext,
    VerificationDecision,
    VerificationGate,
    VerificationReturn,
    normalize_verification_return,
)

CALIBRATION_SCHEMA_VERSION = "agent-sdk-verifier-calibration-v1"
CALIBRATION_EVIDENCE_KEY = "calibration"
_SHA256 = r"^[0-9a-f]{64}$"

type Verdict = Literal["pass", "fail", "unknown"]
VERDICTS: tuple[Verdict, ...] = ("pass", "fail", "unknown")


class GoldItem(StrictModel):
    """One item labelled by people: each rater's label, the adjudicated label if there is one, and
    the stratum it was drawn from."""

    item_id: str = Field(min_length=1)
    labels: dict[str, Verdict] = Field(min_length=1)
    adjudicated: Verdict | None = None
    stratum: str | None = None

    @property
    def truth(self) -> Verdict | None:
        if self.adjudicated is not None:
            return self.adjudicated
        values = set(self.labels.values())
        return next(iter(values)) if len(values) == 1 else None


class VerifierOutcome(StrictModel):
    """What the verifier said about one item on one run, and its score of passing if it has one."""

    item_id: str = Field(min_length=1)
    verdict: Verdict
    score: float | None = Field(default=None, ge=0, le=1)
    run: int = Field(default=0, ge=0)


class CalibrationRequirements(StrictModel):
    """The standard a verifier must meet; every bound is the host's choice.

    Bounds on alpha are on the lower end of its bootstrap interval, and bounds on rates are on the
    upper end of the Wilson interval, so a small sample cannot pass by luck.
    """

    min_items: int = Field(ge=1)
    min_raters: int = Field(ge=2)
    min_fail_items: int = Field(ge=1)
    min_alpha_lower: float = Field(ge=-1, le=1)
    max_false_accept_upper: float = Field(gt=0, le=1)
    max_false_reject_upper: float = Field(gt=0, le=1)
    max_unknown_rate: float = Field(ge=0, le=1)
    min_retest_alpha: float | None = Field(default=None, ge=-1, le=1)
    max_age_days: float | None = Field(default=None, gt=0)


class RateEstimate(StrictModel):
    count: int = Field(ge=0)
    trials: int = Field(ge=0)
    rate: float
    low: float
    high: float

    @staticmethod
    def of(count: int, trials: int) -> RateEstimate:
        low, high = wilson_interval(count, trials)
        return RateEstimate(
            count=count,
            trials=trials,
            rate=count / trials if trials else 0.0,
            low=low,
            high=high,
        )


class AgreementReport(StrictModel):
    """How well the people who labelled the items agreed with each other."""

    alpha: float | None = None
    alpha_low: float | None = None
    alpha_high: float | None = None
    mean_ac1: float | None = None
    mean_kappa: float | None = None
    modal_label_share: float | None = None
    adjudicated_fraction: float = Field(ge=0, le=1)


class PanelEstimate(StrictModel):
    false_accept: float
    false_reject: float
    unknown_rate: float


class PanelReport(StrictModel):
    """Several verifiers fitted together with the Dawid-Skene model, anchored on the gold labels."""

    verifiers: dict[str, PanelEstimate]
    prior_pass: float
    pairwise_kappa: dict[str, float | None] = Field(default_factory=dict)
    error_correlation: dict[str, float | None] = Field(default_factory=dict)
    correlated_pairs: list[str] = Field(default_factory=list)
    weakly_identified: bool
    converged: bool
    iterations: int = Field(ge=1)


class VerifierCalibration(StrictModel):
    schema_version: str = CALIBRATION_SCHEMA_VERSION
    verifier_id: str = Field(min_length=1)
    subject_sha256: str = Field(pattern=_SHA256)
    gold_set_sha256: str = Field(pattern=_SHA256)
    calibrated_at_utc: str
    items: int = Field(ge=0)
    raters: int = Field(ge=0)
    resolved_items: int = Field(ge=0)
    unresolved_items: int = Field(ge=0)
    excluded_unknown_truth: int = Field(ge=0)
    missing_outcomes: int = Field(ge=0)
    agreement: AgreementReport
    confusion: dict[str, dict[str, int]] = Field(default_factory=dict)
    false_accept: RateEstimate
    false_reject: RateEstimate
    unknown_rate: RateEstimate
    retest_alpha: float | None = None
    brier: float | None = None
    ece: float | None = None
    accept_threshold: float | None = None
    panel: PanelReport | None = None
    signer_id: str | None = None
    signature: str | None = None

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json", exclude={"signature"}))

    def signed_message(self) -> bytes:
        return jcs_bytes(self.model_dump(mode="json", exclude={"signature"}))

    def signed_by(self, signer: CheckpointSigner) -> VerifierCalibration:
        named = self.model_copy(update={"signer_id": signer.signer_id, "signature": None})
        return named.model_copy(update={"signature": signer.sign(named.signed_message())})


def calibrate_verifier(
    verifier_id: str,
    subject_sha256: str,
    gold: Sequence[GoldItem],
    outcomes: Sequence[VerifierOutcome],
    *,
    now: datetime | None = None,
    resamples: int = 1000,
    seed: int = 0,
    bins: int = 10,
    max_false_accept: float | None = None,
    panel: PanelReport | None = None,
) -> VerifierCalibration:
    """Build the record from the gold labels and what the verifier said about the same items.

    The first run of each item gives the rates; further runs give the test-retest agreement.
    ``max_false_accept`` also picks the lowest score that keeps accepted items within it.
    """

    by_item = _items(gold)
    stated = _first_runs(outcomes, by_item)
    raters = sorted({rater for item in gold for rater in item.labels})
    units = [[item.labels.get(rater) for rater in raters] for item in gold]
    interval = alpha_interval(units, resamples=resamples, seed=seed)
    truths = {item.item_id: item.truth for item in gold}
    counts = _confusion(truths, stated)
    fail_row, pass_row = counts["fail"], counts["pass"]
    fail_total, pass_total = sum(fail_row.values()), sum(pass_row.values())
    resolved = fail_total + pass_total
    scored = [
        (outcome.score, truths[item] == "pass")
        for item, outcome in stated.items()
        if outcome.score is not None and truths[item] in {"pass", "fail"}
    ]
    scores, passed = [s for s, _ in scored], [p for _, p in scored]
    return VerifierCalibration(
        verifier_id=verifier_id,
        subject_sha256=subject_sha256,
        gold_set_sha256=canonical_hash(
            [item.model_dump(mode="json") for item in sorted(gold, key=lambda i: i.item_id)]
        ),
        calibrated_at_utc=(now or datetime.now(UTC)).isoformat(),
        items=len(gold),
        raters=len(raters),
        resolved_items=resolved,
        unresolved_items=sum(truth is None for truth in truths.values()),
        excluded_unknown_truth=sum(truth == "unknown" for truth in truths.values()),
        missing_outcomes=sum(
            1 for item, truth in truths.items() if item not in stated and truth in {"pass", "fail"}
        ),
        agreement=_agreement(gold, raters, units, interval),
        confusion={truth: dict(row) for truth, row in counts.items()},
        false_accept=RateEstimate.of(fail_row["pass"], fail_total),
        false_reject=RateEstimate.of(pass_row["fail"], pass_total),
        unknown_rate=RateEstimate.of(fail_row["unknown"] + pass_row["unknown"], resolved),
        retest_alpha=_retest(outcomes),
        brier=brier_score(scores, passed),
        ece=expected_calibration_error(scores, passed, bins),
        accept_threshold=(
            accept_threshold(scores, passed, max_false_accept=max_false_accept)
            if max_false_accept is not None and scores
            else None
        ),
        panel=panel,
    )


def fit_panel(
    gold: Sequence[GoldItem],
    verdicts: Mapping[str, Sequence[VerifierOutcome]],
    *,
    dependence_threshold: float = 0.5,
) -> PanelReport:
    """Fit several verifiers together, anchored on the items people labelled.

    A verifier that answers ``unknown`` abstains on that item. Fewer than three verifiers are
    flagged as weakly identified, and pairs whose errors move together are listed, because the
    model assumes they do not.
    """

    if not verdicts:
        raise ValueError("fit_panel needs at least one verifier.")
    by_item = _items(gold)
    truths = {item.item_id: item.truth for item in gold}
    stated = {name: _first_runs(runs, by_item) for name, runs in verdicts.items()}
    votes: dict[str, dict[str, str]] = {}
    for name, runs in stated.items():
        for item, outcome in runs.items():
            if outcome.verdict != "unknown":
                votes.setdefault(item, {})[name] = outcome.verdict
    anchors = {item: truth for item, truth in truths.items() if truth in {"pass", "fail"}}
    fitted = dawid_skene(
        votes,
        ("pass", "fail"),
        anchors={item: str(anchors[item]) for item in anchors if item in votes},
    )
    estimates: dict[str, PanelEstimate] = {}
    for name, runs in stated.items():
        matrix = fitted.confusion.get(name)
        resolved = [item for item in runs if truths.get(item) in {"pass", "fail"}]
        estimates[name] = PanelEstimate(
            false_accept=matrix["fail"]["pass"] if matrix else 0.0,
            false_reject=matrix["pass"]["fail"] if matrix else 0.0,
            unknown_rate=(
                sum(runs[item].verdict == "unknown" for item in resolved) / len(resolved)
                if resolved
                else 0.0
            ),
        )
    names = sorted(stated)
    kappas: dict[str, float | None] = {}
    correlations: dict[str, float | None] = {}
    correlated: list[str] = []
    for position, left in enumerate(names):
        for right in names[position + 1 :]:
            shared = sorted(set(stated[left]) & set(stated[right]))
            key = f"{left}|{right}"
            kappas[key] = cohen_kappa(
                [stated[left][i].verdict for i in shared],
                [stated[right][i].verdict for i in shared],
            )
            known = [i for i in shared if truths.get(i) in {"pass", "fail"}]
            correlations[key] = error_correlation(
                [stated[left][i].verdict != truths[i] for i in known],
                [stated[right][i].verdict != truths[i] for i in known],
            )
            value = correlations[key]
            if value is not None and value > dependence_threshold:
                correlated.append(key)
    return PanelReport(
        verifiers=estimates,
        prior_pass=fitted.priors["pass"],
        pairwise_kappa=kappas,
        error_correlation=correlations,
        correlated_pairs=correlated,
        weakly_identified=len(names) < 3,
        converged=fitted.converged,
        iterations=fitted.iterations,
    )


def calibration_problems(
    record: VerifierCalibration | None,
    requirements: CalibrationRequirements,
    *,
    verifier_id: str,
    subject_sha256: str,
    at: datetime | None = None,
) -> list[str]:
    """Why a record does not meet the standard, each naming the field and the numbers."""

    if record is None:
        return [f'no calibration record exists for verifier "{verifier_id}"']
    found: list[str] = []
    if record.verifier_id != verifier_id:
        found.append(f'the record is for verifier "{record.verifier_id}", not "{verifier_id}"')
    if record.subject_sha256 != subject_sha256:
        found.append(
            f"the verifier changed since it was calibrated: it is {subject_sha256[:12]} and the "
            f"record describes {record.subject_sha256[:12]}"
        )
    if record.items < requirements.min_items:
        found.append(f"{record.items} labelled items, at least {requirements.min_items} needed")
    if record.raters < requirements.min_raters:
        found.append(f"{record.raters} raters, at least {requirements.min_raters} needed")
    low = record.agreement.alpha_low
    if low is None or low < requirements.min_alpha_lower:
        shown = "undefined" if low is None else f"{low:.3f}"
        found.append(
            f"the lower bound of the raters' agreement (alpha) is {shown}, "
            f"at least {requirements.min_alpha_lower} needed"
        )
    failures = record.false_accept.trials
    if failures < requirements.min_fail_items:
        found.append(
            f"{failures} items judged failures, at least {requirements.min_fail_items} needed "
            "to bound false accepts"
        )
    if record.false_accept.high > requirements.max_false_accept_upper:
        found.append(
            f"false accepts: {record.false_accept.count} of {failures}, upper bound "
            f"{record.false_accept.high:.3f}, at most {requirements.max_false_accept_upper} allowed"
        )
    if record.false_reject.high > requirements.max_false_reject_upper:
        found.append(
            f"false rejects: {record.false_reject.count} of {record.false_reject.trials}, upper "
            f"bound {record.false_reject.high:.3f}, at most "
            f"{requirements.max_false_reject_upper} allowed"
        )
    if record.unknown_rate.rate > requirements.max_unknown_rate:
        found.append(
            f"it declined to decide on {record.unknown_rate.rate:.3f} of items, at most "
            f"{requirements.max_unknown_rate} allowed"
        )
    if requirements.min_retest_alpha is not None and (
        record.retest_alpha is None or record.retest_alpha < requirements.min_retest_alpha
    ):
        shown = "not measured" if record.retest_alpha is None else f"{record.retest_alpha:.3f}"
        found.append(
            f"test-retest agreement is {shown}, at least {requirements.min_retest_alpha} needed"
        )
    if requirements.max_age_days is not None:
        age = _age_days(record, at or datetime.now(UTC))
        if age is None:
            found.append(f'calibrated_at_utc "{record.calibrated_at_utc}" is not a timestamp')
        elif age < 0:
            found.append("the record is dated after the moment it is used")
        elif age > requirements.max_age_days:
            found.append(
                f"calibrated {age:.0f} days ago, at most {requirements.max_age_days} allowed"
            )
    return found


class CalibrationOutcome(StrictModel):
    """A calibration, whether it meets the standard and why not, and where it was stored."""

    ok: bool
    problems: list[str] = Field(default_factory=list)
    digest: str
    stored_in: str | None = None
    record: VerifierCalibration


class CalibrationRegistry:
    """Calibration records kept by digest in a directory."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)

    def put(self, record: VerifierCalibration) -> str:
        digest = record.digest
        path = self._path(digest)
        if not path.is_file():
            self._directory.mkdir(parents=True, exist_ok=True)
            temporary = unique_temporary_path(path)
            temporary.write_text(canonical_json(record.model_dump(mode="json")), encoding="utf-8")
            replace_atomic(temporary, path)
        return digest

    def get(self, digest: str) -> VerifierCalibration:
        path = self._path(digest)
        try:
            record = VerifierCalibration.model_validate_json(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise ValueError(
                f'No calibration record "{digest[:12]}" is stored under {path.parent}.'
            ) from error
        except ValueError as error:
            raise ValueError(
                f'Calibration record "{digest[:12]}" cannot be read: '
                f"{type(error).__name__}: {error}"
            ) from error
        if record.digest != digest:
            raise ValueError(
                f'Calibration record "{digest[:12]}" no longer hashes to its name: it was changed.'
            )
        return record

    def latest(self, verifier_id: str, subject_sha256: str) -> VerifierCalibration | None:
        found: list[VerifierCalibration] = []
        if not self._directory.is_dir():
            return None
        for path in sorted(self._directory.glob("*.json")):
            try:
                record = self.get(path.stem)
            except ValueError:
                continue
            if record.verifier_id == verifier_id and record.subject_sha256 == subject_sha256:
                found.append(record)
        return max(found, key=lambda item: item.calibrated_at_utc) if found else None

    def _path(self, digest: str) -> Path:
        return self._directory / f"{digest}.json"


class CalibratedGate:
    """A gate that decides only when its verifier meets the standard, and says which record it used.

    Without a qualifying record the verdict is ``unknown``, never a pass. A qualifying record's
    digest travels in the verdict's evidence, so the evidence profile can check it later.
    """

    def __init__(
        self,
        inner: VerificationGate,
        registry: CalibrationRegistry,
        requirements: CalibrationRequirements,
        *,
        verifier_id: str,
        subject_sha256: str,
    ) -> None:
        self._inner = inner
        self._registry = registry
        self._requirements = requirements
        self.verifier_id = verifier_id
        self._subject = subject_sha256

    async def verify(self, context: VerificationContext) -> VerificationDecision:
        record = self._registry.latest(self.verifier_id, self._subject)
        problems = calibration_problems(
            record,
            self._requirements,
            verifier_id=self.verifier_id,
            subject_sha256=self._subject,
        )
        if problems or record is None:
            return VerificationDecision.undetermined(
                f'Verifier "{self.verifier_id}" is not calibrated to the standard: '
                + "; ".join(problems),
                verifier_id=self.verifier_id,
                evidence={CALIBRATION_EVIDENCE_KEY: {"problems": problems[:5]}},
            )
        result: VerificationReturn | Any = self._inner.verify(context)
        if inspect.isawaitable(result):
            result = await result
        decision = normalize_verification_return(result)
        evidence = {
            **dict(decision.evidence or {}),
            CALIBRATION_EVIDENCE_KEY: {
                "sha256": record.digest,
                "alpha_low": record.agreement.alpha_low,
                "false_accept_high": record.false_accept.high,
            },
        }
        return replace(
            decision,
            verifier_id=decision.verifier_id or self.verifier_id,
            evidence=json.loads(json.dumps(evidence)),
        )


def _items(gold: Sequence[GoldItem]) -> dict[str, GoldItem]:
    found: dict[str, GoldItem] = {}
    for item in gold:
        if item.item_id in found:
            raise ValueError(f'Gold item "{item.item_id}" appears more than once.')
        found[item.item_id] = item
    return found


def _first_runs(
    outcomes: Sequence[VerifierOutcome], known: Mapping[str, GoldItem]
) -> dict[str, VerifierOutcome]:
    first: dict[str, VerifierOutcome] = {}
    for outcome in outcomes:
        if outcome.item_id not in known:
            raise ValueError(
                f'The verifier has an outcome for "{outcome.item_id}", which is not a gold item.'
            )
        held = first.get(outcome.item_id)
        if held is None or outcome.run < held.run:
            first[outcome.item_id] = outcome
    return first


def _confusion(
    truths: Mapping[str, Verdict | None], stated: Mapping[str, VerifierOutcome]
) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {
        truth: {verdict: 0 for verdict in VERDICTS} for truth in ("pass", "fail")
    }
    for item, outcome in stated.items():
        truth = truths[item]
        if truth in {"pass", "fail"}:
            counts[truth][outcome.verdict] += 1
    return counts


def _agreement(
    gold: Sequence[GoldItem],
    raters: Sequence[str],
    units: Sequence[Sequence[str | None]],
    interval: tuple[float, float] | None,
) -> AgreementReport:
    ratings = {rater: [item.labels.get(rater) for item in gold] for rater in raters}
    everything = [label for item in gold for label in item.labels.values()]
    return AgreementReport(
        alpha=krippendorff_alpha(units),
        alpha_low=None if interval is None else interval[0],
        alpha_high=None if interval is None else interval[1],
        mean_ac1=mean_pairwise(ratings, "ac1") if len(raters) > 1 else None,
        mean_kappa=mean_pairwise(ratings, "kappa") if len(raters) > 1 else None,
        modal_label_share=modal_share(everything),
        adjudicated_fraction=(
            sum(item.adjudicated is not None for item in gold) / len(gold) if gold else 0.0
        ),
    )


def _retest(outcomes: Sequence[VerifierOutcome]) -> float | None:
    runs: dict[str, dict[int, str]] = {}
    for outcome in outcomes:
        runs.setdefault(outcome.item_id, {})[outcome.run] = outcome.verdict
    if max((len(item) for item in runs.values()), default=0) < 2:
        return None
    width = sorted({run for item in runs.values() for run in item})
    return krippendorff_alpha([[item.get(run) for run in width] for item in runs.values()])


def _age_days(record: VerifierCalibration, at: datetime) -> float | None:
    try:
        made = datetime.fromisoformat(record.calibrated_at_utc)
    except ValueError:
        return None
    return (at - made).total_seconds() / 86_400
