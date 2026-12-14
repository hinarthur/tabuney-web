import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  MarkerType,
  ConnectionMode,
  addEdge,
  useEdgesState,
  useNodesState,
  useReactFlow,
  ReactFlowProvider,
  Panel,
  type Connection,
  type Node,
  type Edge,
  type EdgeChange,
  type OnSelectionChangeParams,
} from "@xyflow/react";
import { applyDagreLayout } from "./layout";
import { nodeTypes, phaseActionTheme } from "./nodes";
import { EDGE_TYPES, edgeShape, edgeTypeFor, isFloatingEdgeType } from "./edges";
import {
  DEFAULT_EDGE_STYLE,
  DEFAULT_MARKER,
  MARKER_SIZE,
  getLabelAutoColor,
  prepareGraph,
} from "./graph";
import { ReadOnlyContext } from "./ReadOnlyContext";
import { BoardContext } from "./board/BoardContext";
import BoardEditor from "./board/BoardEditor";
import BoardModal from "./board/BoardModal";
import { asBoard, type Board } from "./board/types";
import { LegendModal, LegendRefContext, legendNumberMap, legendRefToken, stripDeadRefs } from "./legendRefs";

interface Config {
  id?: string;
  reactFlowData: { nodes: Node[]; edges: Edge[] } | null;
  adjustedJson: { nodes: Node[]; edges: Edge[] } | null;
  adjustUrl: string;
  csrfToken: string;
  detail: string;
  rulebookTitle: string;
  isAdjusted: boolean;
  readOnly?: boolean;
  gameName?: string | null;
  thumbnailUrl?: string | null;
  logoUrl?: string | null;
}

type Status = "idle" | "saving" | "saved" | "error";

const EDGE_STYLE_OPTS = [
  { id: "default",    label: "Bezier" },
  { id: "smoothstep", label: "Smooth" },
  { id: "straight",   label: "Straight" },
  { id: "step",       label: "Step" },
];

const ARROW_TYPES = [
  { id: "arrowclosed", label: "▶ Filled" },
  { id: "arrow",       label: "→ Open" },
  { id: "",            label: "— None" },
];

const ADD_NODE_OPTIONS = [
  { rfType: "action",  kind: "action",   label: "Action",   icon: "▭" },
  { rfType: "diamond", kind: "decision", label: "Decision", icon: "◇" },
  { rfType: "oval",    kind: "start",    label: "Start",    icon: "⬭" },
  { rfType: "oval",    kind: "end",      label: "End",      icon: "⬭" },
  { rfType: "double",  kind: "parallel", label: "Parallel", icon: "⧈" },
  { rfType: "phase",   kind: "phase",    label: "Phase",    icon: "⬡" },
];

// A3 / A4 / 16:9 at 72 DPI (PDF points) — 1 canvas px ≈ 1 print pt
const PAGE_FRAME_OPTIONS = [
  { label: "A3 Portrait",  short: "A3↕", w: 842, h: 1191 },
  { label: "A3 Landscape", short: "A3↔", w: 1191, h: 842 },
  { label: "A4 Portrait",  short: "A4↕", w: 595, h: 842 },
  { label: "A4 Landscape", short: "A4↔", w: 842, h: 595 },
  // A5 (148×210 mm) / A6 (105×148 mm)：只提供直式
  { label: "A5 Portrait",  short: "A5↕", w: 420, h: 595 },
  { label: "A6 Portrait",  short: "A6↕", w: 298, h: 420 },
  // 16:9，高度與 A4 Landscape 相同
  { label: "16:9",         short: "16:9", w: 1058, h: 595 },
];

const NODE_TYPE_ICONS: Record<string, string> = {
  action: "▭", oval: "⬭", diamond: "◇", double: "⧈",
  phase: "⬡", legend: "☰", page: "📄",
  text: "T", image: "🖼",
};

// 對齊／尺寸按鈕的圖示：16×16 SVG，用 currentColor 跟著主題與 disabled 狀態變色。
// 實線＝對齊基準線，方塊＝被對齊的節點。
const AlignSvg = ({ children }: { children: React.ReactNode }) => (
  <svg width="18" height="18" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">{children}</svg>
);
type ArrangeButton = {
  id: string; title: string; icon: React.ReactNode; gapBefore?: boolean;
  align?: "left" | "right" | "top" | "bottom" | "vcenter" | "hcenter";
  size?: "width" | "height";
  distribute?: "h" | "v";
};
const ARRANGE_BUTTONS: ArrangeButton[] = [
  { id: "left", align: "left", title: "靠左對齊 (Align left)", icon: (
    <AlignSvg><rect x="1" y="1" width="1.5" height="14" /><rect x="4" y="3" width="10" height="4" rx="0.5" /><rect x="4" y="9" width="6" height="4" rx="0.5" /></AlignSvg>) },
  { id: "hcenter", align: "hcenter", title: "水平中對齊：各節點的水平中心在同一條垂直線上 (Align horizontal centers)", icon: (
    <AlignSvg><rect x="7.25" y="1" width="1.5" height="14" /><rect x="3" y="3" width="10" height="4" rx="0.5" /><rect x="5" y="9" width="6" height="4" rx="0.5" /></AlignSvg>) },
  { id: "right", align: "right", title: "靠右對齊 (Align right)", icon: (
    <AlignSvg><rect x="13.5" y="1" width="1.5" height="14" /><rect x="2" y="3" width="10" height="4" rx="0.5" /><rect x="6" y="9" width="6" height="4" rx="0.5" /></AlignSvg>) },
  { id: "top", align: "top", gapBefore: true, title: "靠頂對齊 (Align top)", icon: (
    <AlignSvg><rect x="1" y="1" width="14" height="1.5" /><rect x="3" y="4" width="4" height="10" rx="0.5" /><rect x="9" y="4" width="4" height="6" rx="0.5" /></AlignSvg>) },
  { id: "vcenter", align: "vcenter", title: "垂直中對齊：各節點的垂直中心在同一條水平線上 (Align vertical centers)", icon: (
    <AlignSvg><rect x="1" y="7.25" width="14" height="1.5" /><rect x="3" y="3" width="4" height="10" rx="0.5" /><rect x="9" y="5" width="4" height="6" rx="0.5" /></AlignSvg>) },
  { id: "bottom", align: "bottom", title: "靠底對齊 (Align bottom)", icon: (
    <AlignSvg><rect x="1" y="13.5" width="14" height="1.5" /><rect x="3" y="2" width="4" height="10" rx="0.5" /><rect x="9" y="6" width="4" height="6" rx="0.5" /></AlignSvg>) },
  { id: "dist-h", distribute: "h", gapBefore: true, title: "水平等距：最左與最右的節點不動，中間的節點間距平均 (Distribute horizontally，需選 3 個以上)", icon: (
    <AlignSvg><rect x="1" y="1" width="1.5" height="14" /><rect x="13.5" y="1" width="1.5" height="14" /><rect x="5.5" y="4" width="2" height="8" rx="0.4" /><rect x="8.5" y="4" width="2" height="8" rx="0.4" /></AlignSvg>) },
  { id: "dist-v", distribute: "v", title: "垂直等距：最上與最下的節點不動，中間的節點間距平均 (Distribute vertically，需選 3 個以上)", icon: (
    <AlignSvg><rect x="1" y="1" width="14" height="1.5" /><rect x="1" y="13.5" width="14" height="1.5" /><rect x="4" y="5.5" width="8" height="2" rx="0.4" /><rect x="4" y="8.5" width="8" height="2" rx="0.4" /></AlignSvg>) },
  { id: "same-w", size: "width", gapBefore: true, title: "寬度一致：全部改成選取節點中最寬的那個 (Same width)", icon: (
    <AlignSvg><rect x="1" y="2" width="1" height="12" opacity="0.5" /><rect x="14" y="2" width="1" height="12" opacity="0.5" /><rect x="3" y="3" width="10" height="4" rx="0.5" /><rect x="3" y="9" width="10" height="4" rx="0.5" /></AlignSvg>) },
  { id: "same-h", size: "height", title: "高度一致：全部改成選取節點中最高的那個 (Same height)", icon: (
    <AlignSvg><rect x="2" y="1" width="12" height="1" opacity="0.5" /><rect x="2" y="14" width="12" height="1" opacity="0.5" /><rect x="3" y="3" width="4" height="10" rx="0.5" /><rect x="9" y="3" width="4" height="10" rx="0.5" /></AlignSvg>) },
];

// legend 引用清理：node 文字內的 {{L:id}} 與 data.legend_ids 只能指向「目前存在的
// legend 節點」。刪掉 legend 後，原本引用它的 node 要同步清掉，否則文字框會殘留
// 看不見的標記、屬性面板也還留著失效的 id。沒有任何變動時回傳原物件（引用相等）。
const liveLegendIds = (nodes: Node[]) =>
  new Set(nodes.filter((n) => n.type === "legend").map((n) => n.id));

