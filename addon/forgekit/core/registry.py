"""Generator registry. A generator is a function params -> (bmesh-ready mesh data, meta).

Register with @generator("bracket", defaults={...}). The defaults double as the
parameter schema: unknown keys are rejected, so a typo fails loudly instead of
silently producing the default part.
"""
_GENERATORS = {}


class Generator:
    def __init__(self, gid, fn, defaults, doc):
        self.id, self.fn, self.defaults, self.doc = gid, fn, dict(defaults), doc

    def resolve(self, params):
        unknown = set(params) - set(self.defaults)
        if unknown:
            raise TypeError(f"{self.id}: unknown parameter(s) {sorted(unknown)}; "
                            f"valid: {sorted(self.defaults)}")
        out = dict(self.defaults)
        out.update(params)
        return out


def generator(gid, defaults):
    def deco(fn):
        _GENERATORS[gid] = Generator(gid, fn, defaults, fn.__doc__ or "")
        return fn
    return deco


def get(gid):
    try:
        return _GENERATORS[gid]
    except KeyError:
        raise KeyError(f"no generator '{gid}'; have {sorted(_GENERATORS)}") from None


def all_ids():
    return sorted(_GENERATORS)
