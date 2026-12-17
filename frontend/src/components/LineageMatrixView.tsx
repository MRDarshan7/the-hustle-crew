import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  getBezierPath,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import {
  AlertTriangle,
  Check,
  MessageSquare,
  Plus,
  UserPlus,
  X,
} from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { addMissingCoHeir, getCase, updateCoHeir } from "../api";
import type {
  CaseDetail,
  CoHeirCreateRequest,
  CoHeirDiscussionStatus,
  HeirStatus,
  LegalHeirRecord,
  TitleLineageEdge,
  TitleLineageEdgeType,
  TitleLineageNode,
} from "../types";
import {
  DISCUSSION_STATUS_LABELS,
  HEIR_STATUS_LABELS,
  SILO_LABELS,
  readinessBadgeClasses,
} from "../utils/display";

interface LineageMatrixViewProps {
  activeCase: CaseDetail;
  onCaseUpdated: (updated: CaseDetail) => void;
}

interface LineageNodeData extends Record<string, unknown> {
  rawNode: TitleLineageNode;
  yearsUnmutated?: number | null;
}

const EDGE_COLORS: Record<
  TitleLineageEdgeType,
  { stroke: string; dashed: boolean; label: string }
> = {
  REGISTERED_TRANSFER: {
    stroke: "#1F5132",
    dashed: false,
    label: "Registered Transfer",
  },
  INFORMAL_ORAL_TRANSFER: {
    stroke: "#991B1B",
    dashed: true,
    label: "Informal / Oral Transfer",
  },
  DISPUTED_SPLIT: {
    stroke: "#991B1B",
    dashed: true,
    label: "Disputed Split / Claim",
  },
  INHERITANCE_PENDING_MUTATION: {
    stroke: "#B45309",
    dashed: false,
    label: "Inheritance / Pending Mutation",
  },
  MORTGAGE_ENCUMBRANCE: {
    stroke: "#433878",
    dashed: false,
    label: "Mortgage Encumbrance",
  },
  GPA_AUTHORIZATION: {
    stroke: "#433878",
    dashed: true,
    label: "GPA Authorization",
  },
};

