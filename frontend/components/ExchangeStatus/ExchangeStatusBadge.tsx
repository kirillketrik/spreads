import type { ExchangeHealth } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { ExchangeIcon } from "@/components/ExchangeIcon";

export function ExchangeStatusBadge({ health }: { health: ExchangeHealth }) {
  return (
    <Badge variant="outline" className="gap-1.5 uppercase">
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          health.connected ? "bg-emerald-400" : "bg-red-500"
        }`}
      />
      <ExchangeIcon exchange={health.exchange} />
      {health.exchange}
    </Badge>
  );
}
