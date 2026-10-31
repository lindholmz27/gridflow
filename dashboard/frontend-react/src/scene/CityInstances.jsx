import { useEffect, useRef } from 'react'
import * as THREE from 'three'

// Renders a batch of simple city-detail props (building blocks, poles, parked cars,
// window lights, pavement shadows, rooftop clutter) as one instanced mesh, since there
// can be hundreds of these per network and one draw call each would be wasteful.
// `items` is a flat list of {position, scale, angle, color} -- see SceneContent.jsx's
// `details` builder for how these are generated from the road network geometry.
export default function CityInstances({ items, windows = false, opacity = 1, shape = 'box', map = null }) {
  const ref = useRef()

  useEffect(() => {
    const dummy = new THREE.Object3D()
    const color = new THREE.Color()
    items.forEach((item, i) => {
      dummy.position.set(...item.position)
      dummy.rotation.set(
        shape === 'plane' ? -Math.PI / 2 : 0,
        shape === 'plane' ? 0 : item.angle || 0,
        shape === 'plane' ? item.angle || 0 : 0,
      )
      dummy.scale.set(...item.scale)
      dummy.updateMatrix()
      ref.current.setMatrixAt(i, dummy.matrix)
      ref.current.setColorAt(i, color.set(item.color))
    })
    ref.current.instanceMatrix.needsUpdate = true
    if (ref.current.instanceColor) ref.current.instanceColor.needsUpdate = true
    ref.current.computeBoundingSphere()
  }, [items, shape])

  return (
    <instancedMesh ref={ref} args={[null, null, items.length]}>
      {shape === 'plane' ? (
        <planeGeometry />
      ) : shape === 'sphere' ? (
        <sphereGeometry args={[1, 8, 6]} />
      ) : (
        <boxGeometry args={[1, 1, 1]} />
      )}
      {map ? (
        <meshBasicMaterial map={map} transparent opacity={opacity} depthWrite={false} toneMapped={false} />
      ) : windows ? (
        <meshBasicMaterial toneMapped={false} />
      ) : (
        <meshStandardMaterial
          roughness={0.9}
          metalness={0.08}
          transparent={opacity < 1}
          opacity={opacity}
          depthWrite={opacity >= 1}
        />
      )}
    </instancedMesh>
  )
}
