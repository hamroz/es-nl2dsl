import { MessageSquareTextIcon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";

/** Pages that are planned but not built yet. Shown, labelled, and not links. */
const COMING_SOON = ["Data", "Benchmark", "About"] as const;

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen">
      <aside className="flex w-52 shrink-0 flex-col border-r bg-sidebar text-sidebar-foreground">
        <div className="flex h-12 items-center justify-between border-b px-3">
          <span className="font-mono text-sm font-semibold">es-nl2dsl</span>
          <ThemeToggle />
        </div>
        <nav aria-label="Main" className="flex flex-col gap-0.5 p-2 text-sm">
          <Link
            href="/"
            aria-current="page"
            className="flex items-center gap-2 rounded-md bg-sidebar-accent px-2 py-1.5 font-medium text-sidebar-accent-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <MessageSquareTextIcon aria-hidden className="size-4" />
            Ask
          </Link>
          {COMING_SOON.map((name) => (
            <span
              key={name}
              aria-disabled="true"
              className="flex items-center justify-between rounded-md px-2 py-1.5 text-muted-foreground"
            >
              {name}
              <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal">
                coming soon
              </Badge>
            </span>
          ))}
        </nav>
      </aside>
      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
}
