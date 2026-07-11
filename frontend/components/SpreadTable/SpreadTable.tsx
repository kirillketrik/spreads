"use client";

import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import { useMemo, useState } from "react";
import type { SpreadRow } from "@/lib/types";
import { columns as defaultColumns } from "./columns";
import { computeSpreadRange } from "@/lib/spreadColor";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

export type SpreadColumns = ColumnDef<SpreadRow, any>[];

export function SpreadTable({
  data,
  columns = defaultColumns,
}: {
  data: SpreadRow[];
  columns?: SpreadColumns;
}) {
  const [sorting, setSorting] = useState<SortingState>([
    { id: "netSpreadPct", desc: true },
  ]);

  const spreadRange = useMemo(() => computeSpreadRange(data), [data]);
  const absSpreadRange = useMemo(() => computeSpreadRange(data, Math.abs), [data]);

  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getRowId: (row) => row.id,
    meta: { spreadRange, absSpreadRange },
  });

  const totalSize = table.getTotalSize();
  const colWidth = (size: number) => `${(size / totalSize) * 100}%`;

  return (
    <div className="overflow-x-auto overflow-y-hidden rounded-lg ring-1 ring-foreground/10">
      <Table className="table-fixed" style={{ width: "100%", minWidth: 720 }}>
        <TableHeader>
          {table.getHeaderGroups().map((hg) => (
            <TableRow key={hg.id} className="bg-card hover:bg-card">
              {hg.headers.map((header) => (
                <TableHead
                  key={header.id}
                  onClick={header.column.getToggleSortingHandler()}
                  style={{ width: colWidth(header.getSize()) }}
                  className="cursor-pointer select-none overflow-hidden text-ellipsis text-[11px] uppercase tracking-wide text-muted-foreground hover:text-foreground"
                >
                  {flexRender(header.column.columnDef.header, header.getContext())}
                  {{ asc: " ▲", desc: " ▼" }[header.column.getIsSorted() as string] ?? ""}
                </TableHead>
              ))}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {table.getRowModel().rows.map((row) => (
            <TableRow key={row.id}>
              {row.getVisibleCells().map((cell) => (
                <TableCell
                  key={cell.id}
                  style={{ width: colWidth(cell.column.getSize()) }}
                  className="overflow-hidden text-ellipsis"
                >
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </TableCell>
              ))}
            </TableRow>
          ))}
          {table.getRowModel().rows.length === 0 && (
            <TableRow>
              <TableCell colSpan={columns.length} className="py-8 text-center text-muted-foreground">
                No spreads match the current filters.
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
