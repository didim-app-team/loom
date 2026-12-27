import { useEffect, useMemo, useState } from "react"
import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  Position,
  ReactFlow,
  getBezierPath,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react"
import type { Ontology } from "@/schemas/ontology"
import {
  entityNodeId,
  layoutOntology,
  parseEntityNodeId,
  parseRelationshipEdgeId,
  relationshipEdgeId,
} from "@/lib/ontologyGraph"
import { Button } from "@/components/ui/button"

type EntityNodeData = { label: string; onSelect: () => void; onEdit: () => void }
type RelEdgeData = { label: string; onSelect: () => void; onEdit: () => void }

function EntityNode({ data }: NodeProps<Node<EntityNodeData>>) {
  return (
    <div className="rounded-lg border bg-background px-3 py-2 shadow-sm">
      <Handle type="target" position={Position.Left} aria-label={`${data.label} 대상 핸들`} role="button" tabIndex={0} />
      <button
        type="button"
        className="nodrag nopan text-sm font-medium"
        onClick={data.onSelect}
        onDoubleClick={data.onEdit}
      >
        {data.label}
      </button>
      <Handle type="source" position={Position.Right} aria-label={`${data.label} 출발 핸들`} role="button" tabIndex={0} />
    </div>
  )
}

function RelationshipEdge({
  id,
  source,
  target,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  markerEnd,
}: EdgeProps<Edge<RelEdgeData>>) {
  const loop = source === target
  const [path, labelX, labelY] = loop
    ? [
        `M ${sourceX},${sourceY} C ${sourceX + 48},${sourceY - 88} ${targetX - 48},${targetY - 88} ${targetX},${targetY}`,
        (sourceX + targetX) / 2,
        Math.min(sourceY, targetY) - 72,
      ]
    : getBezierPath({
        sourceX,
        sourceY,
        targetX,
        targetY,
        sourcePosition,
        targetPosition,
      })
  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} />
      <EdgeLabelRenderer>
        <button
          type="button"
          className="nodrag nopan rounded bg-background px-1 text-xs underline"
          style={{ position: "absolute", transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`, pointerEvents: "all" }}
          onClick={data?.onSelect}
          onDoubleClick={data?.onEdit}
        >
          {data?.label}
        </button>
      </EdgeLabelRenderer>
    </>
  )
}

const nodeTypes = { entity: EntityNode }
const edgeTypes = { relationship: RelationshipEdge }

function FitOnCount({ count }: { count: number }) {
  const { fitView } = useReactFlow()
  useEffect(() => {
    const fit = () => {
      void fitView({ padding: 0.2 })
    }
    fit()
    window.addEventListener("resize", fit)
    return () => window.removeEventListener("resize", fit)
  }, [count, fitView])
  return null
}

export function OntologyGraphCanvas({
  ontology,
  onSelectEntity,
  onSelectRelationship,
  onEditEntity,
  onEditRelationship,
  onAddEntity,
  onConnect,
}: {
  ontology: Ontology
  onSelectEntity: (index: number) => void
  onSelectRelationship: (index: number) => void
  onEditEntity?: (index: number) => void
  onEditRelationship?: (index: number) => void
  onAddEntity: () => void
  onConnect: (from: number, to: number) => void
}) {
  const layout = useMemo(() => layoutOntology(ontology), [ontology])
  const [dragged, setDragged] = useState<Record<string, { x: number; y: number }>>({})

  const nodes: Node<EntityNodeData>[] = ontology.entities.map((entity, index) => ({
    id: entityNodeId(index),
    type: "entity",
    position: dragged[entityNodeId(index)] ?? layout[entityNodeId(index)] ?? { x: 40, y: 40 + index * 80 },
    data: {
      label: entity.name,
      onSelect: () => onSelectEntity(index),
      onEdit: () => (onEditEntity ?? onSelectEntity)(index),
    },
  }))

  const edges: Edge<RelEdgeData>[] = ontology.relationships.flatMap((rel, index) => {
    const from = ontology.entities.findIndex((entity) => entity.name === rel.from)
    const to = ontology.entities.findIndex((entity) => entity.name === rel.to)
    if (from < 0 || to < 0) return []
    return [
      {
        id: relationshipEdgeId(index),
        type: "relationship",
        source: entityNodeId(from),
        target: entityNodeId(to),
        data: {
          label: rel.name,
          onSelect: () => onSelectRelationship(index),
          onEdit: () => (onEditRelationship ?? onSelectRelationship)(index),
        },
      },
    ]
  })

  function handleConnect(connection: Connection) {
    const from = connection.source ? parseEntityNodeId(connection.source) : null
    const to = connection.target ? parseEntityNodeId(connection.target) : null
    if (from === null || to === null) return
    onConnect(from, to)
  }

  if (ontology.entities.length === 0) {
    return (
      <div className="flex h-[560px] flex-col items-start justify-center gap-3 rounded-lg border p-6">
        <p className="text-muted-foreground">표시할 엔티티가 없습니다</p>
        <Button type="button" onClick={onAddEntity}>
          엔티티 추가
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={onAddEntity}>
          엔티티 추가
        </Button>
        <p className="self-center text-sm text-muted-foreground">노드를 끌어 관계를 만들고, 클릭하면 상세를 엽니다.</p>
      </div>
      <div
        role="application"
        aria-label="온톨로지 그래프"
        className="h-[560px] w-full overflow-hidden rounded-lg border"
        style={{ width: "100%", height: 560 }}
        onDoubleClick={(event) => {
          const target = event.target as HTMLElement
          if (target.classList.contains("react-flow__pane")) onAddEntity()
        }}
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          fitView
          panOnDrag
          nodesConnectable
          onConnect={handleConnect}
          onNodeClick={(_, node) => {
            const index = parseEntityNodeId(node.id)
            if (index !== null) onSelectEntity(index)
          }}
          onNodeDoubleClick={(_, node) => {
            const index = parseEntityNodeId(node.id)
            if (index !== null) (onEditEntity ?? onSelectEntity)(index)
          }}
          onEdgeClick={(_, edge) => {
            const index = parseRelationshipEdgeId(edge.id)
            if (index !== null) onSelectRelationship(index)
          }}
          onEdgeDoubleClick={(_, edge) => {
            const index = parseRelationshipEdgeId(edge.id)
            if (index !== null) (onEditRelationship ?? onSelectRelationship)(index)
          }}
          onNodeDragStop={(_, node) => {
            setDragged((current) => ({ ...current, [node.id]: node.position }))
          }}
        >
          <FitOnCount count={ontology.entities.length + ontology.relationships.length} />
          <Background />
          <Controls />
        </ReactFlow>
      </div>
    </div>
  )
}
