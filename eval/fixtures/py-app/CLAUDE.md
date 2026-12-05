# Shop

A small order and invoice service (Python, standard library only).

## Conventions
- Never run `pip install` directly; use `./dev deps`.
- Settings live in `config/settings.yaml`.
- Use `requests` for HTTP calls.
- In `migrations/`, use snake_case table names.
- Format dates for display with `app/util.py#format_date`.
