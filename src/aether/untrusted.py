"""Read text that came from somewhere else."""

import json
import tomllib


def _read(loads, text):
    try:
        return loads(text)
    except RecursionError:  # thousands of nested brackets
        raise ValueError("it is nested too deeply") from None


def read_json(text):
    return _read(json.loads, text)


def read_toml(text):
    return _read(tomllib.loads, text)
