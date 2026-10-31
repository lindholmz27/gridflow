const fmt = (n) => (Number.isFinite(n) ? n.toLocaleString() : '—')

// Sidebar contents for the Live Training tab: profile/timesteps/resume controls,
// start/stop, the manual demand dial, and a session summary. All state lives in
// App.jsx; this component is purely presentational.
export default function LivePanel({
  connection, profile, setProfile, timesteps, setTimesteps, resume, setResume,
  locked, busy, running, checking, start, stop, demandManual, demand, dragDemand,
  stats, liveNetwork,
}) {
  return (
    <>
      <div className="panel-head">
        <h2>PPO training session</h2>
        <span className="connection" role="status">
          <i className="dot" style={{ background: connection === 'Connected' ? '#4ade80' : '#8a97a6' }} />
          {connection}
        </span>
      </div>
      <label className="field">
        <span>Demand profile</span>
        <select value={profile} disabled={locked} onChange={(e) => setProfile(e.target.value)}>
          <option value="off_peak">Off peak</option>
          <option value="am_rush">AM rush</option>
        </select>
      </label>
      <label className="field">
        <span>Timesteps to train</span>
        <input type="number" min="1" step="1" value={timesteps} disabled={locked} onChange={(e) => setTimesteps(e.target.value)} />
      </label>
      <label className="check">
        <input type="checkbox" checked={resume} disabled={locked} onChange={(e) => setResume(e.target.checked)} />
        Continue from last model
      </label>
      <div className="actions">
        <button className="primary" disabled={locked} onClick={start}>
          {busy ? 'Working…' : 'Start training'}
        </button>
        <button className="danger" disabled={!running || busy || checking} onClick={stop}>
          Stop
        </button>
      </div>
      <p className="explanation">
        {demandManual
          ? 'Manual demand -- drag the slider to adjust traffic in real time.'
          : 'Demand ramps up automatically as training progresses, or drag the slider below to take manual control.'}
      </p>
      <label className="field">
        <span>
          Demand level (live) · {Math.round(demand * 100)}%{demandManual ? '' : ' · auto'}
        </span>
        <input
          aria-label="Live demand level"
          type="range"
          min="0"
          max="2"
          step="0.01"
          value={demand}
          disabled={!running}
          onChange={(e) => dragDemand(Number(e.target.value))}
        />
      </label>
      <div className="session">
        <div>
          <span>Lifetime timesteps</span>
          <b>{fmt(stats.timesteps)}</b>
        </div>
        <div>
          <span>This run</span>
          <b>{Number.isFinite(stats.timesteps) ? fmt(stats.timesteps - (stats.resumed_from_timesteps || 0)) : '—'}</b>
        </div>
        <div>
          <span>Completed episodes</span>
          <b>{fmt(stats.episode_count)}</b>
        </div>
        <div>
          <span>Intersections under MLP control</span>
          <b>{fmt(liveNetwork?.tls.length)}</b>
        </div>
      </div>
    </>
  )
}
