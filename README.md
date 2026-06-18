# demo-cursor

A repo for cursor demonstration — minimal Python MVC API using only the stdlib.

## Project layout

```
demo-cursor/
├── main.py
└── app/
    ├── models/       # Fake in-memory data
    ├── services/     # Business logic
    ├── controllers/  # Route handling
    └── views/        # JSON response formatting
```

## Requirements

- Python 3.10+
- No third-party dependencies (`http.server` and `json` only)

## Run

```bash
python3 main.py
```

The server listens on `http://localhost:8000`.

## Test

```bash
curl http://localhost:8000/api/items
```

Expected response:

```json
{"items": [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}]}
```

Unknown paths return `404` with a JSON error body.
