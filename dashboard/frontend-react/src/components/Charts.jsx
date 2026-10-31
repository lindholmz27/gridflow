import { useEffect, useRef } from 'react'
import { drawLineChart, drawSeriesLabels } from '../charts.js'

const fmt = (n) => (Number.isFinite(n) ? n.toLocaleString() : '—')

// Two canvas-2d charts for the Live Training tab: PPO reward (step mean + episode
// mean, each own scale) and waiting-time efficiency (raw + 15-step rolling average).
// `history` is the mutable ref object from App.jsx (see history.js); `revision` is a
// plain counter bumped on every frame so this effect re-draws without `history` itself
// needing to be new-identity React state.
export default function Charts({ history, revision }) {
  const reward = useRef()
  const efficiency = useRef()

  useEffect(() => {
    drawLineChart(reward.current, [
      { steps: history.steps, values: history.reward, color: '#4ade8099' },
      { steps: history.episodeSteps, values: history.episode, color: '#60a5fa' },
    ])
    drawLineChart(efficiency.current, [
      { steps: history.steps, values: history.wait, color: '#f472b680' },
      { steps: history.steps, values: history.smoothed, color: '#f472b6' },
    ])
    drawSeriesLabels(reward.current, [
      { label: 'Step', values: history.reward, color: '#4ade80' },
      { label: 'Episode', values: history.episode, color: '#60a5fa' },
    ])
    drawSeriesLabels(efficiency.current, [
      { label: 'Raw', values: history.wait, color: '#f472b6cc' },
      { label: 'Avg', values: history.smoothed, color: '#f472b6' },
    ])
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `history` is a mutable ref object; `revision` is what signals a redraw.
  }, [history, revision])

  const minBound = history.steps.length || history.episodeSteps.length ? Math.min(...history.steps, ...history.episodeSteps) : NaN
  const maxBound = history.steps.length || history.episodeSteps.length ? Math.max(...history.steps, ...history.episodeSteps) : NaN

  return (
    <section className="panel" aria-label="Training charts">
      <div className="panel-head">
        <h2>PPO learning &amp; efficiency</h2>
        <span className="muted">Last 300 points</span>
      </div>
      <div className="charts-row">
        <div className="chart-block">
          <h2>
            Reward <span className="muted">· the PPO objective, &minus;waiting time</span>
          </h2>
          <div className="chart-legend">
            <span style={{ color: '#4ade80' }}>● Step mean</span>
            <span style={{ color: '#60a5fa' }}>● Episode mean</span>
          </div>
          <canvas
            className="chart"
            ref={reward}
            width="680"
            height="224"
            role="img"
            aria-label="Step mean and episode mean reward over training timesteps, each on its own scale"
          />
          <div className="chart-footer">
            <span>{fmt(minBound)}</span>
            <span>Training timesteps</span>
            <span>{fmt(maxBound)}</span>
          </div>
        </div>
        <div className="chart-block">
          <h2>
            Waiting per car <span className="muted">· seconds, lower is better</span>
          </h2>
          <div className="chart-legend">
            <span style={{ color: '#f472b680' }}>● Raw</span>
            <span style={{ color: '#f472b6' }}>● 15-step average</span>
          </div>
          <canvas
            className="chart"
            ref={efficiency}
            width="680"
            height="224"
            role="img"
            aria-label="Raw and 15-step average waiting time per vehicle"
          />
          <div className="chart-footer">
            <span>{fmt(history.steps[0])}</span>
            <span>Training timesteps</span>
            <span>{fmt(history.steps.at(-1))}</span>
          </div>
        </div>
      </div>
      {!history.steps.length && <p className="empty-chart">Charts populate as new training frames arrive.</p>}
    </section>
  )
}
