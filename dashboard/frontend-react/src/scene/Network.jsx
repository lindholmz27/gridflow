import { memo, useEffect, useMemo } from 'react'
import * as THREE from 'three'
import { AVENUES, ribbon, seeded } from './geometry.js'
import CityInstances from './CityInstances.jsx'
import StreetLabel from './StreetLabel.jsx'

// Renders the static road network: lane ribbons plus procedurally-scattered city detail
// (lane markings, curbs, poles/streetlights, parked cars, buildings, windows, rooftop
// clutter, crosswalks, and building drop-shadows). All of this is derived purely from
// the network's edge/lane geometry -- nothing here depends on live vehicle data, which
// is why it's memoized separately from SceneContent and only recomputes when the
// network itself changes.
const Network = memo(function Network({ network, center, shadowTexture }) {
  const roads = useMemo(
    () =>
      network.edges.flatMap((edge) =>
        edge.lanes
          .filter((l) => l.shape.length > 1)
          .map((lane) => ({
            id: lane.id,
            geometry: ribbon(lane.shape, lane.width, center),
            color: AVENUES.has(edge.name) ? '#4a5d73' : edge.name ? '#33404e' : '#262f39',
          })),
      ),
    [network, center],
  )

  const details = useMemo(() => {
    const segments = []
    const markings = []
    const curbs = []
    const buildings = []
    const windows = []
    const poles = []
    const globes = []
    const rooftops = []
    const parked = []
    const shadows = []
    const box = (list, x, z, y, w, h, d, angle, color) =>
      list.push({ position: [x - center[0], y, z - center[1]], scale: [w, h, d], angle, color })

    for (const edge of network.edges) {
      const lanes = edge.lanes.filter((l) => l.shape.length > 1)
      lanes.forEach((lane, laneIndex) => {
        for (let i = 1; i < lane.shape.length; i++) {
          const [ax, az] = lane.shape[i - 1]
          const [bx, bz] = lane.shape[i]
          const length = Math.hypot(bx - ax, bz - az)
          if (length < 0.01) continue
          const dx = (bx - ax) / length
          const dz = (bz - az) / length
          const nx = -dz
          const nz = dx
          const angle = -Math.atan2(dz, dx)
          segments.push({
            ax, az, bx, bz, length, width: lane.width, dx, dz, nx, nz, angle,
            outer: laneIndex === 0 || laneIndex === lanes.length - 1,
          })
          for (const side of [-1, 1]) {
            const outer = side === -1 ? laneIndex === 0 : laneIndex === lanes.length - 1
            const offset = side * lane.width * 0.43
            if (outer) {
              box(markings, (ax + bx) / 2 + nx * offset, (az + bz) / 2 + nz * offset, 0.09, length, 0.025, 0.16, angle, '#91a2ad')
              box(curbs, (ax + bx) / 2 + nx * (offset + side * 0.5), (az + bz) / 2 + nz * (offset + side * 0.5), 0.22, length, 0.34, 0.65, angle, '#52616c')
              for (let t = 13 + seeded(ax, az, 61) * 8; t < length - 12; t += 35 + seeded(ax, az, 67) * 9) {
                const x = ax + dx * t + nx * (offset + side * 3.5)
                const z = az + dz * t + nz * (offset + side * 3.5)
                box(poles, x, z, 4.5, 0.24, 9, 0.24, angle, '#58636d')
                box(globes, x, z, 9.25, 0.65, 0.65, 0.65, 0, '#b7a286')
              }
              for (let t = 11 + seeded(ax, az, 71) * 5; t < length - 10; t += 10) {
                if (seeded(ax + dx * t, az + dz * t, 73) < 0.48) continue
                const x = ax + dx * t + nx * (offset + side * 1.9)
                const z = az + dz * t + nz * (offset + side * 1.9)
                box(parked, x, z, 0.82, 3.8, 1.5, 1.65, angle, ['#46505b', '#4e5559', '#55534f'][Math.floor(seeded(x, z, 83) * 3)])
              }
            } else if (side === 1) {
              for (let t = 3; t < length - 2; t += 9) {
                const dash = Math.min(3, length - 2 - t)
                box(markings, ax + dx * (t + dash / 2) + nx * offset, az + dz * (t + dash / 2) + nz * offset, 0.1, dash, 0.025, 0.18, angle, '#adac93')
              }
            }
          }
        }
      })
    }

    const clearance = (x, z, r) =>
      segments.every((seg) => {
        const t = Math.max(0, Math.min(seg.length, (x - seg.ax) * seg.dx + (z - seg.az) * seg.dz))
        return Math.hypot(x - seg.ax - seg.dx * t, z - seg.az - seg.dz * t) > r + seg.width / 2 + 3
      })

    for (const seg of segments.filter((s) => s.outer && s.length > 28)) {
      for (let t = 18; t < seg.length - 14; t += 32) {
        for (const side of [-1, 1]) {
          const x0 = seg.ax + seg.dx * t
          const z0 = seg.az + seg.dz * t
          const w = 14 + seeded(x0, z0, 11) * 8
          const d = 12 + seeded(x0, z0, 23) * 8
          const radius = Math.hypot(w, d) / 2
          const offset = seg.width / 2 + radius + 7
          const x = x0 + seg.nx * side * offset
          const z = z0 + seg.nz * side * offset
          if (
            !clearance(x, z, radius) ||
            buildings.some((b) => Math.hypot(x - center[0] - b.position[0], z - center[1] - b.position[2]) < radius + b.radius + 4)
          ) {
            continue
          }
          const h = 12 + Math.pow(seeded(x, z, 37), 1.6) * 54
          const color = new THREE.Color().setHSL(0.57 + seeded(x, z, 41) * 0.05, 0.12, 0.19 + seeded(x, z, 53) * 0.12)
          box(buildings, x, z, h / 2, w, h, d, seg.angle, color)
          buildings.at(-1).radius = radius
          shadows.push({ position: [x - center[0], 0.035, z - center[1]], scale: [w * 1.65, d * 1.65, 1], angle: seg.angle, color: '#000000' })
          if (h > 32 && seeded(x, z, 101) > 0.3) {
            const count = 1 + Math.floor(seeded(x, z, 103) * 3)
            for (let roof = 0; roof < count; roof++) {
              const localX = (roof - (count - 1) / 2) * w * 0.23
              const localZ = (seeded(x, z, 107 + roof) - 0.5) * d * 0.35
              const rh = roof === 0 ? 2 + seeded(x, z, 113) * 3 : 1.2
              box(
                rooftops,
                x + seg.dx * localX + seg.nx * localZ,
                z + seg.dz * localX + seg.nz * localZ,
                h + rh / 2,
                roof === 0 ? 3 : 2.8,
                rh,
                2.8,
                seg.angle,
                '#46515b',
              )
            }
          }
          for (let floor = 6; floor < h - 2; floor += 7) {
            if (seeded(x, z, Math.round(floor) * 79) < 0.45) continue
            const localX = (seeded(x, z, Math.round(floor) * 97) - 0.5) * w * 0.65
            box(
              windows,
              x + seg.dx * localX - seg.nx * (d / 2 + 0.06),
              z + seg.dz * localX - seg.nz * (d / 2 + 0.06),
              floor,
              1.2,
              0.65,
              0.12,
              seg.angle,
              '#b5a17c',
            )
          }
        }
      }
    }

    const crossings = new Set()
    for (const tls of network.tls) {
      for (const seg of segments) {
        for (const [x, z, sign] of [[seg.ax, seg.az, 1], [seg.bx, seg.bz, -1]]) {
          if (Math.hypot(x - tls.x, z - tls.y) > 30) continue
          const key = `${Math.round(x / 2)},${Math.round(z / 2)},${Math.round(seg.angle * 10)}`
          if (crossings.has(key)) continue
          crossings.add(key)
          for (let t = 1; t < 5; t += 1.4) {
            box(markings, x + seg.dx * t * sign, z + seg.dz * t * sign, 0.12, 0.65, 0.025, seg.width * 0.78, seg.angle, '#bbc1bd')
          }
        }
      }
    }

    return { markings, curbs, buildings, windows, poles, globes, rooftops, parked, shadows }
  }, [network, center])

  const labels = useMemo(() => {
    const byName = new Map()
    for (const edge of network.edges) {
      const lane = edge.lanes.filter((l) => l.shape.length > 1).at(-1)
      if (!edge.name || !lane) continue
      if (!byName.has(edge.name)) byName.set(edge.name, [])
      byName.get(edge.name).push(lane.shape[Math.floor(lane.shape.length / 2)])
    }
    return Array.from(byName, ([name, points]) => ({
      name,
      position: [
        points.reduce((sum, p) => sum + p[0], 0) / points.length - center[0],
        14,
        points.reduce((sum, p) => sum + p[1], 0) / points.length - center[1],
      ],
    }))
  }, [network, center])

  useEffect(() => () => roads.forEach((r) => r.geometry.dispose()), [roads])

  return (
    <group>
      {roads.map((road) => (
        <mesh key={road.id} geometry={road.geometry}>
          {/* SUMO lane winding varies; both faces must remain visible from the orbit camera. */}
          <meshStandardMaterial color={road.color} roughness={0.96} side={THREE.DoubleSide} />
        </mesh>
      ))}
      <CityInstances items={details.shadows} shape="plane" map={shadowTexture} opacity={0.42} />
      <CityInstances items={details.poles} />
      <CityInstances items={details.globes} shape="sphere" windows />
      <CityInstances items={details.rooftops} />
      <CityInstances items={details.parked} />
      <CityInstances items={details.curbs} />
      <CityInstances items={details.markings} />
      <CityInstances items={details.buildings} opacity={0.55} />
      <CityInstances items={details.windows} windows />
      {labels.map((label) => (
        <StreetLabel key={label.name} {...label} />
      ))}
    </group>
  )
})

export default Network
