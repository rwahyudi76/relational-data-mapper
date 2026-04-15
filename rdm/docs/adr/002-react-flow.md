# ADR-002: React Flow for Visual Mapping Canvas

## Status
Accepted

## Date
2025-06-01

## Context

RDM's core UX is a visual canvas where users drag-and-drop to create column mappings between source and target tables. We need a library that supports:
- Draggable nodes with custom content (table schemas)
- Connectable edges between node ports (column handles)
- Zoom/pan with minimap
- Custom edge rendering (for transformation indicators)
- High performance with 50+ nodes and 200+ edges
- Active maintenance and TypeScript support

### Options Considered

1. **React Flow** — Purpose-built node/edge graph library for React
2. **D3.js** — Low-level SVG visualization library
3. **Cytoscape.js** — Graph theory / network visualization
4. **JointJS / mxGraph** — Enterprise diagramming libraries
5. **Custom Canvas/SVG** — Build from scratch

## Decision

**React Flow** for the following reasons:

1. **Purpose-built for this use case** — Node-based editors are React Flow's primary design goal. Source-to-target mapping is a natural fit.

2. **Custom node/edge support** — Easy to create custom table nodes with column lists, connection handles per column, and transformation badges on edges.

3. **React-native** — Integrates seamlessly with React state management (Zustand recommended by React Flow team, which we already use).

4. **Performance** — Uses HTML-based nodes (not SVG), enabling CSS transitions, hover effects, and complex layouts without SVG complexity. Handles 100+ nodes smoothly.

5. **Built-in features** — Minimap, controls, background grid, snap-to-grid, keyboard shortcuts, undo/redo support — all out of the box.

6. **TypeScript first** — Full TypeScript definitions, type-safe event handlers.

7. **Active community** — 20K+ GitHub stars, regular releases, responsive maintainers.

## Consequences

### Positive
- Rapid development of the mapping canvas (weeks, not months)
- Rich interaction model (drag, connect, select, zoom, pan)
- Accessible (keyboard navigation, ARIA attributes)
- Extensible for future features (lineage graph, pipeline DAG builder)

### Negative
- Adds ~120KB to bundle (acceptable for our use case)
- Learning curve for custom node/edge rendering
- Locked into React ecosystem (no framework-agnostic option)

### Risks
- Complex custom interactions (e.g., drag column from table to another table) may require workarounds
- Mitigation: React Flow's plugin system and custom node architecture handle this well
