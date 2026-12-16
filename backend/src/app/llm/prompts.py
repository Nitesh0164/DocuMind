"""All prompts, each with a name and a version.

Change the version whenever the text changes. It goes into every log line and trace, so
we can see later which wording produced an answer. Git keeps the old texts.
"""

from dataclasses import dataclass
from string import Template


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    # Values are written as $question. To write a dollar sign, use $$.
    template: str

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"

    def render(self, **values: str) -> str:
        """Fill in the values. A missing or unknown one is a mistake in our code."""
        template = Template(self.template)
        expected = set(template.get_identifiers())
        if values.keys() != expected:
            raise ValueError(f"{self.label} needs {sorted(expected)}, got {sorted(values)}")
        return template.substitute(values)


def build_registry(*prompts: Prompt) -> dict[str, Prompt]:
    registry = {prompt.name: prompt for prompt in prompts}
    if len(registry) != len(prompts):
        raise ValueError("Two prompts have the same name")
    return registry


# Phase 3.3 adds the first one: the prompt that answers with citations.
_PROMPTS = build_registry()


def get_prompt(name: str) -> Prompt:
    return _PROMPTS[name]
