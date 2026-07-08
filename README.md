# TDS Invoice Extraction API

FastAPI service for deterministic invoice extraction. It exposes `POST /extract` and returns exactly four fields: `vendor`, `amount`, `currency`, and `date`.

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Local run

```bash
uvicorn app:app --reload
```

Open Swagger UI at:

```text
http://localhost:8000/docs
```

## Render deployment

1. Push this project to a GitHub repository.
2. Create a new Render Blueprint or Web Service from the repository.
3. Render uses `render.yaml` with:
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app:app --host 0.0.0.0 --port $PORT`

## Example curl

```bash
curl -X POST \
-H "Content-Type: application/json" \
-d '{"text":"Vendor: Acme Industries Ltd. Total Due USD 1200.50 Due Date 2026-05-18"}' \
http://localhost:8000/extract
```

Expected response:

```json
{
  "vendor": "Acme Industries Ltd.",
  "amount": 1200.5,
  "currency": "USD",
  "date": "2026-05-18"
}
```
