const fmt = (n) => (Number.isFinite(n) ? n.toLocaleString() : '—')

// Sidebar contents for the Replay tab: pick a recording, see its metadata.
export default function ReplayPanel({ recordings, path, setPath, selected, replay }) {
  return (
    <>
      <label className="field">
        <span>Recording</span>
        <select value={path} disabled={!recordings.length} onChange={(e) => setPath(e.target.value)}>
          {!recordings.length && <option value="">No recordings</option>}
          {recordings.map((r) => (
            <option key={r.path} value={r.path}>
              {r.scenario_name} / {r.profile_name} / {r.controller_name} (seed {r.seed})
            </option>
          ))}
        </select>
      </label>
      <p className="explanation">Compare controllers at your own pace. Scrub the timeline or accelerate playback up to 120×.</p>
      <div className="session">
        <div>
          <span>Profile</span>
          <b>{selected?.profile_name || '—'}</b>
        </div>
        <div>
          <span>Seed</span>
          <b>{fmt(selected?.seed)}</b>
        </div>
        <div>
          <span>Recorded frames</span>
          <b>{fmt(replay?.steps.length)}</b>
        </div>
      </div>
      <p className="explanation">Demand and average waiting time are available in Live Training; recordings contain positions and signals.</p>
    </>
  )
}
