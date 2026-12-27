import dagre from "@dagrejs/dagre"
import type { Ontology } from "@/schemas/ontology"

const NODE_W = 160
const NODE_H = 48

export function entityNodeId(index: number) {
  return `entity-${index}`
}

export function relationshipEdgeId(index: number) {
  return `rel-${index}`
}

export function parseEntityNodeId(id: string) {
  const match = /^entity-(\d+)$/.exec(id)
  return match ? Number(match[1]) : null
}

export function parseRelationshipEdgeId(id: string) {
  const match = /^rel-(\d+)$/.exec(id)
  return match ? Number(match[1]) : null
}

export function nextEntityName(entities: { name: string }[]) {
  if (!entities.some((entity) => entity.name === "Entity")) return "Entity"
  let n = 2
  while (entities.some((entity) => entity.name === `Entity${n}`)) n += 1
  return `Entity${n}`
}

export function nextRelationshipName(relationships: { name: string }[]) {
  if (!relationships.some((rel) => rel.name === "RELATED_TO")) return "RELATED_TO"
  let n = 2
  while (relationships.some((rel) => rel.name === `RELATED_TO${n}`)) n += 1
  return `RELATED_TO${n}`
}

export function layoutOntology(ontology: Ontology) {
  const graph = new dagre.graphlib.Graph()
  graph.setGraph({ rankdir: "LR", nodesep: 48, ranksep: 96 })
  graph.setDefaultEdgeLabel(() => ({}))
  ontology.entities.forEach((_, index) => {
    graph.setNode(entityNodeId(index), { width: NODE_W, height: NODE_H })
  })
  ontology.relationships.forEach((rel, index) => {
    const from = ontology.entities.findIndex((entity) => entity.name === rel.from)
    const to = ontology.entities.findIndex((entity) => entity.name === rel.to)
    if (from >= 0 && to >= 0) graph.setEdge(entityNodeId(from), entityNodeId(to), { index })
  })
  dagre.layout(graph)
  const positions: Record<string, { x: number; y: number }> = {}
  ontology.entities.forEach((_, index) => {
    const node = graph.node(entityNodeId(index))
    positions[entityNodeId(index)] = {
      x: (node?.x ?? 80) - NODE_W / 2,
      y: (node?.y ?? 80) - NODE_H / 2,
    }
  })
  return positions
}

export function selectionFromIssuePath(path: string): { kind: "entity" | "relationship"; index: number } | null {
  const entity = /^entities\[(\d+)\]/.exec(path)
  if (entity) return { kind: "entity", index: Number(entity[1]) }
  const relationship = /^relationships\[(\d+)\]/.exec(path)
  if (relationship) return { kind: "relationship", index: Number(relationship[1]) }
  return null
}
