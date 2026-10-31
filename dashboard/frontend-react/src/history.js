// Rolling chart history for the Live Training tab. Kept as plain arrays (not React
// state) because a new frame arrives multiple times a second -- pushing through
// setState on every frame would mean a full React re-render per point. Charts.jsx
// instead re-reads this mutable object imperatively whenever `revision` changes.
export const MAX_CHART_POINTS = 300
export const EFFICIENCY_SMOOTHING_WINDOW = 15

export function freshHistory() {
  return { steps: [], reward: [], episodeSteps: [], episode: [], wait: [], smoothed: [] }
}

// Caps every series to its most recent MAX_CHART_POINTS so the charts scroll forward
// as a session runs instead of continually rescaling the whole history.
export function trimToWindow(...arrays) {
  const excess = arrays[0].length - MAX_CHART_POINTS
  if (excess > 0) {
    for (const array of arrays) array.splice(0, excess)
  }
}

export function appendHistory(history, msg) {
  history.steps.push(msg.timesteps)
  history.reward.push(msg.step_reward_mean)
  history.wait.push(msg.waiting_time_per_vehicle)
  const recent = history.wait.slice(-EFFICIENCY_SMOOTHING_WINDOW)
  history.smoothed.push(recent.reduce((sum, v) => sum + v, 0) / recent.length)
  trimToWindow(history.steps, history.reward, history.wait, history.smoothed)
  if (msg.episode_reward_mean != null) {
    history.episodeSteps.push(msg.timesteps)
    history.episode.push(msg.episode_reward_mean)
    trimToWindow(history.episodeSteps, history.episode)
  }
}