function LineageNodeCard({ data }: NodeProps<Node<LineageNodeData>>) {
  const { rawNode, yearsUnmutated } = data;
  const showUnmutatedBadge =
    yearsUnmutated != null &&
    yearsUnmutated > 0 &&
    (rawNode.event_type.toLowerCase().includes("patta") ||
      rawNode.event_type.toLowerCase().includes("mutation") ||
      rawNode.event_type.toLowerCase().includes("death") ||
      rawNode.label.toLowerCase().includes("unmutated"));

  return (
    <div
      className={`w-[240px] rounded-2xl border bg-white p-3.5 shadow-soft ${
        rawNode.risk_flag || !rawNode.is_registered
          ? "border-[#FCA5A5]"
          : "border-[#C5DAC5]"
      }`}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-2.5 !w-2.5 !border-white !bg-[#78716C]"
      />
      <div className="flex items-center justify-between gap-2">
        <span className="rounded-full bg-[#F6F4EE] px-2 py-0.5 text-[10px] font-semibold text-[#78716C] tabular-nums">
          {rawNode.event_date || "Undated"}
        </span>
        <span
          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
            rawNode.is_registered
              ? "border-[#C5DAC5] bg-[#E8EFE8] text-[#1F5132]"
              : "border-[#FCA5A5] bg-[#FEE2E2] text-[#991B1B]"
          }`}
        >
          {rawNode.is_registered ? "Registered" : "Unregistered"}
        </span>
      </div>

      <p className="mt-2 text-xs font-semibold leading-snug text-[#292524]">
        {rawNode.label}
      </p>

      {rawNode.parties.length > 0 && (
        <p className="mt-1.5 truncate text-[11px] text-[#78716C]">
          {rawNode.parties.join(", ")}
        </p>
      )}

      <div className="mt-2 flex flex-wrap gap-1">
        {rawNode.source_alias && (
          <span className="rounded-full border border-[#E7E5E4] bg-[#FDFCF8] px-2 py-0.5 text-[10px] text-[#78716C] tabular-nums">
            {rawNode.source_alias}
          </span>
        )}
        {showUnmutatedBadge && (
          <span className="rounded-full border border-[#FCD34D] bg-[#FEF3C7] px-2 py-0.5 text-[10px] font-semibold text-[#92400E] tabular-nums">
            {yearsUnmutated} yrs unmutated
          </span>
        )}
      </div>

      <Handle
        type="source"
        position={Position.Right}
        className="!h-2.5 !w-2.5 !border-white !bg-[#292524]"
      />
    </div>
  );
}

const nodeTypes = { lineageCard: LineageNodeCard };

interface LineageEdgeData extends Record<string, unknown> {
  rawEdge: TitleLineageEdge;
  stroke: string;
  dashed: boolean;
  onInspect: (edge: TitleLineageEdge) => void;
}

function LineageEdgeCard({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  markerEnd,
  style,
  data,
}: EdgeProps<Edge<LineageEdgeData>>) {
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
  });

  const relationText = data?.rawEdge?.relation ?? "";

  return (
    <>
      <BaseEdge id={id} path={edgePath} markerEnd={markerEnd} style={style} />
      {relationText && (
        <EdgeLabelRenderer>
          <button
            type="button"
            title={relationText}
            onClick={(ev) => {
              ev.stopPropagation();
              if (data?.rawEdge && data?.onInspect) {
                data.onInspect(data.rawEdge);
              }
            }}
            style={{
              position: "absolute",
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              pointerEvents: "all",
              zIndex: 20,
            }}
            className="nodrag nopan max-w-[180px] cursor-pointer rounded-xl border border-[#E7E5E4] bg-[#FDFCF8]/95 px-2.5 py-1 text-center text-[11px] font-medium leading-tight text-[#292524] shadow-sm transition-colors hover:border-[#292524]"
          >
            <span className="line-clamp-2 break-words">{relationText}</span>
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const edgeTypes = { lineageEdge: LineageEdgeCard };

function extractYearNum(dateStr?: string | null): number {
  if (!dateStr) return 9999;
  const m = dateStr.match(/\b(19|20)\d{2}\b/);
  return m ? Number(m[0]) : 9999;
}

export function LineageMatrixView({
  activeCase,
  onCaseUpdated,
}: LineageMatrixViewProps) {
  const [subTab, setSubTab] = useState<"graph" | "matrix" | "heirs">("graph");
  const [inspectedNode, setInspectedNode] = useState<TitleLineageNode | null>(
    null
  );
  const [inspectedEdge, setInspectedEdge] = useState<TitleLineageEdge | null>(
    null
  );
  const [expandedBriefHeirId, setExpandedBriefHeirId] = useState<string | null>(
    null
  );
  const [noteDrafts, setNoteDrafts] = useState<Record<string, string>>({});
  const [savingHeirId, setSavingHeirId] = useState<string | null>(null);
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [heirError, setHeirError] = useState<string | null>(null);

  // Add Missing Co-Heir form state
  const [newName, setNewName] = useState("");
  const [newRel, setNewRel] = useState("");
  const [newStatus, setNewStatus] = useState<HeirStatus>("LIVING_ABSENT_DOMESTIC");
  const [newShare, setNewShare] = useState("");
  const [newLang, setNewLang] = useState<"en" | "ta">("ta");
  const [newNotes, setNewNotes] = useState("");
  const [addingHeir, setAddingHeir] = useState(false);

  const lineage = activeCase.latest_audit?.lineage_graph;
  const matrix = activeCase.latest_audit?.register_matrix;
  const discrepancies = activeCase.latest_audit?.discrepancies ?? [];

  const spellingMismatchChips = useMemo(
    () =>
      discrepancies
        .filter((d) => d.category === "NAME_SPELLING_MISMATCH")
        .map((d) => d.summary),
    [discrepancies]
  );

  // Deterministic layered column layout so nodes never stack on each other
  const { rfNodes, rfEdges } = useMemo(() => {
    const rawNodes = lineage?.nodes ?? [];
    const sorted = [...rawNodes].sort(
      (a, b) => extractYearNum(a.event_date) - extractYearNum(b.event_date)
    );

    const byYearBucket = new Map<number, TitleLineageNode[]>();
    for (const n of sorted) {
      const y = extractYearNum(n.event_date);
      const list = byYearBucket.get(y) ?? [];
      list.push(n);
      byYearBucket.set(y, list);
    }

    const nodes: Node<LineageNodeData>[] = [];
    let colIdx = 0;
    for (const [, group] of byYearBucket.entries()) {
      group.forEach((rawNode, rowIdx) => {
        nodes.push({
          id: rawNode.node_id,
          type: "lineageCard",
          position: { x: colIdx * 450, y: rowIdx * 195 },
          data: {
            rawNode,
            yearsUnmutated: lineage?.years_unmutated,
          },
        });
      });
      colIdx += 1;
    }

    const edges: Edge<LineageEdgeData>[] = (lineage?.edges ?? []).map((e, idx) => {
      const styleMeta =
        EDGE_COLORS[e.edge_type] ?? EDGE_COLORS.REGISTERED_TRANSFER;
      return {
        id: `e-${e.source_node_id}-${e.target_node_id}-${idx}`,
        type: "lineageEdge",
        source: e.source_node_id,
        target: e.target_node_id,
        animated: styleMeta.dashed,
        style: {
          stroke: styleMeta.stroke,
          strokeWidth: 2,
          strokeDasharray: styleMeta.dashed ? "6 4" : undefined,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: styleMeta.stroke,
        },
        data: {
          rawEdge: e,
          stroke: styleMeta.stroke,
          dashed: styleMeta.dashed,
          onInspect: (edge) => {
            setInspectedNode(null);
            setInspectedEdge(edge);
          },
        },
      };
    });

    return { rfNodes: nodes, rfEdges: edges };
  }, [lineage]);

  const handlePatchHeir = async (
    heir: LegalHeirRecord,
    updates: {
      consent_obtained?: boolean;
      discussion_status?: CoHeirDiscussionStatus;
      notes?: string;
    }
  ) => {
    setSavingHeirId(heir.heir_id);
    setHeirError(null);
    try {
      await updateCoHeir(activeCase.case_id, heir.heir_id, updates);
      const refreshed = await getCase(activeCase.case_id);
      onCaseUpdated(refreshed);
    } catch (err) {
      setHeirError(
        err instanceof Error ? err.message : "Failed to update co-heir."
      );
    } finally {
      setSavingHeirId(null);
    }
  };

  const handleAddHeirSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!newName.trim() || !newRel.trim()) return;
    setAddingHeir(true);
    setHeirError(null);
    const payload: CoHeirCreateRequest = {
      name: newName.trim(),
      relationship: newRel.trim(),
      status: newStatus,
      estimated_share_label: newShare.trim() || null,
      preferred_language: newLang,
      notes: newNotes.trim() || null,
    };
    try {
      await addMissingCoHeir(activeCase.case_id, payload);
      const refreshed = await getCase(activeCase.case_id);
      onCaseUpdated(refreshed);
      setNewName("");
      setNewRel("");
      setNewShare("");
      setNewNotes("");
      setAddModalOpen(false);
    } catch (err) {
      setHeirError(
        err instanceof Error ? err.message : "Failed to add missing co-heir."
      );
    } finally {
      setAddingHeir(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 pb-20 pt-6 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-[22px] font-medium tracking-tight text-[#292524]">
            Title Lineage, Register Matrix & Co-Heirs
          </h2>
          <p className="text-xs text-[#78716C]">
            Inspect chronological transfers, cross-register mismatches, and co-heir participation.
          </p>
        </div>

        <div className="inline-flex rounded-full border border-[#E7E5E4] bg-white p-1 shadow-sm">
          {(
            [
              { id: "graph", label: "Lineage Graph" },
              { id: "matrix", label: "Register Matrix" },
              {
                id: "heirs",
                label: `Co-Heirs (${activeCase.co_heirs.length})`,
              },
            ] as Array<{ id: "graph" | "matrix" | "heirs"; label: string }>
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setSubTab(t.id)}
              className={`rounded-full px-4 py-1.5 text-xs font-medium transition-colors ${
                subTab === t.id
                  ? "bg-[#292524] text-white"
                  : "text-[#78716C] hover:text-[#292524]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Sub-tab 1: Chain-of-Title React Flow Graph */}
      {subTab === "graph" && (
        <section className="space-y-4">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <div className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft lg:col-span-9">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#78716C]">
                  {Object.entries(EDGE_COLORS).map(([key, meta]) => (
                    <span key={key} className="inline-flex items-center gap-1.5">
                      <span
                        className="inline-block h-0.5 w-4"
                        style={{
                          backgroundColor: meta.stroke,
                          borderTop: meta.dashed
                            ? `2px dashed ${meta.stroke}`
                            : undefined,
                        }}
                      />
                      <span>{meta.label}</span>
                    </span>
                  ))}
                </div>

                {lineage?.years_unmutated != null && (
                  <span className="rounded-full border border-[#FCA5A5] bg-[#FEE2E2] px-3 py-0.5 text-xs font-semibold text-[#991B1B] tabular-nums">
                    Unmutated for {lineage.years_unmutated} years
                  </span>
                )}
              </div>

              {rfNodes.length === 0 ? (
                <div className="flex h-[420px] items-center justify-center rounded-2xl bg-[#F6F4EE] text-sm text-[#78716C]">
                  No lineage graph available yet. Run the pipeline first.
                </div>
              ) : (
                <div className="h-[460px] w-full overflow-hidden rounded-2xl border border-[#E7E5E4] bg-[#FDFCF8]">
                  <ReactFlow
                    nodes={rfNodes}
                    edges={rfEdges}
                    nodeTypes={nodeTypes}
                    edgeTypes={edgeTypes}
                    fitView
                    fitViewOptions={{ padding: 0.22 }}
                    onNodeClick={(_, node) => {
                      setInspectedEdge(null);
                      setInspectedNode(node.data.rawNode);
                    }}
                    onEdgeClick={(_, edge) => {
                      setInspectedNode(null);
                      setInspectedEdge(edge.data?.rawEdge ?? null);
                    }}
                  >
                    <Background color="#E7E5E4" gap={20} />
                    <Controls />
                    <MiniMap
                      nodeColor={() => "#FFB7B2"}
                      maskColor="rgba(253, 252, 248, 0.7)"
                    />
                  </ReactFlow>
                </div>
              )}
            </div>

            {/* Inspector Drawer */}
            <aside className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft lg:col-span-3">
              <h3 className="text-sm font-semibold text-[#292524]">
                Node / Edge Inspector
              </h3>
              {!inspectedNode && !inspectedEdge ? (
                <p className="mt-2 text-xs leading-relaxed text-[#78716C]">
                  Click any node or edge in the lineage graph to inspect dates, parties, registration status, and risk flags.
                </p>
              ) : inspectedNode ? (
                <div className="mt-3 space-y-2 text-xs">
                  <p className="font-semibold text-[#292524]">
                    {inspectedNode.label}
                  </p>
                  <p className="text-[#78716C] tabular-nums">
                    Date: {inspectedNode.event_date || "Undated"} · Type:{" "}
                    {inspectedNode.event_type}
                  </p>
                  {inspectedNode.source_alias && (
                    <p className="text-[#78716C]">
                      Source: <strong>{inspectedNode.source_alias}</strong>
                    </p>
                  )}
                  {inspectedNode.parties.length > 0 && (
                    <div>
                      <p className="font-medium text-[#78716C]">Parties:</p>
                      <ul className="list-disc pl-4 text-[#292524]">
                        {inspectedNode.parties.map((p, i) => (
                          <li key={i}>{p}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {inspectedNode.risk_flag && (
                    <div className="rounded-xl border border-[#FCA5A5] bg-[#FEE2E2] p-2 text-[#991B1B]">
                      {inspectedNode.risk_flag}
                    </div>
                  )}
                </div>
              ) : inspectedEdge ? (
                <div className="mt-3 space-y-2 text-xs">
                  <p className="font-semibold text-[#292524]">
                    {inspectedEdge.relation}
                  </p>
                  <p className="text-[#78716C]">
                    Edge Type: {inspectedEdge.edge_type.replace(/_/g, " ")}
                  </p>
                  <p className="text-[#78716C]">
                    Verified: {inspectedEdge.verified ? "Yes" : "No / Unverified"}
                  </p>
                  {inspectedEdge.source_alias && (
                    <p className="text-[#78716C]">
                      Source: {inspectedEdge.source_alias}
                    </p>
                  )}
                </div>
              ) : null}

              {lineage && lineage.missing_links.length > 0 && (
                <div className="mt-5 border-t border-[#E7E5E4] pt-4">
                  <p className="text-xs font-semibold text-[#92400E]">
                    Missing Chain Links
                  </p>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-[#78716C]">
                    {lineage.missing_links.map((link, i) => (
                      <li key={i}>{link}</li>
                    ))}
                  </ul>
                </div>
              )}
            </aside>
          </div>

          {spellingMismatchChips.length > 0 && (
            <div className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft">
              <p className="text-xs font-semibold text-[#78716C]">
                Detected Name Spelling / Transliteration Variants
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {spellingMismatchChips.map((chip, idx) => (
                  <span
                    key={idx}
                    className="rounded-full border border-[#FCD34D] bg-[#FEF3C7]/70 px-3 py-1 text-xs text-[#92400E]"
                  >
                    {chip}
                  </span>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* Sub-tab 2: Cross-Register Comparison Matrix */}
      {subTab === "matrix" && (
        <section className="rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-soft">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold text-[#292524]">
                Cross-Register Comparison Matrix
              </h3>
              {matrix?.summary_note && (
                <p className="mt-0.5 text-xs text-[#78716C]">
                  {matrix.summary_note}
                </p>
              )}
            </div>

            {matrix && (
              <div className="flex flex-wrap gap-1.5 text-[11px]">
                {matrix.consistent_fields.map((f) => (
                  <span
                    key={f}
                    className="rounded-full border border-[#C5DAC5] bg-[#E8EFE8] px-2.5 py-0.5 font-medium text-[#1F5132]"
                  >
                    {f}: aligned
                  </span>
                ))}
                {matrix.conflicting_fields.map((f) => (
                  <span
                    key={f}
                    className="rounded-full border border-[#FCA5A5] bg-[#FEE2E2] px-2.5 py-0.5 font-medium text-[#991B1B]"
                  >
                    {f}: conflict
                  </span>
                ))}
              </div>
            )}
          </div>

          {!matrix || matrix.rows.length === 0 ? (
            <div className="mt-4 rounded-2xl bg-[#F6F4EE] p-6 text-center text-sm text-[#78716C]">
              No register comparison matrix available yet.
            </div>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#F6F4EE] text-[#78716C]">
                    <th className="px-3 py-2.5 font-semibold">Register / Holder</th>
                    <th className="px-3 py-2.5 font-semibold">Owner Name</th>
                    <th className="px-3 py-2.5 font-semibold">Survey No.</th>
                    <th className="px-3 py-2.5 font-semibold">Extent (Ac)</th>
                    <th className="px-3 py-2.5 font-semibold">North</th>
                    <th className="px-3 py-2.5 font-semibold">South</th>
                    <th className="px-3 py-2.5 font-semibold">East</th>
                    <th className="px-3 py-2.5 font-semibold">West</th>
                    <th className="px-3 py-2.5 font-semibold">Mutation / Encumbrance</th>
                    <th className="px-3 py-2.5 font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {matrix.rows.map((row) => (
                    <tr
                      key={row.source_alias}
                      className={
                        row.is_consistent ? "bg-white" : "bg-[#FEE2E2]/35"
                      }
                    >
                      <td className="px-3 py-2.5 align-top">
                        <p className="font-semibold text-[#292524]">
                          {row.display_label}
                        </p>
                        <p className="text-[11px] text-[#78716C]">
                          {SILO_LABELS[row.silo]} · {row.source_alias}
                        </p>
                      </td>
                      <td className="px-3 py-2.5 align-top text-[#292524]">
                        {row.owner_name || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top font-medium text-[#292524] tabular-nums">
                        {row.survey_number || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top font-medium text-[#292524] tabular-nums">
                        {row.extent_acres != null ? row.extent_acres.toFixed(2) : "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top text-[#292524]">
                        {row.boundary_north || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top text-[#292524]">
                        {row.boundary_south || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top text-[#292524]">
                        {row.boundary_east || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top text-[#292524]">
                        {row.boundary_west || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top text-[#78716C]">
                        {row.encumbrance_or_mutation_note || "—"}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                            row.is_consistent
                              ? "border-[#C5DAC5] bg-[#E8EFE8] text-[#1F5132]"
                              : "border-[#FCA5A5] bg-[#FEE2E2] text-[#991B1B]"
                          }`}
                        >
                          {row.is_consistent ? (
                            <Check className="h-3 w-3" />
                          ) : (
                            <AlertTriangle className="h-3 w-3" />
                          )}
                          <span>
                            {row.is_consistent ? "Consistent" : "Conflict"}
                          </span>
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* Sub-tab 3: Co-Heir Discussion & Participation Tracker */}
      {subTab === "heirs" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold text-[#292524]">
                Co-Heir Discussion & Participation Tracker
              </h3>
              <p className="text-xs text-[#78716C]">
                Updating consent or adding an omitted co-heir immediately recalculates 3-pillar readiness.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setAddModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-full bg-[#FFB7B2] px-4 py-2 text-xs font-semibold text-[#292524] hover:opacity-90"
            >
              <UserPlus className="h-3.5 w-3.5" />
              <span>+ Add Missing Co-Heir</span>
            </button>
          </div>

          {heirError && (
            <div className="rounded-2xl border border-[#FCA5A5] bg-[#FEE2E2] px-4 py-2.5 text-xs font-medium text-[#991B1B]">
              {heirError}
            </div>
          )}

          {activeCase.co_heirs.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#D6D3D1] bg-[#F6F4EE]/50 p-8 text-center text-sm text-[#78716C]">
              No co-heirs recorded yet. Run the pipeline or add a missing co-heir above.
            </div>
          ) : (
            <div className="space-y-3">
              {activeCase.co_heirs.map((heir) => {
                const draftNote = noteDrafts[heir.heir_id] ?? heir.notes ?? "";
                const briefOpen = expandedBriefHeirId === heir.heir_id;
                const isSaving = savingHeirId === heir.heir_id;
                return (
                  <div
                    key={heir.heir_id}
                    className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-[#292524]">
                            {heir.name}
                          </span>
                          <span className="text-xs text-[#78716C]">
                            ({heir.relationship})
                          </span>
                          <span
                            className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${readinessBadgeClasses(
                              heir.status === "LIVING_ABSENT_OVERSEAS" ||
                                heir.status === "LIVING_ABSENT_DOMESTIC"
                                ? "ACTION_NEEDED"
                                : heir.status === "SOLE_OWNER" ||
                                  heir.consent_obtained
                                ? "READY"
                                : "HOLD"
                            )}`}
                          >
                            {HEIR_STATUS_LABELS[heir.status]}
                          </span>
                          {heir.estimated_share_label && (
                            <span className="rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-2.5 py-0.5 text-[11px] text-[#292524] tabular-nums">
                              {heir.estimated_share_label}
                            </span>
                          )}
                          <span className="rounded-full border border-[#E7E5E4] bg-white px-2 py-0.5 text-[10px] uppercase text-[#78716C]">
                            {heir.preferred_language}
                          </span>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2.5">
                        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#E7E5E4] bg-[#FDFCF8] px-3 py-1 text-xs font-medium text-[#292524]">
                          <input
                            type="checkbox"
                            disabled={isSaving}
                            checked={heir.consent_obtained}
                            onChange={(e) =>
                              void handlePatchHeir(heir, {
                                consent_obtained: e.target.checked,
                                discussion_status: e.target.checked
                                  ? "CONSENTED"
                                  : "BRIEF_SHARED",
                              })
                            }
                            className="h-3.5 w-3.5 accent-[#1F5132]"
                          />
                          <span>Consent Obtained</span>
                        </label>

                        <select
                          aria-label={`Participation status for ${heir.name}`}
                          disabled={isSaving}
                          value={heir.discussion_status}
                          onChange={(e) => {
                            const nextStatus = e.target
                              .value as CoHeirDiscussionStatus;
                            void handlePatchHeir(heir, {
                              discussion_status: nextStatus,
                              consent_obtained:
                                nextStatus === "CONSENTED"
                                  ? true
                                  : nextStatus === "OBJECTION_RAISED"
                                  ? false
                                  : heir.consent_obtained,
                            });
                          }}
                          className="rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-xs font-medium text-[#292524] outline-none focus:border-[#292524]"
                        >
                          {Object.entries(DISCUSSION_STATUS_LABELS).map(
                            ([val, label]) => (
                              <option key={val} value={val}>
                                {label}
                              </option>
                            )
                          )}
                        </select>

                        {(heir.discussion_summary_en ||
                          heir.discussion_summary_ta) && (
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedBriefHeirId(
                                briefOpen ? null : heir.heir_id
                              )
                            }
                            className="inline-flex items-center gap-1 rounded-full border border-[#D4CEE6] bg-[#EFEDF4] px-3 py-1 text-xs font-medium text-[#433878]"
                          >
                            <MessageSquare className="h-3 w-3" />
                            <span>{briefOpen ? "Hide Brief" : "EN/TA Brief"}</span>
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Notes Editor */}
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        value={draftNote}
                        onChange={(e) =>
                          setNoteDrafts((prev) => ({
                            ...prev,
                            [heir.heir_id]: e.target.value,
                          }))
                        }
                        placeholder="Add participation note, contact details, or POA update..."
                        className="min-w-[240px] flex-1 rounded-xl border border-[#E7E5E4] bg-[#F6F4EE]/60 px-3 py-1.5 text-xs text-[#292524] outline-none focus:border-[#292524]"
                      />
                      <button
                        type="button"
                        disabled={isSaving}
                        onClick={() =>
                          void handlePatchHeir(heir, { notes: draftNote })
                        }
                        className="rounded-full border border-[#E7E5E4] bg-white px-3.5 py-1.5 text-xs font-medium text-[#292524] hover:bg-[#F6F4EE] disabled:opacity-50"
                      >
                        {isSaving ? "Saving..." : "Save Note"}
                      </button>
                    </div>

                    {/* Bilingual Discussion Brief Drawer */}
                    <div className="accordion-content" data-open={briefOpen}>
                      <div className="accordion-inner">
                        <div className="mt-3 grid grid-cols-1 gap-3 rounded-2xl border border-[#E7E5E4] bg-[#FDFCF8] p-3.5 md:grid-cols-2">
                          <div>
                            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                              Co-Heir Brief (English)
                            </p>
                            <p className="mt-1 text-xs leading-relaxed text-[#292524]">
                              {heir.discussion_summary_en || "—"}
                            </p>
                          </div>
                          <div>
                            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                              குடும்ப சுருக்கம் (தமிழ்)
                            </p>
                            <p className="font-tamil mt-1 text-xs text-[#292524]">
                              {heir.discussion_summary_ta || "—"}
                            </p>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* + Add Missing Co-Heir Modal */}
      {addModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Add Missing Co-Heir"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#292524]/30 px-4 backdrop-blur-sm"
        >
          <div className="w-full max-w-md rounded-3xl border border-[#E7E5E4] bg-[#FDFCF8] p-6 shadow-nav">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-[#292524]">
                Report Missing Co-Heir
              </h3>
              <button
                type="button"
                onClick={() => setAddModalOpen(false)}
                className="rounded-full border border-[#E7E5E4] bg-white p-1.5 text-[#78716C]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-1 text-xs text-[#78716C]">
              Add any omitted sibling, daughter, overseas heir, or predeceased branch heir not listed in the uploaded papers.
            </p>

            <form onSubmit={handleAddHeirSubmit} className="mt-4 space-y-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-[#78716C]">
                  Full Name *
                </label>
                <input
                  type="text"
                  required
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="e.g., K. Malathi"
                  className="w-full rounded-xl border border-[#E7E5E4] bg-white px-3 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#78716C]">
                    Relationship *
                  </label>
                  <input
                    type="text"
                    required
                    value={newRel}
                    onChange={(e) => setNewRel(e.target.value)}
                    placeholder="e.g., Daughter"
                    className="w-full rounded-xl border border-[#E7E5E4] bg-white px-3 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#78716C]">
                    Status
                  </label>
                  <select
                    value={newStatus}
                    onChange={(e) => setNewStatus(e.target.value as HeirStatus)}
                    className="w-full rounded-xl border border-[#E7E5E4] bg-white px-3 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
                  >
                    <option value="LIVING_ABSENT_DOMESTIC">Absent (Domestic)</option>
                    <option value="LIVING_ABSENT_OVERSEAS">Absent (Overseas)</option>
                    <option value="LIVING_RESIDENT">Living Resident</option>
                    <option value="DECEASED">Deceased</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#78716C]">
                    Estimated Share
                  </label>
                  <input
                    type="text"
                    value={newShare}
                    onChange={(e) => setNewShare(e.target.value)}
                    placeholder="e.g., 1/5 undivided"
                    className="w-full rounded-xl border border-[#E7E5E4] bg-white px-3 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#78716C]">
                    Preferred Language
                  </label>
                  <select
                    value={newLang}
                    onChange={(e) => setNewLang(e.target.value as "en" | "ta")}
                    className="w-full rounded-xl border border-[#E7E5E4] bg-white px-3 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
                  >
                    <option value="ta">Tamil (தமிழ்)</option>
                    <option value="en">English</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-[#78716C]">
                  Notes
                </label>
                <textarea
                  rows={2}
                  value={newNotes}
                  onChange={(e) => setNewNotes(e.target.value)}
                  placeholder="City/country or omitted branch context..."
                  className="w-full rounded-xl border border-[#E7E5E4] bg-white px-3 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setAddModalOpen(false)}
                  className="rounded-full border border-[#E7E5E4] bg-white px-4 py-2 text-xs font-medium text-[#292524]"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={addingHeir}
                  className="inline-flex items-center gap-1.5 rounded-full bg-[#FFB7B2] px-5 py-2 text-xs font-semibold text-[#292524] disabled:opacity-50"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>{addingHeir ? "Adding..." : "Add Co-Heir"}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
