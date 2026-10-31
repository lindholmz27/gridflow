import { COLORS } from './geometry.js'

// A traffic signal: pole, housing, and a three-bulb head (red/yellow/green) matching
// SUMO's `state` string for that TLS -- 'G'/'g' = green, 'y'/'Y' = yellow, 'r'/'R' = red.
export default function Signal({ tls, state, center }) {
  const active = state == null ? -1 : /[Gg]/.test(state) ? 2 : /[yY]/.test(state) ? 1 : /[rR]/.test(state) ? 0 : -1
  const colors = [COLORS.stopped, COLORS.slowing, COLORS.moving]
  return (
    <group position={[tls.x - center[0], 0, tls.y - center[1]]}>
      <mesh position={[0, 4, 0]}>
        <cylinderGeometry args={[0.3, 0.4, 8, 8]} />
        <meshStandardMaterial color="#536170" roughness={0.7} />
      </mesh>
      <mesh position={[0, 9, 0]}>
        <boxGeometry args={[3.4, 8, 2.5]} />
        <meshStandardMaterial color="#141c25" roughness={0.8} />
      </mesh>
      {colors.map((color, i) => (
        <group key={color} position={[0, 11.4 - i * 2.4, 1.35]}>
          <mesh>
            <sphereGeometry args={[0.95, 12, 8]} />
            <meshBasicMaterial color={active === i ? color : '#29313a'} toneMapped={false} />
          </mesh>
          {active === i && (
            <mesh>
              <sphereGeometry args={[1.65, 12, 8]} />
              <meshBasicMaterial color={color} transparent opacity={0.16} depthWrite={false} toneMapped={false} />
            </mesh>
          )}
        </group>
      ))}
    </group>
  )
}
