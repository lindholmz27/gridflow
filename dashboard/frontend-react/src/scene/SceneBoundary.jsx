import { Component } from 'react'

// Error boundary around the 3D view only, so a WebGL/geometry bug degrades to a
// message instead of taking down the entire dashboard (stats, sidebar, etc. stay usable).
export default class SceneBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      return <div className="notice">3D view unavailable: {this.state.error.message}</div>
    }
    return this.props.children
  }
}
