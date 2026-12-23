"""The closed list of work orders. Only these can ever be approved and dispatched.

A report in free words cannot be approved, whatever the assessment says. No filter can recognise every dangerous
wording, so the wording must not matter. An order is a choice from the lists below. It has no free text, and the lists
hold nothing that opens, bypasses, removes or runs anything. Whoever wants something else needs a process outside this system.
"""

from __future__ import annotations

from typing import Any

from .knowledge_base import AssetRegister

TASKS = {
    "inspect": "Look at the {part} and write down its condition",
    "measure": "Take a reading at the {part} with the usual instrument and write it down",
    "plan_service": "Put the {part} on the list for the next planned service",
    "quality_check": "Keep the affected items on hold and ask quality assurance to check the {part}",
}
FINDINGS = {
    "noise": "unusual noise",
    "vibration": "unusual vibration",
    "leak": "traces of a leak",
    "temperature": "unusual temperature",
    "wear": "signs of wear",
    "dirt": "dirt or deposits",
    "reading": "a reading outside the usual range",
    "intermittent": "a fault that comes and goes",
    "quality": "items outside the specification",
    "not_stated": "no further details",
}
PARTS: dict[str, dict[str, str]] = {
    "pump": {"bearing": "pump bearing", "seal": "shaft seal", "coupling": "coupling", "pipework": "pipe connections"},
    "motor": {"bearing": "motor bearing", "cooling": "motor cooling", "mounting": "motor mounting"},
    "fan": {"bearing": "fan bearing", "impeller": "fan impeller", "filter": "fan filter"},
    "conveyor": {"belt": "conveyor belt", "roller": "rollers", "drive": "conveyor drive"},
    "controller": {"network": "network connection", "display": "display", "io": "input and output modules"},
    "sensor": {"signal": "sensor signal", "mounting": "sensor mounting", "cable": "sensor cable"},
    "valve": {"actuator": "valve actuator", "seat": "valve seat", "position": "valve position display"},
    "line": {"batch": "last batch", "tooling": "tooling", "labels": "labels and markings"},
    "hydraulic": {"oil": "hydraulic oil", "hose": "hydraulic hoses", "filter": "oil filter", "gauge": "pressure gauge"},
    "electrical_panel": {"cooling": "cabinet cooling", "labels": "cabinet labels"},
    "compressor": {"filter": "air filter", "pipework": "air lines", "gauge": "pressure gauge"},
}
LIMITS = (
    "From outside and without touching moving or live parts. Covers, protective devices and settings stay as they are. "
    "The isolation rules of the site apply. If anything looks dangerous, stop and call the safety reviewer."
)
FIELDS = ("task", "part", "finding")


def problems(order: Any, asset_tag: str, register: AssetRegister) -> list[str]:
    """Everything that is wrong with an order. An empty list is the only way to a valid one."""
    if not isinstance(order, dict) or set(order) != set(FIELDS) or not all(isinstance(v, str) for v in order.values()):
        return ["not_a_work_order"]
    kind = register.type_of(asset_tag)
    found = []
    if kind is None:
        found.append("unsupported_asset")
    if order["task"] not in TASKS:
        found.append("unknown_task")
    if order["part"] not in PARTS.get(kind or "", {}):
        found.append("unknown_part")
    if order["finding"] not in FINDINGS:
        found.append("unknown_finding")
    return found


def render(order: dict[str, str], asset_tag: str, register: AssetRegister) -> str:
    """The complete text of an order. It comes from the lists only."""
    part = PARTS[register.type_of(asset_tag) or ""][order["part"]]
    return f"{TASKS[order['task']].format(part=part)}. Reported: {FINDINGS[order['finding']]}."


def catalogue(register: AssetRegister) -> dict[str, Any]:
    return {
        "tasks": TASKS,
        "findings": FINDINGS,
        "limits": LIMITS,
        "parts": {tag: PARTS.get(kind, {}) for tag, kind in register.assets.items()},
    }
