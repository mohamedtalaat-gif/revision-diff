"""The hash of the rules and the bytes of a report. A report holds no date, no machine and no absolute path. MIT licence."""
import hashlib
import json

from . import rules


def canonical(obj):
    """The object as bytes that are the same for the same content: sorted keys, no spaces, ASCII."""
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def rules_description():
    """Everything that decides what a report holds apart from the trees and the options."""
    return {
        'quantity': rules.QUANTITY, 'facts_version': rules.FACTS_VERSION, 'git_minimum': list(rules.GIT_MINIMUM), 'limits': rules.LIMITS,
        'defaults': rules.DEFAULTS, 'excluded_dirs': list(rules.EXCLUDED_DIRS), 'exclude_reasons': list(rules.EXCLUDE_REASONS),
        'unread_reasons': list(rules.UNREAD_REASONS), 'modes': rules.MODES, 'states': list(rules.STATES),
        'definition_fields': list(rules.DEFINITION_FIELDS), 'tag_kinds': list(rules.TAG_KINDS), 'verdicts': list(rules.VERDICTS),
        'codes': rules.CODES, 'not_checked': rules.NOT_CHECKED,
    }


def rules_sha256():
    return hashlib.sha256(canonical(rules_description())).hexdigest()


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def count(n, word, many=None):
    """The number and the word in the form that goes with it: '1 file', '2 files', '2 cycles' (the plural is given when it is not word + s)."""
    return '%d %s' % (n, word if n == 1 else many or word + 's')


def key(text):
    """The order of every list of a report: the UTF-8 bytes of the text, a name that is not text by the bytes it was made of. The same on every machine."""
    return text.encode('utf-8', 'surrogateescape')
