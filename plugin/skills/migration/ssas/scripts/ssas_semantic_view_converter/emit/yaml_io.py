"""Write semantic-view YAML deterministically."""

from __future__ import annotations

import yaml

from ..model.semantic import SemanticModel

try:  # libyaml's emitter is about twice as fast as the pure-Python one and writes the same text.
    from yaml import CSafeDumper as _SafeDumper
except ImportError:  # PyYAML built without libyaml
    from yaml import SafeDumper as _SafeDumper  # type: ignore[assignment]


class _Dumper(_SafeDumper):
    """Snowflake's semantic-view YAML parser does not accept anchors, so repeated values are written out."""

    def ignore_aliases(self, data) -> bool:
        return True


def _str_representer(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str_representer)


def dump_model(model: SemanticModel) -> str:
    return yaml.dump(model.to_dict(), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=1000)
