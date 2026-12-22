"""Natural-language design assistant (deterministic by default).

Workflow: text -> requirement extraction -> structured design specification (requirements, assumptions, missing
inputs, ambiguities) -> user edits and explicit confirmation -> engine selection -> budgeted optimisation ->
independent numerical verification -> constraint checks -> candidate comparison -> engineering report -> reproducible
project folder.

Safety properties:

* no language model and no network access are used unless the caller passes a provider object explicitly;
* text and provider proposals are data: they can only fill typed fields of a task template, never name code, shell
  commands or external applications to run;
* requirements stated by the user are never changed by the tool; infeasible requirements are reported as such.
"""
from .workflow import DesignSession, interpret, load_project, replay

__all__ = ["DesignSession", "interpret", "load_project", "replay"]
