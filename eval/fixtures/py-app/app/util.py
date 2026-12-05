def format_date(d):
    """Format a date for display."""
    if d is None:
        return ""
    return d.strftime("%Y-%m-%d")


def slugify(text):
    return "-".join(text.lower().split())