function pruneDeadLegendRefs(n: Node, live: Set<string>): Node {
  const d = n.data as Record<string, unknown> | undefined;
  if (!d) return n;
  let nd = d;
  const lbl = d.label;
  if (typeof lbl === "string") {
    const cleaned = stripDeadRefs(lbl, live);
    if (cleaned !== lbl) nd = { ...nd, label: cleaned };
  }
  const ids = d.legend_ids;
  if (Array.isArray(ids)) {
    const kept = ids.filter((id) => typeof id === "string" && live.has(id));
    if (kept.length !== ids.length) {
      const { legend_ids: _old, ...rest } = nd;
      nd = kept.length ? { ...rest, legend_ids: kept } : rest;
    }
  }
  return nd === d ? n : { ...n, data: nd };
}

// 右側面板的可展開／收合區塊。展開狀態記在 localStorage（讀寫都包 try/catch，
// 隱私模式或被擋時退回預設值）。pad=false 讓內容自己決定內距（Properties 用）。
function Section({ id, title, defaultOpen = true, pad = true, children }: {
  id: string; title: string; defaultOpen?: boolean; pad?: boolean; children: React.ReactNode;
}) {
  const key = `fc-editor-section-${id}`;
  const [open, setOpen] = useState<boolean>(() => {
    try {
      const v = localStorage.getItem(key);
      return v === null ? defaultOpen : v === "1";
    } catch { return defaultOpen; }
  });
  const toggle = () => setOpen((v) => {
    const next = !v;
    try { localStorage.setItem(key, next ? "1" : "0"); } catch { /* ignore */ }
    return next;
  });
  return (
    <div style={{ flexShrink: 0 }}>
      <button
        type="button" onClick={toggle} aria-expanded={open}
        style={{
          width: "100%", textAlign: "left",
          padding: "7px 12px", fontSize: 12, fontWeight: 600, color: "var(--color-text-main, #333)",
          background: "var(--color-bg-alt, #f0f0f0)", border: "none", borderBottom: "1px solid var(--fc-node-border, #ddd)",
          cursor: "pointer", display: "flex", justifyContent: "space-between", alignItems: "center",
        }}
      >
        <span>{title}</span>
        <span style={{ fontSize: 10, color: "var(--color-text-minor, #888)" }}>{open ? "▲" : "▼"}</span>
      </button>
      {open && (pad
        ? <div style={{ padding: "8px 12px", display: "flex", flexDirection: "column", gap: 6, borderBottom: "1px solid var(--fc-node-border, #eee)" }}>{children}</div>
        : children)}
    </div>
  );
}

