"""Recipes: the plain-JSON definition every Forge Kit object carries.

A recipe is {"kind": "generator"|"sweep"|"merge", "id": ..., "params": {...},
"inputs": [...], "meta": {...}}. It lives on the object as the custom property
``forgekit_recipe`` so a part can be rebuilt, diffed or produced by a script.
"""
import json

KEY = "forgekit_recipe"
VERSION = 1


def make(kind, id_, params, inputs=None, meta=None):
    return {"v": VERSION, "kind": kind, "id": id_, "params": dict(params),
            "inputs": list(inputs or []), "meta": dict(meta or {})}


def store(obj, recipe):
    obj[KEY] = json.dumps(recipe, sort_keys=True)


def load(obj):
    raw = obj.get(KEY)
    return json.loads(raw) if raw else None


def is_forgekit(obj):
    return KEY in obj
