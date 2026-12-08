from __future__ import annotations

import pytest

from ps5hub.models import ALLOWED_TRANSITIONS, PackageStatus, PkgKind, can_transition

S = PackageStatus


@pytest.mark.parametrize(
    ("category", "kind"),
    [("gd", PkgKind.BASE), ("gp", PkgKind.UPDATE), ("ac", PkgKind.DLC), ("gde", PkgKind.UNKNOWN), (None, PkgKind.UNKNOWN)],
)
def test_kind_from_category(category: str | None, kind: PkgKind) -> None:
    assert PkgKind.from_category(category) is kind


def test_install_order() -> None:
    kinds = [PkgKind.DLC, PkgKind.UNKNOWN, PkgKind.BASE, PkgKind.UPDATE]
    assert sorted(kinds, key=lambda k: k.install_order) == [PkgKind.BASE, PkgKind.UPDATE, PkgKind.DLC, PkgKind.UNKNOWN]


def test_every_status_has_transitions() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(PackageStatus)


def test_happy_path() -> None:
    path = [S.NEW, S.PARSED, S.QUEUED, S.SENDING, S.SENT]
    for a, b in zip(path, path[1:]):
        assert can_transition(a, b), (a, b)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (S.INVALID, S.QUEUED),  # an invalid pkg can never be sent to the PS5
        (S.NEW, S.QUEUED),  # must be parsed first
        (S.PARSED, S.SENDING),  # must go through the queue
        (S.SENT, S.SENDING),
        (S.SENDING, S.QUEUED),
    ],
)
def test_forbidden(current: PackageStatus, target: PackageStatus) -> None:
    assert not can_transition(current, target)
