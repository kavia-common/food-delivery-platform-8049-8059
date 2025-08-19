# Food Delivery Backend (FastAPI)

This service provides REST APIs for:
- Authentication (register/login/profile)
- Restaurant search and menu browsing
- Orders (placement, history, details)
- Payments (mock integration)
- Real-time delivery tracking (WebSocket)

## Run

- Install dependencies: `pip install -r requirements.txt`
- Start server: `uvicorn src.api.main:app --host 0.0.0.0 --port 3001 --reload`
- API docs: `http://localhost:3001/docs`

## Environment Variables

Create a `.env` file in this directory (do not commit sensitive values):

- APP_NAME: Service name (default: Food Delivery Backend)
- APP_DESCRIPTION: OpenAPI description text
- APP_VERSION: Semver (default: 0.1.0)
- ALLOWED_ORIGINS: Comma-separated list of allowed origins for CORS (default: *)
- ACCESS_TOKEN_EXPIRE_MINUTES: Access token validity in minutes (default: 120)

See `.env.example` for a template.

## Generate OpenAPI spec

`python -m src.api.generate_openapi` -> outputs to `interfaces/openapi.json`.

## Notes

- This demo uses in-memory storage. Replace with a database for production.
- Password hashing here is NOT secure and exists for demonstration only.
- Payments are mocked; integrate with a real provider as needed.
- WebSocket endpoint: `/ws/tracking/{order_id}`. A helper route `/tracking/usage` describes usage.
