import React from "react";
import type { Edge, Node } from "@xyflow/react";
import { createRoot } from "react-dom/client";
import FlowchartEditor from "./FlowchartEditor";
import FlowchartTour, { type TourConfig } from "./FlowchartTour";
import "@xyflow/react/dist/style.css";
import "./editor.css";
import "./nodes.css";

type FlowData = { nodes: Node[]; edges: Edge[] };

declare global {
  interface Window {
    FLOWCHART_EDITOR_CONFIG: {
      reactFlowData: FlowData | null;
      adjustedJson: FlowData | null;
      adjustUrl: string;
      csrfToken: string;
      detail: string;
      rulebookTitle: string;
      isAdjusted: boolean;
      readOnly?: boolean;
      gameName?: string | null;
      thumbnailUrl?: string | null;
      logoUrl?: string | null;
    };
    flowchartEditorAutosave?: () => Promise<boolean>;
    FLOWCHART_VIEWER_CONFIGS?: Array<{
      mountId: string;
      reactFlowData: FlowData | null;
      detail: string;
      rulebookTitle: string;
      isAdjusted: boolean;
      readOnly: boolean;
    }>;
    // Legacy popup entry (no longer used by the edition page)
    FLOWCHART_TOUR_CONFIG?: TourConfig;
    // Step Flow: mounts the guided tour inside an in-page pane; returns unmount
    mountFlowchartTour?: (el: HTMLElement, cfg: TourConfig) => () => void;
  }
}

window.mountFlowchartTour = (el, cfg) => {
  const host = document.createElement("div");
  host.className = "fc-tour-embedded";
  el.appendChild(host);
  const r = createRoot(host);
  r.render(
    <React.StrictMode>
      <FlowchartTour config={cfg} />
    </React.StrictMode>
  );
  return () => {
    r.unmount();
    host.remove();
  };
};

const root = document.getElementById("flowchart-editor-root");
if (root) {
  createRoot(root).render(
    <React.StrictMode>
      <FlowchartEditor config={{ ...window.FLOWCHART_EDITOR_CONFIG, id: "editor" }} />
    </React.StrictMode>
  );
}

if (window.FLOWCHART_VIEWER_CONFIGS) {
  window.FLOWCHART_VIEWER_CONFIGS.forEach(cfg => {
    const el = document.getElementById(cfg.mountId);
    if (!el) return;
    createRoot(el).render(
      <React.StrictMode>
        <FlowchartEditor config={{
          id: `rf-${cfg.mountId}`,
          reactFlowData: cfg.reactFlowData,
          adjustedJson: null,
          adjustUrl: "",
          csrfToken: "",
          detail: cfg.detail,
          rulebookTitle: cfg.rulebookTitle,
          isAdjusted: cfg.isAdjusted,
          readOnly: true,
        }} />
      </React.StrictMode>
    );
  });
}

if (window.FLOWCHART_TOUR_CONFIG) {
  const tourRoot = document.getElementById("flowchart-tour-root");
  if (tourRoot) {
    createRoot(tourRoot).render(
      <React.StrictMode>
        <FlowchartTour config={window.FLOWCHART_TOUR_CONFIG} />
      </React.StrictMode>
    );
  }
}
