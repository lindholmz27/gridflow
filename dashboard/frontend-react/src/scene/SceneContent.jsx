import { useEffect, useMemo } from 'react'
import * as THREE from 'three'
import { Bloom, EffectComposer } from '@react-three/postprocessing'
import Network from './Network.jsx'
import Vehicle from './Vehicle.jsx'
import Signal from './Signal.jsx'
import CameraRig from './CameraRig.jsx'

// Everything inside the r3f <Canvas>: lighting, fog, bloom, ground pavement, the road
// network, every vehicle for the current frame, every traffic signal, and the
// red "stopped at this light" connector lines. `network` is the static road geometry
// (from /api/scenarios/{name}/network); `frame` is one replay step or live-training
// frame -- `{t, vehicles: [[id,x,y,angle,speed,state], ...], signals: [[tlsId, state], ...]}`.
export default function SceneContent({ network, frame, resetKey }) {
  const shadowTexture = useMemo(() => {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 64
    const ctx = canvas.getContext('2d')
    const gradient = ctx.createRadialGradient(32, 32, 3, 32, 32, 32)
    gradient.addColorStop(0, 'rgba(0,0,0,.9)')
    gradient.addColorStop(0.45, 'rgba(0,0,0,.55)')
    gradient.addColorStop(1, 'rgba(0,0,0,0)')
    ctx.fillStyle = gradient
    ctx.fillRect(0, 0, 64, 64)
    return new THREE.CanvasTexture(canvas)
  }, [])

  const pavement = useMemo(() => {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 128
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = '#f0f2f4'
    ctx.fillRect(0, 0, 128, 128)
    ctx.strokeStyle = '#dce0e4'
    ctx.lineWidth = 1
    ctx.strokeRect(0.5, 0.5, 127, 127)
    const texture = new THREE.CanvasTexture(canvas)
    texture.colorSpace = THREE.SRGBColorSpace
    texture.wrapS = texture.wrapT = THREE.RepeatWrapping
    texture.repeat.set(
      Math.max(1, ((network.bounds[2] - network.bounds[0]) * 1.6) / 12),
      Math.max(1, ((network.bounds[3] - network.bounds[1]) * 1.6) / 12),
    )
    return texture
  }, [network])

  useEffect(() => () => shadowTexture.dispose(), [shadowTexture])
  useEffect(() => () => pavement.dispose(), [pavement])

  const center = useMemo(
    () => [(network.bounds[0] + network.bounds[2]) / 2, (network.bounds[1] + network.bounds[3]) / 2],
    [network],
  )
  const span = Math.max(network.bounds[2] - network.bounds[0], network.bounds[3] - network.bounds[1], 1)
  const signals = new Map(frame?.signals || [])

  const connectors = useMemo(() => {
    const points = []
    for (const [, x, y, , , state] of frame?.vehicles || []) {
      if (state !== 'stopped' || !network.tls.length) continue
      const nearest = network.tls.reduce((best, tls) =>
        (tls.x - x) ** 2 + (tls.y - y) ** 2 < (best.x - x) ** 2 + (best.y - y) ** 2 ? tls : best,
      )
      points.push(new THREE.Vector3(x - center[0], 1, y - center[1]), new THREE.Vector3(nearest.x - center[0], 1, nearest.y - center[1]))
    }
    return new THREE.BufferGeometry().setFromPoints(points)
  }, [frame, network, center])
  useEffect(() => () => connectors.dispose(), [connectors])

  return (
    <>
      <CameraRig span={span} />
      <fog attach="fog" args={['#0b0f14', span * 1.15, span * 3.2]} />
      <ambientLight color="#a9c4ed" intensity={0.65} />
      <directionalLight color="#ffd0a0" intensity={2.1} position={[-span * 0.6, span * 0.38, span * 0.3]} />
      <EffectComposer multisampling={0}>
        <Bloom intensity={0.3} luminanceThreshold={0.18} luminanceSmoothing={0.12} mipmapBlur />
      </EffectComposer>
      <mesh rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[(network.bounds[2] - network.bounds[0]) * 1.6, (network.bounds[3] - network.bounds[1]) * 1.6]} />
        <meshStandardMaterial color="#17212b" map={pavement} roughness={1} />
      </mesh>
      <Network network={network} center={center} shadowTexture={shadowTexture} />
      {(frame?.vehicles || []).map((v) => (
        <Vehicle key={v[0]} vehicle={v} center={center} resetKey={resetKey} shadowTexture={shadowTexture} />
      ))}
      {network.tls.map((tls) => (
        <Signal key={tls.id} tls={tls} state={signals.get(tls.id)} center={center} />
      ))}
      <lineSegments geometry={connectors}>
        <lineBasicMaterial color="#f87171" transparent opacity={0.22} />
      </lineSegments>
    </>
  )
}
