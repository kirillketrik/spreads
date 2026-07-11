import "@tanstack/react-table";
import type { SpreadRange } from "./spreadColor";

declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars -- must match upstream's type param name
  interface TableMeta<TData> {
    spreadRange?: SpreadRange;
    absSpreadRange?: SpreadRange;
  }
}

export type MarketType = "spot" | "perp";
export type SpreadKind = "spot-spot" | "perp-perp" | "perp-spot" | "basis" | "funding";

export interface SpreadRow {
  id: string;
  kind: SpreadKind;
  symbol: string;
  exchangeA: string;
  marketA: MarketType;
  // Only FUNDING rows can lack a price (they're keyed on funding_rate alone
  // and can exist before either leg's ticker has arrived).
  priceA: number | null;
  exchangeB: string | null;
  marketB: MarketType | null;
  priceB: number | null;
  markPriceA: number | null;
  markPriceB: number | null;
  bidA: number | null;
  askA: number | null;
  bidB: number | null;
  askB: number | null;
  volumeA: number | null;
  volumeB: number | null;
  spreadAbs: number;
  spreadPct: number;
  feePct: number;
  netSpreadPct: number;
  fundingDiffPct: number | null;
  fundingRateA: number | null;
  fundingRateB: number | null;
  nextFundingTimeA: number | null;
  nextFundingTimeB: number | null;
  isStale: boolean;
  exchangeCount: number;
  ts: number;
}

export interface ExchangeHealth {
  exchange: string;
  connected: boolean;
  last_message_at: number | null;
}

export interface WsSnapshotMessage {
  type: "snapshot";
  seq: number;
  data: SpreadRow[];
}

export interface WsDeltaMessage {
  type: "delta";
  seq: number;
  added: SpreadRow[];
  modified: SpreadRow[];
  removed: string[];
}

export type WsMessage = WsSnapshotMessage | WsDeltaMessage;

export interface SymbolExchangeInfo {
  exchange: string;
  market: MarketType;
  last: number | null;
  bid: number | null;
  ask: number | null;
}

export interface HistoryPoint {
  ts: number;
  price: number;
}

export interface HistoryResponse {
  series: Record<string, HistoryPoint[]>;
}

export type OrderBookLevel = [number, number];

export interface OrderBookMessage {
  type: "orderbook";
  exchange: string;
  bids: OrderBookLevel[];
  asks: OrderBookLevel[];
  ts: number;
}
