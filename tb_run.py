#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Run screenshot steps from Gherkin .feature files (#8).

    uv run tb_run.py check FILE.feature...

`check` reads each file, reports the first mistake with its line number, and
prints the screenshots that a run would make. Running a file in Thunderbird
comes next (#8).

A file uses a small part of Gherkin:

    Feature: Create a contact
      Scenario: Add Jane to the address book
        Given Thunderbird is started with profile nemo
        When I click "Address Book"
        And I type "Jane" into "First name"
        And I press "Enter"
        And I choose "Settings" from the "Tools" menu

A line that starts with # is a comment. Quote a value with double quotes. Inside
quotes, write \\" for a quote and \\\\ for a backslash.
"""

import os
import re
import sys
from collections import namedtuple

KEYWORDS = ("Given", "When", "Then", "And", "But")

Step = namedtuple("Step", "line kind args text")
Scenario = namedtuple("Scenario", "line name steps")
Feature = namedtuple("Feature", "name scenarios")

QUOTED = r'"((?:[^"\\]|\\.)*)"'
# One pattern per verb. The text of a step starts after its keyword.
VERBS = [
    ("start", re.compile(rf"Thunderbird is started with profile (?:{QUOTED}|(\S+))$")),
    ("click", re.compile(rf"I click {QUOTED}$")),
    ("type", re.compile(rf"I type {QUOTED} into {QUOTED}$")),
    ("press", re.compile(rf"I press {QUOTED}$")),
    ("choose", re.compile(rf'I choose {QUOTED} from the {QUOTED} menu$')),
]
VERB_HELP = [
    "Thunderbird is started with profile NAME",
    'I click "LABEL"',
    'I type "TEXT" into "FIELD"',
    'I press "KEY"',
    'I choose "ITEM" from the "MENU" menu',
]


class FeatureError(ValueError):
    """A mistake in a .feature file. The message names the file and line."""


def unquote(text):
    return re.sub(r"\\(.)", r"\1", text)


def parse_step(text, where):
    for kind, pattern in VERBS:
        m = pattern.match(text)
        if m:
            args = tuple(unquote(g) for g in m.groups() if g is not None)
            if not all(args):
                raise FeatureError(f"{where}: an empty value in: {text}")
            return kind, args
    raise FeatureError(f"{where}: no step like that: {text}\n  Steps are: " + "; ".join(VERB_HELP))


def parse_feature(source, path="<text>"):
    """Read the text of a .feature file. Returns a Feature."""
    name, scenarios = None, []
    steps, scenario_name, scenario_line = None, None, 0
    for number, raw in enumerate(source.splitlines(), 1):
        where = f"{path}:{number}"
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        word, _, rest = line.partition(" ")
        if line.startswith("Feature:"):
            if name is not None:
                raise FeatureError(f"{where}: a file has one Feature")
            name = line[len("Feature:"):].strip() or "Feature"
        elif line.startswith("Scenario:"):
            if name is None:
                raise FeatureError(f"{where}: Scenario before Feature")
            if steps is not None:
                scenarios.append(Scenario(scenario_line, scenario_name, steps))
            steps, scenario_name, scenario_line = [], line[len("Scenario:"):].strip() or "Scenario", number
        elif word in KEYWORDS:
            if steps is None:
                raise FeatureError(f"{where}: a step outside a Scenario")
            kind, args = parse_step(rest.strip(), where)
            if kind == "start" and steps:
                raise FeatureError(f"{where}: Thunderbird can start only as the first step of a Scenario")
            if not steps and kind != "start":
                raise FeatureError(f"{where}: the first step of a Scenario must start Thunderbird")
            steps.append(Step(number, kind, args, rest.strip()))
        else:
            raise FeatureError(f"{where}: not a Feature, Scenario or step: {line}")
    if steps is not None:
        scenarios.append(Scenario(scenario_line, scenario_name, steps))
    if name is None:
        raise FeatureError(f"{path}: no Feature line")
    if not scenarios or not any(len(s.steps) > 1 for s in scenarios):
        raise FeatureError(f"{path}: no step to take a screenshot of")
    return Feature(name, scenarios)


def read_feature(path):
    with open(path, encoding="utf-8") as f:
        return parse_feature(f.read(), path)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "step"


def shot_plan(feature, path, locale="en-US"):
    """The screenshots of a run: a list of (file name, step).

    Every step except the start gets a "before" and an "after" shot, and the
    numbers continue across scenarios. The folder is FEATURE/LOCALE, where
    FEATURE is the file name without .feature.
    """
    folder = os.path.join(slug(os.path.basename(path).removesuffix(".feature")), locale)
    plan, n = [], 0
    for scenario in feature.scenarios:
        for step in scenario.steps:
            if step.kind == "start":
                continue
            n += 1
            label = slug(f"{step.kind} {step.args[0]}")
            for phase in ("before", "after"):
                plan.append((os.path.join(folder, f"{n:02d}-{phase}-{label}.png"), step))
    return plan


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2 or args[0] != "check":
        sys.exit(__doc__)
    failed = False
    for path in args[1:]:
        try:
            feature = read_feature(path)
        except (FeatureError, OSError) as e:
            print(e, file=sys.stderr)
            failed = True
            continue
        plan = shot_plan(feature, path)
        print(f"{path}: {feature.name}: {len(plan)} screenshots")
        for name, step in plan:
            print(f"  {name}   (line {step.line})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
