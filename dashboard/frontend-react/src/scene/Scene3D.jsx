import { Canvas } from '@react-three/fiber'
import SceneBoundary from './SceneBoundary.jsx'
import SceneContent from './SceneContent.jsx'

// The r3f <Canvas> boundary. `sceneKey` forces a remount (fresh camera framing, fresh
// trail state) when switching between Replay/Live mode or between a different
// recording's scenario -- matching the `key={mode+':'+scenario}` remount the original
// React/r3f prototype used on <SceneContent>.
export default function Scene3D({ network, frame, resetKey, sceneKey }) {
  return (
    <SceneBoundary>
      <Canvas
        camera={{ fov: 50, near: 1, far: 20000, position: [0, 1000, 500] }}
        dpr={[1, 2]}
        gl={{ antialias: true }}
        fallback={<div className="notice">WebGL is unavailable in this browser.</div>}
      >
        <color attach="background" args={['#0b0f14']} />
        {network && <SceneContent key={sceneKey} network={network} frame={frame} resetKey={resetKey} />}
      </Canvas>
    </SceneBoundary>
  )
}
