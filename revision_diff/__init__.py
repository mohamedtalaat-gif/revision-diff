"""revision-diff: what changed between two tags of a git repository, read from the object store without a checkout. MIT licence."""
from . import rules

__version__ = rules.VERSION


def __getattr__(name):
    # The names below need the whole package, and code-facts. They are loaded when they are asked for.
    if name == 'diff':
        from .api import diff
        return diff
    if name == 'canonical':
        from .report import canonical
        return canonical
    if name == 'Refusal':
        from .errors import Refusal
        return Refusal
    raise AttributeError('module %r has no attribute %r' % (__name__, name))
