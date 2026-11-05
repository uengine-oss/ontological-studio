"""relinfer: relationship (foreign key) inference. The code lives in relinfer.py."""

from .relinfer import DEFAULT_OPTIONS, __version__, infer, name_tokens, suggest_name, type_family

__all__ = ["infer", "DEFAULT_OPTIONS", "type_family", "name_tokens", "suggest_name", "__version__"]
