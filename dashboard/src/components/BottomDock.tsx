import {
  Activity,
  BrainCircuit,
  Home,
  ScrollText,
  ShieldBan,
  SlidersHorizontal,
} from "lucide-react";
import { MagneticDock, type DockItemData } from "@/components/ui/magnetic-dock";
import type { ViewId } from "@/lib/api";

interface BottomDockProps {
  activeView: ViewId;
  onNavigate: (view: ViewId) => void;
  blocklistCount?: number;
}

export function BottomDock({ activeView, onNavigate, blocklistCount = 0 }: BottomDockProps) {
  const items: DockItemData[] = [
    {
      id: "home",
      label: "Home",
      icon: <Home className="h-5 w-5" />,
      isActive: activeView === "home",
      onClick: () => onNavigate("home"),
    },
    {
      id: "traffic",
      label: "Live Traffic",
      icon: <Activity className="h-5 w-5" />,
      isActive: activeView === "traffic",
      onClick: () => onNavigate("traffic"),
    },
    {
      id: "blocklist",
      label: "Redis Blocklist",
      icon: <ShieldBan className="h-5 w-5" />,
      isActive: activeView === "blocklist",
      badge: blocklistCount > 0 ? blocklistCount : undefined,
      onClick: () => onNavigate("blocklist"),
    },
    {
      id: "ml",
      label: "ML Telemetry",
      icon: <BrainCircuit className="h-5 w-5" />,
      isActive: activeView === "ml",
      onClick: () => onNavigate("ml"),
    },
    {
      id: "logs",
      label: "Log Pipeline",
      icon: <ScrollText className="h-5 w-5" />,
      isActive: activeView === "logs",
      onClick: () => onNavigate("logs"),
    },
    {
      id: "settings",
      label: "Gateway Settings",
      icon: <SlidersHorizontal className="h-5 w-5" />,
      isActive: activeView === "settings",
      onClick: () => onNavigate("settings"),
    },
  ];

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-5 z-40 flex justify-center px-4">
      <div className="pointer-events-auto">
        <MagneticDock
          items={items}
          iconSize={46}
          maxScale={1.38}
          magneticDistance={120}
          showLabels
          position="bottom"
          variant="matte"
        />
      </div>
    </div>
  );
}

