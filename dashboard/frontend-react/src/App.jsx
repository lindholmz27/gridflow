import { useEffect, useRef, useState } from 'react'
import pako from 'pako'
import { request } from './api.js'
import { freshHistory, appendHistory } from './history.js'
import { COLORS } from './scene/geometry.js'
import Scene3D from './scene/Scene3D.jsx'
import Charts from './components/Charts.jsx'
import ReplayPanel from './components/ReplayPanel.jsx'
import LivePanel from './components/LivePanel.jsx'

const fmt = (n) => (Number.isFinite(n) ? n.toLocaleString() : '—')

export default function App() {
  const [mode, setMode] = useState('replay')
  const [recordings, setRecordings] = useState([])
  const [path, setPath] = useState('')
  const [replay, setReplay] = useState(null)
  const [replayNetwork, setReplayNetwork] = useState(null)
  const [liveNetwork, setLiveNetwork] = useState(null)
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(30)
  const [trailEpoch, setTrailEpoch] = useState(0)
  const [replayMessage, setReplayMessage] = useState('Loading recordings…')
  const [liveMessage, setLiveMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [profile, setProfile] = useState('off_peak')
  const [timesteps, setTimesteps] = useState(20000)
  const [resume, setResume] = useState(true)
  const [running, setRunning] = useState(false)
  const [busy, setBusy] = useState(false)
  const [checking, setChecking] = useState(true)
  const [connection, setConnection] = useState('Idle')
  const [liveFrame, setLiveFrame] = useState(null)
  const [liveStats, setLiveStats] = useState({})
  const [revision, setRevision] = useState(0)
  const [demand, setDemand] = useState(0.2)
  const [demandManual, setDemandManual] = useState(false)

  const history = useRef(freshHistory())
  const socket = useRef(null)
  const lastTick = useRef(null)
  const syncRef = useRef(null)
  const actionGeneration = useRef(0)
  const networkCache = useRef(new Map())
  const demandTimer = useRef(null)
  // The WS message handler below is set up once per mode-entry (its effect depends only
  // on [mode]), so it closes over whatever `demandManual` was at that time -- a ref gives
  // it the current value instead of a stale one.
  const demandManualRef = useRef(false)

  function dragDemand(value) {
    setDemand(value)
    setDemandManual(true)
    demandManualRef.current = true
    clearTimeout(demandTimer.current)
    demandTimer.current = setTimeout(() => {
      request('/api/training/demand', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fraction: value }),
      }).catch((e) => setLiveMessage(`Failed to set demand: ${e.message}`))
    }, 150)
  }

  async function getNetwork(scenario) {
    if (!networkCache.current.has(scenario)) {
      const promise = request(`/api/scenarios/${encodeURIComponent(scenario)}/network`)
      networkCache.current.set(scenario, promise)
      promise.catch(() => networkCache.current.delete(scenario))
    }
    return networkCache.current.get(scenario)
  }

  // Initial load: fetch the list of available recordings.
  useEffect(() => {
    let cancelled = false
    request('/api/recordings')
      .then((items) => {
        if (cancelled) return
        setRecordings(items)
        if (items.length) setPath(items[0].path)
        else setReplayMessage('No recordings available. Switch to Live Training to connect or start a session.')
      })
      .catch((e) => {
        if (!cancelled) setReplayMessage(e.message)
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Load the selected recording's network + gzipped jsonl steps.
  useEffect(() => {
    if (!path) return
    let cancelled = false
    const selected = recordings.find((r) => r.path === path)
    setPlaying(false)
    setLoading(true)
    setReplay(null)
    setReplayNetwork(null)
    setReplayMessage('Loading replay…')
    ;(async () => {
      try {
        const [network, response] = await Promise.all([
          getNetwork(selected.scenario_name),
          fetch(`/api/recordings/${path.split('/').map(encodeURIComponent).join('/')}`),
        ])
        if (!response.ok) throw new Error(`Recording: ${response.status}`)
        const text = pako.ungzip(new Uint8Array(await response.arrayBuffer()), { to: 'string' })
        const lines = text.split('\n').filter((line) => line.trim())
        const header = JSON.parse(lines[0])
        const steps = lines.slice(1).map((line) => JSON.parse(line))
        if (cancelled) return
        setReplay({ header, steps })
        setReplayNetwork(network)
        setIndex(0)
        setTrailEpoch((v) => v + 1)
        setReplayMessage(steps.length ? '' : 'Replay has no recorded steps.')
      } catch (e) {
        if (!cancelled) setReplayMessage(`Failed to load: ${e.message}`)
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `recordings` only changes alongside `path`'s initial set.
  }, [path, recordings])

  // Replay playback clock. Advances by however many recorded steps the elapsed real
  // time covers at the chosen speed, rather than one step per rendered frame -- at high
  // speeds (60x+) one-step-per-frame would be capped by the display refresh rate and
  // silently play slower than the selected speed. This is the fix for a real
  // playback-speed bug found in the original plain-Three.js dashboard; preserved as-is.
  useEffect(() => {
    lastTick.current = null
    if (!playing || mode !== 'replay' || !replay?.steps.length) return
    let handle
    const interval = Math.max(0.001, replay.steps.length > 1 ? replay.steps[1].t - replay.steps[0].t || 1 : 1)
    function tick(now) {
      if (lastTick.current == null) lastTick.current = now
      const advance = Math.floor(((now - lastTick.current) / 1000) * speed / interval)
      if (advance > 0) {
        lastTick.current += (advance * interval * 1000) / speed
        setIndex((old) => Math.min(old + advance, replay.steps.length - 1))
      }
      handle = requestAnimationFrame(tick)
    }
    handle = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(handle)
  }, [playing, speed, mode, replay])

  useEffect(() => {
    if (replay && index >= replay.steps.length - 1) setPlaying(false)
  }, [index, replay])

  // Live Training: connect/reconnect to the training WebSocket, and poll
  // /api/training/status so re-entering this tab (or a page refresh) picks back up an
  // already-running session instead of showing nothing.
  useEffect(() => {
    actionGeneration.current++
    if (mode !== 'live') return
    let cancelled = false
    let timer
    let syncing = false
    let pendingFrame = null
    let renderHandle = null

    // Consume only the newest position snapshot per display frame. Training
    // statistics below still process every decision message.
    function queueFrame(msg) {
      setLiveMessage('')
      pendingFrame = msg
      if (renderHandle !== null) return
      renderHandle = requestAnimationFrame(() => {
        renderHandle = null
        setLiveFrame(pendingFrame)
        pendingFrame = null
      })
    }
    setChecking(true)
    setLiveMessage('')
    setConnection('Checking session')
    setLiveFrame(null)
    getNetwork('midtown_east')
      .then((n) => {
        if (!cancelled) setLiveNetwork(n)
      })
      .catch((e) => {
        if (!cancelled) setLiveMessage(e.message)
      })

    function connect() {
      if (cancelled || socket.current) return
      setConnection('Connecting')
      const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/api/training/stream`)
      socket.current = ws
      ws.onopen = () => {
        if (!cancelled) {
          setConnection('Connected')
          setLiveMessage('Preparing traffic simulation…')
        }
      }
      ws.onmessage = (event) => {
        if (cancelled || socket.current !== ws) return
        try {
          const msg = JSON.parse(event.data)
          if (msg.type === 'tick') {
            queueFrame(msg)
          } else if (msg.type === 'frame') {
            if (msg.timesteps <= (history.current.steps.at(-1) ?? -1)) history.current = freshHistory()
            appendHistory(history.current, msg)
            setRevision((v) => v + 1)
            setLiveStats(msg)
            queueFrame(msg)
            setRunning(true)
            if (!demandManualRef.current) setDemand(msg.demand_fraction)
          } else if (msg.type === 'done' || msg.type === 'error') {
            setRunning(false)
            setConnection(msg.type === 'done' ? 'Finished' : 'Error')
            setLiveMessage(
              msg.type === 'done' ? `Training finished. Model saved to ${msg.model_path}` : `Training error: ${msg.message}`,
            )
          }
        } catch (e) {
          setLiveMessage(`Stream message error: ${e.message}`)
        }
      }
      ws.onerror = () => {
        if (!cancelled) setConnection('Connection interrupted')
      }
      ws.onclose = () => {
        if (socket.current === ws) socket.current = null
        if (!cancelled) void sync()
      }
    }

    async function sync() {
      if (cancelled || syncing) return
      syncing = true
      try {
        const status = await request('/api/training/status')
        if (cancelled) return
        setRunning(Boolean(status.running))
        if (status.running) {
          setLiveStats(status)
          if (!demandManualRef.current) setDemand(status.demand_fraction)
          connect()
        } else if (!socket.current) {
          setConnection('Idle')
        }
      } catch (e) {
        if (!cancelled) {
          setLiveMessage(`Status check failed: ${e.message}`)
          setConnection('Unavailable')
        }
      } finally {
        syncing = false
        if (!cancelled) setChecking(false)
      }
    }

    syncRef.current = sync
    void sync()
    timer = setInterval(sync, 3000)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void sync()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      clearInterval(timer)
      if (renderHandle !== null) cancelAnimationFrame(renderHandle)
      document.removeEventListener('visibilitychange', onVisible)
      syncRef.current = null
      const ws = socket.current
      socket.current = null
      if (ws) ws.close()
    }
  }, [mode])

  async function start() {
    const count = Number(timesteps)
    if (!Number.isSafeInteger(count) || count <= 0) {
      setLiveMessage('Enter a positive whole number of timesteps.')
      return
    }
    const generation = actionGeneration.current
    setBusy(true)
    setLiveMessage('')
    try {
      const status = await request('/api/training/status')
      if (generation !== actionGeneration.current) return
      if (status.running) {
        await syncRef.current?.()
        return
      }
      const network = await getNetwork('midtown_east')
      if (generation !== actionGeneration.current) return
      setLiveNetwork(network)
      await request('/api/training/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scenario: 'midtown_east', profile, total_timesteps: count, resume }),
      })
      if (generation !== actionGeneration.current) return
      history.current = freshHistory()
      setRevision((v) => v + 1)
      setLiveFrame(null)
      setLiveStats({})
      setRunning(true)
      setTrailEpoch((v) => v + 1)
      demandManualRef.current = false
      setDemandManual(false)
      setDemand(0.2)
      await syncRef.current?.()
    } catch (e) {
      if (generation === actionGeneration.current) {
        setLiveMessage(e.message)
        await syncRef.current?.()
      }
    } finally {
      setBusy(false)
    }
  }

  async function stop() {
    setBusy(true)
    setLiveMessage('Stopping training and saving the model…')
    try {
      await request('/api/training/stop', { method: 'POST' })
      setRunning(false)
      setLiveMessage('Training stopped.')
      await syncRef.current?.()
    } catch (e) {
      setLiveMessage(`Failed to stop: ${e.message}`)
    } finally {
      setBusy(false)
    }
  }

  function changeMode(next) {
    setPlaying(false)
    setMode(next)
    setTrailEpoch((v) => v + 1)
  }

  const live = mode === 'live'
  const frame = live ? liveFrame : replay?.steps[index]
  const network = live ? liveNetwork : replayNetwork
  const stats = live ? liveStats : {}
  const cars = live ? stats.vehicle_count : frame?.vehicles.length
  const message = live ? (!liveNetwork && !liveMessage ? 'Loading street network…' : liveMessage) : replayMessage
  const selected = recordings.find((r) => r.path === path)
  const locked = running || busy || checking

  return (
    <div className="app">
      <header className="masthead">
        <div className="brand">
          <div className="mark" aria-hidden="true">
            ⌘
          </div>
          <div>
            <h1>
              GridFlow <span style={{ color: '#8a97a6', fontWeight: 400 }}> / Observatory</span>
            </h1>
            <p className="muted">New York City · Traffic signal intelligence</p>
          </div>
        </div>
        <div className="tabs" role="tablist" aria-label="Dashboard mode">
          {[['replay', 'Replay'], ['live', 'Live Training']].map(([value, label]) => (
            <button key={value} id={`tab-${value}`} role="tab" aria-selected={mode === value} aria-controls="mode-panel" onClick={() => changeMode(value)}>
              {label}
            </button>
          ))}
        </div>
      </header>
      <div className="workspace">
        <main className="main">
          <section className="stats" aria-label="Traffic metrics">
            <div className="stat">
              <span className="label">Cars on road</span>
              <strong>{fmt(cars)}</strong>
            </div>
            <div className="stat">
              <span className="label">Demand level</span>
              <strong>{Number.isFinite(stats.demand_fraction) ? `${Math.round(stats.demand_fraction * 100)}%` : '—'}</strong>
            </div>
            <div className="stat">
              <span className="label">Avg wait / car</span>
              <strong>
                {Number.isFinite(stats.waiting_time_per_vehicle) ? stats.waiting_time_per_vehicle.toFixed(1) : '—'}{' '}
                <small>{live ? 'sec' : ''}</small>
              </strong>
            </div>
          </section>
          <div className="scene" aria-label="Interactive 3D traffic network">
            <Scene3D
              network={network}
              frame={frame}
              resetKey={trailEpoch}
              sceneKey={mode + ':' + (live ? 'midtown_east' : selected?.scenario_name)}
            />
            <div className="scene-top">
              <span className="scene-badge">{(live ? 'midtown_east' : selected?.scenario_name || 'Street network').replaceAll('_', ' ').toUpperCase()}</span>
              <span className="scene-badge">{live ? 'LIVE TRAINING' : 'RECORDED REPLAY'}</span>
            </div>
            {message && <div className="notice" role="status">{message}</div>}
            <div className="scene-bottom">
              <div className="legend">
                {Object.entries(COLORS).map(([label, color]) => (
                  <span key={label}>
                    <i className="dot" style={{ background: color }} />
                    {label}
                  </span>
                ))}
              </div>
              <span>Drag to orbit · Scroll to zoom · Right-drag to pan</span>
            </div>
          </div>
          {!live && (
            <div className="transport" aria-label="Replay playback">
              <button
                disabled={loading || (replay?.steps.length || 0) < 2}
                onClick={() => {
                  if (!playing && index === replay.steps.length - 1) {
                    setIndex(0)
                    setTrailEpoch((v) => v + 1)
                  }
                  setPlaying((v) => !v)
                }}
              >
                {playing ? 'Pause' : 'Play'}
              </button>
              <input
                aria-label="Replay position"
                type="range"
                min="0"
                max={Math.max(0, (replay?.steps.length || 0) - 1)}
                value={index}
                disabled={loading || !replay?.steps.length}
                onChange={(e) => {
                  lastTick.current = null
                  setIndex(Number(e.target.value))
                  setTrailEpoch((v) => v + 1)
                }}
              />
              <select aria-label="Playback speed" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                {[5, 15, 30, 60, 120].map((v) => (
                  <option key={v} value={v}>
                    {v}×
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="metadata">
            <span>
              Simulation time<b>{Number.isFinite(frame?.t) ? `${frame.t.toFixed(0)}s` : '—'}</b>
            </span>
            <span>
              Vehicles<b>{fmt(frame?.vehicles.length)}</b>
            </span>
            <span>
              {live ? 'Mode' : 'Controller'}<b>{live ? 'PPO · Live training' : replay?.header.controller_name || '—'}</b>
            </span>
          </div>
          {live && <Charts history={history.current} revision={revision} />}
        </main>
        <aside className="sidebar">
          <section className="panel" id="mode-panel" role="tabpanel" aria-labelledby={`tab-${mode}`}>
            {live ? (
              <LivePanel
                connection={connection}
                profile={profile}
                setProfile={setProfile}
                timesteps={timesteps}
                setTimesteps={setTimesteps}
                resume={resume}
                setResume={setResume}
                locked={locked}
                busy={busy}
                running={running}
                checking={checking}
                start={start}
                stop={stop}
                demandManual={demandManual}
                demand={demand}
                dragDemand={dragDemand}
                stats={stats}
                liveNetwork={liveNetwork}
              />
            ) : (
              <>
                <div className="panel-head">
                  <h2>Explore a recording</h2>
                </div>
                <ReplayPanel recordings={recordings} path={path} setPath={setPath} selected={selected} replay={replay} />
              </>
            )}
          </section>
        </aside>
      </div>
    </div>
  )
}
