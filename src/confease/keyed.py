"""Keyed lists: list settings combined element by element across origins.

A keyed list is declared per configuration key with :class:`KeyedList`. Each
source that defines the key contributes a list of mappings; contributions are
folded from the lowest to the highest precedence, matching elements by their
key field and replacing their other fields shallowly.
"""

import copy
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple


@dataclass(frozen=True)
class KeyedList:
    """Declare a list setting whose elements combine across origins by a key field.

    Every origin's value must be a list of mappings, each defining ``key`` with
    a nonempty string that is unique within that origin. Elements keep the
    position of the lowest-precedence origin that declares them; elements only
    declared by higher origins follow in each origin's order. A higher origin's
    element replaces the fields it defines and keeps the lower values of the
    fields it omits. Field values are replaced whole.

    Attributes:
        key: Field that identifies each element, for example ``"name"``.
        fixed: Fields that keep the value of the lowest-precedence origin that
            defines them. Higher origins may repeat an equal value; a different
            value is invalid input.

    Raises:
        TypeError: If ``key`` is not a string, or ``fixed`` is a string or
            holds anything other than strings.
        ValueError: If ``key`` is empty or listed in ``fixed``.
    """

    key: str
    fixed: tuple[str, ...] = ()

    def __post_init__(self):
        """Validate the declaration and store ``fixed`` as a tuple."""
        if not isinstance(self.key, str):
            raise TypeError(f"KeyedList key must be a string, got {type(self.key).__name__}")
        if not self.key:
            raise ValueError("KeyedList key must be a nonempty string")
        if isinstance(self.fixed, str) or not isinstance(self.fixed, Iterable):
            raise TypeError("KeyedList fixed must be an iterable of field names, not a string")
        fixed = tuple(self.fixed)
        if any(not isinstance(field, str) for field in fixed):
            raise TypeError("KeyedList fixed fields must be strings")
        if self.key in fixed:
            raise ValueError(f"KeyedList key field {self.key!r} cannot be fixed")
        object.__setattr__(self, "fixed", fixed)


class Contribution(NamedTuple):
    """One source's raw value for a keyed list."""

    origin: str
    source: str
    value: Any


class Combined(NamedTuple):
    """Folded keyed list with the origin of every element field."""

    value: list[dict[Any, Any]]
    origin: str
    element_origins: dict[str, dict[Any, str]]


def describe(contribution: Contribution) -> str:
    """Name a contribution's origin, with its file when it has one."""
    _, _, detail = contribution.source.partition(":")
    return f"{contribution.origin} ({detail})" if detail else contribution.origin


def _elements(key: str, spec: KeyedList, contribution: Contribution) -> list[Mapping[Any, Any]]:
    """Return a contribution's elements once they satisfy the keyed-list rules."""
    value = contribution.value
    where = describe(contribution)
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence) \
            or any(not isinstance(element, Mapping) for element in value):
        raise ValueError(f"Keyed list {key} must be a list of mappings in {where}, got {value!r}")
    seen: set[str] = set()
    for position, element in enumerate(value, start=1):
        name = element.get(spec.key)
        if not isinstance(name, str) or not name:
            raise ValueError(f"Keyed list {key} element {position} in {where} needs a nonempty "
                             f"string {spec.key!r} field, got {element!r}")
        if name in seen:
            raise ValueError(f"Keyed list {key} defines element {name!r} more than once in {where}")
        seen.add(name)
    return list(value)


def fold(key: str, spec: KeyedList, contributions: Iterable[Contribution],
         priority: Callable[[str], int]) -> Combined:
    """Combine contributions into the effective list.

    Args:
        key: Configuration key, used in error messages.
        spec: The key's declaration.
        contributions: Contributions in arrival order.
        priority: Precedence index of an origin; lower is more important.

    Returns:
        The combined list, the highest-precedence contributing origin, and
        each element's field origins, keyed by element name in list order.

    Raises:
        ValueError: If a contribution breaks the keyed-list rules or changes a
            fixed field.
    """
    # Lowest precedence first; the stable sort keeps arrival order for ties.
    ordered = sorted(contributions, key=lambda contribution: -priority(contribution.origin))
    if not ordered:
        raise ValueError(f"Keyed list {key} has no contributions")
    elements: dict[str, dict[Any, Any]] = {}
    sources: dict[str, dict[Any, Contribution]] = {}
    for contribution in ordered:
        for element in _elements(key, spec, contribution):
            name = element[spec.key]
            current = elements.get(name)
            if current is None:
                elements[name] = {field: copy.deepcopy(value) for field, value in element.items()}
                sources[name] = dict.fromkeys(element, contribution)
                continue
            for field, value in element.items():
                if field == spec.key:
                    continue
                if field in spec.fixed and field in current:
                    if value != current[field]:
                        first = sources[name][field]
                        raise ValueError(
                            f"Keyed list {key} element {name!r} cannot change fixed field {field!r}: "
                            f"{describe(first)} sets {current[field]!r}, "
                            f"{describe(contribution)} sets {value!r}")
                    continue
                current[field] = copy.deepcopy(value)
                sources[name][field] = contribution
    origins = {name: {field: contribution.origin for field, contribution in fields.items()}
               for name, fields in sources.items()}
    return Combined(list(elements.values()), ordered[-1].origin, origins)
