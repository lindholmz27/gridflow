import { useEffect, useRef } from 'react'
import * as THREE from 'three'
import { COLORS } from './geometry.js'

// A single moving vehicle: a box body, a soft ground-shadow decal, and a short trail
// line of its last 10 positions. Keyed by vehicle id (not array index) in SceneContent
// so React itself keeps each trail attached to the SAME vehicle across frames -- the
// per-step vehicle list order from the backend isn't stable.
export default function Vehicle({ vehicle, center, resetKey, shadowTexture }) {
  const trail = useRef([])
  const line = useRef()
  const [, x, y, angle, , state] = vehicle
  const color = COLORS[state] || '#8a97a6'

  // A new replay scrub / live-training run gets a fresh resetKey (see trailEpoch in
  // App.jsx) so trails don't visually "teleport" across a jump in time.
  useEffect(() => {
    trail.current = []
  }, [resetKey])

  // eslint-disable-next-line react-hooks/exhaustive-deps -- `x`/`y` are destructured from
  // `vehicle`, which is already a dependency and gets a new array identity every frame.
  useEffect(() => {
    trail.current.push(new THREE.Vector3(x - center[0], 0.3, y - center[1]))
    if (trail.current.length > 10) trail.current.shift()
    const geometry = new THREE.BufferGeometry().setFromPoints(trail.current)
    const previous = line.current.geometry
    line.current.geometry = geometry
    previous.dispose()
    return () => geometry.dispose()
  }, [vehicle, center, resetKey])

  return (
    <group>
      <mesh position={[x - center[0], 0.14, y - center[1]]} rotation={[-Math.PI / 2, 0, (-angle * Math.PI) / 180]}>
        <planeGeometry args={[6.5, 4]} />
        <meshBasicMaterial map={shadowTexture} transparent opacity={0.5} depthWrite={false} toneMapped={false} />
      </mesh>
      <mesh position={[x - center[0], 1, y - center[1]]} rotation={[0, (-angle * Math.PI) / 180, 0]}>
        <boxGeometry args={[4, 2, 2]} />
        <meshBasicMaterial color={color} toneMapped={false} />
      </mesh>
      <line ref={line}>
        <bufferGeometry />
        <lineBasicMaterial color={color} transparent opacity={0.45} />
      </line>
    </group>
  )
}
