import { useEffect, useMemo } from 'react'
import * as THREE from 'three'

// A floating text sprite for a named avenue/street, rendered via a canvas texture
// (three.js has no built-in text geometry, and this is cheap/crisp enough for a
// handful of labels per network).
export default function StreetLabel({ name, position }) {
  const texture = useMemo(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 512
    canvas.height = 96
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = 'rgba(11,15,20,.75)'
    ctx.fillRect(0, 0, 512, 96)
    ctx.font = 'bold 44px -apple-system, sans-serif'
    ctx.fillStyle = '#e6edf3'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(name, 256, 48)
    return new THREE.CanvasTexture(canvas)
  }, [name])

  useEffect(() => () => texture.dispose(), [texture])

  return (
    <sprite position={position} scale={[44, 8.25, 1]}>
      <spriteMaterial map={texture} depthWrite={false} transparent />
    </sprite>
  )
}
