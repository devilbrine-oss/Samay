export function Skeleton({ className = "h-4 w-full" }: { className?: string }): JSX.Element {
  return <div className={`animate-pulse rounded bg-panel-2 ${className}`} aria-hidden />;
}

export function SkeletonCard(): JSX.Element {
  return (
    <div className="space-y-3 rounded-lg border border-border bg-panel p-4">
      <Skeleton className="h-3 w-1/3" />
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-3 w-1/2" />
    </div>
  );
}

export function ChartSkeleton(): JSX.Element {
  return <Skeleton className="h-[240px] w-full sm:h-[320px]" />;
}
