# GridFlow dashboard — React + react-three-fiber

A Vite/React port of the GridFlow traffic dashboard. Two tabs: **Replay** (scrub through
pre-recorded `.jsonl.gz` SUMO runs from `recordings/midtown_east/`) and **Live Training**
(watch a PPO policy actually train in real time over a WebSocket, with a manual demand
dial). Same backend, same API/WebSocket contract as the original `dashboard/frontend/`
pages — see `docs/NEEDS_YOUR_INPUT.md` (item 20) for the full writeup of what this is,
why it exists alongside the older `index.html`/`live.html`, and open questions.

## Run it

```
# from the repo root, in one terminal:
uv run uvicorn dashboard.backend.main:app --reload

# in another terminal:
cd dashboard/frontend-react
npm install
npm run dev
```

Open the URL Vite prints (default `http://localhost:5173`, picks the next free port if
busy). The dev server proxies `/api/*` (REST and the `/api/training/stream` WebSocket)
to `http://127.0.0.1:8000`, so no CORS setup or backend changes are needed.

`npm run build` produces a production bundle in `dist/` (not committed). This isn't
currently wired up as the backend's served frontend — see item 20 in
`docs/NEEDS_YOUR_INPUT.md` for why and what that'd take.

## Structure

- `src/App.jsx` — all dashboard state: recordings/replay playback, the live-training
  WebSocket connection + status polling + demand dial.
- `src/scene/` — the r3f 3D scene: road network, vehicles, traffic signals, camera rig,
  procedural city detail (buildings, poles, parked cars, crosswalks).
- `src/components/` — sidebar panels and the training charts (plain `<canvas>` 2D, not
  3D).
- `src/api.js`, `src/history.js`, `src/charts.js` — small stateless helpers.
