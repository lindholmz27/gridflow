import * as THREE from 'three'

export const COLORS = { moving: '#4ade80', slowing: '#fbbf24', stopped: '#f87171' }
export const AVENUES = new Set(['Madison Avenue', 'Park Avenue', 'Lexington Avenue', '3rd Avenue'])

// Builds a flat two-triangle-per-segment ribbon mesh along a SUMO lane's centerline
// shape. Lane width is narrowed (*.86) so adjacent lanes show a visible gap, matching
// the original plain-Three.js dashboard. Both triangle faces are rendered with
// THREE.DoubleSide in Network.jsx rather than relying on a specific winding order --
// SUMO lane shapes can wind either way depending on the lane, and an earlier version
// of this dashboard had roads go invisible from certain camera angles because of that
// (a real triangle-winding bug, fixed by rendering both faces instead of re-deriving a
// consistent winding for every lane).
export function ribbon(shape, width, center) {
  const vertices = []
  const left = []
  const right = []
  shape.forEach(([x, y], i) => {
    const prev = shape[Math.max(i - 1, 0)]
    const next = shape[Math.min(i + 1, shape.length - 1)]
    const dx = next[0] - prev[0]
    const dz = next[1] - prev[1]
    const length = Math.hypot(dx, dz) || 1
    const nx = (-dz / length) * (width / 2) * 0.86
    const nz = (dx / length) * (width / 2) * 0.86
    left.push([x - center[0] + nx, 0.05, y - center[1] + nz])
    right.push([x - center[0] - nx, 0.05, y - center[1] - nz])
  })
  for (let i = 0; i < shape.length - 1; i++) {
    vertices.push(...left[i], ...right[i], ...left[i + 1], ...left[i + 1], ...right[i], ...right[i + 1])
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3))
  geometry.computeVertexNormals()
  return geometry
}

// Deterministic pseudo-random hash used for scattering city-detail props (poles,
// parked cars, window lights, building massing) so the same network always produces
// the same-looking city rather than a different one every render.
export function seeded(x, z, salt = 0) {
  let n = Math.imul(Math.round(x * 10), 374761393) ^ Math.imul(Math.round(z * 10), 668265263) ^ salt
  n = Math.imul(n ^ (n >>> 13), 1274126177)
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296
}
