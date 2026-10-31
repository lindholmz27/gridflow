// Canvas-2D line chart renderers for the Live Training sidebar. Not r3f/WebGL --
// these are plain <canvas> elements drawn into imperatively, same as the original
// plain-Three.js dashboard and its React/r3f prototype.

// Each series gets its OWN y-scale (step-level reward and episode-level reward are
// different units entirely -- a per-decision mean vs. a whole-episode sum -- so sharing
// one axis flattens whichever has the smaller magnitude into an invisible hairline).
// The x-axis (training timesteps) is still shared so the lines stay time-aligned.
export function drawLineChart(canvas, series) {
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  const w = canvas.width
  const h = canvas.height
  ctx.clearRect(0, 0, w, h)
  ctx.fillStyle = '#0e1419'
  ctx.fillRect(0, 0, w, h)
  const allSteps = series.flatMap((s) => s.steps)
  if (allSteps.length < 2) return
  // Subtract the window minimum so resumed lifetime timesteps fill the chart width.
  const minStep = Math.min(...allSteps)
  const maxStep = Math.max(...allSteps)
  const stepRange = maxStep - minStep || 1
  for (const { steps, values, color } of series) {
    if (values.length < 2) continue
    const minV = Math.min(...values)
    const maxV = Math.max(...values)
    const range = maxV - minV || 1
    const toXY = (step, value) => [
      ((step - minStep) / stepRange) * (w - 8) + 4,
      h - 4 - ((value - minV) / range) * (h - 8),
    ]
    ctx.strokeStyle = color
    ctx.lineWidth = 2
    ctx.beginPath()
    steps.forEach((step, i) => {
      const [x, y] = toXY(step, values[i])
      if (i === 0) ctx.moveTo(x, y)
      else ctx.lineTo(x, y)
    })
    ctx.stroke()
  }
}

export function drawSeriesLabels(canvas, series) {
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  const w = canvas.width
  const h = canvas.height
  ctx.save()
  ctx.strokeStyle = '#8a97a622'
  ctx.lineWidth = 1
  ctx.setLineDash([4, 6])
  for (const y of [4, h / 2, h - 4]) {
    ctx.beginPath()
    ctx.moveTo(4, y)
    ctx.lineTo(w - 4, y)
    ctx.stroke()
  }
  ctx.setLineDash([])
  ctx.font = '600 22px -apple-system, sans-serif'
  ctx.textBaseline = 'top'
  let y = 9
  for (const { label, values, color } of series) {
    if (values.length < 2) continue
    const min = Math.min(...values)
    const max = Math.max(...values)
    const text = `${label} ${min.toLocaleString(undefined, { maximumFractionDigits: 1 })} → ${max.toLocaleString(undefined, { maximumFractionDigits: 1 })}`
    ctx.fillStyle = '#0e1419ed'
    ctx.fillRect(7, y - 2, ctx.measureText(text).width + 14, 26)
    ctx.fillStyle = color
    ctx.fillText(text, 13, y)
    y += 28
  }
  ctx.restore()
}
