import type { SpreadKind } from "@/lib/types";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";

export const TABS: { kind: SpreadKind; label: string }[] = [
  { kind: "perp-perp", label: "Futures" },
  { kind: "spot-spot", label: "Spot" },
  { kind: "basis", label: "Fair Price" },
  { kind: "funding", label: "Funding" },
];

export function TabSwitcher({
  active,
  counts,
  onChange,
}: {
  active: SpreadKind;
  counts: Record<SpreadKind, number>;
  onChange: (kind: SpreadKind) => void;
}) {
  return (
    <Tabs
      value={active}
      onValueChange={(value) => onChange(value as SpreadKind)}
      className="border-b border-border"
    >
      <TabsList variant="line">
        {TABS.map((tab) => (
          <TabsTrigger key={tab.kind} value={tab.kind} className="after:bg-emerald-400">
            {tab.label}
            <span className="ml-1.5 font-mono text-xs text-muted-foreground">
              {counts[tab.kind] ?? 0}
            </span>
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  );
}
