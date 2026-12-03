import { useId } from "react";

import { SectionHeading } from "@/components/SectionHeading";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { ExecutionResult } from "@/lib/api/client";
import { formatCell, formatCount, formatTimestamp } from "@/lib/format";
import { cn } from "@/lib/utils";

const COLUMNS = [
  "@timestamp",
  "src_ip",
  "src_port",
  "dst_ip",
  "dst_port",
  "protocol",
  "bytes_out",
  "bytes_in",
  "attack_type",
] as const;

const NUMERIC = new Set<string>(["src_port", "dst_port", "bytes_out", "bytes_in"]);

type Hit = { _id?: unknown; _source?: Record<string, unknown> | null };

export function ResultsTable({ execution }: { execution: ExecutionResult | null | undefined }) {
  const id = useId();
  if (!execution || execution.blocked) return null;
  const { total } = execution;
  const hits = execution.hits as Hit[];

  return (
    <section aria-labelledby={id} className="space-y-2">
      <div className="flex items-baseline justify-between gap-4">
        <SectionHeading id={id}>Results</SectionHeading>
        {total > 0 ? (
          <p className="text-xs text-muted-foreground">
            {formatCount(total)} {total === 1 ? "document" : "documents"} matched
            {hits.length < total ? (
              <>
                {" · "}
                <span>
                  Showing first {formatCount(hits.length)} of {formatCount(total)}
                </span>
              </>
            ) : null}
          </p>
        ) : null}
      </div>
      {total === 0 ? (
        <p className="rounded-lg border px-3 py-2 text-sm text-muted-foreground">No documents matched.</p>
      ) : (
        <div className="rounded-lg border">
          <Table className="text-xs">
            <TableHeader>
              <TableRow>
                {COLUMNS.map((c) => (
                  <TableHead
                    key={c}
                    className={cn("h-8 font-mono text-xs", NUMERIC.has(c) && "text-right")}
                  >
                    {c}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {hits.map((hit, i) => {
                const src = hit._source ?? {};
                return (
                  <TableRow key={typeof hit._id === "string" ? hit._id : i}>
                    {COLUMNS.map((c) => (
                      <TableCell
                        key={c}
                        className={cn("py-1.5 font-mono", NUMERIC.has(c) && "text-right tabular-nums")}
                      >
                        {c === "@timestamp" ? formatTimestamp(src[c]) : formatCell(src[c])}
                      </TableCell>
                    ))}
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}