function Editor({ config }: { config: Config }) {
  const isReadOnly = config.readOnly ?? false;
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selectedEdgeIds, setSelectedEdgeIds] = useState<string[]>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [statusMsg, setStatusMsg] = useState("");
  const [isAdjusted, setIsAdjusted] = useState(config.isAdjusted);
  const [showLayers, setShowLayers] = useState(false);
  const [viewReady, setViewReady] = useState(false);
  // Node whose board popup is open (editor or read-only, depending on mode)
  const [boardNodeId, setBoardNodeId] = useState<string | null>(null);
  const boardCtx = useMemo(() => ({ openBoard: setBoardNodeId }), []);
  // Legend numbers follow node-array order (= the Layers panel), never stored.
  const [legendModalId, setLegendModalId] = useState<string | null>(null);
  const legendNumbers = useMemo(() => legendNumberMap(nodes), [nodes]);
  const legendCtx = useMemo(
    () => ({ numbers: legendNumbers, open: setLegendModalId }),
    [legendNumbers]
  );
  const { fitView, screenToFlowPosition } = useReactFlow();
  const initialised = useRef(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const labelRef = useRef<HTMLTextAreaElement>(null);
  const historyRef = useRef<Array<{ nodes: Node[]; edges: Edge[] }>>([]);
  const nodesRef = useRef<Node[]>([]);
  const edgesRef = useRef<Edge[]>([]);
  const pendingHistorySaveRef = useRef(false);
  const redoRef = useRef<Array<{ nodes: Node[]; edges: Edge[] }>>([]);
  const [canUndo, setCanUndo] = useState(false);
  const [canRedo, setCanRedo] = useState(false);
  // 自上次存檔後有沒有改過（所有編輯都會經過 saveHistory）。送審／Django Save 前
  // 的自動存檔只在有改動時才送出，避免沒動過的自動排版圖被存成 adjusted。
  const dirtyRef = useRef(false);
  const saveRef = useRef<() => Promise<boolean>>(async () => true);

  // Re-fit when the container becomes visible after being hidden (e.g., tab reveal).
  // ResizeObserver fires when dimensions change; we act on the 0→non-zero transition.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    let hadSize = false;
    const ro = new ResizeObserver(() => {
      const hasSize = el.offsetWidth > 0 && el.offsetHeight > 0;
      if (hasSize && !hadSize) {
        setTimeout(() => { fitView({ padding: 0.12 }); setViewReady(true); }, 0);
      }
      hadSize = hasSize;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [fitView]);

  useEffect(() => {
    if (initialised.current) return;
    initialised.current = true;

    const source = config.adjustedJson ?? config.reactFlowData;
    if (!source) return;

    const { nodes: initNodes, edges: initEdges } = prepareGraph(source);

    setNodes(initNodes);
    setEdges(initEdges);
    setTimeout(() => { fitView({ padding: 0.12 }); setViewReady(true); }, 80);
  }, []);

  // 任何方式刪掉 legend（面板按鈕、Delete 鍵、Undo/Redo 後的狀態）都即時清掉
  // 其他 node 上失效的引用，不等到存檔。
  useEffect(() => {
    if (isReadOnly) return;
    const live = liveLegendIds(nodes);
    let changed = false;
    const next = nodes.map((n) => {
      const p = pruneDeadLegendRefs(n, live);
      if (p !== n) changed = true;
      return p;
    });
    if (changed) setNodes(next);
  }, [nodes, isReadOnly, setNodes]);

  // Keep refs current synchronously on every render (not via useEffect, which lags one paint)
  nodesRef.current = nodes;
  edgesRef.current = edges;

  // ── Undo history ─────────────────────────────────────────────────────────────
  function saveHistory() {
    dirtyRef.current = true;
    historyRef.current = [
      ...historyRef.current.slice(-49),
      {
        nodes: nodesRef.current.map((n) => ({ ...n, data: { ...(n.data as object) } })),
        edges: [...edgesRef.current],
      },
    ];
    // 有新編輯就清掉 redo 堆疊
    redoRef.current = [];
    setCanRedo(false);
    setCanUndo(true);
  }

  function maybeSaveHistory() {
    if (!pendingHistorySaveRef.current) {
      saveHistory();
      pendingHistorySaveRef.current = true;
    }
  }

  const undo = useCallback(() => {
    const stack = historyRef.current;
    if (!stack.length) return;
    const prev = stack[stack.length - 1];
    historyRef.current = stack.slice(0, -1);
    redoRef.current = [
      ...redoRef.current,
      {
        nodes: nodesRef.current.map((n) => ({ ...n, data: { ...(n.data as object) } })),
        edges: [...edgesRef.current],
      },
    ];
    dirtyRef.current = true;
    setNodes(prev.nodes as Node[]);
    setEdges(prev.edges as Edge[]);
    setSelectedNodeId(null);
    setSelectedEdgeIds([]);
    setCanUndo(stack.length > 1);
    setCanRedo(true);
  }, [setNodes, setEdges]);

  const redo = useCallback(() => {
    const stack = redoRef.current;
    if (!stack.length) return;
    const next = stack[stack.length - 1];
    redoRef.current = stack.slice(0, -1);
    historyRef.current = [
      ...historyRef.current.slice(-49),
      {
        nodes: nodesRef.current.map((n) => ({ ...n, data: { ...(n.data as object) } })),
        edges: [...edgesRef.current],
      },
    ];
    dirtyRef.current = true;
    setNodes(next.nodes as Node[]);
    setEdges(next.edges as Edge[]);
    setSelectedNodeId(null);
    setSelectedEdgeIds([]);
    setCanUndo(true);
    setCanRedo(stack.length > 1);
  }, [setNodes, setEdges]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) {
        e.preventDefault();
        undo();
      } else if ((k === "z" && e.shiftKey) || k === "y") {
        e.preventDefault();
        redo();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [undo, redo]);

  // Reset pending flag when selection changes so next edit in new context saves
  useEffect(() => { pendingHistorySaveRef.current = false; }, [selectedNodeId, selectedEdgeIds]);

  const onConnect = useCallback(
    (params: Connection) => {
      saveHistory();
      setEdges((eds) =>
        addEdge(
          { ...params, type: "floatbezier", animated: false, markerEnd: DEFAULT_MARKER, style: DEFAULT_EDGE_STYLE },
          eds
        )
      );
    },
    []
  );

  const handleEdgesChange = useCallback(
    (changes: EdgeChange[]) => {
      onEdgesChange(changes);
      setSelectedEdgeIds((prev) => {
        let next = [...prev];
        changes.forEach((c) => {
          if (c.type === "select") {
            if (c.selected) next = [...new Set([...next, c.id])];
            else next = next.filter((id) => id !== c.id);
          }
        });
        return next;
      });
    },
    [onEdgesChange]
  );

  const handleSelectionChange = useCallback(({ nodes: selNodes }: OnSelectionChangeParams) => {
    setSelectedNodeId(selNodes.length === 1 ? selNodes[0].id : null);
  }, []);

  // ── edge toolbar helper (multi-select) ──────────────────────────────────────
  // ── single-edge panel update ─────────────────────────────────────────────────
  function updateEdge(patch: Partial<Edge>) {
    if (selectedEdgeIds.length === 0) return;
    const ids = new Set(selectedEdgeIds);
    maybeSaveHistory();
    setEdges((eds) =>
      eds.map((e) => {
        if (!ids.has(e.id)) return e;
        let updated: Edge = { ...e, ...patch };

        // Auto-color yes/no when label changes (without explicit style in same patch)
        if ("label" in patch && !("style" in patch)) {
          const auto = getLabelAutoColor(patch.label);
          if (auto) {
            updated = {
              ...updated,
              style: { ...(updated.style ?? {}), stroke: auto },
              markerEnd: { ...DEFAULT_MARKER, color: auto },
            };
          }
        }

        // Animated edges turn orange; un-animating restores the label/default colour
        if ("animated" in patch) {
          const color = patch.animated
            ? "#fa8c16"
            : getLabelAutoColor(updated.label) ?? DEFAULT_EDGE_STYLE.stroke as string;
          updated = {
            ...updated,
            style: { ...(updated.style ?? {}), stroke: color },
            ...(updated.markerEnd ? { markerEnd: { ...DEFAULT_MARKER, ...(updated.markerEnd as object), color } } : {}),
          };
        }

        // Keep markerEnd.color in sync when stroke changes
        if ("style" in patch && (patch.style as any)?.stroke) {
          const stroke = (patch.style as any).stroke as string;
          if (updated.markerEnd && typeof updated.markerEnd === "object") {
            updated = { ...updated, markerEnd: { ...DEFAULT_MARKER, ...(updated.markerEnd as object), color: stroke } };
          }
        }

        return updated;
      })
    );
  }

  function deleteSelectedEdge() {
    if (selectedEdgeIds.length === 0) return;
    const ids = new Set(selectedEdgeIds);
    saveHistory();
    setEdges((eds) => eds.filter((e) => !ids.has(e.id)));
    setSelectedEdgeIds([]);
  }

  // ── node helpers ─────────────────────────────────────────────────────────────
  const RESIZABLE_TYPES = ["action", "diamond", "double", "phase", "oval", "legend"];
  function resizableStyle(rfType: string) {
    return RESIZABLE_TYPES.includes(rfType) ? { width: 140, height: 50 } : undefined;
  }

  function addNode(rfType: string, kind: string, defaultLabel: string) {
    saveHistory();
    const id = `user_${Date.now()}`;
    const container = document.querySelector(".react-flow") as HTMLElement | null;
    const cx = (container?.clientWidth ?? 800) / 2;
    const cy = (container?.clientHeight ?? 600) / 2;
    const pos = screenToFlowPosition({ x: cx, y: cy });
    setNodes((nds) => [
      ...nds,
      {
        id, type: rfType,
        position: { x: pos.x - 70, y: pos.y - 25 },
        style: resizableStyle(rfType),
        data: { label: defaultLabel, kind, phase_id: null },
      },
    ]);
  }

  function addPageFrame(label: string, w: number, h: number) {
    saveHistory();
    const id = `page_${Date.now()}`;
    const container = document.querySelector(".react-flow") as HTMLElement | null;
    const cx = (container?.clientWidth ?? 800) / 2;
    const cy = (container?.clientHeight ?? 600) / 2;
    const pos = screenToFlowPosition({ x: cx, y: cy });
    // Prepend so page frames render behind other nodes
    setNodes((nds) => [
      {
        id, type: "page",
        position: { x: pos.x - w / 2, y: pos.y - h / 2 },
        style: { width: w, height: h },
        data: { label: "", kind: "page" },
      },
      ...nds,
    ]);
  }

  function addTextNode(text: string, fontSize = 24) {
    saveHistory();
    const id = `text_${Date.now()}`;
    const container = document.querySelector(".react-flow") as HTMLElement | null;
    const cx = (container?.clientWidth ?? 800) / 2;
    const cy = (container?.clientHeight ?? 600) / 2;
    const pos = screenToFlowPosition({ x: cx, y: cy });
    setNodes((nds) => [
      ...nds,
      { id, type: "text", position: { x: pos.x - 120, y: pos.y - 20 },
        style: { width: 240, height: 40 },
        data: { label: text, fontSize, kind: "text" } },
    ]);
  }

  function addImageNode(imageUrl: string, label: string, w = 120, h = 120) {
    saveHistory();
    const id = `img_${Date.now()}`;
    const container = document.querySelector(".react-flow") as HTMLElement | null;
    const cx = (container?.clientWidth ?? 800) / 2;
    const cy = (container?.clientHeight ?? 600) / 2;
    const pos = screenToFlowPosition({ x: cx, y: cy });
    setNodes((nds) => [
      ...nds,
      { id, type: "image", position: { x: pos.x - w / 2, y: pos.y - h / 2 },
        style: { width: w, height: h },
        data: { imageUrl, label, kind: "image" } },
    ]);
  }

  function addLegendNode() {
    saveHistory();
    const id = `legend_${Date.now()}`;
    const container = document.querySelector(".react-flow") as HTMLElement | null;
    const cx = (container?.clientWidth ?? 800) / 2;
    const cy = (container?.clientHeight ?? 600) / 2;
    const pos = screenToFlowPosition({ x: cx, y: cy });
    setNodes((nds) => [
      ...nds,
      { id, type: "legend",
        position: { x: pos.x - 80, y: pos.y - 40 },
        style: { width: 160, height: 80 },
        data: { title: "Legend", content: "", kind: "legend" } },
    ]);
  }

  function updateSelectedNodeData(patch: Record<string, unknown>) {
    if (!selectedNodeId) return;
    maybeSaveHistory();
    setNodes((nds) =>
      nds.map((n) => n.id === selectedNodeId ? { ...n, data: { ...n.data, ...patch } } : n)
    );
  }

  function setNodeBoard(nodeId: string, board: Board | null) {
    saveHistory();
    setNodes((nds) => nds.map((n) => {
      if (n.id !== nodeId) return n;
      const { board: _old, ...rest } = n.data as Record<string, unknown>;
      return { ...n, data: board ? { ...rest, board } : rest };
    }));
  }

  function deleteSelectedNode() {
    if (!selectedNodeId) return;
    saveHistory();
    setNodes((nds) => nds.filter((n) => n.id !== selectedNodeId));
    setEdges((eds) => eds.filter((e) => e.source !== selectedNodeId && e.target !== selectedNodeId));
    setSelectedNodeId(null);
  }

  // ── multi-select: match size / align ────────────────────────────────────────
  // 尺寸優先取 style（編輯器存的尺寸），其次是 React Flow 量到的實際尺寸。
  function nodeSize(n: Node): { w: number; h: number } {
    const w = Number(n.width ?? n.measured?.width ?? n.style?.width ?? 140);
    const h = Number(n.height ?? n.measured?.height ?? n.style?.height ?? 50);
    return { w, h };
  }
  const multiSelected = nodes.filter((n) => n.selected);
  const canArrange = multiSelected.length >= 2;

  // 寬／高一致：全部改成選取節點中最大的那個值。
  // explicit 有值時改成指定數值（手動輸入），否則取最大值。
  function matchSize(dim: "width" | "height", explicit?: number) {
    if (!canArrange) return;
    if (explicit !== undefined && !(explicit >= 20)) return;
    saveHistory();
    const ids = new Set(multiSelected.map((n) => n.id));
    const target = explicit !== undefined
      ? Math.round(explicit)
      : Math.max(...multiSelected.map((n) => (dim === "width" ? nodeSize(n).w : nodeSize(n).h)));
    setNodes((nds) => nds.map((n) => (ids.has(n.id)
      // React Flow v12 以 node.width/height 優先於 style（NodeResizer 調整過的節點會有），兩個都要設。
      ? { ...n, [dim]: target, style: { ...(n.style ?? {}), [dim]: target } }
      : n)));
  }

  type AlignKind = "left" | "right" | "top" | "bottom" | "vcenter" | "hcenter";
  // vcenter＝垂直置中（各節點的垂直中心同一水平線）；hcenter＝水平置中（水平中心同一垂直線）
  function alignSelected(kind: AlignKind) {
    if (!canArrange) return;
    saveHistory();
    const items = multiSelected.map((n) => ({ n, ...nodeSize(n) }));
    const minX = Math.min(...items.map((i) => i.n.position.x));
    const maxR = Math.max(...items.map((i) => i.n.position.x + i.w));
    const minY = Math.min(...items.map((i) => i.n.position.y));
    const maxB = Math.max(...items.map((i) => i.n.position.y + i.h));
    const pos = new Map<string, { x: number; y: number }>();
    items.forEach(({ n, w, h }) => {
      let { x, y } = n.position;
      if (kind === "left") x = minX;
      else if (kind === "right") x = maxR - w;
      else if (kind === "top") y = minY;
      else if (kind === "bottom") y = maxB - h;
      else if (kind === "vcenter") y = (minY + maxB) / 2 - h / 2;
      else if (kind === "hcenter") x = (minX + maxR) / 2 - w / 2;
      pos.set(n.id, { x: Math.round(x), y: Math.round(y) });
    });
    setNodes((nds) => nds.map((n) => (pos.has(n.id) ? { ...n, position: pos.get(n.id)! } : n)));
  }

  // 等距：依位置排序，最外側兩個不動，中間的節點讓「相鄰邊緣的間距」相等。
  const canDistribute = multiSelected.length >= 3;
  function distributeSelected(axis: "h" | "v") {
    if (!canDistribute) return;
    saveHistory();
    const horiz = axis === "h";
    const items = multiSelected
      .map((n) => ({ n, ...nodeSize(n) }))
      .sort((a, b) => (horiz ? a.n.position.x - b.n.position.x : a.n.position.y - b.n.position.y));
    const size = (i: { w: number; h: number }) => (horiz ? i.w : i.h);
    const start = horiz ? items[0].n.position.x : items[0].n.position.y;
    // 終點取「所有節點最遠的邊緣」，不是排序最後那個的邊緣（較大的節點可能更靠外）。
    const end = Math.max(...items.map((i) => (horiz ? i.n.position.x : i.n.position.y) + size(i)));
    const gap = (end - start - items.reduce((s, i) => s + size(i), 0)) / (items.length - 1);
    const pos = new Map<string, { x: number; y: number }>();
    let cursor = start;
    items.forEach((i) => {
      const p = horiz ? { x: Math.round(cursor), y: i.n.position.y } : { x: i.n.position.x, y: Math.round(cursor) };
      pos.set(i.n.id, p);
      cursor += size(i) + gap;
    });
    setNodes((nds) => nds.map((n) => (pos.has(n.id) ? { ...n, position: pos.get(n.id)! } : n)));
  }

  // ── layers panel helpers ──────────────────────────────────────────────────────
  function swapLayerNodes(i: number, j: number) {
    saveHistory();
    setNodes((nds) => {
      const arr = [...nds];
      [arr[i], arr[j]] = [arr[j], arr[i]];
      return arr;
    });
  }

  // Drag a layer row to a new position: the dragged node takes the target row's
  // array index (shifting the ones in between), so the list order = z-order.
  const [dragLayerIdx, setDragLayerIdx] = useState<number | null>(null);
  const [overLayerIdx, setOverLayerIdx] = useState<number | null>(null);
  function moveLayerNode(from: number, to: number) {
    if (from === to) return;
    saveHistory();
    setNodes((nds) => {
      const arr = [...nds];
      const [item] = arr.splice(from, 1);
      arr.splice(to, 0, item);
      return arr;
    });
  }

  function selectNodeInCanvas(nodeId: string) {
    setNodes((nds) => nds.map((n) => ({ ...n, selected: n.id === nodeId })));
    setSelectedNodeId(nodeId);
  }

  // ── save / revert ─────────────────────────────────────────────────────────────
  async function save(): Promise<boolean> {
    setStatus("saving");
    try {
      // Capture React Flow's rendered geometry so other renderers (e.g. the
      // mobile app's SVG viewer) can draw identical paths instead of
      // re-deriving them. Coordinates are in flow space (same as node.position).
      // Drop references to nodes that no longer exist: legend_ids left behind
      // by a deleted legend (React Flow's Delete key bypasses deleteSelectedNode),
      // and any edge whose endpoint is gone.
      const liveIds = new Set(nodes.map((n) => n.id));
      // 引用只能指向 legend 節點；指向其他節點或已刪除節點的都清掉（與編輯中的即時清理同一套規則）
      const nodesToSave = nodes.map((n0) => pruneDeadLegendRefs(n0, liveLegendIds(nodes)));
      const edgesToSave = edges.filter((e) => liveIds.has(e.source) && liveIds.has(e.target)).map((e) => {
        const pathEl = document.getElementById(e.id);
        const d = pathEl?.getAttribute("d") ?? null;
        let viewLabelX: number | undefined;
        let viewLabelY: number | undefined;
        const lblEl = document.querySelector(`[data-rf-label="${e.id}"]`) as SVGGElement | null;
        const m = lblEl?.transform.baseVal.consolidate()?.matrix;
        if (m) { viewLabelX = m.e; viewLabelY = m.f; }
        if (!d && viewLabelX == null) return e;
        return {
          ...e,
          data: {
            ...(e.data ?? {}),
            ...(d ? { d } : {}),
            ...(viewLabelX != null ? { viewLabelX, viewLabelY } : {}),
          },
        };
      });
      const res = await fetch(config.adjustUrl, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-CSRFToken": config.csrfToken },
        body: JSON.stringify({ detail: config.detail, adjusted_json: { nodes: nodesToSave, edges: edgesToSave } }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { error?: string }).error ?? `HTTP ${res.status}`);
      }
      dirtyRef.current = false;
      setStatus("saved"); setIsAdjusted(true); setStatusMsg("Saved ✓");
      setTimeout(() => setStatus("idle"), 3000);
      return true;
    } catch (e: unknown) {
      setStatus("error");
      setStatusMsg(`Save failed: ${e instanceof Error ? e.message : String(e)}`);
      return false;
    }
  }

  // 每次 render 都指向最新的 save（它閉包了最新的 nodes/edges）
  saveRef.current = save;
  useEffect(() => {
    if (isReadOnly || config.id !== "editor") return;
    // 給 Django change form 用：送審或按 Save 前先呼叫。回傳 false 代表存檔失敗。
    window.flowchartEditorAutosave = async () => (dirtyRef.current ? saveRef.current() : true);
    return () => { delete window.flowchartEditorAutosave; };
  }, [isReadOnly, config.id]);

  async function revert() {
    if (!confirm("Revert to auto-generated layout? Manual adjustments will be lost.")) return;
    setStatus("saving");
    try {
      const res = await fetch(config.adjustUrl, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-CSRFToken": config.csrfToken },
        body: JSON.stringify({ detail: config.detail, adjusted_json: null }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const relaid = applyDagreLayout(nodes, edges);
      setNodes(relaid);
      dirtyRef.current = false;
      setIsAdjusted(false);
      setStatus("saved"); setStatusMsg("Reverted ✓");
      setTimeout(() => { setStatus("idle"); fitView({ padding: 0.12 }); }, 300);
    } catch (e: unknown) {
      setStatus("error");
      setStatusMsg(`Revert failed: ${e instanceof Error ? e.message : String(e)}`);
    }
  }

  // ── derived state ─────────────────────────────────────────────────────────────
  const isBusy = status === "saving";
  const selectedNode = selectedNodeId ? nodes.find((n) => n.id === selectedNodeId) ?? null : null;
  const selectedData = selectedNode?.data as Record<string, unknown> | undefined;
  // 多選時以第一條為代表顯示目前狀態，套用則作用在全部選取的線。
  const multiEdges = selectedEdgeIds.length > 1;
  const selectedEdgeId = selectedEdgeIds.length >= 1 ? selectedEdgeIds[0] : null;
  const selectedEdge = selectedEdgeId ? edges.find((e) => e.id === selectedEdgeId) ?? null : null;
  const boardNode = boardNodeId ? nodes.find((n) => n.id === boardNodeId) ?? null : null;
  const boardOfNode = asBoard((boardNode?.data as Record<string, unknown> | undefined)?.board);

  // ── phases ───────────────────────────────────────────────────────────────────
  // Phases are not drawn on the canvas any more; they live on each node as
  // phase_id / phase_label / phase_order and only surface in the text version of
  // the flowchart (and the HowTo structured data built from it). The name is
  // shared by every node of the phase, so editing it rewrites all of them.
  // Phases are fixed: Preparation / Game Flow / Endgame (ids match the LLM
  // generator in game/rag/flowchart/prompts.py). phase_order is what the
  // renderer keys on, so legacy charts with drifted phase_ids still match.
  const PHASES = [
    { id: "setup",    label: "Preparation", order: 1 },
    { id: "sequence", label: "Game Flow",   order: 2 },
    { id: "endgame",  label: "Endgame",     order: 3 },
  ] as const;

  function assignPhase(order: string) {
    const phase = PHASES.find((p) => String(p.order) === order);
    updateSelectedNodeData(
      phase
        ? { phase_id: phase.id, phase_label: phase.label, phase_order: phase.order }
        : { phase_id: null, phase_label: null, phase_order: null }
    );
  }

  const btn = (disabled = false, extra?: React.CSSProperties): React.CSSProperties => ({
    padding: "4px 9px", fontSize: 12, borderRadius: 4,
    border: "1px solid var(--fc-node-border, #ccc)", cursor: disabled ? "not-allowed" : "pointer",
    opacity: disabled ? 0.6 : 1, background: disabled ? "var(--color-bg-alt, #f5f5f5)" : "var(--color-bg-popup, #fff)",
    color: "var(--color-text-main, #333)",
    ...extra,
  });

  const smBtn = (disabled = false, extra?: React.CSSProperties): React.CSSProperties => ({
    padding: "1px 5px", fontSize: 11, borderRadius: 3,
    border: "1px solid var(--fc-node-border, #ddd)", cursor: disabled ? "default" : "pointer",
    opacity: disabled ? 0.35 : 1, background: "var(--color-bg-popup, #fff)", lineHeight: "16px", color: "var(--color-text-main, #333)",
    ...extra,
  });

  return (
    <ReadOnlyContext.Provider value={isReadOnly}>
    <BoardContext.Provider value={boardCtx}>
    <LegendRefContext.Provider value={legendCtx}>
      <div ref={containerRef} style={{ height: "100%", display: "flex", flexDirection: "column", color: "var(--fc-editor-text, #333)", background: "var(--fc-editor-bg, #fff)" }}>

        {/* Help hint */}
        {!isReadOnly && (
          <div style={{ fontSize: 10, color: "var(--color-text-disabled, #aaa)", padding: "2px 10px", background: "var(--color-bg-alt, #fafafa)", borderBottom: "1px solid var(--fc-node-border, #eee)", flexShrink: 0 }}>
            Click to select · Edit in right panel · Drag to move (15 px snap) · Drag between handles to connect
          </div>
        )}

        {/* ── Canvas + Side Panel ──────────────────────────────────── */}
        <div style={{ flex: 1, display: "flex", overflow: "hidden" }}>

          {/* Canvas */}
          <div style={{ flex: 1, opacity: viewReady ? 1 : 0 }}>
            <ReactFlow
              id={config.id}
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={handleEdgesChange}
              onConnect={onConnect}
              onSelectionChange={handleSelectionChange}
              nodeTypes={nodeTypes}
              edgeTypes={EDGE_TYPES}
              fitView
              nodesDraggable={!isReadOnly}
              nodesConnectable={!isReadOnly}
              elementsSelectable={!isReadOnly}
              connectionMode={ConnectionMode.Loose}
              connectionRadius={30}
              snapToGrid={!isReadOnly}
              snapGrid={[5, 5]}
              onNodeDragStart={() => saveHistory()}
              defaultEdgeOptions={{
                type: "floatbezier",
                markerEnd: DEFAULT_MARKER,
                style: DEFAULT_EDGE_STYLE,
              }}
              attributionPosition="bottom-right"
            >
              {/* 格線只在編輯模式畫：拖曳節點時當對齊參考。唯讀檢視（含公開頁、
                  由公開頁複製 DOM 出去的列印視窗）不需要，滿版小點在紙上很花油墨。 */}
              {!isReadOnly && <Background gap={15} />}
              <Controls showInteractive={!isReadOnly} />
              <MiniMap nodeStrokeWidth={3} zoomable pannable style={{ width: 100, height: 75 }} />
              {!isReadOnly && (
                <Panel position="top-right" style={{ fontSize: 10, color: "var(--color-text-disabled, #aaa)", background: "rgba(255,255,255,.7)", padding: "2px 6px", borderRadius: 4 }}>
                  {nodes.length}n · {edges.length}e
                </Panel>
              )}
            </ReactFlow>
          </div>

          {/* ── Right Panel (always shown in edit mode) ───────────── */}
          {!isReadOnly && (
            <div style={{
              width: 268, flexShrink: 0, borderLeft: "1px solid var(--fc-node-border, #ddd)",
              background: "var(--color-bg-alt, #fafafa)", overflowY: "auto",
              display: "flex", flexDirection: "column",
              fontSize: 12, color: "var(--color-text-main, #333)",
            }}>

              {/* ── FILE ─────────────────────────────────────────── */}
              <Section id="file" title="File">
                <div style={{ fontSize: 12, color: "var(--color-text-main, #555)" }}>
                  <strong>{config.detail}</strong>
                  {isAdjusted && <span style={{ color: "var(--color-primary, #1677ff)" }}> [adjusted]</span>}
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                  <button style={btn(isBusy)} onClick={save} disabled={isBusy}>💾 Save</button>
                  {isAdjusted && <button style={btn(isBusy)} onClick={revert} disabled={isBusy}>↩ Revert</button>}
                  <button style={btn(!canUndo)} onClick={undo} disabled={!canUndo} title="Undo (Ctrl+Z)">↺ Undo</button>
                  <button style={btn(!canRedo)} onClick={redo} disabled={!canRedo} title="Redo (Ctrl+Shift+Z / Ctrl+Y)">↻ Redo</button>
                </div>
                {status !== "idle" && (
                  <span style={{ fontSize: 11, color: status === "error" ? "var(--fc-edge-no, #ff4d4f)" : status === "saved" ? "var(--fc-edge-yes, #52c41a)" : "var(--color-text-minor, #888)" }}>
                    {isBusy ? "Saving…" : statusMsg}
                  </span>
                )}
              </Section>

              {/* ── ADD ──────────────────────────────────────────── */}
              <Section id="add" title="Add node">
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                  {ADD_NODE_OPTIONS.map((opt) => (
                    <button key={opt.kind} style={btn()} title={`Add ${opt.label} node`}
                      onClick={() => addNode(opt.rfType, opt.kind, opt.label)}>
                      {opt.icon} {opt.label}
                    </button>
                  ))}
                  <button style={btn()} title="Add Legend node" onClick={addLegendNode}>
                    ☰ Legend
                  </button>
                </div>
              </Section>

              {/* ── PAGE FRAMES ──────────────────────────────────── */}
              <Section id="page" title="Page frames" defaultOpen={false}>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                  {PAGE_FRAME_OPTIONS.map((pf) => (
                    <button key={pf.label} style={btn()} title={`${pf.label} (${pf.w}×${pf.h} pt)`}
                      onClick={() => addPageFrame(pf.label, pf.w, pf.h)}>
                      {pf.short}
                    </button>
                  ))}
                </div>
              </Section>

              {/* ── INSERT (game assets) ─────────────────────────── */}
              {(config.gameName || config.thumbnailUrl || config.logoUrl) && (
                <Section id="insert" title="Insert" defaultOpen={false}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                    {config.gameName && (
                      <button style={btn()} title={config.gameName}
                        onClick={() => addTextNode(config.gameName!, 24)}>
                        📝 Edition name
                      </button>
                    )}
                    {config.thumbnailUrl && (
                      <button style={btn()}
                        onClick={() => addImageNode(config.thumbnailUrl!, "", 120, 120)}>
                        🖼 Cover
                      </button>
                    )}
                    {config.logoUrl && (
                      <button style={btn()}
                        onClick={() => addImageNode(config.logoUrl!, "", 80, 80)}>
                        🔷 Logo
                      </button>
                    )}
                  </div>
                </Section>
              )}

              {/* ── ALIGN & SIZE (multi-select) ──────────────────── */}
              <Section id="arrange" title={canArrange ? `Align & size (${multiSelected.length} selected)` : "Align & size"}>
                {!canArrange && (
                  <div style={{ fontSize: 10, color: "var(--color-text-disabled, #aaa)", lineHeight: 1.4 }}>
                    Select 2+ nodes (Ctrl/⌘-click, or Shift-drag a box).
                  </div>
                )}
                <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                  {ARRANGE_BUTTONS.map((b) => (
                    <button key={b.id} type="button"
                      style={btn(b.distribute ? !canDistribute : !canArrange, { padding: "4px 6px", lineHeight: 0, ...(b.gapBefore ? { marginLeft: 8 } : {}) })}
                      disabled={b.distribute ? !canDistribute : !canArrange} title={b.title} aria-label={b.title}
                      onClick={() => (b.distribute ? distributeSelected(b.distribute) : b.size ? matchSize(b.size) : alignSelected(b.align!))}>
                      {b.icon}
                    </button>
                  ))}
                </div>
                {canArrange && (() => {
                  const sizes = multiSelected.map(nodeSize);
                  const common = (k: "w" | "h") => (sizes.every((s) => Math.round(s[k]) === Math.round(sizes[0][k])) ? String(Math.round(sizes[0][k])) : "");
                  const sig = multiSelected.map((n) => n.id).join(",");
                  const field = (label: string, dim: "width" | "height", k: "w" | "h") => {
                    const apply = (el: HTMLInputElement) => {
                      const v = Number(el.value);
                      if (el.value !== "" && v !== Number(common(k))) matchSize(dim, v);
                    };
                    return (
                      <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 11 }}>
                        {label}
                        <input key={`${dim}-${sig}-${common(k)}`} type="number" min={20} step={10}
                          defaultValue={common(k)} placeholder="mixed"
                          style={{ width: 64, fontSize: 11, padding: "2px 4px" }}
                          onBlur={(e) => apply(e.currentTarget)}
                          onKeyDown={(e) => { if (e.key === "Enter") { apply(e.currentTarget); e.currentTarget.blur(); } }} />
                      </label>
                    );
                  };
                  return (
                    <div style={{ display: "flex", gap: 10, marginTop: 8 }} title="統一設定所有選取節點的尺寸（Enter 或離開欄位套用）">
                      {field("W", "width", "w")}
                      {field("H", "height", "h")}
                    </div>
                  );
                })()}
              </Section>

              {/* ── PROPERTIES section ───────────────────────────── */}
              <Section id="props" title="Properties" pad={false}>
              <div style={{ padding: "10px 12px", display: "flex", flexDirection: "column", gap: 10, borderBottom: "1px solid var(--fc-node-border, #eee)" }}>

                {/* NODE PANEL */}
                {selectedNode && (() => {
                  const ntype = selectedNode.type;
                  const isLegend = ntype === "legend";
                  const isText   = ntype === "text";
                  const isImage  = ntype === "image";
                  const isPage   = ntype === "page";
                  // Action nodes inside a phase get fixed colours (see nodes/index.tsx)
                  const phaseColors = ntype === "action" ? phaseActionTheme(selectedData) : null;

                  return (
                    <>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>
                        Node
                        <span style={{ float: "right", background: "var(--color-bg-hover, #e6f4ff)", color: "var(--color-primary, #1677ff)", borderRadius: 3, padding: "1px 6px", fontSize: 11, fontWeight: 400 }}>
                          {String(selectedData?.kind ?? ntype ?? "")}
                        </span>
                      </div>

                      {/* ── Legend: title + content ── */}
                      {isLegend && (
                        <>
                          <div style={{ fontSize: 11, color: "var(--color-text-minor, #666)" }}>
                            Number: <strong>[{legendNumbers.get(selectedNodeId!) ?? "?"}]</strong> · set by Layers order
                            <div style={{ marginTop: 2 }}>
                              ID: <code style={{ userSelect: "all" }}>{selectedNodeId}</code>{" "}
                              <button type="button" style={smBtn()} title="Copy {{L:id}} to the clipboard"
                                onClick={() => { try { navigator.clipboard?.writeText(legendRefToken(selectedNodeId!)); } catch { /* ignore */ } }}>
                                Copy {"{{L:…}}"}
                              </button>
                            </div>
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Title</label>
                            <input type="text"
                              value={String(selectedData?.title ?? "")}
                              onChange={(e) => updateSelectedNodeData({ title: e.target.value })}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                            />
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Content</label>
                            <textarea
                              value={String(selectedData?.content ?? "")}
                              rows={5}
                              onChange={(e) => updateSelectedNodeData({ content: e.target.value })}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 11, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, resize: "vertical", fontFamily: "inherit", background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                              placeholder={"One line per item\nLine 2\nLine 3"}
                            />
                          </div>
                        </>
                      )}

                      {/* ── Board: grid diagram opened from a button on this node ── */}
                      {["oval", "diamond", "double", "phase", "action"].includes(String(ntype)) && (() => {
                        const hasBoard = !!asBoard(selectedData?.board);
                        return (
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Board (button on node)</label>
                            <div style={{ display: "flex", gap: 4 }}>
                              <button style={btn()} onClick={() => setBoardNodeId(selectedNode.id)}>
                                {hasBoard ? "✎ Edit board" : "⊞ Add board"}
                              </button>
                              {hasBoard && (
                                <button style={btn(false, { color: "var(--fc-edge-no, #ff4d4f)" })}
                                  onClick={() => { if (confirm("Remove this board?")) setNodeBoard(selectedNode.id, null); }}>
                                  🗑
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })()}

                      {/* ── Image: URL + caption + fit ── */}
                      {isImage && (
                        <>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Image URL</label>
                            <input type="text"
                              value={String(selectedData?.imageUrl ?? "")}
                              onChange={(e) => updateSelectedNodeData({ imageUrl: e.target.value })}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 11, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                              placeholder="/media/...  or https://..."
                            />
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Caption</label>
                            <input type="text"
                              value={String(selectedData?.label ?? "")}
                              onChange={(e) => updateSelectedNodeData({ label: e.target.value })}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                            />
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Fit</label>
                            <div style={{ display: "flex", gap: 4 }}>
                              {(["contain", "cover", "fill"] as const).map((f) => (
                                <button key={f} style={btn(false, selectedData?.imgFit === f ? { background: "var(--color-bg-hover, #e6f4ff)", borderColor: "var(--color-primary, #1677ff)" } : {})}
                                  onClick={() => updateSelectedNodeData({ imgFit: f })}>
                                  {f}
                                </button>
                              ))}
                            </div>
                          </div>
                        </>
                      )}

                      {/* ── Text: label + font options ── */}
                      {isText && (
                        <>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Text</label>
                            <textarea
                              value={String(selectedData?.label ?? "")}
                              rows={2}
                              onChange={(e) => updateSelectedNodeData({ label: e.target.value })}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, resize: "vertical", fontFamily: "inherit", background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                            />
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500, flexShrink: 0 }}>Size</label>
                            <input type="range" min={10} max={72} step={1}
                              value={Number(selectedData?.fontSize ?? 22)}
                              onChange={(e) => updateSelectedNodeData({ fontSize: Number(e.target.value) })}
                              style={{ flex: 1 }}
                            />
                            <span style={{ fontSize: 11, color: "var(--color-text-minor, #888)", width: 26, textAlign: "right" }}>
                              {Number(selectedData?.fontSize ?? 22)}
                            </span>
                          </div>
                          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                            <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 11, color: "var(--color-text-main, #555)", cursor: "pointer" }}>
                              <input type="checkbox" checked={!!selectedData?.bold}
                                onChange={(e) => updateSelectedNodeData({ bold: e.target.checked })} />
                              Bold
                            </label>
                            <div style={{ display: "flex", gap: 3 }}>
                              {(["left", "center", "right"] as const).map((a) => (
                                <button key={a} style={btn(false, selectedData?.align === a || (!selectedData?.align && a === "center") ? { background: "var(--color-bg-hover, #e6f4ff)", borderColor: "var(--color-primary, #1677ff)" } : {})}
                                  onClick={() => updateSelectedNodeData({ align: a })}>
                                  {a === "left" ? "⬅" : a === "center" ? "↔" : "➡"}
                                </button>
                              ))}
                            </div>
                          </div>
                        </>
                      )}

                      {/* ── Page: label only ── */}
                      {isPage && (
                        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                          <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Label</label>
                          <input type="text"
                            value={String(selectedData?.label ?? "")}
                            onChange={(e) => updateSelectedNodeData({ label: e.target.value })}
                            style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                          />
                        </div>
                      )}

                      {/* ── Standard nodes: label + bg + text color ── */}
                      {!isLegend && !isImage && !isText && !isPage && (
                        <>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Label</label>
                            <textarea
                              ref={labelRef}
                              value={String(selectedData?.label ?? "")}
                              rows={3}
                              onChange={(e) => updateSelectedNodeData({ label: e.target.value })}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "4px 6px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, resize: "vertical", fontFamily: "inherit", background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                            />
                            {legendNumbers.size > 0 && (() => {
                              const refs = Array.isArray(selectedData?.legend_ids)
                                ? (selectedData!.legend_ids as string[]) : [];
                              const titleOf = (lid: string) =>
                                String((nodes.find((x) => x.id === lid)?.data as any)?.title ?? "").trim() || lid;
                              return (
                                <>
                                  {refs.length > 0 && (
                                    <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                                      {refs.filter((lid) => legendNumbers.has(lid)).map((lid) => (
                                        <span key={lid} title={titleOf(lid)}
                                          style={{ display: "inline-flex", alignItems: "center", gap: 3, fontSize: 11, padding: "1px 6px", borderRadius: 10, background: "var(--color-bg-hover, #e6f4ff)", color: "var(--color-primary, #1677ff)" }}>
                                          [{legendNumbers.get(lid)}] {titleOf(lid)}
                                          <button type="button" aria-label="Remove"
                                            onClick={() => updateSelectedNodeData({ legend_ids: refs.filter((x) => x !== lid) })}
                                            style={{ border: "none", background: "transparent", cursor: "pointer", color: "inherit", padding: 0, fontSize: 12, lineHeight: 1 }}>×</button>
                                        </span>
                                      ))}
                                    </div>
                                  )}
                                  <select value=""
                                    onChange={(e) => {
                                      const lid = e.target.value;
                                      if (!lid || refs.includes(lid)) return; // no duplicates
                                      updateSelectedNodeData({ legend_ids: [...refs, lid] });
                                    }}
                                    style={{ fontSize: 11, padding: "2px 4px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                                    title="Adds a legend reference after the label (shared by all languages). For a mid-sentence reference, type {{L:id}} in the text instead.">
                                    <option value="">+ Add legend reference…</option>
                                    {[...legendNumbers.entries()].map(([lid, num]) => (
                                      <option key={lid} value={lid} disabled={refs.includes(lid)}>
                                        {refs.includes(lid) ? "✓ " : ""}[{num}] {titleOf(lid)}
                                      </option>
                                    ))}
                                  </select>
                                </>
                              );
                            })()}
                            {legendNumbers.size > 0 && (
                              <select value=""
                                onChange={(e) => {
                                  const lid = e.target.value;
                                  if (!lid) return;
                                  const ta = labelRef.current;
                                  const cur = String(selectedData?.label ?? "");
                                  const pos = ta ? ta.selectionStart : cur.length;
                                  const end = ta ? ta.selectionEnd : pos;
                                  const tok = legendRefToken(lid);
                                  updateSelectedNodeData({ label: cur.slice(0, pos) + tok + cur.slice(end) });
                                  requestAnimationFrame(() => {
                                    if (!ta) return;
                                    ta.focus();
                                    ta.setSelectionRange(pos + tok.length, pos + tok.length);
                                  });
                                }}
                                style={{ fontSize: 11, padding: "2px 4px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                                title="Click in the label where the reference goes, then pick a legend. Inserts {{L:id}} at the cursor (use for mid-sentence references; translations keep it).">
                                <option value="">+ Insert mid-sentence at cursor…</option>
                                {[...legendNumbers.entries()].map(([lid, num]) => (
                                  <option key={lid} value={lid}>
                                    [{num}] {String((nodes.find((x) => x.id === lid)?.data as any)?.title ?? "").trim() || lid}
                                  </option>
                                ))}
                              </select>
                            )}
                          </div>
                          {phaseColors && (
                            /* Action nodes in a phase are colour-locked so they read
                               the same in light and dark mode — no pickers to offer. */
                            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Colours</label>
                              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                                <span style={{
                                  display: "inline-flex", alignItems: "center", justifyContent: "center",
                                  width: 58, height: 24, borderRadius: 4, fontSize: 10, fontWeight: 600,
                                  background: phaseColors.bg, color: phaseColors.text,
                                  border: `1.5px solid ${phaseColors.border}`,
                                }}>Action</span>
                                <span style={{ fontSize: 10, color: "var(--color-text-disabled, #aaa)", lineHeight: 1.4 }}>
                                  set by phase · follows theme
                                </span>
                              </div>
                            </div>
                          )}
                        </>
                      )}

                      {/* ── Phase — not drawn on the canvas; sections the text
                             version and the HowTo structured data built from it ── */}
                      {!isLegend && !isImage && !isText && !isPage && (() => {
                        const currentOrder = typeof selectedData?.phase_order === "number" ? String(selectedData.phase_order) : "";
                        return (
                          <div style={{ display: "flex", flexDirection: "column", gap: 4, borderTop: "1px dashed var(--fc-node-border, #e0e0e0)", paddingTop: 8 }}>
                            <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>
                              Phase
                              <span style={{ color: "var(--color-text-disabled, #aaa)", fontWeight: 400, marginLeft: 4 }}>(text version only)</span>
                            </label>
                            <select
                              value={currentOrder}
                              onChange={(e) => assignPhase(e.target.value)}
                              style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "3px 5px", border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4, background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)" }}
                            >
                              <option value="">— none —</option>
                              {PHASES.map((p) => (
                                <option key={p.id} value={String(p.order)}>{p.label}</option>
                              ))}
                            </select>
                          </div>
                        );
                      })()}

                      <button onClick={deleteSelectedNode}
                        style={btn(false, { color: "var(--fc-edge-no, #ff4d4f)", borderColor: "var(--fc-oval-end-border, #ffccc7)", background: "var(--fc-oval-end-bg, #fff1f0)" })}>
                        🗑 Delete node
                      </button>
                    </>
                  );
                })()}

                {/* EDGE PANEL */}
                {!selectedNode && selectedEdge && (
                  <>
                    <div style={{ fontWeight: 600, fontSize: 13 }}>
                      {multiEdges ? `Edges (${selectedEdgeIds.length})` : "Edge"}
                      <span style={{ float: "right", background: "var(--fc-phase-bg, #fff7e6)", color: "#fa8c16", borderRadius: 3, padding: "1px 6px", fontSize: 11, fontWeight: 400 }}>
                        {selectedEdge.type ?? "default"}
                      </span>
                    </div>

                    {/* Source → Target */}
                    {!multiEdges && (() => {
                      const srcNode = nodes.find((n) => n.id === selectedEdge.source);
                      const tgtNode = nodes.find((n) => n.id === selectedEdge.target);
                      const srcLabel = String((srcNode?.data as any)?.label ?? selectedEdge.source);
                      const tgtLabel = String((tgtNode?.data as any)?.label ?? selectedEdge.target);
                      return (
                        <div style={{ fontSize: 11, color: "var(--color-text-minor, #666)", background: "var(--color-bg-alt, #f5f5f5)", borderRadius: 4, padding: "5px 8px", display: "flex", flexDirection: "column", gap: 3 }}>
                          <div><span style={{ color: "var(--color-text-disabled, #aaa)", marginRight: 4 }}>from</span><span style={{ color: "var(--color-text-main, #333)", fontWeight: 500 }}>{srcLabel}</span></div>
                          <div><span style={{ color: "var(--color-text-disabled, #aaa)", marginRight: 4 }}>to</span><span style={{ color: "var(--color-text-main, #333)", fontWeight: 500 }}>{tgtLabel}</span></div>
                        </div>
                      );
                    })()}

                    {!multiEdges && <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Label</label>
                      <input type="text"
                        value={String(selectedEdge.label ?? "")}
                        placeholder='"yes" / "no" → auto-color'
                        onChange={(e) => updateEdge({ label: e.target.value || undefined })}
                        style={{
                          width: "100%", boxSizing: "border-box",
                          fontSize: 12, padding: "4px 6px",
                          border: "1px solid var(--fc-node-border, #d9d9d9)", borderRadius: 4,
                          background: "var(--color-bg-popup, #fff)", color: "var(--color-text-main, #333)",
                        }}
                      />
                    </div>}

                    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Line style</label>
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                        {EDGE_STYLE_OPTS.map((et) => (
                          <button key={et.id}
                            style={btn(false, edgeShape(selectedEdge.type) === et.id ? { background: "var(--color-bg-hover, #e6f4ff)", borderColor: "var(--color-primary, #1677ff)" } : {})}
                            onClick={() => updateEdge({ type: edgeTypeFor(et.id, isFloatingEdgeType(selectedEdge.type)) })}>
                            {et.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* Fixed = the endpoint stays on the handle the edge was drawn
                        from. Floating = both ends are recomputed from the node
                        positions, so the line re-attaches to whichever side faces
                        the other node when either node moves. */}
                    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Endpoints</label>
                      <div style={{ display: "flex", gap: 4 }}>
                        <button
                          style={btn(false, !isFloatingEdgeType(selectedEdge.type) ? { background: "var(--color-bg-hover, #e6f4ff)", borderColor: "var(--color-primary, #1677ff)" } : {})}
                          onClick={() => updateEdge({ type: edgeShape(selectedEdge.type) })}>
                          ⚓ Fixed
                        </button>
                        <button
                          style={btn(false, isFloatingEdgeType(selectedEdge.type) ? { background: "var(--color-bg-hover, #e6f4ff)", borderColor: "var(--color-primary, #1677ff)" } : {})}
                          onClick={() => updateEdge({ type: edgeTypeFor(edgeShape(selectedEdge.type), true) })}>
                          🧲 Floating
                        </button>
                      </div>
                      <div style={{ fontSize: 10, color: "var(--color-text-disabled, #aaa)", lineHeight: 1.4 }}>
                        {isFloatingEdgeType(selectedEdge.type)
                          ? "Both ends re-attach to the nearest side when a node moves."
                          : "Both ends stay pinned to their handle."}
                      </div>
                    </div>

                    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      <label style={{ fontSize: 11, color: "var(--color-text-minor, #666)", fontWeight: 500 }}>Arrow</label>
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                        {ARROW_TYPES.map((at) => {
                          const curType = (selectedEdge.markerEnd as any)?.type ?? "";
                          const active = curType === at.id || (!selectedEdge.markerEnd && at.id === "");
                          return (
                            <button key={at.id}
                              style={btn(false, active ? { background: "var(--color-bg-hover, #e6f4ff)", borderColor: "var(--color-primary, #1677ff)" } : {})}
                              onClick={() => {
                                const stroke = (selectedEdge.style as any)?.stroke ?? "var(--color-text-main, #555)";
                                const me = at.id
                                  ? { type: at.id as MarkerType, width: MARKER_SIZE, height: MARKER_SIZE, color: stroke }
                                  : undefined;
                                updateEdge({ markerEnd: me });
                              }}>
                              {at.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: "var(--color-text-main, #555)", cursor: "pointer" }}>
                      <input type="checkbox" checked={!!selectedEdge.animated}
                        onChange={(e) => updateEdge({ animated: e.target.checked })} />
                      Animated (dashed)
                    </label>

                    <button onClick={deleteSelectedEdge}
                      style={btn(false, { color: "var(--fc-edge-no, #ff4d4f)", borderColor: "var(--fc-oval-end-border, #ffccc7)", background: "var(--fc-oval-end-bg, #fff1f0)" })}>
                      🗑 {multiEdges ? `Delete ${selectedEdgeIds.length} edges` : "Delete edge"}
                    </button>
                  </>
                )}

                {/* Empty state */}
                {!selectedNode && !selectedEdge && (
                  <div style={{ color: "var(--color-text-disabled, #bbb)", fontSize: 11, textAlign: "center", padding: "8px 0" }}>
                    Select a node or edge to edit
                  </div>
                )}
              </div>
              </Section>

              {/* ── LAYERS section ───────────────────────────────── */}
              <div style={{ flexShrink: 0 }}>
                {/* Section header */}
                <button
                  onClick={() => setShowLayers((v) => !v)}
                  style={{
                    width: "100%", textAlign: "left",
                    padding: "7px 12px", fontSize: 12, fontWeight: 600, color: "var(--color-text-main, #333)",
                    background: "var(--color-bg-alt, #f0f0f0)", border: "none", borderBottom: "1px solid var(--fc-node-border, #ddd)",
                    cursor: "pointer", display: "flex", justifyContent: "space-between", alignItems: "center",
                  }}
                >
                  <span>Layers ({nodes.length})</span>
                  <span style={{ fontSize: 10, color: "var(--color-text-minor, #888)" }}>{showLayers ? "▲" : "▼"}</span>
                </button>

                {showLayers && (
                  <div style={{ padding: "4px 6px", display: "flex", flexDirection: "column", gap: 1 }}>
                    <div style={{ fontSize: 10, color: "var(--color-text-disabled, #aaa)", padding: "2px 4px 4px" }}>
                      Top = front · drag or ↑↓ to reorder z-order
                    </div>
                    {/* Reversed: top of list = highest array index = frontmost */}
                    {[...nodes].reverse().map((n, revI) => {
                      const realIdx = nodes.length - 1 - revI;
                      const label = (n.data as any)?.label ?? n.id;
                      const icon = (n.data as any)?.board ? "⊞" : NODE_TYPE_ICONS[n.type ?? ""] ?? "●";
                      const isSelected = n.id === selectedNodeId;
                      return (
                        <div
                          key={n.id}
                          draggable
                          onDragStart={(e) => { setDragLayerIdx(realIdx); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", n.id); }}
                          onDragOver={(e) => { if (dragLayerIdx === null) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (overLayerIdx !== realIdx) setOverLayerIdx(realIdx); }}
                          onDrop={(e) => { e.preventDefault(); if (dragLayerIdx !== null) moveLayerNode(dragLayerIdx, realIdx); setDragLayerIdx(null); setOverLayerIdx(null); }}
                          onDragEnd={() => { setDragLayerIdx(null); setOverLayerIdx(null); }}
                          onClick={() => selectNodeInCanvas(n.id)}
                          style={{
                            display: "flex", alignItems: "center", gap: 3,
                            padding: "3px 4px", borderRadius: 3, cursor: "grab",
                            opacity: dragLayerIdx === realIdx ? 0.4 : 1,
                            boxShadow: dragLayerIdx !== null && overLayerIdx === realIdx && dragLayerIdx !== realIdx
                              ? (dragLayerIdx > realIdx ? "inset 0 -2px 0 var(--color-primary, #1677ff)" : "inset 0 2px 0 var(--color-primary, #1677ff)")
                              : "none",
                            background: isSelected ? "var(--color-bg-hover, #e6f4ff)" : "transparent",
                          }}
                        >
                          <span style={{ fontSize: 12, color: "var(--color-text-disabled, #aaa)", flexShrink: 0 }}>{icon}</span>
                          <span style={{
                            flex: 1, fontSize: 11, overflow: "hidden",
                            textOverflow: "ellipsis", whiteSpace: "nowrap",
                            color: isSelected ? "var(--color-primary, #1677ff)" : "var(--color-text-main, #333)",
                          }}>
                            {n.type === "legend" && legendNumbers.has(n.id) ? `[${legendNumbers.get(n.id)}] ` : ""}{String(label)}
                          </span>
                          <span style={{ fontSize: 9, color: "var(--fc-node-border, #ccc)", flexShrink: 0, marginRight: 2 }}>
                            {n.type}
                          </span>
                          <button
                            onClick={(e) => { e.stopPropagation(); swapLayerNodes(realIdx, realIdx + 1); }}
                            disabled={realIdx === nodes.length - 1}
                            style={smBtn(realIdx === nodes.length - 1)}
                            title="Move forward"
                          >↑</button>
                          <button
                            onClick={(e) => { e.stopPropagation(); swapLayerNodes(realIdx, realIdx - 1); }}
                            disabled={realIdx === 0}
                            style={smBtn(realIdx === 0)}
                            title="Move backward"
                          >↓</button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {boardNode && (isReadOnly
        ? boardOfNode && <BoardModal board={boardOfNode} fallbackTitle={String((boardNode.data as any)?.label ?? "")}
            onClose={() => setBoardNodeId(null)} />
        : <BoardEditor initial={boardOfNode} nodeLabel={String((boardNode.data as any)?.label ?? "")}
            onApply={(b) => { setNodeBoard(boardNode.id, b); setBoardNodeId(null); }}
            onRemove={() => { setNodeBoard(boardNode.id, null); setBoardNodeId(null); }}
            onClose={() => setBoardNodeId(null)} />
      )}
      {legendModalId && legendNumbers.has(legendModalId) && (() => {
        const ln = nodes.find((n) => n.id === legendModalId);
        const ld = ln?.data as { title?: unknown; content?: unknown } | undefined;
        return (
          <LegendModal number={legendNumbers.get(legendModalId)!}
            title={String(ld?.title ?? "").trim()} content={String(ld?.content ?? "")}
            onClose={() => setLegendModalId(null)} />
        );
      })()}
    </LegendRefContext.Provider>
    </BoardContext.Provider>
    </ReadOnlyContext.Provider>
  );
}

export default function FlowchartEditor({ config }: { config: Config }) {
  if (!config?.reactFlowData && !config?.adjustedJson) {
    return (
      <div style={{ padding: 24, color: "var(--color-text-minor, #888)", fontStyle: "italic" }}>
        No flowchart data. Generate one via the Rulebook admin action first.
      </div>
    );
  }
  return (
    <ReactFlowProvider>
      <Editor config={config} />
    </ReactFlowProvider>
  );
}
