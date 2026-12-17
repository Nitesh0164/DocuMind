# DocuMind frontend

React 18, Vite, TypeScript and Tailwind CSS. Run `make dev` from the repository root (API and
frontend), then open http://localhost:5173.

| Command | What it does |
|---|---|
| `npm test` | Unit and component tests |
| `npm run test:e2e` | Checks in a real Chrome. The backend is simulated. |
| `npm run lint` / `npm run build` | ESLint / TypeScript and production build |

| Variable | Meaning |
|---|---|
| `API_PROXY_TARGET` | Where the development server passes `/api` on to. Default: `http://127.0.0.1:8000` |
| `VITE_API_URL` | Address of the API in production, if it differs from the page. Public: never put a secret here. |
