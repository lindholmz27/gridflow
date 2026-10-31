import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './styles.css'

// Deliberately NOT wrapped in <React.StrictMode> -- this app manages a WebSocket and
// polling timers imperatively in effects (see App.jsx), and StrictMode's dev-only
// double-invoke of effects would open the training-stream socket twice and double-fire
// the initial recordings/network fetches. The original plain-Three.js and CDN/Babel
// React prototypes this was ported from both ran without StrictMode too.
createRoot(document.getElementById('root')).render(<App />)
