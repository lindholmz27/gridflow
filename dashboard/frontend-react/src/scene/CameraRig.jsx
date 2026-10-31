import { useEffect } from 'react'
import { useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'

// Frames the camera on the network once its span (bounding-box size) is known, then
// hands control to drei's OrbitControls for drag-to-orbit / scroll-to-zoom / right-drag
// to pan, same as the plain-Three.js dashboard's OrbitControls setup.
export default function CameraRig({ span }) {
  const { camera } = useThree()

  useEffect(() => {
    camera.position.set(0, span * 0.72, span * 0.92)
    camera.lookAt(0, 0, 0)
    camera.updateProjectionMatrix()
  }, [camera, span])

  return <OrbitControls makeDefault enableDamping minDistance={span * 0.1} maxDistance={span * 2.5} target={[0, 0, 0]} />
}
