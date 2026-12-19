"""The shape of what the AI answers, for AI Task's structured output.

Home Assistant turns a schema into the model's response schema, so the
answer is JSON with these keys and types rather than a best effort. Home
Assistant moved from voluptuous to probatio for this during 2026, and the
two share an API; the library AI Task itself uses is the one the schema
must be built with.
"""

from __future__ import annotations

import inspect
from typing import Any


def schema_library() -> Any:
    """The schema library Home Assistant's AI Task takes its structure in."""
    try:
        from homeassistant.components.ai_task import task as task_module  # noqa: PLC0415

        annotation = str(
            inspect.signature(task_module.async_generate_data).parameters["structure"].annotation
        )
    except (ImportError, AttributeError, KeyError, ValueError):
        annotation = ""
    if "probatio" in annotation:
        try:
            import probatio  # noqa: PLC0415
        except ImportError:  # pragma: no cover - the library AI Task names is installed
            pass
        else:
            return probatio
    import voluptuous  # noqa: PLC0415

    return voluptuous


def pick_structure(lib: Any, ids: list[str]) -> Any:
    """The week's dinners: one of the ids shown for each day ("rester" and "ny" among them)."""
    return lib.Schema(
        {
            lib.Required("days"): [
                {
                    lib.Required("date"): str,
                    lib.Required("id"): lib.In(ids),
                    lib.Optional("dish"): str,  # only for a new one
                    lib.Optional("why"): str,
                }
            ],
            lib.Optional("broken_rules"): [int],
            lib.Optional("lunch_ideas"): [str],
        }
    )


def swap_structure(lib: Any, ids: list[str]) -> Any:
    """Other dishes for a day: ids of the ones shown, best first."""
    return lib.Schema(
        {
            lib.Required("options"): [
                {
                    lib.Required("id"): lib.In(ids),
                    lib.Optional("dish"): str,  # only for a new one
                    lib.Optional("why"): str,
                }
            ]
        }
    )


def recipe_structure(lib: Any) -> Any:
    """One dinner's recipe."""
    return lib.Schema(
        {
            lib.Required("ingredients"): [{lib.Required("name"): str, lib.Required("amount"): str}],
            lib.Required("steps"): [{lib.Required("text"): str, lib.Required("minutes"): int}],
            lib.Optional("tip"): str,
            lib.Optional("active_minutes"): int,
            lib.Optional("total_minutes"): int,
            lib.Optional("nutrition"): {
                lib.Optional("kcal"): lib.Any(int, float),
                lib.Optional("protein_g"): lib.Any(int, float),
                lib.Optional("carbs_g"): lib.Any(int, float),
                lib.Optional("fat_g"): lib.Any(int, float),
                lib.Optional("fiber_g"): lib.Any(int, float),
            },
        }
    )


def choices_structure(lib: Any) -> Any:
    """Which product each uncertain line gets (or none): line id -> product id."""
    return lib.Schema(
        {
            lib.Required("choices"): [
                {lib.Required("line"): str, lib.Required("product"): lib.Any(int, None)}
            ]
        }
    )
