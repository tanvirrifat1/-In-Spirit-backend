"""Query-string helpers."""


def int_param(request, name, default, minimum=1, maximum=None):
    """request.GET[name] as an int clamped to [minimum, maximum]; the default
    when it is missing or not a number (so ?page=abc or ?page_size=0 never
    raise a 500)."""
    try:
        value = int(request.GET.get(name, default))
    except (TypeError, ValueError):
        value = default
    value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value
